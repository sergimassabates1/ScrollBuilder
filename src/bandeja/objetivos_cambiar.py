"""Escribir un objetivo con su rastro.

Cada cambio deja una entrada en `log` y pasa por las reglas de quién decide qué:
- un objetivo de la persona (`decidedBy: yo`) solo cambia su progreso (`kpi.value`), sus fechas
  (`due`, `reviewAt`), su paso a `logrado` y lo que le falte (`experiment`, `parent`, `horizon: mes`
  explícito); lo demás, solo con `by == "yo"`;
- Claude crea objetivos de `destino` y `mes` como `propuesto`, y no los activa;
- todo el conjunto se valida (padres, dependencias, ciclos) antes de escribir.
"""

from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Any

from bandeja import i18n
from bandeja import objetivos_modelo as modelo
from bandeja.store import Doc, Store, VersionConflict

COLL = "goals"
PERSONA = "yo"
QUIEN = "la persona"  # cómo se la nombra en los rechazos


class NoPermitido(ValueError):
    """El cambio es de la persona: hay que preguntarle."""


def _iso(ahora: datetime) -> str:
    return ahora.strftime("%Y-%m-%dT%H:%M:%SZ")


def _resumen(antes: dict[str, Any] | None, despues: dict[str, Any]) -> str:
    if antes is None:
        horizonte, situacion = modelo.horizonte(despues), modelo.estado(despues)
        return i18n.t("creado ({0}, {1})").format(horizonte, situacion)
    partes = []
    # El estado y la fecha, primero: el recorte no puede llevárselos (los lee `objetivos_foto`)
    for k in sorted(set(antes) | set(despues), key=lambda k: (k not in ("status", "due"), k)):
        if k in ("log",) or antes.get(k) == despues.get(k):
            continue
        partes.append(f"{k}: {antes.get(k)!r} → {despues.get(k)!r}")
    return "; ".join(partes)[:400] or i18n.t("sin cambios")


def _solo_progreso(antes: dict[str, Any], despues: dict[str, Any], que: str, quien: str) -> None:
    """Sin la persona, de `que` solo cambian su progreso, sus fechas, el paso a `logrado` y lo que
    le falte (su `experiment`, su `parent` o el `horizon: mes` explícito)."""
    for k in set(antes) | set(despues):
        if k in modelo.LIBRES_EN_LOS_DE_LA_PERSONA or antes.get(k) == despues.get(k):
            continue
        if k in ("experiment", "parent") and not antes.get(k):
            continue  # completar lo que falta: su experimento o colgarlo de un destino
        if k == "horizon" and k not in antes and despues[k] == "mes":
            continue  # hacer explícito el valor por defecto
        if k == "status" and despues.get(k) == "logrado" and modelo.estado(antes) == "activo":
            continue
        if k == "kpi" and isinstance(antes.get(k), dict) and isinstance(despues.get(k), dict):
            sin_valor = {x: v for x, v in antes[k].items() if x != "value"}
            if sin_valor == {x: v for x, v in despues[k].items() if x != "value"}:
                continue
        raise NoPermitido(f"{k} de {que} solo lo cambia {quien}: pregúntale")


def _es_fecha(valor: Any) -> bool:
    try:
        return bool(str(date.fromisoformat(valor)) == valor)
    except (TypeError, ValueError):
        return False


def _largo(goal: dict[str, Any]) -> bool:
    return modelo.horizonte(goal) in ("destino", "mes")


