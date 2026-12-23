"""El motor de una llamada: quien pone la voz (Gemini Live, Qwen Omni, el falso de las pruebas).

Cada motor es un `Proveedor(capacidad="llamada", id=…)` de `Extension.proveedores`
su `crear(conf)` devuelve un `MotorLlamada`. El paquete no sabe de nubes: pide un
ticket (`emitir`), y si el motor hace de puente entre el navegador y la nube (`puente`), lo abre.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Protocol

CAPACIDAD = "llamada"
USO_CAMPOS = ("entrada_audio", "entrada_texto", "salida_audio", "salida_texto")


class Puente(Protocol):
    """Pasa mensajes, en el formato de Gemini Live, entre el WebSocket del navegador (Starlette) y
    la nube, hasta que uno cierre. Recibe el setup bloqueado y la clave de la persona (si hace
    falta una)."""

    async def __call__(self, navegador: Any, setup: Mapping[str, Any], clave: str) -> None: ...


class MotorLlamada(Protocol):
    """Lo que el paquete necesita de un motor de voz."""

    id: str
    modelo: str  # el que se anota en el registro de llamadas
    voz: str
    # None: el navegador habla directo con la nube con el token que da `emitir` (Gemini Live).
    puente: Puente | None

    def emitir(self, clave: str, setup: Mapping[str, Any], ahora: datetime) -> dict[str, Any]:
        """Lo que el navegador necesita para abrir la llamada: `{token, modelo, expira}` y, si el
        motor hace de puente, `ws` (la ruta WebSocket que lo abre). Corre en un hilo."""
        ...

    def precios(self) -> Mapping[str, float]:
        """Dólares por millón de tokens de cada campo de `USO_CAMPOS`."""
        ...

    def coste_usd(self, uso: Mapping[str, int]) -> float:
        """El coste estimado en dólares de unos tokens de uso."""
        ...


def coste_con(precios: Mapping[str, float], uso: Mapping[str, int]) -> float:
    """Dólares de un uso (tokens por campo) con una tabla de precios por millón de tokens."""
    return sum(int(uso.get(campo) or 0) * precio for campo, precio in precios.items()) / 1_000_000
