"""La extensión «Consumo»: en qué se va la suscripción, con un gráfico por modelo, proyecto, tipo
de tarea, quién lo puso en marcha y tarea, y el enlace a los informes semanales.

- `GET /api/uso/reparto?semana=0..3`: el reparto de una semana (`reparto.py`).
- `GET /api/consumo` y `/api/consumo/informe?semana=AAAA-Wnn`: los informes generados.

Ver la vista no gasta suscripción: solo lee este equipo, y de las conversaciones solo cuenta
tokens. El informe de cada lunes viene apagado; se enciende en la config con:

    [ext.consumo]
    informe_semanal = true

Se carga con `extensiones = ["bandeja.consumo_ext:extension"]`."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import consumo_informe as ci
from bandeja import consumo_semanal as semanal
from bandeja.extensiones import Extension, Nucleo, Trabajo, Vista
from bandeja.i18n import web as i18n_web
from bandeja.reparto import Reparto

if TYPE_CHECKING:
    from bandeja.config import Config

log = logging.getLogger("bandeja.consumo")

WEB = Path(__file__).resolve().parent / "consumo_web"
NOMBRE = "consumo"
ICONO = (
    '<circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="1.4"/>'
    '<path d="M7 2v5l3.6 3.5" fill="none" stroke="currentColor" stroke-width="1.4"/>'
)


def rutas_de(
    protegido: Callable[[bool], Callable[..., Any]],
    reparto: Reparto,
    carpeta: Callable[[], Path],
) -> list[BaseRoute]:
    """Las rutas de la vista, con el componente de los gráficos (`/consumo/graficos.js` y `.css`),
    para quien lo monte dentro de una vista suya. `carpeta()`: donde se dejan los informes."""

    def servir(fichero: Path, tipo: str) -> Callable[..., Any]:
        @protegido(False)
        async def ver(request: Request) -> Response:
            cabeceras = {"Cache-Control": "no-cache"}
            if i18n_web.propio(fichero):
                return i18n_web.respuesta(fichero, request.headers, cabeceras)
            return FileResponse(fichero, media_type=tipo, headers=cabeceras)

        return ver  # type: ignore[no-any-return]

    @protegido(False)
    async def ver_reparto(request: Request) -> Response:
        """Los transcripts se leen en segundo plano: mientras tanto, `{"calculando": true}`."""
        q = request.query_params
        semana = int(q["semana"]) if q.get("semana", "").isdigit() else 0
        try:
            espera = min(float(q.get("espera") or 0), 30.0)
        except ValueError:
            espera = 0.0
        return JSONResponse(await asyncio.to_thread(reparto.pedir, semana, None, espera))

    @protegido(False)
    async def ver_informes(request: Request) -> Response:
        """Las semanas con informe de consumo."""
        return JSONResponse(await asyncio.to_thread(ci.listado, carpeta()))

    @protegido(False)
    async def ver_informe(request: Request) -> Response:
        """La página HTML de una semana (`?semana=AAAA-Wnn`; sin ella, la última). Autocontenida:
        la política de contenido no deja cargar nada de fuera."""
        semana = request.query_params.get("semana") or ""
        html = await asyncio.to_thread(ci.pagina, semana, carpeta())
        if html is None:
            return JSONResponse({"error": "sin_informe"}, status_code=404)
        return Response(
            html,
            media_type="text/html; charset=utf-8",
            headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"},
        )

    return [
        Route("/consumo/graficos.js", servir(WEB / "graficos.js", "text/javascript")),
        Route("/consumo/graficos.css", servir(WEB / "graficos.css", "text/css")),
        Route("/api/uso/reparto", ver_reparto),
        Route("/api/consumo", ver_informes),
        Route("/api/consumo/informe", ver_informe),
    ]


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido, "Nucleo sin ayudas de rutas"
    reparto = Reparto(n.store, lambda: ci.opciones_de(n.cfg))
    return rutas_de(n.protegido, reparto, lambda: n.cfg.data_dir / ci.CARPETA)


_DE_FONDO: set[asyncio.Task[None]] = set()


async def _informe_semanal(n: Nucleo, ahora: datetime) -> bool:
    """El informe de la semana anterior, si está encendido. Va de fondo: leer tarda minutos."""
    if n.ajustes(NOMBRE).get("informe_semanal") is not True:
        return False
    semana = semanal.semana_a_publicar(ahora)
    if semana is None or not semanal.toca(n.store.get("config", semanal.DOC), semana, ahora):
        return False
    if not semanal.marcar_en_curso(n.store, semana, ahora):
        return False

    def generar() -> dict[str, Any]:
        fuente = ci.fuente_de(n.cfg)
        return ci.generar(fuente, semana, n.cfg.data_dir / ci.CARPETA)

    async def de_fondo() -> None:
        try:
            await asyncio.to_thread(semanal.correr, n.store.path, semana, generar)
        except Exception:
            log.exception("consumo %s: fallido", semana)

    tarea = asyncio.create_task(de_fondo())
    _DE_FONDO.add(tarea)
    tarea.add_done_callback(_DE_FONDO.discard)
    return True


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.consumo_ext:extension"]`."""
    return Extension(
        nombre=NOMBRE,
        rutas=rutas,
        vistas=(
            Vista(
                "consumo",
                "Consumo",
                "consumo.js",
                grupo="mas",
                icono=ICONO,
                demanda="consumo",
            ),
        ),
        estaticos=WEB,
        trabajos=[Trabajo("informe-semanal", _informe_semanal)],
    )
