"""Pipeline de recomendados: base de datos ↔ núcleo puro (chunks, scoring, requirements, rerank).

Flujo por búsqueda (auditoría §5-ter):
1. Perfil de la búsqueda: habilidades técnicas cargadas + requisitos extraídos del texto (IA,
   cacheado por `job_hash`) → un vector por requisito.
2. Universo: **todos** los postulantes + la Base de Talento (con consentimiento, no borrados,
   que no se postularon).
3. Puntaje híbrido para todos (gratis): criterios estructurados + semántica por requisito
   (máximo coseno entre los fragmentos del candidato, en percentil dentro del universo).
4. Rerank con IA sólo para el top-30 —20 lugares para postulantes y 10 para la Base de Talento—
   (y quien entra a ese top), de a una ficha por llamada,
   reutilizando lo ya evaluado si no cambió ni la ficha ni el aviso. Fichas con sospecha de
   inyección: sólo híbrido.
5. Todo queda en `job_recommendations`. **Nadie se descarta**: la empresa ve a todos.

Gasto: cada llamada se registra en `ai_usage_log` con su costo; si el día pasa
el tope de hoy (`daily_budget`), la IA se apaga sola hasta mañana (regla R13) y se sigue con el híbrido.
"""
from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import numpy as np
import structlog
from sqlalchemy import delete, func, select, true, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.legal import accepted_ai_terms
from app.integrations.gemini_client import AIError, AIProvider, AIUsage
from app.models.ai import (
    AiUsageLog, CandidateAiIndex, CandidateChunk, CandidateCvText, JobAiProfile, JobRecommendation,
    JobRequirementVector,
)
from app.models.candidate import CandidateProfile, CandidateSkill, Education, Experience, Language
from app.models.catalogs import Skill, Zone
from app.models.core import User
from app.models.job import Application, JobPosting, JobPostingSkill
from app.services.ai import requirements as reqs
from app.services.ai import precios, rerank, scoring
from app.services import zonas
from app.services.ai.chunks import CandidateData, Education as EduData, Experience as ExpData, build_ficha
from app.services.email.policy import AR_TZ, local_day_start

logger = structlog.get_logger("app.services.ai.pipeline")

# Lugares reservados dentro de los 30 (plan final §2.3): con 62 postulantes de mediana, la Base de
# Talento no entraba nunca a la evaluación con IA. Si un grupo no llena los suyos, los usa el otro.
RERANK_TOP_APPLICANTS = settings.AI_RERANK_TOP_APPLICANTS
RERANK_TOP_TALENT = 10
TALENT_POOL_CONSIDERED = 30
# Revisor (IA-AGENTES-PLAN.md §2): segunda opinión solo para quien quedó cerca del corte de 70
# (`scoring.RECOMMENDED_THRESHOLD`, el que dispara el aviso al candidato). Era 60–79 y revisaba
# casi la mitad de los evaluados con el modelo caro (34 % del gasto, 23–25/11/2026): ahora sólo
# los que quedaron a ±5 del corte.
REVIEW_MIN = settings.AI_REVIEW_MIN
REVIEW_MAX = settings.AI_REVIEW_MAX
FRAGMENTS_PER_REQUIREMENT = 2
MAX_FRAGMENTS = 8

# ── Consumo y presupuesto ───────────────────────────────────────────────────────────────

def cost_usd(usage: AIUsage, *, flex: bool = False) -> Decimal:
    """Precios en `precios.py` (verificados el 15/11/2026, con el cambio del 1/1/2027)."""
    if getattr(usage, "free", False):
        return Decimal(0)    # clave del nivel gratis
    return precios.costo(usage.model, usage.input_tokens, usage.output_tokens + usage.thought_tokens, flex=flex)


async def log_usage(db: AsyncSession, feature: str, usage: AIUsage | None, *, company_id=None, job_id=None,
                    flex: bool = False) -> None:
    if usage is None:
        return
    cost = cost_usd(usage, flex=flex)
    db.add(AiUsageLog(
        id=uuid.uuid4(), feature=feature, company_id=company_id, job_id=job_id,
        model=f"{usage.model} (gratis)" if getattr(usage, "free", False) else usage.model,
        input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, thought_tokens=usage.thought_tokens,
        cost_usd=cost,
    ))
    # Para el registro de actividad: cuánto gastó esta sesión (ver activity.cost_mark).
    db.info["ai_cost_usd"] = db.info.get("ai_cost_usd", Decimal(0)) + cost


