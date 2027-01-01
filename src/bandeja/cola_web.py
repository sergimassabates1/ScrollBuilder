"""Lo que la persona hace con la cola desde «Ajustes, Por proyecto» (`web/cola-publicacion.js`).
Encenderla, pedir o no revisión y decir cómo se prueba solo se puede aquí, con su sesión.

- `GET  /api/vias`: la estación de «En directo» (`web/directo-vias.js`): lo que va a la vez, lo que
  espera a otra tarea y, de cada proyecto con la cola encendida, en qué estación está cada cambio.
- `GET  /api/tus-cambios`: la pantalla «Tus cambios» (`mazo_web/tus-cambios.js`).
- `GET  /api/cola/{id}`: ajustes y últimos cambios.
- `PUT  /api/cola/{id}` `{encendida?, revision?, avisos?, pruebas?}`.
- `POST /api/cola/{id}/reintentar`: vuelve a probar lo apartado.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import actualizacion as act
from bandeja import automaticas, cola, cola_arreglo, cola_lista, cola_servicio, directo, i18n
from bandeja.config import ruta_config
from bandeja.extensiones import ErrorHttp, Nucleo

PRUEBAS_MAX = 1000

log = logging.getLogger(__name__)


def _config() -> Path:
    """La del servicio; sin él, la de este proceso."""
    elegida = act.config_del_servicio() or os.environ.get("BANDEJA_CONFIG") or ruta_config()
    return Path(elegida).expanduser().resolve()


def _vista(c: cola.Cola, pid: str) -> dict[str, Any]:
    e = c.estado(pid)
    return {**e, "aviso": cola_lista.aviso_llano(e["aviso"])}


def _poner(c: cola.Cola, pid: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
    if not cuerpo or set(cuerpo) - {"encendida", "revision", "avisos", "pruebas"}:
        raise ValueError(i18n.t("faltan los cambios"))
    if len(str(cuerpo.get("pruebas") or "")) > PRUEBAS_MAX:
        raise ValueError(i18n.t("la orden de pruebas es demasiado larga"))
    encender = cuerpo.get("encendida")
    if encender is True:
        try:
            c._repo(pid)
        except cola.ErrorCola as exc:
            detalle = i18n.t(
                "La carpeta de este proyecto no guarda el historial de cambios, así que todavía no "
                "se puede publicar. Pídele a Claude que lo prepare."
            )
            raise ErrorHttp(409, {"error": "cola", "detalle": detalle}) from exc
        if motivo := cola_servicio.activar(pid, _config()):
            log.warning("no se enciende la cola de %s: %s", pid, motivo)
            detalle = (
                i18n.t(
                    "No se ha podido encender en este equipo: hace falta Linux, o Windows con WSL."
                )
                if cola_servicio.motivo_no_disponible()
                else i18n.t("No se ha podido encender en este equipo. Pídele a Claude que lo mire.")
            )
            raise ErrorHttp(409, {"error": "cola", "detalle": detalle})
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
    vivos = directo.runs_vivos(store)
    for run, sesion, _rid in vivos:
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

    ahora = datetime.now(UTC)

    @functools.cache
    def foto() -> Any:
        """Lee el tablero entero: una vez por petición, y solo si hay algo atascado con tarea."""
        return automaticas.foto_del_tablero(store, ahora, cfg)

    def cambio(pid: str, x: dict[str, Any]) -> dict[str, Any]:
        """Como lo lee la persona: el título de su tarea y, si está atascado, por qué y si alguien
        lo está arreglando."""
        tarea, sesion = tareas.get(x["tarea"]) or {}, str(x["autor"] or "")
        out = {
            **proyecto(pid),
            **{k: v for k, v in x.items() if k != "autor"},
            "titulo": str(tarea.get("title") or cola.titulo_llano(x["titulo"])),
            "llano": "",
            "sesion": sesion if sesion and store.get("sessions", sesion) else "",
        }
        if x["estacion"] == "apartado":
            quien = cola_arreglo.arreglo(nucleo, pid, x, tareas, vivos, ahora, foto)
            out["llano"] = cola_lista.motivo_llano(x)
            out["corto"] = cola_lista.motivo_corto(x)
            out["sesion"] = quien.pop("sesion", "") or out["sesion"]
            out["arreglo"] = quien
        return out

    cambios = [cambio(pid, x) for pid in encendidos for x in c.vias(pid)]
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
    async def tus_cambios(request: Request) -> Response:
        return await _hacer(lambda: cola_lista.lista(_cola()))

    @protegido(False)
    async def ver(request: Request) -> Response:
        return await _hacer(lambda: _vista(_cola(), request.path_params["id"]))

    @protegido(True)
    async def poner(request: Request) -> Response:
        pid, cuerpo = request.path_params["id"], await leer(request)

        def _fn() -> dict[str, Any]:
            c = _cola()
            _poner(c, pid, cuerpo)
            return _vista(c, pid)

        return await _hacer(_fn)

    @protegido(True)
    async def reintentar(request: Request) -> Response:
        pid = request.path_params["id"]

        def _fn() -> dict[str, Any]:
            c = _cola()
            c.reintentar(pid)
            return _vista(c, pid)

        return await _hacer(_fn)

    return [
        Route("/api/vias", estacion),
        Route("/api/tus-cambios", tus_cambios),
        Route("/api/cola/{id}", ver),
        Route("/api/cola/{id}", poner, methods=["PUT"]),
        Route("/api/cola/{id}/reintentar", reintentar, methods=["POST"]),
    ]
