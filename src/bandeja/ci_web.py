"""Ajustes, «Comprobaciones (CI)»: las ejecuciones de GitHub Actions del repo de cada proyecto. La
web es `web/ajustes-ci.js`.

- `GET /api/ci?proyecto=<id>&refrescar=1`: los proyectos para el selector y lo de GitHub del
  elegido. Si no se puede leer, `falta` dice por qué en una frase.

Solo lectura: nada relanza ni cancela. Solo se pide a GitHub cuando alguien mira la pantalla, se
guarda un minuto y cada lectura tiene tope de tiempo. Una extensión que sirva su propia
`/api/ci` lo declara con `Extension.sirve_ci` (puede partir de `bandeja.ci.leer`) y en la web
añade o cambia bloques con `SBCI.bloque`.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import ci, git_proyectos, i18n
from bandeja.extensiones import Nucleo

Handler = Callable[[Request], Awaitable[Response]]

CACHE_S = 60
TOPE_S = 25  # pasado este tiempo, una lectura no hace más llamadas
# Lo más que pide una lectura: 1 (flujos) + 1 (runners) + 2 por flujo + 5 (estados) + 1 por
# ejecución activa = 29 llamadas. Lo que se queda fuera se dice en pantalla (`avisos`).
MAX_FLUJOS = 8
MAX_ACTIVAS = 6


def _con_tope(correr: ci.Correr, segundos: float) -> ci.Correr:
    limite = time.monotonic() + segundos

    def correr_a_tiempo(args: list[str]) -> str:
        if time.monotonic() > limite:
            raise ci.ErrorGh("lento", "timeout")
        return correr(args)

    return correr_a_tiempo


def _por_que(motivo: str, repo: str) -> str:
    if motivo == "sin_gh":
        return i18n.t("Falta GitHub CLI (`gh`) en este equipo.")
    if motivo == "sin_sesion":
        return i18n.t("Falta iniciar sesión en GitHub: ejecuta `gh auth login` en este equipo.")
    if motivo == "sin_permiso":
        return i18n.t("Tu sesión de GitHub no puede ver las ejecuciones de {0}.").format(repo)
    if motivo == "limite":
        return i18n.t("GitHub ha cortado las peticiones por un rato: prueba más tarde.")
    return i18n.t("GitHub no contesta ahora mismo: prueba en un minuto.")


def proyectos(nucleo: Nucleo) -> list[dict[str, Any]]:
    """Los proyectos con carpeta (los de la configuración), con el nombre y color de su ficha."""
    fichas = {d["id"]: d["data"] for d in nucleo.store.list("scopes")}
    lista = [
        {
            "id": sid,
            "name": str(fichas.get(sid, {}).get("name") or sc.name),
            "color": fichas.get(sid, {}).get("color"),
            "order": fichas.get(sid, {}).get("order") or 999,
        }
        for sid, sc in nucleo.cfg.scopes.items()
    ]
    return sorted(lista, key=lambda p: (p["order"], p["id"]))


def _repo(nucleo: Nucleo, sid: str) -> str | None:
    sc = nucleo.cfg.scopes[sid]
    remoto = git_proyectos.efectivo(nucleo.cfg, nucleo.store, sid).remote
    return ci.repo_de(sc.repo, remoto) if sc.repo.is_dir() else None


def _por_defecto(nucleo: Nucleo, ids: list[str]) -> str:
    """El primero con repositorio de GitHub; sin ninguno, el primero."""
    return next((sid for sid in ids if _repo(nucleo, sid)), ids[0])


def estado(nucleo: Nucleo, sid: str, correr: ci.Correr) -> dict[str, Any]:
    """Lo de GitHub de un proyecto, o `falta` con lo que impide verlo."""
    repo = _repo(nucleo, sid)
    if not repo:
        return {"repo": None, "falta": i18n.t("Este proyecto no tiene un repositorio de GitHub.")}
    correr = _con_tope(correr, TOPE_S)
    try:
        flujos = ci.flujos_de(correr, repo)
    except ci.ErrorGh as exc:
        return {"repo": repo, "falta": _por_que(exc.motivo, repo)}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"repo": repo, "falta": _por_que("otro", repo)}
    leidos = flujos[:MAX_FLUJOS]
    datos, fallos = ci.leer(correr, repo, leidos, MAX_ACTIVAS)
    out = {"repo": repo, "flujos": leidos, **datos}
    avisos = []
    if len(flujos) > len(leidos):
        texto = i18n.t("Solo se leen {0} de {1} flujos.")
        avisos.append(texto.format(len(leidos), len(flujos)))
    ahora = out.get("ahora")
    if ahora and ahora["runs_activos"] > len(ahora["detalle"]):
        texto = i18n.t("Solo se leen los trabajos de {0} de {1} ejecuciones activas.")
        avisos.append(texto.format(len(ahora["detalle"]), ahora["runs_activos"]))
    out["avisos"] = avisos
    if "ahora_error" in out:
        out["ahora_error"] = i18n.t("No se pudo leer lo que corre ahora.")
    # Sin permiso para los runners (hace falta ser admin del repo) el bloque no sale, sin más.
    if any(
        not (que == "runner" and getattr(e, "motivo", "") == "sin_permiso") for que, e in fallos
    ):
        out["error"] = i18n.t("No se pudo leer todo de GitHub.")
    return out


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.registro is not None
    if nucleo.registro.sirve_ci():
        return []
    cache: dict[str, tuple[float, dict[str, Any]]] = {}
    cerrojos: dict[str, threading.Lock] = {}

    def leer(sid: str, forzar: bool) -> dict[str, Any]:
        with cerrojos.setdefault(sid, threading.Lock()):
            previo = cache.get(sid)
            if forzar or previo is None or time.monotonic() - previo[0] > CACHE_S:
                datos = estado(nucleo, sid, ci.gh)
                previo = (time.monotonic(), datos)  # la edad cuenta desde que se leyó
                cache[sid] = previo
            return previo[1]

    @nucleo.protegido(False)
    async def ver(request: Request) -> Response:
        lista = await asyncio.to_thread(proyectos, nucleo)
        if not lista:
            falta = i18n.t("Todavía no hay proyectos: añade uno para ver sus ejecuciones.")
            return JSONResponse({"proyectos": [], "proyecto": None, "falta": falta})
        ids = [p["id"] for p in lista]
        sid = request.query_params.get("proyecto", "")
        if sid not in ids:
            sid = await asyncio.to_thread(_por_defecto, nucleo, ids)
        datos = await asyncio.to_thread(leer, sid, request.query_params.get("refrescar") == "1")
        return JSONResponse({"proyectos": lista, "proyecto": sid, **datos})

    return [Route("/api/ci", ver)]
