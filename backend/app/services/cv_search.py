"""Texto del CV para el buscador del admin (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §3.2).

Eugenia busca entre los ~3.500 candidatos ("técnico electrónico") y lo que está sólo en el PDF no
aparecía. Acá se extrae el texto en el servidor, **sin IA** (mismo extractor y misma
anonimización que la ingesta de la IA), para todos los que tienen CV. No depende de la privacidad
3.0 ni de la oposición a la IA: el texto no sale de BBJobs y lo ve sólo el admin.
"""
from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone

import structlog
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.candidate import CandidateCvSearch, CandidateProfile
from app.models.core import User

logger = structlog.get_logger("app.services.cv_search")

EXTRACT_TIMEOUT_SECONDS = 75   # incluye el OCR de un CV escaneado
# Por vuelta del scheduler (cada 10 min): ~3.500 CVs se leen en un día sin apurar a Cloudinary.
BATCH = 30


def _hash(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


async def refresh(db: AsyncSession, candidate: CandidateProfile, email: str | None, fetch) -> str:
    """Extrae y anonimiza el CV si cambió la URL. `fetch(url) -> bytes` lo inyecta el que llama
    (Cloudinary firmado en producción, un doble en los tests). No commitea. Devuelve el estado."""
    from app.services.ai.ingest import extract_cv_text
    from app.services.ai.redact import redact

    if not candidate.cv_file_url:
        await db.execute(delete(CandidateCvSearch).where(CandidateCvSearch.candidate_id == candidate.id))
        return "sin_cv"
    source_hash = _hash(candidate.cv_file_url)
    prev = (await db.execute(
        select(CandidateCvSearch.source_hash, CandidateCvSearch.status)
        .where(CandidateCvSearch.candidate_id == candidate.id))).first()
    if prev is not None and prev.source_hash == source_hash:
        return prev.status
    text = None
    try:
        data = await fetch(candidate.cv_file_url)
        extraction = await asyncio.wait_for(asyncio.to_thread(extract_cv_text, data), EXTRACT_TIMEOUT_SECONDS)
    except Exception as exc:  # también TimeoutError: el CV queda "failed" y no se reintenta hasta que cambie
        status = "failed"
        logger.warning("cv_search_extract_failed", candidate_id=str(candidate.id), error=type(exc).__name__)
    else:
        status = extraction.status
        if status == "ok":
            text = redact(
                extraction.text,
                known_names=[candidate.first_name, candidate.last_name,
                             f"{candidate.first_name} {candidate.last_name}"],
                known_phones=[candidate.phone or ""], known_emails=[email or ""],
            ).text
    values = dict(source_hash=source_hash, status=status, text=text, extracted_at=datetime.now(timezone.utc))
    await db.execute(pg_insert(CandidateCvSearch).values(candidate_id=candidate.id, **values)
                     .on_conflict_do_update(index_elements=["candidate_id"], set_=values))
    return status


async def pending(db: AsyncSession, limit: int = BATCH) -> list[tuple[CandidateProfile, str | None]]:
    """Candidatos con CV que todavía no se leyeron o cambiaron de CV: primero los que nunca se
    leyeron, y entre ellos los de CV más nuevo. El hash se compara en la base (mismo sha256)."""
    url_hash = func.encode(func.sha256(func.convert_to(CandidateProfile.cv_file_url, "UTF8")), "hex")
    rows = (await db.execute(
        select(CandidateProfile, User.email)
        .join(User, User.id == CandidateProfile.user_id)
        .outerjoin(CandidateCvSearch, CandidateCvSearch.candidate_id == CandidateProfile.id)
        .where(CandidateProfile.deleted_at.is_(None), CandidateProfile.cv_file_url.is_not(None),
               or_(CandidateCvSearch.candidate_id.is_(None), CandidateCvSearch.source_hash != url_hash))
        .order_by(CandidateCvSearch.candidate_id.is_not(None), CandidateProfile.cv_uploaded_at.desc().nulls_last(),
                  CandidateProfile.id)
        .limit(limit)
    )).all()
    return [(profile, email) for profile, email in rows]


async def purge_without_cv(db: AsyncSession) -> int:
    """Borra el texto de quien sacó el CV o se dio de baja."""
    res = await db.execute(delete(CandidateCvSearch).where(CandidateCvSearch.candidate_id.in_(
        select(CandidateProfile.id).where(or_(CandidateProfile.cv_file_url.is_(None),
                                              CandidateProfile.deleted_at.is_not(None))))))
    return res.rowcount or 0


async def tick(db: AsyncSession, fetch, limit: int = BATCH) -> dict:
    """Una vuelta: lee hasta `limit` CVs pendientes. Commitea por candidato para no perder lo hecho."""
    stats = {"leidos": 0, "fallidos": 0, "borrados": await purge_without_cv(db)}
    await db.commit()
    for profile, email in await pending(db, limit):
        status = await refresh(db, profile, email, fetch)
        await db.commit()
        stats["leidos" if status == "ok" else "fallidos"] += 1
    return stats
