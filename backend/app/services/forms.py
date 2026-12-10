"""Formularios por búsqueda: lógica sin IA (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §2).

- A quién pertenece una respuesta (`asociar`): con la sesión iniciada o por mail exacto se asocia
  sola; por nombre sólo se **sugiere** (hay homónimos, y pegar respuestas en el perfil de otra
  persona es mostrarle a una empresa datos de alguien que no respondió).
- Puntaje de las preguntas de opción (`puntaje_opciones`): lo calcula el código.
- Las respuestas que nadie asoció a un candidato se borran a los 12 meses (`purgar_viejas`).
"""
from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.candidate import CandidateProfile
from app.models.core import User, UserRole
from app.models.forms import (
    MULTIPLE, POR_MAIL, POR_SESION, TIPOS_OPCION, TIPOS_TEXTO, UNICA, JobFormAnswer, JobFormQuestion, JobFormResponse,
)
from app.models.job import Application
from app.services.job_search import normalize_text

# Versión del texto de consentimiento que se muestra arriba del botón "Enviar" (frontend
# `lib/formularios.ts`). Si cambia el texto, cambia la versión.
CONSENT_VERSION = "formularios-1"
RETENCION_SIN_CUENTA = timedelta(days=365)


def nuevo_token() -> str:
    return secrets.token_urlsafe(24)


def normalizar_mail(email: str) -> str:
    return email.strip().lower()


def _nombre(texto: str | None) -> str:
    return " ".join(normalize_text(texto).split())


async def asociar(db: AsyncSession, response: JobFormResponse, job_id: uuid.UUID, user: User | None) -> None:
    """Completa `candidate_id`, `application_id`, `link_source` y `suggested_candidate_id`."""
    response.candidate_id = response.application_id = response.link_source = None
    response.suggested_candidate_id = None
    candidate = None
    if user is not None and user.role == UserRole.candidate:
        candidate = (await db.execute(select(CandidateProfile).where(
            CandidateProfile.user_id == user.id, CandidateProfile.deleted_at.is_(None)))).scalar_one_or_none()
        if candidate is not None:
            response.link_source = POR_SESION
    if candidate is None:
        candidate = (await db.execute(
            select(CandidateProfile).join(User, User.id == CandidateProfile.user_id)
            .where(func.lower(User.email) == response.email_norm, User.role == UserRole.candidate,
                   CandidateProfile.deleted_at.is_(None)))).scalar_one_or_none()
        if candidate is not None:
            response.link_source = POR_MAIL
    if candidate is not None:
        await vincular(db, response, candidate.id, job_id, response.link_source)
        return
    # Sólo por nombre: sugerencia, y sólo si hay exactamente una persona con ese nombre.
    nombre = _nombre(response.name)
    if len(nombre.split()) < 2:
        return
    iguales = (await db.execute(
        select(CandidateProfile.id).where(
            func.f_unaccent(func.lower(CandidateProfile.first_name + " " + CandidateProfile.last_name)) == nombre,
            CandidateProfile.deleted_at.is_(None)).limit(2))).scalars().all()
    if len(iguales) == 1:
        response.suggested_candidate_id = iguales[0]


async def vincular(db: AsyncSession, response: JobFormResponse, candidate_id: uuid.UUID,
                   job_id: uuid.UUID, source: str) -> None:
    response.candidate_id = candidate_id
    response.link_source = source
    response.suggested_candidate_id = None
    response.application_id = (await db.execute(select(Application.id).where(
        Application.candidate_id == candidate_id, Application.job_posting_id == job_id))).scalar_one_or_none()
    # Si esa cuenta se opuso a la IA, la oposición gana sobre la casilla del formulario.
    perfil = await db.get(CandidateProfile, candidate_id)
    if perfil is not None and perfil.ai_opt_out_at is not None and response.ai_status != "sin_preguntas":
        response.ai_status, response.ai_score, response.ai_version = "oposicion", None, None
        await db.execute(update(JobFormAnswer).where(JobFormAnswer.response_id == response.id)
                         .values(ai_verdict=None, ai_quote=None))


def puntaje_opciones(preguntas: list[JobFormQuestion], seleccion: dict[uuid.UUID, list[int]]) -> int | None:
    """0–100 sobre las preguntas de opción que tienen respuesta esperada. Opción única: acierta o no.
    Múltiple: parecido entre lo marcado y lo esperado (intersección / unión). None si no hay ninguna."""
    notas = []
    for q in preguntas:
        if q.kind not in TIPOS_OPCION or not q.expected:
            continue
        marcadas, esperadas = set(seleccion.get(q.id) or []), set(q.expected)
        if q.kind == UNICA:
            notas.append(1.0 if marcadas == esperadas else 0.0)
        elif q.kind == MULTIPLE:
            union = marcadas | esperadas
            notas.append(len(marcadas & esperadas) / len(union) if union else 0.0)
    if not notas:
        return None
    return round(100 * sum(notas) / len(notas))


async def estado_ia_inicial(db: AsyncSession, response: JobFormResponse,
                            preguntas: list[JobFormQuestion]) -> str:
    """Si la IA va a mirar las respuestas de texto: sólo con la casilla marcada en el formulario y
    sin oposición a la IA en Mi cuenta (si es usuario)."""
    if not any(q.kind in TIPOS_TEXTO for q in preguntas):
        return "sin_preguntas"
    if not response.ai_consent:
        return "sin_consentimiento"
    if response.candidate_id is not None:
        opuesto = (await db.execute(select(CandidateProfile.ai_opt_out_at).where(
            CandidateProfile.id == response.candidate_id))).scalar_one_or_none()
        if opuesto is not None:
            return "oposicion"
    return "pendiente"


async def purgar_viejas(db: AsyncSession, now: datetime | None = None) -> int:
    """Respuestas de personas sin cuenta en BBJobs, con más de 12 meses. No commitea."""
    limite = (now or datetime.now(timezone.utc)) - RETENCION_SIN_CUENTA
    res = await db.execute(delete(JobFormResponse).where(
        JobFormResponse.candidate_id.is_(None), JobFormResponse.submitted_at < limite))
    return res.rowcount or 0
