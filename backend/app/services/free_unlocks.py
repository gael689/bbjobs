"""Desbloqueo gratis del mes (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §4).

La IA le muestra a la empresa hasta 3 perfiles de la Base de Talento que no se postularon,
ocultos (sin nombre ni contacto). Cada mes calendario (hora argentina) la empresa puede
desbloquear gratis tantos como diga su plan (`plans.free_recommendation_unlocks_per_month`;
el gratis, 1). No se acumulan: lo que no se usa en el mes se pierde. Solo sirve para perfiles
que la IA le recomendó en una de SUS búsquedas; para el resto de la Base están los packs.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.payment import Plan, Subscription, TalentUnlock

AR = ZoneInfo("America/Argentina/Buenos_Aires")


def mes_de(now: datetime | None = None) -> date:
    """Primer día del mes en curso, en hora argentina."""
    local = (now or datetime.now(timezone.utc)).astimezone(AR)
    return date(local.year, local.month, 1)


async def cupo_mensual(db: AsyncSession, company_id: uuid.UUID) -> int:
    """Lo que da el plan de la empresa. Sin suscripción cargada, lo del plan gratis."""
    n = (await db.execute(
        select(Plan.free_recommendation_unlocks_per_month).join(Subscription, Subscription.plan_id == Plan.id)
        .where(Subscription.company_id == company_id)
    )).scalar_one_or_none()
    if n is None:
        n = (await db.execute(select(Plan.free_recommendation_unlocks_per_month)
                              .where(Plan.code == "free"))).scalar_one_or_none()
    return int(n or 0)


async def usados(db: AsyncSession, company_id: uuid.UUID, mes: date) -> int:
    return int((await db.execute(select(func.count(TalentUnlock.id)).where(
        TalentUnlock.company_id == company_id, TalentUnlock.free_month == mes))).scalar_one())


async def disponibles(db: AsyncSession, company_id: uuid.UUID, now: datetime | None = None) -> int:
    return max(0, await cupo_mensual(db, company_id) - await usados(db, company_id, mes_de(now)))
