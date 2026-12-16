"""«Buscá con IA» del admin (FORMULARIOS-Y-BUSCADOR-TALENCY-PLAN.md §3), contra Postgres con
pgvector (base descartable, `TEST_DATABASE_URL`). Gemini de mentira."""
from __future__ import annotations

import hashlib
import math
import os
import re
import uuid

import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL no definida (base descartable)")

from app.integrations.gemini_client import AIResult, AIUsage

if TEST_DB:
    import httpx
    from sqlalchemy import select
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.api.deps import get_current_user, get_db
    from app.api.v1 import admin_talent_search as api_mod
    from app.core.config import settings
    from app.models.ai import CandidateAiIndex, CandidateChunk, TalentSearchEval
    from app.models.candidate import CandidateCvSearch, CandidateProfile
    from app.models.core import User
    from app.models.legal import LegalAcceptance
    from app.models.settings import SiteSetting
    from app.services.ai import buscador_talency as svc
    from app.services.ai.opt_out import set_opt_out
    from app.services.ai.requirements import ReqList
    from app.services.ai.rerank import RerankOut

DIM = 768


def _vec(t: str) -> list[float]:
    v = [0.0] * DIM
    for w in re.findall(r"[a-záéíóúñ]{4,}", t.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class FakeAI:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    async def embed(self, texts, *, task):
        return [_vec(t) for t in texts]

    async def generate_json(self, *, system, prompt, model, feature, **kw):
        usage = AIUsage(model="gemini-3.5-flash-lite", input_tokens=900, output_tokens=100)
        self.calls.append((feature, prompt))
        if model is ReqList:
            return AIResult(data=ReqList.model_validate({"requisitos": [
                {"texto": "Reparación de placas electrónicas", "tipo": "excluyente", "categoria": "habilidad"},
                {"texto": "Edad entre 25 y 35 años", "tipo": "excluyente", "categoria": "otro"},
            ]}), usage=usage)
        ref = re.search(r"Referencia: (#\w+)", prompt).group(1)
        frags = dict(re.findall(r"\[(f\d+)\] (.+)", prompt))
        items = []
        for rid, texto in re.findall(r"- (r\d+) \(\w+\): (.+)", prompt):
            hit = next((fid for fid, t in frags.items() if "placas" in t.lower()), None)
            items.append({"id": rid, "cumple": "si" if hit else "sin_datos", "fragmento": hit or ""})
        return AIResult(data=RerankOut.model_validate({"ref": ref, "requisitos": items}), usage=usage)


@pytest.fixture
async def maker():
    engine = create_async_engine(TEST_DB)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def client(maker, monkeypatch):
    from app.main import app

    monkeypatch.setattr(settings, "MODULOS_NUEVOS_ACTIVOS", True)
    fake = FakeAI()
    monkeypatch.setattr(api_mod, "_provider", lambda: fake)

    async def _hay_plata(db):
        return True
    monkeypatch.setattr(svc, "budget_left", _hay_plata)

    async def _db():
        async with maker() as db:
            yield db

    class Sesion:
        user = None

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: Sesion.user
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            c.sesion, c.fake = Sesion, fake
            yield c
    finally:
        app.dependency_overrides.clear()


async def _switch(maker, on: bool):
    async with maker() as db:
        await db.execute(pg_insert(SiteSetting).values(id=uuid.uuid4(), key="buscador_ia_admin_activo", enabled=on)
                         .on_conflict_do_update(index_elements=["key"], set_={"enabled": on}))
        await db.commit()


async def _world(maker):
    tag = uuid.uuid4().hex[:6]
    async with maker() as db:
        admin = User(id=uuid.uuid4(), email=f"admin-{tag}@talency.com", role="admin", is_active=True)
        db.add(admin)
        gente = {}
        for key, texto, acepta in [
            ("tecnico", f"Reparación de placas electrónicas y soldadura {tag}", True),
            ("cajera", f"Atención al público en caja de supermercado {tag}", True),
            ("sin_aceptar", f"Reparación de placas electrónicas de televisores {tag}", False),
        ]:
            u = User(id=uuid.uuid4(), email=f"{key}-{tag}@mail.com", role="candidate", is_active=True)
            db.add(u)
            await db.flush()
            p = CandidateProfile(id=uuid.uuid4(), user_id=u.id, first_name=key.capitalize(), last_name=tag,
                                 phone="2915550000")
            db.add(p)
            if acepta:
                db.add(LegalAcceptance(user_id=u.id, document="privacidad", version="3.0"))
            await db.flush()
            db.add(CandidateAiIndex(candidate_id=p.id, ficha_hash=f"h-{key}", model=settings.GEMINI_EMBEDDING_MODEL,
                                    chunks=1, injection_flags=[]))
            db.add(CandidateChunk(id=uuid.uuid4(), candidate_id=p.id, kind="exp", ordinal=1, text=texto,
                                  embedding=_vec(texto), model=settings.GEMINI_EMBEDDING_MODEL))
            gente[key] = p
        await db.commit()
    return admin, gente, tag


async def test_ordena_la_base_y_solo_evalua_al_apretar(maker, client):
    admin, gente, tag = await _world(maker)
    await _switch(maker, True)
    client.sesion.user = admin
    r = await client.post("/api/v1/admin/ai/talent-search", json={"q": "técnico en reparación de placas electrónicas, mail x@y.com"})
    assert r.status_code == 200, r.text
    d = r.json()
    # El requisito de edad lo descarta el código; la frase va sin el mail.
    assert [q["texto"] for q in d["requirements"]] == ["Reparación de placas electrónicas"]
    assert "x@y.com" not in d["phrase"] and all("x@y.com" not in p for _, p in client.fake.calls)
    mios = [x for x in d["results"] if x["name"].endswith(tag)]
    assert [x["candidate_id"] for x in mios][-1] == str(gente["cajera"].id)          # la que no tiene nada que ver, al final
    tec = next(x for x in mios if x["candidate_id"] == str(gente["tecnico"].id))
    assert tec["email"] == f"tecnico-{tag}@mail.com" and tec["phone"] == "2915550000"
    # Quien no aceptó la 3.0 entra igual (regla del 16/12).
    assert str(gente["sin_aceptar"].id) in {x["candidate_id"] for x in d["results"]}
    assert all(x["evaluation"] is None for x in mios)
    assert sum(1 for f, _ in client.fake.calls if f == "evaluador") == 0     # buscar no evalúa

    ids = [str(gente["tecnico"].id), str(gente["cajera"].id), str(gente["sin_aceptar"].id)]
    r = await client.post(f"/api/v1/admin/ai/talent-search/{d['query_hash']}/evaluate", json={"candidate_ids": ids})
    assert r.status_code == 200, r.text
    ev = {x["candidate_id"]: x["evaluation"] for x in r.json()["results"]}
    assert ev[str(gente["tecnico"].id)]["status"] == "done" and ev[str(gente["tecnico"].id)]["score"] == 100
    llamadas = sum(1 for f, _ in client.fake.calls if f == "evaluador")
    assert llamadas == 3
    assert all(f"Tecnico" not in p for f, p in client.fake.calls if f == "evaluador")
    # Segunda vez: de la caché, no se paga.
    await client.post(f"/api/v1/admin/ai/talent-search/{d['query_hash']}/evaluate", json={"candidate_ids": ids})
    assert sum(1 for f, _ in client.fake.calls if f == "evaluador") == llamadas
    # Misma frase: no se vuelven a pedir los requisitos.
    antes = sum(1 for f, _ in client.fake.calls if f == "requisitos")
    await client.post("/api/v1/admin/ai/talent-search", json={"q": "técnico en reparación de placas electrónicas, mail x@y.com"})
    assert sum(1 for f, _ in client.fake.calls if f == "requisitos") == antes

    # Oposición: se borra lo evaluado.
    async with maker() as db:
        p = await db.get(CandidateProfile, gente["tecnico"].id)
        await set_opt_out(db, p, True)
        await db.commit()
        assert not (await db.execute(select(TalentSearchEval).where(TalentSearchEval.candidate_id == p.id))).first()


async def test_busca_en_toda_la_base_por_texto(maker, client):
    """Pedido de Eugenia: quien se opuso a la IA o no está indexado aparece si lo dice su CV."""
    admin, gente, tag = await _world(maker)
    await _switch(maker, True)
    async with maker() as db:
        u = User(id=uuid.uuid4(), email=f"nuevo-{tag}@mail.com", role="candidate", is_active=True)
        db.add(u)
        await db.flush()
        p = CandidateProfile(id=uuid.uuid4(), user_id=u.id, first_name="Nuevo", last_name=tag, phone="2915550000",
                             cv_file_url="https://x/cv.pdf")
        db.add(p)
        await db.flush()
        db.add(CandidateCvSearch(candidate_id=p.id, source_hash="h", status="ok",
                                 text=f"Matricero zq{tag} con torno"))
        await set_opt_out(db, await db.get(CandidateProfile, gente["cajera"].id), True)
        await db.commit()
    client.sesion.user = admin
    d = (await client.post("/api/v1/admin/ai/talent-search", json={"q": f"matricero zq{tag}"})).json()
    assert d["text_matches"] == 1 and d["outside_ai"] >= 1
    primero = d["results"][0]
    assert primero["candidate_id"] == str(p.id)
    assert primero["in_text"] and primero["has_cv"] and primero["similarity"] is None
    d = (await client.post("/api/v1/admin/ai/talent-search", json={"q": f"matricero zq{tag}", "has_cv": True})).json()
    assert [x["candidate_id"] for x in d["results"]] == [str(p.id)]


async def test_apagado_o_sin_admin(maker, client):
    admin, gente, _ = await _world(maker)
    await _switch(maker, False)
    client.sesion.user = admin
    assert (await client.post("/api/v1/admin/ai/talent-search", json={"q": "contador"})).status_code == 409
    await _switch(maker, True)
    async with maker() as db:
        u = await db.get(User, gente["cajera"].user_id)
    client.sesion.user = u
    assert (await client.post("/api/v1/admin/ai/talent-search", json={"q": "contador"})).status_code == 403


async def test_talency_vota_en_la_app(maker, client):
    admin, gente, tag = await _world(maker)
    await _switch(maker, True)
    client.sesion.user = admin
    d = (await client.post("/api/v1/admin/ai/talent-search", json={"q": f"placas {tag}"})).json()
    cid = str(gente["tecnico"].id)
    voto = {"query_hash": d["query_hash"], "candidate_id": cid, "vote": -1, "reason": "experiencia", "position": 1}
    r = await client.put("/api/v1/admin/ai/votes", json=voto)
    assert r.status_code == 200, r.text
    assert r.json() == [{"candidate_id": cid, "vote": -1, "reason": "experiencia"}]
    r = await client.put("/api/v1/admin/ai/votes", json={**voto, "vote": 1})   # cambia, no duplica
    assert r.json() == [{"candidate_id": cid, "vote": 1, "reason": None}]
    assert (await client.get("/api/v1/admin/ai/votes/summary")).json()["up"] >= 1
    async with maker() as db:                                                  # oposición: se borra
        await set_opt_out(db, await db.get(CandidateProfile, gente["tecnico"].id), True)
        await db.commit()
    assert (await client.get(f"/api/v1/admin/ai/votes?query_hash={d['query_hash']}")).json() == []
    assert (await client.put("/api/v1/admin/ai/votes", json=voto)).status_code == 409
    async with maker() as db:
        u = await db.get(User, gente["cajera"].user_id)
    client.sesion.user = u
    assert (await client.put("/api/v1/admin/ai/votes", json=voto)).status_code == 403
