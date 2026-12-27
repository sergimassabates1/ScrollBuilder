"""Conectar un móvil con un QR.

El QR lleva `https://<host>/movil#<código>`. El código es una llave de entrada:

- aleatorio (`secrets.token_urlsafe(32)`), y aquí solo se guarda su hash, en memoria (un reinicio
  lo anula);
- caduca a los 10 minutos, vale una sola vez y crear otro anula el anterior;
- solo lo crea una sesión con login y CSRF (`bandeja movil` entra con la contraseña, como la web);
- va en el fragmento de la dirección, que el navegador no manda al servidor: la página lo borra y lo
  canjea con un POST. Nunca se escribe en el log ni en el store.

El host sale del acceso activo y comprobado (`Acceso.host_movil`), nunca de la petición.

- `GET /movil`: la página que canjea (sin sesión).
- `POST /movil/canje`: `{codigo}`; si vale, abre una sesión normal, como el login.
- `GET /api/movil`: el host, cuándo caduca el código pendiente y el último móvil conectado.
- `POST /api/movil`: crea un código y devuelve su dirección y su QR.
- `POST /api/movil/visto`: `{id}`, quita el aviso de «se ha conectado un móvil».
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import segno
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n
from bandeja.acceso import Acceso
from bandeja.auth import clave_ip, ip_cliente
from bandeja.extensiones import ErrorHttp

log = logging.getLogger("bandeja.movil")

Handler = Callable[[Request], Awaitable[Response]]

CADUCA_S = 600
CUERPO_MAX = 1024  # `{"codigo": …}` no llega a 100 bytes
FALLOS_MAX = 5  # por dirección IP
FALLOS_GLOBAL_MAX = 20
VENTANA_S = 900
SIN_RASTRO = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
NO_VALE = "Este código ya no vale."
DEMASIADOS = "Demasiados intentos con códigos que no valen. Escanea un QR nuevo."
SIN_ACCESO = (
    "Primero activa un acceso desde fuera (Ajustes → Acceso; lo más fácil es Tailscale) y espera "
    "a que salga como activo."
)


def _hash(codigo: str) -> bytes:
    return hashlib.sha256(codigo.encode("utf-8", "replace")).digest()


class Movil:
    """El código pendiente (como mucho uno), los intentos fallidos y el último canje."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._candado = threading.Lock()
        self._codigo: tuple[bytes, float] | None = None  # (hash, caduca)
        self._fallos: list[tuple[float, str]] = []
        self._conectado: dict[str, Any] | None = None

    def crear(self) -> tuple[str, float]:
        """Un código nuevo (anula el anterior) y cuándo caduca."""
        codigo = secrets.token_urlsafe(32)
        with self._candado:
            caduca = self._clock() + CADUCA_S
            self._codigo = (_hash(codigo), caduca)
        return codigo, caduca

    def canjear(self, codigo: str, ip: str, aparato: str = "") -> str:
        """`ok`, `mal` o `bloqueado`. Todo bajo el candado: de dos canjes a la vez, entra uno.

        El código se compara antes de mirar el límite, que solo cuenta para los fallos: con 256
        bits no se adivina probando, y así nadie de fuera deja sin efecto el código bueno."""
        with self._candado:
            ahora = self._clock()
            pendiente = self._codigo
            if (
                pendiente is not None
                and ahora < pendiente[1]
                and hmac.compare_digest(_hash(codigo), pendiente[0])
            ):
                self._codigo = None
                self._conectado = {"id": secrets.token_hex(8), "at": ahora, "aparato": aparato}
                return "ok"
            origen = clave_ip(ip)
            self._fallos = [(t, i) for t, i in self._fallos if ahora - t < VENTANA_S]
            if (
                len(self._fallos) >= FALLOS_GLOBAL_MAX
                or sum(i == origen for _, i in self._fallos) >= FALLOS_MAX
            ):
                return "bloqueado"
            self._fallos.append((ahora, origen))
            return "mal"

    def estado(self) -> dict[str, Any]:
        with self._candado:
            pendiente = self._codigo
            quedan = pendiente[1] - self._clock() if pendiente else 0
            return {
                "quedan": int(quedan) if quedan > 0 else None,
                "conectado": dict(self._conectado) if self._conectado else None,
            }

    def visto(self, aviso: str) -> None:
        with self._candado:
            if self._conectado and self._conectado["id"] == aviso:
                self._conectado = None


