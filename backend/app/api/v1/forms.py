"""Formularios por búsqueda (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §2).

Lo usan la empresa dueña de la búsqueda y el admin (las mismas funciones, con `lado`), y el
público responde por un link abierto. Todo detrás de la compuerta de módulos nuevos.

Reglas que cuida este archivo:
- La empresa sólo ve formularios y respuestas de sus búsquedas (`company_id`).
- La guía para la IA y las respuestas esperadas nunca van al formulario público.
- Una coincidencia sólo por nombre la confirma una persona. La empresa la ve únicamente si ese
  candidato ya se postuló a la búsqueda (si no, le estaríamos diciendo que esa persona es usuaria
  de BBJobs); el admin la ve siempre.
"""
from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_role, require_verified_company
from app.api.v1.contact import usuario_opcional
from app.core.csv_seguro import celda_csv
from app.core.features import require_new_modules
from app.core.limiter import limiter
from app.models.candidate import CandidateProfile
from app.models.company import CompanyProfile
from app.models.core import User, UserRole
from app.models.forms import (
    A_MANO, TIPOS_OPCION, TIPOS_TEXTO, UNICA,
    JobForm, JobFormAnswer, JobFormQuestion, JobFormResponse,
)
from app.models.job import Application, JobPosting
from app.services import forms as svc
from app.services.ai import formularios as formularios_ia
from app.services.ai.formularios import revisar_preguntas

router = APIRouter(dependencies=[Depends(require_new_modules)])

Lado = Literal["empresa", "admin"]
MAX_PREGUNTAS = 30
MAX_OPCIONES = 12


# ── Esquemas ────────────────────────────────────────────────────────────────────────────

class QuestionIn(BaseModel):
    id: Optional[uuid.UUID] = None
    kind: Literal["corta", "desarrollo", "unica", "multiple"]
    text: str = Field(min_length=1, max_length=1000)
    required: bool = True
    guide: Optional[str] = Field(default=None, max_length=1000)
    options: list[str] = Field(default_factory=list, max_length=MAX_OPCIONES)
    expected: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def _coherente(self):
        self.options = [o.strip()[:300] for o in self.options if o and o.strip()]
        if self.kind in TIPOS_OPCION:
            if len(self.options) < 2:
                raise ValueError("Una pregunta de opción necesita al menos dos opciones")
            if any(i < 0 or i >= len(self.options) for i in self.expected):
                raise ValueError("Respuesta esperada fuera de las opciones")
            self.expected = sorted(set(self.expected))
            if self.kind == UNICA and len(self.expected) > 1:
                raise ValueError("Una pregunta de opción única tiene una sola respuesta esperada")
            self.guide = None
        else:
            self.options, self.expected = [], []
        return self


class FormIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    instructions: Optional[str] = Field(default=None, max_length=3000)
    questions: list[QuestionIn] = Field(min_length=1, max_length=MAX_PREGUNTAS)


class FormPatch(BaseModel):
    status: Literal["abierto", "cerrado"]


class QuestionOut(BaseModel):
    id: uuid.UUID
    position: int
    kind: str
    text: str
    required: bool
    guide: Optional[str] = None
    options: list[str]
    expected: list[int]


