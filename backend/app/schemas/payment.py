from pydantic import BaseModel, Field
from typing import Optional, Any
from datetime import datetime
import uuid
from app.core.config import settings
from app.models.payment import SubscriptionStatus, PaymentType, JobFeatureStatus

# Precio fijo de destacar una búsqueda — único producto pago de Fase 1. No es configurable por
# admin (a diferencia del viejo diseño de "duración configurable"): un número fijo en el código,
# igual que su espejo en el frontend (dashboard/company/types.ts::FEATURED_JOB_PRICE).
_FEATURED_JOB_PRICE_BASE: float = 5000.0
FEATURED_JOB_CURRENCY: str = "ARS"


def featured_job_price() -> float:
    """El precio que se cobra por destacar, con la variable de entorno pisando la constante.

    Se resuelve en cada llamada y no al importar el módulo: así cambiar la variable en Railway
    impacta con el redeploy y no hace falta tocar código. En operación normal la variable está
    vacía y devuelve la constante."""
    if settings.FEATURED_JOB_PRICE is not None:
        return float(settings.FEATURED_JOB_PRICE)
    return _FEATURED_JOB_PRICE_BASE

# Pack de la Base de Talento: pago único que acredita N desbloqueos de perfil. Mismo mecanismo
# de cobro que el destacado (preferencia de Checkout Pro), no una suscripción — ver
# BASE-TALENTO-Y-PLANES-PLAN.md §5. Espejo en el frontend: dashboard/company/types.ts.
_TALENT_PACK_PRICE_BASE: float = 49900.0
TALENT_PACK_CREDITS: int = 15
TALENT_PACK_CURRENCY: str = "ARS"


def talent_pack_price() -> float:
    """Ídem `featured_job_price`, para el pack de la Base de Talento."""
    if settings.TALENT_PACK_PRICE is not None:
        return float(settings.TALENT_PACK_PRICE)
    return _TALENT_PACK_PRICE_BASE

# Revisión de CV (v4 §6): pago único de un postulante. **Precio provisorio** hasta que lo
# defina Eugenia (decisión D15); se pisa con CV_REVIEW_PRICE sin tocar código.
_CV_REVIEW_PRICE_BASE: float = 15000.0
CV_REVIEW_CURRENCY: str = "ARS"


def cv_review_price() -> float:
    """Ídem `featured_job_price`, para la Revisión de CV."""
    if settings.CV_REVIEW_PRICE is not None:
        return float(settings.CV_REVIEW_PRICE)
    return _CV_REVIEW_PRICE_BASE


class PlanCreate(BaseModel):
    code: str
    name: str
    description: Optional[str] = None
    monthly_price: float
    currency: str = "ARS"
    max_active_job_postings: Optional[int] = None
    max_visible_applications_per_posting: Optional[int] = None
    includes_observatory_full: bool = False
    included_featured_per_month: int = 0
    free_recommendation_unlocks_per_month: int = 0
    features_json: Optional[dict[str, Any]] = None
    is_active: bool = True

class PlanUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    monthly_price: Optional[float] = None
    is_active: Optional[bool] = None
    free_recommendation_unlocks_per_month: Optional[int] = Field(default=None, ge=0, le=50)
    features_json: Optional[dict[str, Any]] = None

class PlanResponse(PlanCreate):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class SubscriptionResponse(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    plan: PlanResponse
    status: SubscriptionStatus
    current_period_start: Optional[datetime] = None
    current_period_end: Optional[datetime] = None
    cancel_at_period_end: bool
    
    class Config:
        from_attributes = True

class PaymentCheckoutResponse(BaseModel):
    init_point: str
    payment_id: uuid.UUID


class JobFeatureResponse(BaseModel):
    id: uuid.UUID
    job_posting_id: uuid.UUID
    status: JobFeatureStatus
    starts_at: Optional[datetime] = None
    ends_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class FeatureStatusResponse(BaseModel):
    """Estado puntual de un job — usado por el frontend para el polling al volver del checkout
    de Mercado Pago. La fuente de verdad sigue siendo el webhook; esto sólo refleja lo que ya
    se resolvió."""
    payment_status: Optional[str] = None  # Payment.mp_status: approved/rejected/pending/None
    feature_status: Optional[JobFeatureStatus] = None
    is_featured: bool
    featured_until: Optional[datetime] = None


class FeatureHistoryItem(BaseModel):
    """Una fila del historial de 'destacar búsqueda' — reusada tanto por
    GET /me/company/features (scoped a la empresa logueada) como por GET /admin/features
    (todas las empresas, con company_name adicional)."""
    payment_id: uuid.UUID
    job_posting_id: uuid.UUID
    job_title: str
    company_name: Optional[str] = None  # sólo se completa en la vista admin
    amount: float
    currency: str
    payment_status: Optional[str] = None
    feature_status: JobFeatureStatus
    purchased_at: datetime
    starts_at: Optional[datetime] = None
    ends_at: Optional[datetime] = None

