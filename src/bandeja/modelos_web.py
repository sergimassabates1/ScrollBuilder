"""Rutas de Ajustes: «Modelos por tipo de tarea» de la bandeja.

Van aparte de `app.py`, como las de Aprendizajes; la vista es `web/ajustes-modelos.js`.

- `GET /api/modelos`: los tipos con su nombre y ayuda, los modelos con su peso, lo guardado
  (`porDefecto`), la propuesta inicial y la versión.
  `proyectos` lo escribe `proyectos_web.py`.
- `GET /api/modelos/catalogo`: los modelos que se pueden elegir en una conversación, agrupados por
  proveedor y con su acceso (`suscripcion`, `api` o `local`). `?refrescar=1` salta la caché.
- `PUT /api/modelos`: `{if_version, …}` con `orden: {tipo: [principal, secundaria]}` (la vista),
  `cambios: {tipo: modelo}` (solo el de Claude) o `quitarProyectos: true`; devuelve lo que el GET.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import codex, i18n, modelos, opencode, pareto
from bandeja.store import Store

Handler = Callable[[Request], Awaitable[Response]]


def vista(store: Store) -> dict[str, Any]:
    cfg = modelos.leer(store)
    return {
        "tipos": [
            {"id": t, **{k: i18n.t(v) for k, v in d.items() if k != "defecto"}}
            for t, d in modelos.TIPOS.items()
        ],
        "modelos": [{"id": m, **d} for m, d in modelos.MODELOS.items()],
        "orden": modelos.orden(cfg),
        "codexTipos": list(modelos.TIPOS_CODEX),
        "porDefecto": cfg["porDefecto"],
        "propuesta": modelos.POR_DEFECTO,
        "proyectos": cfg["proyectos"],  # solo lectura aquí: lo escribe `proyectos_web`
        # La lista de OpenCode de cada tipo (efectiva), de dónde sale y los últimos cambios
        "cadenas": cfg["cadenas"],
        "cadenasPropias": cfg["cadenasPropias"],
        "propuestaCadenas": modelos.PROPUESTA_CADENAS,
        "historial": cfg["historial"],
        "version": cfg["version"],
    }


# Cómo se paga cada proveedor de OpenCode (los locales son `local`).
ACCESO = {"opencode-go": "suscripcion", "opencode": "api"}


def _grupo(
    pid: str, acceso: str, lista: list[dict[str, str]], nota: str = "", nombre: str = ""
) -> dict[str, Any]:
    return {
        "id": pid,
        "nombre": nombre or opencode.nombre_proveedor(pid),
        "acceso": acceso,
        "nota": nota,
        "modelos": lista,
        "destacados": pareto.destacados([m["ref"] for m in lista]),  # lo que Ajustes enseña primero
    }


def _detalle(m: dict[str, Any]) -> str:
    if m["proveedor"] in opencode.LOCALES:
        return ""
    if m["gratis"]:
        return "gratis"
    if m["proveedor"] == "opencode" and m["entradaUsd"] is not None:
        return f"{m['entradaUsd']:g} / {m['salidaUsd'] or 0:g} $ por M"
    return ""


ESPERA_CATALOGO_S = 3


def catalogo_de_chat(
    claude: Sequence[str],
    claves: opencode.Claves,
    catalogo: opencode.Catalogo,
    *,
    refrescar: bool = False,
) -> dict[str, Any]:
    """Los grupos del selector: solo se ofrece lo que se puede usar ahora; lo que no, con su
    motivo en `nota`. Un proveedor sin clave o apagado no tumba a los demás."""
    propios = [
        {"ref": m, "nombre": str(modelos.MODELOS.get(m, {}).get("nombre") or m), "detalle": ""}
        for m in claude
        if not codex.es_externo(m)
    ]
    grupos = [_grupo("claude", "suscripcion", propios, nombre="Claude")]
    instalado = opencode.binario() is not None
    # Se preguntan a la vez y con tope: uno que no contesta no deja el selector en blanco.
    hilos = ThreadPoolExecutor(max_workers=4)
    pedidos = {
        pid: hilos.submit(catalogo.modelos, pid, refrescar=refrescar)
        for pid in (*opencode.PROVEEDORES, *opencode.LOCALES)
        if instalado
    }
    cx = codex.estado()
    de_codex = hilos.submit(codex.modelos, refrescar=refrescar) if cx["sesion"] else None
    wait([*pedidos.values(), *([de_codex] if de_codex else [])], timeout=ESPERA_CATALOGO_S)
    hilos.shutdown(wait=False)  # el lento acaba solo y deja la caché llena
    for pid in (*opencode.PROVEEDORES, *opencode.LOCALES):
        acceso = ACCESO.get(pid, "local")
        clave = bool(claves.proveedor(pid).get("clave")) if pid in opencode.PROVEEDORES else False
        nota = ""
        lista: list[dict[str, Any]] = []
        if not instalado:
            nota = i18n.t("Falta OpenCode en el PC (npm i -g opencode-ai).")
        elif pid == "opencode-go" and not clave:
            nota = i18n.t("Sin conectar: pon la clave en Integraciones.")
        else:
            try:
                if not pedidos[pid].done():
                    raise OSError("tarda demasiado")
                lista = pedidos[pid].result()
            except OSError:
                nota = (
                    i18n.t("No está abierto en este equipo.")
                    if pid in opencode.LOCALES
                    else i18n.t("No se pudo leer su lista de modelos.")
                )
            else:
                if pid == "opencode" and not clave:
                    lista = [m for m in lista if m["gratis"]]
                    nota = i18n.t("Sin clave: solo los gratis.")
                elif pid in opencode.LOCALES and not lista:
                    nota = i18n.t("Abierto, pero sin ningún modelo de chat cargado.")
        grupos.append(
            _grupo(
                pid,
                acceso,
                [{"ref": m["ref"], "nombre": m["nombre"], "detalle": _detalle(m)} for m in lista],
                nota,
            )
        )
    suyos: list[dict[str, str]] = []
    if de_codex:  # con sesión: el de por defecto siempre; el resto, si el CLI ya contestó
        listos = de_codex.result() if de_codex.done() else []
        listos = listos or [{"ref": codex.POR_DEFECTO, "nombre": i18n.t("Modelo por defecto")}]
        suyos = [{"ref": m["ref"], "nombre": m["nombre"], "detalle": ""} for m in listos]
    nota = ""
    if not cx["sesion"]:
        nota = i18n.t("Sin sesión: ejecuta `codex login` en la terminal del PC.")
    elif cx["claveApi"]:
        nota = i18n.t(
            "Con clave de API se cobra por uso: entra con `codex login` y tu suscripción."
        )
    if cx["instalado"]:
        grupos.insert(1, _grupo(codex.PROVEEDOR, "suscripcion", suyos, nota, nombre="Codex"))
    orden = {"suscripcion": 0, "api": 1, "local": 2}
    return {"grupos": sorted(grupos, key=lambda g: orden[g["acceso"]])}


def rutas(
    store: Store,
    *,
    claude: Sequence[str],
    claves: opencode.Claves,
    catalogo: opencode.Catalogo,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    version: Callable[[dict[str, Any]], int],
) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(vista(store))

    @protegido(True)
    async def poner(request: Request) -> Response:
        body = await leer_json(request)
        v = version(body)
        if body.get("quitarProyectos") is True:
            modelos.quitar_proyectos(store, v, by=modelos.QUIEN)
        elif isinstance(body.get("orden"), dict):
            modelos.guardar_orden(store, body["orden"], v, by=modelos.QUIEN)
        elif isinstance(body.get("cambios"), dict):
            modelos.guardar(store, body["cambios"], if_version=v, by=modelos.QUIEN)
        else:
            raise ValueError(i18n.t("falta orden o cambios"))
        return JSONResponse(vista(store))

    @protegido(False)
    async def elegibles(request: Request) -> Response:
        refrescar = request.query_params.get("refrescar") == "1"
        return JSONResponse(
            await asyncio.to_thread(catalogo_de_chat, claude, claves, catalogo, refrescar=refrescar)
        )

    return [
        Route("/api/modelos/catalogo", elegibles),
        Route("/api/modelos", ver),
        Route("/api/modelos", poner, methods=["PUT"]),
    ]
