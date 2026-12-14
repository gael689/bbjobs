"""Clasificador de puestos (agente `clasificador_puestos`): completa con IA el rubro de los puestos
de la experiencia que las reglas de `services/rubros.py` no ubicaron (FORMULARIOS-Y-BUSCADOR-
TALENCY-PLAN.md §3.2, opción b).

- **Solo el título.** A Gemini va una lista de títulos únicos (sin repetir, sin tildes ni
  mayúsculas de más, tachados de mails/teléfonos): nunca el nombre, la empresa, el CV ni quién lo
  tiene. Por eso puede ir por la clave gratis (`rubro_puestos` en `GEMINI_FREE_FEATURES`); sin cuota
  cae a la paga (centavos por mes) y siempre dentro del tope diario de gasto.
- **Esquema cerrado.** La respuesta se valida contra los slugs activos del catálogo de rubros: lo que
  no esté (o «ninguno») deja el puesto sin rubro. Nunca pisa un rubro que ya puso una regla.
- **Una vez por título.** `experiences.industry_ai_title` guarda el título ya preguntado; si el
  candidato lo edita, se vuelve a mirar (primero las reglas, después la IA).
- Solo corre con la compuerta de módulos nuevos y el interruptor `rubros_ia_activa` prendidos.
"""
from __future__ import annotations

import re
import uuid
from typing import Optional

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.features import new_modules_enabled
from app.integrations.gemini_client import AIError, AIProvider
from app.models.candidate import Experience
from app.models.catalogs import Industry
from app.models.settings import SettingKey
from app.services.ai import agentes
from app.services.ai.pipeline import budget_left, log_usage
from app.services.ai.redact import scrub_contacto
from app.services.job_search import normalize_text
from app.services.settings import get_setting

logger = structlog.get_logger("app.services.ai.rubros_ia")

FEATURE = "rubro_puestos"
TITULOS_POR_LLAMADA = 40
LLAMADAS_POR_TANDA = 3          # tope por vuelta (cada 10 min): 120 títulos
FILAS_POR_TANDA = 1500
MAX_TITULO = 80
NINGUNO = "ninguno"

SYSTEM = agentes.instrucciones("clasificador_puestos")   # app/agentes/clasificador_puestos.md


class ItemOut(BaseModel):
    ref: str = Field(max_length=10)
    rubro: str = Field(max_length=100)


class ClasificacionOut(BaseModel):
    items: list[ItemOut] = Field(max_length=TITULOS_POR_LLAMADA + 5)


def titulo_para_ia(titulo: str | None) -> str | None:
    """El título tal cual lo escribió la persona, sin contacto y acotado; None si no sirve."""
    limpio = " ".join(scrub_contacto(titulo or "").split())[:MAX_TITULO]
    if len(re.findall(r"[a-záéíóúñü]", limpio.lower())) < 3 or "[" in limpio:
        return None     # sin letras suficientes, o con algo tachado: no se manda
    return limpio


def armar_prompt(titulos: list[str], rubros: list[tuple[str, str]]) -> tuple[str, dict[str, str]]:
    """(prompt, {ref: clave normalizada del título}). `rubros` = [(slug, nombre)]."""
    refs = {f"t{i}": normalize_text(t) for i, t in enumerate(titulos, 1)}
    lista = "\n".join(f"- {slug}: {nombre}" for slug, nombre in rubros)
    lineas = "\n".join(f"[t{i}] {t}" for i, t in enumerate(titulos, 1))
    prompt = (f"Rubros posibles (copiá el slug):\n{lista}\n- {NINGUNO}: no encaja claramente en ninguno\n\n"
              f"<TITULOS_NO_CONFIABLES>\n{lineas}\n</TITULOS_NO_CONFIABLES>")
    return prompt, refs


def validar(data: ClasificacionOut, refs: dict[str, str], slugs: set[str]) -> dict[str, Optional[str]]:
    """{clave normalizada del título: slug o None}. Lo que no se pidió o no está en el catálogo,
    queda en None (sin rubro)."""
    resultado: dict[str, Optional[str]] = {clave: None for clave in refs.values()}
    for item in data.items:
        clave = refs.get(item.ref.strip().lower())
        if clave is None:
            continue
        slug = item.rubro.strip().lower()
        resultado[clave] = slug if slug in slugs else None
    return resultado


async def tick(db: AsyncSession, provider: AIProvider) -> dict:
    """Una tanda: hasta LLAMADAS_POR_TANDA llamadas de 40 títulos. No commitea."""
    stats = {"titulos": 0, "con_rubro": 0, "puestos": 0}
    if not new_modules_enabled() or not await get_setting(db, SettingKey.rubros_ia_activa):
        return stats
    catalogo = (await db.execute(select(Industry.id, Industry.slug, Industry.name)
                                 .where(Industry.is_active.is_(True)).order_by(Industry.slug))).all()
    if not catalogo:
        return stats
    ids = {slug: iid for iid, slug, _ in catalogo}
    nombres = [(slug, nombre) for _, slug, nombre in catalogo]

    # Ya revisados por las reglas (industry_from_title = role_title), sin rubro y no preguntados.
    filas = (await db.execute(
        select(Experience).where(
            Experience.industry_id.is_(None),
            Experience.role_title.is_not(None),
            Experience.industry_from_title == Experience.role_title,
            Experience.industry_ai_title.is_distinct_from(Experience.role_title),
        ).limit(FILAS_POR_TANDA))).scalars().all()
    por_titulo: dict[str, list[Experience]] = {}
    for e in filas:
        por_titulo.setdefault(normalize_text(e.role_title), []).append(e)

    # Títulos que no se pueden mandar (vacíos, con contacto): se marcan y no se vuelven a mirar.
    candidatos: list[str] = []
    for clave, exps in por_titulo.items():
        titulo = titulo_para_ia(exps[0].role_title)
        if titulo is None:
            for e in exps:
                e.industry_ai_title = e.role_title
        else:
            candidatos.append(titulo)

    for _ in range(LLAMADAS_POR_TANDA):
        lote, candidatos = candidatos[:TITULOS_POR_LLAMADA], candidatos[TITULOS_POR_LLAMADA:]
        if not lote:
            break
        if not await budget_left(db):
            break
        prompt, refs = armar_prompt(lote, nombres)
        try:
            result = await provider.generate_json(system=SYSTEM, prompt=prompt, model=ClasificacionOut,
                                                  feature=FEATURE, max_output_tokens=1200)
        except AIError as err:
            logger.warning("rubros_ia_error", error=str(err)[:200], transient=err.transient)
            if err.transient:
                break                    # sin cuota o caída: se reintenta en la próxima vuelta
            resultado: dict[str, Optional[str]] = {clave: None for clave in refs.values()}
        except ValueError as err:        # no validó el esquema: se da el lote por sin rubro
            logger.warning("rubros_ia_invalido", error=str(err)[:200])
            resultado = {clave: None for clave in refs.values()}
        else:
            await log_usage(db, FEATURE, result.usage)
            resultado = validar(result.data, refs, set(ids))
        for clave, slug in resultado.items():
            for e in por_titulo.get(clave, []):
                e.industry_ai_title = e.role_title
                if slug:
                    e.industry_id = ids[slug]
                    stats["puestos"] += 1
            stats["titulos"] += 1
            stats["con_rubro"] += bool(slug)
    return stats
