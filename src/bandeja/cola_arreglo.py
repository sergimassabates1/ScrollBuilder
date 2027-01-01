"""De un cambio atascado en la cola, si alguien lo está arreglando: lo que dice «En directo».

- `arreglando`: una conversación de Claude trabaja en él ahora.
- `turno`: lo cogerán solas las tareas automáticas; `detalle`, qué espera.
- `tuyo`: su tarea tiene una pregunta abierta a la persona.
- `parado`: nadie lo arregla ni lo va a coger; `detalle`, por qué."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from bandeja import automaticas, directo, i18n
from bandeja.extensiones import Nucleo
from bandeja.tareas import es_ia, espera_al_usuario

_CERRADAS = ("done", "cancelled")


def _candidatas(
    x: Mapping[str, Any], pid: str, tareas: Mapping[str, dict[str, Any]]
) -> list[tuple[str, dict[str, Any]]]:
    """Las tareas abiertas que lo arreglarían: la suya y la de «Arreglar y publicar»."""
    suya = tareas.get(x["tarea"]) or {}
    clave = str(suya.get("arregla") or x["tarea"] or x["titulo"])
    return [
        (tid, t)
        for tid, t in tareas.items()
        if (tid == x["tarea"] or (t.get("arregla") == clave and t.get("scope") == pid))
        and directo.estado(t) not in _CERRADAS
    ]


def _parada(
    nucleo: Nucleo, tid: str, task: dict[str, Any], ahora: datetime, foto: Callable[[], Any]
) -> dict[str, str]:
    """Una tarea abierta sin nadie trabajando: ¿la cogerá Claude sola?"""
    store, cfg = nucleo.store, nucleo.cfg
    ficha: dict[str, Any]
    con_id = {**task, "id": tid}
    if espera_al_usuario(task):
        return {"arreglo": "tuyo", "detalle": i18n.t("Contesta su pregunta en el Feed"), "de": tid}
    if nucleo.registro is not None and nucleo.registro.lanza_tareas():
        # Las lanza una extensión con sus reglas: aquí solo se sabe lo que frena a cualquiera.
        if es_ia(task) and automaticas.la_cogera(store, con_id, ahora, foto()):
            return {"arreglo": "turno", "detalle": "", "de": tid}
        ficha = {}
    else:
        ficha = automaticas.ficha(store, cfg, tid, ahora, nucleo.registro, foto())
    motivo = str(ficha.get("motivo") or ficha.get("sinRevisar") or "")
    if (
        es_ia(task)
        and automaticas.la_cogera(store, con_id, ahora, foto())
        and automaticas.la_dejan(store, cfg, con_id, ahora, foto())
    ):
        return {"arreglo": "turno", "detalle": motivo or str(ficha.get("espera") or ""), "de": tid}
    if not motivo:
        motivo = (
            i18n.t("Su tarea se quedó a medias y nadie la retoma")
            if es_ia(task)
            else i18n.t("Su tarea es tuya: Claude no la coge")
        )
    return {"arreglo": "parado", "detalle": motivo[:1].upper() + motivo[1:], "de": tid}


def arreglo(
    nucleo: Nucleo,
    pid: str,
    x: Mapping[str, Any],
    tareas: Mapping[str, dict[str, Any]],
    vivos: list[tuple[dict[str, Any], dict[str, Any], str]],
    ahora: datetime,
    foto: Callable[[], Any],
) -> dict[str, str]:
    """`x`, un cambio de `Cola.vias` apartado; `vivos`, `directo.runs_vivos`; `foto`, la de
    `automaticas.foto_del_tablero`, que lee el tablero entero: una para todos los cambios."""
    candidatas = _candidatas(x, pid, tareas)
    ids = {tid for tid, _ in candidatas}
    for run, sesion, _rid in vivos:
        # El chat que lo pidió suele no llevar tarea; con otra distinta, está a otra cosa.
        suyo = sesion.get("task") in ids or (
            run.get("session") == x["autor"] and not (ids and sesion.get("task"))
        )
        if not suyo:
            continue
        de, sid = str(sesion.get("task") or ""), str(run.get("session") or "")
        if run.get("status") == "queued":
            espera = i18n.t("Está a punto de empezar")
            return {"arreglo": "turno", "detalle": espera, "de": de, "sesion": sid}
        desde = str(run.get("startedAt") or run.get("createdAt") or "")
        return {"arreglo": "arreglando", "detalle": "", "desde": desde, "de": de, "sesion": sid}
    salidas = [_parada(nucleo, tid, t, ahora, foto) for tid, t in candidatas]
    for nivel in ("tuyo", "turno", "parado"):  # si una sola la va a arreglar, no está parado
        for s in salidas:
            if s["arreglo"] == nivel:
                return s
    return {
        "arreglo": "parado",
        "detalle": i18n.t("No tiene ninguna tarea abierta"),
        "de": "",
    }
