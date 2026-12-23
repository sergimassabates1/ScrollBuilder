"""La extensión «Objetivos»: un árbol de mes y semana por proyecto, y cada tarea colgada del suyo.

- `GET   /api/arbol`: por proyecto, sus objetivos con sus tareas y las abiertas sin objetivo.
- `POST  /api/arbol` `{scope, title, horizon, parent?}`: añade uno.
- `PATCH /api/arbol/{id}` `{if_version, title?, status?}`: renombra, logrado o abandonado.
- `PUT   /api/arbol-tarea/{id}` `{goal}`: cuelga la tarea (`null`: la suelta).

La lógica está en `objetivos.py`; la web, en `objetivos_web/`. No gasta suscripción.

Se carga con `extensiones = ["bandeja.objetivos_ext:extension"]`."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import i18n, objetivos
from bandeja.extensiones import Extension, Nucleo, Vista

if TYPE_CHECKING:
    from bandeja.config import Config

WEB = Path(__file__).resolve().parent / "objetivos_web"
NOMBRE = "objetivos"
ICONO = (
    '<circle cx="7" cy="7" r="5.5" fill="none" stroke="currentColor" stroke-width="1.4"/>'
    '<circle cx="7" cy="7" r="2" fill="none" stroke="currentColor" stroke-width="1.4"/>'
)
REGLA = (
    "Los objetivos de cada proyecto están en la colección `goals` (`bandeja tablero`). Al crear "
    "una tarea, pon en `goal` el id del objetivo activo al que sirve (mejor el de semana), si hay."
)


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido and n.leer_json and n.version, "Nucleo sin ayudas de rutas"
    protegido, leer_json, version = n.protegido, n.leer_json, n.version

    def _estado() -> dict[str, Any]:
        colores = {d["id"]: d["data"].get("color") for d in n.store.list("scopes")}
        return {
            "proyectos": [
                {
                    "id": sid,
                    "nombre": s.name,
                    "color": colores.get(sid),
                    **objetivos.arbol(n.store, sid),
                }
                for sid, s in n.cfg.scopes.items()
            ]
        }

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(_estado())

    @protegido(True)
    async def crear(request: Request) -> Response:
        body = await leer_json(request)
        scope = str(body.get("scope") or "")
        n.cfg.scope(scope)  # KeyError → 404
        objetivos.crear(n.store, scope, body.get("title"), body.get("horizon"), body.get("parent"))
        return JSONResponse(_estado())

    @protegido(True)
    async def cambiar(request: Request) -> Response:
        body = await leer_json(request)
        objetivos.cambiar(n.store, request.path_params["id"], body, version(body))
        return JSONResponse(_estado())

    @protegido(True)
    async def colgar(request: Request) -> Response:
        body = await leer_json(request)
        if "goal" not in body:
            raise ValueError(i18n.t("falta `goal` (null para soltarla)"))
        objetivos.colgar(n.store, request.path_params["id"], body["goal"])
        return JSONResponse(_estado())

    return [
        Route("/api/arbol", ver),
        Route("/api/arbol", crear, methods=["POST"]),
        Route("/api/arbol/{id}", cambiar, methods=["PATCH"]),
        Route("/api/arbol-tarea/{id}", colgar, methods=["PUT"]),
    ]


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.objetivos_ext:extension"]`."""
    return Extension(
        nombre=NOMBRE,
        rutas=rutas,
        # Carga al entrar: añade el selector de objetivo a la ficha de cada tarea.
        vistas=(
            Vista(
                "objetivos",
                "Objetivos",
                "objetivos.js",
                css=("objetivos.css",),
                icono=ICONO,
                grupo="mas",
            ),
        ),
        estaticos=WEB,
        reglas=(REGLA,),
    )
