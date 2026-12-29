"""Las rutas de la bienvenida (`/api/bienvenida`), con el login y el CSRF del núcleo.

- `GET  /api/bienvenida[?scope=]`: agentes del equipo y el análisis (el de `scope` o el último).
  Con `comprobar=1` vuelve a preguntar a los agentes en vez de usar lo guardado.
- `POST /api/bienvenida/proyectos`: los proyectos del equipo (`bienvenida_proyectos.py`). Es POST
  porque lee el historial de Claude Code y Codex: solo lo pide la bienvenida, al abrirse.
- `POST /api/bienvenida/carpetas` `{ruta?}`: una carpeta y las de dentro, para elegir pulsando.
- `POST /api/bienvenida/carpetas/nueva` `{madre?, nombre}`: crea una vacía.
- `POST /api/bienvenida/carpetas/comprobar` `{ruta}`: si la ruta escrita vale, antes del permiso.
- `POST /api/bienvenida/analizar` `{scope, vacia?}`: arranca el análisis; con `vacia`, solo
  sale el nombre de la carpeta.
- `POST /api/bienvenida/piezas/{id}` `{accion, titulo?}`: aceptar, cambiar o descartar.
- `GET  /api/bienvenida/logo/{id}`: la copia del logo detectado, o el que dibujó Claude.
- `POST /api/bienvenida/logo/{id}`: que dibuje otro.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from bandeja import agentes, bienvenida_proyectos, i18n
from bandeja import proyectos as anadibles
from bandeja.bienvenida import Bienvenida
from bandeja.config import Config
from bandeja.store import Store

Handler = Callable[[Request], Awaitable[Response]]

_TIPOS = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}
# El logo es un fichero del repo: un SVG abierto a mano no puede ejecutar nada.
_AISLADO = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}


def rutas(
    store: Store,
    cfg: Config,
    config_ruta: Path | None,
    runner: Any,
    *,
    frena: Callable[[str], str | None] = lambda _: None,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    motor = Bienvenida(store, cfg, runner, frena=frena)

    @protegido(False)
    async def ver(request: Request) -> Response:
        claude = getattr(runner, "claude_bin", "claude")
        comprobar = request.query_params.get("comprobar") == "1"
        lista = await asyncio.to_thread(agentes.detectar, claude, comprobar)
        analisis = motor.leer(request.query_params.get("scope") or None)
        return JSONResponse({"agentes": lista, "analisis": analisis})

    @protegido(True)
    async def proyectos(request: Request) -> Response:
        lista, incompleto = await asyncio.to_thread(bienvenida_proyectos.buscar, cfg, config_ruta)
        return JSONResponse({"proyectos": lista, "incompleto": incompleto})

    def texto(body: dict[str, Any], clave: str, falta: bool = False) -> str | None:
        valor = body.get(clave)
        if isinstance(valor, str) or (valor is None and not falta):
            return valor
        raise ValueError(i18n.t("Escribe la ruta de la carpeta, por ejemplo ~/proyectos/mi-web."))

    @protegido(True)
    async def carpetas(request: Request) -> Response:
        ruta = texto(await leer_json(request), "ruta")
        return JSONResponse(await asyncio.to_thread(anadibles.listar, cfg, ruta, config_ruta))

    @protegido(True)
    async def carpeta_nueva(request: Request) -> Response:
        body = await leer_json(request)
        madre, nombre = texto(body, "madre"), texto(body, "nombre") or ""

        def crear() -> dict[str, Any]:
            real = anadibles.crear_carpeta(cfg, madre, nombre, config_ruta)
            return anadibles.ficha(cfg, real, config_ruta)

        return JSONResponse(await asyncio.to_thread(crear))

    @protegido(True)
    async def comprobar(request: Request) -> Response:
        ruta = texto(await leer_json(request), "ruta", falta=True) or ""

        def mirar() -> dict[str, Any]:
            try:
                real = anadibles.validar_ruta(cfg, ruta, config_ruta)
            except anadibles.YaAnadida as e:
                real = Path(cfg.scopes[e.scope].repo).expanduser().resolve()
            return anadibles.ficha(cfg, real, config_ruta)

        return JSONResponse(await asyncio.to_thread(mirar))

    @protegido(True)
    async def analizar(request: Request) -> Response:
        body = await leer_json(request)
        scope = body.get("scope")
        if not isinstance(scope, str):
            raise ValueError(i18n.t("falta `scope`"))
        return JSONResponse(motor.analizar(scope, bool(body.get("vacia"))))

    @protegido(True)
    async def pieza(request: Request) -> Response:
        body = await leer_json(request)
        pid = request.path_params["id"]
        return JSONResponse(await motor.decidir(pid, body.get("accion"), body.get("titulo")))

    @protegido(False)
    async def logo(request: Request) -> Response:
        ruta = motor.logo(request.path_params["id"])
        if ruta is None:
            return JSONResponse({"error": "no_existe"}, status_code=404)
        return FileResponse(ruta, media_type=_TIPOS.get(ruta.suffix), headers=_AISLADO)

    @protegido(True)
    async def otro_logo(request: Request) -> Response:
        return JSONResponse(await motor.otro_logo(request.path_params["id"]))

    return [
        Route("/api/bienvenida", ver),
        Route("/api/bienvenida/proyectos", proyectos, methods=["POST"]),
        Route("/api/bienvenida/carpetas", carpetas, methods=["POST"]),
        Route("/api/bienvenida/carpetas/nueva", carpeta_nueva, methods=["POST"]),
        Route("/api/bienvenida/carpetas/comprobar", comprobar, methods=["POST"]),
        Route("/api/bienvenida/analizar", analizar, methods=["POST"]),
        Route("/api/bienvenida/piezas/{id}", pieza, methods=["POST"]),
        Route("/api/bienvenida/logo/{id}", logo),
        Route("/api/bienvenida/logo/{id}", otro_logo, methods=["POST"]),
    ]
