from apscheduler.schedulers.asyncio import AsyncIOScheduler
import structlog
from app.db.session import async_session_maker
from sqlalchemy.future import select
from sqlalchemy import delete
from app.models.metrics import SiteEvent
from app.services.site_metrics import retention_cutoff
from app.models.company import CompanyProfile
from app.models.candidate import CandidateProfile
from app.models.job import JobPosting, JobPostingStatus
from app.services.notifications import create_notification
from app.services.job_features import end_active_feature_for_job
from app.services import indexing
from app.services.email.copy import dias_texto
from app.services.profile_completion import (
    compute_profile_completion_bulk, should_send_completion_reminder,
)
import datetime

logger = structlog.get_logger("app.core.scheduler")
scheduler = AsyncIOScheduler()

# Aviso "vence pronto" — se manda una única vez por búsqueda, cuando entra en esta ventana.
EXPIRING_SOON_WINDOW_DAYS = 3


def days_until(expires_at: datetime.datetime, now: datetime.datetime) -> int:
    """Días que faltan para que venza, redondeando para arriba: a 2 días y 20 horas son "3 días",
    no "2". Nunca menos de 1 (el aviso sólo sale para búsquedas todavía vigentes)."""
    seconds = (expires_at - now).total_seconds()
    return max(1, -int(-seconds // 86400))

# El destacado ya no vence por su propio timer (ver services/job_features.py) — se apaga como
# consecuencia directa de que la búsqueda deja de estar activa, dentro de expire_jobs() (acá
# abajo), en admin.py::takedown_job y en jobs.py::update_job_posting al cerrarla manualmente.

async def expire_jobs():
    logger.info("running_job_expire_jobs")
    async with async_session_maker() as db:
        now = datetime.datetime.now(datetime.timezone.utc)

        res_jobs = await db.execute(
            select(JobPosting).where(
                JobPosting.status == JobPostingStatus.active,
                JobPosting.expires_at.is_not(None),
                JobPosting.expires_at < now,
            )
        )
        expired_jobs = res_jobs.scalars().all()
        antes = [indexing.snapshot(job) for job in expired_jobs]

        for job in expired_jobs:
            job.status = JobPostingStatus.expired
            job.closed_at = now
            if job.is_featured:
                await end_active_feature_for_job(db, job)
            if job.company_id:
                res_company = await db.execute(
                    select(CompanyProfile).where(CompanyProfile.id == job.company_id)
                )
                company = res_company.scalar_one_or_none()
                if company:
                    await create_notification(
                        db,
                        user_id=company.user_id,
                        type="job_expired",
                        title="Tu búsqueda venció",
                        body=f"La búsqueda '{job.title}' llegó a su plazo máximo de {job.duration_days} días y dejó de estar visible en el portal.",
                        link="/dashboard/company/estadisticas",
                        # E13: la duración real de la búsqueda (20 días como máximo), no 30 (P8).
                        email_vars={"puesto": job.title, "dias": dias_texto(job.duration_days)},
                    )

        if expired_jobs:
            logger.info("jobs_expired_processed", count=len(expired_jobs))
            cambios = [indexing.change_for(a, j) for a, j in zip(antes, expired_jobs)]
            await db.commit()
            # Las vencidas dan 404: aviso a los buscadores, en segundo plano (services/indexing.py).
            indexing.notify(cambios)


async def notify_expiring_soon():
    logger.info("running_job_notify_expiring_soon")
    async with async_session_maker() as db:
        now = datetime.datetime.now(datetime.timezone.utc)
        soon_cutoff = now + datetime.timedelta(days=EXPIRING_SOON_WINDOW_DAYS)

        res_jobs = await db.execute(
            select(JobPosting).where(
                JobPosting.status == JobPostingStatus.active,
                JobPosting.expires_at.is_not(None),
                JobPosting.expires_at <= soon_cutoff,
                JobPosting.expires_at > now,
                JobPosting.expiring_soon_notified_at.is_(None),
            )
        )
        jobs_expiring_soon = res_jobs.scalars().all()

        for job in jobs_expiring_soon:
            job.expiring_soon_notified_at = now
            if job.company_id:
                res_company = await db.execute(
                    select(CompanyProfile).where(CompanyProfile.id == job.company_id)
                )
                company = res_company.scalar_one_or_none()
                if company:
                    days_left = days_until(job.expires_at, now)
                    await create_notification(
                        db,
                        user_id=company.user_id,
                        type="job_expiring_soon",
                        title="Tu búsqueda está por vencer",
                        body=f"'{job.title}' se va a dar de baja en {days_left} día{'s' if days_left != 1 else ''} por llegar a su plazo máximo. Revisá el estado de tus búsquedas desde tu panel.",
                        link="/dashboard/company/estadisticas",
                        # E12: los días que faltan de verdad, no "3" fijo (P8).
                        email_vars={"puesto": job.title, "dias": dias_texto(days_left)},
                    )

        if jobs_expiring_soon:
            logger.info("expiring_soon_notified", count=len(jobs_expiring_soon))
            await db.commit()


async def send_profile_reminders():
    """Recordatorio semanal de perfil incompleto — corre a diario, pero
    should_send_completion_reminder() throttlea a REMINDER_MIN_INTERVAL_DAYS (7) por
    candidato, así que en la práctica cada uno recibe como mucho un aviso por semana. Mismo
    mecanismo que ya dispara applications.py::apply_to_job tras postularse, pero acá corre
    proactivamente para candidatos que no se postulan a nada."""
    logger.info("running_job_send_profile_reminders")
    async with async_session_maker() as db:
        res = await db.execute(select(CandidateProfile).where(CandidateProfile.deleted_at.is_(None)))
        candidates = list(res.scalars().all())

        # Acá no hay pantalla que paginar: la tarea los recorre a todos por definición, así que
        # la única forma de que no crezca con la base es resolver la completitud de una sola vez.
        # De a uno eran 4 consultas por candidato — 573 en la corrida de hoy, y ~20.000 con 5.000
        # candidatos, todas las noches.
        completions = await compute_profile_completion_bulk(db, candidates)

        sent = 0
        for candidate in candidates:
            completion = completions[candidate.id]
            if should_send_completion_reminder(candidate, completion.percent):
                await create_notification(
                    db,
                    user_id=candidate.user_id,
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
                sent += 1

        if sent:
            logger.info("profile_reminders_sent", count=sent)
            await db.commit()


async def cv_review_housekeeping():
    """Revisión de CV: vence las órdenes sin pagar y avisa de las pagadas sin tomar."""
    from app.services.cv_review import housekeeping
    try:
        async with async_session_maker() as db:
            stats = await housekeeping(db)
            if any(stats.values()):
                logger.info("cv_review_housekeeping", **stats)
                await db.commit()
    except Exception as exc:
        logger.error("cv_review_housekeeping_error", error=str(exc)[:300])


async def cv_search_tick():
    """Buscador del admin: texto de los CVs (services/cv_search.py) y rubro de cada puesto
    (services/rubros.py). Sin IA: corre siempre, también con la compuerta cerrada."""
    from app.services import cv_search
    from app.services.ai.jobs import fetch_cv
    try:
        async with async_session_maker() as db:
            stats = await cv_search.tick(db, fetch_cv)
            if any(stats.values()):
                logger.info("cv_search_tick", **stats)
        async with async_session_maker() as db:
            from app.services import rubros
            stats = await rubros.clasificar_pendientes(db)
            await db.commit()
            if stats["clasificados"] or stats["sin_rubro"]:
                logger.info("rubros_tick", **stats)
    except Exception as exc:
        logger.error("cv_search_tick_error", error=str(exc)[:300])


async def forms_housekeeping():
    """Formularios: borra las respuestas de personas sin cuenta con más de 12 meses."""
    from app.services import forms
    try:
        async with async_session_maker() as db:
            n = await forms.purgar_viejas(db)
            await db.commit()
            if n:
                logger.info("forms_purged", count=n)
    except Exception as exc:
        logger.error("forms_housekeeping_error", error=str(exc)[:300])


async def forms_ai_tick():
    """Califica con IA las respuestas escritas pendientes (si el interruptor está prendido)."""
    from app.integrations.gemini_client import AIUnavailable, get_provider
    from app.services.ai import formularios
    try:
        async with async_session_maker() as db:
            try:
                provider = get_provider()
            except AIUnavailable:
                return
            stats = await formularios.tick(db, provider)
            await db.commit()
            if any(stats.values()):
                logger.info("forms_ai_tick", **stats)
    except Exception as exc:
        logger.error("forms_ai_tick_error", error=str(exc)[:300])


async def rubros_ia_tick():
    """Rubro con IA de los puestos que las reglas no ubican (si el interruptor está prendido)."""
    from app.integrations.gemini_client import AIUnavailable, get_provider
    from app.services.ai import rubros_ia
    try:
        async with async_session_maker() as db:
            try:
                provider = get_provider()
            except AIUnavailable:
                return
            stats = await rubros_ia.tick(db, provider)
            await db.commit()
            if any(stats.values()):
                logger.info("rubros_ia_tick", **stats)
    except Exception as exc:
        logger.error("rubros_ia_tick_error", error=str(exc)[:300])


async def ai_index_tick():
    from app.services.ai.jobs import index_tick
    try:
        await index_tick()
    except Exception as exc:
        logger.error("ai_index_tick_error", error=str(exc)[:300])


async def ai_nightly():
    from app.services.ai.jobs import nightly
    try:
        await nightly()
    except Exception as exc:
        logger.error("ai_nightly_error", error=str(exc)[:300])


async def email_digests():
    from app.services.email.digests import tick
    try:
        async with async_session_maker() as db:
            result = await tick(db)
            await db.commit()
            if any(vars(result).values()):
                logger.info("email_digests", **vars(result))
    except Exception as exc:
        logger.error("email_digests_error", error=str(exc)[:300])


async def campaigns_tick():
    """Campañas aprobadas a la cola, despacho de prospección, borradores mensual y semanal."""
    from app.services.email.campaigns import materialize_due
    from app.services.email.monthly import prepare_monthly_draft, prepare_weekly_draft
    from app.services.email.prospect_dispatch import dispatch_prospects
    try:
        from app.services.email.secuencia import enqueue_new
        async with async_session_maker() as db:
            await materialize_due(db)
            await enqueue_new(db)   # prospección automática: empresas nuevas a la secuencia
            await prepare_monthly_draft(db)
            await prepare_weekly_draft(db)   # lunes 09:00: siempre en borrador
            await db.commit()
        await dispatch_prospects()
    except Exception as exc:
        logger.error("campaigns_tick_error", error=str(exc)[:300])


async def campaigns_conversions():
    from sqlalchemy import select as _select
    from app.models.email import EmailCampaign, CampaignStatus
    from app.services.email.campaigns import measure_conversions
    try:
        async with async_session_maker() as db:
            sent = (await db.execute(_select(EmailCampaign).where(
                EmailCampaign.status == CampaignStatus.sent.value,
                EmailCampaign.sent_at >= datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=15),
            ))).scalars().all()
            for c in sent:
                await measure_conversions(db, c)
            # Retención: contenido de mails de más de 90 días (M11).
            from app.services.email.retention import purge_old_content
            await purge_old_content(db)
            await db.commit()
    except Exception as exc:
        logger.error("campaigns_conversions_error", error=str(exc)[:300])


async def lifecycle_daily():
    """Guía de arranque, búsquedas sin postulaciones y reactivaciones (una vez por día)."""
    from app.services.lifecycle import daily
    try:
        async with async_session_maker() as db:
            stats = await daily(db)
            await db.commit()
            if any(stats.values()):
                logger.info("lifecycle_daily", **stats)
    except Exception as exc:
        logger.error("lifecycle_daily_error", error=str(exc)[:300])


async def dispatch_emails():
    from app.services.email.dispatcher import dispatch_due
    try:
        await dispatch_due()
    except Exception as exc:  # una vuelta fallida no puede tumbar el scheduler
        logger.error("email_dispatch_error", error=str(exc)[:300])

async def purge_site_events():
    """Retención de la medición propia: se borran los eventos de más de 13 meses."""
    async with async_session_maker() as db:
        res = await db.execute(delete(SiteEvent).where(SiteEvent.created_at < retention_cutoff()))
        await db.commit()
        if res.rowcount:
            logger.info("site_events_purged", count=res.rowcount)


async def talent_search_housekeeping():
    """«Buscá con IA» del admin: frases y evaluaciones se borran a los 30 días."""
    from app.services.ai import buscador_talency
    try:
        async with async_session_maker() as db:
            n = await buscador_talency.purgar_viejas(db)
            await db.commit()
            if n:
                logger.info("talent_searches_purged", count=n)
    except Exception as exc:
        logger.error("talent_search_housekeeping_error", error=str(exc)[:300])


async def purge_ai_activity():
    """Retención del registro de actividad de la IA (Centro de IA): 13 meses, como la medición."""
    from app.models.ai import AiActivityLog
    try:
        async with async_session_maker() as db:
            res = await db.execute(delete(AiActivityLog).where(AiActivityLog.created_at < retention_cutoff()))
            await db.commit()
            if res.rowcount:
                logger.info("ai_activity_purged", count=res.rowcount)
    except Exception as exc:
        logger.error("ai_activity_purge_error", error=str(exc)[:300])


def start_scheduler():
    scheduler.add_job(expire_jobs, "interval", hours=1)
    scheduler.add_job(notify_expiring_soon, "interval", hours=1)
    scheduler.add_job(send_profile_reminders, "interval", hours=24)
    # Cola de mails: cada 60 s. Con EMAIL_MODE=off no hace casi nada (una consulta vacía).
    # max_instances=1: si una vuelta tarda más de un minuto, la siguiente espera.
    from app.core.features import new_modules_enabled
    if new_modules_enabled():  # módulos en desarrollo: en producción no se agregan
        scheduler.add_job(dispatch_emails, "interval", seconds=60, max_instances=1, coalesce=True)
        scheduler.add_job(email_digests, "interval", minutes=15, max_instances=1, coalesce=True)
        scheduler.add_job(campaigns_tick, "interval", minutes=5, max_instances=1, coalesce=True)
        # 10:00 de Argentina (13:00 UTC): dentro de la franja de envío.
        scheduler.add_job(lifecycle_daily, "cron", hour=13, minute=0, timezone="UTC", max_instances=1, coalesce=True)
        scheduler.add_job(campaigns_conversions, "cron", hour=7, minute=0, timezone="UTC", max_instances=1, coalesce=True)
        scheduler.add_job(cv_review_housekeeping, "interval", hours=1, max_instances=1, coalesce=True)
        scheduler.add_job(forms_housekeeping, "interval", hours=24, max_instances=1, coalesce=True)
        scheduler.add_job(forms_ai_tick, "interval", minutes=5, max_instances=1, coalesce=True)
        scheduler.add_job(rubros_ia_tick, "interval", minutes=10, max_instances=1, coalesce=True)
        # IA: indexación cada 10 min y barrido nocturno a las 03:00 de Argentina (06:00 UTC).
        scheduler.add_job(ai_index_tick, "interval", minutes=10, max_instances=1, coalesce=True)
        scheduler.add_job(ai_nightly, "cron", hour=6, minute=0, timezone="UTC", max_instances=1, coalesce=True)
        scheduler.add_job(purge_ai_activity, "interval", hours=24, max_instances=1, coalesce=True)
        scheduler.add_job(talent_search_housekeeping, "interval", hours=24, max_instances=1, coalesce=True)

    scheduler.add_job(purge_site_events, "interval", hours=24)
    scheduler.add_job(cv_search_tick, "interval", minutes=10, max_instances=1, coalesce=True)
    scheduler.start()
    logger.info("scheduler_started")
