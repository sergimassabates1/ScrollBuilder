"""La parte web del idioma (ADR-045): servir traducidos los ficheros del paquete y cambiarlo."""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import tomllib
from collections.abc import Awaitable, Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from bandeja import i18n
from bandeja import proyectos as proyectos_
from bandeja.config import Config

PAQUETE = Path(__file__).resolve().parents[1]
TIPOS = {".js": "text/javascript", ".html": "text/html"}
Handler = Callable[[Request], Awaitable[Response]]


def propio(fichero: Path) -> bool:
    """Solo se traducen los ficheros del paquete: los de una extensión propia salen como están."""
    return (
        i18n.idioma() != "es"
        and fichero.suffix in TIPOS
        and fichero.resolve().is_relative_to(PAQUETE)
        and not fichero.name.startswith(("xterm", "addon-"))
    )


@lru_cache(maxsize=256)
def _traducido(fichero: Path, mtime: int, sello: str) -> bytes:
    return i18n.traducir(fichero).encode()


def respuesta(fichero: Path, cabeceras: Headers, extra: dict[str, str] | None = None) -> Response:
    cuerpo = _traducido(fichero, fichero.stat().st_mtime_ns, i18n.sello())
    etag = f'"{hashlib.sha256(cuerpo).hexdigest()[:16]}"'
    cab = {"etag": etag, **(extra or {})}
    if cabeceras.get("if-none-match") == etag:
        return Response(status_code=304, headers=cab)
    return Response(cuerpo, media_type=TIPOS[fichero.suffix], headers=cab)


class Estaticos(StaticFiles):
    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        if status_code == 200 and propio(Path(full_path)):
            return respuesta(Path(full_path), Headers(scope=scope))
        return super().file_response(full_path, stat_result, scope, status_code)


def guardar(ruta: Path, idioma: str) -> None:
    """Deja `idioma = "…"` en el TOML de la persona sin tocar lo demás."""
    texto = ruta.read_text(encoding="utf-8") if ruta.exists() else ""
    linea = f'idioma = "{idioma}"'
    # La clave es de la raíz: va antes de la primera tabla (`[proyectos.x]`).
    tabla = re.search(r"(?m)^\[", texto)
    corte = tabla.start() if tabla else len(texto)
    raiz, resto = texto[:corte], texto[corte:]
    raiz, cambios = re.subn(r"(?m)^idioma[ \t]*=.*$", linea, raiz)
    nuevo = raiz + resto if cambios else f"{linea}\n{texto}"
    tomllib.loads(nuevo)
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = ruta.with_name(f"{ruta.name}.{os.getpid()}.tmp")
    tmp.write_text(nuevo, encoding="utf-8")
    tmp.chmod(ruta.stat().st_mode if ruta.exists() else 0o600)
    tmp.replace(ruta.resolve())


def rutas(
    cfg: Config,
    config_ruta: Path | None,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    @protegido(True)
    async def cambiar(request: Request) -> Response:
        nuevo = (await leer_json(request)).get("idioma")
        if nuevo not in i18n.IDIOMAS:
            raise ValueError("idioma: es o en")
        if config_ruta is None or not proyectos_.editable(config_ruta):
            return JSONResponse(
                {"error": i18n.t("Esta instalación no permite cambiarlo desde la web.")},
                status_code=409,
            )
        await asyncio.to_thread(guardar, config_ruta, nuevo)
        cfg.idioma = nuevo
        i18n.fijar(nuevo)
        return JSONResponse({"idioma": nuevo})

    return [Route("/api/idioma", cambiar, methods=["POST"])]
