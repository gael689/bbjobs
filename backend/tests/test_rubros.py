"""Reglas de rubro por puesto (services/rubros.py): puras, sin base."""
import pytest

from app.services.rubros import clasificar


@pytest.mark.parametrize("titulo,rubro", [
    ("Técnico Electrónico", "industria"),
    ("Contadora", "administracion"),
    ("Auxiliar contable", "administracion"),
    ("Maestro mayor de obra", "construccion"),
    ("Maestra de grado", "educacion"),
    ("Community manager / redes sociales", "marketing"),
    ("Administrador de redes", "tecnologia"),
    ("Moza", "gastronomia"),
    ("Ayudante de cocina", "gastronomia"),
    ("Chofer de reparto", "logistica"),
    ("Enfermera", "salud"),
    ("Vendedora de salón", "comercio"),
    ("Analista de RRHH", "recursos-humanos"),
    ("Desarrollador full stack", "tecnologia"),
    ("Soldador", "industria"),
])
def test_clasifica_puestos_comunes(titulo, rubro):
    assert clasificar(titulo) == rubro


@pytest.mark.parametrize("titulo", ["", None, "Pasante", "Emprendedor"])
def test_lo_que_no_ubica_queda_sin_rubro(titulo):
    assert clasificar(titulo) is None


def test_raiz_al_principio_de_palabra():
    # "planta" no tiene que salir de "suplantar"; "redes" sí de "Redes".
    assert clasificar("Suplantador") is None