class FormOut(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    title: str
    instructions: Optional[str]
    status: str
    token: str
    questions: list[QuestionOut]
    responses: int
    created_at: datetime
    # Preguntas que piden un dato protegido o miden personalidad (aviso, no bloqueo).
    warnings: list[dict] = Field(default_factory=list)


class SuggestionOut(BaseModel):
    candidate_id: uuid.UUID
    name: str


class ResponseRow(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    whatsapp: Optional[str]
    submitted_at: datetime
    candidate_id: Optional[uuid.UUID]
    application_id: Optional[uuid.UUID]
    link_source: Optional[str]
    suggestion: Optional[SuggestionOut] = None
    choice_score: Optional[int]
    ai_score: Optional[int]
    ai_status: str


class AnswerOut(BaseModel):
    question_id: uuid.UUID
    text: Optional[str]
    selected: list[int]
    ai_verdict: Optional[str]
    ai_quote: Optional[str]


class ResponseDetail(ResponseRow):
    answers: list[AnswerOut]


class PublicQuestion(BaseModel):
    id: uuid.UUID
    kind: str
    text: str
    required: bool
    options: list[str]


class PublicForm(BaseModel):
    title: str
    instructions: Optional[str]
    job_title: str
    company_name: Optional[str]
    open: bool
    consent_version: str
    questions: list[PublicQuestion]


class AnswerIn(BaseModel):
    question_id: uuid.UUID
    text: Optional[str] = Field(default=None, max_length=5000)
    selected: list[int] = Field(default_factory=list, max_length=MAX_OPCIONES)


class ResponseIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    whatsapp: Optional[str] = Field(default=None, max_length=40)
    answers: list[AnswerIn] = Field(max_length=MAX_PREGUNTAS)
    accept_terms: bool
    ai_consent: bool = False
    # Trampa para bots: el campo no se ve en la pantalla; si viene lleno, se descarta en silencio.
    website: Optional[str] = None

    @field_validator("name", "whatsapp", mode="before")
    @classmethod
    def _limpio(cls, v):
        return v.strip() if isinstance(v, str) else v


# ── Acceso ──────────────────────────────────────────────────────────────────────────────

async def _job(db: AsyncSession, job_id: uuid.UUID, company: CompanyProfile | None) -> JobPosting:
    q = select(JobPosting).where(JobPosting.id == job_id, JobPosting.deleted_at.is_(None))
    if company is not None:
        q = q.where(JobPosting.company_id == company.id)
    job = (await db.execute(q)).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail="Not Found")
    return job


async def _form(db: AsyncSession, job: JobPosting) -> JobForm | None:
    return (await db.execute(select(JobForm).where(JobForm.job_id == job.id))).scalar_one_or_none()


async def _form_o_404(db: AsyncSession, job: JobPosting) -> JobForm:
    form = await _form(db, job)
    if form is None:
        raise HTTPException(status_code=404, detail="La búsqueda no tiene formulario")
    return form


async def _preguntas(db: AsyncSession, form_id: uuid.UUID) -> list[JobFormQuestion]:
    return list((await db.execute(select(JobFormQuestion).where(JobFormQuestion.form_id == form_id)
                                  .order_by(JobFormQuestion.position))).scalars().all())


async def _form_out(db: AsyncSession, form: JobForm) -> FormOut:
    preguntas = await _preguntas(db, form.id)
    n = (await db.execute(select(func.count()).select_from(JobFormResponse)
                          .where(JobFormResponse.form_id == form.id))).scalar_one()
    return FormOut(
        id=form.id, job_id=form.job_id, title=form.title, instructions=form.instructions, status=form.status,
        token=form.token, responses=n, created_at=form.created_at,
        warnings=revisar_preguntas([q.text for q in preguntas]),
        questions=[QuestionOut(id=q.id, position=q.position, kind=q.kind, text=q.text, required=q.required,
                               guide=q.guide, options=q.options, expected=q.expected) for q in preguntas],
    )


# ── Lógica compartida (empresa y admin) ─────────────────────────────────────────────────

async def _guardar(db: AsyncSession, job: JobPosting, payload: FormIn, user: User) -> FormOut:
    form = await _form(db, job)
    if form is None:
        form = JobForm(id=uuid.uuid4(), job_id=job.id, company_id=job.company_id, created_by=user.id,
                       title=payload.title, instructions=payload.instructions, status="abierto",
                       token=svc.nuevo_token())
        db.add(form)
        await db.flush()
        existentes: dict[uuid.UUID, JobFormQuestion] = {}
    else:
        form.title, form.instructions = payload.title, payload.instructions
        existentes = {q.id: q for q in await _preguntas(db, form.id)}

    respondidas = set((await db.execute(
        select(JobFormAnswer.question_id).join(JobFormResponse, JobFormResponse.id == JobFormAnswer.response_id)
        .where(JobFormResponse.form_id == form.id).distinct())).scalars().all())
    enviadas = {q.id for q in payload.questions if q.id is not None}
    if enviadas - set(existentes):
        raise HTTPException(status_code=422, detail="Hay preguntas que no son de este formulario")
    # Con respuestas, una pregunta no se puede borrar ni cambiar de tipo u opciones: las
    # respuestas guardadas dejarían de tener sentido. Texto, guía y obligatoria sí.
    for qid in respondidas:
        if qid not in enviadas:
            raise HTTPException(status_code=409, detail="No se puede quitar una pregunta que ya tiene respuestas")
    for i, q in enumerate(payload.questions):
        previa = existentes.get(q.id) if q.id else None
        if previa is not None and previa.id in respondidas and (previa.kind != q.kind or previa.options != q.options):
            raise HTTPException(status_code=409,
                                detail="No se puede cambiar el tipo ni las opciones de una pregunta con respuestas")
        if previa is None:
            previa = JobFormQuestion(id=uuid.uuid4(), form_id=form.id)
            db.add(previa)
        previa.position, previa.kind, previa.text, previa.required = i, q.kind, q.text.strip(), q.required
        previa.guide = (q.guide or "").strip() or None
        previa.options, previa.expected = q.options, q.expected
    for qid in set(existentes) - enviadas:
        await db.delete(existentes[qid])
    await db.flush()
    await _recalcular(db, form)
    await db.commit()
    await db.refresh(form)
    return await _form_out(db, form)


async def _recalcular(db: AsyncSession, form: JobForm) -> None:
    """Después de editar: el puntaje de opciones se recalcula (pudo cambiar lo esperado) y, si
    cambiaron las preguntas escritas o sus guías, la IA vuelve a mirar las ya evaluadas."""
    preguntas = await _preguntas(db, form.id)
    rs = list((await db.execute(select(JobFormResponse).where(JobFormResponse.form_id == form.id))).scalars().all())
    if rs:
        sel: dict[uuid.UUID, dict[uuid.UUID, list[int]]] = {r.id: {} for r in rs}
        for a in (await db.execute(select(JobFormAnswer).where(
                JobFormAnswer.response_id.in_([r.id for r in rs])))).scalars().all():
            sel[a.response_id][a.question_id] = a.selected or []
        for r in rs:
            r.choice_score = svc.puntaje_opciones(preguntas, sel[r.id])
    await formularios_ia.reevaluar_si_cambio(db, form, preguntas)


def _row(r: JobFormResponse, sugerencias: dict[uuid.UUID, str]) -> dict:
    sug = None
    if r.suggested_candidate_id in sugerencias:
        sug = SuggestionOut(candidate_id=r.suggested_candidate_id, name=sugerencias[r.suggested_candidate_id])
    return dict(id=r.id, name=r.name, email=r.email, whatsapp=r.whatsapp, submitted_at=r.submitted_at,
                candidate_id=r.candidate_id, application_id=r.application_id, link_source=r.link_source,
                suggestion=sug, choice_score=r.choice_score, ai_score=r.ai_score, ai_status=r.ai_status)


async def _sugerencias(db: AsyncSession, job: JobPosting, rs: list[JobFormResponse], lado: Lado) -> dict[uuid.UUID, str]:
    ids = {r.suggested_candidate_id for r in rs if r.suggested_candidate_id}
    if not ids:
        return {}
    q = select(CandidateProfile.id, CandidateProfile.first_name, CandidateProfile.last_name).where(
        CandidateProfile.id.in_(ids), CandidateProfile.deleted_at.is_(None))
    if lado == "empresa":
        q = q.where(select(Application.id).where(Application.candidate_id == CandidateProfile.id,
                                                 Application.job_posting_id == job.id).exists())
    return {cid: f"{fn} {ln}" for cid, fn, ln in (await db.execute(q)).all()}


def _orden(r: JobFormResponse):
    puntajes = [p for p in (r.ai_score, r.choice_score) if p is not None]
    return (-(sum(puntajes) / len(puntajes)) if puntajes else 1, -r.submitted_at.timestamp())


async def _respuestas(db: AsyncSession, job: JobPosting, lado: Lado) -> list[ResponseRow]:
    form = await _form_o_404(db, job)
    rs = list((await db.execute(select(JobFormResponse).where(JobFormResponse.form_id == form.id))).scalars().all())
    rs.sort(key=_orden)
    sug = await _sugerencias(db, job, rs, lado)
    return [ResponseRow(**_row(r, sug)) for r in rs]


async def _respuesta(db: AsyncSession, job: JobPosting, response_id: uuid.UUID) -> JobFormResponse:
    form = await _form_o_404(db, job)
    r = (await db.execute(select(JobFormResponse).where(
        JobFormResponse.id == response_id, JobFormResponse.form_id == form.id))).scalar_one_or_none()
    if r is None:
        raise HTTPException(status_code=404, detail="Not Found")
    return r


async def _detalle(db: AsyncSession, job: JobPosting, response_id: uuid.UUID, lado: Lado) -> ResponseDetail:
    r = await _respuesta(db, job, response_id)
    answers = (await db.execute(select(JobFormAnswer).where(JobFormAnswer.response_id == r.id))).scalars().all()
    sug = await _sugerencias(db, job, [r], lado)
    return ResponseDetail(**_row(r, sug), answers=[
        AnswerOut(question_id=a.question_id, text=a.text, selected=a.selected, ai_verdict=a.ai_verdict,
                  ai_quote=a.ai_quote) for a in answers])


async def _confirmar(db: AsyncSession, job: JobPosting, response_id: uuid.UUID, lado: Lado) -> ResponseRow:
    r = await _respuesta(db, job, response_id)
    sug = await _sugerencias(db, job, [r], lado)
    if r.suggested_candidate_id is None or r.suggested_candidate_id not in sug:
        raise HTTPException(status_code=409, detail="No hay una coincidencia para confirmar")
    await svc.vincular(db, r, r.suggested_candidate_id, job.id, A_MANO)
    await db.commit()
    return ResponseRow(**_row(r, {}))


async def _borrar(db: AsyncSession, job: JobPosting, response_id: uuid.UUID) -> None:
    r = await _respuesta(db, job, response_id)
    await db.execute(delete(JobFormResponse).where(JobFormResponse.id == r.id))
    await db.commit()


async def _csv(db: AsyncSession, job: JobPosting) -> Response:
    form = await _form_o_404(db, job)
    preguntas = await _preguntas(db, form.id)
    rs = list((await db.execute(select(JobFormResponse).where(JobFormResponse.form_id == form.id))).scalars().all())
    rs.sort(key=_orden)
    answers = (await db.execute(select(JobFormAnswer).where(
        JobFormAnswer.response_id.in_([r.id for r in rs])))).scalars().all() if rs else []
    por = {(a.response_id, a.question_id): a for a in answers}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([celda_csv(c) for c in ["Nombre", "Mail", "WhatsApp", "Enviado", "Puntaje opciones", "Puntaje IA"]
                + [q.text for q in preguntas]])
    for r in rs:
        fila = [r.name, r.email, r.whatsapp or "", r.submitted_at.strftime("%d/%m/%Y %H:%M"),
                "" if r.choice_score is None else r.choice_score, "" if r.ai_score is None else r.ai_score]
        for q in preguntas:
            a = por.get((r.id, q.id))
            if a is None:
                fila.append("")
            elif q.kind in TIPOS_OPCION:
                fila.append(" | ".join(q.options[i] for i in a.selected if 0 <= i < len(q.options)))
            else:
                fila.append(a.text or "")
        w.writerow([celda_csv(c) for c in fila])
    # BOM para que Excel abra bien las tildes.
    return Response(content="﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="respuestas-{job.id}.csv"'})


# ── Empresa ─────────────────────────────────────────────────────────────────────────────

@router.get("/me/company/jobs/{job_id}/form", response_model=Optional[FormOut])
async def company_get_form(job_id: uuid.UUID, company: CompanyProfile = Depends(require_verified_company),
                           db: AsyncSession = Depends(get_db)):
    form = await _form(db, await _job(db, job_id, company))
    return await _form_out(db, form) if form else None


@router.put("/me/company/jobs/{job_id}/form", response_model=FormOut)
async def company_put_form(job_id: uuid.UUID, payload: FormIn,
                           company: CompanyProfile = Depends(require_verified_company),
                           db: AsyncSession = Depends(get_db)):
    user = await db.get(User, company.user_id)
    return await _guardar(db, await _job(db, job_id, company), payload, user)


@router.patch("/me/company/jobs/{job_id}/form", response_model=FormOut)
async def company_patch_form(job_id: uuid.UUID, payload: FormPatch,
                             company: CompanyProfile = Depends(require_verified_company),
                             db: AsyncSession = Depends(get_db)):
    form = await _form_o_404(db, await _job(db, job_id, company))
    form.status = payload.status
    await db.commit()
    return await _form_out(db, form)


@router.get("/me/company/jobs/{job_id}/form/responses", response_model=list[ResponseRow])
async def company_responses(job_id: uuid.UUID, company: CompanyProfile = Depends(require_verified_company),
                            db: AsyncSession = Depends(get_db)):
    return await _respuestas(db, await _job(db, job_id, company), "empresa")


@router.get("/me/company/jobs/{job_id}/form/responses.csv")
async def company_csv(job_id: uuid.UUID, company: CompanyProfile = Depends(require_verified_company),
                      db: AsyncSession = Depends(get_db)):
    return await _csv(db, await _job(db, job_id, company))


@router.get("/me/company/jobs/{job_id}/form/responses/{response_id}", response_model=ResponseDetail)
async def company_response(job_id: uuid.UUID, response_id: uuid.UUID,
                           company: CompanyProfile = Depends(require_verified_company),
                           db: AsyncSession = Depends(get_db)):
    return await _detalle(db, await _job(db, job_id, company), response_id, "empresa")


@router.post("/me/company/jobs/{job_id}/form/responses/{response_id}/link", response_model=ResponseRow)
async def company_link(job_id: uuid.UUID, response_id: uuid.UUID,
                       company: CompanyProfile = Depends(require_verified_company),
                       db: AsyncSession = Depends(get_db)):
    return await _confirmar(db, await _job(db, job_id, company), response_id, "empresa")


@router.delete("/me/company/jobs/{job_id}/form/responses/{response_id}", status_code=204)
async def company_delete(job_id: uuid.UUID, response_id: uuid.UUID,
                         company: CompanyProfile = Depends(require_verified_company),
                         db: AsyncSession = Depends(get_db)):
    await _borrar(db, await _job(db, job_id, company), response_id)


# ── Admin ───────────────────────────────────────────────────────────────────────────────

_admin = require_role([UserRole.admin])


@router.get("/admin/jobs/{job_id}/form", response_model=Optional[FormOut])
async def admin_get_form(job_id: uuid.UUID, _: User = Depends(_admin), db: AsyncSession = Depends(get_db)):
    form = await _form(db, await _job(db, job_id, None))
    return await _form_out(db, form) if form else None


@router.put("/admin/jobs/{job_id}/form", response_model=FormOut)
async def admin_put_form(job_id: uuid.UUID, payload: FormIn, user: User = Depends(_admin),
                         db: AsyncSession = Depends(get_db)):
    return await _guardar(db, await _job(db, job_id, None), payload, user)


@router.patch("/admin/jobs/{job_id}/form", response_model=FormOut)
async def admin_patch_form(job_id: uuid.UUID, payload: FormPatch, _: User = Depends(_admin),
                           db: AsyncSession = Depends(get_db)):
    form = await _form_o_404(db, await _job(db, job_id, None))
    form.status = payload.status
    await db.commit()
    return await _form_out(db, form)


@router.get("/admin/jobs/{job_id}/form/responses", response_model=list[ResponseRow])
async def admin_responses(job_id: uuid.UUID, _: User = Depends(_admin), db: AsyncSession = Depends(get_db)):
    return await _respuestas(db, await _job(db, job_id, None), "admin")


@router.get("/admin/jobs/{job_id}/form/responses.csv")
async def admin_csv(job_id: uuid.UUID, _: User = Depends(_admin), db: AsyncSession = Depends(get_db)):
    return await _csv(db, await _job(db, job_id, None))


@router.get("/admin/jobs/{job_id}/form/responses/{response_id}", response_model=ResponseDetail)
async def admin_response(job_id: uuid.UUID, response_id: uuid.UUID, _: User = Depends(_admin),
                         db: AsyncSession = Depends(get_db)):
    return await _detalle(db, await _job(db, job_id, None), response_id, "admin")


@router.post("/admin/jobs/{job_id}/form/responses/{response_id}/link", response_model=ResponseRow)
async def admin_link(job_id: uuid.UUID, response_id: uuid.UUID, _: User = Depends(_admin),
                     db: AsyncSession = Depends(get_db)):
    return await _confirmar(db, await _job(db, job_id, None), response_id, "admin")


@router.delete("/admin/jobs/{job_id}/form/responses/{response_id}", status_code=204)
async def admin_delete(job_id: uuid.UUID, response_id: uuid.UUID, _: User = Depends(_admin),
                       db: AsyncSession = Depends(get_db)):
    await _borrar(db, await _job(db, job_id, None), response_id)


# ── Público ─────────────────────────────────────────────────────────────────────────────

async def _form_publico(db: AsyncSession, token: str) -> tuple[JobForm, JobPosting]:
    row = (await db.execute(
        select(JobForm, JobPosting).join(JobPosting, JobPosting.id == JobForm.job_id)
        .where(JobForm.token == token, JobPosting.deleted_at.is_(None)))).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Formulario no encontrado")
    return row[0], row[1]


@router.get("/forms/{token}", response_model=PublicForm)
async def public_form(token: str, db: AsyncSession = Depends(get_db)):
    form, job = await _form_publico(db, token)
    preguntas = await _preguntas(db, form.id)
    return PublicForm(
        title=form.title, instructions=form.instructions, job_title=job.title,
        company_name=job.company_legal_name_snapshot, open=form.status == "abierto",
        consent_version=svc.CONSENT_VERSION,
        questions=[PublicQuestion(id=q.id, kind=q.kind, text=q.text, required=q.required, options=q.options)
                   for q in preguntas],
    )


@router.post("/forms/{token}/responses", status_code=201)
@limiter.limit("5/minute")
async def public_submit(request: Request, token: str, payload: ResponseIn,
                        user: User | None = Depends(usuario_opcional), db: AsyncSession = Depends(get_db)):
    if payload.website:
        return {"status": "ok"}
    if not payload.accept_terms:
        raise HTTPException(status_code=422, detail="Hay que aceptar cómo se usan tus respuestas")
    form, job = await _form_publico(db, token)
    if form.status != "abierto":
        raise HTTPException(status_code=409, detail="El formulario está cerrado")
    preguntas = {q.id: q for q in await _preguntas(db, form.id)}

    respuestas: dict[uuid.UUID, AnswerIn] = {}
    for a in payload.answers:
        q = preguntas.get(a.question_id)
        if q is None or a.question_id in respuestas:
            raise HTTPException(status_code=422, detail="Respuesta a una pregunta que no es de este formulario")
        if q.kind in TIPOS_TEXTO:
            a.text, a.selected = (a.text or "").strip() or None, []
        else:
            a.text = None
            a.selected = sorted(set(a.selected))
            if any(i < 0 or i >= len(q.options) for i in a.selected) or (q.kind == UNICA and len(a.selected) > 1):
                raise HTTPException(status_code=422, detail="Opción inválida")
        respuestas[q.id] = a
    for q in preguntas.values():
        a = respuestas.get(q.id)
        if q.required and (a is None or (q.kind in TIPOS_TEXTO and not a.text) or (q.kind in TIPOS_OPCION and not a.selected)):
            raise HTTPException(status_code=422, detail=f"Falta responder: {q.text[:80]}")

    email_norm = svc.normalizar_mail(payload.email)
    # Una respuesta por mail: si vuelve a responder, reemplaza la anterior.
    r = (await db.execute(select(JobFormResponse).where(
        JobFormResponse.form_id == form.id, JobFormResponse.email_norm == email_norm))).scalar_one_or_none()
    if r is None:
        r = JobFormResponse(id=uuid.uuid4(), form_id=form.id)
        db.add(r)
    else:
        await db.execute(delete(JobFormAnswer).where(JobFormAnswer.response_id == r.id))
        r.submitted_at = func.now()
    r.name, r.email, r.email_norm = payload.name, str(payload.email), email_norm
    r.whatsapp = payload.whatsapp or None
    r.ai_consent, r.consent_version = payload.ai_consent, svc.CONSENT_VERSION
    r.ai_score = r.ai_version = None
    await svc.asociar(db, r, job.id, user)
    r.choice_score = svc.puntaje_opciones(list(preguntas.values()),
                                          {qid: a.selected for qid, a in respuestas.items()})
    r.ai_status = await svc.estado_ia_inicial(db, r, list(preguntas.values()))
    await db.flush()
    db.add_all([JobFormAnswer(id=uuid.uuid4(), response_id=r.id, question_id=qid, text=a.text, selected=a.selected)
                for qid, a in respuestas.items()])
    await db.commit()
    return {"status": "ok"}

