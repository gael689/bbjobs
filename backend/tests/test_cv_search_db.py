"""Buscador del admin sobre toda la base: texto del CV y rubro (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md
§3.2), contra Postgres (base descartable, `TEST_DATABASE_URL`). Cada test crea su mundo.
"""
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
    from app.models.candidate import CandidateCvSearch, CandidateProfile, Experience
    from app.models.catalogs import ContractType, Industry, Zone
    from app.models.company import CompanyProfile
    from app.models.core import User
    from app.models.job import Application, JobPosting
    from app.services import cv_search
    from app.services.ai import ingest


@pytest.fixture
async def maker():
    engine = create_async_engine(TEST_DB)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def client(maker):
    from app.main import app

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


@pytest.fixture
def pdf_falso(monkeypatch):
    """El "PDF" es el texto mismo: se reemplaza el extractor (pypdf ya tiene sus tests)."""
    def extraer(data: bytes):
        return ingest.CvExtraction(status="ok", text=data.decode())
    monkeypatch.setattr(ingest, "extract_cv_text", extraer)


async def _world(maker):
    tag = uuid.uuid4().hex[:6]
    async with maker() as db:
        rubro_a = Industry(id=uuid.uuid4(), name=f"Electrónica {tag}", slug=f"electronica-{tag}")
        rubro_b = Industry(id=uuid.uuid4(), name=f"Gastronomía {tag}", slug=f"gastronomia-{tag}")
        zone = Zone(id=uuid.uuid4(), name=f"Bahía {tag}", slug=f"bahia-{tag}")
        ct = ContractType(id=uuid.uuid4(), name=f"Dependencia {tag}")
        admin = User(id=uuid.uuid4(), email=f"admin-{tag}@talency.com", role="admin", is_active=True)
        ue = User(id=uuid.uuid4(), email=f"e-{tag}@empresa.com", role="company", is_active=True)
        db.add_all([rubro_a, rubro_b, zone, ct, admin, ue])
        await db.flush()
        empresa = CompanyProfile(id=uuid.uuid4(), user_id=ue.id, legal_name=f"Empresa {tag}",
                                 cuit=f"30-{uuid.uuid4().hex[:8]}-9", industry_id=rubro_a.id,
                                 responsible_full_name="R", responsible_phone="2910000000",
                                 responsible_email="r@empresa.com", verification_status="verified")
        db.add(empresa)
        await db.flush()

        def busqueda(rubro):
            return JobPosting(id=uuid.uuid4(), company_id=empresa.id, company_legal_name_snapshot=empresa.legal_name,
                              title=f"Puesto {tag}", description="Descripción.", industry_id=rubro.id,
                              zone_id=zone.id, contract_type_id=ct.id, modality="presencial", status="active",
                              moderation_status="approved", published_at=datetime.now(timezone.utc))
        ja, jb = busqueda(rubro_a), busqueda(rubro_b)
        db.add_all([ja, jb])

        users, cands = {}, {}
        for key, nombre in (("pdf", "Pedro"), ("perfil", "Paula"), ("nada", "Nora")):
            u = User(id=uuid.uuid4(), email=f"{key}-{tag}@mail.com", role="candidate", is_active=True)
            users[key] = u
            cands[key] = CandidateProfile(id=uuid.uuid4(), user_id=u.id, first_name=nombre, last_name=f"Test{tag}",
                                          phone="2914000000", birth_date=date(1990, 1, 1),
                                          cv_file_url=f"https://cv/{key}-{tag}.pdf")
        db.add_all(users.values())
        await db.flush()
        db.add_all(cands.values())
        await db.flush()
        db.add(Experience(id=uuid.uuid4(), candidate_id=cands["perfil"].id, company_name="Taller",
                          role_title=f"Técnica electrónica {tag}", start_date=date(2020, 1, 1)))
        db.add_all([
            Application(id=uuid.uuid4(), candidate_id=cands["pdf"].id, job_posting_id=ja.id, status="new"),
            Application(id=uuid.uuid4(), candidate_id=cands["nada"].id, job_posting_id=jb.id, status="new"),
        ])
        await db.commit()
    return {"tag": tag, "admin": admin, "cands": cands, "users": users, "rubro_a": rubro_a, "rubro_b": rubro_b}


TEXTOS = {
    "pdf": "Experiencia en reparación de placas. Técnico electrónico recibido en la ENET {tag}.",
    "perfil": "Atención al público.",
    "nada": "Cocinero en restaurante.",
}


def _fetch(w, llamadas):
    async def fetch(url: str) -> bytes:
        llamadas.append(url)
        key = url.rsplit("/", 1)[1].split("-")[0]
        return TEXTOS[key].format(tag=w["tag"]).encode()
    return fetch


async def _leer(maker, w, fetch):
    async with maker() as db:
        for key, c in w["cands"].items():
            profile = await db.get(CandidateProfile, c.id)
            assert await cv_search.refresh(db, profile, w["users"][key].email, fetch) == "ok"
        await db.commit()


async def _buscar(client, w, **params):
    client.sesion.user = w["admin"]
    r = await client.get("/api/v1/admin/candidates", params={"page_size": 100, **params})
    assert r.status_code == 200, r.text
    por_id = {str(c.id): k for k, c in w["cands"].items()}
    return {por_id[i["id"]]: i for i in r.json()["items"] if i["id"] in por_id}


