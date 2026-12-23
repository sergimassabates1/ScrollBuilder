"""El plugin de serie «Reuniones»: grabar con el PC o con el móvil y leer lo que se dijo.

- `GET  /api/reunion/estado?desde=N`: si hay una reunión grabándose (con sus frases nuevas desde la
  N, los niveles de audio y la fase), si el PC puede capturar audio y cómo van los modelos de voces.
- `POST /api/reunion/iniciar` `{modo: "remota"|"presencial"|"movil", idioma: "auto"|"es"|…}`:
  «remota» y «presencial» las graba el PC; «movil», el navegador que la empieza.
- `POST /api/reunion/audio?id=&desde=N`: un trozo de ese navegador (PCM de 16 bits, 16 kHz, mono)
  que empieza en la muestra N. Contesta `{total}`; 409 con `total` si falta uno; 410 si ya acabó.
- `POST /api/reunion/parar?id=`: termina (con `id`, solo si es esa; si no, 409);
  el trabajo de después (voces, título y resumen) sigue solo.
- `GET  /api/reuniones?q=`: la lista, la última primero; `q` busca también en lo que se dijo.
- `GET|PATCH|DELETE /api/reuniones/{id}`: la reunión con su texto para copiar; PATCH
  `{titulo?, hablantes?: {p1: "Marta"}}` renombra; DELETE la borra con su audio.
- `POST /api/reuniones/{id}/resumen`: vuelve a pedir a Haiku el título y el resumen.

Todas con el login y el CSRF de la Bandeja. La web está en `reunion_web/`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Vista
from bandeja.reunion import COLECCION, TROZO_MAX, ErrorReunion, Reuniones

if TYPE_CHECKING:
    from bandeja.config import Config

Handler = Callable[[Request], Awaitable[Response]]
WEB = Path(__file__).resolve().parent / "reunion_web"
ICONO = (
    '<rect x="5" y="1.5" width="4" height="7" rx="2" fill="none" stroke="currentColor" '
    'stroke-width="1.4"/><path d="M2.5 7a4.5 4.5 0 0 0 9 0M7 11.5V13" fill="none" '
    'stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>'
)


def servicio(n: Nucleo) -> Reuniones:
    s = n.extra.get("reuniones")
    if s is None:
        voz = n.extra.get("voz")
        claude = getattr(n.runner, "claude_bin", "claude")
        s = Reuniones(
            n.store,
            n.cfg.data_dir,
            (lambda: voz.actual()) if voz is not None else (lambda: None),
            claude,
            conservar_audio=bool(n.ajustes("reunion").get("conservar_audio", False)),
        )
        n.extra["reuniones"] = s
    return s


def _http(exc: ErrorReunion) -> ErrorHttp:
    return ErrorHttp(exc.status, {"error": exc.detalle, "detalle": exc.detalle, **exc.datos})


def rutas(n: Nucleo) -> list[Route]:
    assert n.protegido is not None and n.leer_json is not None
    protegido, leer_json = n.protegido, n.leer_json
    reuniones = servicio(n)

    def uno(fn: Callable[[Request], Any]) -> Handler:
        async def h(request: Request) -> Response:
            try:
                return JSONResponse(await asyncio.to_thread(fn, request))
            except ErrorReunion as exc:
                raise _http(exc) from exc

        return h

    async def iniciar(request: Request) -> Response:
        cuerpo = await leer_json(request)
        modo, idioma = str(cuerpo.get("modo") or "remota"), str(cuerpo.get("idioma") or "auto")
        try:
            return JSONResponse(await asyncio.to_thread(reuniones.iniciar, modo, idioma))
        except ErrorReunion as exc:
            raise _http(exc) from exc

    async def audio(request: Request) -> Response:
        desde = request.query_params.get("desde") or ""
        if not (desde.isascii() and desde.isdigit() and len(desde) < 12):
            raise ValueError(i18n.t("`desde` es el número de la primera muestra"))
        pcm = bytearray()
        try:
            async for trozo in request.stream():
                pcm += trozo
                if len(pcm) > TROZO_MAX:
                    raise ErrorHttp(
                        413, {"error": "grande", "detalle": i18n.t("El trozo es demasiado largo")}
                    )
        except ClientDisconnect:  # mala cobertura: el navegador lo repite
            return Response(status_code=400)
        id = request.query_params.get("id") or ""
        try:
            r = await asyncio.to_thread(reuniones.audio, id, int(desde), bytes(pcm))
        except ErrorReunion as exc:
            raise _http(exc) from exc
        return JSONResponse(r)

    async def renombrar(request: Request) -> Response:
        cuerpo = await leer_json(request)
        hablantes = cuerpo.get("hablantes")
        titulo = cuerpo.get("titulo")
        if titulo is not None and not isinstance(titulo, str):
            raise ValueError(i18n.t("el título es un texto"))
        if hablantes is not None and not isinstance(hablantes, dict):
            raise ValueError(i18n.t("`hablantes` es {id: nombre}"))
        return JSONResponse(
            await asyncio.to_thread(
                reuniones.renombrar, request.path_params["id"], titulo, hablantes
            )
        )

    def estado(request: Request) -> Any:
        try:
            desde = max(0, int(request.query_params.get("desde") or 0))
        except ValueError:
            desde = 0
        return reuniones.estado(desde)

    def listar(request: Request) -> Any:
        return reuniones.listar((request.query_params.get("q") or "")[:200])

    def borrar(request: Request) -> Any:
        reuniones.borrar(request.path_params["id"])
        return {"ok": True}

    return [
        Route("/api/reunion/estado", protegido(False)(uno(estado))),
        Route("/api/reunion/iniciar", protegido(True)(iniciar), methods=["POST"]),
        Route("/api/reunion/audio", protegido(True)(audio), methods=["POST"]),
        Route(
            "/api/reunion/parar",
            protegido(True)(uno(lambda r: reuniones.parar(r.query_params.get("id") or ""))),
            methods=["POST"],
        ),
        Route(
            "/api/reuniones",
            protegido(False)(uno(listar)),
        ),
        Route(
            "/api/reuniones/{id}",
            protegido(False)(uno(lambda r: reuniones.ver(r.path_params["id"]))),
        ),
        Route("/api/reuniones/{id}", protegido(True)(renombrar), methods=["PATCH"]),
        Route("/api/reuniones/{id}", protegido(True)(uno(borrar)), methods=["DELETE"]),
        Route(
            "/api/reuniones/{id}/resumen",
            protegido(True)(uno(lambda r: reuniones.regenerar_resumen(r.path_params["id"]))),
            methods=["POST"],
        ),
    ]


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.reunion_ext:extension"]`."""
    creado: list[Reuniones] = []

    def _rutas(n: Nucleo) -> list[Route]:
        r = rutas(n)
        creado.append(servicio(n))
        return r

    async def _al_arrancar(_: Nucleo) -> None:
        # El `Nucleo` del arranque no es el de las rutas: se usa el servicio que ellas crearon,
        # el que lleva el gestor de voz.
        for s in creado:
            await asyncio.to_thread(s.recuperar)

    def _ocupada() -> str | None:
        for s in creado:
            if s.curso is not None and s.curso.parar.is_set():
                return i18n.t("Se está guardando una reunión. Prueba en unos minutos.")
            if s.curso is not None:
                return i18n.t("Hay una reunión grabándose. Párala antes de apagar el plugin.")
        return None

    return Extension(
        nombre="reunion",
        rutas=_rutas,
        vistas=(
            Vista(
                "reunion",
                "Graba Reuniones",
                "reunion.js",
                css=("reunion.css",),
                icono=ICONO,
                plugin="Graba la reunión y llévate quién dijo qué y el resumen.",
            ),
        ),
        estaticos=WEB,
        colecciones=(COLECCION,),
        privadas=(COLECCION,),  # voces de terceros: `bandeja tablero` no las toca
        al_arrancar=_al_arrancar,
        ocupada=_ocupada,
    )
