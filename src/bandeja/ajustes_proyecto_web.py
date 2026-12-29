"""Rutas de «Ajustes, Por proyecto»: lo que cada proyecto decide por su cuenta. La web es
`web/ajustes-proyecto.js`. Cada bloque escribe donde ya vive el dato:

- identidad visual: el texto que describe el estilo del proyecto y sus imágenes de referencia, en
  `scopes/<id>.identidad` (`{texto, imagenes: [{id, pie}]}`; las imágenes son adjuntos). Si el repo
  tiene un `DESIGN.md`, se ofrece como punto de partida.
- origen, tipo y «unido a» (`proyecto_nuevo`): `scopes/<id>.{origen, tipo, unidoA}`;
  la idea, en la `descripcion` de la bienvenida.
- permisos de git y gh: override en `config/git` del store (`git_proyectos`), encima de la config;
  vale desde el siguiente run. La web nunca escribe el fichero de configuración.

- `GET /api/proyectos`: la lista para el selector.
- `GET /api/proyectos/<id>`: todo lo del proyecto y las versiones.
- `PUT /api/proyectos/<id>/identidad`: `{if_version, cambios: {texto?, imagenes?}}`.
- `PUT /api/proyectos/<id>/ficha`: `{if_version, cambios: {origen?, tipo?, unidoA?, idea?}}`;
  `if_version` es `versiones.scope`; `unidoA: null` lo suelta e `idea: null` la quita.
- `PUT /api/proyectos/<id>/git`: `{if_version, cambios: {push?, pr?, merge?, remote?}}`.

Todas piden la sesión de la web (y el CSRF para escribir), y `bandeja tablero` no escribe
`config/git`: una conversación de Claude no se cambia sus propios permisos. Una extensión añade sus
datos con `Extension.ajustes_proyecto` y sus bloques en la web con `SBPP.bloque`.
"""

from __future__ import annotations

import asyncio
import re
import subprocess
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import bienvenida, git_proyectos, i18n, proyecto_nuevo
from bandeja.adjuntos import IMAGENES, Adjuntos
from bandeja.config import Config
from bandeja.extensiones import AjustesProyecto, Nucleo
from bandeja.proyecto_nuevo import marca, web_marca
from bandeja.store import Doc

Handler = Callable[[Request], Awaitable[Response]]

IDENTIDAD_TEXTO_MAX = 8000
IDENTIDAD_IMAGENES_MAX = 12
IDENTIDAD_PIE_MAX = 120
DESIGN_MD = ("DESIGN.md", "docs/DESIGN.md", "bandeja/DESIGN.md")  # dónde puede vivir en el repo
_GITHUB = re.compile(
    r"^(?:git@github\.com:|https://(?:[^/@]+@)?github\.com/|ssh://git@github\.com/)"
    r"(?P<repo>[\w.-]+/[\w.-]+?)(?:\.git)?/?$"
)


def url_de_github(remoto: str) -> str | None:
    """`git@github.com:o/r.git` o `https://github.com/o/r` → `https://github.com/o/r`."""
    m = _GITHUB.match(remoto.strip())
    return f"https://github.com/{m['repo']}" if m else None


