"""La extensión «Objetivos»: el árbol de cada proyecto (destino, mes, semana y día) con sus tareas,
la carta «Nuevo objetivo» y «Aún no toca».

- `GET  /api/objetivos` y `POST /api/objetivos/{id}/decidir` (`objetivos_vista.py`).
- `GET  /api/arbol`: por proyecto, sus objetivos con sus tareas y las abiertas sin objetivo.
- `POST /api/arbol` `{scope, title, horizon, parent?, due?}`: añade uno.
- `PATCH /api/arbol/{id}` `{if_version, title?, due?, status?}`: renombra, fecha, logrado o
  abandonado.
- `GET  /api/proyectos-estado`: objetivo, pasos y estado de cada proyecto y `hayParados`
  (`objetivos_vista.py`), para la vista «Proyectos», «Tus proyectos» y la barra.
- `GET  /api/proyectos-estado/{id}`: marca, trabajo, finanzas y contenido de un proyecto
  (`proyecto_puertas.py`).
- `PUT  /api/arbol-tarea/{id}` `{goal}`: cuelga la tarea (`null`: la suelta).
- `/api/mazo/aun-no`, `/aun-no/deshacer` y `/ya` (`objetivos_momento.py`).

La web está en `objetivos_web/`. No gasta suscripción.

Se carga con `extensiones = ["bandeja.objetivos_ext:extension"]`. Otra extensión que ya traiga su
editor de objetivos, sus cartas y sus reglas puede cargarla solo para la vista, en la config:

    [ext.objetivos]
    solo_vista = true        # sin editar desde la vista, sin cartas, «Aún no toca» ni reglas
    quien = "Ana"            # cómo se nombra a la persona en el historial y en los rechazos
    origen = "ana"           # el `origen` de lo que ella decide desde la vista
    grupo = "principal"      # su sitio en «Más»; `despues`: tras qué vista va
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import (
    bienvenida,
    i18n,
    objetivos,
    objetivos_foto,
    objetivos_momento,
    objetivos_vista,
    orden_proyectos,
    proyecto_puertas,
)
from bandeja.bandeja import MAZO
from bandeja.extensiones import Extension, Nucleo, Vista
from bandeja.store import Store

if TYPE_CHECKING:
    from bandeja.config import Config

WEB = Path(__file__).resolve().parent / "objetivos_web"
NOMBRE = "objetivos"
ICONO = (
    '<circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="1.4"/>'
    '<circle cx="7" cy="7" r="2" fill="currentColor"/>'
)
ICONO_PROYECTOS = (
    '<path d="M1.6 4.2a1.4 1.4 0 0 1 1.4-1.4h2.6l1.5 1.6H11a1.4 1.4 0 0 1 1.4 1.4v4.6'
    'a1.4 1.4 0 0 1-1.4 1.4H3a1.4 1.4 0 0 1-1.4-1.4z" fill="none" stroke="currentColor" '
    'stroke-width="1.4" stroke-linejoin="round"/>'
)
REGLA = (
    "Los objetivos de cada proyecto están en la colección `goals`: míralos con `bandeja objetivos "
    "arbol --scope <proyecto>`. Al crear una tarea, pon en `goal` el id del objetivo activo al que "
    "sirve (mejor el de semana o día), si hay. Los crea y cambia `bandeja objetivos cambiar` "
    "(deja su historial): uno de mes o destino que no te hayan pedido va como `propuesto`, y lo "
    "acepta o cambia la persona. Los suyos (`decidedBy: yo`) no los cambies sin que te lo diga. "
    "Si afirma qué quiere lograr o qué va primero (no si pregunta u opina), apúntalo en ese "
    "mismo turno en el objetivo que lo recoja, además de lo que pida."
)


def opciones(cfg: Config) -> dict[str, Any]:
    return dict(cfg.ext.get(NOMBRE) or {})


def aun_no_activo(cfg: Config) -> bool:
    """¿Se aparta en este Feed lo que aún no toca? Solo con la extensión entera y el Feed."""
    refs = {r.partition(":")[0] for r in cfg.extensiones}
    return {"bandeja.objetivos_ext", "bandeja.mazo_ext"} <= refs and not opciones(cfg).get(
        "solo_vista"
    )


def cartas(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
    """Lo que se suma a `/api/bandeja`: los objetivos propuestos que esperan a la persona."""
    apartadas = {d["id"]: d["data"] for d in store.list(MAZO)}
    quedan, pospuestas = objetivos_vista.apartar(
        objetivos_vista.propuestos(store, scope), apartadas, ahora, "title"
    )
    cumplidos, luego = objetivos_vista.apartar(
        objetivos_foto.cumplidos(store, scope, ahora), apartadas, ahora, "title"
    )
    pospuestas += luego
    return {
        "objetivos_cumplidos": cumplidos,
        "objetivos_por_validar": sorted(quedan, key=lambda i: (i["since"], i["id"])),
        "pospuestas_ext": sorted(pospuestas, key=lambda p: p["hasta"]),
    }


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido and n.leer_json and n.version and n.ahora, "Nucleo sin ayudas de rutas"
    protegido, leer_json, version, ahora = n.protegido, n.leer_json, n.version, n.ahora
    conf = opciones(n.cfg)
    propia = not conf.get("solo_vista")

    def ver() -> dict[str, Any]:
        out = objetivos_vista.vista(
            n.store,
            ahora(),
            nombres={sid: s.name for sid, s in n.cfg.scopes.items()},
            sin_foco_todos=propia,
        )
        return {**out, "editable": True} if propia else out

    vista = objetivos_vista.rutas(
        n.store,
        protegido=protegido,
        leer_json=leer_json,
        version=version,
        ahora=ahora,
        ver=ver,
        quien=str(conf.get("quien") or "la persona"),
        origen=str(conf.get("origen") or objetivos.ORIGEN),
    )

    @protegido(False)
    async def estado_proyectos(request: Request) -> Response:
        nombres = {sid: s.name for sid, s in n.cfg.scopes.items()}

        def calcular() -> Response:  # en otro hilo: mientras, el servidor sigue contestando
            foto = n.store.foto()
            datos = objetivos_vista.como_van(
                foto,
                nombres,
                ahora(),
                aparta=aun_no_activo(n.cfg),
                asignado=orden_proyectos.asignado(foto, n.cfg, n.registro),
            )
            for p in datos["proyectos"]:
                p["logo"] = bienvenida.url_logo_aceptado(n.store, n.cfg, p["id"])
            return JSONResponse({**datos, "editable": propia})

        return await asyncio.to_thread(calcular)

    @protegido(False)
    async def puertas_de(request: Request) -> Response:
        sid = request.path_params["id"]
        n.cfg.scope(sid)  # KeyError → 404
        return JSONResponse(await asyncio.to_thread(proyecto_puertas.puertas, n, sid, ahora()))

    vista = [
        *vista,
        Route("/api/proyectos-estado", estado_proyectos),
        Route("/api/proyectos-estado/{id}", puertas_de),
    ]
    if not propia:
        return vista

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
    async def arbol(request: Request) -> Response:
        return JSONResponse(_estado())

    @protegido(True)
    async def crear(request: Request) -> Response:
        body = await leer_json(request)
        scope = str(body.get("scope") or "")
        n.cfg.scope(scope)  # KeyError → 404
        objetivos.crear(
            n.store,
            scope,
            body.get("title"),
            body.get("horizon"),
            body.get("parent"),
            body.get("due"),
        )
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
        *vista,
        Route("/api/arbol", arbol),
        Route("/api/arbol", crear, methods=["POST"]),
        Route("/api/arbol/{id}", cambiar, methods=["PATCH"]),
        Route("/api/arbol-tarea/{id}", colgar, methods=["PUT"]),
        *objetivos_momento.rutas(n.store, protegido=protegido, leer_json=leer_json, ahora=ahora),
    ]


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.objetivos_ext:extension"]`."""
    conf = opciones(cfg)
    propia = not conf.get("solo_vista")
    apartar = aun_no_activo(cfg)
    nombres = {sid: s.name for sid, s in cfg.scopes.items()}

    def editar(store: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
        items = objetivos_foto.poner(store, items, ahora, nombres)
        return objetivos_momento.apartar(store, items, ahora) if apartar else items

    return Extension(
        nombre=NOMBRE,
        rutas=rutas,
        # Cargan al entrar: el selector de la ficha y la carta del Feed se ven sin abrir la vista.
        vistas=(
            # Carga al entrar: además de su pestaña, pone «Tus proyectos» junto al Feed.
            Vista(
                "proyectos",
                "Proyectos",
                "proyectos.js",
                css=("proyectos.css",),
                icono=ICONO_PROYECTOS,
                grupo="mas",
            ),
            Vista(
                "objetivos",
                "Objetivos",
                "objetivos.js",
                css=("objetivos.css",),
                icono=ICONO,
                grupo=str(conf.get("grupo") or "mas"),
                despues=conf.get("despues"),
            ),
            Vista("objetivos-cartas", "Cartas de objetivos", "cartas-objetivos.js"),
        ),
        estaticos=WEB,
        bandeja=cartas if propia else None,
        editar_bandeja=editar,
        privadas=(objetivos_momento.COLECCION,) if propia else (),
        reglas=(REGLA,) if propia else (),
    )