async def test_encuentra_lo_que_esta_solo_en_el_pdf(maker, client, pdf_falso):
    w = await _world(maker)
    await _leer(maker, w, _fetch(w, []))

    res = await _buscar(client, w, q=f"tecnico electronico {w['tag']}")
    assert set(res) == {"pdf", "perfil"}
    assert res["pdf"]["found_in_cv"] is True          # sólo en el PDF
    assert res["perfil"]["found_in_cv"] is False      # en su experiencia

    # Sin buscar texto, nadie viene marcado.
    res = await _buscar(client, w, q=f"Test{w['tag']}")
    assert set(res) == {"pdf", "perfil", "nada"}
    assert not any(i["found_in_cv"] for i in res.values())


async def test_el_texto_va_anonimizado_y_no_se_relee_si_no_cambia(maker, pdf_falso):
    w = await _world(maker)
    llamadas: list[str] = []
    TEXTOS_CON_NOMBRE = {"pdf": "Pedro Test{tag} — técnico", "perfil": "x", "nada": "y"}

    async def fetch(url):
        llamadas.append(url)
        key = url.rsplit("/", 1)[1].split("-")[0]
        return TEXTOS_CON_NOMBRE[key].format(tag=w["tag"]).encode()

    await _leer(maker, w, fetch)
    async with maker() as db:
        fila = await db.get(CandidateCvSearch, w["cands"]["pdf"].id)
        assert "Pedro" not in fila.text and f"Test{w['tag']}" not in fila.text
        assert "técnico" in fila.text
        mios = {c.id for c in w["cands"].values()}
        pendientes = {p.id for p, _ in await cv_search.pending(db, limit=10_000)}
        assert not (mios & pendientes)

    await _leer(maker, w, fetch)
    assert len(llamadas) == 3                          # la segunda vuelta no descargó nada

    # Cambia el CV: vuelve a quedar pendiente. Lo saca: se borra el texto.
    async with maker() as db:
        p = await db.get(CandidateProfile, w["cands"]["pdf"].id)
        p.cv_file_url = f"https://cv/pdf-{w['tag']}-v2.pdf"
        q = await db.get(CandidateProfile, w["cands"]["nada"].id)
        q.cv_file_url = None
        await db.commit()
        assert w["cands"]["pdf"].id in {x.id for x, _ in await cv_search.pending(db, limit=10_000)}
        await cv_search.purge_without_cv(db)
        await db.commit()
        assert await db.get(CandidateCvSearch, w["cands"]["nada"].id) is None


async def test_extraccion_fallida_queda_marcada(maker):
    w = await _world(maker)

    async def roto(url):
        raise RuntimeError("cloudinary caído")

    async with maker() as db:
        p = await db.get(CandidateProfile, w["cands"]["pdf"].id)
        assert await cv_search.refresh(db, p, None, roto) == "failed"
        await db.commit()
        fila = (await db.execute(select(CandidateCvSearch).where(CandidateCvSearch.candidate_id == p.id))).scalar_one()
        assert fila.status == "failed" and fila.text is None


async def test_filtro_por_rubro_de_sus_postulaciones(maker, client):
    w = await _world(maker)
    res = await _buscar(client, w, q=f"Test{w['tag']}", industry_id=str(w["rubro_a"].id))
    assert set(res) == {"pdf"}
    res = await _buscar(client, w, q=f"Test{w['tag']}", industry_id=str(w["rubro_b"].id))
    assert set(res) == {"nada"}


async def test_solo_el_admin(maker, client):
    w = await _world(maker)
    client.sesion.user = w["users"]["pdf"]
    r = await client.get("/api/v1/admin/candidates", params={"q": "tecnico"})
    assert r.status_code == 403


async def test_filtro_por_rubro_de_sus_puestos(maker, client):
    """Paula no se postuló a nada, pero su puesto ("Técnica electrónica") es de industria."""
    from app.services import rubros

    w = await _world(maker)
    async with maker() as db:
        industria = (await db.execute(select(Industry).where(Industry.slug == "industria"))).scalar_one_or_none()
        if industria is None:
            industria = Industry(id=uuid.uuid4(), name="Industria", slug="industria")
            db.add(industria)
            await db.commit()
        while True:   # la base es compartida: puede haber puestos de otros tests sin clasificar
            stats = await rubros.clasificar_pendientes(db)
            await db.commit()
            if not (stats["clasificados"] + stats["sin_rubro"]):
                break
        exp = (await db.execute(select(Experience).where(
            Experience.candidate_id == w["cands"]["perfil"].id))).scalar_one()
        assert exp.industry_id == industria.id and exp.industry_from_title == exp.role_title

    res = await _buscar(client, w, q=f"Test{w['tag']}", industry_id=str(industria.id))
    assert set(res) == {"perfil"}

    # Cambia el título: se vuelve a clasificar.
    async with maker() as db:
        exp = await db.get(Experience, exp.id)
        exp.role_title = "Moza"
        await db.commit()
        await rubros.clasificar_pendientes(db)
        await db.commit()
        exp = await db.get(Experience, exp.id)
        assert exp.industry_id != industria.id
