"""Ritmo de gasto hasta la renovación semanal: cuánto se puede gastar por hora sin pasar del techo.

Con `hasta` (p. ej. «thu 23:59», en la hora de `zona`) el techo se reparte hasta ese momento de la
semana de la suscripción y no hasta la renovación, para dejar los últimos días de reserva; pasado
ese momento, el ritmo vuelve a ir hasta la renovación. Con `minimo` el ritmo nunca baja de ese
valor por hora; el techo sigue mandando, así que gastar antes solo hace que se llegue antes a él.
Solo cuenta la ventana `seven_day`. Con un dato ausente, viejo o ya renovado no se supone 0 %:
el motivo queda escrito y no se lanza nada.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo
from typing import Any

from bandeja.uso import fecha

VENTANA = "seven_day"
SEMANA = timedelta(days=7)
DIAS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
FORMATO_HASTA = re.compile(r"(mon|tue|wed|thu|fri|sat|sun) ([01]\d|2[0-3]):([0-5]\d)")


@dataclass(frozen=True)
class Ritmo:
    """`motivo` distinto de None significa que no se lanza."""

    u: float | None
    resets_at: datetime | None
    horas: float
    techo: float
    por_hora: float
    motivo: str | None
    objetivo: datetime | None = None  # hasta cuándo se reparte el techo (None: la renovación)


def objetivo(resets: datetime, hasta: str, zona: tzinfo) -> datetime | None:
    """El primer `hasta` («thu 23:59», en `zona`) dentro de la semana que acaba en `resets`; None si
    esa semana no lo tiene (no pasa con semanas de 7 días)."""
    m = FORMATO_HASTA.fullmatch(hasta)
    if m is None:
        raise ValueError(f"hasta inválido: {hasta!r}")
    inicio = (resets - SEMANA).astimezone(zona)
    dia = inicio.date() + timedelta(days=(DIAS.index(m[1]) - inicio.weekday()) % 7)
    cand = datetime.combine(dia, time(int(m[2]), int(m[3])), tzinfo=zona)
    if cand < inicio:
        cand += SEMANA
    return cand if cand < resets else None


def calcular(
    dato: dict[str, Any],
    ahora: datetime,
    reserva: float = 0.10,
    max_edad: timedelta = timedelta(hours=2),
    hasta: str | None = None,
    minimo: float = 0.0,
    techo: float | None = None,
    *,
    zona: tzinfo,
) -> Ritmo:
    """Ritmo `(techo - u) / horas` hasta el objetivo de `hasta` si aún no ha pasado, y si no hasta
    `resetsAt`; `dato` es `uso.leer(store, ahora)`. `techo` (el que puso la persona en
    `config/concurrencia`) manda sobre `reserva`; sin él, el techo es `1 - reserva`."""
    techo = 1.0 - reserva if techo is None else techo

    def sin(motivo: str, u: float | None = None, resets: datetime | None = None) -> Ritmo:
        return Ritmo(u=u, resets_at=resets, horas=0.0, techo=techo, por_hora=0.0, motivo=motivo)

    w = (dato.get("windows") or {}).get(VENTANA)
    if not isinstance(w, dict):
        return sin("sin dato de uso")
    try:
        u = float(w["utilization"])
    except (KeyError, TypeError, ValueError):
        return sin("sin dato de uso")
    resets = fecha(w.get("resetsAt")) if w.get("resetsAt") else None
    if resets is None or resets <= ahora:  # renovación pasada: aún no hay dato de la semana nueva
        return sin("sin dato de uso")
    at = fecha(dato.get("at")) if dato.get("at") else None
    if at is None or ahora - at > max_edad:
        return sin("dato de uso viejo", u, resets)
    obj = objetivo(resets, hasta, zona) if hasta else None
    if obj is not None and obj <= ahora:
        obj = None  # ya pasó: lo que quede hasta el techo se reparte hasta la renovación
    horas = ((obj or resets) - ahora).total_seconds() / 3600
    if u >= techo:
        return Ritmo(
            u=u,
            resets_at=resets,
            horas=horas,
            techo=techo,
            por_hora=0.0,
            motivo="techo",
            objetivo=obj,
        )
    return Ritmo(
        u=u,
        resets_at=resets,
        horas=horas,
        techo=techo,
        por_hora=max((techo - u) / horas, minimo),
        motivo=None,
        objetivo=obj,
    )
