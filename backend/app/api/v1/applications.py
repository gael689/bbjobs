from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List, Optional
import uuid
import datetime
from pydantic import BaseModel
from app.api.deps import get_db, require_role, require_verified_company, get_current_user
from app.models.core import UserRole, User
from app.models.candidate import (
    CandidateProfile, Experience, Education, CandidateSkill, Language, Gender, Availability,
)
from app.models.company import CompanyProfile
from app.models.job import JobPosting, Application, ApplicationStatus, JobModerationStatus
from app.models.catalogs import Skill
from app.models.history import ApplicationStatusHistory
from app.models.payment import TalentUnlock
from app.services import other_processes as other_processes_service
from app.schemas.application import (
    ApplicationCreate, ApplicationResponse, ApplicationStatusUpdate,
    ApplicationNoteCreate, ApplicationNoteResponse,
)
from app.schemas.common import Paginated, PageQuery, PageSizeQuery, contar, recortar
from app.schemas.candidate import (
    CandidateFullProfile, ExperienceForCompany, EducationForCompany,
    SkillForCompany, LanguageForCompany, calculate_age,
)
from app.schemas.history import CandidateApplicationHistoryItem
from app.schemas.documents import SignedDocumentLink
from app.core.features import new_modules_enabled, require_new_modules
from app.services import application_events
from app.integrations.cloudinary_client import signed_document_url
from app.services.notifications import create_notification
from app.services.profile_completion import (
    compute_profile_completion, compute_profile_completion_bulk,
    compute_profile_completion_for_candidate, should_send_completion_reminder,
)
from app.services.applicant_stats import (
    ApplicantStats, compute_applicant_stats, franja_edad_de, franja_experiencia_de,
    anios_de_experiencia, etiqueta_educacion, educacion_mas_alta,
)
from app.services.settings import get_setting, recs_visibles_para_empresas
from app.models.ai import JobRecommendation
from app.services.applicant_search import (
    FiltrosPostulantes, Lado, aplicar_filtros, coincidencias, columna_estrella, columna_visto,
    conteos, filtros_postulantes,
)
from app.models.settings import SettingKey
from app.services.history import log_application_status_change, log_candidate_activity

router = APIRouter()


# ── Inline schema for enriched application view ───────────────────────────────

