"""Lo que la persona hace con la cola desde «Ajustes, Por proyecto» (`web/cola-publicacion.js`).
Encenderla, pedir o no revisión y decir cómo se prueba solo se puede aquí, con su sesión.

- `GET  /api/vias`: la estación de «En directo» (`web/directo-vias.js`): lo que va a la vez, lo que
  espera a otra tarea y, de cada proyecto con la cola encendida, en qué estación está cada cambio.
- `GET  /api/cola/{id}`: ajustes y últimos cambios.
- `PUT  /api/cola/{id}` `{encendida?, revision?, avisos?, pruebas?}`.
- `POST /api/cola/{id}/reintentar`: vuelve a probar lo apartado.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import actualizacion as act
from bandeja import cola, cola_servicio, directo, i18n
from bandeja.config import ruta_config
from bandeja.extensiones import ErrorHttp, Nucleo

PRUEBAS_MAX = 1000


def _config() -> Path:
    """La del servicio; sin él, la de este proceso."""
    elegida = act.config_del_servicio() or os.environ.get("BANDEJA_CONFIG") or ruta_config()
    return Path(elegida).expanduser().resolve()


def _poner(c: cola.Cola, pid: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
    if not cuerpo or set(cuerpo) - {"encendida", "revision", "avisos", "pruebas"}:
        raise ValueError(i18n.t("faltan los cambios"))
    if len(str(cuerpo.get("pruebas") or "")) > PRUEBAS_MAX:
        raise ValueError(i18n.t("la orden de pruebas es demasiado larga"))
    encender = cuerpo.get("encendida")
    if encender is True:
        c._repo(pid)
        if motivo := cola_servicio.activar(pid, _config()):
            raise ErrorHttp(409, {"error": "cola", "detalle": motivo})
    ajustes = c.poner(pid, **cuerpo)
    if encender is False:
        cola_servicio.desactivar(pid)
    return ajustes


def vias(nucleo: Nucleo) -> dict[str, Any]:
    cfg, store = nucleo.cfg, nucleo.store
    c = cola.Cola(cfg, store)
    proyectos = {d["id"]: d["data"] for d in store.list("scopes")}

    def proyecto(pid: str) -> dict[str, str]:
        d = proyectos.get(pid) or {}
        ambito = cfg.scopes.get(pid)
        nombre = d.get("name") or (ambito.name if ambito else "") or pid
        return {"s": pid, "proyecto": str(nombre), "color": str(d.get("color") or "")}

    paralelo = []
    for run, sesion, _rid in directo.runs_vivos(store):
        tid = str(sesion.get("task") or "")
        tarea = store.get("tasks", tid) if tid else None
        titulo = (tarea["data"].get("title") if tarea else None) or sesion.get("title") or tid
        fila = {**proyecto(str(sesion.get("scope") or "")), "titulo": str(titulo or "")}
        paralelo.append({**fila, "desde": run.get("startedAt") or run.get("createdAt")})

    tareas = {d["id"]: d["data"] for d in store.list("tasks")}
    abiertas = {i for i, t in tareas.items() if directo.estado(t) not in ("done", "cancelled")}
    serie = [
        {
            **proyecto(str(t.get("scope") or "")),
            "titulo": str(t.get("title") or i),
            "desde": t.get("createdAt"),
        }
        for i, t in tareas.items()
        if t.get("blockedBy")
        and not t.get("later")
        and directo.espera_a_otra(t, i, abiertas, tareas)
    ]

    encendidos = c.encendidos()
    cambios = [{**proyecto(pid), **x} for pid in encendidos for x in c.vias(pid)]
    return {"paralelo": paralelo, "serie": serie, "cola": bool(encendidos), "cambios": cambios}


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json
    protegido, leer = nucleo.protegido, nucleo.leer_json

    def _cola() -> cola.Cola:
        return cola.Cola(nucleo.cfg, nucleo.store)

    async def _hacer(fn: Any, *args: Any) -> Response:
        try:
            return JSONResponse(await asyncio.to_thread(fn, *args))
        except cola.ErrorCola as exc:
            raise ErrorHttp(409, {"error": "cola", "detalle": str(exc)}) from exc

    @protegido(False)
    async def estacion(request: Request) -> Response:
        return await _hacer(vias, nucleo)

    @protegido(False)
    async def ver(request: Request) -> Response:
        return await _hacer(lambda: _cola().estado(request.path_params["id"]))

    @protegido(True)
    async def poner(request: Request) -> Response:
        pid, cuerpo = request.path_params["id"], await leer(request)

        def _fn() -> dict[str, Any]:
            c = _cola()
            _poner(c, pid, cuerpo)
            return c.estado(pid)

        return await _hacer(_fn)

    @protegido(True)
    async def reintentar(request: Request) -> Response:
        pid = request.path_params["id"]

        def _fn() -> dict[str, Any]:
            c = _cola()
            c.reintentar(pid)
            return c.estado(pid)

        return await _hacer(_fn)

    return [
        Route("/api/vias", estacion),
        Route("/api/cola/{id}", ver),
        Route("/api/cola/{id}", poner, methods=["PUT"]),
        Route("/api/cola/{id}/reintentar", reintentar, methods=["POST"]),
    ]
