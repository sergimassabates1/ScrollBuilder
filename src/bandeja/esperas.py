"""Preguntas con botones que esperan al usuario: qué conversación espera y desde
cuándo. La misma regla vale para la Bandeja y para quien la lea desde una extensión."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from bandeja.store import Store


@dataclass(frozen=True)
class Espera:
    """Una tarea esperando la respuesta del usuario: su conversación y desde cuándo."""

    session: str
    desde: str  # `preguntaPendiente.at`, ISO 8601


RunDe = Callable[[str], dict[str, Any] | None]  # id de run → sus datos, o None si no existe


# Mensajes que no escribe el usuario (seguir sola tras un corte): no contestan ni cierran nada
ORIGENES_SOLA = ("reanudar-auto", "reinicio", "al-renovar")


def no_cierra(run: Mapping[str, Any]) -> bool:
    """¿El mensaje de este run deja las preguntas como estaban? El que sigue solo, y el que ajusta
    una imagen con una «Acción en tu PC» sin hacer (`dejaPendientes`)."""
    return run.get("origen") in ORIGENES_SOLA or run.get("dejaPendientes") is True


PENDIENTES_MAX = 20  # tope de preguntas sin contestar por conversación


def ids_pendientes(pend: Any) -> list[str]:
    """Los `tool_use_id` de las preguntas que espera la conversación, de la más antigua
    a la más reciente: las anteriores del mismo run (`tambien`) y, la última, `tool`. Vacía si la
    sesión no espera ninguna. `tool` sigue siendo la que ven los lectores de siempre."""
    if not isinstance(pend, dict) or not pend.get("tool"):
        return []
    antes = pend.get("tambien")
    ids = [str(i) for i in antes if isinstance(i, str) and i] if isinstance(antes, list) else []
    tool = str(pend["tool"])
    return [*[i for i in ids if i != tool][-PENDIENTES_MAX:], tool]


def origen_de(pend: Any, tool: str) -> tuple[str, str]:
    """El run que hizo la pregunta `tool` y su hora. `run` y `at` de `preguntaPendiente` son los
    de `tool`; las que vienen de un run anterior los guardan en `deAntes`."""
    if not isinstance(pend, dict):
        return "", ""
    antes = pend.get("deAntes")
    suyo = antes.get(tool) if isinstance(antes, dict) else None
    d = suyo if isinstance(suyo, dict) else pend
    return str(d.get("run") or ""), str(d.get("at") or "")


def pendiente_de(ids: list[str], origenes: dict[str, tuple[str, str]]) -> dict[str, Any]:
    """`preguntaPendiente` de las preguntas `ids` (la última es `tool`), cada una con su run y
    su hora."""
    ids = ids[-(PENDIENTES_MAX + 1) :]
    tool = ids[-1]
    run, at = origenes[tool]
    antes = {
        i: {"run": origenes[i][0], "at": origenes[i][1]} for i in ids[:-1] if origenes[i][0] != run
    }
    return {
        "run": run,
        "tool": tool,
        **({"tambien": ids[:-1]} if ids[:-1] else {}),
        **({"deAntes": antes} if antes else {}),
        "at": at,
        **({"enTexto": True} if all(i.startswith("texto-") for i in ids) else {}),
    }


def pendiente_sin(pend: Any, contestadas: Iterable[str]) -> dict[str, Any] | None:
    """`preguntaPendiente` sin las preguntas `contestadas`: lo que sigue esperando la
    conversación, o None si no queda ninguna (o si no contestó ninguna de las que esperaba)."""
    ids = ids_pendientes(pend)
    quitar = set(contestadas)
    resto = [i for i in ids if i not in quitar]
    if not resto or len(resto) == len(ids):
        return None
    return pendiente_de(resto, {i: origen_de(pend, i) for i in resto})


def paso_de_pregunta(
    sesion: dict[str, Any], run: dict[str, Any] | None, tool: str | None = None
) -> dict[str, Any] | None:
    """El paso del run con la tarjeta de la pregunta pendiente de la sesión (`preguntaPendiente`),
    o None si ya no está. Lo que pinta la Bandeja. `tool` pide otra de las pendientes;
    sin él, la última."""
    pend = sesion.get("preguntaPendiente")
    if not isinstance(pend, dict) or not isinstance(run, dict):
        return None
    buscada = tool if tool is not None else pend.get("tool")
    pasos = run.get("steps") or []
    return next(
        (p for p in pasos if isinstance(p, dict) and p.get("id") == buscada and p.get("pregunta")),
        None,
    )


def pregunta_viva(sesion: dict[str, Any], run: dict[str, Any] | None) -> bool:
    """La conversación espera de verdad al usuario: tiene `preguntaPendiente`, no está oculta, su
    run existe y, si el run trae sus pasos, el de la pregunta sigue ahí. El volcado no lleva los
    pasos (son privados): ahí basta con que exista el run."""
    if not isinstance(sesion.get("preguntaPendiente"), dict) or sesion.get("hiddenAt"):
        return False
    if not isinstance(run, dict):
        return False
    return "steps" not in run or paso_de_pregunta(sesion, run) is not None


def esperando(sesiones: Iterable[tuple[str, dict[str, Any]]], run_de: RunDe) -> dict[str, Espera]:
    """Tareas cuya conversación acabó con una pregunta con botones sin contestar. Con varias, la
    de la pregunta más reciente."""
    out: dict[str, Espera] = {}
    for sid, s in sesiones:
        if not isinstance(s, dict):
            continue
        tarea, pend = s.get("task"), s.get("preguntaPendiente")
        if not isinstance(tarea, str) or not tarea or not isinstance(pend, dict):
            continue
        if pend.get("enTexto"):
            continue  # pregunta escrita en texto (va al mazo): no congela la tarea
        if not pregunta_viva(s, run_de(str(pend.get("run") or ""))):
            continue
        at = str(pend.get("at") or "")
        if tarea not in out or at > out[tarea].desde:
            out[tarea] = Espera(sid, at)
    return out


def _solo_lo_que_se_ve(run: dict[str, Any]) -> dict[str, Any]:
    """El run con solo los pasos que la Bandeja mira: las preguntas y lo que enseñó."""
    if "steps" not in run:
        return run
    pasos = [
        p
        for p in run["steps"] or []
        if isinstance(p, dict) and (p.get("pregunta") or p.get("visual") or p.get("visuales"))
    ]
    return {**run, "steps": pasos}


def run_de_bandeja(store: Store, rid: str) -> dict[str, Any] | None:
    """Los datos del run `rid` sin los pasos que no se ven en la Bandeja (un run pesa megas y casi
    todo son esos pasos), o None si no existe. De solo lectura: se comparte entre lecturas."""
    run: dict[str, Any] | None = (
        store.derivado("runs", rid, "bandeja", _solo_lo_que_se_ve) if rid else None
    )
    return run


def esperando_del_store(store: Store) -> dict[str, Espera]:
    def run_de(rid: str) -> dict[str, Any] | None:
        return run_de_bandeja(store, rid)

    return esperando(((d["id"], d["data"]) for d in store.list("sessions")), run_de)
