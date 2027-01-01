"""Rutas de «En directo»: lo que corre y lo que espera a la persona (`bandeja.directo`).

- `GET /api/directo/runs`: los runs vivos con sus ayudantes, las tareas «sin proceso», las
  demás atascadas (`atascadas`, `bandeja.atascos`) y, en `lanzador.motivo`, por qué no arranca
  nada.
- `POST /api/directo/atascos/{id}` `{accion, if_version}`: el botón de una fila atascada.
- `POST /api/directo/atascos/{id}/deshacer` `{antes, if_version}`: deshace «Cerrar».
- `GET /api/directo/humanas`: lo que espera a la persona, con lo que frena y desde cuándo.

La web son `web/directo-runs.js` y `web/directo-humano.js`. Una extensión pone lo suyo con
`Extension.directo`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import atascos, automaticas, ciclo, directo, i18n
from bandeja.extensiones import ErrorHttp, Nucleo

log = logging.getLogger(__name__)

Handler = Callable[[Request], Awaitable[Response]]


_motivo = automaticas.frase_de_parada  # el mismo porqué que Ajustes y la ficha


def _por_que(nucleo: Nucleo, ahora: datetime) -> dict[str, Any]:
    """`lanzador` de las tareas automáticas del paquete. Con otro lanzador no se dice nada."""
    assert nucleo.registro is not None
    if nucleo.registro.lanza_tareas():
        return {"motivo": None}
    try:
        d = automaticas.resumen(nucleo, ahora)
        # Lleno: que no arranque otra no hace falta explicarlo, salvo que además esté en pausa
        lleno = ciclo.en_marcha(nucleo.store) >= automaticas.a_la_vez(nucleo.store)
        motivo = None if lleno and not d["pausa"]["todo"] else _motivo(d)
        libre = automaticas.a_la_vez(nucleo.store) - ciclo.en_marcha(nucleo.store)
        if motivo and libre > 0 and not d["paradoFrase"] and not d["pausa"]["todo"]:
            motivo = i18n.t("Sitio libre para {0}. {1}").format(libre, motivo)
        # Las listas de la misma cuenta que el motivo, para que la cabecera no diga otra cosa
        listas = {p["id"]: p["listas"] for p in d["proyectos"] if p["activo"]}
        return {"motivo": motivo, **({"listas": listas} if listas else {})}
    except Exception:  # una tarea mal formada no tumba «En directo»
        log.exception("no se pudo saber por qué no arrancan las tareas")
        return {"motivo": None}


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.ahora and nucleo.registro is not None
    protegido, ahora, registro = nucleo.protegido, nucleo.ahora, nucleo.registro
    leer_json, version = nucleo.leer_json, nucleo.version
    assert leer_json and version

    def ver_runs() -> dict[str, Any]:
        propio, ya = registro.directo(), ahora()

        def por_que(en_marcha: int, con_run: set[str]) -> dict[str, Any]:
            if propio.por_que is not None:
                return propio.por_que(nucleo, ya, en_marcha, con_run)
            return _por_que(nucleo, ya)

        datos = directo.vista(
            nucleo.store,
            ya,
            persona=registro.etiqueta_persona,
            runner=nucleo.runner,
            por_que=por_que,
        )
        try:
            datos.update(atascos.lista(nucleo.store, ya, datos["sinProceso"]))
        except Exception:  # una tarea mal formada no tumba «En directo»
            log.exception("no se pudo mirar qué está atascado")
        return {**datos, "yo": propio.yo} if propio.yo else datos

    @protegido(True)
    async def desatascar(request: Request) -> Response:
        body = await leer_json(request)
        tid = request.path_params["id"]
        try:
            hecho = await asyncio.to_thread(
                atascos.desatascar,
                nucleo.store,
                tid,
                str(body.get("accion")),
                version(body),
                ahora(),
            )
        except atascos.NoSePuede as exc:
            raise ErrorHttp(409, {"error": "no se puede", "detalle": str(exc)}) from None
        return JSONResponse({"ok": True, **(hecho or {})})

    @protegido(True)
    async def deshacer(request: Request) -> Response:
        body = await leer_json(request)
        try:
            await asyncio.to_thread(
                atascos.deshacer_cierre,
                nucleo.store,
                request.path_params["id"],
                str(body.get("antes")),
                version(body),
                ahora(),
            )
        except atascos.NoSePuede as exc:
            raise ErrorHttp(409, {"error": "no se puede", "detalle": str(exc)}) from None
        return JSONResponse({"ok": True})

    @protegido(False)
    async def runs(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(ver_runs))

    @protegido(False)
    async def humanas(request: Request) -> Response:
        toca = registro.directo().toca or directo.recordatorio_llegado
        activos = automaticas.leer(nucleo.store).proyectos
        datos = await asyncio.to_thread(
            directo.humanas, nucleo.store, ahora(), toca=toca, tambien=activos
        )
        return JSONResponse(datos)

    return [
        Route("/api/directo/runs", runs),
        Route("/api/directo/humanas", humanas),
        Route("/api/directo/atascos/{id}", desatascar, methods=["POST"]),
        Route("/api/directo/atascos/{id}/deshacer", deshacer, methods=["POST"]),
    ]
