"""En qué orden salen los proyectos en las listas: primero los que más tokens tienen asignados.

Lo asignado es el % de la semana que enseña «En directo»: el límite del proyecto o, sin él, su parte
del reparto de las tareas automáticas. Una instalación con su propio reparto (`Directo.semana`) lo
guarda en `config/reparto` y no usa límites. Lo que empata queda en el orden en que venía.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from typing import Any

from bandeja import automaticas, circulo, cuotas, directo
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

log = logging.getLogger(__name__)


def _numero(valor: Any) -> float:
    es = isinstance(valor, int | float) and not isinstance(valor, bool) and math.isfinite(valor)
    return float(valor) if es else 0.0


def asignado(store: Store, cfg: Config, registro: Registro | None) -> dict[str, float]:
    """El % asignado a cada proyecto; el que no sale no tiene nada. Con lo guardado ilegible, `{}`:
    un orden no puede tumbar la lista de proyectos."""
    try:
        if registro is not None and registro.directo().semana is not None:
            # Sin nada elegido, a partes iguales entre los que están en foco.
            propias = cuotas.vigente(store) or cuotas.iguales(directo.foco(store))
            return {pid: 100 * _numero(v) for pid, v in propias.items()}
        activos = {p for p in automaticas.leer(store).proyectos if p in cfg.scopes}
        partes = {pid: 100 * v for pid, v in automaticas.partes(store, activos).items()}
        return partes | {pid: _numero(x.get("pct")) for pid, x in circulo.en_pct(store).items()}
    except (AttributeError, TypeError, ValueError):
        log.warning("orden de los proyectos: lo asignado no se entiende; se deja el que había")
        return {}


def ordenar(filas: list[dict[str, Any]], de: Mapping[str, float]) -> list[dict[str, Any]]:
    """Las filas de «En directo», de más a menos asignado: su `limite` o, sin él, `de`."""

    def suyo(f: dict[str, Any]) -> float:
        return _numero(de.get(f["id"]) if f.get("limite") is None else f["limite"])

    return sorted(filas, key=lambda f: -suyo(f))