class CandidateSummary(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    # Para el botón de WhatsApp de la lista de postulantes. No es un dato nuevo para la empresa:
    # ya lo ve en el perfil completo (GET /me/company/candidates/{id}) de quien se postuló.
    phone: Optional[str] = None
    photo_url: Optional[str] = None
    cv_file_url: Optional[str] = None
    completion_percent: int = 0
    age: Optional[int] = None
    gender: Optional[Gender] = None
    has_own_transport: Optional[bool] = None
    availability: Optional[Availability] = None
    immediate_availability: Optional[bool] = None

    class Config:
        from_attributes = True


class ApplicationWithCandidateResponse(BaseModel):
    id: uuid.UUID
    candidate_id: uuid.UUID
    job_posting_id: uuid.UUID
    cover_letter: Optional[str] = None
    status: ApplicationStatus
    # El visto y la estrella son los del lado que pide: a la empresa le llegan los suyos y al
    # admin los de Talency (`admin_seen_at`, `admin_starred_at`). Nunca los del otro.
    seen_at: Optional[datetime.datetime] = None
    starred_at: Optional[datetime.datetime] = None
    status_updated_at: Optional[datetime.datetime] = None
    created_at: datetime.datetime
    updated_at: datetime.datetime
    # Por qué apareció con el buscador ("Experiencia: Soldador en Profertil"). Sólo con texto.
    match: Optional[str] = None
    # Observaciones privadas de la empresa que pide sobre esta persona (de cualquier búsqueda
    # suya). `None` para el admin y con la compuerta cerrada: nunca las de otra empresa.
    notes_count: Optional[int] = None
    # Puntaje de la IA para esta búsqueda (0-100) y si la IA ya lo evaluó requisito por requisito.
    # `None` si los recomendados no están visibles para quien pide, o si la persona no tiene
    # puntaje (se opuso a la IA o todavía no se calculó).
    ai_score: Optional[int] = None
    ai_evaluated: Optional[bool] = None
    candidate: Optional[CandidateSummary] = None

    class Config:
        from_attributes = True


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/jobs/{id}/apply", response_model=ApplicationResponse)
async def apply_to_job(
    id: uuid.UUID,
    payload: ApplicationCreate,
    current_user: User = Depends(require_role([UserRole.candidate])),
    db: AsyncSession = Depends(get_db)
):
    # Retrieve CandidateProfile
    result_candidate = await db.execute(select(CandidateProfile).where(CandidateProfile.user_id == current_user.id))
    candidate = result_candidate.scalar_one_or_none()
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate profile not found")

    # Check job exists, is active and fue aprobada por un admin (barrera dura de moderación)
    result_job = await db.execute(
        select(JobPosting).where(
            JobPosting.id == id,
            JobPosting.status == "active",
            JobPosting.moderation_status == JobModerationStatus.approved,
        )
    )
    job = result_job.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job posting not active or not found")

    # Check if already applied
    result_app = await db.execute(
        select(Application).where(Application.candidate_id == candidate.id, Application.job_posting_id == job.id)
    )
    if result_app.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Already applied to this job")

    app = Application(
        candidate_id=candidate.id,
        job_posting_id=job.id,
        cover_letter=payload.cover_letter,
        status=ApplicationStatus.new
    )
    db.add(app)
    # Flush para tener app.id disponible como FK del registro de historial (mismo patrón que
    # jobs.py::create_job_posting con job.id antes de crear JobPostingSkill).
    await db.flush()

    await log_application_status_change(
        db, application_id=app.id, from_status=None, to_status=ApplicationStatus.new,
    )
    await log_candidate_activity(
        db, candidate_id=candidate.id, event_type="application",
        summary=f"Se postuló a '{job.title}'",
    )

    company_result = await db.execute(select(CompanyProfile).where(CompanyProfile.id == job.company_id))
    company = company_result.scalar_one_or_none()
    if company:
        await create_notification(
            db,
            user_id=company.user_id,
            type="application_new",
            title="Nueva postulación",
            body=f"Recibiste una nueva postulación en '{job.title}'.",
            link="/dashboard/company/postulaciones",
        )

    # Confirmación al postulante (módulo en desarrollo: sólo con la compuerta abierta).
    from app.services.lifecycle import on_application_sent
    await on_application_sent(db, current_user.id, job)

    # Recordatorio de perfil incompleto — disparo contextual tras postularse, con throttle
    # para no repetir antes de REMINDER_MIN_INTERVAL_DAYS (ver services/profile_completion.py).
    completion = await compute_profile_completion_for_candidate(db, candidate)
    if should_send_completion_reminder(candidate, completion.percent):
        await create_notification(
            db,
            user_id=current_user.id,
            type="profile_incomplete",
            title="Tu experiencia merece un perfil completo",
            body=(
                f"Tu perfil está {completion.percent}% completo. Las empresas ven que te falta "
                "cargar datos — completalo para destacar frente a otros candidatos."
            ),
            link="/dashboard/candidate/perfil",
            ref_id=candidate.id,   # tope de 3 mails sin cambios en el perfil (catálogo)
            email_vars={"porcentaje": completion.percent},
        )
        candidate.last_completion_reminder_at = datetime.datetime.now(datetime.timezone.utc)

    await db.commit()
    await db.refresh(app)
    # Recomendados al instante (módulo en desarrollo): marca la búsqueda y la tarea de 10 min la
    # recalcula; varias postulaciones seguidas se juntan en un solo recálculo (debounce).
    from app.services.ai.realtime import request_recompute
    await request_recompute(job.id, "postulacion")
    return app

@router.get("/me/candidate/applications", response_model=List[ApplicationResponse])
async def my_applications(
    current_user: User = Depends(require_role([UserRole.candidate])),
    db: AsyncSession = Depends(get_db)
):
    result_candidate = await db.execute(select(CandidateProfile).where(CandidateProfile.user_id == current_user.id))
    candidate = result_candidate.scalar_one_or_none()

    result = await db.execute(select(Application).where(Application.candidate_id == candidate.id))
    return result.scalars().all()


@router.get("/me/candidate/applications/{application_id}/history", response_model=List[CandidateApplicationHistoryItem])
async def my_application_history(
    application_id: uuid.UUID,
    current_user: User = Depends(require_role([UserRole.candidate])),
    db: AsyncSession = Depends(get_db),
):
    result_candidate = await db.execute(select(CandidateProfile).where(CandidateProfile.user_id == current_user.id))
    candidate = result_candidate.scalar_one_or_none()
    if not candidate:
        raise HTTPException(status_code=404, detail="Postulación no encontrada")

    result_app = await db.execute(
        select(Application).where(Application.id == application_id, Application.candidate_id == candidate.id)
    )
    if not result_app.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Postulación no encontrada")

    result = await db.execute(
        select(ApplicationStatusHistory)
        .where(ApplicationStatusHistory.application_id == application_id)
        .order_by(ApplicationStatusHistory.created_at)
    )
    items = [
        CandidateApplicationHistoryItem(
            id=h.id, kind="status", from_status=h.from_status, to_status=h.to_status, created_at=h.created_at,
        )
        for h in result.scalars().all()
    ]
    # Las observaciones de la empresa son privadas: no salen por ningún endpoint de candidato.
    return items


class ApplicantCounts(BaseModel):
    """Los chips de la lista de postulantes: por estado, con estrella y sin ver. Sobre la
    búsqueda entera; la estrella y el visto son los del lado que pregunta."""
    total: int
    by_status: dict[str, int]
    starred: int
    unseen: int


async def ia_visible(db: AsyncSession, lado: Lado) -> bool:
    """¿Quien pide puede ver los puntajes de la IA en el listado? Lo mismo que la pestaña
    Recomendados: la empresa, si están visibles para empresas (fin del modo sombra); Talency,
    siempre que la IA esté activa. Con la compuerta de módulos nuevos cerrada, nadie."""
    if not new_modules_enabled():
        return False
    if lado == "empresa":
        return await recs_visibles_para_empresas(db)
    return await get_setting(db, SettingKey.ia_recomendaciones_activas)


async def listar_postulantes(
    db: AsyncSession,
    job_id: uuid.UUID,
    filtros: FiltrosPostulantes,
    *,
    lado: Lado,
    page: int,
    page_size: int,
    company_id: uuid.UUID | None = None,
) -> Paginated[ApplicationWithCandidateResponse]:
    """El listado de postulantes de una búsqueda, para la empresa y para el admin.

    El que llama ya validó el acceso a `job_id` (la empresa, contra su `company_id`). La
    estrella y el visto que viajan son los de `lado`: la empresa nunca recibe los de Talency ni
    al revés. Con `company_id` (sólo la empresa) y la compuerta abierta, cada fila trae cuántas
    observaciones privadas tiene esa empresa sobre la persona."""
    # select_from explícito: el buscador reusa esta consulta con otras columnas (la compuerta
    # del parecido) y sin él Postgres no sabría desde dónde arranca el JOIN.
    # Join con CandidateProfile en la consulta principal (antes era un SELECT por postulación):
    # también es lo que permite filtrar por los datos del candidato sin otra consulta.
    query = (
        select(Application, CandidateProfile)
        .select_from(Application)
        .join(CandidateProfile, Application.candidate_id == CandidateProfile.id)
        .where(Application.job_posting_id == job_id)
    )
    con_ia = await ia_visible(db, lado)
    query = await aplicar_filtros(db, query, filtros, lado=lado, con_ia=con_ia)

    total = await contar(db, query)
    rows = (await db.execute(query.offset((page - 1) * page_size).limit(page_size))).all()
    candidatos = [c for _a, c in rows]
    completions = await compute_profile_completion_bulk(db, candidatos)
    por_que = await coincidencias(db, candidatos, filtros.q)
    notas: dict[uuid.UUID, int] | None = None
    if company_id is not None and new_modules_enabled():
        notas = await application_events.count_notes_by_candidate(
            db, company_id=company_id, candidate_ids=[c.id for c in candidatos],
        )

    puntajes: dict[uuid.UUID, tuple[int, bool]] = {}
    if con_ia and candidatos:
        puntajes = {
            cid: (score, estado == "done")
            for cid, score, estado in (await db.execute(
                select(JobRecommendation.candidate_id, JobRecommendation.final_score, JobRecommendation.rerank_status)
                .where(JobRecommendation.job_id == job_id, JobRecommendation.source == "applicant",
                       JobRecommendation.candidate_id.in_([c.id for c in candidatos]))
            )).all()
        }

    estrella, visto = columna_estrella(lado), columna_visto(lado)
    items = [
        ApplicationWithCandidateResponse(
            id=app.id,
            candidate_id=app.candidate_id,
            job_posting_id=app.job_posting_id,
            cover_letter=app.cover_letter,
            status=app.status,
            seen_at=getattr(app, visto.key),
            starred_at=getattr(app, estrella.key),
            status_updated_at=app.status_updated_at,
            created_at=app.created_at,
            updated_at=app.updated_at,
            match=por_que.get(candidate.id),
            notes_count=None if notas is None else notas.get(candidate.id, 0),
            ai_score=puntajes[candidate.id][0] if candidate.id in puntajes else None,
            ai_evaluated=puntajes[candidate.id][1] if candidate.id in puntajes else None,
            candidate=CandidateSummary(
                id=candidate.id,
                first_name=candidate.first_name,
                last_name=candidate.last_name,
                phone=candidate.phone or None,
                photo_url=candidate.photo_url,
                cv_file_url=candidate.cv_file_url,
                completion_percent=completions[candidate.id].percent,
                age=calculate_age(candidate.birth_date),
                gender=candidate.gender,
                has_own_transport=candidate.has_own_transport,
                availability=candidate.availability,
                immediate_availability=candidate.immediate_availability,
            ),
        )
        for app, candidate in rows
    ]
    return Paginated(items=items, total=total, page=page, page_size=page_size)


async def _job_de_la_empresa(db: AsyncSession, job_id: uuid.UUID, company: CompanyProfile) -> JobPosting:
    job = (await db.execute(
        select(JobPosting).where(JobPosting.id == job_id, JobPosting.company_id == company.id)
    )).scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found or not owned by company")
    return job


@router.get("/me/company/jobs/{id}/applications", response_model=Paginated[ApplicationWithCandidateResponse])
async def list_job_applications(
    id: uuid.UUID,
    page: int = PageQuery,
    page_size: int = PageSizeQuery,
    filtros: FiltrosPostulantes = Depends(filtros_postulantes),
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db)
):
    job = await _job_de_la_empresa(db, id, company)
    return await listar_postulantes(
        db, job.id, filtros, lado="empresa", page=page, page_size=page_size, company_id=company.id,
    )


