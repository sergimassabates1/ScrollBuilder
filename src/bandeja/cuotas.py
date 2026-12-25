"""Cuotas: qué parte de las tareas automáticas toca a cada proyecto.

El porcentaje es una preferencia, no un tope: lo que un proyecto no puede gastar (no tiene nada
listo) pasa a los demás en proporción a su parte. A 0 % no se arranca nada suyo.

Se guarda en `config/reparto`: `vigente` (lo que eligió la persona), `historial` (los anteriores) y,
si otra pieza propone cambios, `propuesta`. Solo se escribe por rutas protegidas de la API.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bandeja import i18n, pesos
from bandeja.store import Doc, Store, VersionConflict

COLL = "config"
ID = "reparto"
TOLERANCIA_SUMA = 0.001
EMPATE = 0.02  # diferencia de déficit por debajo de la cual dos proyectos empatan


# --- lo gastado -----------------------------------------------------------------------------------


@dataclass
class Gasto:
    tokens: float = 0
    arrancadas: int = 0
    cerradas: int = 0


def _num(valor: Any) -> float:
    return float(valor) if isinstance(valor, int | float) and not isinstance(valor, bool) else 0.0


def ponderados(tokens: dict[str, dict[str, int]]) -> float:
    """Σ peso del modelo · (input + output + cacheWrite + peso de la caché · cacheRead), con la
    escala única de `bandeja.pesos`."""
    total = 0.0
    for modelo, t in tokens.items():
        if not isinstance(t, dict):
            continue
        total += pesos.ponderar(
            str(modelo),
            input=_num(t.get("input")),
            output=_num(t.get("output")),
            cache_write=_num(t.get("cacheWrite")),
            cache_read=_num(t.get("cacheRead")),
        )
    return total


def tokens_de_run(run: Mapping[str, Any]) -> float:
    # `tokensSinResultado`: lo visto en un run que acabó sin `result` (tiempo, sin actividad,
    # reinicio). Gastó cuota igual.
    t = run.get("tokens") or run.get("tokensSinResultado")
    return ponderados(t) if isinstance(t, dict) else 0.0


def sumar(runs: Iterable[tuple[str, str | None, float]]) -> dict[str, Gasto]:
    """De cada run `(proyecto, tarea o None, tokens ponderados)`, lo gastado por proyecto: sus
    tokens y las tareas distintas con algún run."""
    out: dict[str, Gasto] = {}
    tareas: dict[str, set[str]] = {}
    for scope, tarea, tokens in runs:
        out.setdefault(scope, Gasto()).tokens += tokens
        if tarea:
            tareas.setdefault(scope, set()).add(tarea)
    for scope, ids in tareas.items():
        out[scope].arrancadas = len(ids)
    return out


# --- a quién le toca ------------------------------------------------------------------------------


def iguales(scopes: Collection[str]) -> dict[str, float]:
    return {scope: 1.0 / len(scopes) for scope in scopes} if scopes else {}


def efectivas(elegido: Mapping[str, Any], activos: Collection[str]) -> dict[str, float]:
    """La parte de cada proyecto encendido. Con uno solo no hay reparto: es todo suyo. Sin nada
    elegido, a partes iguales. El que no estaba cuando se eligió se lleva una parte igual (1/n) y
    los demás encogen en proporción. Los apagados no cuentan. Un 0 % elegido se respeta siempre:
    si todos los encendidos están a 0 %, todos quedan en 0; en otro caso suman 1."""
    if len(activos) < 2:
        return iguales(activos)
    suyas = {
        s: float(v)
        for s, v in elegido.items()
        if s in activos and _num(v) >= 0 and math.isfinite(_num(v)) and isinstance(v, int | float)
    }
    nuevos = [s for s in activos if s not in suyas]
    total = sum(suyas.values())
    if not suyas:
        return iguales(activos)
    if total <= 0 and not nuevos:
        return dict.fromkeys(suyas, 0.0)
    n = len(suyas) + len(nuevos)
    resto = 1.0 - len(nuevos) / n
    out = {s: v / total * resto if total > 0 else 0.0 for s, v in suyas.items()}
    out.update({s: 1.0 / n if total > 0 else 1.0 / len(nuevos) for s in nuevos})
    return out


def elegir(
    pct: dict[str, float],
    gasto: dict[str, Gasto],
    lanzables: set[str],
    desempate: Callable[[str], Any] | None = None,
) -> str | None:
    """Proyecto al que toca lanzar: el más retrasado respecto a su % de tokens.

    Solo entran los lanzables con % > 0; el % de los demás se reparte entre ellos en proporción.
    Gana el mayor déficit (% efectivo menos cuota de tokens). Si dos van a la par (±0.02) decide
    el déficit en tareas arrancadas, luego `desempate` (menor primero) y, al final, el orden
    alfabético.
    """
    candidatas = sorted(s for s in lanzables if pct.get(s, 0) > 0)
    if not candidatas:
        return None
    total_pct = sum(pct[s] for s in candidatas)
    gastos = {s: gasto.get(s, Gasto()) for s in candidatas}
    total_tokens = sum(g.tokens for g in gastos.values())
    total_arrancadas = sum(g.arrancadas for g in gastos.values())

    def cuota(parte: float, total: float) -> float:
        return parte / total if total else 0.0

    efectivo = {s: pct[s] / total_pct for s in candidatas}
    deficit = {s: efectivo[s] - cuota(gastos[s].tokens, total_tokens) for s in candidatas}
    mejor = max(deficit.values())
    empatadas = [s for s in candidatas if mejor - deficit[s] <= EMPATE]
    tareas = {
        s: round(efectivo[s] - cuota(gastos[s].arrancadas, total_arrancadas), 9) for s in empatadas
    }
    return min(empatadas, key=lambda s: (-tareas[s], desempate(s) if desempate else s, s))


# --- lo guardado ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Textos:
    """Los avisos de `comprobar` que nombran lo repartido, para quien lo llame de otra forma."""

    no_es_objeto: str = ""
    no_es_texto: str = ""
    desconocido: str = ""


def comprobar(
    pct: dict[str, float], conocidos: Collection[str], textos: Textos | None = None
) -> None:
    """ValueError si el reparto está mal formado, es negativo, no suma 1 o nombra algo que no
    está en `conocidos`."""
    t = textos or Textos(
        i18n.t("el reparto tiene que ser un objeto proyecto → %, no {0}"),
        i18n.t("el proyecto {0} no es un texto"),
        i18n.t("proyecto desconocido: {0}"),
    )
    if not isinstance(pct, dict):
        raise ValueError(t.no_es_objeto.format(type(pct).__name__))
    for scope, valor in pct.items():
        if not isinstance(scope, str):
            raise ValueError(t.no_es_texto.format(repr(scope)))
        if isinstance(valor, bool) or not isinstance(valor, int | float):
            raise ValueError(i18n.t("el % de {0} no es un número: {1}").format(scope, repr(valor)))
        if not math.isfinite(valor):
            raise ValueError(
                i18n.t("el % de {0} no es un número finito: {1}").format(scope, repr(valor))
            )
    if not pct:
        raise ValueError(i18n.t("el reparto está vacío"))
    for scope, valor in pct.items():
        if valor < 0:
            raise ValueError(i18n.t("el % de {0} es negativo: {1}").format(scope, valor))
    suma = sum(pct.values())
    if abs(suma - 1.0) > TOLERANCIA_SUMA:
        raise ValueError(i18n.t("los % suman {0}, tienen que sumar 1").format(f"{suma:.3f}"))
    for scope in pct:
        if scope not in conocidos:
            raise ValueError(t.desconocido.format(scope))


def leer(store: Store) -> tuple[dict[str, Any], int | None]:
    doc = store.get(COLL, ID)
    data = dict(doc["data"]) if doc else {}
    data.setdefault("vigente", None)
    data.setdefault("propuesta", None)
    data.setdefault("historial", [])
    return data, doc["version"] if doc else None


def historial(data: Mapping[str, Any]) -> list[Any]:
    """Los repartos anteriores; si lo guardado no es una lista, se empieza de nuevo."""
    previos = data.get("historial")
    return previos if isinstance(previos, list) else []


def escribir(store: Store, cambiar: Callable[[dict[str, Any]], None]) -> Doc:
    """Lee, aplica `cambiar(data)` y escribe con la versión leída; reintenta una vez en carrera."""
    for intento in (1, 2):
        data, version = leer(store)
        cambiar(data)
        try:
            return store.set(COLL, ID, data, version)
        except VersionConflict:
            if intento == 2:
                raise
    raise AssertionError("inalcanzable")


def vigente(store: Store) -> dict[str, float]:
    """El % que eligió la persona; `{}` si no ha elegido. Con lo guardado ilegible lanza (quien
    llama decide qué hace sin ello)."""
    doc = store.get(COLL, ID)
    elegido = (doc["data"].get("vigente") if doc else None) or {}
    return dict(elegido["pct"]) if elegido.get("pct") else {}


def fijar(
    store: Store,
    pct: dict[str, float],
    *,
    ahora: datetime,
    conocidos: Collection[str],
    prioridades: str | None = None,
    semana: str | None = None,
    textos: Textos | None = None,
) -> Doc:
    """Fija el reparto `vigente` a mano, sin propuesta previa.

    Valida el reparto, manda el `vigente` anterior al historial, retira cualquier propuesta
    pendiente (ya no toca) y conserva las prioridades del vigente si no se pasan otras. Solo la
    llaman las rutas protegidas de la API.
    """
    comprobar(pct, conocidos, textos)

    def cambiar(data: dict[str, Any]) -> None:
        previo = data.get("vigente")
        texto = (
            str(previo.get("prioridades") or "")
            if prioridades is None and isinstance(previo, dict)
            else (prioridades or "")
        )
        if isinstance(previo, dict) and previo:
            data["historial"] = [*historial(data), previo]
        data["vigente"] = {
            "pct": dict(pct),
            "semana": semana,
            "prioridades": texto,
            "validadoPor": "yo",
            "validadoAt": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        data["propuesta"] = None

    return escribir(store, cambiar)
