"""Los permisos que concede el usuario desde la bandeja: su respuesta y su gestión.

- `contestar`: la respuesta a una tarjeta de `pedir_permiso` (la llama `POST /api/sesiones/<id>/
  mensajes`). Concede o no y devuelve el mensaje que recibe la sesión al reanudarse. La regla sale
  de los pasos guardados del run, nunca de lo que manda el navegador.
- `GET /api/permisos`: las reglas «siempre» con quién las pidió (la conversación) y cuándo.
- `POST /api/permisos/quitar` `{regla}`: quita una. Las ya concedidas a una conversación valen hasta
  que ésta acabe. La pantalla está en Ajustes (`ajustes-permisos.js`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n, pedir_permiso
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.permisos import reglas_nucleo
from bandeja.store import Store

Handler = Callable[[Request], Awaitable[Response]]
MOTIVO_MAX = 500


def denegaciones(
    cfg: Config, store: Store, registro: Registro, sesion: str, data: Path
) -> list[str]:
    """Las `deny` con las que corre un run de la conversación (las mismas que el runner pasa a
    `--settings`)."""
    doc = store.get("sessions", sesion)
    datos = doc["data"] if doc else {}
    repo = Path(str(datos["cwd"])) if datos.get("cwd") else None
    scope = str(datos.get("scope") or "") or None
    allow, deny = registro.permisos()
    reglas = reglas_nucleo(cfg, data, repo, scope, store, allow, deny, sesion=sesion)
    return list(reglas["deny"])


def contestar(
    store: Store,
    cfg: Config,
    registro: Registro,
    sesion: str,
    permiso: dict[str, str],
    respuestas: Sequence[dict[str, Any]],
    data: Path,
) -> str:
    """Aplica la respuesta del usuario a la petición `permiso` (`herramienta`, `regla`) y devuelve
    el mensaje con el que se reanuda la sesión. Solo concede si el botón es «Sí, esta vez» o «Sí,
    siempre» y la regla sigue valiendo (no sin acotar, no cubierta por una `deny`)."""
    regla = permiso["regla"]
    elegido = pedir_permiso.decision(respuestas)
    motivo = ""
    if elegido != "no":
        doc = store.get("sessions", sesion)
        try:
            pedir_permiso.conceder(
                store,
                sesion,
                regla,
                siempre_=elegido == "siempre",
                titulo=str(doc["data"].get("title") or "") if doc else "",
                deny=denegaciones(cfg, store, registro, sesion, data),
            )
        except pedir_permiso.PermisoInvalido as exc:
            elegido, motivo = "no", i18n.t("No se pudo conceder: {0}.").format(exc)
    elif respuestas:
        libre = str(respuestas[0].get("otra") or respuestas[0].get("nota") or "").strip()
        if libre:
            motivo = i18n.t("El usuario dice: «{0}».").format(libre[:MOTIVO_MAX])
    return pedir_permiso.mensaje_al_modelo(regla, elegido, motivo)


def rutas(
    store: Store,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse({"siempre": pedir_permiso.siempre(store)})

    @protegido(True)
    async def quitar(request: Request) -> Response:
        body = await leer_json(request)
        regla = body.get("regla")
        if not isinstance(regla, str) or not regla or len(regla) > pedir_permiso.REGLA_MAX:
            raise ValueError(i18n.t("regla debe ser el texto de una regla guardada"))
        if not pedir_permiso.quitar(store, regla):
            raise KeyError(regla)
        return JSONResponse({"siempre": pedir_permiso.siempre(store)})

    return [
        Route("/api/permisos", ver),
        Route("/api/permisos/quitar", quitar, methods=["POST"]),
    ]
