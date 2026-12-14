"""Filtros nuevos del listado de candidatos (se postuló a algo parecido, CV reciente), exportación
a CSV e invitación a postularse (solo arma el mensaje). Contra Postgres descartable."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_cv_search_db import TEST_DB, _world, client, maker  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL no definida (base descartable)")

if TEST_DB:
    from sqlalchemy import select

    from app.models.candidate import CandidateProfile
    from app.models.core import User
    from app.models.job import JobPosting


async def _trabajos(maker, w):
    async with maker() as db:
        rubro_a = (await db.execute(select(JobPosting).where(JobPosting.industry_id == w["rubro_a"].id))).scalars().first()
        rubro_b = (await db.execute(select(JobPosting).where(JobPosting.industry_id == w["rubro_b"].id))).scalars().first()
    return rubro_a, rubro_b


async def _ids(client, w, **params):
    client.sesion.user = w["admin"]
    r = await client.get("/api/v1/admin/candidates", params={"page_size": 100, "q": w["tag"], **params})
    assert r.status_code == 200, r.text
    por_id = {str(c.id): k for k, c in w["cands"].items()}
    return {por_id[i["id"]] for i in r.json()["items"] if i["id"] in por_id}


async def test_similar_to_job_filtra_por_rubro_de_la_busqueda(maker, client):
    w = await _world(maker)
    ja, jb = await _trabajos(maker, w)
    assert await _ids(client, w, similar_to_job_id=str(ja.id)) == {"pdf"}
    assert await _ids(client, w, similar_to_job_id=str(jb.id)) == {"nada"}
    assert await _ids(client, w, similar_to_job_id=str(uuid.uuid4())) == set()


async def test_cv_actualizado_hace_menos_de_n_meses(maker, client):
    w = await _world(maker)
    ahora = datetime.now(timezone.utc)
    async with maker() as db:
        for key, dias in (("pdf", 10), ("perfil", 200), ("nada", None)):
            p = await db.get(CandidateProfile, w["cands"][key].id)
            p.cv_uploaded_at = ahora - timedelta(days=dias) if dias is not None else None
        await db.commit()
    assert await _ids(client, w, cv_updated_within_months=3) == {"pdf"}
    assert await _ids(client, w, cv_updated_within_months=12) == {"pdf", "perfil"}


async def test_export_csv_respeta_filtros_y_escapa_formulas(maker, client):
    w = await _world(maker)
    ja, _ = await _trabajos(maker, w)
    async with maker() as db:
        p = await db.get(CandidateProfile, w["cands"]["pdf"].id)
        p.first_name = "=HYPERLINK(1)"
        await db.commit()
    client.sesion.user = w["admin"]
    r = await client.get("/api/v1/admin/candidates/export", params={"similar_to_job_id": str(ja.id), "q": w["tag"]})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    filas = r.text.lstrip("﻿").splitlines()
    assert filas[0].startswith("Nombre,Mail,Teléfono,Zona")
    assert len(filas) == 2
    assert filas[1].startswith("'=HYPERLINK(1)")
    assert f"pdf-{w['tag']}@mail.com" in filas[1]
    assert "Nora" not in r.text


async def test_export_e_invite_son_solo_para_admin(maker, client):
    w = await _world(maker)
    ja, _ = await _trabajos(maker, w)
    client.sesion.user = w["users"]["pdf"]   # un candidato
    assert (await client.get("/api/v1/admin/candidates/export")).status_code == 403
    r = await client.post(f"/api/v1/admin/candidates/{w['cands']['pdf'].id}/invite", json={"job_id": str(ja.id)})
    assert r.status_code == 403


async def test_invite_arma_el_mensaje_y_solo_con_busquedas_publicadas(maker, client):
    w = await _world(maker)
    ja, jb = await _trabajos(maker, w)
    client.sesion.user = w["admin"]
    url = f"/api/v1/admin/candidates/{w['cands']['perfil'].id}/invite"
    r = await client.post(url, json={"job_id": str(ja.id)})
    assert r.status_code == 200, r.text
    d = r.json()
    assert "Paula" in d["message"] and d["job_url"] in d["message"]
    assert d["whatsapp_url"].startswith("https://wa.me/5492914000000?text=")
    assert d["mailto_url"].startswith(f"mailto:perfil-{w['tag']}@mail.com?subject=")
    async with maker() as db:
        j = await db.get(JobPosting, jb.id)
        j.status = "paused"
        await db.commit()
    assert (await client.post(url, json={"job_id": str(jb.id)})).status_code == 404
    assert (await client.post(f"/api/v1/admin/candidates/{uuid.uuid4()}/invite", json={"job_id": str(ja.id)})).status_code == 404