async def spent_today(db: AsyncSession, now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    total = (await db.execute(
        select(func.coalesce(func.sum(AiUsageLog.cost_usd), 0)).where(AiUsageLog.created_at >= local_day_start(now))
    )).scalar_one()
    return float(total)


def cost_mark_of(db: AsyncSession) -> Decimal:
    """Lo que gastó esta sesión hasta ahora (lo acumula `log_usage`)."""
    return Decimal(db.info.get("ai_cost_usd", Decimal(0)))


MAX_DAY_OVER_NORMAL = 1.5


def weekday_weights() -> list[float]:
    """Pesos de lunes a domingo (`AI_WEEKDAY_WEIGHTS`). Si la variable está mal, todos iguales."""
    try:
        w = [max(0.0, float(x)) for x in settings.AI_WEEKDAY_WEIGHTS.split(",")]
    except ValueError:
        w = []
    return w if len(w) == 7 and sum(w) > 0 else [1.0] * 7


def budget_for_day(today: date, monthly: float, spent_before_today: float, ceiling: float,
                   weights: list[float] | None = None) -> float:
    """Tope de `today`: lo que queda del mes, repartido entre hoy y los días que faltan según el
    peso de cada día de la semana (lunes más, fin de semana menos). Lo que no se gastó antes
    queda en "lo que queda", así que se reparte solo entre los días siguientes. Nunca pasa de
    `ceiling` (el techo de un día). Con `monthly` en 0, el tope es `ceiling` fijo."""
    if monthly <= 0:
        return ceiling
    weights = weights or weekday_weights()
    next_month = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    days_left = [today + timedelta(days=i) for i in range((next_month - today).days)]
    total = sum(weights[d.weekday()] for d in days_left)
    left = max(0.0, monthly - spent_before_today)
    share = left * weights[today.weekday()] / total if total > 0 else 0.0
    # Lo que sobró se reparte, pero sin picos: ningún día pasa de 1,5 veces su parte normal del
    # mes (así un fin de mes con plata de sobra no se la gasta toda de golpe; lo que no se usa
    # queda ahorrado).
    month_days = [today.replace(day=1) + timedelta(days=i) for i in range((next_month - today.replace(day=1)).days)]
    normal = monthly * weights[today.weekday()] / sum(weights[d.weekday()] for d in month_days)
    return round(min(share, MAX_DAY_OVER_NORMAL * normal, ceiling), 4)


async def daily_budget(db: AsyncSession, now: datetime | None = None) -> float:
    """El tope de gasto de IA de hoy (ver `budget_for_day`)."""
    now = now or datetime.now(timezone.utc)
    day_start = local_day_start(now)
    local_today = day_start.astimezone(AR_TZ).date()
    month_start = datetime.combine(local_today.replace(day=1), time(0, 0), AR_TZ).astimezone(timezone.utc)
    spent_before = (await db.execute(
        select(func.coalesce(func.sum(AiUsageLog.cost_usd), 0))
        .where(AiUsageLog.created_at >= month_start, AiUsageLog.created_at < day_start)
    )).scalar_one()
    return budget_for_day(local_today, settings.AI_MONTHLY_BUDGET_USD, float(spent_before),
                          settings.AI_DAILY_BUDGET_USD)


async def spent_this_month(db: AsyncSession, now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    local_today = local_day_start(now).astimezone(AR_TZ).date()
    month_start = datetime.combine(local_today.replace(day=1), time(0, 0), AR_TZ).astimezone(timezone.utc)
    return float((await db.execute(
        select(func.coalesce(func.sum(AiUsageLog.cost_usd), 0)).where(AiUsageLog.created_at >= month_start)
    )).scalar_one())


async def budget_left(db: AsyncSession) -> bool:
    return await spent_today(db) < await daily_budget(db)


# ── Carga de fichas ─────────────────────────────────────────────────────────────────────

async def load_candidates(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[CandidateData, set, str | None, set]]:
    """{id: (ficha_data, ids de habilidades técnicas, zone_id, modalidades)} en pocas consultas."""
    if not ids:
        return {}
    profiles = (await db.execute(
        select(CandidateProfile, User.email, Zone.name)
        .join(User, User.id == CandidateProfile.user_id)
        .outerjoin(Zone, Zone.id == CandidateProfile.location_zone_id)
        # Sólo quien aceptó la privacidad 3.0 (la que informa la IA) y no se opuso: el resto ni se
        # indexa ni se puntúa (core/legal.py, services/ai/opt_out.py).
        .where(CandidateProfile.id.in_(ids), CandidateProfile.deleted_at.is_(None),
               CandidateProfile.ai_opt_out_at.is_(None), accepted_ai_terms(CandidateProfile.user_id))
    )).all()
    skills = (await db.execute(
        select(CandidateSkill.candidate_id, Skill.id, Skill.name)
        .join(Skill, Skill.id == CandidateSkill.skill_id)
        .where(CandidateSkill.candidate_id.in_(ids), Skill.category == "technical")
    )).all()
    exps = (await db.execute(select(Experience).where(Experience.candidate_id.in_(ids)))).scalars().all()
    edus = (await db.execute(select(Education).where(Education.candidate_id.in_(ids)))).scalars().all()
    langs = (await db.execute(select(Language).where(Language.candidate_id.in_(ids)))).scalars().all()
    cvs = (await db.execute(select(CandidateCvText).where(CandidateCvText.candidate_id.in_(ids)))).scalars().all()
    cv_by = {c.candidate_id: c.text for c in cvs if c.status == "ok" and c.text}
    # Agrupado una vez por candidato: recorrer las listas enteras por cada uno era O(candidatos × filas).
    skills_by, exps_by, edus_by, langs_by = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    for cid, sid, name in skills:
        skills_by[cid].append((sid, name))
    for e in exps:
        exps_by[e.candidate_id].append(e)
    for e in edus:
        edus_by[e.candidate_id].append(e)
    for lang in langs:
        langs_by[lang.candidate_id].append(lang)

    out = {}
    for p, email, zone_name in profiles:
        modalities = {m for m, flag in (("onsite", p.accepts_onsite), ("hybrid", p.accepts_hybrid),
                                        ("remote", p.accepts_remote)) if flag}
        data = CandidateData(
            id=str(p.id), first_name=p.first_name, last_name=p.last_name, phone=p.phone or "", email=email or "",
            zone_name=zone_name, availability=str(getattr(p.availability, "value", p.availability) or "") or None,
            modalities=sorted(modalities), own_transport=p.has_own_transport, immediate=p.immediate_availability,
            technical_skills=[n for _, n in skills_by[p.id]], other_skill=p.other_skill,
            languages=[(l.language_name, str(getattr(l.level, "value", l.level))) for l in langs_by[p.id]],
            summary=p.summary,
            experiences=[ExpData(e.role_title, e.start_date, e.end_date, e.description, e.company_name)
                         for e in exps_by[p.id]],
            educations=[EduData(str(getattr(e.level, "value", e.level)), e.degree,
                                str(getattr(e.status, "value", e.status)), e.institution)
                        for e in edus_by[p.id]],
            cv_text=cv_by.get(p.id),
        )
        out[p.id] = (data, {sid for sid, _ in skills_by[p.id]}, p.location_zone_id, modalities)
    return out


# ── Indexación ──────────────────────────────────────────────────────────────────────────

async def index_candidates(db: AsyncSession, provider: AIProvider, ids: list[uuid.UUID]) -> dict[str, int]:
    """Recalcula fragmentos y vectores de los que cambiaron (por hash de la ficha). No commitea."""
    stats = {"revisados": 0, "reindexados": 0, "fragmentos": 0}
    data = await load_candidates(db, ids)
    current = {r.candidate_id: r for r in (await db.execute(
        select(CandidateAiIndex).where(CandidateAiIndex.candidate_id.in_(list(data)))
    )).scalars().all()}
    model = settings.GEMINI_EMBEDDING_MODEL
    pending: list[tuple[uuid.UUID, object]] = []
    unchanged: list[uuid.UUID] = []
    for cid, (cdata, *_rest) in data.items():
        stats["revisados"] += 1
        try:
            ficha = build_ficha(cdata)
        except Exception as exc:
            # Un perfil raro no frena al resto de la tanda (antes un CV con un emoji partido
            # cortaba la tarea de 10 minutos en cada vuelta).
            logger.error("ai_ficha_error", candidate_id=str(cid), error=f"{type(exc).__name__}: {str(exc)[:150]}")
            stats["fallidos"] = stats.get("fallidos", 0) + 1
            continue
        prev = current.get(cid)
        if prev and prev.ficha_hash == ficha.ficha_hash and prev.model == model:
            unchanged.append(cid)
            continue
        pending.append((cid, ficha))
    # El perfil cambió en algo que no entra a la ficha (un recordatorio, el consentimiento…): se
    # marca como al día, si no la tarea de 10 minutos lo vuelve a levantar en cada vuelta.
    if unchanged:
        await db.execute(update(CandidateAiIndex).where(CandidateAiIndex.candidate_id.in_(unchanged))
                         .values(indexed_at=datetime.now(timezone.utc)))

    budget = settings.AI_MAX_EMBEDDINGS_PER_RUN
    for cid, ficha in pending:
        if not ficha.chunks:
            # Ficha vacía: sin fragmentos, pero queda registrada para no revisarla de nuevo.
            await db.execute(delete(CandidateChunk).where(CandidateChunk.candidate_id == cid))
            await _upsert_index(db, cid, ficha, model)
            continue
        if budget < len(ficha.chunks):
            continue
        vectors = await provider.embed([c.text for c in ficha.chunks], task="document")
        budget -= len(ficha.chunks)
        await log_usage(db, "embeddings", AIUsage(model=model, input_tokens=sum(len(c.text) // 4 for c in ficha.chunks)))
        await db.execute(delete(CandidateChunk).where(CandidateChunk.candidate_id == cid))
        for chunk, vec in zip(ficha.chunks, vectors):
            db.add(CandidateChunk(id=uuid.uuid4(), candidate_id=cid, kind=chunk.kind, ordinal=chunk.ordinal,
                                  text=chunk.text, embedding=vec, model=model))
        await _upsert_index(db, cid, ficha, model)
        stats["reindexados"] += 1
        stats["fragmentos"] += len(ficha.chunks)
    return stats


async def _upsert_index(db: AsyncSession, cid: uuid.UUID, ficha, model: str) -> None:
    now = datetime.now(timezone.utc)
    values = {"ficha_hash": ficha.ficha_hash, "model": model, "chunks": len(ficha.chunks),
              "injection_flags": ficha.injection_flags, "indexed_at": now}
    await db.execute(pg_insert(CandidateAiIndex).values(candidate_id=cid, **values)
                     .on_conflict_do_update(index_elements=["candidate_id"], set_=values))


# ── Perfil de la búsqueda ───────────────────────────────────────────────────────────────

@dataclass
class JobContext:
    job: JobPosting
    requirements: list[reqs.Requirement]
    job_hash: str
    req_vectors: dict[str, np.ndarray]
    required_skill_ids: set
    optional_skill_ids: set
    # Requisitos que salen del catálogo de habilidades (r1..rk, en el orden de `from_structured`):
    # si el candidato tiene la habilidad cargada, ese requisito es "sí" sin depender de la IA.
    skill_reqs: dict


async def job_context(db: AsyncSession, provider: AIProvider | None, job: JobPosting) -> JobContext:
    skill_rows = (await db.execute(
        select(Skill.id, Skill.name, JobPostingSkill.is_required)
        .join(JobPostingSkill, JobPostingSkill.skill_id == Skill.id)
        .where(JobPostingSkill.job_posting_id == job.id, Skill.category == "technical")
        # Orden fijo: los ids r1..rk de los requisitos salen de acá y tienen que ser los mismos
        # en cada corrida (sin ORDER BY, Postgres puede devolverlos en otro orden).
        .order_by(Skill.name, Skill.id)
    )).all()
    technical = [(name, bool(req)) for _, name, req in skill_rows]
    h = reqs.job_hash(job.title, job.description or "", technical)
    profile = (await db.execute(select(JobAiProfile).where(JobAiProfile.job_id == job.id))).scalar_one_or_none()

    if profile is None or profile.job_hash != h or (provider is not None and not profile.extracted_with_ai):
        requirement_list, discarded, flags, with_ai, model = reqs.from_structured(technical), [], [], False, None
        if provider is not None and await budget_left(db):
            try:
                extracted = await reqs.extract(provider, title=job.title, description=job.description or "",
                                               technical_skills=technical, company_id=str(job.company_id))
                requirement_list, discarded, flags = extracted.requirements, extracted.discarded, extracted.injection_flags
                with_ai, model = True, settings.GEMINI_GENERATION_MODEL
                await log_usage(db, "requisitos", extracted.usage, company_id=job.company_id, job_id=job.id)
            except AIError as exc:
                logger.warning("ai_requisitos_fallo", job_id=str(job.id), error=str(exc)[:200])
        values = dict(job_hash=h, requirements=[r.__dict__ for r in requirement_list], discarded=discarded,
                      injection_flags=flags, extracted_with_ai=with_ai, model=model,
                      prompt_version=reqs.PROMPT_VERSION, extracted_at=datetime.now(timezone.utc))
        await db.execute(pg_insert(JobAiProfile).values(job_id=job.id, **values)
                         .on_conflict_do_update(index_elements=["job_id"], set_=values))
        await db.execute(delete(JobRequirementVector).where(JobRequirementVector.job_id == job.id))
        if provider is not None and requirement_list:
            try:
                vecs = await provider.embed([r.texto for r in requirement_list], task="query")
                for r, v in zip(requirement_list, vecs):
                    db.add(JobRequirementVector(id=uuid.uuid4(), job_id=job.id, req_id=r.id, text=r.texto,
                                                embedding=v, model=settings.GEMINI_EMBEDDING_MODEL))
            except AIError as exc:
                logger.warning("ai_vectores_requisitos_fallo", job_id=str(job.id), error=str(exc)[:200])
        await db.flush()
        stored = requirement_list
    else:
        stored = [reqs.Requirement(**r) for r in profile.requirements]

    vec_rows = (await db.execute(
        select(JobRequirementVector.req_id, JobRequirementVector.embedding)
        .where(JobRequirementVector.job_id == job.id, JobRequirementVector.model == settings.GEMINI_EMBEDDING_MODEL)
    )).all()
    return JobContext(
        job=job, requirements=stored, job_hash=reqs.requirements_hash(h, stored),
        req_vectors={rid: np.asarray(v, dtype=np.float32) for rid, v in vec_rows},
        required_skill_ids={sid for sid, _, r in skill_rows if r},
        optional_skill_ids={sid for sid, _, r in skill_rows if not r},
        skill_reqs={f"r{i}": sid for i, (sid, _, _) in enumerate(skill_rows, start=1)},
    )


# ── Recomendados ────────────────────────────────────────────────────────────────────────

async def _universe(db: AsyncSession, job: JobPosting) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    applicants = list((await db.execute(
        select(Application.candidate_id).where(Application.job_posting_id == job.id, Application.deleted_at.is_(None))
    )).scalars().all())
    talent = list((await db.execute(
        select(CandidateProfile.id).where(
            CandidateProfile.visible_in_talent_pool.is_(True), CandidateProfile.deleted_at.is_(None),
            CandidateProfile.ai_opt_out_at.is_(None), accepted_ai_terms(CandidateProfile.user_id),
            CandidateProfile.id.notin_(applicants) if applicants else true(),
        )
    )).scalars().all())
    return applicants, talent


async def _chunks_for(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[tuple[str, str, np.ndarray]]]:
    rows = (await db.execute(
        select(CandidateChunk.candidate_id, CandidateChunk.kind, CandidateChunk.ordinal, CandidateChunk.text,
               CandidateChunk.embedding)
        .where(CandidateChunk.candidate_id.in_(ids), CandidateChunk.model == settings.GEMINI_EMBEDDING_MODEL)
    )).all()
    out: dict = {}
    for cid, kind, ordinal, text, emb in rows:
        out.setdefault(cid, []).append((f"{kind}{ordinal}", text, np.asarray(emb, dtype=np.float32)))
    return out


def with_base_fragments(chunks: list, chosen: list[int], limit: int) -> list[int]:
    """El perfil (zona, disponibilidad, movilidad) y la formación van siempre al Evaluador: por
    parecido solían quedar afuera y el requisito salía «sin datos»."""
    base = [i for i, c in enumerate(chunks) if c[0] in ("perfil0", "formacion0")]
    rest = [i for i in (chosen or range(len(chunks))) if i not in base]
    return (base + rest)[:limit]


def rerank_candidates(applicants_ranked: list, talent_ranked: list, talent_top: int = RERANK_TOP_TALENT) -> set:
    """Quiénes pasan por la IA: los mejores 20 postulantes y, de la Base, sólo los que la empresa
    puede ver (`talent_top`: 3 sin pack, 10 con pack; cada lista ya viene ordenada por puntaje
    híbrido). Ahorro (25/11/2026): antes se evaluaban 10 de la Base aunque la empresa viera 3, y
    los lugares libres de un grupo pasaban al otro; eso era gasto que nadie veía."""
    return set(applicants_ranked[:RERANK_TOP_APPLICANTS]) | set(talent_ranked[:max(0, talent_top)])


async def talent_visible_count(db: AsyncSession, company_id) -> int:
    """Cuántos perfiles de la Base ve la empresa por búsqueda (el mismo corte que la pantalla)."""
    from app.models.payment import TalentCreditPack, TalentPackStatus

    has_pack = (await db.execute(
        select(func.count()).select_from(TalentCreditPack).where(
            TalentCreditPack.company_id == company_id, TalentCreditPack.status == TalentPackStatus.active.value)
    )).scalar_one()
    return settings.RECS_TALENT_PACK_COUNT if has_pack else settings.RECS_TALENT_FREE_COUNT


def _calls(stats: dict) -> int:
    """Llamadas de texto de esta corrida (Evaluador y Revisor, buenas o fallidas): el tope por corrida
    (`AI_MAX_RERANKS_PER_RUN`) es de llamadas, porque una respuesta que no sirve igual se pagó."""
    return stats["rerank"] + stats["fallidos"] + stats["revisiones"] + stats["revisiones_fallidas"]


def _with_skills(req_evals: list[dict], ctx: "JobContext", skill_ids) -> list[dict]:
    """Un requisito que es una habilidad que el candidato tiene cargada cuenta como "si"."""
    return [{**e, "verdict": "si"} if ctx.skill_reqs.get(e["req_id"]) in skill_ids else e for e in req_evals]


def _score(row: dict, req_evals: list[dict]) -> int:
    if req_evals:
        req_score, failed = scoring.requirements_score([scoring.RequirementEval(**e) for e in req_evals])
    else:
        req_score, failed = None, False
    return scoring.final_score(row["hybrid"], row["semantic_pct"], req_score, failed)


def _semantic(ctx: JobContext, chunks: list[tuple[str, str, np.ndarray]]) -> tuple[float | None, dict[str, list[int]]]:
    """Promedio, sobre los requisitos, del mejor coseno entre los fragmentos (vectores de norma 1)."""
    if not ctx.req_vectors or not chunks:
        return None, {}
    matrix = np.stack([c[2] for c in chunks])
    best, top = [], {}
    for rid, vec in ctx.req_vectors.items():
        sims = matrix @ vec
        best.append(float(sims.max()))
        top[rid] = list(np.argsort(-sims)[:FRAGMENTS_PER_REQUIREMENT])
    return float(np.mean(best)), top


async def compute_recommendations(
    db: AsyncSession, provider: AIProvider | None, job: JobPosting, *, rerank_enabled: bool,
    service_tier: str = "standard", max_reranks: int | None = None, reason: str | None = None,
) -> dict[str, int]:
    """Recalcula los recomendados de una búsqueda. No commitea.

    `max_reranks`: tope de llamadas de rerank de esta corrida (por defecto
    `AI_MAX_RERANKS_PER_RUN`). Lo que no entra queda `skipped_limit` y `stats["tope"] = 1`.
    `reason`: para el registro de actividad (noche, aprobada, postulacion, manual, empresa). Sin
    motivo, la corrida sin rerank se anota como "noche"."""
    from app.services.ai import activity

    if max_reranks is None:
        max_reranks = settings.AI_MAX_RERANKS_PER_RUN
    mark = activity.cost_mark(db)
    stats = await _compute_recommendations(db, provider, job, rerank_enabled=rerank_enabled,
                                           service_tier=service_tier, max_reranks=max_reranks)
    await activity.log_activity(
        db, activity.KIND_RECOMPUTE, job_id=job.id, company_id=job.company_id,
        detail={"motivo": reason or ("noche" if not rerank_enabled else "otro"), "candidatos": stats["universo"],
                "guardados": stats["guardados"], "reranks": stats["rerank"], "reutilizados": stats["reutilizados"],
                "fallidos": stats["fallidos"], "tope": stats["tope"], "revisiones": stats["revisiones"],
                "degradados": stats["degradados"], "items": stats["items"],
                "items_revisados": stats["items_revisados"], "cambios_revisor": stats["cambios_revisor"],
                "cuota_dia": stats["cuota_dia"]},
        cost_usd=activity.cost_since(db, mark), alert=bool(stats["fallidos"]),
    )
    return stats


async def _compute_recommendations(
    db: AsyncSession, provider: AIProvider | None, job: JobPosting, *, rerank_enabled: bool,
    service_tier: str, max_reranks: int,
) -> dict[str, int]:
    ctx = await job_context(db, provider, job)
    applicants, talent = await _universe(db, job)
    universe = applicants + talent
    data = await load_candidates(db, universe)
    chunks = await _chunks_for(db, list(data))
    index = {r.candidate_id: r for r in (await db.execute(
        select(CandidateAiIndex).where(CandidateAiIndex.candidate_id.in_(list(data)))
    )).scalars().all()}
    existing = {r.candidate_id: r for r in (await db.execute(
        select(JobRecommendation).where(JobRecommendation.job_id == job.id)
    )).scalars().all()}

    modality = str(getattr(job.modality, "value", job.modality))
    min_level = str(getattr(job.min_education_level, "value", job.min_education_level)) if job.min_education_level else None
    rows: dict[uuid.UUID, dict] = {}
    raw_sem: dict[uuid.UUID, float] = {}
    tops: dict[uuid.UUID, dict] = {}
    # Zonas por slug (la tabla de cercanía, services/zonas.py): el catálogo se lee una vez por corrida.
    zone_slugs = await zonas.slugs_por_id(db)
    job_zone_slug = zone_slugs.get(job.zone_id) if job.zone_id else None
    for cid, (cdata, skill_ids, zone_id, modalities) in data.items():
        months = scoring.experience_months([(e.start, e.end) for e in cdata.experiences])
        criteria = scoring.job_criteria(
            candidate_skill_ids=skill_ids, required_skill_ids=ctx.required_skill_ids,
            optional_skill_ids=ctx.optional_skill_ids,
            experience_months_=months, min_experience_years=job.min_experience_years,
            educations=[(e.level, e.status) for e in cdata.educations], min_education_level=min_level,
            candidate_zone_slug=zone_slugs.get(zone_id) if zone_id else None, job_zone_slug=job_zone_slug,
            candidate_modalities=modalities, job_modality=modality,
        )
        h = scoring.hybrid_score(criteria)
        sem, top = _semantic(ctx, chunks.get(cid, []))
        if sem is not None:
            raw_sem[cid] = sem
        tops[cid] = top
        rows[cid] = {"hybrid": h, "source": "applicant" if cid in applicants else "talent"}

    pct = scoring.percentiles(raw_sem)
    for cid, row in rows.items():
        row["semantic_pct"] = pct.get(cid)
        row["score"] = scoring.final_score(row["hybrid"], row["semantic_pct"], None, False)

    # Base de Talento: sólo los mejores por híbrido pasan a recomendados (no se guarda a toda la base).
    talent_ranked = sorted((c for c in rows if rows[c]["source"] == "talent"), key=lambda c: -rows[c]["score"])
    # Sólo los postulantes que se cargaron: quien se opuso a la IA (o tiene el perfil borrado) no
    # tiene fila y queda sin puntaje, no rompe la vuelta.
    kept_talent = talent_ranked[:TALENT_POOL_CONSIDERED]
    keep = {c for c in applicants if c in rows} | set(kept_talent)
    rerank_pool = rerank_candidates(
        sorted((c for c in applicants if c in rows), key=lambda c: -rows[c]["score"]), kept_talent,
        talent_top=await talent_visible_count(db, job.company_id))

    stats = {"universo": len(universe), "guardados": 0, "rerank": 0, "reutilizados": 0, "fallidos": 0, "tope": 0,
             "revisiones": 0, "revisiones_fallidas": 0, "degradados": 0, "items": 0,
             "items_revisados": 0, "cambios_revisor": 0, "cuota_dia": 0}
    can_rerank = rerank_enabled and provider is not None and bool(ctx.requirements)
    # El gasto del día se lee una vez y se le suma lo que gasta esta vuelta (antes era una suma
    # sobre ai_usage_log por candidato).
    spent_start = await spent_today(db) if can_rerank else 0.0
    budget_today = await daily_budget(db) if can_rerank else 0.0
    cost_start = cost_mark_of(db)
    for cid in keep:
        row, prev, idx = rows[cid], existing.get(cid), index.get(cid)
        cdata = data[cid][0]
        ficha_hash = idx.ficha_hash if idx else None
        req_evals, evidence, reasons, status = [], {}, [], "none"
        version, model_used = None, None
        fresh = False   # evaluado en esta vuelta: los motivos se rearman con la habilidad cargada

        same_inputs = prev is not None and prev.rerank_status == "done" and prev.job_hash == ctx.job_hash \
            and prev.ficha_hash == ficha_hash and prev.prompt_version in rerank.VERSIONES.values()
        if same_inputs:
            req_evals, evidence, reasons, status = prev.req_evals, prev.evidence, prev.reasons, "done"
            version, model_used = prev.prompt_version, prev.model
            stats["reutilizados"] += 1
        elif can_rerank and cid in rerank_pool:
            if idx is not None and idx.injection_flags:
                status = "skipped_injection"
            elif _calls(stats) >= max_reranks:
                status = "skipped_limit"
                stats["tope"] = 1
            elif spent_start + float(cost_mark_of(db) - cost_start) >= budget_today:
                status = "skipped_budget"
            elif not chunks.get(cid):
                status = "no_index"
            else:
                cand_chunks = chunks[cid]
                chosen = []
                for rid in [r.id for r in ctx.requirements]:
                    for i in tops[cid].get(rid, []):
                        if i not in chosen:
                            chosen.append(i)
                chosen = with_base_fragments(cand_chunks, chosen, MAX_FRAGMENTS)
                fragments = [rerank.Fragment(f"f{n + 1}", cand_chunks[i][1]) for n, i in enumerate(chosen)]
                ref = "#" + hashlib.sha256(f"{job.id}:{cid}".encode()).hexdigest()[:6].upper()
                ask = dict(
                    ref=ref, requirements=ctx.requirements, fragments=fragments,
                    forbidden_names=[*(e.company_name or "" for e in cdata.experiences),
                                     *(e.institution or "" for e in cdata.educations)],
                    blind=row["source"] == "talent", company_id=str(job.company_id), service_tier=service_tier,
                )
                try:
                    res = await rerank.rerank_one(provider, agente="evaluador", **ask)
                    await log_usage(db, "evaluador", res.usage, company_id=job.company_id, job_id=job.id,
                                    flex=service_tier == "flex")
                    req_evals = [e.__dict__ for e in res.evals]
                    evidence, reasons, status = res.evidence, res.reasons, "done"
                    version, model_used, fresh = rerank.VERSIONES["evaluador"], settings.GEMINI_GENERATION_MODEL, True
                    stats["rerank"] += 1
                    stats["items"] += len(res.evals)
                    stats["degradados"] += res.degraded
                except (AIError, ValueError) as exc:
                    status = "failed"
                    stats["fallidos"] += 1
                    logger.warning("ai_rerank_fallo", job_id=str(job.id), error=str(exc)[:200])
                    if getattr(exc, "quota_day", False):
                        # Cuota del día agotada: el resto de la tanda fallaría igual. Se corta y
                        # la vuelta siguiente (10 min) o el día siguiente lo retoma.
                        can_rerank = False
                        stats["cuota_dia"] = 1

                # Revisor: segunda opinión, con el modelo mejor, solo si quedó cerca del corte.
                if fresh:
                    provisional = _score(row, _with_skills(req_evals, ctx, data[cid][1]))
                    within_budget = spent_start + float(cost_mark_of(db) - cost_start) < budget_today
                    if REVIEW_MIN <= provisional <= REVIEW_MAX and within_budget and _calls(stats) < max_reranks:
                        try:
                            rev = await rerank.rerank_one(provider, agente="revisor", **ask)
                            await log_usage(db, "revisor", rev.usage, company_id=job.company_id, job_id=job.id,
                                            flex=service_tier == "flex")
                            # Cuánto discrepa el Revisor del Evaluador (alerta de la pestaña Agentes):
                            # si cambia mucho, el Evaluador es flojo para esta franja.
                            antes = {e["req_id"]: e["verdict"] for e in req_evals}
                            stats["items_revisados"] += len(rev.evals)
                            stats["cambios_revisor"] += sum(
                                1 for e in rev.evals if antes.get(e.req_id) not in (None, e.verdict))
                            req_evals = [e.__dict__ for e in rev.evals]
                            evidence, reasons = rev.evidence, rev.reasons
                            version, model_used = rerank.VERSIONES["revisor"], settings.GEMINI_REVIEW_MODEL
                            stats["revisiones"] += 1
                            stats["degradados"] += rev.degraded
                        except (AIError, ValueError) as exc:
                            # Queda lo del Evaluador, que ya era válido.
                            stats["revisiones_fallidas"] += 1
                            logger.warning("ai_revisor_fallo", job_id=str(job.id), error=str(exc)[:200])

        if req_evals:
            req_evals = _with_skills(req_evals, ctx, data[cid][1])
            if fresh:
                # Los motivos los arma el código desde lo validado: que reflejen la habilidad cargada.
                evals = [scoring.RequirementEval(**e) for e in req_evals]
                reasons = rerank.reasons_from_evals(evals, {r.id: r for r in ctx.requirements})
        final = _score(row, req_evals)
        # Con la IA evaluando, quien todavía no pasó por el Evaluador no puede figurar como
        # «recomendado»: con sólo el puntaje híbrido quedaba por encima de los ya evaluados.
        if rerank_enabled and provider is not None and ctx.requirements and status != "done":
            final = min(final, scoring.UNEVALUATED_CAP)
        values = dict(
            source=row["source"], hybrid_fit=row["hybrid"].fit, coverage=row["hybrid"].coverage,
            semantic_pct=row["semantic_pct"], criteria=row["hybrid"].criteria, req_evals=req_evals,
            evidence=evidence, reasons=reasons, final_score=final, rerank_status=status, job_hash=ctx.job_hash,
            ficha_hash=ficha_hash, prompt_version=version if status == "done" else None,
            weights_version=scoring.WEIGHTS_VERSION, model=model_used if status == "done" else None,
            computed_at=datetime.now(timezone.utc),
        )
        await db.execute(pg_insert(JobRecommendation).values(id=uuid.uuid4(), job_id=job.id, candidate_id=cid, **values)
                         .on_conflict_do_update(constraint="uq_job_recommendations_job_candidate", set_=values))
        stats["guardados"] += 1

    # Los de la Base de Talento que ya no están entre los mejores salen de la lista, salvo los que la
    # empresa votó: ese 👍/👎 es el set de evaluación y se perdía.
    stale = [c for c, r in existing.items() if r.source == "talent" and c not in keep and r.feedback is None]
    if stale:
        await db.execute(delete(JobRecommendation).where(JobRecommendation.job_id == job.id,
                                                         JobRecommendation.candidate_id.in_(stale)))
    return stats


# ── CV ──────────────────────────────────────────────────────────────────────────────────

EXTRACT_TIMEOUT_SECONDS = 75   # incluye el OCR de un CV escaneado


async def refresh_cv_text(db: AsyncSession, candidate: CandidateProfile, email: str | None, fetch) -> str:
    """Extrae y redacta el CV si cambió la URL. `fetch(url) -> bytes` lo inyecta el que llama
    (Cloudinary firmado en producción, un doble en los tests). No commitea. Devuelve el estado."""
    from app.services.ai import activity
    from app.services.ai.ingest import extract_cv_text
    from app.services.ai.redact import leaks, redact

    if candidate.ai_opt_out_at is not None:
        # Se opuso a la IA: el CV no se lee, venga de donde venga el pedido.
        await db.execute(delete(CandidateCvText).where(CandidateCvText.candidate_id == candidate.id))
        return "oposicion"
    if not candidate.cv_file_url:
        await db.execute(delete(CandidateCvText).where(CandidateCvText.candidate_id == candidate.id))
        return "sin_cv"
    source_hash = hashlib.sha256(candidate.cv_file_url.encode()).hexdigest()
    prev = (await db.execute(select(CandidateCvText).where(CandidateCvText.candidate_id == candidate.id))).scalar_one_or_none()
    if prev is not None and prev.source_hash == source_hash:
        return prev.status
    try:
        data = await fetch(candidate.cv_file_url)
        extraction = await asyncio.wait_for(asyncio.to_thread(extract_cv_text, data), EXTRACT_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        status, text, stats, notes = "failed", None, {}, ["la extracción tardó demasiado"]
    except Exception as exc:
        status, text, stats, notes = "failed", None, {}, [f"no se pudo descargar: {type(exc).__name__}"]
    else:
        status, notes = extraction.status, extraction.notes
        if status == "ok":
            known = dict(known_names=[candidate.first_name, candidate.last_name,
                                      f"{candidate.first_name} {candidate.last_name}"],
                         known_phones=[candidate.phone or ""], known_emails=[email or ""])
            r = redact(extraction.text, **known)
            text, stats = r.text, r.stats
        else:
            text, stats = None, {}
    values = dict(source_hash=source_hash, status=status, text=text, redaction_stats=stats, notes=notes,
                  extracted_at=datetime.now(timezone.utc))
    await db.execute(pg_insert(CandidateCvText).values(candidate_id=candidate.id, **values)
                     .on_conflict_do_update(index_elements=["candidate_id"], set_=values))
    # Registro para Talency: sólo el estado y conteos. Si después de anonimizar sigue apareciendo
    # un dato de la persona, es una alerta (se guarda cuántos, nunca cuáles).
    leaked = len(leaks(text, **known)) if text else 0
    await activity.log_activity(
        db, activity.KIND_CV_READ, candidate_id=candidate.id,
        detail={"estado": status, "datos_tapados": sum(v for v in (stats or {}).values() if isinstance(v, int)),
                "fugas": leaked},
        alert=leaked > 0 or status == "failed",
    )
    return status


# ── Utilidades para las tareas programadas ──────────────────────────────────────────────

async def candidates_needing_index(db: AsyncSession, limit: int) -> list[uuid.UUID]:
    """Sin índice, o con el perfil o el CV cambiados después de indexar."""
    rows = (await db.execute(
        select(CandidateProfile.id)
        .outerjoin(CandidateAiIndex, CandidateAiIndex.candidate_id == CandidateProfile.id)
        .where(
            CandidateProfile.deleted_at.is_(None), CandidateProfile.ai_opt_out_at.is_(None),
            accepted_ai_terms(CandidateProfile.user_id),
            (CandidateAiIndex.candidate_id.is_(None))
            | (CandidateProfile.updated_at > CandidateAiIndex.indexed_at)
            | (CandidateProfile.cv_uploaded_at > CandidateAiIndex.indexed_at),
        )
        .order_by(CandidateProfile.updated_at.desc())
        .limit(limit)
    )).scalars().all()
    return list(rows)


def week_ago(now: datetime | None = None) -> datetime:
    return (now or datetime.now(timezone.utc)) - timedelta(days=7)