@router.get("/me/company/jobs/{id}/applications/counts", response_model=ApplicantCounts)
async def job_application_counts(
    id: uuid.UUID,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    job = await _job_de_la_empresa(db, id, company)
    return ApplicantCounts(**await conteos(db, job.id, lado="empresa"))


class StarResponse(BaseModel):
    starred_at: Optional[datetime.datetime] = None


async def _postulacion_de_la_empresa(
    db: AsyncSession, app_id: uuid.UUID, company: CompanyProfile
) -> Application:
    """La postulación sólo si es de una búsqueda de esta empresa. 404 y no 403 para no
    confirmar que existe."""
    app = (await db.execute(
        select(Application)
        .join(JobPosting, Application.job_posting_id == JobPosting.id)
        .where(Application.id == app_id, JobPosting.company_id == company.id)
    )).scalar_one_or_none()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    return app


@router.put("/me/company/applications/{app_id}/star", response_model=StarResponse)
async def star_application(
    app_id: uuid.UUID,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    """La estrella de la empresa. Privada a propósito: no cambia el estado, no entra al
    historial y no le avisa al postulante (cada cambio de estado sí le avisa, por eso la
    estrella no puede ser un estado)."""
    app = await _postulacion_de_la_empresa(db, app_id, company)
    # Se lee antes del commit: después los atributos quedan vencidos y releerlos en async falla.
    starred_at = app.company_starred_at
    if starred_at is None:
        starred_at = datetime.datetime.now(datetime.timezone.utc)
        app.company_starred_at = starred_at
        await db.commit()
    return StarResponse(starred_at=starred_at)


@router.delete("/me/company/applications/{app_id}/star", response_model=StarResponse)
async def unstar_application(
    app_id: uuid.UUID,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    app = await _postulacion_de_la_empresa(db, app_id, company)
    if app.company_starred_at is not None:
        app.company_starred_at = None
        await db.commit()
    return StarResponse(starred_at=None)


@router.get("/me/company/jobs/{id}/applications/stats", response_model=ApplicantStats)
async def job_applicant_stats(
    id: uuid.UUID,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    result_job = await db.execute(select(JobPosting).where(JobPosting.id == id, JobPosting.company_id == company.id))
    job = result_job.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found or not owned by company")

    candidate_ids = (
        await db.execute(select(Application.candidate_id).where(Application.job_posting_id == job.id))
    ).scalars().all()
    return await compute_applicant_stats(db, candidate_ids)


class CompanyApplicationCounts(BaseModel):
    """Conteos de postulaciones de la empresa, agregados en la base.

    Existen porque la pantalla de Estadísticas los armaba pidiendo la lista completa de
    postulantes de **cada** búsqueda y contando en el navegador: un request por búsqueda, y
    cada uno disparaba su propio N+1. Dos `GROUP BY` dan lo mismo en dos consultas."""
    total: int
    by_status: dict[str, int]
    by_job: dict[uuid.UUID, int]


@router.get("/me/company/applications/counts", response_model=CompanyApplicationCounts)
async def company_application_counts(
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    base = (
        select(Application.status, func.count(Application.id))
        .join(JobPosting, Application.job_posting_id == JobPosting.id)
        .where(JobPosting.company_id == company.id)
    )
    por_estado = {
        str(estado): int(n) for estado, n in (await db.execute(base.group_by(Application.status))).all()
    }
    por_busqueda = {
        job_id: int(n)
        for job_id, n in (
            await db.execute(
                select(Application.job_posting_id, func.count(Application.id))
                .join(JobPosting, Application.job_posting_id == JobPosting.id)
                .where(JobPosting.company_id == company.id)
                .group_by(Application.job_posting_id)
            )
        ).all()
    }
    return CompanyApplicationCounts(
        total=sum(por_estado.values()), by_status=por_estado, by_job=por_busqueda
    )


@router.get("/me/company/applications/stats", response_model=ApplicantStats)
async def company_applicant_stats(
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    candidate_ids = (
        await db.execute(
            select(Application.candidate_id)
            .join(JobPosting, Application.job_posting_id == JobPosting.id)
            .where(JobPosting.company_id == company.id)
        )
    ).scalars().all()
    return await compute_applicant_stats(db, candidate_ids)


async def build_candidate_full_profile(db: AsyncSession, candidate_id: uuid.UUID) -> CandidateFullProfile:
    """Arma el perfil completo de un candidato (experiencia, educación, skills, idiomas, %
    de perfil completo). Sin chequeo de acceso — cada llamador aplica el suyo (la empresa sólo
    si el candidato se postuló a una de sus búsquedas; el admin sin restricción)."""
    result_profile = await db.execute(
        select(CandidateProfile).where(CandidateProfile.id == candidate_id)
    )
    profile = result_profile.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Candidato no encontrado")

    experiences_result = await db.execute(
        select(Experience).where(Experience.candidate_id == candidate_id)
    )
    experiences = [
        ExperienceForCompany(
            company_name=e.company_name,
            role_title=e.role_title,
            start_date=e.start_date,
            end_date=e.end_date,
            description=e.description,
        )
        for e in experiences_result.scalars().all()
    ]

    educations_result = await db.execute(
        select(Education).where(Education.candidate_id == candidate_id)
    )
    educations = [
        EducationForCompany(
            institution=e.institution,
            degree=e.degree,
            level=str(e.level),
            start_date=e.start_date,
            end_date=e.end_date,
            status=str(e.status),
        )
        for e in educations_result.scalars().all()
    ]

    # Ordenadas por el orden del catálogo (blandas primero, después técnicas, y dentro de cada
    # grupo el orden que definió Talency) — así la empresa las lee siempre igual.
    skills_result = await db.execute(
        select(Skill)
        .join(CandidateSkill, CandidateSkill.skill_id == Skill.id)
        .where(CandidateSkill.candidate_id == candidate_id)
        .order_by(Skill.category.asc(), Skill.sort_order.asc())
    )
    skills = [
        SkillForCompany(skill_name=skill.name, category=skill.category)
        for skill in skills_result.scalars().all()
    ]

    languages_result = await db.execute(
        select(Language).where(Language.candidate_id == candidate_id)
    )
    languages = [
        LanguageForCompany(language_name=lang.language_name, level=str(lang.level))
        for lang in languages_result.scalars().all()
    ]

    completion = compute_profile_completion(
        profile,
        has_experience=len(experiences) > 0,
        has_education=len(educations) > 0,
        has_skills=len(skills) > 0,
        has_languages=len(languages) > 0,
    )

    return CandidateFullProfile(
        id=profile.id,
        first_name=profile.first_name,
        last_name=profile.last_name,
        phone=profile.phone,
        photo_url=profile.photo_url,
        summary=profile.summary,
        cv_file_url=profile.cv_file_url,
        age=calculate_age(profile.birth_date),
        gender=profile.gender,
        has_own_transport=profile.has_own_transport,
        availability=profile.availability,
        immediate_availability=profile.immediate_availability,
        completion_percent=completion.percent,
        accepts_remote=profile.accepts_remote,
        accepts_hybrid=profile.accepts_hybrid,
        accepts_onsite=profile.accepts_onsite,
        experience=experiences,
        education=educations,
        skills=skills,
        other_skill=profile.other_skill,
        languages=languages,
    )


async def _assert_candidate_applied_to_company(
    db: AsyncSession, candidate_id: uuid.UUID, company: CompanyProfile
) -> None:
    """La empresa sólo puede ver a un candidato que se postuló a alguna de sus búsquedas.
    Único punto de control — lo comparten el perfil completo y el link al CV."""
    # LIMIT 1 + first(): el chequeo sólo necesita saber *si existe al menos una* postulación.
    # Con scalar_one_or_none() sobre el JOIN sin límite, un candidato postulado a dos búsquedas
    # de la misma empresa devolvía dos filas y SQLAlchemy tiraba MultipleResultsFound → 500
    # ("Error al cargar el perfil del candidato" en el panel de la empresa).
    result = await db.execute(
        select(Application.id)
        .join(JobPosting, Application.job_posting_id == JobPosting.id)
        .where(
            Application.candidate_id == candidate_id,
            JobPosting.company_id == company.id,
        )
        .limit(1)
    )
    if not result.first():
        raise HTTPException(status_code=403, detail="No tenés acceso al perfil de este candidato")


async def _marcar_visto(
    db: AsyncSession, company: CompanyProfile, candidate_id: uuid.UUID, application_id: Optional[uuid.UUID]
) -> None:
    """Completa `seen_at` de la postulación desde la que la empresa abrió la ficha o el CV.

    Sólo la marca de "ya lo vi" (la fila queda distinta en la lista y sirve el filtro "Sin
    ver"): sin cambio de estado y sin aviso al postulante. Un solo UPDATE con `seen_at IS NULL`:
    la segunda vez no hace nada. Si la postulación no es de esta empresa o de este candidato,
    no toca nada y no avisa por qué.

    Con la compuerta de módulos nuevos abierta delega en `application_events.mark_seen`, que
    además pasa la postulación a "Perfil revisado" y le avisa al postulante ("Vieron tu CV",
    uno por día como máximo)."""
    if new_modules_enabled():
        await application_events.mark_seen(
            db, company=company, candidate_id=candidate_id, application_id=application_id,
        )
        await db.commit()
        return
    if application_id is None:
        return
    de_la_empresa = select(JobPosting.id).where(JobPosting.company_id == company.id)
    res = await db.execute(
        Application.__table__.update()
        .where(
            Application.id == application_id,
            Application.candidate_id == candidate_id,
            Application.job_posting_id.in_(de_la_empresa),
            Application.seen_at.is_(None),
        )
        .values(seen_at=func.now())
    )
    if res.rowcount:
        await db.commit()


@router.get("/me/company/candidates/{candidate_id}/cv/link", response_model=SignedDocumentLink)
async def get_candidate_cv_link(
    candidate_id: uuid.UUID,
    attachment: bool = False,
    application_id: Optional[uuid.UUID] = Query(None, description="Desde qué postulación se abre (marca visto)"),
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    """Link firmado al CV de un postulante. Vence a los pocos minutos: si se reenvía, se muere."""
    await _assert_candidate_applied_to_company(db, candidate_id, company)
    await _marcar_visto(db, company, candidate_id, application_id)

    profile = (await db.execute(
        select(CandidateProfile).where(CandidateProfile.id == candidate_id)
    )).scalar_one_or_none()
    if not profile or not profile.cv_file_url:
        raise HTTPException(status_code=404, detail="El candidato no tiene CV cargado")

    url = signed_document_url(profile.cv_file_url, attachment=attachment)
    if not url:
        raise HTTPException(status_code=502, detail="No se pudo generar el link al CV")
    return SignedDocumentLink(url=url)


@router.get("/me/company/candidates/{candidate_id}", response_model=CandidateFullProfile)
async def get_candidate_full_profile(
    candidate_id: uuid.UUID,
    application_id: Optional[uuid.UUID] = Query(None, description="Desde qué postulación se abre (marca visto)"),
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns the full profile of a candidate only if they have applied
    to at least one of this company's job postings.
    """
    await _assert_candidate_applied_to_company(db, candidate_id, company)
    await _marcar_visto(db, company, candidate_id, application_id)
    return await build_candidate_full_profile(db, candidate_id)


@router.patch("/me/company/applications/{app_id}/status", response_model=ApplicationResponse)
async def update_application_status(
    app_id: uuid.UUID,
    payload: ApplicationStatusUpdate,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db)
):
    app = await application_events.company_application(db, company, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")

    # Estado, historial, aviso al postulante y la observación opcional (privada): todo en el
    # servicio. La observación se ignora con la compuerta de módulos nuevos cerrada.
    try:
        await application_events.change_status(
            db, company=company, app=app, new_status=payload.status,
            note=payload.note, note_tags=payload.note_tags,
        )
    except application_events.NoteError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)

    await db.commit()
    await db.refresh(app)
    return app


@router.post(
    "/me/company/applications/{app_id}/status-preview",
    dependencies=[Depends(require_new_modules)],
)
async def preview_application_status_email(
    app_id: uuid.UUID,
    payload: ApplicationStatusUpdate,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    """El mail que le llegaría al postulante con este cambio de estado. No cambia nada."""
    app = await application_events.company_application(db, company, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Postulación no encontrada")
    return await application_events.status_email_preview(
        db, company=company, app=app, new_status=payload.status,
    )


# ── "Está en otro proceso" (Eugenia, 22/10/2026; detrás de un interruptor de producto) ─────

class OtherProcessesResponse(BaseModel):
    """Sólo un número: nunca la empresa, la búsqueda ni una fecha. 0 con el interruptor
    apagado."""
    en_proceso: int


@router.get("/me/company/applications/{app_id}/other-processes", response_model=OtherProcessesResponse)
async def other_processes(
    app_id: uuid.UUID,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    """Cuántas veces la persona de esta postulación está En proceso o Seleccionada en otras
    empresas (últimos 90 días). Una postulación de otra empresa da 404."""
    app = await application_events.company_application(db, company, app_id)
    if not app:
        raise HTTPException(status_code=404, detail="Postulación no encontrada")
    n = await other_processes_service.count_other_processes(
        db, company_id=company.id, candidate_id=app.candidate_id,
    )
    return OtherProcessesResponse(en_proceso=n)


# ── Observaciones de la empresa sobre una persona (módulo nuevo, detrás de la compuerta) ──
# Siempre privadas: no le llegan al postulante. Toda consulta filtra por company_id; una persona
# o una observación de otra empresa da 404 (no 403, para no confirmar que existe). Talency las lee
# en sólo lectura por `GET /admin/candidates/{id}/notes`, con registro de cada lectura.

async def _assert_candidate_accessible(db: AsyncSession, candidate_id: uuid.UUID, company: CompanyProfile) -> None:
    """La empresa puede anotar sobre una persona que se postuló a una búsqueda suya o que
    desbloqueó en la Base de Talento. Si no, 404."""
    postulo = (await db.execute(
        select(Application.id)
        .join(JobPosting, Application.job_posting_id == JobPosting.id)
        .where(Application.candidate_id == candidate_id, JobPosting.company_id == company.id)
        .limit(1)
    )).first()
    desbloqueo = (await db.execute(
        select(TalentUnlock.id)
        .where(TalentUnlock.company_id == company.id, TalentUnlock.candidate_id == candidate_id)
        .limit(1)
    )).first()
    if not postulo and not desbloqueo:
        raise HTTPException(status_code=404, detail="Candidato no encontrado")


@router.get(
    "/me/company/candidates/{candidate_id}/notes",
    response_model=List[ApplicationNoteResponse],
    dependencies=[Depends(require_new_modules)],
)
async def list_candidate_notes(
    candidate_id: uuid.UUID,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    await _assert_candidate_accessible(db, candidate_id, company)
    return await application_events.list_candidate_notes(db, company=company, candidate_id=candidate_id)


@router.post(
    "/me/company/candidates/{candidate_id}/notes",
    response_model=ApplicationNoteResponse,
    status_code=201,
    dependencies=[Depends(require_new_modules)],
)
async def create_candidate_note(
    candidate_id: uuid.UUID,
    payload: ApplicationNoteCreate,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    await _assert_candidate_accessible(db, candidate_id, company)
    app = None
    if payload.application_id is not None:
        app = await application_events.company_application(db, company, payload.application_id)
        if not app:
            raise HTTPException(status_code=404, detail="Postulación no encontrada")
    try:
        nota = await application_events.add_note(
            db, company=company, candidate_id=candidate_id, body=payload.body,
            application=app, tags=payload.tags,
        )
    except application_events.NoteError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    await db.commit()
    await db.refresh(nota)
    nota.job_title = None
    if app is not None:
        nota.job_title = (await db.execute(
            select(JobPosting.title).where(JobPosting.id == app.job_posting_id)
        )).scalar_one_or_none()
    return nota


@router.delete(
    "/me/company/notes/{note_id}",
    status_code=204,
    dependencies=[Depends(require_new_modules)],
)
async def delete_candidate_note(
    note_id: uuid.UUID,
    company: CompanyProfile = Depends(require_verified_company),
    db: AsyncSession = Depends(get_db),
):
    if not await application_events.delete_note(db, company=company, note_id=note_id):
        raise HTTPException(status_code=404, detail="Observación no encontrada")
    await db.commit()


# ── Comparativa del candidato ─────────────────────────────────────────────────

class CandidateComparison(BaseModel):
    """Los mismos gráficos que ve la empresa, más dónde está parado el candidato.

    `mi_*` es la etiqueta de la franja propia, para pintarla distinto. Se manda la etiqueta y
    no un índice: si mañana cambian las franjas, el frontend no queda apuntando a la barra
    equivocada en silencio."""
    stats: ApplicantStats
    mi_franja_edad: Optional[str] = None
    mi_franja_experiencia: Optional[str] = None
    mi_educacion: Optional[str] = None
    mis_habilidades: List[str] = []


@router.get("/me/candidate/applications/{application_id}/comparison", response_model=CandidateComparison)
async def my_application_comparison(
    application_id: uuid.UUID,
    current_user: User = Depends(require_role([UserRole.candidate])),
    db: AsyncSession = Depends(get_db),
):
    """Cómo se compara el candidato con el resto de los postulantes **de esa misma vacante**.

    Nunca contra todo el portal: Eugenia fue explícita en eso ("sólo la comparativa entre los
    postulantes de esa vacante"). Comparar contra el portal entero mezclaría un aviso de
    depósito con uno de sistemas y el número no querría decir nada.

    Se puede apagar desde el panel de Talency mientras el volumen sea bajo: con 3 postulantes,
    "el 33% tiene secundario" señala a una persona concreta.
    """
    if not await get_setting(db, SettingKey.stats_visibles_para_candidatos):
        raise HTTPException(
            status_code=404,
            detail="Las estadísticas comparativas todavía no están disponibles.",
        )

    result_candidate = await db.execute(
        select(CandidateProfile).where(CandidateProfile.user_id == current_user.id)
    )
    candidate = result_candidate.scalar_one_or_none()
    if not candidate:
        raise HTTPException(status_code=404, detail="Perfil de candidato no encontrado")

    result_app = await db.execute(
        select(Application).where(
            Application.id == application_id,
            Application.candidate_id == candidate.id,
        )
    )
    app = result_app.scalar_one_or_none()
    if not app:
        raise HTTPException(status_code=404, detail="Postulación no encontrada")

    candidate_ids = (await db.execute(
        select(Application.candidate_id).where(Application.job_posting_id == app.job_posting_id)
    )).scalars().all()
    stats = await compute_applicant_stats(db, candidate_ids)

    experiencias = (await db.execute(
        select(Experience).where(Experience.candidate_id == candidate.id)
    )).scalars().all()
    educaciones = (await db.execute(
        select(Education).where(Education.candidate_id == candidate.id)
    )).scalars().all()
    mis_skills = (await db.execute(
        select(Skill.name)
        .join(CandidateSkill, CandidateSkill.skill_id == Skill.id)
        .where(CandidateSkill.candidate_id == candidate.id)
    )).scalars().all()

    return CandidateComparison(
        stats=stats,
        mi_franja_edad=franja_edad_de(calculate_age(candidate.birth_date)),
        mi_franja_experiencia=franja_experiencia_de(
            anios_de_experiencia(experiencias) if experiencias else 0.0
        ),
        mi_educacion=etiqueta_educacion(educacion_mas_alta(educaciones)),
        mis_habilidades=list(mis_skills),
    )
