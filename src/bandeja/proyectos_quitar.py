"""Quitar un proyecto y recuperarlo.

Quitar es sacarlo de Scroll Builder: sale de la config y su ficha queda `fuera` (`fichas`). La
carpeta, las conversaciones y las tareas no se tocan. Lo que decía de él la config se guarda al
lado de ella, en `proyectos-quitados.json`, y al recuperarlo vuelve con el mismo id: así encuentra
sus conversaciones y sus tareas. No va en el tablero porque una sesión puede escribir ahí, y
recuperar da acceso a una carpeta.

Un proyecto que solo está en el tablero no tiene config: solo cambia su ficha.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from bandeja import i18n, proyectos
from bandeja.config import Config, cargar_config
from bandeja.store import DELETE, Store

MARCA = "quitado"  # en la ficha: lo quitó la persona desde aquí
_CABECERA = re.compile(r"^[ \t]*\[")


class Trabajando(ValueError):
    """Hay conversaciones en marcha en el proyecto."""


def en_marcha(store: Store, sid: str) -> int:
    """Cuántas conversaciones del proyecto están trabajando ahora."""
    vivas = {
        str(r["data"].get("session"))
        for r in store.query("runs", [("status", "==", "running")], sin=("steps",))
    }
    docs = (store.get("sessions", s) for s in vivas)
    return sum(1 for d in docs if d is not None and d["data"].get("scope") == sid)


def _guardar(config_ruta: Path, datos: dict[str, Any]) -> None:
    carpeta = config_ruta.resolve().parent
    fd, tmp = tempfile.mkstemp(dir=carpeta, prefix=".quitados-", suffix=".json")  # nace 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, carpeta / proyectos.QUITADOS)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _leer(config_ruta: Path | None) -> tuple[Path, str, dict[str, Any], Config, int]:
    if config_ruta is None or config_ruta.suffix.lower() != ".toml":
        raise ValueError(
            i18n.t("Tu configuración no es un TOML: cambia sus proyectos a mano y reinicia.")
        )
    destino = config_ruta.resolve()
    try:
        with destino.open(encoding="utf-8", newline="") as f:
            texto = f.read()
        return (
            destino,
            texto,
            tomllib.loads(texto),
            cargar_config(destino),
            destino.stat().st_mode & 0o7777,
        )
    except (OSError, ValueError):
        raise ValueError(
            i18n.t(
                "Tu configuración tiene un error. Ejecuta `bandeja doctor`, "
                "corrige {0} y vuelve a probar."
            ).format(destino)
        ) from None


def _sin_tablas(texto: str, tabla: str, sid: str) -> str:
    """El TOML sin `[tabla.sid]` ni lo que cuelga de ella. Los comentarios pegados a la tabla
    siguiente son de esa, y se quedan."""
    nombre = rf"(?:{re.escape(sid)}|\"{re.escape(sid)}\"|'{re.escape(sid)}')"
    suya = re.compile(rf"^[ \t]*\[[ \t]*{tabla}[ \t]*\.[ \t]*{nombre}[ \t]*[.\]]")
    out: list[str] = []
    cola: list[str] = []  # comentarios y huecos al final de lo que se quita
    dentro = False
    for linea in texto.splitlines(keepends=True):
        if _CABECERA.match(linea):
            dentro = suya.match(linea) is not None
            if not dentro:
                out += cola
            cola = []
        if not dentro:
            out.append(linea)
        elif not linea.strip():
            cola = []
        elif linea.lstrip().startswith("#"):
            cola.append(linea)
        else:
            cola = []
    return "".join(out)


def _sacar_de_config(cfg: Config, config_ruta: Path | None, sid: str) -> None:
    destino, texto, datos, previa, modo = _leer(config_ruta)
    assert config_ruta is not None
    if sid in previa.scopes:
        tabla = proyectos.tabla_de(datos)
        ficha = datos[tabla][sid]
        nuevo = _sin_tablas(proyectos.sin_en_linea(texto, datos, tabla), tabla, sid)
        quedan = {k: v for k, v in previa.scopes.items() if k != sid}
        guardados = proyectos.quitados_de(config_ruta)
        try:
            json.dumps(ficha)
        except TypeError:
            raise ValueError(_a_mano(destino, tabla, sid)) from None

        def antes() -> Any:  # primero se guarda: si la config no llega a cambiar, se deshace
            _guardar(config_ruta, {**guardados, sid: ficha})
            return lambda: _guardar(config_ruta, guardados)

        proyectos.reemplazar(
            destino,
            nuevo,
            modo,
            previa,
            lambda c: c.scopes == quedan,
            _a_mano(destino, tabla, sid),
            antes,
        )
    cfg.scopes = {k: v for k, v in cfg.scopes.items() if k != sid}


def _a_mano(destino: Path, tabla: str, sid: str) -> str:
    return i18n.t(
        "No puedo quitarlo sin tocar lo demás. Borra a mano [{1}.{2}] en {0} y "
        "reinicia Scroll Builder."
    ).format(destino, tabla, sid)


def _marcar(store: Store, sid: str, nombre: str, at: str, fuera: bool) -> None:
    doc = store.get("scopes", sid)
    resumen = i18n.t("Proyecto quitado") if fuera else i18n.t("Proyecto recuperado")
    firma = {"at": at, "by": "yo", "summary": resumen}
    if doc is None:
        if fuera:
            ficha = {"name": nombre, "fuera": True, MARCA: at, "lastAction": firma}
            store.set("scopes", sid, ficha, None)
        return
    cambios: dict[str, Any] = {"fuera": True, MARCA: at} if fuera else {}
    if not fuera:
        cambios = {c: {DELETE: True} for c in ("fuera", MARCA) if c in doc["data"]}
    store.update("scopes", sid, {**cambios, "lastAction": firma}, doc["version"])


def quitar(store: Store, cfg: Config, config_ruta: Path | None, sid: str, at: str) -> str:
    """Quita el proyecto y devuelve su nombre. `KeyError` si no existe o ya está quitado;
    `Trabajando` si alguna conversación suya está en marcha."""
    from bandeja.proyecto_nuevo import nombre_de

    with proyectos._candado:
        nombre = nombre_de(store, cfg, sid)
        if nombre is None:
            raise KeyError(i18n.t("proyecto desconocido: {0}").format(sid))
        if n := en_marcha(store, sid):
            texto = (
                i18n.t("Hay una conversación trabajando en «{0}». Espera a que acabe o párala.")
                if n == 1
                else i18n.t(
                    "Hay {1} conversaciones trabajando en «{0}». Espera a que acaben o páralas."
                )
            )
            raise Trabajando(texto.format(nombre, n))
        try:
            if sid in cfg.scopes:
                _sacar_de_config(cfg, config_ruta, sid)
        except OSError as e:
            raise ValueError(_no_escribe(config_ruta, e)) from None
        _marcar(store, sid, nombre, at, True)
    return nombre


def recuperar(store: Store, cfg: Config, config_ruta: Path | None, sid: str, at: str) -> str:
    """Devuelve un proyecto quitado, con su id y su config de antes. Devuelve su nombre."""
    with proyectos._candado:
        doc = store.get("scopes", sid)
        guardados = proyectos.quitados_de(config_ruta)
        if doc is None or not doc["data"].get(MARCA) or not doc["data"].get("fuera"):
            raise KeyError(i18n.t("proyecto desconocido: {0}").format(sid))
        nombre = str(doc["data"].get("name") or sid)
        if sid in guardados and sid not in cfg.scopes:
            try:
                _volver_a_config(cfg, config_ruta, sid, guardados)
            except OSError as e:
                raise ValueError(_no_escribe(config_ruta, e)) from None
        _marcar(store, sid, nombre, at, False)
    return nombre


def _volver_a_config(
    cfg: Config, config_ruta: Path | None, sid: str, guardados: dict[str, Any]
) -> None:
    destino, texto, datos, previa, modo = _leer(config_ruta)
    assert config_ruta is not None
    tabla = proyectos.tabla_de(datos)
    if sid not in previa.scopes:
        texto = proyectos.sin_en_linea(texto, datos, tabla)
        revisada = proyectos.reemplazar(
            destino,
            proyectos.con_tabla(texto, tabla, sid, guardados[sid]),
            modo,
            previa,
            lambda c: (
                {k: v for k, v in c.scopes.items() if k != sid} == previa.scopes and sid in c.scopes
            ),
            i18n.t(
                "No puedo añadirlo sin tocar lo que ya tienes. Añádelo a mano en "
                "{0} con una tabla [{1}.{2}] y reinicia Scroll Builder."
            ).format(destino, tabla, sid),
        )
    else:
        revisada = previa
    cfg.scopes = {**cfg.scopes, sid: revisada.scopes[sid]}
    _guardar(config_ruta, {k: v for k, v in guardados.items() if k != sid})


def _no_escribe(config_ruta: Path | None, e: OSError) -> str:
    return i18n.t("No pude escribir en {0} ({1}). Revisa sus permisos.").format(
        config_ruta, e.strerror
    )


def quitado_en(store: Store, cfg: Config, config_ruta: Path | None, ruta: str) -> str | None:
    """El proyecto quitado que tenía esa carpeta, si lo hay: añadirla otra vez es recuperarlo."""
    real = proyectos.validar_ruta(cfg, ruta, config_ruta)
    guardados = proyectos.quitados_de(config_ruta)
    for sid in (q["id"] for q in quitados(store)):
        ficha = guardados.get(sid)
        repo = ficha.get("repo") if isinstance(ficha, dict) else None
        if isinstance(repo, str) and proyectos._resolver(Path(repo)) == real:
            return sid
    return None


def quitados(store: Store) -> list[dict[str, str]]:
    """Los que se pueden recuperar, el último quitado primero."""
    docs = [
        d for d in store.list("scopes") if d["data"].get(MARCA) and d["data"].get("fuera") is True
    ]
    docs.sort(key=lambda d: str(d["data"][MARCA]), reverse=True)
    return [{"id": d["id"], "name": str(d["data"].get("name") or d["id"])} for d in docs]
