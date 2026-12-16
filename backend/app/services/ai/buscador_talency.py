"""«Buscá con IA» del admin (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §3).

Talency escribe a quién busca («técnico electrónico con experiencia en reparación de placas») y
el sistema ordena toda la base, no solo a quienes se postularon. Tres pasos, de barato a caro:

1. **Requisitos** (agente Requisitos, sin datos personales: la frase pasa por `scrub_contacto`;
   puede ir por la clave gratis). Se guardan con sus vectores en `talent_searches`: la misma frase
   no se paga dos veces.
2. **Parecido y texto** (sin llamadas por candidato): pgvector compara cada requisito con los
   fragmentos indexados de cada perfil, y en paralelo se busca la frase en el perfil y el texto del CV
   de **toda la base** (también quien se opuso a la IA o todavía no está indexado). Es el buscador
   general de Talency (pedido de Eugenia, 16/12/2026).
3. **Evaluador**, solo cuando Talency aprieta «Evaluar con IA» y sobre los primeros 20: mismo
   agente y mismos controles que en Recomendados (cita literal, sin nombres). Clave paga. Con
   tope de gasto del día y caché por (frase, candidato, ficha).

La IA no cambia nada ni le escribe a nadie: ordena una lista que mira Talency.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.legal import accepted_ai_terms
from app.integrations.gemini_client import AIError, AIProvider
from app.models.ai import CandidateAiIndex, CandidateChunk, TalentSearch, TalentSearchEval
from app.models.candidate import CandidateProfile
from app.services.applicant_search import condiciones_texto
from app.services.ai import requirements as reqs
from app.services.ai import rerank, scoring
from app.services.ai.pipeline import budget_left, load_candidates, log_usage
from app.services.ai.redact import scrub_contacto
from app.services.job_search import normalize_text

logger = structlog.get_logger("app.services.ai.buscador_talency")

MAX_RESULTADOS = 200
MAX_EVALUAR = 20
FRAGMENTOS_POR_REQUISITO = 2
MAX_FRAGMENTOS = 8
RETENCION = timedelta(days=30)


def query_hash(frase: str) -> str:
    return hashlib.sha256(f"{reqs.PROMPT_VERSION}|{normalize_text(frase)}".encode()).hexdigest()


def elegibles():
    """Perfiles que pueden pasar por la IA: los mismos que indexa el Lector de CV."""
    return and_(CandidateProfile.deleted_at.is_(None), CandidateProfile.ai_opt_out_at.is_(None),
                accepted_ai_terms(CandidateProfile.user_id))


async def interpretar(db: AsyncSession, provider: AIProvider, frase: str) -> TalentSearch:
    """Requisitos y vectores de la frase (de la caché si ya se pidió). No commitea."""
    frase = scrub_contacto(frase.strip(), edad=True)[:1000]
    h = query_hash(frase)
    guardada = await db.get(TalentSearch, h)
    if guardada is not None and guardada.vectors:
        return guardada

    requisitos, descartados, con_ia = [], [], False
    if await budget_left(db):
        try:
            ext = await reqs.extract(provider, title="Búsqueda de Talency", description=frase,
                                     technical_skills=[], company_id=None)
            requisitos, descartados, con_ia = ext.requirements, ext.discarded, True
            await log_usage(db, "requisitos", ext.usage)
        except AIError as exc:
            logger.warning("buscador_talency_requisitos_fallo", error=str(exc)[:200])
    if not requisitos:
        # Sin IA (o sin nada útil): la frase entera es el único requisito.
        requisitos = [reqs.Requirement(id="r1", texto=frase[:300], tipo="deseable", categoria="otro")]
    vectores: dict[str, list[float]] = {}
    try:
        vecs = await provider.embed([r.texto for r in requisitos], task="query")
        vectores = {r.id: list(map(float, v)) for r, v in zip(requisitos, vecs)}
    except AIError as exc:
        logger.warning("buscador_talency_vectores_fallo", error=str(exc)[:200])

    values = dict(phrase=frase, requirements=[r.__dict__ for r in requisitos], discarded=descartados,
                  vectors=vectores, extracted_with_ai=con_ia, created_at=datetime.now(timezone.utc))
    await db.execute(pg_insert(TalentSearch).values(query_hash=h, **values)
                     .on_conflict_do_update(index_elements=["query_hash"], set_=values))
    await db.flush()
    return await db.get(TalentSearch, h, populate_existing=True)


def _filtros(zone_id: uuid.UUID | None, con_cv: bool) -> list:
    out = [CandidateProfile.deleted_at.is_(None)]
    if zone_id is not None:
        out.append(CandidateProfile.location_zone_id == zone_id)
    if con_cv:
        out.append(CandidateProfile.cv_file_url.is_not(None))
    return out


async def _parecidos(db: AsyncSession, busqueda: TalentSearch, filtros: list) -> dict[uuid.UUID, float]:
    """Promedio, sobre los requisitos, del mejor coseno entre los fragmentos de cada perfil. Un
    requisito sin ningún fragmento parecido suma 0."""
    if not busqueda.vectors:
        return {}
    modelo = settings.GEMINI_EMBEDDING_MODEL
    suma: dict[uuid.UUID, float] = {}
    for vec in busqueda.vectors.values():
        sim = (1 - CandidateChunk.embedding.cosine_distance(vec))
        filas = (await db.execute(
            select(CandidateChunk.candidate_id, func.max(sim))
            .join(CandidateProfile, CandidateProfile.id == CandidateChunk.candidate_id)
            .where(CandidateChunk.model == modelo, elegibles(), *filtros)
            .group_by(CandidateChunk.candidate_id)
        )).all()
        for cid, s in filas:
            suma[cid] = suma.get(cid, 0.0) + float(s)
    return {cid: s / len(busqueda.vectors) for cid, s in suma.items()}


async def ranking(db: AsyncSession, busqueda: TalentSearch, *, zone_id: uuid.UUID | None = None,
                  con_cv: bool = False, limit: int = MAX_RESULTADOS) -> tuple[list[dict], int]:
    """(perfiles ordenados, cuántos nombran la frase en toda la base). Primero los que la nombran
    en el perfil o el CV, ordenados por parecido; después los parecidos por IA."""
    filtros = _filtros(zone_id, con_cv)
    sims = await _parecidos(db, busqueda, filtros)
    condiciones = condiciones_texto(busqueda.phrase, en_cv=True)
    texto = set((await db.execute(
        select(CandidateProfile.id).where(*filtros, *condiciones)
        .order_by(CandidateProfile.created_at.desc(), CandidateProfile.id))).scalars().all()) if condiciones else set()
    orden = sorted(set(sims) | texto, key=lambda c: (c not in texto, -sims.get(c, -1.0), str(c)))
    return ([{"candidate_id": c, "similarity": round(sims[c], 4) if c in sims else None, "in_text": c in texto}
             for c in orden[:limit]], len(texto))


async def evaluar(db: AsyncSession, provider: AIProvider, busqueda: TalentSearch,
                  candidate_ids: list[uuid.UUID]) -> dict[uuid.UUID, TalentSearchEval]:
    """Evaluador sobre los primeros `MAX_EVALUAR` (los que sigan siendo elegibles). Commitea por
    candidato, para no perder lo ya pagado si algo falla en el medio."""
    requisitos = [reqs.Requirement(**r) for r in busqueda.requirements]
    ids = list(dict.fromkeys(candidate_ids))[:MAX_EVALUAR]
    ids = list((await db.execute(select(CandidateProfile.id).where(CandidateProfile.id.in_(ids), elegibles())))
               .scalars().all()) if ids else []
    indices = {i.candidate_id: i for i in (await db.execute(
        select(CandidateAiIndex).where(CandidateAiIndex.candidate_id.in_(ids)))).scalars().all()} if ids else {}
    previas = {e.candidate_id: e for e in (await db.execute(select(TalentSearchEval).where(
        TalentSearchEval.query_hash == busqueda.query_hash, TalentSearchEval.candidate_id.in_(ids)))).scalars().all()} \
        if ids else {}
    datos = await load_candidates(db, ids)
    salida: dict[uuid.UUID, TalentSearchEval] = {}
    for cid in ids:
        idx = indices.get(cid)
        ficha = idx.ficha_hash if idx else None
        prev = previas.get(cid)
        if prev is not None and prev.status == "done" and prev.ficha_hash == ficha:
            salida[cid] = prev
            continue
        if not await budget_left(db):
            break
        status, evals, evidencia, motivos, puntaje = "no_index", [], {}, [], None
        if idx is not None and idx.injection_flags:
            status = "skipped_injection"
        elif idx is not None and requisitos:
            fragmentos = await _fragmentos(db, cid, busqueda)
            if fragmentos:
                cdata = datos.get(cid, (None,))[0]
                prohibidos = ([e.company_name or "" for e in cdata.experiences]
                              + [e.institution or "" for e in cdata.educations]) if cdata else []
                ref = "#" + hashlib.sha256(f"{busqueda.query_hash}:{cid}".encode()).hexdigest()[:6].upper()
                try:
                    res = await rerank.rerank_one(provider, agente="evaluador", ref=ref, requirements=requisitos,
                                                  fragments=fragmentos, forbidden_names=prohibidos, blind=True,
                                                  company_id=None)
                    await log_usage(db, "evaluador", res.usage)
                    evals = [e.__dict__ for e in res.evals]
                    evidencia, motivos, status = res.evidence, res.reasons, "done"
                    nota, _ = scoring.requirements_score(res.evals)
                    puntaje = round(100 * nota) if nota is not None else None
                except (AIError, ValueError) as exc:
                    status = "failed"
                    logger.warning("buscador_talency_evaluador_fallo", error=str(exc)[:200])
                    if getattr(exc, "quota_day", False):
                        break
        values = dict(ficha_hash=ficha, status=status, req_evals=evals, evidence=evidencia, reasons=motivos,
                      score=puntaje, created_at=datetime.now(timezone.utc))
        await db.execute(pg_insert(TalentSearchEval).values(id=uuid.uuid4(), query_hash=busqueda.query_hash,
                                                            candidate_id=cid, **values)
                         .on_conflict_do_update(constraint="uq_talent_search_evals_query_candidate", set_=values))
        await db.commit()
    for e in (await db.execute(select(TalentSearchEval).where(
            TalentSearchEval.query_hash == busqueda.query_hash, TalentSearchEval.candidate_id.in_(ids)))).scalars().all() \
            if ids else []:
        salida[e.candidate_id] = e
    return salida


async def _fragmentos(db: AsyncSession, cid: uuid.UUID, busqueda: TalentSearch) -> list[rerank.Fragment]:
    """Los fragmentos del perfil más parecidos a cada requisito (como en Recomendados)."""
    # El perfil y la formación van siempre (como en Recomendados).
    elegidos: list[str] = list((await db.execute(
        select(CandidateChunk.text).where(
            CandidateChunk.candidate_id == cid, CandidateChunk.model == settings.GEMINI_EMBEDDING_MODEL,
            CandidateChunk.kind.in_(("perfil", "formacion")))
        .order_by(CandidateChunk.kind.desc()))).scalars().all())
    for vec in busqueda.vectors.values():
        filas = (await db.execute(
            select(CandidateChunk.text).where(CandidateChunk.candidate_id == cid,
                                              CandidateChunk.model == settings.GEMINI_EMBEDDING_MODEL)
            .order_by(CandidateChunk.embedding.cosine_distance(vec)).limit(FRAGMENTOS_POR_REQUISITO)
        )).scalars().all()
        for t in filas:
            if t not in elegidos:
                elegidos.append(t)
    return [rerank.Fragment(f"f{n + 1}", t) for n, t in enumerate(elegidos[:MAX_FRAGMENTOS])]


async def purgar_viejas(db: AsyncSession, now: datetime | None = None) -> int:
    """Retención: 30 días (las evaluaciones se van en cascada). No commitea."""
    corte = (now or datetime.now(timezone.utc)) - RETENCION
    res = await db.execute(delete(TalentSearch).where(TalentSearch.created_at < corte))
    return res.rowcount or 0