def _repo_url(repo: Path, remoto: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "config", "--get", f"remote.{remoto}.url"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return url_de_github(r.stdout) if r.returncode == 0 else None


def entero(body: dict[str, Any], clave: str) -> int:
    v = body.get(clave)
    if not isinstance(v, int) or isinstance(v, bool):
        raise ValueError(i18n.t("falta {0}").format(clave))
    return v


def cambios_de(body: dict[str, Any], permitidos: tuple[str, ...]) -> dict[str, Any]:
    cambios = body.get("cambios")
    if not isinstance(cambios, dict) or not cambios:
        raise ValueError(i18n.t("faltan los cambios"))
    for k in cambios:
        if k not in permitidos:
            raise ValueError(
                i18n.t("cambio desconocido: {0} (valen {1})").format(repr(k), list(permitidos))
            )
    return cambios


def _propio(nucleo: Nucleo) -> AjustesProyecto:
    assert nucleo.registro is not None
    return nucleo.registro.ajustes_proyecto()


def scope_de(nucleo: Nucleo, sid: str) -> Doc:
    """El documento del proyecto. Uno de la config que aún no tiene ficha en el tablero sale con
    versión 0. `KeyError` si no existe."""
    valido = re.match(r"^[A-Za-z0-9_][\w.-]{0,99}$", sid)
    doc = nucleo.store.get("scopes", sid) if valido else None
    if doc is not None:
        return doc
    sc = nucleo.cfg.scopes.get(sid) if valido and not _propio(nucleo).solo_tablero else None
    if sc is None:
        raise KeyError(i18n.t("proyecto desconocido: {0}").format(sid))
    return {"id": sid, "data": {"name": sc.name}, "version": 0}


def _docs(nucleo: Nucleo) -> list[Doc]:
    docs = {d["id"]: d for d in nucleo.store.list("scopes") if not d["data"].get("fuera")}
    if not _propio(nucleo).solo_tablero:
        for sid, sc in nucleo.cfg.scopes.items():
            docs.setdefault(sid, {"id": sid, "data": {"name": sc.name}, "version": 0})
    return sorted(docs.values(), key=lambda d: (d["data"].get("order") or 999, d["id"]))


async def _git(nucleo: Nucleo, sid: str) -> dict[str, Any]:
    cfg, store = nucleo.cfg, nucleo.store
    sc = cfg.scopes.get(sid)
    efectivo = git_proyectos.efectivo(cfg, store, sid)
    url = await asyncio.to_thread(_repo_url, sc.repo, efectivo.remote) if sc else None
    return {
        "repoUrl": url,
        "remote": efectivo.remote,
        "push": efectivo.push,
        "pr": efectivo.pr,
        "merge": efectivo.merge,
        # lo de todos los proyectos: el fichero y, si el proyecto lo cambia en él, su override
        "estandar": cfg.git_de(sid).model_dump(),
        "override": git_proyectos.override(store, sid),
        "version": git_proyectos.leer(store)["version"],
        "editable": True,
    }


def _design_md(cfg: Config, sid: str) -> tuple[str | None, bool]:
    """El DESIGN.md del repo, recortado al límite, y si se recortó. Fuera del repo no se lee."""
    sc = cfg.scopes.get(sid)
    if sc is None:
        return None, False
    raiz = sc.repo.resolve()
    for rel in DESIGN_MD:
        try:
            f = (sc.repo / rel).resolve()
            if f.is_relative_to(raiz) and f.is_file() and f.stat().st_size < 200_000:
                texto = f.read_text("utf-8")
                return texto[:IDENTIDAD_TEXTO_MAX], len(texto) > IDENTIDAD_TEXTO_MAX
        except (OSError, UnicodeDecodeError):
            continue
    return None, False


def _identidad(nucleo: Nucleo, sid: str, doc: Doc) -> dict[str, Any]:
    almacen = Adjuntos(nucleo.cfg.adjuntos)
    x = doc["data"].get("identidad")
    x = x if isinstance(x, dict) else {}
    imagenes = []
    for im in x.get("imagenes") or []:
        try:
            nombre, falta = almacen.meta(im["id"])["nombre"], False
        except KeyError:  # el archivo ya no está en el PC: se enseña para poder quitarlo
            nombre, falta = "", True
        imagenes.append(
            {"id": im["id"], "pie": im.get("pie", ""), "nombre": nombre, "falta": falta}
        )
    del_repo, recortado = _design_md(nucleo.cfg, sid)
    sin_salir = marca.sin_salir(nucleo.store, sid)
    web, sc = x.get("web"), nucleo.cfg.scopes.get(sid)
    hay_web = sc and isinstance(web, dict) and web_marca.leer(sc.repo, web.get("ruta"))
    return {
        "texto": str(x.get("texto") or ""),
        "logo": bienvenida.url_logo_aceptado(nucleo.store, nucleo.cfg, sid),
        "web": f"/api/proyecto-nuevo/web/{quote(sid)}" if hay_web else None,
        "sinSalir": sin_salir[0] if sin_salir else None,
        "sinSalirMotivo": sin_salir[1] if sin_salir else None,
        "imagenes": imagenes,
        "delRepo": del_repo,
        "delRepoRecortado": recortado,
        "maxTexto": IDENTIDAD_TEXTO_MAX,
        "maxImagenes": IDENTIDAD_IMAGENES_MAX,
        "maxPie": IDENTIDAD_PIE_MAX,
    }


def _firma(ahora: Callable[[], Any], resumen: str) -> dict[str, Any]:
    return {"at": ahora().isoformat(timespec="seconds"), "by": "yo", "summary": resumen}


async def detalle(nucleo: Nucleo, sid: str) -> dict[str, Any]:
    """Lo que devuelve `GET /api/proyectos/<id>`, con lo que sume la extensión."""
    doc = scope_de(nucleo, sid)
    d = doc["data"]
    out: dict[str, Any] = {
        "id": sid,
        "name": str(d.get("name") or sid),
        "color": d.get("color"),
        "versiones": {"scope": doc["version"]},
        **proyecto_nuevo.leer(nucleo.store, nucleo.cfg, sid, d),
        "identidad": _identidad(nucleo, sid, doc),
        "git": await _git(nucleo, sid),
    }
    if (mas := _propio(nucleo).detalle) is not None:
        extra = mas(nucleo, sid, d, out)
        out["versiones"].update(extra.pop("versiones", {}))
        out.update(extra)
    return out


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json and nucleo.ahora
    store, cfg, ahora = nucleo.store, nucleo.cfg, nucleo.ahora
    protegido, leer_json = nucleo.protegido, nucleo.leer_json

    @protegido(False)
    async def lista(request: Request) -> Response:
        fila = _propio(nucleo).fila
        out = []
        for d in _docs(nucleo):
            x = d["data"]
            out.append(
                {
                    "id": d["id"],
                    "name": str(x.get("name") or d["id"]),
                    "color": x.get("color"),
                    # cuántos ajustes de GitHub decide por su cuenta
                    "propios": len(git_proyectos.override(store, d["id"])),
                    **(fila(nucleo, d["id"], x) if fila else {}),
                }
            )
        return JSONResponse(out)

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await detalle(nucleo, request.path_params["id"]))

    @protegido(True)
    async def poner_identidad(request: Request) -> Response:
        sid = request.path_params["id"]
        body = await leer_json(request)
        doc = scope_de(nucleo, sid)
        cambios = cambios_de(body, ("texto", "imagenes"))
        actual = doc["data"].get("identidad")
        nueva: dict[str, Any] = dict(actual) if isinstance(actual, dict) else {}
        almacen = Adjuntos(cfg.adjuntos)
        if "texto" in cambios:
            t = cambios["texto"]
            if not isinstance(t, str) or len(t) > IDENTIDAD_TEXTO_MAX:
                raise ValueError(
                    i18n.t("texto: una cadena de hasta {0} caracteres").format(IDENTIDAD_TEXTO_MAX)
                )
            nueva["texto"] = t
        if "imagenes" in cambios:
            lista = cambios["imagenes"]
            if not isinstance(lista, list) or len(lista) > IDENTIDAD_IMAGENES_MAX:
                raise ValueError(
                    i18n.t("imagenes: una lista de hasta {0}").format(IDENTIDAD_IMAGENES_MAX)
                )
            vistos: set[str] = set()
            limpia = []
            for im in lista:
                if not isinstance(im, dict) or not isinstance(im.get("id"), str):
                    raise ValueError(i18n.t("imagenes: cada una lleva su id"))
                pie = im.get("pie", "")
                if not isinstance(pie, str) or len(pie) > IDENTIDAD_PIE_MAX:
                    raise ValueError(i18n.t("pie: hasta {0} caracteres").format(IDENTIDAD_PIE_MAX))
                if im["id"] in vistos:
                    raise ValueError(i18n.t("imagenes: hay una repetida"))
                vistos.add(im["id"])
                try:
                    meta = almacen.meta(im["id"])
                except KeyError:
                    raise ValueError(
                        i18n.t("imagen desconocida: {0}").format(repr(im["id"]))
                    ) from None
                if meta["tipo"] not in IMAGENES:
                    raise ValueError(
                        i18n.t("{0} no es una imagen (png, jpeg, gif o webp)").format(
                            repr(meta["nombre"])
                        )
                    )
                almacen.marcar(im["id"])  # ya es referencia del proyecto: no se limpia
                limpia.append({"id": im["id"], "pie": pie.strip()})
            nueva["imagenes"] = limpia
        datos = {"identidad": nueva, "lastAction": _firma(ahora, i18n.t("Identidad visual"))}
        version = entero(body, "if_version")
        if doc["version"] == 0 and version == 0:  # aún sin ficha en el tablero: se crea
            store.set("scopes", sid, {**doc["data"], **datos}, None)
        else:
            store.update("scopes", sid, datos, version)
        return JSONResponse(await detalle(nucleo, sid))

    @protegido(True)
    async def poner_ficha(request: Request) -> Response:
        sid = request.path_params["id"]
        body = await leer_json(request)
        doc = scope_de(nucleo, sid)
        cambios = cambios_de(body, (*proyecto_nuevo.CAMPOS, "idea"))
        proyecto_nuevo.validar(store, cfg, cambios, sid=sid)
        firma = {"lastAction": _firma(ahora, i18n.t("Datos del proyecto"))}
        proyecto_nuevo.corregir(store, doc, cambios, firma, entero(body, "if_version"))
        return JSONResponse(await detalle(nucleo, sid))

    @protegido(True)
    async def poner_git(request: Request) -> Response:
        sid = request.path_params["id"]
        body = await leer_json(request)
        scope_de(nucleo, sid)
        cambios = cambios_de(body, git_proyectos.CAMPOS)
        version = entero(body, "if_version")
        git_proyectos.guardar(store, sid, cambios, if_version=version, cfg=cfg)
        return JSONResponse(await detalle(nucleo, sid))

    return [
        Route("/api/proyectos", lista),
        Route("/api/proyectos/{id}", ver),
        Route("/api/proyectos/{id}/identidad", poner_identidad, methods=["PUT"]),
        Route("/api/proyectos/{id}/ficha", poner_ficha, methods=["PUT"]),
        Route("/api/proyectos/{id}/git", poner_git, methods=["PUT"]),
    ]
