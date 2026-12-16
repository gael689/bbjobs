"""«Está bien / No va»: Talency marca en la app lo que ordenó la IA (buscador general y
recomendados por búsqueda). El puntaje y si fue evaluado los pone el servidor, no el navegador."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_role
from app.core.features import require_new_modules
from app.models.ai import AdminAiVote, JobRecommendation, TalentSearch, TalentSearchEval
from app.models.candidate import CandidateProfile
from app.models.core import User, UserRole
from app.models.job import JobPosting

router = APIRouter(dependencies=[Depends(require_new_modules)])
admin_only = require_role([UserRole.admin])

Motivo = Literal["oficio", "experiencia", "titulo", "zona", "otro"]


class Contexto(BaseModel):
    job_id: Optional[uuid.UUID] = None
    query_hash: Optional[str] = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _uno(self):
        if (self.job_id is None) == (self.query_hash is None):
            raise ValueError("Va una búsqueda publicada o una del buscador, no las dos.")
        return self

    @property
    def clave(self) -> str:
        return f"job:{self.job_id}" if self.job_id else f"search:{self.query_hash}"


class VotoIn(Contexto):
    candidate_id: uuid.UUID
    vote: Literal[1, -1, 0]            # 0 = sacar el voto
    reason: Optional[Motivo] = None
    position: Optional[int] = Field(default=None, ge=1, le=1000)


class VotoOut(BaseModel):
    candidate_id: uuid.UUID
    vote: int
    reason: Optional[str] = None


class Resumen(BaseModel):
    total: int
    up: int
    down: int


@router.put("/admin/ai/votes", response_model=list[VotoOut])
async def votar(payload: VotoIn, _: User = Depends(admin_only), db: AsyncSession = Depends(get_db)):
    if payload.vote == 0:
        await db.execute(delete(AdminAiVote).where(AdminAiVote.context_key == payload.clave,
                                                   AdminAiVote.candidate_id == payload.candidate_id))
        await db.commit()
        return await _votos(db, payload.clave)
    perfil = await db.get(CandidateProfile, payload.candidate_id)
    if perfil is None or perfil.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Ese perfil ya no está.")
    if perfil.ai_opt_out_at is not None:
        raise HTTPException(status_code=409, detail="Esa persona se opuso a la IA: no se guarda nada suyo.")
    if payload.job_id:
        job = await db.get(JobPosting, payload.job_id)
        rec = (await db.execute(select(JobRecommendation).where(
            JobRecommendation.job_id == payload.job_id,
            JobRecommendation.candidate_id == payload.candidate_id))).scalar_one_or_none()
        if job is None or rec is None:
            raise HTTPException(status_code=404, detail="Ese perfil ya no está en la búsqueda.")
        label, score, evaluado = job.title, rec.final_score, rec.rerank_status == "done"
    else:
        busqueda = await db.get(TalentSearch, payload.query_hash)
        if busqueda is None:
            raise HTTPException(status_code=404, detail="Esa búsqueda ya no está: volvé a buscar.")
        ev = (await db.execute(select(TalentSearchEval).where(
            TalentSearchEval.query_hash == payload.query_hash,
            TalentSearchEval.candidate_id == payload.candidate_id))).scalar_one_or_none()
        label = busqueda.phrase
        score, evaluado = (ev.score, ev.status == "done") if ev else (None, False)
    values = dict(label=label, vote=payload.vote, reason=payload.reason if payload.vote == -1 else None,
                  position=payload.position, score=score, evaluated=evaluado,
                  created_at=datetime.now(timezone.utc))
    await db.execute(pg_insert(AdminAiVote)
                     .values(id=uuid.uuid4(), context_key=payload.clave, candidate_id=payload.candidate_id, **values)
                     .on_conflict_do_update(constraint="uq_admin_ai_votes_context_candidate", set_=values))
    await db.commit()
    return await _votos(db, payload.clave)


async def _votos(db: AsyncSession, clave: str) -> list[VotoOut]:
    filas = (await db.execute(select(AdminAiVote).where(AdminAiVote.context_key == clave))).scalars().all()
    return [VotoOut(candidate_id=v.candidate_id, vote=v.vote, reason=v.reason) for v in filas]


@router.get("/admin/ai/votes", response_model=list[VotoOut])
async def votos(job_id: Optional[uuid.UUID] = None, query_hash: Optional[str] = None,
                _: User = Depends(admin_only), db: AsyncSession = Depends(get_db)):
    if (job_id is None) == (query_hash is None):
        raise HTTPException(status_code=422, detail="Falta la búsqueda.")
    return await _votos(db, Contexto(job_id=job_id, query_hash=query_hash).clave)


@router.get("/admin/ai/votes/summary", response_model=Resumen)
async def resumen(_: User = Depends(admin_only), db: AsyncSession = Depends(get_db)):
    total, up = (await db.execute(select(func.count(), func.count().filter(AdminAiVote.vote == 1))
                                  .select_from(AdminAiVote))).one()
    return Resumen(total=total, up=up, down=total - up)
