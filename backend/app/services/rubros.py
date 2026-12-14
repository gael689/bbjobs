"""Rubro de cada puesto de la experiencia de un candidato (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §3.2,
opción b). Sirve para el filtro "Rubro" del buscador del admin, junto con el rubro de las búsquedas a
las que se postuló (opción a).

Primero reglas por palabras (gratis, sin IA): cubren los puestos comunes de Bahía Blanca. Lo que las
reglas no ubican queda sin rubro (`industry_id` NULL) y con `industry_from_title` anotado, para no
volver a mirarlo hasta que cambie el título. Más adelante la IA puede completar esos (sólo con el
título del puesto, sin datos personales).
"""
from __future__ import annotations

import re

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.candidate import Experience
from app.models.catalogs import Industry
from app.services.job_search import normalize_text

logger = structlog.get_logger("app.services.rubros")

BATCH = 2000

# slug del catálogo → raíces (sin tildes, en minúscula). Una raíz matchea al principio de una
# palabra ("cociner" → cocinero, cocinera). Gana la raíz más larga que aparezca: así
# "maestro mayor de obra" va a construcción y no a educación por "maestr", y "redes sociales"
# a marketing y no a tecnología por "redes".
REGLAS: dict[str, tuple[str, ...]] = {
    "administracion": (
        "administrativ", "administracion", "contador", "contadora", "contable", "contabilidad",
        "secretari", "recepcionista", "data entry", "carga de datos", "facturacion", "facturista",
        "tesorer", "liquidacion de sueldos", "liquidador", "auditor", "abogad", "escriban",
        "asistente administrativ", "analista contable", "cuentas a pagar", "cuentas a cobrar",
        "cobranza", "gestor", "bancari",
    ),
    "comercio": (
        "vendedor", "vendedora", "ventas", "cajer", "repositor", "comercial", "atencion al cliente",
        "atencion al publico", "promotor", "encargado de local", "encargada de local", "merchandis",
        "comerciante", "kiosquer", "almacener", "carnicer", "verduler", "preventista",
        "asesor comercial", "ejecutivo de cuentas", "call center", "telemarketer",
    ),
    "construccion": (
        "albanil", "construccion", "arquitect", "maestro mayor de obra", "capataz", "carpinter",
        "plomer", "gasista", "pintor de obra", "obra civil", "jefe de obra", "durlock", "techista",
        "herrer", "ingeniero civil", "topograf", "yesero", "ceramista",
    ),
    "educacion": (
        "docente", "maestr", "profesor", "preceptor", "tutor", "educador", "maestra jardinera",
        "bibliotecari", "asistente educativ", "directora de escuela", "director de escuela",
    ),
    "gastronomia": (
        "cociner", "cocina", "mozo", "moza", "camarer", "meser", "bartender", "barman", "barista",
        "chef", "pizzer", "panader", "pasteler", "bacher", "parriller", "sandwicher", "gastronom",
        "ayudante de cocina", "jefe de cocina", "heladeri", "cafeteri",
    ),
    "industria": (
        "operari", "operador de planta", "mecanic", "soldador", "soldadura", "tornero", "tornera",
        "electromecanic", "mantenimiento", "matricer", "produccion", "control de calidad",
        "instrumentista", "petroquimic", "electricista", "electronic", "tecnico electronico",
        "tecnico electromecanico", "planta", "fresador", "caldero", "montajista", "ingeniero industrial",
        "ingeniero mecanico", "ingeniero quimico", "metalurgic", "refineria", "puerto", "estibador",
    ),
    "logistica": (
        "chofer", "conductor", "camioner", "transportista", "repartidor", "delivery", "cadete",
        "deposito", "logistic", "autoelevador", "clarkista", "fletero", "despachante",
        "expedicion", "almacen de deposito", "picking", "operario de deposito", "encargado de deposito",
    ),
    "marketing": (
        "marketing", "community manager", "redes sociales", "disenador grafico", "disenadora grafica",
        "diseno grafico", "publicidad", "publicista", "creador de contenido", "fotograf", "periodist",
        "comunicacion", "prensa",
    ),
    "recursos-humanos": (
        "recursos humanos", "rrhh", "selectora", "selector de personal", "reclutador", "reclutadora",
        "analista de seleccion", "capacitacion", "relaciones laborales", "liquidacion de haberes",
    ),
    "salud": (
        "enfermer", "medic", "kinesiolog", "psicolog", "odontolog", "farmac", "acompanante terapeutic",
        "cuidador", "cuidadora", "nutricionist", "fonoaudiolog", "bioquimic", "radiolog", "veterinari",
        "instrumentador quirurgic", "obstetr", "terapista", "geriatric", "auxiliar de enfermeria",
        "asistente dental", "optic",
    ),
    "tecnologia": (
        "programador", "programadora", "desarrollador", "desarrolladora", "developer", "software",
        "sistemas", "soporte tecnico", "informatic", "analista funcional", "devops", "data analyst",
        "analista de datos", "tester", "frontend", "backend", "full stack", "fullstack",
        "tecnico en computacion", "redes", "administrador de redes", "help desk", "mesa de ayuda",
    ),
}

_PATRONES: list[tuple[int, str, re.Pattern]] = sorted(
    ((len(raiz), slug, re.compile(r"(?<![a-z0-9])" + re.escape(raiz.strip())))
     for slug, raices in REGLAS.items() for raiz in raices),
    key=lambda t: -t[0],
)


def clasificar(titulo: str | None) -> str | None:
    """Slug del rubro del puesto, o None si las reglas no lo ubican."""
    texto = " ".join(normalize_text(titulo).split())
    if not texto:
        return None
    for _largo, slug, patron in _PATRONES:
        if patron.search(texto):
            return slug
    return None


async def clasificar_pendientes(db: AsyncSession, limit: int = BATCH) -> dict:
    """Clasifica los puestos nuevos o cuyo título cambió. No commitea."""
    rubros = {slug: iid for slug, iid in (await db.execute(
        select(Industry.slug, Industry.id).where(Industry.is_active.is_(True)))).all()}
    filas = (await db.execute(
        select(Experience).where(or_(Experience.industry_from_title.is_(None),
                                     Experience.industry_from_title != Experience.role_title))
        .limit(limit))).scalars().all()
    stats = {"clasificados": 0, "sin_rubro": 0}
    for e in filas:
        slug = clasificar(e.role_title)
        e.industry_id = rubros.get(slug) if slug else None
        # Se guarda el título tal cual (no normalizado) para comparar en SQL con `role_title`.
        e.industry_from_title = e.role_title
        stats["clasificados" if e.industry_id else "sin_rubro"] += 1
    return stats
