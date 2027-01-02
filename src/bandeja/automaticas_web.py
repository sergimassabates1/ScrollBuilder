"""Rutas de las tareas automáticas. La vista es «En directo» (`web/directo-automaticas.js`).

- `GET /api/automaticas`: `automaticas.resumen`; con otro lanzador, solo `{disponible: false}`.
- `PUT /api/automaticas`: `{if_version, proyectos, aLaVez, limite}`; devuelve
  lo mismo que el GET.
- `PUT /api/automaticas/proyectos` `{if_version, proyectos}` (`automaticas.encender`, «En
  directo»): solo dónde; 409 sin escribir nada si algo cambió. Devuelve lo mismo que el GET.
- `PUT /api/automaticas/reparto` `{pct?, cartaSemanal?}` (`automaticas.guardar_reparto`);
  devuelve lo mismo que el GET.
- `PUT /api/tareas/{id}/modelo` `{modelo|null}` (`bandeja.modelo_tarea`): devuelve la ficha.
- `PUT /api/automaticas/prioritario` `{scope, activo}`: solo lo prioritario en ese proyecto.
- `POST /api/tareas/{id}/quien`: `{if_version, claude}`, «Que la haga Claude» o «La hago yo» en la
  ficha; devuelve la tarea.
- `GET /api/tareas/{id}/quien`: `automaticas.ficha`, para la ficha.
- `PUT /api/automaticas/pausa` `{todo?, scopes?}` (`bloqueos`) y `PUT /api/automaticas/relleno`
  `{activo, hasta?}`; `POST /api/automaticas/directivas` `{scope, tipo, objetivos?, areas?, …}` y
  `DELETE /api/automaticas/directivas/{id}`. Devuelven lo mismo que el GET.
- `POST /api/tareas/{id}/pausa` `{pausar}`: pausa o reanuda una tarea a medias.
- `PUT /api/automaticas/apagado` `{modo}` (`encendido`, `suave` o `total`, `bandeja.apagado`) y
  `PUT /api/automaticas/concurrencia` `{max?, ramMaxGb?, techo?, aLaVez?, limite?}`
  (`automaticas.ajustar`). Devuelven lo mismo que el GET; el apagado, además, `hecho`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import (
    areas,
    automaticas,
    bloqueos,
    directivas,
    i18n,
    modelo_tarea,
    ofrecer_automaticas,
)
from bandeja.extensiones import ErrorHttp, Nucleo

Handler = Callable[[Request], Awaitable[Response]]


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json and nucleo.version and nucleo.ahora
    assert nucleo.registro is not None
    protegido, leer_json, version = nucleo.protegido, nucleo.leer_json, nucleo.version
    ahora, registro = nucleo.ahora, nucleo.registro

    async def vista() -> dict[str, Any]:
        if registro.lanza_tareas():
            return {"disponible": False}
        return await asyncio.to_thread(automaticas.resumen, nucleo, ahora())  # lee el tablero

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await vista())

    def solo_sin_otro_lanzador() -> None:
        if registro.lanza_tareas():
            raise ErrorHttp(
                403,
                {
                    "error": "no disponible",
                    "detalle": i18n.t("En esta instalación las tareas ya las lanza una extensión."),
                },
            )

    tareas_de_fondo: set[asyncio.Task[None]] = set()

    def en_segundo_plano(coro: Any) -> None:
        tarea = asyncio.create_task(coro)
        tareas_de_fondo.add(tarea)  # sin referencia, asyncio podría soltarla a medias
        tarea.add_done_callback(tareas_de_fondo.discard)

    def la_ficha(tid: str) -> dict[str, Any]:
        libre = automaticas.ficha(nucleo.store, nucleo.cfg, tid, ahora(), registro)
        return {**libre, **automaticas.modelo_en_ficha(nucleo.store, tid, ahora())}

    @protegido(False)
    async def salidas(request: Request) -> Response:
        if registro.lanza_tareas():
            return JSONResponse({"pausa": False, "suelta": False})
        tid = request.path_params["id"]
        return JSONResponse(await asyncio.to_thread(la_ficha, tid))

    @protegido(True)
    async def quien(request: Request) -> Response:
        solo_sin_otro_lanzador()
        body = await leer_json(request)
        if not isinstance(claude := body.get("claude"), bool):
            raise ValueError(i18n.t("claude: sí o no"))
        try:
            doc = automaticas.cambiar_de_manos(
                nucleo.store,
                nucleo.cfg,
                request.path_params["id"],
                claude=claude,
                if_version=version(body),
                ahora=ahora(),
            )
        except automaticas.NoSePuede as exc:
            raise ErrorHttp(409, {"error": "no se puede", "detalle": str(exc)}) from None
        return JSONResponse(doc)

    @protegido(True)
    async def poner(request: Request) -> Response:
        solo_sin_otro_lanzador()
        body = await leer_json(request)
        automaticas.guardar(
            nucleo.store,
            proyectos=body.get("proyectos"),
            a_la_vez=body.get("aLaVez"),
            limite=body.get("limite"),
            if_version=version(body),
            conocidos=nucleo.cfg.scopes,
        )
        return JSONResponse(await vista())

    @protegido(True)
    async def encender(request: Request) -> Response:
        solo_sin_otro_lanzador()
        body = await leer_json(request)
        antes = set(automaticas.leer(nucleo.store).proyectos)
        # Antes de encender: después ya no cuentan como «sin empezar»
        esperaban = ofrecer_automaticas.sin_empezar(
            nucleo.store, nucleo.cfg, registro, ahora(), con_rechazadas=True
        )
        automaticas.encender(
            nucleo.store,
            proyectos=body.get("proyectos"),
            if_version=version(body),
            conocidos=nucleo.cfg.scopes,
        )
        if nuevos := set(automaticas.leer(nucleo.store).proyectos) - antes:
            suyas = [tid for tid, t in esperaban if t["scope"] in nuevos]
            ofrecer_automaticas.soltar(nucleo.store, suyas, ahora())
            en_segundo_plano(ofrecer_automaticas.arrancar_ya(nucleo))
        return JSONResponse(await vista())

    @protegido(True)
    async def ofrecer(request: Request) -> Response:
        solo_sin_otro_lanzador()
        body = await leer_json(request)
        ids, empezar = body.get("ids"), body.get("empezar")
        if not isinstance(ids, list) or not isinstance(empezar, bool):
            raise ValueError(i18n.t("faltan las tareas o la respuesta"))
        if ofrecer_automaticas.contestar(nucleo.store, nucleo.cfg, registro, ids, empezar, ahora()):
            en_segundo_plano(ofrecer_automaticas.arrancar_ya(nucleo))
        return JSONResponse({"ok": True})

    @protegido(True)
    async def repartir(request: Request) -> Response:
        solo_sin_otro_lanzador()
        try:
            automaticas.guardar_reparto(nucleo.store, nucleo.cfg, await leer_json(request), ahora())
        except automaticas.RepartoCambiado as exc:
            raise ErrorHttp(409, {"error": "no se puede", "detalle": str(exc)}) from None
        return JSONResponse(await vista())

    def proyecto(valor: Any) -> str:
        if not isinstance(valor, str) or valor not in nucleo.cfg.scopes:
            raise ValueError(i18n.t("Proyecto desconocido: {0}").format(valor))
        return valor

    @protegido(True)
    async def pausa(request: Request) -> Response:
        solo_sin_otro_lanzador()
        cambios = await leer_json(request)
        # Un proyecto en pausa que ya no está en la config no impide pausar o reanudar los demás
        conocidos = {*nucleo.cfg.scopes, *bloqueos.leer(nucleo.store).scopes}
        if cambios.get("todo") is not False:
            bloqueos.guardar(nucleo.store, cambios, ahora(), "yo", conocidos)
            return JSONResponse(await vista())
        # Reanudar todo devuelve además lo que paró un apagado total
        if resto := {k: v for k, v in cambios.items() if k != "todo"}:
            bloqueos.guardar(nucleo.store, resto, ahora(), "yo", conocidos)
        hecho = await automaticas.apagar(nucleo, "encendido", ahora())
        return JSONResponse({**await vista(), "hecho": hecho})

    @protegido(True)
    async def apagar(request: Request) -> Response:
        solo_sin_otro_lanzador()
        modo = (await leer_json(request)).get("modo")
        hecho = await automaticas.apagar(nucleo, modo, ahora())
        return JSONResponse({**await vista(), "hecho": hecho})

    @protegido(True)
    async def ajustar(request: Request) -> Response:
        solo_sin_otro_lanzador()
        automaticas.ajustar(nucleo.store, await leer_json(request), ahora())
        return JSONResponse(await vista())

    @protegido(True)
    async def modelo(request: Request) -> Response:
        solo_sin_otro_lanzador()
        tid = request.path_params["id"]
        modelo_tarea.fijar(nucleo.store, tid, (await leer_json(request)).get("modelo"))
        return JSONResponse(await asyncio.to_thread(la_ficha, tid))

    @protegido(True)
    async def prioritario(request: Request) -> Response:
        solo_sin_otro_lanzador()
        body = await leer_json(request)
        if not isinstance(activo := body.get("activo"), bool):
            raise ValueError(i18n.t("activo: sí o no"))
        scope = proyecto(body.get("scope"))
        bloqueos.fijar_prioritarias(nucleo.store, scope, activo, ahora(), "yo")
        return JSONResponse(await vista())

    @protegido(True)
    async def relleno(request: Request) -> Response:
        solo_sin_otro_lanzador()
        directivas.guardar_relleno(nucleo.store, await leer_json(request), ahora(), "yo")
        return JSONResponse(await vista())

    @protegido(True)
    async def ordenar(request: Request) -> Response:
        solo_sin_otro_lanzador()
        body = await leer_json(request)
        campos = ("tipo", "objetivos", "areas", "palabras", "roles", "caduca", "cita")
        datos = {k: body[k] for k in campos if body.get(k) is not None}
        datos["scope"] = proyecto(body.get("scope"))
        pedidas = datos.get("areas") or []
        if not isinstance(pedidas, list) or not all(
            isinstance(a, str) and a in areas.AREAS for a in pedidas
        ):
            raise ValueError(i18n.t("área desconocida"))
        datos.setdefault("cita", i18n.t("Puesto en «En directo»"))
        directivas.crear(nucleo.store, datos, ahora(), "yo")
        return JSONResponse(await vista())

    @protegido(True)
    async def retirar(request: Request) -> Response:
        solo_sin_otro_lanzador()
        directivas.retirar(
            nucleo.store,
            request.path_params["id"],
            i18n.t("retirada en «En directo»"),
            ahora(),
            "yo",
        )
        return JSONResponse(await vista())

    @protegido(True)
    async def pausar_tarea(request: Request) -> Response:
        solo_sin_otro_lanzador()
        body = await leer_json(request)
        if not isinstance(pausar := body.get("pausar"), bool):
            raise ValueError(i18n.t("pausar: sí o no"))
        tid = request.path_params["id"]
        reanudada = False
        if pausar:
            await automaticas.pausar(nucleo, tid, ahora())
        else:
            reanudada = await automaticas.reanudar(nucleo, tid, ahora())
        doc = nucleo.store.get("tasks", tid)
        cuerpo: dict[str, Any] = dict(doc) if doc else {}
        return JSONResponse({**cuerpo, "reanudada": reanudada})

    return [
        Route("/api/automaticas", ver),
        Route("/api/automaticas/pausa", pausa, methods=["PUT"]),
        Route("/api/automaticas/proyectos", encender, methods=["PUT"]),
        Route("/api/automaticas/ofrecer", ofrecer, methods=["POST"]),
        Route("/api/automaticas/reparto", repartir, methods=["PUT"]),
        Route("/api/automaticas/prioritario", prioritario, methods=["PUT"]),
        Route("/api/automaticas/relleno", relleno, methods=["PUT"]),
        Route("/api/automaticas/apagado", apagar, methods=["PUT"]),
        Route("/api/automaticas/concurrencia", ajustar, methods=["PUT"]),
        Route("/api/automaticas/directivas", ordenar, methods=["POST"]),
        Route("/api/automaticas/directivas/{id}", retirar, methods=["DELETE"]),
        Route("/api/tareas/{id}/pausa", pausar_tarea, methods=["POST"]),
        Route("/api/automaticas", poner, methods=["PUT"]),
        Route("/api/tareas/{id}/modelo", modelo, methods=["PUT"]),
        Route("/api/tareas/{id}/quien", salidas),
        Route("/api/tareas/{id}/quien", quien, methods=["POST"]),
    ]
