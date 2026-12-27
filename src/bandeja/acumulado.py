"""Lo propio de cada run a partir del total acumulado de su conversación.

Con `--resume`, el `result` de `claude` suma también lo anterior. Casi siempre recupera el total del
último turno, pero si aquel proceso no llegó a guardarlo, el de uno anterior: se resta el mayor de
los totales anteriores que quepa entero en este.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from bandeja import i18n
from bandeja.store import Store, VersionConflict

Tokens = dict[str, dict[str, int]]

COPIA = "tokens-antes-acumulado.json"
HECHO = "tokens-recalculados-acumulado"


def restar(total: Tokens, base: Tokens) -> Tokens:
    """Tokens de un run que comparte proceso: el `result` suma todo lo del proceso."""
    out: Tokens = {}
    for modelo, t in total.items():
        previo = base.get(modelo, {})
        resto = {k: max(0, v - previo.get(k, 0)) for k, v in t.items()}
        if any(resto.values()):
            out[modelo] = resto
    return out


def sumar(a: Tokens, b: Tokens) -> Tokens:
    out = {modelo: dict(t) for modelo, t in a.items()}
    for modelo, t in b.items():
        previo = out.get(modelo, {})
        out[modelo] = {k: previo.get(k, 0) + v for k, v in t.items()}
    return out


def _cuantos(tokens: Tokens) -> int:
    return sum(sum(t.values()) for t in tokens.values())


def contiene(total: Tokens, otro: Tokens) -> bool:
    return all(total.get(m, {}).get(k, 0) >= v for m, t in otro.items() for k, v in t.items())


def restaurado(total: Tokens, previos: list[Tokens]) -> Tokens | None:
    """Lo que `claude` recuperó al retomar (`previos`: del más antiguo al último), o `None` si no
    recuperó nada. El margen cubre que el último salga estimado tras un turno cortado."""
    if not previos:
        return None
    if contiene(total, previos[-1]):
        return previos[-1]
    # Uno igual al total no vale: todo run gasta algo, sería de casualidad.
    dentro = [p for p in previos if p and _cuantos(p) < _cuantos(total) and contiene(total, p)]
    if dentro:
        return max(dentro, key=_cuantos)
    return previos[-1] if _cuantos(total) >= 0.9 * _cuantos(previos[-1]) else None


def recalcular(runs: list[dict[str, Any]]) -> dict[str, tuple[Tokens, Tokens]]:
    """Runs (documentos) de una conversación → {id: (lo propio, acumulado)} de los que cambian."""
    cambios: dict[str, tuple[Tokens, Tokens]] = {}
    previos: list[Tokens] = []
    for doc in sorted(runs, key=lambda d: str(d["data"]["endedAt"])):
        r = doc["data"]
        tokens, acumulado = r.get("tokens"), r.get("tokensAcumulados")
        if not tokens or r.get("tokensParciales"):  # sin `result`: ya es solo lo visto
            visto = tokens or r.get("tokensSinResultado")
            if acumulado is not None:
                previos.append(acumulado)
            elif visto and previos:
                previos.append(sumar(previos[-1], visto))
            continue
        total = acumulado or sumar(r.get("tokensBase") or {}, tokens)
        antes = restaurado(total, previos)
        if antes is not None:
            propios = restar(total, antes)
            # Lo que ya guardó el núcleo arreglado solo baja, nunca sube.
            if propios != tokens and (acumulado is None or _cuantos(propios) < _cuantos(tokens)):
                cambios[doc["id"]] = (propios, total)
        previos.append(total)
    return cambios


def por_conversacion(runs: Sequence[Any]) -> dict[str, list[Any]]:
    """Los runs acabados de Claude de cada conversación."""
    out: dict[str, list[Any]] = {}
    for doc in runs:
        r = doc["data"]
        if r.get("session") and r.get("endedAt") and r.get("motor") not in ("codex", "opencode"):
            out.setdefault(str(r["session"]), []).append(doc)
    return out


def migrar(store: Store, carpeta: Path) -> int:
    """Una vez, al arrancar: los runs guardados con los turnos anteriores pasan a tener solo lo
    suyo. El valor de antes queda en `tokensOriginal` y, todos juntos, en `COPIA`."""
    if (carpeta / HECHO).exists():
        return 0
    runs = store.list("runs", sin=("steps",))
    docs = {d["id"]: d for d in runs}
    cambios: dict[str, tuple[Tokens, Tokens]] = {}
    for sesion, suyos in por_conversacion(runs).items():
        try:
            cambios.update(recalcular(suyos))
        except Exception:  # un run mal formado deja su conversación como estaba, no las demás
            logging.getLogger("bandeja").exception("tokens sin recalcular en %s", sesion)
    carpeta.mkdir(parents=True, exist_ok=True)
    if cambios and not (carpeta / COPIA).exists():  # nunca se pisa la primera copia
        antes = {k: docs[k]["data"]["tokens"] for k in cambios}
        temporal = carpeta / f"{COPIA}.tmp"
        temporal.write_text(json.dumps(antes), encoding="utf-8")
        temporal.replace(carpeta / COPIA)
    hechos = 0
    for rid, (propios, total) in cambios.items():
        nuevo = {
            "tokens": propios,
            "tokensOriginal": docs[rid]["data"]["tokens"],
            "tokensAcumulados": total,
        }
        try:
            store.update("runs", rid, nuevo, docs[rid]["version"])
            hechos += 1
        except VersionConflict:  # alguien lo acaba de tocar: se queda como estaba
            logging.getLogger("bandeja").warning(i18n.t("tokens sin recalcular en el run %s"), rid)
    (carpeta / HECHO).write_text(f"{hechos}\n", encoding="utf-8")
    return hechos