def comprobar_permiso(
    antes: dict[str, Any] | None, despues: dict[str, Any], by: str, quien: str = QUIEN
) -> None:
    """Lanza `NoPermitido` si `by` no puede dejar así ese objetivo."""
    if by == PERSONA:
        return
    hz = modelo.horizonte(despues)
    if antes is None:
        if _largo(despues) and modelo.estado(despues) != "propuesto":
            raise NoPermitido(
                f"un objetivo de {hz} nuevo lo decide {quien}: créalo como propuesto y pregúntale"
            )
        if despues.get("decidedBy", by) == PERSONA:
            raise NoPermitido(f"solo {quien} crea objetivos con decidedBy yo")
        return
    if antes.get("due") != despues.get("due") and not _es_fecha(despues.get("due")):
        raise ValueError("due tiene que ser una fecha AAAA-MM-DD: sin ella no vence nunca")
    if modelo.de_la_persona(antes):
        _solo_progreso(antes, despues, f"un objetivo de {quien}", quien)
        return
    if despues.get("decidedBy") in (PERSONA, None):
        raise NoPermitido(f"solo {quien} se queda un objetivo (decidedBy yo o sin decidedBy)")
    if not (_largo(antes) or _largo(despues)):
        return  # semana y día: los decide el Chief of Staff
    if modelo.estado(antes) == "propuesto":
        # Su propia propuesta de mes o destino: la puede rehacer o retirar, no activarla.
        if modelo.estado(despues) not in ("propuesto", "abandonado"):
            raise NoPermitido(f"activar un objetivo de {hz} lo decide {quien}: pregúntale")
        return
    _solo_progreso(antes, despues, f"un objetivo de {modelo.horizonte(antes)} ya decidido", quien)


def comprobar_ajeno(antes: dict[str, Any], despues: dict[str, Any]) -> None:
    """Una sesión automática solo anota el avance de un objetivo que no propuso ella."""
    _solo_progreso(antes, despues, "un objetivo que no propuso esta sesión", QUIEN)


def cambiar(
    store: Store,
    goal_id: str,
    cambios: dict[str, Any],
    *,
    by: str,
    motivo: str,
    origen: str,
    ahora: datetime,
    if_version: int | None,
    origenes: Sequence[str] = modelo.ORIGENES,
    quien: str = QUIEN,
    antes_de_escribir: Callable[[dict[str, Any]], object] | None = None,
) -> Doc:
    """Aplica `cambios` (mezcla superficial; `None` borra el campo) al objetivo `goal_id`, o lo
    crea si no existe, con su entrada en `log`. `if_version` es obligatorio si ya existe."""
    if not motivo.strip():
        raise ValueError("cada cambio de un objetivo necesita un motivo")
    if not any(origen == o or (o.endswith(":") and origen.startswith(o)) for o in origenes):
        raise ValueError(f"origen {origen!r} no es uno de {', '.join(origenes)}")
    if "log" in cambios:
        raise ValueError("log no se escribe a mano: lo añade este comando")
    doc = store.get(COLL, goal_id)
    if doc is not None and if_version is None:
        raise ValueError(f"{goal_id} ya existe: hace falta --if-version")
    if doc is not None and if_version != doc["version"]:
        raise VersionConflict(COLL, goal_id, doc["version"])
    antes = dict(doc["data"]) if doc else None
    despues = dict(antes or {})
    for k, v in cambios.items():
        if v is None:
            despues.pop(k, None)
        else:
            despues[k] = v
    due = despues.get("due")
    if due is not None and due != (antes or {}).get("due") and not _es_fecha(due):
        raise ValueError(f"due {due!r} no es una fecha AAAA-MM-DD que exista")
    if antes is None:
        despues.setdefault("type", "goal")
        despues.setdefault("decidedBy", by)
        despues.setdefault("status", "activo" if by == PERSONA else "propuesto")
    comprobar_permiso(antes, despues, by, quien)
    todos = {d["id"]: d["data"] for d in store.list(COLL)}
    previos = set(modelo.validar(todos))
    todos[goal_id] = despues
    nuevos = [e for e in modelo.validar(todos) if e not in previos]  # los que ya había no frenan
    if nuevos:
        raise ValueError("; ".join(nuevos))
    entrada = {
        "at": _iso(ahora),
        "by": by,
        "cambio": _resumen(antes, despues),
        "motivo": motivo.strip(),
        "origen": origen,
    }
    despues["log"] = [*(despues.get("log") or []), entrada][-modelo.LOG_MAX :]
    # Desde cuándo está activo, aparte del historial (que se recorta): lo lee «Proyectos».
    if modelo.estado(despues) == "activo" and (antes is None or modelo.estado(antes) != "activo"):
        despues["activeAt"] = entrada["at"]
    if antes_de_escribir:
        antes_de_escribir(despues)
    return store.set(COLL, goal_id, despues, if_version if doc else None)
