"""Privacidad de las llamadas a terceros.

Una llamada con `tercero: true` en su documento (`llamadas`) es una llamada en la que habla otra
persona, no quien usa la bandeja. No guarda ni enseña lo dicho, lo decidido en texto, la nota de
quien usa la bandeja ni el audio, **aunque `[ext.llamada] guardar_audio` sea `true`**: queda cuándo
pasó, la acción, el motor y cuánto tardó. Este módulo es la única definición de «lo dicho» para la
traza del decisor de una instalación; la llamada en directo (`bandeja.llamada.live`) usa la misma
marca.
"""

from __future__ import annotations

from typing import Any

TERCERO = "tercero"  # `true` en el documento de la llamada
# Lo que se dijo, se pidió o se contestó en una fila de la traza o en un turno por tarjetas.
CAMPOS_DICHOS = ("texto", "args", "decir", "motivo", "hecho", "fallo", "resultado", "trozos")


def es_tercero(datos: Any) -> bool:
    """Llamada a un tercero: sin audio ni lo dicho."""
    return isinstance(datos, dict) and datos.get(TERCERO) is True


def sin_lo_dicho(fila: dict[str, Any]) -> dict[str, Any]:
    """La fila sin lo dicho: queda cuándo pasó, la acción, el motor, la ruta y cuánto tardó."""
    return {k: v for k, v in fila.items() if k not in CAMPOS_DICHOS}
