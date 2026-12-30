"""Los tokens asignados a cada proyecto: en qué orden sale en las listas (primero los que más
tienen) y cuáles no tienen ninguno, que están apagados y no ponen nada en el Feed.

Lo asignado es el % de la semana que enseña «En directo»: el límite del proyecto o, sin él, su parte
del reparto de las tareas automáticas. Una instalación con su propio reparto (`Directo.semana`) lo
guarda en `config/reparto` y no usa límites. Lo que empata queda en el orden en que venía.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping
from typing import Any

from bandeja import automaticas, circulo, cuotas, directo, proyectos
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


def sin_tokens(store: Store) -> Callable[[str], bool]:
    """¿Ese proyecto no tiene tokens asignados? Con límite semanal manda el límite (0 = ninguno).
    Sin él, cuenta el reparto que la persona eligió, haya los encendidos que haya: a 0 % o fuera de
    él no tiene nada. Un encendido tiene la parte que enseña «En directo» (`automaticas.partes`):
    uno recién encendido ya tiene la suya y el único encendido lo tiene todo. Sin reparto elegido,
    nadie queda apagado, y con lo guardado ilegible tampoco: mejor una carta de más que una
    pregunta que no llega."""
    try:
        limites = circulo.limites(store)
        activos = set(automaticas.leer(store).proyectos) - proyectos.quitados_del_tablero(store)
        suyo = cuotas.vigente(store)
        partes = {p: _numero(v) for p, v in suyo.items()}
        if suyo:
            partes |= automaticas.partes(store, activos)
    except (AttributeError, TypeError, ValueError):
        log.warning("apagados: lo asignado no se entiende; no se apaga ningún proyecto")
        return lambda _: False

    def apagado(pid: str) -> bool:
        if not pid:
            return False  # lo que no es de un proyecto no depende de ninguno
        if pid in limites:
            return _numero(limites[pid]) <= 0
        return bool(suyo) and partes.get(pid, 0) <= 0

    return apagado


def ordenar(filas: list[dict[str, Any]], de: Mapping[str, float]) -> list[dict[str, Any]]:
    """Las filas de «En directo», de más a menos asignado: su `limite` o, sin él, `de`."""

    def suyo(f: dict[str, Any]) -> float:
        return _numero(de.get(f["id"]) if f.get("limite") is None else f["limite"])

    return sorted(filas, key=lambda f: -suyo(f))
