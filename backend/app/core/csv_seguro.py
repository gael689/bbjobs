"""Celdas de CSV seguras: Excel interpreta como fórmula lo que empieza con = + - @ (o tab/CR), y los
formularios abiertos los llena cualquiera."""
from __future__ import annotations

_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def celda_csv(valor) -> str:
    texto = "" if valor is None else str(valor)
    return "'" + texto if texto.startswith(_FORMULA) else texto
