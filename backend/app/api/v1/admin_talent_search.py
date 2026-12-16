"""«Buscá con IA» del admin: Talency describe a quién busca y la IA ordena la base entera
(services/ai/buscador_talency.py). Solo admin, detrás de la compuerta y del interruptor
`buscador_ia_admin_activo`."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, not_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_role
from app.core.features import require_new_modules
from app.integrations.gemini_client import AIProvider, AIUnavailable, get_provider
from app.models.ai import TalentSearch, TalentSearchEval
from app.models.candidate import CandidateProfile
from app.models.core import User, UserRole
from app.models.settings import SettingKey
from app.services.ai import buscador_talency as svc
from app.services.settings import get_setting

router = APIRouter(dependencies=[Depends(require_new_modules)])
admin_only = require_role([UserRole.admin])


def _provider() -> AIProvider | None:
    try:
        return get_provider()
    except AIUnavailable:
        return None


class Filtros(BaseModel):
    zone_id: Optional[uuid.UUID] = None
    has_cv: bool = False


class SearchIn(Filtros):
    q: str = Field(min_length=3, max_length=1000)


class EvaluateIn(Filtros):
    candidate_ids: list[uuid.UUID] = Field(max_length=svc.MAX_EVALUAR)


class EvalOut(BaseModel):
    status: str
    score: Optional[int] = None
    req_evals: list[dict] = []
    evidence: dict = {}
    reasons: list[str] = []


class ResultOut(BaseModel):
    candidate_id: uuid.UUID
    name: str
    email: Optional[str] = None      # solo admin: para poder contactar a quien no se postuló
    phone: Optional[str] = None
    similarity: Optional[float] = None   # None: su perfil no está en la IA (todavía, o se opuso)
    in_text: bool = False                # la frase aparece en el perfil o en el CV
    has_cv: bool = False
    ai_excluded: bool = False            # se opuso a la IA
    evaluation: Optional[EvalOut] = None


class SearchOut(BaseModel):
    query_hash: str
    phrase: str
    requirements: list[dict]
    discarded: list[dict]
    extracted_with_ai: bool
    results: list[ResultOut]
    text_matches: int    # cuántos nombran la frase en toda la base (con los filtros)
    outside_ai: int      # se opusieron a la IA: salen sólo por texto


async def _listo(db: AsyncSession) -> AIProvider:
    if not await get_setting(db, SettingKey.buscador_ia_admin_activo):
        raise HTTPException(status_code=409, detail="El buscador con IA está apagado (Módulos).")
    provider = _provider()
    if provider is None:
        raise HTTPException(status_code=503, detail="No hay cuenta de Gemini configurada.")
    return provider


async def _armar(db: AsyncSession, busqueda: TalentSearch, filtros: Filtros) -> SearchOut:
    filas, en_texto = await svc.ranking(db, busqueda, zone_id=filtros.zone_id, con_cv=filtros.has_cv)
    ids = [f["candidate_id"] for f in filas]
    personas = {p[0]: p for p in (await db.execute(
        select(CandidateProfile.id, CandidateProfile.first_name, CandidateProfile.last_name, User.email,
               CandidateProfile.phone, CandidateProfile.cv_file_url, CandidateProfile.ai_opt_out_at)
        .join(User, User.id == CandidateProfile.user_id)
        .where(CandidateProfile.id.in_(ids)))).all()} if ids else {}
    evals = {e.candidate_id: e for e in (await db.execute(select(TalentSearchEval).where(
        TalentSearchEval.query_hash == busqueda.query_hash, TalentSearchEval.candidate_id.in_(ids)))).scalars().all()} \
        if ids else {}
    fuera = (await db.execute(select(func.count()).select_from(CandidateProfile).where(
        CandidateProfile.deleted_at.is_(None), not_(svc.elegibles())))).scalar_one()
    resultados = []
    for f in filas:
        cid, nombre, apellido, mail, tel, cv, opuso = personas[f["candidate_id"]]
        e = evals.get(cid)
        resultados.append(ResultOut(
            candidate_id=cid, name=f"{nombre} {apellido}".strip(), email=mail, phone=tel,
            similarity=f["similarity"], in_text=f["in_text"], has_cv=cv is not None, ai_excluded=opuso is not None,
            evaluation=EvalOut(status=e.status, score=e.score, req_evals=e.req_evals, evidence=e.evidence,
                               reasons=e.reasons) if e and opuso is None else None,
        ))
    # Los evaluados primero por su puntaje; el resto queda en el orden del buscador (sort estable).
    resultados.sort(key=lambda r: -(r.evaluation.score if r.evaluation and r.evaluation.score is not None else -1))
    return SearchOut(query_hash=busqueda.query_hash, phrase=busqueda.phrase, requirements=busqueda.requirements,
                     discarded=busqueda.discarded, extracted_with_ai=busqueda.extracted_with_ai,
                     results=resultados, text_matches=en_texto, outside_ai=int(fuera))


@router.post("/admin/ai/talent-search", response_model=SearchOut)
async def talent_search(payload: SearchIn, _: User = Depends(admin_only), db: AsyncSession = Depends(get_db)):
    provider = await _listo(db)
    busqueda = await svc.interpretar(db, provider, payload.q)
    await db.commit()
    return await _armar(db, busqueda, payload)


@router.post("/admin/ai/talent-search/{query_hash}/evaluate", response_model=SearchOut)
async def talent_search_evaluate(query_hash: str, payload: EvaluateIn, _: User = Depends(admin_only),
                                 db: AsyncSession = Depends(get_db)):
    provider = await _listo(db)
    busqueda = await db.get(TalentSearch, query_hash)
    if busqueda is None:
        raise HTTPException(status_code=404, detail="Esa búsqueda ya no está: volvé a buscar.")
    await svc.evaluar(db, provider, busqueda, payload.candidate_ids)
    return await _armar(db, busqueda, payload)
