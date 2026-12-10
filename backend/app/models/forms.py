"""Formularios por búsqueda (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §2).

Reemplazan al Google Form que Eugenia arma a mano cuando una búsqueda avanza. Un formulario por
búsqueda; el link es abierto (`token`) y la respuesta se asocia sola a un candidato sólo si coincide
el mail (o si responde con la sesión iniciada). Por nombre, sólo se sugiere: lo confirma una persona.
"""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.models.base import Base, UUIDMixin

# Tipos de pregunta.
CORTA, DESARROLLO, UNICA, MULTIPLE = "corta", "desarrollo", "unica", "multiple"
TIPOS_TEXTO = (CORTA, DESARROLLO)
TIPOS_OPCION = (UNICA, MULTIPLE)

# Cómo quedó asociada una respuesta a un candidato.
POR_SESION, POR_MAIL, A_MANO = "sesion", "email", "manual"


class JobForm(UUIDMixin, Base):
    __tablename__ = "job_forms"

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("job_postings.id", ondelete="CASCADE"), unique=True, nullable=False)
    # Copia del dueño de la búsqueda: toda consulta de empresa filtra por acá.
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("company_profiles.id", ondelete="SET NULL"), index=True, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="abierto")  # abierto | cerrado
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class JobFormQuestion(UUIDMixin, Base):
    __tablename__ = "job_form_questions"

    form_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_forms.id", ondelete="CASCADE"), index=True, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # "Qué buscás en esta respuesta": guía para la IA (preguntas de texto).
    guide: Mapped[str | None] = mapped_column(Text, nullable=True)
    options: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Índices de las opciones esperadas (preguntas de opción). Vacío = no se puntúa.
    expected: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)


class JobFormResponse(UUIDMixin, Base):
    __tablename__ = "job_form_responses"
    __table_args__ = (UniqueConstraint("form_id", "email_norm", name="uq_job_form_responses_form_email"),)

    form_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_forms.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    email_norm: Mapped[str] = mapped_column(String(255), nullable=False)
    whatsapp: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Si se borra la cuenta del candidato, se van sus respuestas.
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("candidate_profiles.id", ondelete="CASCADE"), index=True, nullable=True)
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True)
    link_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Coincidencia sólo por nombre: se muestra para confirmar, nunca se asocia sola.
    suggested_candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("candidate_profiles.id", ondelete="SET NULL"), nullable=True)
    ai_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    consent_version: Mapped[str] = mapped_column(String(20), nullable=False)
    # Puntaje de las preguntas de opción (código) y de las de texto (IA), 0–100.
    choice_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ai_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # pendiente | evaluada | sin_consentimiento | oposicion | sin_preguntas | error
    ai_status: Mapped[str] = mapped_column(String(30), nullable=False, default="pendiente")
    ai_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class JobFormAnswer(UUIDMixin, Base):
    __tablename__ = "job_form_answers"
    __table_args__ = (UniqueConstraint("response_id", "question_id", name="uq_job_form_answers_response_question"),)

    response_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("job_form_responses.id", ondelete="CASCADE"), index=True, nullable=False)
    question_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("job_form_questions.id", ondelete="CASCADE"), nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    selected: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Lo que dijo la IA (preguntas de texto): cumple | parcial | no_cumple | no_responde, y la frase
    # literal de la respuesta que lo justifica (validada en código).
    ai_verdict: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ai_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
