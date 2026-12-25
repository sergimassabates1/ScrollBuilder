"""La extensión «Reportes»: un reporte semanal y otro mensual por proyecto. Apagados de fábrica.

- `GET  /api/informes`: los proyectos con sus interruptores, lo que se está preparando y los
  reportes, del más nuevo al más viejo.
- `PUT  /api/informes-ajustes` `{scope, tipo, activo}`: enciende o apaga uno.
- `POST /api/informes` `{scope, tipo}`: hace uno ahora, hasta hoy.

Cada reporte con trabajo cerrado gasta una llamada corta a Haiku (sin herramientas) de la
suscripción. Encendido, el semanal sale los lunes y el mensual el día 1, desde las 8:00, y solo si
hubo algo hecho o que ver. La lógica está en `reportes.py`; la web, en `reportes_web/`.

Se carga con `extensiones = ["bandeja.reportes_ext:extension"]`."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import i18n, reportes
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Trabajo, Vista
from bandeja.visuales import Visuales

if TYPE_CHECKING:
    from bandeja.config import Config

log = logging.getLogger("bandeja.reportes")

WEB = Path(__file__).resolve().parent / "reportes_web"
NOMBRE = "reportes"
ESPERA_CLAUDE_S = 180.0
LISTA_MAX = 40
ICONO = (
    '<path d="M3.5 1.5h5L11 4v8.5H3.5z M5 6h4.5 M5 8.5h4.5 M5 11h2.5" fill="none" '
    'stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>'
)
REGLA = "Al pasar una tarea a done, pon `doneOn` con la fecha de hoy (AAAA-MM-DD)."


class Fabrica:
    """Hace los reportes en segundo plano: ni la web ni el planificador esperan a Claude."""

    def __init__(self, n: Nucleo) -> None:
        self.n = n
        self.en_curso: dict[str, asyncio.Task[None]] = {}
        self.vacios: set[str] = set()  # periodos sin nada: no se recalculan en cada vuelta

    def lanzar(self, scope: str, tipo: str, ahora: datetime, *, auto: bool) -> bool:
        local = ahora.astimezone()
        desde, hasta = reportes.periodo(tipo, local, cerrado=auto)
        rid = reportes.doc_id(tipo, scope, hasta, auto=auto)
        if rid in self.en_curso:
            return False
        if auto and (rid in self.vacios or self.n.store.get(reportes.COLECCION, rid)):
            return False
        visuales = Visuales(self.n.cfg.visuales, ())  # solo se lee

        def ficha_de(vid: str) -> dict[str, Any] | None:
            try:
                return visuales.meta(vid)
            except KeyError:
                return None

        datos = reportes.recoger(self.n.store, scope, desde, hasta, local, ficha_de)
        novedades = bool(datos["hechoTotal"] or datos["ver"])
        if auto and not novedades:
            self.vacios.add(rid)
            return False
        base = {
            "scope": scope,
            "tipo": tipo,
            "desde": desde.isoformat(),
            "hasta": hasta.isoformat(),
            "at": local.isoformat(timespec="seconds"),
            "auto": auto,
            **datos,
        }
        tarea = asyncio.create_task(self._escribir(rid, base, novedades))
        self.en_curso[rid] = tarea
        tarea.add_done_callback(lambda t: self._acabado(rid, t))
        return True

    def _acabado(self, rid: str, tarea: asyncio.Task[None]) -> None:
        self.en_curso.pop(rid, None)
        if not tarea.cancelled() and tarea.exception() is not None:
            log.error("el reporte %s falló", rid, exc_info=tarea.exception())

    async def _escribir(self, rid: str, datos: dict[str, Any], novedades: bool) -> None:
        def guardar(titular: str, resumen: list[str], **extra: bool) -> None:
            frases = {"titular": titular, "resumen": resumen, "sinNada": not novedades, **extra}
            reportes.guardar(self.n.store, rid, {**datos, **frases})

        # Antes de llamar: un reinicio a media llamada no la repite, y lo calculado ya se ve.
        guardar("", [])
        resumir = getattr(self.n.runner, "resumir", None)
        if not novedades or resumir is None:
            return
        scope = datos["scope"]
        # Con el límite del proyecto alcanzado no se llama: el reporte dice por qué no lleva frases.
        if self.n.registro and self.n.registro.frena_run(self.n.store, {"scope": scope}):
            guardar("", [], frenado=True)
            return
        nombre = self.n.cfg.scope(scope).name
        try:
            bruto = await asyncio.wait_for(
                resumir(reportes.material(nombre, datos), reportes.SISTEMA, scope), ESPERA_CLAUDE_S
            )
        except Exception:  # sin frases se queda: no se reintenta ni se gasta dos veces
            log.warning("reporte %s: sin resumen de Claude", rid, exc_info=True)
            return
        if (frases := reportes.leer_frases(bruto))[0]:
            guardar(*frases)


def _fabrica(n: Nucleo) -> Fabrica:
    if (f := n.extra.get(NOMBRE)) is None:
        f = n.extra[NOMBRE] = Fabrica(n)
    return f


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido and n.leer_json and n.ahora, "Nucleo sin ayudas de rutas"
    protegido, leer_json, ahora = n.protegido, n.leer_json, n.ahora
    f = _fabrica(n)

    def _proyecto(body: dict[str, Any]) -> str:
        scope = str(body.get("scope") or "")
        n.cfg.scope(scope)  # KeyError → 404
        return scope

    def _estado() -> dict[str, Any]:
        activos = reportes.ajustes(n.store)
        colores = {d["id"]: d["data"].get("color") for d in n.store.list("scopes")}
        docs = [{"id": d["id"], **d["data"]} for d in n.store.list(reportes.COLECCION)]
        docs.sort(key=lambda d: (str(d.get("at")), d["id"]), reverse=True)
        return {
            "proyectos": [
                {
                    "id": sid,
                    "nombre": s.name,
                    "color": colores.get(sid),
                    **{t: bool(activos.get(sid, {}).get(t)) for t in reportes.TIPOS},
                }
                for sid, s in n.cfg.scopes.items()
            ],
            "preparando": sorted(f.en_curso),
            "reportes": docs[:LISTA_MAX],
        }

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(_estado())

    @protegido(True)
    async def configurar(request: Request) -> Response:
        body = await leer_json(request)
        scope = _proyecto(body)
        tipo, activo = str(body.get("tipo")), body.get("activo")
        reportes.encender(n.store, scope, tipo, activo)  # type: ignore[arg-type]
        if activo:  # el último periodo terminado sale ya, sin esperar al lunes
            f.vacios.clear()
            f.lanzar(scope, tipo, ahora(), auto=True)
        return JSONResponse(_estado())

    @protegido(True)
    async def hacer(request: Request) -> Response:
        body = await leer_json(request)
        scope = _proyecto(body)
        if not f.lanzar(scope, str(body.get("tipo")), ahora(), auto=False):
            raise ErrorHttp(
                409, {"error": i18n.t("en curso"), "detalle": i18n.t("Ya se está preparando.")}
            )
        return JSONResponse(_estado())

    return [
        Route("/api/informes", ver),
        Route("/api/informes", hacer, methods=["POST"]),
        Route("/api/informes-ajustes", configurar, methods=["PUT"]),
    ]


async def _vuelta(n: Nucleo, ahora: datetime) -> bool:
    hecho = False
    for scope, tipos in reportes.ajustes(n.store).items():
        for tipo, activo in tipos.items():
            if activo and scope in n.cfg.scopes:
                hecho = _fabrica(n).lanzar(scope, tipo, ahora, auto=True) or hecho
    return hecho


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.reportes_ext:extension"]`."""
    return Extension(
        nombre=NOMBRE,
        rutas=rutas,
        vistas=(
            Vista(
                "reportes",
                "Reportes",
                "reportes.js",
                css=("reportes.css",),
                grupo="mas",
                icono=ICONO,
                demanda="reportes",
            ),
        ),
        estaticos=WEB,
        trabajos=[Trabajo("automaticos", _vuelta)],
        reglas=(REGLA,),
        # Encender uno gasta suscripción: solo el usuario, desde la web.
        privadas=(reportes.AJUSTES[0],),
    )
