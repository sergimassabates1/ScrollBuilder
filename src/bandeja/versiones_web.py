"""Rutas de las versiones de un proyecto y la orden `bandeja versiones`.

- `GET /api/proyectos/<id>/versiones`: la lista, la de ayer (`ayer_igual`: no cambió nada desde
  entonces), `vuelta` (si se está viendo una anterior y cómo deshacerlo), `problema`, `web` (hay
  una web publicada), la copia y el aviso. La pantalla es `web/ajustes-versiones.js`.
- `POST /api/proyectos/<id>/versiones/volver`: `{a: "ayer" | "hoy" | <id>}`.
- `PUT /api/proyectos/<id>/versiones/copia`: `{carpeta, confirmado: true}` o `{carpeta: null}`.

La copia fuera solo se enciende aquí, con la sesión de la web: es el sí de la persona, y no hay
orden de terminal que lo haga.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n, publicar, versiones
from bandeja.config import Config
from bandeja.extensiones import ErrorHttp, Nucleo

Handler = Callable[[Request], Awaitable[Response]]


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json
    protegido, leer_json = nucleo.protegido, nucleo.leer_json

    def de(request: Request) -> versiones.Versiones:
        v = versiones.de_proyecto(nucleo.cfg, request.path_params["id"])
        if v is None:
            raise ErrorHttp(404, {"error": "sin_versiones"})
        return v

    def estado(v: versiones.Versiones) -> dict[str, Any]:
        publicada = nucleo.store.get(publicar.COLECCION, v.scope)
        lista, ayer = v.lista(), v.ayer()
        ayer_igual, ultima_igual = (
            v.igual_que_ahora(ayer or lista[0]["id"], lista[0]["id"]) if lista else (False, True)
        )
        return {
            "versiones": lista,
            "ayer": v.ficha(ayer) if ayer else None,
            "ayer_igual": ayer is not None and ayer_igual,
            # Tocado a mano desde la última versión: la primera de la lista no es «Ahora».
            "cambiado": not ultima_igual,
            "vuelta": v.vuelta(),
            "problema": v.problema(),
            # La pantalla avisa de que volver aquí no cambia la web publicada.
            "web": bool(publicada and publicada["data"].get("actual")),
            "copia": v.copia(),
            "aviso": versiones.aviso(),
        }

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(estado, de(request)))

    @protegido(True)
    async def volver(request: Request) -> Response:
        v = de(request)
        a = (await leer_json(request)).get("a")
        if not isinstance(a, str):
            raise ValueError(i18n.t("falta {0}").format("a"))
        sesiones = nucleo.store.query("sessions", [("scope", "==", v.scope)])
        if any(nucleo.runner.busy(d["id"]) for d in sesiones):
            raise ValueError(
                i18n.t("Hay una conversación trabajando en este proyecto. Espera a que acabe.")
            )
        hecho = await asyncio.to_thread(v.volver, a)
        return JSONResponse({**await asyncio.to_thread(estado, v), "hecho": hecho})

    @protegido(True)
    async def copia(request: Request) -> Response:
        v = de(request)
        body = await leer_json(request)
        carpeta = body.get("carpeta")
        if carpeta is not None:
            if not isinstance(carpeta, str):
                raise ValueError(i18n.t("falta {0}").format("carpeta"))
            if body.get("confirmado") is not True:
                raise ValueError(i18n.t("Falta tu sí para copiar fuera."))
        await asyncio.to_thread(v.poner_copia, carpeta)
        return JSONResponse(await asyncio.to_thread(estado, v))

    base = "/api/proyectos/{id}/versiones"
    return [
        Route(base, ver),
        Route(f"{base}/volver", volver, methods=["POST"]),
        Route(f"{base}/copia", copia, methods=["PUT"]),
    ]


def registrar(sub: Any) -> None:
    p = sub.add_parser("versiones", help=i18n.t("Las versiones de un proyecto y volver a una"))
    p.add_argument("accion", choices=("lista", "volver"))
    p.add_argument("a", nargs="?", default="ayer", help=i18n.t("ayer, hoy o el id de una versión"))
    p.add_argument("--proyecto", help=i18n.t("el proyecto; de serie, el de la carpeta actual"))


def main(args: argparse.Namespace, cfg: Config) -> int:
    scope = args.proyecto or versiones.proyecto_de(cfg, Path.cwd())
    v = versiones.de_proyecto(cfg, scope)
    if v is None:
        print(i18n.t("Aquí no hay un proyecto con versiones. Indica --proyecto."))
        return 1
    try:
        if args.accion == "volver":
            hecho = v.volver(args.a)
            print(
                i18n.t("Hecho: {0} ficheros recuperados y {1} quitados.").format(
                    hecho["cambiados"], hecho["borrados"]
                )
            )
            for ruta in hecho["saltados"]:
                print(i18n.t("No se ha tocado: {0}").format(ruta))
            print(versiones.aviso())
            return 0
        for x in v.lista():
            fecha = datetime.fromisoformat(x["fecha"]).strftime("%Y-%m-%d %H:%M")
            print(f"{x['id'][:10]}  {fecha}  {x['tipo'].split(':')[0]}")
        return 0
    except (versiones.SinVersiones, OSError) as e:
        print(e)
        return 1
