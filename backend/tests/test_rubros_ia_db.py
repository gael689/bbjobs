"""Clasificador de puestos con IA (services/ai/rubros_ia.py): pura + contra Postgres con un Gemini de
mentira. Solo el título sale hacia la IA; el rubro se valida contra el catálogo."""
from __future__ import annotations

import os
import re
import uuid
from datetime import date

import pytest

from app.integrations.gemini_client import AIError, AIResult, AIUsage
from app.services.ai import rubros_ia
from app.services.ai.rubros_ia import ClasificacionOut, armar_prompt, titulo_para_ia, validar

TEST_DB = os.environ.get("TEST_DATABASE_URL")


# ── puras ────────────────────────────────────────────────────────────────────────────────

def test_titulo_para_ia_tacha_contacto_y_descarta_lo_inservible():
    assert titulo_para_ia("  Encargado   de turno ") == "Encargado de turno"
    assert titulo_para_ia("Cadete llamar al 291 4123456 o a juan@mail.com") is None
    assert titulo_para_ia("12345") is None and titulo_para_ia("") is None and titulo_para_ia(None) is None
    assert len(titulo_para_ia("Responsable " + "x" * 200)) <= rubros_ia.MAX_TITULO


def test_prompt_solo_lleva_titulos_y_rubros():
    prompt, refs = armar_prompt(["Encargado de turno", "Ñandú"], [("industria", "Industria")])
    assert "[t1] Encargado de turno" in prompt and "- industria: Industria" in prompt
    assert refs == {"t1": "encargado de turno", "t2": "nandu"}


def test_validar_es_de_esquema_cerrado():
    refs = {"t1": "a", "t2": "b", "t3": "c"}
    data = ClasificacionOut.model_validate({"items": [
        {"ref": "t1", "rubro": "industria"}, {"ref": "T2", "rubro": "inventado"},
        {"ref": "t9", "rubro": "industria"}]})
    assert validar(data, refs, {"industria"}) == {"a": "industria", "b": None, "c": None}
    assert validar(ClasificacionOut(items=[{"ref": "t3", "rubro": "Ninguno"}]), refs, {"industria"})["c"] is None


# ── con base ─────────────────────────────────────────────────────────────────────────────

pytestmark_db = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL no definida (base descartable)")

if TEST_DB:
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.config import settings
    from app.models.ai import AiUsageLog
    from app.models.candidate import CandidateProfile, Experience
    from app.models.catalogs import Industry
    from app.models.core import User
    from app.models.settings import SettingKey, SiteSetting
    from app.services import rubros


class FakeAI:
    """Cuando el título dice «alquimista» devuelve el rubro de prueba; a «robot» le inventa uno."""

    def __init__(self, slug, falla=None):
        self.slug, self.falla, self.prompts, self.features = slug, falla, [], []

    async def generate_json(self, *, system, prompt, model, feature, **kw):
        self.prompts.append(prompt)
        self.features.append(feature)
        if self.falla:
            raise self.falla
        items = []
        for ref, titulo in re.findall(r"\[(t\d+)\] (.+)", prompt):
            rubro = self.slug if "alquimista" in titulo.lower() else "rubro-que-no-existe" if "robot" in titulo.lower() else "ninguno"
            items.append({"ref": ref, "rubro": rubro})
        return AIResult(data=model.model_validate({"items": items}),
                        usage=AIUsage(model="gemini-3.5-flash-lite", input_tokens=500, output_tokens=100))


@pytest.fixture
async def maker(monkeypatch):
    engine = create_async_engine(TEST_DB)
    monkeypatch.setattr(settings, "MODULOS_NUEVOS_ACTIVOS", True)
    monkeypatch.setattr(settings, "AI_DAILY_BUDGET_USD", 100.0)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _mundo(maker, interruptor=True):
    tag = uuid.uuid4().hex[:8]
    async with maker() as db:
        rubro = Industry(id=uuid.uuid4(), name=f"Metal {tag}", slug=f"metal-{tag}")
        u = User(id=uuid.uuid4(), email=f"c-{tag}@mail.com", role="candidate", is_active=True)
        db.add_all([rubro, u])
        await db.flush()
        c = CandidateProfile(id=uuid.uuid4(), user_id=u.id, first_name="Ana", last_name=f"Secreta{tag}",
                             phone="2914000000", birth_date=date(1990, 1, 1))
        db.add(c)
        await db.flush()
        titulos = [f"Alquimista {tag}", f"Alquimista {tag}", f"Robot {tag}", f"Pasante {tag}",
                   f"Alquimista CNC llamar 291 4123456 {tag}"]
        exps = [Experience(id=uuid.uuid4(), candidate_id=c.id, company_name="Empresa Reservada SA",
                           role_title=t, start_date=date(2020, 1, 1)) for t in titulos]
        db.add_all(exps)
        if interruptor:
            ya = (await db.execute(select(SiteSetting).where(SiteSetting.key == SettingKey.rubros_ia_activa.value))).scalar()
            if ya:
                ya.enabled = True
            else:
                db.add(SiteSetting(key=SettingKey.rubros_ia_activa.value, enabled=True))
        await db.commit()
        # Las reglas pasan primero (son quienes marcan "ya revisado").
        await rubros.clasificar_pendientes(db, limit=100000)
        await db.commit()
    return {"tag": tag, "rubro": rubro, "cand": c, "ids": [e.id for e in exps], "titulos": titulos}


