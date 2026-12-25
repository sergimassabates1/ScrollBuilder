"""La carta «Reparto semanal» del Feed: una vez por semana, validar o cambiar qué parte de las
tareas automáticas toca a cada proyecto. Apagada de serie (Ajustes, «Tareas automáticas») y sin
gasto de suscripción: la monta el servidor con lo que ya hay.

Sale con la carta encendida, dos o más proyectos encendidos y el reparto de esta semana sin tocar.
Se contesta con `PUT /api/automaticas/reparto`, la misma ruta que Ajustes.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from bandeja import automaticas, cuotas
from bandeja.config import Config
from bandeja.extensiones import Extension
from bandeja.store import Store

CLAVE = "reparto_semanal"  # la de `/api/bandeja`


def tarjetas(store: Store, cfg: Config, scope: str | None, ahora: datetime) -> list[dict[str, Any]]:
    """La carta de esta semana, o nada. Es de todos los proyectos: no sale al mirar uno solo."""
    datos, _ = cuotas.leer(store)
    if scope or datos.get("cartaSemanal") is not True:
        return []
    semana = automaticas.semana_de(ahora)
    elegido = datos.get("vigente")
    if isinstance(elegido, dict) and elegido.get("semana") == semana:
        return []
    activos = {x for x in automaticas.leer(store).proyectos if x in cfg.scopes}
    estado = automaticas.estado_del_reparto(store, activos)
    if estado is None:
        return []
    pct = {s: estado["pct"][s] for s in cfg.scopes if s in estado["pct"]}  # el orden de siempre
    local = ahora.astimezone()
    lunes = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(local.weekday())
    return [
        {
            "key": f"rs:{semana}",
            "id": semana,
            "scope": "*",
            "since": lunes.isoformat(),
            "pct": pct,
            "nombres": {s: cfg.scopes[s].name for s in pct},
        }
    ]


def enganchar(fabrica: Any) -> Any:
    """Suma la carta a la extensión que da `fabrica` (el Mazo), sin pisar lo que ya traiga."""

    def con(cfg: Config) -> Extension:
        e: Extension = fabrica(cfg)
        previos = e.bandeja

        def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
            antes = previos(store, scope, ahora) if previos else {}
            return {**antes, CLAVE: tarjetas(store, cfg, scope, ahora)}

        return replace(e, bandeja=items)

    return con
