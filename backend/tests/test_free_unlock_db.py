"""Desbloqueo gratis del mes de un perfil recomendado por la IA (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md
§4), contra Postgres (base descartable, `TEST_DATABASE_URL`)."""
from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timezone

import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL no definida (base descartable)")

if TEST_DB:
    import httpx
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.api.deps import get_current_user, get_db
    from app.api.v1 import recommendations as recs_api
    from app.core.config import settings
    from app.models.ai import JobRecommendation
    from app.models.candidate import CandidateProfile
    from app.models.catalogs import ContractType, Industry, Zone
    from app.models.company import CompanyProfile
    from app.models.core import User
    from app.models.job import JobPosting
    from app.models.payment import Plan, Subscription, TalentUnlock
    from app.services import free_unlocks


@pytest.fixture
async def maker():
    engine = create_async_engine(TEST_DB)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def client(maker, monkeypatch):
    from app.main import app

    monkeypatch.setattr(settings, "MODULOS_NUEVOS_ACTIVOS", True)

    async def _visibles(db):
        return True
    monkeypatch.setattr(recs_api, "recs_visibles_para_empresas", _visibles)

    async def _db():
        async with maker() as db:
            yield db

    class Sesion:
        user = None

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: Sesion.user
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            c.sesion = Sesion
            yield c
    finally:
        app.dependency_overrides.clear()


async def _world(maker, cupo=1):
    tag = uuid.uuid4().hex[:6]
    async with maker() as db:
        ind = Industry(id=uuid.uuid4(), name=f"Rubro {tag}", slug=f"rubro-{tag}")
        zone = Zone(id=uuid.uuid4(), name=f"Zona {tag}", slug=f"zona-{tag}")
        ct = ContractType(id=uuid.uuid4(), name=f"Contrato {tag}")
        plan = Plan(id=uuid.uuid4(), code=f"p-{tag}", name="Plan", monthly_price=0,
                    free_recommendation_unlocks_per_month=cupo)
        ua = User(id=uuid.uuid4(), email=f"a-{tag}@empresa.com", role="company", is_active=True)
        ub = User(id=uuid.uuid4(), email=f"b-{tag}@empresa.com", role="company", is_active=True)
        db.add_all([ind, zone, ct, plan, ua, ub])
        await db.flush()

        def empresa(u, n):
            return CompanyProfile(id=uuid.uuid4(), user_id=u.id, legal_name=f"{n} {tag}", cuit=f"30-{uuid.uuid4().hex[:8]}-9",
                                  industry_id=ind.id, responsible_full_name="R", responsible_phone="2910000000",
                                  responsible_email="r@empresa.com", verification_status="verified")
        ca, cb = empresa(ua, "A"), empresa(ub, "B")
        db.add_all([ca, cb])
        await db.flush()
        db.add(Subscription(id=uuid.uuid4(), company_id=ca.id, plan_id=plan.id))
        ja = JobPosting(id=uuid.uuid4(), company_id=ca.id, company_legal_name_snapshot=ca.legal_name, title="Contador",
                        description="Liquidación de sueldos.", industry_id=ind.id, zone_id=zone.id,
                        contract_type_id=ct.id, modality="presencial", status="active", moderation_status="approved",
                        published_at=datetime.now(timezone.utc))
        jb = JobPosting(id=uuid.uuid4(), company_id=cb.id, company_legal_name_snapshot=cb.legal_name, title="Contador",
                        description="Igual.", industry_id=ind.id, zone_id=zone.id, contract_type_id=ct.id,
                        modality="presencial", status="active", moderation_status="approved",
                        published_at=datetime.now(timezone.utc))
        db.add_all([ja, jb])
        cands = []
        for i in range(5):
            u = User(id=uuid.uuid4(), email=f"c{i}-{tag}@mail.com", role="candidate", is_active=True)
            db.add(u)
            await db.flush()
            c = CandidateProfile(id=uuid.uuid4(), user_id=u.id, first_name=f"Nombre{i}", last_name=f"Ap{tag}",
                                 phone="2914000000", birth_date=date(1990, 1, 1), visible_in_talent_pool=True)
            db.add(c)
            cands.append(c)
        await db.flush()
        # 4 recomendados de la Base para A (score 90..60): la empresa ve los 3 primeros. El 5.º
        # candidato está recomendado solo en la búsqueda de B.
        for i, c in enumerate(cands[:4]):
            db.add(JobRecommendation(id=uuid.uuid4(), job_id=ja.id, candidate_id=c.id, source="talent", hybrid_fit=0.8,
                                     coverage=0.8, final_score=90 - 10 * i, weights_version="t"))
        db.add(JobRecommendation(id=uuid.uuid4(), job_id=jb.id, candidate_id=cands[4].id, source="talent",
                                 hybrid_fit=0.8, coverage=0.8, final_score=90, weights_version="t"))
        await db.commit()
    return {"ua": ua, "ub": ub, "ca": ca, "cb": cb, "ja": ja, "jb": jb, "cands": cands}