def url_movil(host: str, codigo: str) -> str:
    return f"https://{host}/movil#{codigo}"


def qr_svg(url: str) -> str:
    """El QR como `data:` SVG (la CSP admite `img-src data:`): negro sobre blanco en los dos
    temas, con su margen, para que la cámara lo lea."""
    uri: str = segno.make(url, micro=False).svg_data_uri(
        scale=5, border=4, dark="#000", light="#fff"
    )
    return uri


def aparato_de(agente: str) -> str:
    for marca in ("iPhone", "iPad", "Android"):
        if marca in agente:
            return marca
    return ""


def rutas(
    movil: Movil,
    acceso: Acceso,
    *,
    pagina: Path,
    abrir_sesion: Callable[[Request], Response],
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    async def ver_pagina(request: Request) -> Response:
        return FileResponse(pagina, media_type="text/html", headers=SIN_RASTRO)

    def _no(status: int, error: str) -> Response:
        return JSONResponse({"error": error}, status_code=status, headers=SIN_RASTRO)

    async def canjear(request: Request) -> Response:
        # Solo JSON: un formulario de otra web no puede mandarlo sin pedir permiso antes (CORS).
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return _no(400, i18n.t(NO_VALE))
        # Sin sesión: se lee con tope, y un JSON roto o muy anidado es un 400, no un fallo.
        cuerpo = bytearray()
        async for trozo in request.stream():
            cuerpo += trozo
            if len(cuerpo) > CUERPO_MAX:
                return _no(400, i18n.t(NO_VALE))
        try:
            datos = json.loads(cuerpo)
        except (ValueError, RecursionError):
            return _no(400, i18n.t(NO_VALE))
        codigo = datos.get("codigo") if isinstance(datos, dict) else None
        ip = ip_cliente(request.headers, request.client.host if request.client else "?")
        aparato = aparato_de(request.headers.get("user-agent", ""))
        res = movil.canjear(codigo if isinstance(codigo, str) else "", ip, aparato)
        if res != "ok":
            log.warning(i18n.t("canje de un código de móvil rechazado (%s)"), res)
            return _no(429, i18n.t(DEMASIADOS)) if res == "bloqueado" else _no(401, i18n.t(NO_VALE))
        log.info(i18n.t("móvil conectado con un código"))
        resp = abrir_sesion(request)
        resp.headers.update(SIN_RASTRO)
        conectado = movil.estado()["conectado"]
        if conectado:  # el propio móvil no necesita el aviso
            resp.headers["x-movil-aviso"] = conectado["id"]
        return resp

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse({"host": acceso.host_movil(), **movil.estado()}, headers=SIN_RASTRO)

    @protegido(True)
    async def crear(request: Request) -> Response:
        # Con `X-Cid` la respuesta (que lleva el código) se guardaría en el store: no se admite.
        if request.headers.get("x-cid"):
            raise ValueError(i18n.t("esta acción no se reenvía"))
        host = acceso.host_movil()
        if host is None:
            raise ErrorHttp(400, {"error": i18n.t("sin acceso"), "detalle": i18n.t(SIN_ACCESO)})
        codigo, _ = movil.crear()
        url = url_movil(host, codigo)
        return JSONResponse(
            {"url": url, "qr": qr_svg(url), "quedan": CADUCA_S, "host": host}, headers=SIN_RASTRO
        )

    @protegido(True)
    async def visto(request: Request) -> Response:
        movil.visto(str((await leer_json(request)).get("id") or ""))
        return JSONResponse({"ok": True})

    return [
        Route("/movil", ver_pagina),
        Route("/movil/canje", canjear, methods=["POST"]),
        Route("/api/movil", ver),
        Route("/api/movil", crear, methods=["POST"]),
        Route("/api/movil/visto", visto, methods=["POST"]),
    ]