async def _tick(maker, provider):
    async with maker() as db:
        stats = await rubros_ia.tick(db, provider)
        await db.commit()
    return stats


async def _estado(maker, ids):
    async with maker() as db:
        return {e.role_title: e for e in (await db.execute(select(Experience).where(Experience.id.in_(ids)))).scalars()}


@pytestmark_db
async def test_clasifica_dedupe_valida_y_no_repite(maker):
    w = await _mundo(maker)
    ia = FakeAI(w["rubro"].slug)
    stats = await _tick(maker, ia)
    # Un solo llamado, con títulos únicos y sin nada de la persona ni de la empresa.
    assert len(ia.prompts) == 1 and set(ia.features) == {"rubro_puestos"}
    p = ia.prompts[0]
    assert p.count(f"Alquimista {w['tag']}") == 1
    assert "Ana" not in p and "Secreta" not in p and "Reservada" not in p and "4123456" not in p
    e = await _estado(maker, w["ids"])
    assert e[f"Alquimista {w['tag']}"].industry_id == w["rubro"].id           # los dos puestos iguales
    assert e[f"Robot {w['tag']}"].industry_id is None                       # rubro inventado → sin rubro
    assert e[f"Pasante {w['tag']}"].industry_id is None                     # «ninguno»
    assert all(x.industry_ai_title == x.role_title for x in e.values())     # todos marcados
    assert stats["puestos"] >= 2
    # Segunda vuelta: nada nuevo que preguntar.
    ia2 = FakeAI(w["rubro"].slug)
    await _tick(maker, ia2)
    assert ia2.prompts == []
    async with maker() as db:
        log = (await db.execute(select(AiUsageLog).where(AiUsageLog.feature == "rubro_puestos"))).scalars().all()
        assert log and all(r.cost_usd > 0 for r in log)


@pytestmark_db
async def test_con_el_interruptor_apagado_o_la_compuerta_cerrada_no_hay_ia(maker, monkeypatch):
    w = await _mundo(maker, interruptor=False)
    async with maker() as db:
        # Si otro test lo dejó prendido en la base compartida, se apaga para este.
        s = (await db.execute(select(SiteSetting).where(SiteSetting.key == SettingKey.rubros_ia_activa.value))).scalar()
        if s:
            s.enabled = False
            await db.commit()
    ia = FakeAI(w["rubro"].slug)
    await _tick(maker, ia)
    assert ia.prompts == []
    async with maker() as db:
        db.add(SiteSetting(key=SettingKey.rubros_ia_activa.value, enabled=True)) if not s else None
        s2 = (await db.execute(select(SiteSetting).where(SiteSetting.key == SettingKey.rubros_ia_activa.value))).scalar()
        s2.enabled = True
        await db.commit()
    monkeypatch.setattr(settings, "MODULOS_NUEVOS_ACTIVOS", False)
    await _tick(maker, ia)
    assert ia.prompts == []


@pytestmark_db
async def test_error_pasajero_se_reintenta_y_no_pisa_un_rubro_de_las_reglas(maker):
    w = await _mundo(maker)
    await _tick(maker, FakeAI(w["rubro"].slug, falla=AIError("sin cuota", transient=True)))
    e = await _estado(maker, w["ids"])
    # Nada marcado se reintenta; solo el título con teléfono (no se puede mandar) queda descartado.
    assert all(x.industry_ai_title is None for t, x in e.items() if "llamar" not in t)
    # Un puesto que las reglas ya ubicaron nunca llega a la IA.
    async with maker() as db:
        db.add(Experience(id=uuid.uuid4(), candidate_id=w["cand"].id, company_name="X",
                          role_title=f"Soldador {w['tag']}", start_date=date(2021, 1, 1)))
        await db.commit()
        await rubros.clasificar_pendientes(db, limit=100000)
        await db.commit()
    ia = FakeAI(w["rubro"].slug)
    await _tick(maker, ia)
    assert "Soldador" not in ia.prompts[0]


@pytestmark_db
async def test_error_definitivo_marca_el_lote_para_no_gastar_de_nuevo(maker):
    w = await _mundo(maker)
    await _tick(maker, FakeAI(w["rubro"].slug, falla=AIError("JSON inválido", transient=False)))
    ia = FakeAI(w["rubro"].slug)
    await _tick(maker, ia)
    assert ia.prompts == []


@pytestmark_db
async def test_si_cambia_el_titulo_se_vuelve_a_mirar(maker):
    w = await _mundo(maker)
    await _tick(maker, FakeAI(w["rubro"].slug))
    async with maker() as db:
        e = await db.get(Experience, w["ids"][3])             # «Pasante …»
        e.role_title = f"Alquimista de precisión {w['tag']}"
        await db.commit()
        await rubros.clasificar_pendientes(db, limit=100000)
        await db.commit()
    await _tick(maker, FakeAI(w["rubro"].slug))
    async with maker() as db:
        assert (await db.get(Experience, w["ids"][3])).industry_id == w["rubro"].id