def _ref(w, i, empresa="ca"):
    from urllib.parse import quote
    return quote(recs_api.candidate_ref(w[empresa].id, w["cands"][i].id), safe="")   # "#" como %23


async def test_uno_gratis_por_mes_solo_para_recomendados_visibles(maker, client):
    w = await _world(maker, cupo=1)
    client.sesion.user = w["ua"]
    r = await client.get(f"/api/v1/me/company/jobs/{w['ja'].id}/recommendations")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["free_unlocks_left"] == 1 and len(d["talent"]) == 3 and all(t["locked"] for t in d["talent"])

    # El 4.º está fuera de lo que la empresa ve: no se puede desbloquear gratis.
    r = await client.post(f"/api/v1/me/company/jobs/{w['ja'].id}/recommendations/{_ref(w, 3)}/unlock")
    assert r.status_code == 404
    r = await client.post(f"/api/v1/me/company/jobs/{w['ja'].id}/recommendations/{_ref(w, 1)}/unlock")
    assert r.status_code == 200, r.text
    assert r.json()["name"].startswith("Nombre1") and r.json()["free_unlocks_left"] == 0
    # Idempotente: volver a pedirlo no gasta.
    r = await client.post(f"/api/v1/me/company/jobs/{w['ja'].id}/recommendations/{_ref(w, 1)}/unlock")
    assert r.status_code == 200
    # El segundo del mes, no.
    r = await client.post(f"/api/v1/me/company/jobs/{w['ja'].id}/recommendations/{_ref(w, 0)}/unlock")
    assert r.status_code == 402

    d = (await client.get(f"/api/v1/me/company/jobs/{w['ja'].id}/recommendations")).json()
    abiertos = [t for t in d["talent"] if not t["locked"]]
    assert [t["name"] for t in abiertos] == [f"Nombre1 Ap{w['cands'][1].last_name[2:]}"]
    async with maker() as db:
        u = (await db.execute(select(TalentUnlock).where(TalentUnlock.company_id == w["ca"].id))).scalar_one()
        assert u.pack_id is None and u.free_month == free_unlocks.mes_de() and u.job_id == w["ja"].id


async def test_otra_empresa_no_puede_usar_ni_ver_lo_de_a(maker, client):
    w = await _world(maker)
    client.sesion.user = w["ub"]
    # B no puede usar la búsqueda de A, ni desbloquear con su propia búsqueda a alguien que no le recomendaron.
    assert (await client.post(f"/api/v1/me/company/jobs/{w['ja'].id}/recommendations/{_ref(w, 0, 'cb')}/unlock")
            ).status_code == 404
    assert (await client.post(f"/api/v1/me/company/jobs/{w['jb'].id}/recommendations/{_ref(w, 0, 'cb')}/unlock")
            ).status_code == 404
    # La referencia de A no sirve en B (es por empresa).
    assert (await client.post(f"/api/v1/me/company/jobs/{w['jb'].id}/recommendations/{_ref(w, 4, 'ca')}/unlock")
            ).status_code == 404


async def test_el_cupo_es_por_mes_calendario_argentino_y_no_se_acumula(maker):
    w = await _world(maker, cupo=2)
    # 31/12 a las 22 h de Argentina ya es 1/1 en UTC: sigue siendo diciembre.
    assert free_unlocks.mes_de(datetime(2027, 1, 1, 1, 0, tzinfo=timezone.utc)) == date(2026, 12, 1)
    async with maker() as db:
        db.add(TalentUnlock(id=uuid.uuid4(), company_id=w["ca"].id, candidate_id=w["cands"][0].id,
                            free_month=date(2026, 11, 1), job_id=w["ja"].id))
        await db.commit()
        assert await free_unlocks.usados(db, w["ca"].id, date(2026, 11, 1)) == 1
        # Noviembre no se arrastra a diciembre: el cupo vuelve a 2, ni 3 ni 1.
        assert await free_unlocks.disponibles(db, w["ca"].id, datetime(2026, 12, 15, tzinfo=timezone.utc)) == 2


async def test_sin_suscripcion_usa_el_plan_gratis(maker):
    w = await _world(maker)
    async with maker() as db:
        gratis = (await db.execute(select(Plan).where(Plan.code == "free"))).scalar_one_or_none()
        esperado = gratis.free_recommendation_unlocks_per_month if gratis else 0
        assert await free_unlocks.cupo_mensual(db, w["cb"].id) == esperado
