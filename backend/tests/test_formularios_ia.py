"""Calificador de formularios: validación de lo que vuelve de la IA (sin base ni red)."""
import uuid

from app.models.forms import JobFormQuestion
from app.services.ai.formularios import CalificacionOut, armar_prompt, revisar_preguntas, validar


def _q(kind="desarrollo", required=True, guide=None):
    return JobFormQuestion(id=uuid.uuid4(), kind=kind, text="Pregunta", required=required, guide=guide,
                           options=[], expected=[])


def test_cita_inventada_baja_a_no_cumple_y_el_puntaje_lo_hace_el_codigo():
    q1, q2, q3 = _q(), _q(), _q(kind="unica")
    prompt, ids = armar_prompt("#abc", "Técnico", [], [q1, q2, q3], {q1.id: "Reparé motores trifásicos.",
                                                                     q2.id: "Manejo Excel avanzado."})
    assert list(ids) == ["p1", "p2"] and "[p3]" not in prompt
    data = CalificacionOut.model_validate({"ref": "#abc", "items": [
        {"pregunta": "p1", "veredicto": "cumple", "cita": "reparé MOTORES trifásicos"},
        {"pregunta": "p2", "veredicto": "parcial", "cita": "Excel avanzado y SAP"},
        {"pregunta": "p9", "veredicto": "cumple", "cita": "nada"},
    ]})
    r = validar(data, "#abc", ids, {q1.id: "Reparé motores trifásicos.", q2.id: "Manejo Excel avanzado."}, [q1, q2, q3])
    assert r.veredictos[q1.id] == ("cumple", "reparé MOTORES trifásicos")
    assert r.veredictos[q2.id] == ("no_cumple", None)
    assert r.puntaje == 50


def test_referencia_cambiada_se_rechaza():
    import pytest
    q = _q()
    _, ids = armar_prompt("#abc", "T", [], [q], {q.id: "hola mundo"})
    with pytest.raises(ValueError):
        validar(CalificacionOut(ref="#zzz", items=[]), "#abc", ids, {q.id: "hola mundo"}, [q])


def test_obligatoria_vacia_cuenta_como_no_responde():
    q1, q2 = _q(), _q()
    _, ids = armar_prompt("#a", "T", [], [q1, q2], {q1.id: "Trabajé diez años en planta."})
    data = CalificacionOut.model_validate({"ref": "#a", "items": [
        {"pregunta": "p1", "veredicto": "cumple", "cita": "diez años en planta"}]})
    r = validar(data, "#a", ids, {q1.id: "Trabajé diez años en planta."}, [q1, q2])
    assert r.veredictos[q2.id] == ("no_responde", None) and r.puntaje == 50


def test_revisor_de_preguntas():
    avisos = revisar_preguntas(["¿Estás casado?", "¿Sos introvertido?", "¿Usaste AutoCAD?", "Hacé el test de colores"])
    assert [a["index"] for a in avisos] == [0, 1, 3]
