"""La extensión «Publicar»: lo que la persona aprueba se publica con un toque, sin permisos sueltos.

- `GET  /api/publicar`: cada proyecto y cómo está su web, en una palabra.
- `GET  /api/publicar/{id}`: receta, lo que saldría, qué cambió desde el sí y versiones.
- `PUT  /api/publicar/{id}/receta`: la receta (también `publicar_web` desde una conversación).
- `PUT  /api/publicar/{id}/clave` `{clave}`: la del destino; vacía, desconecta.
- `POST /api/publicar/{id}/aprobar` `{firma}` y `/retirar`.
- `POST /api/publicar/{id}/retirar_web`: cierra el enlace de una web privada.
- `POST /api/publicar/{id}/publicar` y `/volver` `{version?}`.
- `GET  /w/{id}/…`: la web privada (`publicar_privada`). La página es nuestra y no dice nada; lo de
  la web (`/w/{id}/_pagina`, `/w/{id}/_estado`) pide la sesión.

Una web preparada que espera el sí sale además como carta en el Feed (`publicar_pendientes`)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import i18n, publicar, publicar_mcp, publicar_privada
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Vista
from bandeja.store import Store

if TYPE_CHECKING:
    from bandeja.config import Config

WEB = Path(__file__).parent / "publicar_web"
# Una nube con la flecha hacia arriba, en el trazo de los demás iconos del menú.
ICONO = (
    '<path d="M4 10.4h-.3a2.5 2.5 0 0 1-.2-5 3.6 3.6 0 0 1 7-.4 2.7 2.7 0 0 1-.4 5.4H10M7 12.2V7.2'
    'M5.2 8.8 7 7l1.8 1.8" fill="none" stroke="currentColor" stroke-width="1.2" '
    'stroke-linecap="round" stroke-linejoin="round"/>'
)


# La página que enseña una web privada: nuestra, sin nada de la web. `privada.js` pone el marco.
MARCO = """<!doctype html>
<html lang="es">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex">
<title>Scroll Builder</title>
<link rel="stylesheet" href="/static/styles.css">
<link rel="stylesheet" href="/ext/publicar/privada.css">
<body class="marco-web"><main id="marco"></main>
<script src="/ext/publicar/privada.js"></script>
"""


def _aviso(cual: str, texto: str, estado: int) -> Response:
    """Cuando no hay página: avisa a nuestro marco, que pone su aviso con salida. El texto es por
    si se abre suelta."""
    return HTMLResponse(
        f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f'<p style="font:16px/1.5 system-ui;margin:24px">{texto}</p>'
        f'<script>parent.postMessage({{sb:"{cual}"}},"*")</script>',
        estado,
        headers={**publicar_privada.CABECERAS, "Content-Security-Policy": CSP_AVISO},
    )


CSP_AVISO = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; frame-ancestors 'self'"
)


def _privadas(n: Nucleo, p: publicar.Publicaciones) -> list[BaseRoute]:
    assert n.protegido
    protegido = n.protegido

    async def _copia(pid: str) -> Path | None:
        return await asyncio.to_thread(p.web_privada, pid) if pid in p.cfg.scopes else None

    async def marco(request: Request) -> Response:
        return HTMLResponse(MARCO, headers=publicar_privada.CABECERAS)

    async def con_barra(request: Request) -> Response:
        return RedirectResponse(f"/w/{quote(request.path_params['id'])}/", 307)

    @protegido(False)
    async def estado(request: Request) -> Response:
        if await _copia(request.path_params["id"]) is None:
            return JSONResponse({"error": "no_publicada"}, 404)
        return JSONResponse({"publicada": True})

    @protegido(False)
    async def pagina(request: Request) -> Response:
        copia = await _copia(request.path_params["id"])
        ruta = unquote(request.query_params.get("f", ""))
        cual = publicar_privada.pagina_de(copia, ruta) if copia else None
        if copia is None or cual is None:
            return _aviso("falta", i18n.t("Esta página no está en tu web."), 404)
        try:
            html = await asyncio.to_thread(publicar_privada.montar, copia, cual)
        except publicar_privada.Demasiado:
            return _aviso(
                "pesa",
                i18n.t("Esta página pesa demasiado para abrirla aquí (más de {0} MB).").format(
                    publicar_privada.TOPE // 1024 // 1024
                ),
                413,
            )
        cabeceras = {
            **publicar_privada.CABECERAS,
            "Content-Security-Policy": publicar_privada.CSP_PAGINA,
        }
        return HTMLResponse(html, headers=cabeceras)

    return [
        Route("/w/{id}", con_barra),
        Route("/w/{id}/_estado", estado),
        Route("/w/{id}/_pagina", pagina),
        Route("/w/{id}/{ruta:path}", marco),
    ]


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido and n.leer_json, i18n.t("Nucleo sin ayudas de rutas")
    protegido, leer = n.protegido, n.leer_json
    p = publicar.Publicaciones(n.store, n.cfg)

    async def _hacer(fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args)
        except publicar.ErrorPublicar as exc:
            raise ErrorHttp(409, {"error": exc.codigo, "detalle": str(exc)}) from exc

    def _ruta(accion: str, fn: Callable[[str, dict[str, Any]], Any], metodo: str) -> Route:
        @protegido(True)
        async def entrada(request: Request) -> Response:
            cuerpo = await leer(request) if await request.body() else {}
            return JSONResponse(await _hacer(fn, request.path_params["id"], cuerpo))

        return Route(f"/api/publicar/{{id}}/{accion}", entrada, methods=[metodo])

    def _clave(pid: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
        p.poner_clave(pid, cuerpo.get("clave"))
        return p.estado(pid)

    @protegido(False)
    async def lista(_request: Request) -> Response:
        return JSONResponse({"proyectos": await _hacer(p.lista)})

    @protegido(False)
    async def ver(request: Request) -> Response:
        pid = request.path_params["id"]
        fila = await _hacer(p.estado, pid)
        # Por dónde se abre desde otro aparato: el enlace de una privada mirada en este equipo.
        fuera = n.extra.get("direccion_publica")
        if fuera and fila["receta"] and publicar.es_privada(fila["receta"]["destino"]):
            fila["fuera"] = await asyncio.to_thread(fuera)
        return JSONResponse(fila)

    def _volver(pid: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
        version = cuerpo.get("version")
        return p.volver(pid, version if isinstance(version, str) else None)

    return [
        Route("/api/publicar", lista),
        Route("/api/publicar/{id}", ver),
        _ruta("receta", p.preparar, "PUT"),
        _ruta("clave", _clave, "PUT"),
        _ruta("aprobar", lambda i, c: p.aprobar(i, str(c.get("firma") or "")), "POST"),
        _ruta("retirar", lambda i, _c: p.retirar(i), "POST"),
        _ruta("retirar_web", lambda i, _c: p.retirar_web(i), "POST"),
        _ruta("publicar", lambda i, _c: p.publicar(i), "POST"),
        _ruta("volver", _volver, "POST"),
        *_privadas(n, p),
    ]


def extension(cfg: Config) -> Extension:
    def cartas(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
        return {"publicar_pendientes": publicar.Publicaciones(store, cfg).pendientes(scope, ahora)}

    return Extension(
        nombre="publicar",
        rutas=rutas,
        vistas=(
            # Al entrar: la carta del Feed. No es una pestaña.
            Vista("publicar-carta", "Publicar en el Feed", "publicar-carta.js"),
            Vista(
                "publicar",
                "Tus webs",
                "publicar.js",
                css=("publicar.css",),
                icono=ICONO,
                demanda="publicar",
            ),
        ),
        estaticos=WEB,
        bandeja=cartas,
        herramientas_mcp=("bandeja.publicar_mcp:HERRAMIENTAS",),
        permisos_allow=[publicar_mcp.NOMBRE_COMPLETO],
        # Lo aprobado: ninguna sesión lo lee ni escribe con el tablero.
        privadas=(publicar.COLECCION,),
    )
