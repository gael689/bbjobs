import csv
import io
from dataclasses import dataclass
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, desc, or_
from typing import List, Optional
from datetime import datetime, timezone, timedelta
import uuid

from app.api.deps import get_db, require_role
from app.models.core import User, UserRole, AdminProfile
from app.models.company import CompanyProfile, VerificationStatus
from app.models.candidate import CandidateProfile, Education, Experience, Gender, Availability
from app.models.catalogs import Industry, Zone
from app.models.job import JobPosting, Application, JobPostingStatus, JobModerationStatus
from app.models.alerts import AuditLog
from app.models.contact import ContactMessage
from app.models.history import ApplicationStatusHistory, CandidateActivityLog
from app.models.payment import Payment, PaymentType, JobFeature, JobFeatureStatus
from app.services.notifications import create_notification
from app.services import application_events
from app.schemas.application import AdminCandidateNoteResponse
from app.services.account_deletion import AccountDeletionError, delete_account, preview_deletion
from app.services.profile_completion import compute_profile_completion_bulk
from app.services.applicant_stats import (
    ApplicantStats, compute_applicant_stats, get_highest_education_level,
)
from app.services.job_features import end_active_feature_for_job
from app.services import indexing
from app.core.urls import job_public_path, job_public_url
from app.services.job_status import can_admin_reopen
from app.services.settings import get_all_settings, get_setting, set_setting
from app.models.settings import NEW_MODULE_SETTINGS, SettingKey
from app.core.csv_seguro import celda_csv
from app.core.features import new_modules_enabled, require_new_modules
from app.integrations.clerk_client import create_clerk_user
from app.integrations.cloudinary_client import signed_document_url
from app.schemas.candidate import calculate_age, CandidateFullProfile
from app.schemas.common import Paginated, PageQuery, PageSizeQuery, contar, recortar
from app.schemas.documents import SignedDocumentLink
from app.schemas.contact import ContactMessageResponse
from app.schemas.history import ApplicationStatusHistoryResponse, CandidateActivityLogResponse
from app.schemas.payment import FeatureHistoryItem
from app.schemas.job import JobPostingUpdate
from app.api.v1.applications import (
    ApplicantCounts, ApplicationWithCandidateResponse, StarResponse, build_candidate_full_profile,
    listar_postulantes,
)
from app.services.applicant_search import (
    FiltrosPostulantes, condiciones_texto, conteos, filtros_postulantes,
)
from pydantic import BaseModel

router = APIRouter()


def _birth_date_cutoff(years_ago: int):
    """Igual criterio que app/api/v1/applications.py::_birth_date_cutoff — se duplica (no se
    importa entre routers) para no acoplar admin/applications sólo por este helper."""
    import datetime
    today = datetime.date.today()
    try:
        return today.replace(year=today.year - years_ago)
    except ValueError:
        return today.replace(month=2, day=28, year=today.year - years_ago)


# ── Schemas ──────────────────────────────────────────────────────────────────

class CompanyAdminResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    legal_name: str
    cuit: str
    industry_id: uuid.UUID
    industry_name: Optional[str] = None
    province: Optional[str] = None
    city: Optional[str] = None
    employee_count: Optional[str] = None
    responsible_full_name: str
    responsible_phone: str
    responsible_email: str
    responsible_position: Optional[str] = None
    website: Optional[str] = None
    description: Optional[str] = None
    logo_url: Optional[str] = None
    verification_status: VerificationStatus
    verified_at: Optional[datetime] = None
    verification_notes: Optional[str] = None
    is_anonymized: bool
    created_at: datetime

    class Config:
        from_attributes = True


class VerifyCompanyPayload(BaseModel):
    action: str  # "approve" | "reject"
    notes: Optional[str] = None


class CandidateAdminResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    first_name: str
    last_name: str
    phone: str
    photo_url: Optional[str] = None
    cv_file_url: Optional[str] = None
    cv_uploaded_at: Optional[datetime] = None
    age: Optional[int] = None
    gender: Optional[Gender] = None
    has_own_transport: Optional[bool] = None
    availability: Optional[Availability] = None
    immediate_availability: Optional[bool] = None
    highest_education_level: Optional[str] = None
    completion_percent: int = 0
    # La búsqueda de texto lo encontró sólo dentro del PDF del CV (no en el perfil).
    found_in_cv: bool = False

    class Config:
        from_attributes = True


class JobAdminResponse(BaseModel):
    id: uuid.UUID
    company_id: Optional[uuid.UUID] = None
    title: str
    description: str
    modality: str
    status: JobPostingStatus
    company_legal_name_snapshot: str
    company_verification_status: Optional[VerificationStatus] = None
    published_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    duration_days: int
    moderation_status: JobModerationStatus
    moderation_notes: Optional[str] = None
    is_featured: bool = False
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: Optional[str] = None
    salary_visible: bool = False
    benefits: Optional[str] = None
    preferred_gender: Optional[str] = None  # interno: Talency lo ve, el público no
    # Señales de la IA para la lista de pendientes (sólo con la IA activa y el vector ya
    # calculado al publicar). Orientativas: la IA no aprueba ni rechaza nada.
    ai_flags: Optional["JobAiFlags"] = None

    class Config:
        from_attributes = True


class JobAiFlags(BaseModel):
    possible_duplicate: bool = False
    duplicate_count: int = 0
    duplicate_of: Optional[str] = None          # título de la más parecida
    duplicate_company: Optional[str] = None
    duplicate_same_company: bool = False
    duplicate_similarity: Optional[float] = None
    sector_current: Optional[str] = None
    sector_suggested: Optional[str] = None


JobAdminResponse.model_rebuild()


class ModerateJobPayload(BaseModel):
    action: str  # "approve" | "reject"
    notes: Optional[str] = None


class DashboardMetrics(BaseModel):
    total_companies: int
    pending_companies: int
    verified_companies: int
    total_candidates: int
    total_jobs: int
    pending_jobs: int
    total_applications: int
    pending_contact_messages: int
    total_revenue_featured: float




class CreateAdminPayload(BaseModel):
    email: str
    password: str
    full_name: str


class TrendPoint(BaseModel):
    date: str  # YYYY-MM-DD
    jobs_created: int
    applications: int


class DashboardTrends(BaseModel):
    points: List[TrendPoint]  # 7 puntos, del más viejo al más nuevo


# ── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/admin/dashboard", response_model=DashboardMetrics)
async def get_dashboard_metrics(
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    # deleted_at: las cuentas dadas de baja en modo lápida (services/account_deletion.py)
    # conservan la fila, pero no cuentan como empresas ni candidatos del portal.
    total_companies = (await db.execute(
        select(func.count()).select_from(CompanyProfile).where(CompanyProfile.deleted_at.is_(None))
    )).scalar()
    pending_companies = (await db.execute(
        select(func.count()).select_from(CompanyProfile)
        .where(CompanyProfile.verification_status == VerificationStatus.pending, CompanyProfile.deleted_at.is_(None))
    )).scalar()
    verified_companies = (await db.execute(
        select(func.count()).select_from(CompanyProfile)
        .where(CompanyProfile.verification_status == VerificationStatus.verified, CompanyProfile.deleted_at.is_(None))
    )).scalar()
    total_candidates = (await db.execute(
        select(func.count()).select_from(CandidateProfile).where(CandidateProfile.deleted_at.is_(None))
    )).scalar()
    total_jobs = (await db.execute(
        select(func.count()).select_from(JobPosting).where(JobPosting.deleted_at.is_(None))
    )).scalar()
    pending_jobs = (await db.execute(
        select(func.count()).select_from(JobPosting)
        .where(
            JobPosting.moderation_status == JobModerationStatus.pending_review,
            JobPosting.deleted_at.is_(None),
        )
    )).scalar()
    total_applications = (await db.execute(select(func.count()).select_from(Application))).scalar()
    pending_contact_messages = (await db.execute(
        select(func.count()).select_from(ContactMessage).where(ContactMessage.resolved == False)
    )).scalar()
    total_revenue_featured = (await db.execute(
        select(func.coalesce(func.sum(Payment.amount), 0))
        .where(Payment.type == PaymentType.job_feature, Payment.mp_status == "approved")
    )).scalar()

    return DashboardMetrics(
        total_companies=total_companies or 0,
        pending_companies=pending_companies or 0,
        verified_companies=verified_companies or 0,
        total_candidates=total_candidates or 0,
        total_jobs=total_jobs or 0,
        pending_jobs=pending_jobs or 0,
        total_applications=total_applications or 0,
        pending_contact_messages=pending_contact_messages or 0,
        total_revenue_featured=float(total_revenue_featured or 0),
    )


@router.get("/admin/dashboard/trends", response_model=DashboardTrends)
async def get_dashboard_trends(
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Serie de los últimos 7 días (hoy incluido) para los sparklines del panel — agregado por
    día en SQL, no traído fila por fila. Días sin actividad no tienen fila en el resultado del
    GROUP BY; se completan en 0 acá para que el frontend siempre reciba 7 puntos seguidos."""
    today = datetime.now(timezone.utc).date()
    start_date = today - timedelta(days=6)
    start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)

    jobs_result = await db.execute(
        select(func.date(JobPosting.created_at).label("d"), func.count())
        .where(JobPosting.created_at >= start_dt, JobPosting.deleted_at.is_(None))
        .group_by("d")
    )
    jobs_by_day = {row[0].isoformat(): row[1] for row in jobs_result.all()}

    apps_result = await db.execute(
        select(func.date(Application.created_at).label("d"), func.count())
        .where(Application.created_at >= start_dt)
        .group_by("d")
    )
    apps_by_day = {row[0].isoformat(): row[1] for row in apps_result.all()}

    points = []
    for i in range(7):
        day = (start_date + timedelta(days=i)).isoformat()
        points.append(TrendPoint(
            date=day,
            jobs_created=jobs_by_day.get(day, 0),
            applications=apps_by_day.get(day, 0),
        ))

    return DashboardTrends(points=points)


@router.get("/admin/companies", response_model=Paginated[CompanyAdminResponse])
async def list_companies(
    status: Optional[VerificationStatus] = Query(None),
    page: int = PageQuery,
    page_size: int = PageSizeQuery,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Ojo: este listado tiene dos consumidores con necesidades opuestas. El panel de Empresas
    lo pagina de a 20, pero el `<select>` de "asignar desbloqueos" (dashboard/admin/talento)
    necesita **todas** las verificadas o hay empresas que no se pueden elegir. No se abre una
    ruta de catálogo aparte para eso: ese consumidor recorre las páginas hasta juntar `total`
    (cargarTodasLasPaginas en frontend/src/hooks/useListaPaginada.ts), así el tope de 100 sigue
    valiendo para todos y no queda un endpoint sin techo que baje la tabla entera de una."""
    # JOIN con Industry para resolver el nombre del rubro — CompanyProfile sólo guarda el
    # UUID y no tiene relationship cargada, así que antes de esto el admin nunca veía el
    # rubro (ver MODIFICACIONES-EUGENIA-2026-08-14-PLAN.md, B1).
    q = select(CompanyProfile, Industry.name).join(
        Industry, CompanyProfile.industry_id == Industry.id
    ).where(CompanyProfile.deleted_at.is_(None))
    if status:
        q = q.where(CompanyProfile.verification_status == status)
    # Las pendientes primero (es lo que hay que atender), y de ahí las más nuevas. El desempate
    # por id no es cosmético: con sólo el criterio de "pendiente sí/no", dos empresas del mismo
    # grupo podían salir en distinto orden entre página y página y el OFFSET repetía una.
    q = q.order_by(
        (CompanyProfile.verification_status == VerificationStatus.pending).desc(),
        CompanyProfile.created_at.desc(),
        CompanyProfile.id.desc(),
    )
    total = await contar(db, q)
    result = await db.execute(q.offset((page - 1) * page_size).limit(page_size))
    items = [
        CompanyAdminResponse.model_validate(company, from_attributes=True).model_copy(
            update={"industry_name": industry_name}
        )
        for company, industry_name in result.all()
    ]
    return Paginated(items=items, total=total, page=page, page_size=page_size)


@router.patch("/admin/companies/{company_id}/verify")
async def verify_company(
    company_id: uuid.UUID,
    payload: VerifyCompanyPayload,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    if payload.action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action debe ser 'approve' o 'reject'")

    result = await db.execute(select(CompanyProfile).where(CompanyProfile.id == company_id))
    company = result.scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada")

    if payload.action == "approve":
        company.verification_status = VerificationStatus.verified
        company.verified_at = datetime.now(timezone.utc)
        notif_type = "company_verified"
        notif_title = "¡Tu empresa fue verificada!"
        notif_body = "Tu empresa fue verificada exitosamente. Ya podés publicar búsquedas laborales en BBJobs."
    else:
        company.verification_status = VerificationStatus.rejected
        notif_type = "company_rejected"
        notif_title = "Verificación rechazada"
        notif_body = (
            f"Tu solicitud de verificación fue rechazada. "
            f"{('Motivo: ' + payload.notes) if payload.notes else 'Contactá al administrador para más información.'}"
        )

    if payload.notes:
        company.verification_notes = payload.notes

    await create_notification(
        db,
        user_id=company.user_id,
        type=notif_type,
        title=notif_title,
        body=notif_body,
        link="/dashboard/company",
        email_vars={"detalle": payload.notes or ""},
    )

    # Audit trail
    audit = AuditLog(
        admin_user_id=admin.id,
        action=f"company_{payload.action}",
        target_entity="company_profiles",
        target_id=company.id,
        notes=payload.notes,
    )
    db.add(audit)

    await db.commit()
    return {"status": "ok", "verification_status": company.verification_status}


@router.patch("/admin/companies/{company_id}/suspend")
async def suspend_company(
    company_id: uuid.UUID,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(CompanyProfile).where(CompanyProfile.id == company_id))
    company = result.scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada")

    if company.verification_status == VerificationStatus.suspended:
        raise HTTPException(status_code=400, detail="La empresa ya está suspendida")

    company.verification_status = VerificationStatus.suspended

    # Pause all active job postings
    active_jobs_result = await db.execute(
        select(JobPosting).where(
            JobPosting.company_id == company_id,
            JobPosting.status == JobPostingStatus.active
        )
    )
    active_jobs = active_jobs_result.scalars().all()
    cambios_indexing = []
    for job in active_jobs:
        antes = indexing.snapshot(job)
        job.status = JobPostingStatus.paused
        cambios_indexing.append(indexing.change_for(antes, job))

    await create_notification(
        db,
        user_id=company.user_id,
        type="company_suspended",
        title="Tu empresa fue suspendida",
        body="Tu empresa ha sido suspendida por el equipo de BBJobs. Contactanos para más información.",
        link="/dashboard/company",
    )

    # Audit trail
    audit = AuditLog(
        admin_user_id=admin.id,
        action="company_suspend",
        target_entity="company_profiles",
        target_id=company.id,
        notes=f"Suspended. {len(active_jobs)} active job(s) paused.",
    )
    db.add(audit)

    await db.commit()
    indexing.notify(cambios_indexing)
    return {"status": "ok", "verification_status": VerificationStatus.suspended, "jobs_paused": len(active_jobs)}


@router.patch("/admin/companies/{company_id}/reactivate")
async def reactivate_company(
    company_id: uuid.UUID,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(CompanyProfile).where(CompanyProfile.id == company_id))
    company = result.scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada")

    if company.verification_status != VerificationStatus.suspended:
        raise HTTPException(status_code=400, detail="La empresa no está suspendida")

    company.verification_status = VerificationStatus.verified
    company.verified_at = datetime.now(timezone.utc)

    await create_notification(
        db,
        user_id=company.user_id,
        type="company_reactivated",
        title="Tu empresa fue reactivada",
        body="Tu empresa ha sido reactivada. Ya podés volver a gestionar tus búsquedas laborales en BBJobs.",
        link="/dashboard/company",
    )

    # Audit trail
    audit = AuditLog(
        admin_user_id=admin.id,
        action="company_reactivate",
        target_entity="company_profiles",
        target_id=company.id,
        notes=None,
    )
    db.add(audit)

    await db.commit()
    return {"status": "ok", "verification_status": VerificationStatus.verified}


@router.patch("/admin/jobs/{job_id}/takedown")
async def takedown_job(
    job_id: uuid.UUID,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(JobPosting).where(JobPosting.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Búsqueda no encontrada")

    if job.status == JobPostingStatus.closed:
        raise HTTPException(status_code=400, detail="La búsqueda ya está cerrada")

    antes_indexing = indexing.snapshot(job)
    job.status = JobPostingStatus.closed
    job.closed_at = datetime.now(timezone.utc)
    cambio_indexing = indexing.change_for(antes_indexing, job)
    if job.is_featured:
        await end_active_feature_for_job(db, job)

    # Notify the company's user — need to get user_id via company
    company_result = await db.execute(
        select(CompanyProfile).where(CompanyProfile.id == job.company_id)
    )
    company = company_result.scalar_one_or_none()

    if company:
        await create_notification(
            db,
            user_id=company.user_id,
            type="job_takedown",
            title="Búsqueda dada de baja",
            body=f"La búsqueda '{job.title}' fue dada de baja por incumplimiento de las políticas de BBJobs.",
            link="/dashboard/company/estadisticas",
            email_vars={"puesto": job.title},
        )

    # Audit trail
    audit = AuditLog(
        admin_user_id=admin.id,
        action="job_takedown",
        target_entity="job_postings",
        target_id=job.id,
        notes="Taken down for policy violation",
    )
    db.add(audit)

    await db.commit()
    indexing.notify(cambio_indexing)
    return {"status": "ok", "job_id": job_id}


@dataclass
class FiltrosCandidatos:
    q: Optional[str] = None
    age_min: Optional[int] = None
    age_max: Optional[int] = None
    gender: Optional[Gender] = None
    has_own_transport: Optional[bool] = None
    availability: Optional[Availability] = None
    immediate_availability: Optional[bool] = None
    zone_id: Optional[uuid.UUID] = None
    has_cv: Optional[bool] = None
    education_level: Optional[str] = None
    industry_id: Optional[uuid.UUID] = None
    similar_to_job_id: Optional[uuid.UUID] = None
    cv_updated_within_months: Optional[int] = None


def filtros_candidatos(
    q: Optional[str] = Query(None, max_length=200, description="Nombre, apellido, puesto, empresa, estudios, habilidades o texto del CV"),
    age_min: Optional[int] = Query(None, ge=0),
    age_max: Optional[int] = Query(None, ge=0),
    gender: Optional[Gender] = Query(None),
    has_own_transport: Optional[bool] = Query(None),
    availability: Optional[Availability] = Query(None),
    immediate_availability: Optional[bool] = Query(None),
    zone_id: Optional[uuid.UUID] = Query(None),
    has_cv: Optional[bool] = Query(None),
    education_level: Optional[str] = Query(None, description="Título alcanzado (derivado de educations)"),
    industry_id: Optional[uuid.UUID] = Query(None, description="Rubro: de alguna búsqueda a la que se postuló o de alguno de sus puestos"),
    similar_to_job_id: Optional[uuid.UUID] = Query(None, description="Se postuló a esa búsqueda o a otra de su mismo rubro"),
    cv_updated_within_months: Optional[int] = Query(None, ge=1, le=120, description="Subió o actualizó el CV en los últimos N meses"),
) -> FiltrosCandidatos:
    return FiltrosCandidatos(
        q=q, age_min=age_min, age_max=age_max, gender=gender, has_own_transport=has_own_transport,
        availability=availability, immediate_availability=immediate_availability, zone_id=zone_id,
        has_cv=has_cv, education_level=education_level, industry_id=industry_id,
        similar_to_job_id=similar_to_job_id, cv_updated_within_months=cv_updated_within_months,
    )


def _consulta_candidatos(f: FiltrosCandidatos):
    """Los filtros del listado de candidatos, compartidos con la exportación. Todos menos el
    título alcanzado (`education_level`), que no es una columna y se aplica después."""
    query = select(CandidateProfile).where(CandidateProfile.deleted_at.is_(None))
    # Mismo buscador que los postulantes (sin tildes, nombre y apellido juntos, puesto,
    # empresa, estudios, habilidades), sin el parecido por tipeo: sobre toda la base no hay una
    # búsqueda que acote contra qué medir si la palabra "existe". Para el admin suma el texto del
    # PDF del CV (`candidate_cv_search`): lo que Eugenia no encontraba entre los 3.500.
    for condicion in condiciones_texto(f.q, en_cv=True):
        query = query.where(condicion)
    if f.industry_id is not None:
        # Rubro (plan §3.2): el de alguna búsqueda a la que se postuló, o el de alguno de sus
        # puestos (services/rubros.py).
        query = query.where(or_(
            select(Application.id).join(JobPosting, JobPosting.id == Application.job_posting_id)
            .where(Application.candidate_id == CandidateProfile.id, JobPosting.industry_id == f.industry_id)
            .exists(),
            select(Experience.id).where(Experience.candidate_id == CandidateProfile.id,
                                        Experience.industry_id == f.industry_id).exists(),
        ))
    if f.similar_to_job_id is not None:
        # "Se postuló a algo parecido": a esa búsqueda o a otra del mismo rubro.
        rubro_de_la_busqueda = select(JobPosting.industry_id).where(JobPosting.id == f.similar_to_job_id).scalar_subquery()
        query = query.where(
            select(Application.id).join(JobPosting, JobPosting.id == Application.job_posting_id)
            .where(Application.candidate_id == CandidateProfile.id,
                   or_(JobPosting.id == f.similar_to_job_id, JobPosting.industry_id == rubro_de_la_busqueda))
            .exists()
        )
    if f.cv_updated_within_months is not None:
        desde = datetime.now(timezone.utc) - timedelta(days=30 * f.cv_updated_within_months)
        query = query.where(CandidateProfile.cv_file_url.is_not(None), CandidateProfile.cv_uploaded_at >= desde)
    if f.gender is not None:
        query = query.where(CandidateProfile.gender == f.gender)
    if f.has_own_transport is not None:
        query = query.where(CandidateProfile.has_own_transport == f.has_own_transport)
    if f.availability is not None:
        query = query.where(CandidateProfile.availability == f.availability)
    if f.immediate_availability is not None:
        query = query.where(CandidateProfile.immediate_availability == f.immediate_availability)
    if f.zone_id is not None:
        query = query.where(CandidateProfile.location_zone_id == f.zone_id)
    if f.has_cv is not None:
        query = query.where(CandidateProfile.cv_file_url.is_not(None) if f.has_cv else CandidateProfile.cv_file_url.is_(None))
    if f.age_min is not None:
        query = query.where(CandidateProfile.birth_date <= _birth_date_cutoff(f.age_min))
    if f.age_max is not None:
        query = query.where(CandidateProfile.birth_date > _birth_date_cutoff(f.age_max + 1))
    return query


EXPORT_MAX_FILAS = 5000
_celda_csv = celda_csv


@router.get("/admin/candidates/export")
async def export_candidates(
    f: FiltrosCandidatos = Depends(filtros_candidatos),
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """CSV con los candidatos que pasan los mismos filtros del listado (hasta 5.000)."""
    query = _consulta_candidatos(f).order_by(CandidateProfile.created_at.desc(), CandidateProfile.id.desc())
    profiles = list((await db.execute(query.limit(EXPORT_MAX_FILAS))).scalars().all())
    ids = [p.id for p in profiles]
    educaciones: dict[uuid.UUID, list[Education]] = {}
    if ids:
        for e in (await db.execute(select(Education).where(Education.candidate_id.in_(ids)))).scalars().all():
            educaciones.setdefault(e.candidate_id, []).append(e)
    mails = {uid: mail for uid, mail in (await db.execute(
        select(User.id, User.email).where(User.id.in_([p.user_id for p in profiles])))).all()} if profiles else {}
    zonas = {zid: nombre for zid, nombre in (await db.execute(select(Zone.id, Zone.name))).all()}

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Nombre", "Mail", "Teléfono", "Zona", "Nivel educativo", "Tiene CV", "Fecha del CV"])
    for p in profiles:
        nivel = get_highest_education_level(educaciones.get(p.id, []))
        if f.education_level is not None and nivel != f.education_level:
            continue
        w.writerow([_celda_csv(x) for x in (
            f"{p.first_name} {p.last_name}".strip(), mails.get(p.user_id, ""), p.phone,
            zonas.get(p.location_zone_id, ""), nivel or "", "Sí" if p.cv_file_url else "No",
            p.cv_uploaded_at.strftime("%d/%m/%Y") if p.cv_uploaded_at else "",
        )])
    # BOM para que Excel abra bien las tildes.
    return Response(content="\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="candidatos.csv"'})


class InviteIn(BaseModel):
    job_id: uuid.UUID


class InviteOut(BaseModel):
    message: str
    whatsapp_url: Optional[str] = None
    mailto_url: Optional[str] = None
    job_url: str


@router.post("/admin/candidates/{candidate_id}/invite", response_model=InviteOut)
async def invite_candidate(
    candidate_id: uuid.UUID,
    payload: InviteIn,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Arma el mensaje para invitar a alguien a postularse a una búsqueda publicada. No envía nada:
    Talency lo manda a mano por WhatsApp o mail, y no se guarda nada."""
    candidate = (await db.execute(select(CandidateProfile).where(
        CandidateProfile.id == candidate_id, CandidateProfile.deleted_at.is_(None)))).scalar_one_or_none()
    if candidate is None:
        raise HTTPException(status_code=404, detail="Candidato no encontrado")
    job = (await db.execute(select(JobPosting).where(
        JobPosting.id == payload.job_id, JobPosting.deleted_at.is_(None),
        JobPosting.status == JobPostingStatus.active,
        JobPosting.moderation_status == JobModerationStatus.approved))).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail="Esa búsqueda no está publicada")
    email = (await db.execute(select(User.email).where(User.id == candidate.user_id))).scalar_one_or_none()
    url = job_public_url(job)
    message = (f"Hola {candidate.first_name}, te escribimos de Talency (BBJobs). Hay una búsqueda que puede "
               f"interesarte: {job.title}. Podés verla y postularte con un clic acá: {url}")
    from app.services.prospects import phone_key
    clave = phone_key(candidate.phone)
    return InviteOut(
        message=message, job_url=url,
        whatsapp_url=f"https://wa.me/549{clave}?text={quote(message)}" if clave else None,
        mailto_url=(f"mailto:{email}?subject={quote('Una búsqueda que puede interesarte: ' + job.title)}"
                    f"&body={quote(message)}") if email else None,
    )


@router.get("/admin/candidates", response_model=Paginated[CandidateAdminResponse])
async def list_candidates(
    page: int = PageQuery,
    page_size: int = PageSizeQuery,
    f: FiltrosCandidatos = Depends(filtros_candidatos),
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    q, education_level = f.q, f.education_level
    query = _consulta_candidatos(f)

    # Los más nuevos primero, con desempate por id: sin un orden total, el OFFSET puede
    # devolver dos veces al mismo candidato y saltearse otro.
    query = query.order_by(CandidateProfile.created_at.desc(), CandidateProfile.id.desc())

    # El título alcanzado no es una columna: se deriva del máximo de las educaciones cargadas.
    # Cuando ese filtro viene, no hay consulta que lo exprese sin duplicar el ranking de
    # niveles, así que se traen los candidatos que pasaron el resto de los filtros y el corte
    # de página se hace después de descartar. Sin el filtro —el caso normal— la página se
    # corta en SQL y el resto de la función trabaja sólo sobre esas 20 filas.
    filtra_por_titulo = education_level is not None

    if not filtra_por_titulo:
        total = await contar(db, query)
        query = query.offset((page - 1) * page_size).limit(page_size)

    profiles = list((await db.execute(query)).scalars().all())

    # La educación y el % de perfil completo de todos los candidatos salen de un número fijo de
    # consultas. Antes eran 5 por candidato adentro del `for` (una de educations más las 4 de
    # compute_profile_completion_for_candidate): con 143 candidatos, 716 idas a la base para
    # armar una sola pantalla.
    educaciones: dict[uuid.UUID, list[Education]] = {}
    if profiles:
        for e in (
            await db.execute(
                select(Education).where(Education.candidate_id.in_([p.id for p in profiles]))
            )
        ).scalars().all():
            educaciones.setdefault(e.candidate_id, []).append(e)
    completions = await compute_profile_completion_bulk(db, profiles)
    # Los que aparecieron sólo por el CV: los de la página que no pasan la búsqueda sin el CV.
    en_perfil: set[uuid.UUID] = set()
    if profiles and q:
        consulta = select(CandidateProfile.id).where(CandidateProfile.id.in_([p.id for p in profiles]))
        for condicion in condiciones_texto(q):
            consulta = consulta.where(condicion)
        en_perfil = set((await db.execute(consulta)).scalars().all())

    enriched = []
    for profile in profiles:
        level = get_highest_education_level(educaciones.get(profile.id, []))

        # education_level es derivado (no está en la tabla) — se filtra después de calcularlo.
        if education_level is not None and level != education_level:
            continue

        completion = completions[profile.id]
        enriched.append(
            CandidateAdminResponse(
                id=profile.id,
                user_id=profile.user_id,
                first_name=profile.first_name,
                last_name=profile.last_name,
                phone=profile.phone,
                photo_url=profile.photo_url,
                cv_file_url=profile.cv_file_url,
                cv_uploaded_at=profile.cv_uploaded_at,
                age=calculate_age(profile.birth_date),
                gender=profile.gender,
                has_own_transport=profile.has_own_transport,
                availability=profile.availability,
                immediate_availability=profile.immediate_availability,
                highest_education_level=level,
                completion_percent=completion.percent,
                found_in_cv=bool(q) and profile.id not in en_perfil,
            )
        )

    if filtra_por_titulo:
        total = len(enriched)
        enriched = recortar(enriched, page, page_size)

    return Paginated(items=enriched, total=total, page=page, page_size=page_size)


@router.get("/admin/jobs", response_model=Paginated[JobAdminResponse])
async def list_jobs(
    status: Optional[JobPostingStatus] = Query(None),
    moderation_status: Optional[JobModerationStatus] = Query(None),
    page: int = PageQuery,
    page_size: int = PageSizeQuery,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    # LEFT JOIN (no join simple): una búsqueda cuya empresa se borró (company_id nullable,
    # ver JobPosting) igual tiene que listarse — sólo se queda sin verification_status.
    q = (
        select(JobPosting, CompanyProfile.verification_status)
        .outerjoin(CompanyProfile, JobPosting.company_id == CompanyProfile.id)
        .where(JobPosting.deleted_at.is_(None))
    )
    if status:
        q = q.where(JobPosting.status == status)
    if moderation_status:
        q = q.where(JobPosting.moderation_status == moderation_status)
    # Prioridad: las búsquedas con destacado pago (is_featured) se revisan primero — protegen
    # los días de exposición que la empresa ya compró, ya que expires_at corre desde que se
    # publica, no desde que se aprueba. Entre el resto, orden justo: las más viejas primero.
    # El id al final es el desempate que hace determinístico el OFFSET — published_at es
    # nullable (una búsqueda que nunca se publicó), así que sin él varias filas empatan.
    q = q.order_by(JobPosting.is_featured.desc(), JobPosting.published_at.asc(), JobPosting.id.asc())
    total = await contar(db, q)
    result = await db.execute(q.offset((page - 1) * page_size).limit(page_size))
    rows = result.all()
    items = [
        JobAdminResponse.model_validate(job, from_attributes=True).model_copy(
            # La columna es String: llega "verified", no el enum. model_copy(update=) no valida,
            # así que sin convertirlo Pydantic avisa en cada fila y satura los logs de Railway
            # (500 líneas/seg), tapando los errores de verdad.
            update={"company_verification_status": VerificationStatus(verification_status) if verification_status else None}
        )
        for job, verification_status in rows
    ]
    flags = await _pending_ai_flags(db, [job for job, _ in rows])
    if flags:
        items = [i.model_copy(update={"ai_flags": flags[i.id]}) if i.id in flags else i for i in items]
    return Paginated(items=items, total=total, page=page, page_size=page_size)


async def _pending_ai_flags(db: AsyncSession, jobs: list[JobPosting]) -> dict[uuid.UUID, JobAiFlags]:
    """Chip de la IA en la lista de pendientes: posible duplicado y sector dudoso, leídos de lo
    que ya calculó la moderación al publicar. **Nunca llama a Gemini** (sólo vectores guardados).
    Con la compuerta o el interruptor apagados, no devuelve nada."""
    pending = [j for j in jobs if j.moderation_status == JobModerationStatus.pending_review]
    if not pending or not new_modules_enabled() or not await get_setting(db, SettingKey.ia_recomendaciones_activas):
        return {}
    from app.services.ai import moderation

    try:
        checks = await moderation.cached_checks(db, pending)
    except Exception:  # una señal orientativa nunca tumba la lista de moderación
        return {}
    out: dict[uuid.UUID, JobAiFlags] = {}
    for job_id, c in checks.items():
        top = c.duplicates[0] if c.duplicates else None
        out[job_id] = JobAiFlags(
            possible_duplicate=top is not None, duplicate_count=len(c.duplicates),
            duplicate_of=top.title if top else None, duplicate_company=top.company if top else None,
            duplicate_same_company=top.same_company if top else False,
            duplicate_similarity=top.similarity if top else None,
            sector_current=c.sector.current_industry if c.sector else None,
            sector_suggested=c.sector.suggested_industry if c.sector else None,
        )
    return out


# ── Drill-down: empresa → búsquedas → postulaciones, y candidato → perfil completo ────────────

@router.get("/admin/companies/{company_id}/jobs", response_model=List[JobAdminResponse])
async def list_company_jobs(
    company_id: uuid.UUID,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(JobPosting)
        .where(JobPosting.company_id == company_id, JobPosting.deleted_at.is_(None))
        .order_by(desc(JobPosting.published_at))
    )
    return result.scalars().all()


@router.get("/admin/applications/stats", response_model=ApplicantStats)
async def applicant_stats_admin(
    job_id: Optional[uuid.UUID] = Query(None, description="Acotar a una búsqueda"),
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Los indicadores de los postulantes, de todo el sistema o de una búsqueda.

    Sin `job_id` toma a todos los que se postularon a algo — que es el panel que
    la administradora necesita para mirar el conjunto: cuánta gente se postula,
    qué pretensión declara, qué nivel educativo predomina, cómo se reparten edad
    y experiencia, qué habilidades aparecen más.

    Se cuenta cada candidato UNA vez aunque tenga varias postulaciones: sin el
    distinct, alguien que se postuló a seis búsquedas pesaba seis veces en el
    promedio de sueldo y en cada gráfico.
    """
    consulta = select(Application.candidate_id).distinct()
    if job_id is not None:
        consulta = consulta.where(Application.job_posting_id == job_id)
    candidate_ids = (await db.execute(consulta)).scalars().all()
    return await compute_applicant_stats(db, candidate_ids)


@router.get("/admin/jobs/{job_id}/applications/stats", response_model=ApplicantStats)
async def job_applicant_stats_admin(
    job_id: uuid.UUID,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Las mismas estadísticas del aviso que ve la empresa, para el admin.

    Existía sólo bajo `/me/company/...` con `require_verified_company`, así que
    el admin podía decidir si estas estadísticas se publican —el interruptor de
    Indicadores— pero no ver lo que estaba publicando. Es el mismo cálculo, sin
    duplicarlo: cambia únicamente quién puede pedirlo y que no se exige ser el
    dueño del aviso.
    """
    job = (await db.execute(select(JobPosting).where(JobPosting.id == job_id))).scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    candidate_ids = (
        await db.execute(select(Application.candidate_id).where(Application.job_posting_id == job.id))
    ).scalars().all()
    return await compute_applicant_stats(db, candidate_ids)


@router.get("/admin/jobs/{job_id}/applications", response_model=Paginated[ApplicationWithCandidateResponse])
async def list_job_applications_admin(
    job_id: uuid.UUID,
    page: int = PageQuery,
    page_size: int = PageSizeQuery,
    filtros: FiltrosPostulantes = Depends(filtros_postulantes),
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Los mismos filtros y el mismo buscador que ve la empresa (antes no tenía ninguno), con la
    estrella y el visto de Talency en lugar de los de la empresa."""
    return await listar_postulantes(db, job_id, filtros, lado="admin", page=page, page_size=page_size)


@router.get("/admin/jobs/{job_id}/applications/counts", response_model=ApplicantCounts)
async def job_application_counts_admin(
    job_id: uuid.UUID,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    return ApplicantCounts(**await conteos(db, job_id, lado="admin"))


async def _postulacion(db: AsyncSession, application_id: uuid.UUID) -> Application:
    app = (await db.execute(select(Application).where(Application.id == application_id))).scalar_one_or_none()
    if not app:
        raise HTTPException(status_code=404, detail="Postulación no encontrada")
    return app


@router.put("/admin/applications/{application_id}/star", response_model=StarResponse)
async def star_application_admin(
    application_id: uuid.UUID,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """La estrella de Talency: separada de la de la empresa, que no la ve. No avisa a nadie."""
    app = await _postulacion(db, application_id)
    starred_at = app.admin_starred_at
    if starred_at is None:
        starred_at = datetime.now(timezone.utc)
        app.admin_starred_at = starred_at
        app.admin_starred_by = admin.id
        await db.commit()
    return StarResponse(starred_at=starred_at)


@router.delete("/admin/applications/{application_id}/star", response_model=StarResponse)
async def unstar_application_admin(
    application_id: uuid.UUID,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    app = await _postulacion(db, application_id)
    if app.admin_starred_at is not None:
        app.admin_starred_at = None
        app.admin_starred_by = None
        await db.commit()
    return StarResponse(starred_at=None)


async def _marcar_visto_admin(db: AsyncSession, candidate_id: uuid.UUID, application_id: Optional[uuid.UUID]) -> None:
    """El "ya lo vi" de Talency (P5 de Eugenia, 22/10/2026): sólo `admin_seen_at`, nunca el
    `seen_at` de la empresa, sin cambio de estado y sin aviso."""
    if application_id is None:
        return
    res = await db.execute(
        Application.__table__.update()
        .where(
            Application.id == application_id,
            Application.candidate_id == candidate_id,
            Application.admin_seen_at.is_(None),
        )
        .values(admin_seen_at=func.now())
    )
    if res.rowcount:
        await db.commit()


@router.get("/admin/candidates/{candidate_id}", response_model=CandidateFullProfile)
async def get_candidate_full_profile_admin(
    candidate_id: uuid.UUID,
    application_id: Optional[uuid.UUID] = Query(None, description="Desde qué postulación se abre (marca visto)"),
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """A diferencia de /me/company/candidates/{id}, el admin ve el perfil completo de
    cualquier candidato sin necesidad de que se haya postulado a nada."""
    await _marcar_visto_admin(db, candidate_id, application_id)
    return await build_candidate_full_profile(db, candidate_id)


@router.get("/admin/candidates/{candidate_id}/cv/link", response_model=SignedDocumentLink)
async def get_candidate_cv_link_admin(
    candidate_id: uuid.UUID,
    attachment: bool = False,
    application_id: Optional[uuid.UUID] = Query(None, description="Desde qué postulación se abre (marca visto)"),
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Link firmado al CV de cualquier candidato. La URL de Cloudinary guardada no se puede
    abrir directo: la cuenta tiene restringida la entrega de PDF y devuelve 401 (era el
    "no se pudo cargar el documento PDF" que reportó Eugenia desde su panel)."""
    profile = (await db.execute(
        select(CandidateProfile).where(CandidateProfile.id == candidate_id)
    )).scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Candidato no encontrado")
    if not profile.cv_file_url:
        raise HTTPException(status_code=404, detail="El candidato no tiene CV cargado")

    await _marcar_visto_admin(db, candidate_id, application_id)
    url = signed_document_url(profile.cv_file_url, attachment=attachment)
    if not url:
        raise HTTPException(status_code=502, detail="No se pudo generar el link al CV")
    return SignedDocumentLink(url=url)


@router.get(
    "/admin/candidates/{candidate_id}/notes",
    response_model=List[AdminCandidateNoteResponse],
    dependencies=[Depends(require_new_modules)],
)
async def admin_candidate_notes(
    candidate_id: uuid.UUID,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Observaciones privadas de las empresas sobre una persona. Sólo lectura (no hay POST,
    PATCH ni DELETE de admin) y **cada lectura queda en el registro de auditoría**. Eugenia, el
    22/10/2026: "solo yo o alguien con usuario de Talency"."""
    existe = (await db.execute(
        select(CandidateProfile.id).where(CandidateProfile.id == candidate_id)
    )).scalar_one_or_none()
    if existe is None:
        raise HTTPException(status_code=404, detail="Candidato no encontrado")
    filas = await application_events.admin_candidate_notes(db, admin_user_id=admin.id, candidate_id=candidate_id)
    await db.commit()
    return [
        AdminCandidateNoteResponse(
            id=n.id, candidate_id=n.candidate_id, application_id=n.application_id, job_title=n.job_title,
            body=n.body, tags=n.tags or [], status_at_time=n.status_at_time, created_at=n.created_at,
            company_id=n.company_id, company_name=empresa,
        )
        for n, empresa in filas
    ]


@router.get("/admin/candidates/{candidate_id}/activity", response_model=List[CandidateActivityLogResponse])
async def get_candidate_activity_admin(
    candidate_id: uuid.UUID,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(CandidateActivityLog)
        .where(CandidateActivityLog.candidate_id == candidate_id)
        .order_by(desc(CandidateActivityLog.created_at))
    )
    return result.scalars().all()


@router.get("/admin/applications/{application_id}/history", response_model=List[ApplicationStatusHistoryResponse])
async def get_application_history_admin(
    application_id: uuid.UUID,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ApplicationStatusHistory)
        .where(ApplicationStatusHistory.application_id == application_id)
        .order_by(ApplicationStatusHistory.created_at)
    )
    return result.scalars().all()


@router.get("/admin/features", response_model=List[FeatureHistoryItem])
async def list_all_feature_history(
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Igual que GET /me/company/features pero sin scope de empresa — todo lo que se cobró en
    la plataforma, con el nombre de la empresa en cada fila."""
    result = await db.execute(
        select(Payment, JobFeature, JobPosting.title, CompanyProfile.legal_name)
        .join(JobFeature, JobFeature.payment_id == Payment.id)
        .join(JobPosting, JobPosting.id == JobFeature.job_posting_id)
        .join(CompanyProfile, CompanyProfile.id == Payment.company_id)
        .where(Payment.type == PaymentType.job_feature)
        .order_by(Payment.created_at.desc())
    )
    return [
        FeatureHistoryItem(
            payment_id=payment.id,
            job_posting_id=feature.job_posting_id,
            job_title=job_title,
            company_name=company_name,
            amount=payment.amount,
            currency=payment.currency,
            payment_status=payment.mp_status,
            feature_status=feature.status,
            purchased_at=payment.created_at,
            starts_at=feature.starts_at,
            ends_at=feature.ends_at,
        )
        for payment, feature, job_title, company_name in result.all()
    ]


@router.patch("/admin/jobs/{job_id}/moderate")
async def moderate_job(
    job_id: uuid.UUID,
    payload: ModerateJobPayload,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    if payload.action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action debe ser 'approve' o 'reject'")

    result = await db.execute(select(JobPosting).where(JobPosting.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Búsqueda no encontrada")

    # Antes esto exigía moderation_status == pending_review, así que una vez aprobada o
    # rechazada, la decisión era para siempre — ni siquiera el propio admin podía corregir un
    # click de más. Ahora se puede volver a moderar en cualquier momento (aprobar algo que se
    # había rechazado por error, o al revés) — es la misma acción, sólo que ya no es de una
    # sola vez. Ver MODIFICACIONES-EUGENIA-2026-08-14-PLAN.md, A1.
    antes_indexing = indexing.snapshot(job)
    if payload.action == "approve":
        job.moderation_status = JobModerationStatus.approved
        notif_type, notif_title, notif_body = (
            "job_approved",
            "¡Tu búsqueda ya está publicada!",
            f"'{job.title}' fue aprobada por el equipo de BBJobs y ya es visible en el portal.",
        )
    else:
        job.moderation_status = JobModerationStatus.rejected
        notif_type, notif_title, notif_body = (
            "job_rejected",
            "Tu búsqueda no fue aprobada",
            f"'{job.title}' no fue aprobada. "
            f"{('Motivo: ' + payload.notes) if payload.notes else 'Contactá al administrador para más información.'}",
        )

    job.moderation_notes = payload.notes
    job.moderated_by_admin_id = admin.id
    job.moderated_at = datetime.now(timezone.utc)
    cambio_indexing = indexing.change_for(antes_indexing, job)

    company_result = await db.execute(select(CompanyProfile).where(CompanyProfile.id == job.company_id))
    company = company_result.scalar_one_or_none()
    if company:
        await create_notification(
            db,
            user_id=company.user_id,
            type=notif_type,
            title=notif_title,
            body=notif_body,
            link="/dashboard/company/estadisticas",
            # E7: "Ver mi publicación" abre la ficha pública. E8 no lleva el motivo (P11).
            email_vars={"puesto": job.title, "detalle": payload.notes or "",
                        **({"enlace": job_public_path(job)} if payload.action == "approve" else {})},
        )

    audit = AuditLog(
        admin_user_id=admin.id,
        action=f"job_{payload.action}",
        target_entity="job_postings",
        target_id=job.id,
        notes=payload.notes,
    )
    db.add(audit)

    await db.commit()
    indexing.notify(cambio_indexing)
    if payload.action == "approve":
        # Recomendados al instante (módulo en desarrollo): sólo marca la búsqueda; la tarea de
        # 10 min la recalcula. No frena la aprobación ni falla si la IA está apagada.
        from app.services.ai.realtime import request_recompute
        await request_recompute(job.id, "aprobada")
        # Aviso al candidato "Hay una búsqueda que encaja con tu perfil": sin IA, se anota acá
        # con el puntaje simple; con IA, al terminar el recálculo (services/email/matches.py).
        from app.services.email.matches import on_job_approved
        await on_job_approved(job.id)
    return {"status": "ok", "moderation_status": job.moderation_status}


@router.patch("/admin/jobs/{job_id}/reopen")
async def reopen_job(
    job_id: uuid.UUID,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Saca una búsqueda de `closed` — el único camino de vuelta, y sólo el admin lo tiene
    (ver can_admin_reopen: la empresa no puede reabrir lo que cerró ni lo que Talency dio de
    baja). Cubre el caso real: se da de baja por error, o la empresa la cierra y se
    arrepiente. Si ya venció el plazo, se recalcula `expires_at` desde hoy en vez de reabrir
    una búsqueda que nace vencida — reabrir para que expire en el mismo segundo no sirve."""
    result = await db.execute(select(JobPosting).where(JobPosting.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Búsqueda no encontrada")

    if not can_admin_reopen(job.status):
        raise HTTPException(
            status_code=400,
            detail="Sólo se puede reabrir una búsqueda dada de baja",
        )

    antes_indexing = indexing.snapshot(job)
    job.status = JobPostingStatus.active
    job.closed_at = None
    cambio_indexing = indexing.change_for(antes_indexing, job)
    now = datetime.now(timezone.utc)
    if not job.expires_at or job.expires_at <= now:
        job.published_at = now
        job.expires_at = now + timedelta(days=job.duration_days)

    company_result = await db.execute(select(CompanyProfile).where(CompanyProfile.id == job.company_id))
    company = company_result.scalar_one_or_none()
    if company:
        await create_notification(
            db,
            user_id=company.user_id,
            type="job_reopened",
            title="Tu búsqueda volvió a estar activa",
            body=f"'{job.title}' fue reactivada por el equipo de BBJobs.",
            link="/dashboard/company/estadisticas",
            email_vars={"puesto": job.title, "enlace": job_public_path(job)},
        )

    audit = AuditLog(
        admin_user_id=admin.id,
        action="job_reopen",
        target_entity="job_postings",
        target_id=job.id,
        notes=None,
    )
    db.add(audit)

    await db.commit()
    await db.refresh(job)
    indexing.notify(cambio_indexing)
    return {"status": "ok", "job_status": job.status, "expires_at": job.expires_at}


@router.patch("/admin/jobs/{job_id}", response_model=JobAdminResponse)
async def update_job_admin(
    job_id: uuid.UUID,
    payload: JobPostingUpdate,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Edición de contenido desde el admin — título/descripción/requisitos/modalidad/plazo.
    No cambia `status` ni `moderation_status` acá: para eso ya existen `moderate` (aprobar/
    rechazar) y `takedown` (dar de baja), que además notifican a la empresa y dejan auditoría
    con el motivo — permitir el cambio de estado por esta vía los pisaría en silencio."""
    result = await db.execute(
        select(JobPosting).where(JobPosting.id == job_id, JobPosting.deleted_at.is_(None))
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Búsqueda no encontrada")

    if payload.status is not None:
        raise HTTPException(
            status_code=400,
            detail="No se puede cambiar el estado desde acá — usá aprobar/rechazar o dar de baja",
        )

    update_data = payload.model_dump(exclude_unset=True, exclude={"status"})
    duration_changed = "duration_days" in update_data
    antes_indexing = indexing.snapshot(job)
    for key, value in update_data.items():
        setattr(job, key, value)

    # Mismo criterio que el auto-gestionado de la empresa (jobs.py::update_job_posting): el
    # plazo se recalcula contra published_at, no contra "hoy" — permite acortar o volver a
    # ampliar (dentro del máximo) sin premiar ni castigar por el momento en que se edita.
    if duration_changed and job.published_at:
        job.expires_at = job.published_at + timedelta(days=job.duration_days)

    audit = AuditLog(
        admin_user_id=admin.id,
        action="job_edit",
        target_entity="job_postings",
        target_id=job.id,
        notes=None,
    )
    db.add(audit)

    # Sólo avisa si cambió el título de una búsqueda publicada (la URL lleva el slug del título).
    cambio_indexing = indexing.change_for(antes_indexing, job)
    await db.commit()
    await db.refresh(job)
    indexing.notify(cambio_indexing)
    return job


@router.delete("/admin/jobs/{job_id}")
async def delete_job_admin(
    job_id: uuid.UUID,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete — el modelo ya tenía `deleted_at` sin usar. Un DELETE real en SQL arrastraría
    en cascada `job_features` (`ondelete=CASCADE`, ver models/payment.py), borrando el historial
    de pagos de una búsqueda destacada. Con soft-delete, la búsqueda desaparece de todos los
    listados (público, del admin y de la empresa — ver deleted_at.is_(None) en jobs.py) pero
    Payment/JobFeature quedan intactos para contabilidad."""
    result = await db.execute(
        select(JobPosting).where(JobPosting.id == job_id, JobPosting.deleted_at.is_(None))
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Búsqueda no encontrada")

    antes_indexing = indexing.snapshot(job)
    job.deleted_at = datetime.now(timezone.utc)
    cambio_indexing = indexing.change_for(antes_indexing, job)
    if job.is_featured:
        await end_active_feature_for_job(db, job)

    company_result = await db.execute(select(CompanyProfile).where(CompanyProfile.id == job.company_id))
    company = company_result.scalar_one_or_none()
    if company:
        await create_notification(
            db,
            user_id=company.user_id,
            type="job_deleted",
            title="Tu búsqueda fue eliminada",
            body=f"'{job.title}' fue eliminada por el equipo de BBJobs.",
            link="/dashboard/company/estadisticas",
            email_vars={"puesto": job.title},
        )

    audit = AuditLog(
        admin_user_id=admin.id,
        action="job_delete",
        target_entity="job_postings",
        target_id=job.id,
        notes=None,
    )
    db.add(audit)

    await db.commit()
    indexing.notify(cambio_indexing)
    return {"status": "ok"}


@router.post("/admin/users")
async def create_admin_user(
    payload: CreateAdminPayload,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    # Check email uniqueness
    existing = await db.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="El email ya está en uso")

    # El alta de admin es exclusivamente server-side — nunca se acepta un rol "admin"
    # propuesto por el cliente (unsafeMetadata en signup no puede otorgar este rol).
    try:
        clerk_user_id = create_clerk_user(
            email=payload.email,
            password=payload.password,
            first_name=payload.full_name.split(" ")[0] if payload.full_name else None,
            public_metadata={"role": "admin"},
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo crear el usuario en Clerk: {e}")

    new_user = User(
        email=payload.email,
        clerk_user_id=clerk_user_id,
        role=UserRole.admin,
        is_active=True,
        email_verified_at=datetime.now(timezone.utc),
    )
    db.add(new_user)
    await db.flush()

    admin_profile = AdminProfile(
        user_id=new_user.id,
        full_name=payload.full_name,
        created_by_admin_id=admin.id,
    )
    db.add(admin_profile)

    await db.commit()
    await db.refresh(new_user)

    return {"status": "ok", "user_id": new_user.id, "email": new_user.email}


@router.get("/admin/contact-messages", response_model=List[ContactMessageResponse])
async def list_contact_messages(
    resolved: Optional[bool] = Query(None),
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    query = select(ContactMessage).order_by(ContactMessage.created_at.desc())
    if resolved is not None:
        query = query.where(ContactMessage.resolved == resolved)
    result = await db.execute(query)
    return result.scalars().all()


@router.patch("/admin/contact-messages/{message_id}/resolve")
async def resolve_contact_message(
    message_id: uuid.UUID,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(ContactMessage).where(ContactMessage.id == message_id))
    msg = result.scalar_one_or_none()
    if not msg:
        raise HTTPException(status_code=404, detail="Mensaje no encontrado")
    msg.resolved = True
    await db.commit()
    return {"status": "ok"}


@router.delete("/admin/contact-messages/{message_id}")
async def delete_contact_message(
    message_id: uuid.UUID,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Borrado real, no lógico — antes no existía ningún camino para sacar un mensaje de acá,
    ni siquiera spam o los de prueba que quedaron de una carga vieja (ver A3 del plan del
    14/08). Un mensaje de contacto resuelto no tiene valor de archivo que justifique guardarlo
    para siempre."""
    result = await db.execute(select(ContactMessage).where(ContactMessage.id == message_id))
    msg = result.scalar_one_or_none()
    if not msg:
        raise HTTPException(status_code=404, detail="Mensaje no encontrado")
    await db.delete(msg)
    await db.commit()
    return {"status": "ok"}


# ── Interruptores del sitio ──────────────────────────────────────────────────

class SiteSettingsResponse(BaseModel):
    """Qué estadísticas están publicadas hoy.

    Talency las ve **siempre** desde su panel; estos interruptores sólo controlan si además
    salen al portal. La idea es no publicar gráficos con 3 postulantes y prenderlos cuando el
    volumen los haga significativos, sin tocar código."""
    stats_visibles_para_candidatos: bool
    stats_visibles_en_landing: bool
    prospeccion_automatica_activa: Optional[bool] = None
    # Módulos en desarrollo: None (y fuera de la respuesta) con la compuerta cerrada.
    emails_automaticos_activos: Optional[bool] = None
    ia_recomendaciones_activas: Optional[bool] = None
    ia_recomendaciones_visibles: Optional[bool] = None
    revision_cv_activa: Optional[bool] = None
    busqueda_ia_activa: Optional[bool] = None
    asistente_ia_activo: Optional[bool] = None
    aviso_otros_procesos_activo: Optional[bool] = None


class SiteSettingsUpdate(BaseModel):
    prospeccion_automatica_activa: Optional[bool] = None
    stats_visibles_para_candidatos: Optional[bool] = None
    stats_visibles_en_landing: Optional[bool] = None
    emails_automaticos_activos: Optional[bool] = None
    ia_recomendaciones_activas: Optional[bool] = None
    ia_recomendaciones_visibles: Optional[bool] = None
    revision_cv_activa: Optional[bool] = None
    busqueda_ia_activa: Optional[bool] = None
    asistente_ia_activo: Optional[bool] = None
    aviso_otros_procesos_activo: Optional[bool] = None


async def _visible_settings(db: AsyncSession) -> SiteSettingsResponse:
    valores = await get_all_settings(db)
    if not new_modules_enabled():
        for clave in NEW_MODULE_SETTINGS:
            valores.pop(clave.value, None)
    return SiteSettingsResponse(**valores)


@router.get("/admin/settings", response_model=SiteSettingsResponse, response_model_exclude_none=True)
async def get_site_settings(
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    return await _visible_settings(db)


@router.patch("/admin/settings", response_model=SiteSettingsResponse, response_model_exclude_none=True)
async def update_site_settings(
    payload: SiteSettingsUpdate,
    _: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    for clave, valor in payload.model_dump(exclude_unset=True).items():
        if valor is None:
            continue
        if SettingKey(clave) in NEW_MODULE_SETTINGS and not new_modules_enabled():
            continue  # módulo en desarrollo: no se puede prender desde el panel
        await set_setting(db, SettingKey(clave), valor)
    await db.commit()
    return await _visible_settings(db)


# ── Destacado manual ─────────────────────────────────────────────────────────

class FeatureJobPayload(BaseModel):
    featured: bool
    # Por qué se destacó sin cobrar: canje, cortesía, error de un pago. Queda en el registro
    # de auditoría — un destacado gratis tiene que poder explicarse después.
    notes: Optional[str] = None


@router.patch("/admin/jobs/{job_id}/feature")
async def set_job_featured_admin(
    job_id: uuid.UUID,
    payload: FeatureJobPayload,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    """Destaca o quita el destacado de una búsqueda **sin pago asociado** (canje, cortesía).

    Es un camino paralelo al de Mercado Pago, no un reemplazo: no crea `Payment` ni
    `JobFeature`, porque no hubo plata de por medio y meter filas falsas en la tabla de pagos
    ensuciaría el reporte de facturación. Sólo mueve el flag de la búsqueda.

    Si la búsqueda ya tenía un destacado pago activo, se respeta: quitarlo desde acá apagaría
    algo por lo que la empresa pagó. Para ese caso hay que ir por el flujo de pagos.
    """
    result = await db.execute(
        select(JobPosting).where(JobPosting.id == job_id, JobPosting.deleted_at.is_(None))
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Búsqueda no encontrada")

    if job.status in (JobPostingStatus.closed, JobPostingStatus.expired):
        raise HTTPException(status_code=400, detail="No se puede destacar una búsqueda cerrada o vencida")

    feature_pago = (await db.execute(
        select(JobFeature).where(
            JobFeature.job_posting_id == job.id,
            JobFeature.status == JobFeatureStatus.active,
        )
    )).scalar_one_or_none()

    if not payload.featured and feature_pago:
        raise HTTPException(
            status_code=400,
            detail="Esta búsqueda tiene un destacado pago activo — no se puede quitar a mano.",
        )

    job.is_featured = payload.featured
    # El destacado dura lo que dure la búsqueda, igual que el pago (ver webhooks.py).
    job.featured_until = job.expires_at if payload.featured else None

    db.add(AuditLog(
        admin_user_id=admin.id,
        action="job_featured_manual" if payload.featured else "job_unfeatured_manual",
        target_entity="job_posting",
        target_id=job.id,
        notes=payload.notes,
    ))

    company = (await db.execute(
        select(CompanyProfile).where(CompanyProfile.id == job.company_id)
    )).scalar_one_or_none()
    if company:
        await create_notification(
            db,
            user_id=company.user_id,
            # Destacado a mano = sin cargo: su propio aviso, sin "el servicio que contrataste" (P9).
            type="job_feature_granted" if payload.featured else "job_feature_expired",
            title="Destacado activado" if payload.featured else "Destacado desactivado",
            body=(
                f"Talency destacó '{job.title}' en el portal, sin cargo."
                if payload.featured
                else f"'{job.title}' ya no aparece destacada."
            ),
            link="/dashboard/company/busquedas",
            email_vars={"puesto": job.title,
                        **({"enlace": job_public_path(job)} if payload.featured
                           and job.moderation_status == JobModerationStatus.approved
                           and job.status == JobPostingStatus.active else {})},
        )

    await db.commit()
    return {"status": "ok", "job_id": job_id, "is_featured": job.is_featured}


# ── Eliminar cuentas (MODIFICACIONES-EUGENIA-2026-09-23-PLAN.md, Bloque A) ──────────────────
# Pedido de Eugenia: que quien se registró por error (ej. como empresa buscando trabajo) pueda
# volver a registrarse con el mismo mail. Toda la lógica vive en services/account_deletion.py,
# compartida con el auto-borrado y el webhook de Clerk. Por `user_id` y no por perfil: los dos
# listados ya lo exponen y es un solo endpoint para empresas y candidatos.

class DeletionPreviewResponse(BaseModel):
    user_id: uuid.UUID
    role: str
    email: str
    display_name: str
    mode: str  # "full" | "tombstone"
    counts: dict[str, int]


async def _get_deletable_user(db: AsyncSession, user_id: uuid.UUID, admin: User) -> User:
    target = (await db.execute(
        select(User).where(User.id == user_id, User.deleted_at.is_(None))
    )).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Cuenta no encontrada")
    # El botón no aparece en las cuentas de admin, pero la guarda va acá: un admin borrando a
    # otro (o a sí mismo) es la forma de dejar a Talency sin acceso al panel.
    if target.role == UserRole.admin or target.id == admin.id:
        raise HTTPException(status_code=403, detail="Las cuentas de administrador no se pueden eliminar")
    return target


@router.get("/admin/users/{user_id}/deletion-preview", response_model=DeletionPreviewResponse)
async def admin_deletion_preview(
    user_id: uuid.UUID,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    target = await _get_deletable_user(db, user_id, admin)
    p = await preview_deletion(db, target)
    return DeletionPreviewResponse(
        user_id=p.user_id, role=p.role, email=p.email, display_name=p.display_name,
        mode=p.mode.value, counts=p.counts,
    )


@router.delete("/admin/users/{user_id}")
async def admin_delete_account(
    user_id: uuid.UUID,
    admin: User = Depends(require_role([UserRole.admin])),
    db: AsyncSession = Depends(get_db),
):
    target = await _get_deletable_user(db, user_id, admin)
    try:
        p = await delete_account(db, target, actor=admin, reason="eliminada por admin")
    except AccountDeletionError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    return {"status": "ok", "mode": p.mode.value}
