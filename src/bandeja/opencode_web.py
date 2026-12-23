"""Rutas de Ajustes, bloque «Desarrollo con OpenCode»; las claves se
ponen en Integraciones y el orden, en `web/ajustes-modelos.js` (`PUT /api/modelos`).

- `GET /api/opencode`: el estado de Codex (`codex.estado`), si `opencode` está instalado, qué
  proveedores tienen clave, los modelos de
  cada uno (la lista pública de OpenCode, en vivo), la cadena de cada tipo, los modelos agotados y,
  con clave de Go, el uso de su bolsa (5 h, semana y mes). `?refrescar=1` salta la caché.
- `PUT /api/opencode/cadenas`: `{if_version, cadenas: {tipo: [proveedor/modelo]}}` (la versión es
  la de `config/modelos`, donde viven); devuelve lo mismo que el GET.
- `POST /api/opencode/liberar`: `{modelo}` saca un modelo de la lista de agotados.
- `PUT /api/opencode/claves/{proveedor}`: `{clave}` guarda la clave (vacía, la borra); nunca vuelve
  a la web, solo si hay una (`clave: true`).
- `POST /api/opencode/probar/{proveedor}`: una llamada mínima con la clave guardada (la de Go no
  gasta; la de Zen pide un token) y apunta el resultado. Devuelve `{ok, detalle}`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import codex, i18n, modelos, opencode
from bandeja.store import Store

Handler = Callable[[Request], Awaitable[Response]]


def vista(
    store: Store,
    claves: opencode.Claves,
    catalogo: opencode.Catalogo,
    estado: Path | None,
    *,
    refrescar: bool = False,
) -> dict[str, Any]:
    cfg = modelos.leer(store)
    proveedores: list[dict[str, Any]] = []
    todos: dict[str, list[dict[str, Any]]] = {}
    for pid, datos in opencode.PROVEEDORES.items():
        conf = claves.proveedor(pid)
        fila: dict[str, Any] = {
            "id": pid,
            "nombre": datos["nombre"],
            "conectado": bool(conf.get("clave")) and not conf.get("error"),
            "clave": bool(conf.get("clave")),
        }
        try:
            todos[pid] = catalogo.modelos(pid, refrescar=refrescar)
        except OSError as exc:
            todos[pid] = []
            fila["errorModelos"] = str(exc)
        if pid == "opencode-go" and conf.get("clave"):
            try:
                fila["uso"] = opencode.uso_go(str(conf["clave"]))
            except ValueError as exc:
                fila["errorUso"] = str(exc)
        proveedores.append(fila)
    for pid in opencode.LOCALES:  # los de este equipo: sin clave, con lo que sirvan ahora
        try:
            todos[pid] = catalogo.modelos(pid)
        except OSError:
            todos[pid] = []
        proveedores.append(
            {"id": pid, "nombre": opencode.nombre_proveedor(pid), "local": True,
             "conectado": bool(todos[pid]), "clave": False}
        )  # fmt: skip
    agotados: dict[str, Any] = {}
    if estado:
        apartados = opencode.Agotados(estado / "agotados.json")
        codex.liberar_tras_login(apartados)
        agotados = apartados.activos()
    estado_codex = codex.estado(refrescar=refrescar)
    if estado_codex["instalado"]:
        todos[codex.PROVEEDOR] = codex.modelos(refrescar=refrescar)
    return {
        "codex": estado_codex,
        "codexTipos": list(modelos.TIPOS_CODEX),
        "instalado": opencode.binario() is not None,
        "proveedores": proveedores,
        "modelos": todos,
        "cadenas": cfg["cadenas"],
        "tipos": [{"id": t, "nombre": d["nombre"]} for t, d in modelos.TIPOS.items()],
        "agotados": agotados,
        "version": cfg["version"],
    }


def rutas(
    store: Store,
    claves: opencode.Claves,
    estado: Path | None,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    version: Callable[[dict[str, Any]], int],
    catalogo: opencode.Catalogo | None = None,
) -> list[Route]:
    cat = catalogo or opencode.Catalogo()

    def _ver(refrescar: bool = False) -> dict[str, Any]:
        return vista(store, claves, cat, estado, refrescar=refrescar)

    @protegido(False)
    async def ver(request: Request) -> Response:
        refrescar = request.query_params.get("refrescar") == "1"
        return JSONResponse(await asyncio.to_thread(_ver, refrescar))

    @protegido(True)
    async def cadenas(request: Request) -> Response:
        body = await leer_json(request)
        nuevas = body.get("cadenas")
        if not isinstance(nuevas, dict):
            raise ValueError(i18n.t("faltan las cadenas"))
        modelos.guardar_cadenas(store, nuevas, if_version=version(body), by=modelos.QUIEN)
        return JSONResponse(await asyncio.to_thread(_ver))

    @protegido(True)
    async def liberar(request: Request) -> Response:
        body = await leer_json(request)
        ref = str(body.get("modelo") or "")
        if not codex.es_codex(ref):
            opencode.partir(ref)
        if estado:
            opencode.Agotados(estado / "agotados.json").liberar(ref)
        return JSONResponse(await asyncio.to_thread(_ver))

    def _proveedor(request: Request) -> str:
        pid = str(request.path_params["id"])
        if pid not in opencode.PROVEEDORES:
            raise KeyError(pid)
        return pid

    @protegido(True)
    async def guardar_clave(request: Request) -> Response:
        pid = _proveedor(request)
        body = await leer_json(request)
        clave = body.get("clave")
        if not isinstance(clave, str):
            raise ValueError(i18n.t("falta la clave"))
        await asyncio.to_thread(claves.guardar, pid, clave)
        return JSONResponse(await asyncio.to_thread(_ver))

    @protegido(True)
    async def probar(request: Request) -> Response:
        pid = _proveedor(request)
        clave = str(claves.proveedor(pid).get("clave") or "")
        if not clave:
            raise ValueError(i18n.t("no hay clave guardada: pégala y guárdala antes de probar"))
        try:
            detalle = await asyncio.to_thread(opencode.probar, pid, clave)
            error = None
        except ValueError as exc:
            detalle, error = str(exc), str(exc)
        await asyncio.to_thread(claves.marcar_prueba, pid, error)
        return JSONResponse({"ok": error is None, "detalle": detalle})

    return [
        Route("/api/opencode", ver),
        Route("/api/opencode/claves/{id}", guardar_clave, methods=["PUT"]),
        Route("/api/opencode/probar/{id}", probar, methods=["POST"]),
        Route("/api/opencode/cadenas", cadenas, methods=["PUT"]),
        Route("/api/opencode/liberar", liberar, methods=["POST"]),
    ]
