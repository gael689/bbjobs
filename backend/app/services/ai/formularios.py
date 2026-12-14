"""Calificador de formularios (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §2.3).

Las preguntas de opción las puntúa el código (`services/forms.py`). Acá van las de texto:

- Qué entra al modelo: los requisitos de la búsqueda (los del agente Requisitos, si ya los sacó),
  cada pregunta con su "qué se busca" y la respuesta **sin datos de contacto ni el nombre de quien
  responde** (`redact`). Nunca el perfil, la edad, el mail ni nada más.
- Qué sale: por pregunta, un veredicto y una cita literal de la respuesta. El código valida la cita
  (si no aparece tal cual, "cumple"/"parcial" se bajan a "no_cumple") y **calcula el puntaje**.
- Va por la clave paga (son datos de una persona): la feature `formularios` no está en
  `GEMINI_FREE_FEATURES`.
- Sólo con la casilla de IA marcada en el formulario y sin oposición a la IA en Mi cuenta
  (`forms.estado_ia_inicial`). La IA no cambia el estado de nada ni manda mensajes.
- Una respuesta con texto que parece una instrucción para la IA no se manda: queda para leer a mano.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from typing import Literal

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.gemini_client import AIError, AIProvider
from app.models.ai import JobAiProfile
from app.models.candidate import CandidateProfile
from app.models.forms import TIPOS_TEXTO, JobForm, JobFormAnswer, JobFormQuestion, JobFormResponse
from app.models.job import JobPosting
from app.models.settings import SettingKey
from app.services.ai import activity, agentes
from app.services.ai.ingest import detect_injection, sanitize_text
from app.services.ai.pipeline import budget_left, log_usage
from app.services.ai.redact import redact, scrub_contacto
from app.services.ai.rerank import _norm
from app.services.settings import get_setting

logger = structlog.get_logger("app.services.ai.formularios")

FEATURE = "formularios"
VERSION = agentes.version("calificador_formularios")
SYSTEM = agentes.instrucciones("calificador_formularios")
MIN_CITA = 8
MAX_RESPUESTA = 2500
BATCH = 20
NOTA = {"cumple": 1.0, "parcial": 0.5, "no_cumple": 0.0, "no_responde": 0.0}

Veredicto = Literal["cumple", "parcial", "no_cumple", "no_responde"]


class ItemOut(BaseModel):
    pregunta: str = Field(max_length=10)
    veredicto: Veredicto
    cita: str = Field(default="", max_length=600)


class CalificacionOut(BaseModel):
    ref: str = Field(max_length=20)
    items: list[ItemOut] = Field(default_factory=list, max_length=40)


@dataclass
class Resultado:
    veredictos: dict[uuid.UUID, tuple[str, str | None]]   # pregunta → (veredicto, cita validada)
    puntaje: int | None


def version_de(preguntas: list[JobFormQuestion], requisitos: list[dict]) -> str:
    """Cambia si cambian las instrucciones, las preguntas de texto, sus guías o los requisitos:
    entonces hay que volver a evaluar."""
    raw = "\n".join([VERSION] + [f"{q.id}|{q.text}|{q.guide or ''}" for q in preguntas if q.kind in TIPOS_TEXTO]
                    + [r.get("texto", "") for r in requisitos])
    return f"{VERSION}#{hashlib.sha256(raw.encode()).hexdigest()[:8]}"


def armar_prompt(ref: str, puesto: str, requisitos: list[dict], preguntas: list[JobFormQuestion],
                 respuestas: dict[uuid.UUID, str]) -> tuple[str, dict[str, uuid.UUID]]:
    ids: dict[str, uuid.UUID] = {}
    lineas = [f"Referencia: {ref}", f"Puesto: {scrub_contacto(sanitize_text(puesto, 255))}"]
    if requisitos:
        lineas.append("Requisitos de la búsqueda:")
        lineas += [f"- {r.get('texto', '')}" for r in requisitos[:12]]
    lineas.append("<RESPUESTAS_NO_CONFIABLES>")
    n = 0
    for q in preguntas:
        if q.kind not in TIPOS_TEXTO:
            continue
        n += 1
        pid = f"p{n}"
        ids[pid] = q.id
        lineas.append(f"[{pid}] Pregunta: {sanitize_text(q.text, 1000)}")
        if q.guide:
            lineas.append(f"[{pid}] Qué se busca: {sanitize_text(q.guide, 1000)}")
        lineas.append(f"[{pid}] Respuesta: {respuestas.get(q.id) or '(vacía)'}")
    lineas.append("</RESPUESTAS_NO_CONFIABLES>")
    return "\n".join(lineas), ids


def validar(data: CalificacionOut, ref: str, ids: dict[str, uuid.UUID],
            respuestas: dict[uuid.UUID, str], preguntas: list[JobFormQuestion]) -> Resultado:
    if data.ref != ref:
        raise ValueError("referencia cambiada")
    veredictos: dict[uuid.UUID, tuple[str, str | None]] = {}
    for it in data.items:
        qid = ids.get(it.pregunta)
        if qid is None or qid in veredictos:
            continue
        texto = respuestas.get(qid) or ""
        cita = (it.cita or "").strip()
        veredicto = it.veredicto
        if not texto.strip():
            veredicto, cita = "no_responde", ""
        elif veredicto in ("cumple", "parcial"):
            if len(cita) < MIN_CITA or _norm(cita) not in _norm(texto):
                veredicto, cita = "no_cumple", ""     # sin cita literal no hay "cumple"
        else:
            cita = ""
        veredictos[qid] = (veredicto, cita or None)
    # Las preguntas de texto obligatorias sin veredicto cuentan como "no_responde" si están vacías;
    # si la IA no las devolvió, no entran al promedio.
    for q in preguntas:
        if q.kind in TIPOS_TEXTO and q.id not in veredictos and not (respuestas.get(q.id) or "").strip() and q.required:
            veredictos[q.id] = ("no_responde", None)
    notas = [NOTA[v] for v, _ in veredictos.values()]
    return Resultado(veredictos=veredictos, puntaje=round(100 * sum(notas) / len(notas)) if notas else None)


async def calificar(db: AsyncSession, provider: AIProvider, response: JobFormResponse) -> str:
    """Evalúa una respuesta pendiente. No commitea. Devuelve el `ai_status` final."""
    # La oposición a la IA se vuelve a mirar acá: la respuesta pudo asociarse a la cuenta después
    # de enviarse (a mano o por mail), con la oposición ya cargada.
    if response.candidate_id is not None:
        perfil_c = await db.get(CandidateProfile, response.candidate_id)
        if perfil_c is not None and perfil_c.ai_opt_out_at is not None:
            return "oposicion"
    form = await db.get(JobForm, response.form_id)
    job = await db.get(JobPosting, form.job_id) if form else None
    if form is None or job is None:
        return "error"
    preguntas = list((await db.execute(select(JobFormQuestion).where(JobFormQuestion.form_id == form.id)
                                       .order_by(JobFormQuestion.position))).scalars().all())
    perfil = await db.get(JobAiProfile, job.id)
    requisitos = list(perfil.requirements or []) if perfil else []
    answers = {a.question_id: a for a in (await db.execute(
        select(JobFormAnswer).where(JobFormAnswer.response_id == response.id))).scalars().all()}

    nombres = [p for p in response.name.split() if len(p) >= 3] + [response.name]
    respuestas: dict[uuid.UUID, str] = {}
    omitidas: set[uuid.UUID] = set()
    for q in preguntas:
        a = answers.get(q.id)
        if q.kind in TIPOS_TEXTO and a is not None and (a.text or "").strip():
            limpio = redact(sanitize_text(a.text, MAX_RESPUESTA), known_names=nombres,
                            known_phones=[response.whatsapp or ""], known_emails=[response.email]).text
            if limpio.strip():
                respuestas[q.id] = limpio
            else:
                # El tachado de datos personales se llevó todo: no se manda ni cuenta (sería
                # castigar a la persona por cómo funciona el tachado). Queda para leer a mano.
                omitidas.add(q.id)
    if any(detect_injection(t) for t in respuestas.values()):
        return "revisar_a_mano"
    preguntas = [q for q in preguntas if q.id not in omitidas]
    if not respuestas:
        return "sin_texto"      # nada escrito que mirar: no se gasta una llamada

    ref = "#" + hashlib.sha256(str(response.id).encode()).hexdigest()[:6]
    prompt, ids = armar_prompt(ref, job.title, requisitos, preguntas, respuestas)
    if not ids:
        return "sin_preguntas"
    try:
        res = await provider.generate_json(system=SYSTEM, prompt=prompt, model=CalificacionOut, feature=FEATURE,
                                           company_id=str(form.company_id) if form.company_id else None,
                                           max_output_tokens=1500)
    except AIError as exc:
        logger.warning("formularios_ia_error", error=str(exc)[:200])
        return "pendiente" if getattr(exc, "transient", False) else "error"
    mark = activity.cost_mark(db)
    await log_usage(db, FEATURE, res.usage, company_id=form.company_id, job_id=job.id)
    try:
        resultado = validar(res.data, ref, ids, respuestas, preguntas)
    except ValueError:
        return "error"
    for qid, (veredicto, cita) in resultado.veredictos.items():
        a = answers.get(qid)
        if a is not None:
            a.ai_verdict, a.ai_quote = veredicto, cita
    response.ai_score = resultado.puntaje
    response.ai_version = version_de(preguntas, requisitos)
    await activity.log_activity(db, activity.KIND_FORM, job_id=job.id, company_id=form.company_id,
                                detail={"preguntas": len(ids), "puntaje": resultado.puntaje},
                                cost_usd=activity.cost_since(db, mark))
    return "evaluada"


async def tick(db: AsyncSession, provider: AIProvider, limit: int = BATCH) -> dict:
    """Evalúa hasta `limit` respuestas pendientes, mientras quede presupuesto del día."""
    stats = {"evaluadas": 0, "otras": 0}
    if not await get_setting(db, SettingKey.formularios_ia_activa):
        return stats
    pendientes = (await db.execute(select(JobFormResponse).where(JobFormResponse.ai_status == "pendiente")
                                   .order_by(JobFormResponse.submitted_at).limit(limit))).scalars().all()
    for r in pendientes:
        if not await budget_left(db):
            break
        estado = await calificar(db, provider, r)
        if estado == "pendiente":      # error pasajero: se reintenta en la próxima vuelta
            break
        r.ai_status = estado
        await db.commit()
        stats["evaluadas" if estado == "evaluada" else "otras"] += 1
    return stats


async def reevaluar_si_cambio(db: AsyncSession, form: JobForm, preguntas: list[JobFormQuestion]) -> int:
    """Después de editar el formulario: si cambiaron las preguntas de texto o sus guías, las
    respuestas ya evaluadas vuelven a "pendiente". No commitea."""
    perfil = await db.get(JobAiProfile, form.job_id)
    nueva = version_de(preguntas, list(perfil.requirements or []) if perfil else [])
    res = await db.execute(update(JobFormResponse).where(
        JobFormResponse.form_id == form.id, JobFormResponse.ai_status.in_(("evaluada", "error")),
        JobFormResponse.ai_version.is_distinct_from(nueva)).values(ai_status="pendiente"))
    return res.rowcount or 0


async def purgar_candidato(db: AsyncSession, candidate_id: uuid.UUID) -> None:
    """Oposición a la IA: se borra lo que la IA dijo de sus respuestas. No commitea."""
    ids = select(JobFormResponse.id).where(JobFormResponse.candidate_id == candidate_id)
    await db.execute(update(JobFormAnswer).where(JobFormAnswer.response_id.in_(ids))
                     .values(ai_verdict=None, ai_quote=None))
    await db.execute(update(JobFormResponse).where(JobFormResponse.candidate_id == candidate_id)
                     .values(ai_score=None, ai_version=None, ai_status="oposicion"))


# ── Revisor de preguntas (sin IA) ───────────────────────────────────────────────────────

_PERSONALIDAD = re.compile(
    r"\bpersonalidad\b|\btemperamento\b|\bcar[aá]cter\b|\bintrovertid\w*|\bextrovertid\w*|\bpsicol[oó]gic\w*"
    r"|\bpsicot[eé]cnic\w*|\btest\s+de\b|\bsigno\b|\bzod[ií]aco\b|\bfortalezas\s+y\s+debilidades\b",
    re.IGNORECASE,
)


def revisar_preguntas(textos: list[str]) -> list[dict]:
    """Avisos (no bloqueos) para las preguntas que piden datos protegidos o miden personalidad.
    Plan §2.3: la persona decide; el aviso fijo del editor ya lo explica."""
    from app.services.ai.requirements import PROTECTED

    avisos = []
    for i, t in enumerate(textos):
        if PROTECTED.search(t or ""):
            avisos.append({"index": i, "motivo": "Pide un dato que no se puede usar para elegir (Ley 23.592): "
                                                 "edad, género, estado civil, hijos, salud, religión, etc."})
        elif _PERSONALIDAD.search(t or ""):
            avisos.append({"index": i, "motivo": "Parece una pregunta de personalidad o un test psicológico: "
                                                 "sólo lo puede tomar un psicólogo matriculado (Ley 10.306)."})
    return avisos
