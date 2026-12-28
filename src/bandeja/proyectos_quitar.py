"""Quitar un proyecto y recuperarlo.

Quitar es sacarlo de Scroll Builder: sale de la config y su ficha queda `fuera` (`fichas`). La
carpeta, las conversaciones y las tareas no se tocan, pero sus conversaciones no siguen hasta que
se recupera: sin su config, irían con los permisos de git de todos.

Quién está quitado, y lo que decía de él la config, se guarda al lado de ella, en
`proyectos-quitados.json`. Al recuperarlo vuelve con el mismo id: así encuentra sus conversaciones
y sus tareas. No va en el tablero porque una sesión puede escribir ahí, y recuperar da acceso a una
carpeta. Se escribe lo primero al quitar y lo último al recuperar: un corte a mitad nunca lo pierde.

Un proyecto que solo está en el tablero no tiene config: solo cambia su ficha.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from bandeja import i18n, proyectos
from bandeja.config import Config, ScopeCfg, cargar_config
from bandeja.store import DELETE, Store, VersionConflict

log = logging.getLogger(__name__)

MARCA = "quitado"  # en la ficha: lo quitó la persona desde aquí
REINTENTOS = 3
_CABECERA = re.compile(r"^[ \t]*\[")


class Trabajando(ValueError):
    """Hay conversaciones en marcha en el proyecto."""


def en_marcha(store: Store, sid: str) -> int:
    """Cuántas conversaciones del proyecto están trabajando o tienen un mensaje en cola."""
    vivas = {
        str(r["data"].get("session"))
        for r in store.query("runs", [("status", "in", ["running", "queued"])], sin=("steps",))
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
    """El TOML sin `[tabla.sid]` ni lo que cuelga de ella. Los comentarios que siguen a su última
    línea pueden ser de lo que viene detrás (o del fichero): se quedan."""
    nombre = rf"(?:{re.escape(sid)}|\"{re.escape(sid)}\"|'{re.escape(sid)}')"
    suya = re.compile(rf"^[ \t]*\[[ \t]*{tabla}[ \t]*\.[ \t]*{nombre}[ \t]*[.\]]")
    out: list[str] = []
    cola: list[str] = []  # huecos y comentarios tras la última línea de lo que se quita
    dentro = False
    for linea in texto.splitlines(keepends=True):
        if _CABECERA.match(linea):
            dentro = suya.match(linea) is not None
            if not dentro:
                out += cola
            cola = []
        if not dentro:
            out.append(linea)
        elif not linea.strip() or linea.lstrip().startswith("#"):
            cola.append(linea)
        else:
            cola = []
    return "".join([*out, *cola])


def _sacar_de_config(config_ruta: Path, sid: str, apunte: dict[str, Any]) -> None:
    """Lo apunta como quitado y lo saca de la config; si no puede, todo queda como estaba."""
    destino, texto, datos, previa, modo = _leer(config_ruta)
    guardados = proyectos.quitados_de(config_ruta)
    if sid not in previa.scopes:  # ya se borró a mano: solo falta apuntarlo
        _guardar(config_ruta, {**guardados, sid: apunte})
        return
    tabla = proyectos.tabla_de(datos)
    apunte = {**apunte, "config": datos[tabla][sid]}
    nuevo = _sin_tablas(proyectos.sin_en_linea(texto, datos, tabla), tabla, sid)
    quedan = {k: v for k, v in previa.scopes.items() if k != sid}
    try:
        json.dumps(apunte)
    except TypeError:
        raise ValueError(_a_mano(destino, tabla, sid)) from None

    def antes() -> Any:
        _guardar(config_ruta, {**guardados, sid: apunte})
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


def _a_mano(destino: Path, tabla: str, sid: str) -> str:
    return i18n.t(
        "No puedo quitarlo sin tocar lo demás. Borra a mano [{1}.{2}] en {0} y "
        "reinicia Scroll Builder."
    ).format(destino, tabla, sid)


def _marcar(store: Store, sid: str, nombre: str, at: str, fuera: bool) -> None:
    resumen = i18n.t("Proyecto quitado") if fuera else i18n.t("Proyecto recuperado")
    firma = {"at": at, "by": "yo", "summary": resumen}
    for intento in range(REINTENTOS):
        doc = store.get("scopes", sid)
        try:
            if doc is None:
                if fuera:
                    ficha = {"name": nombre, "fuera": True, MARCA: at, "lastAction": firma}
                    store.set("scopes", sid, ficha, None)
                return
            cambios: dict[str, Any] = {"fuera": True, MARCA: at} if fuera else {}
            if not fuera:
                cambios = {c: {DELETE: True} for c in ("fuera", MARCA) if c in doc["data"]}
            store.update("scopes", sid, {**cambios, "lastAction": firma}, doc["version"])
            return
        except VersionConflict:  # alguien escribió en la ficha a la vez
            if intento == REINTENTOS - 1:
                raise


def _con_ruta(config_ruta: Path | None) -> Path:
    if config_ruta is None:
        raise ValueError(
            i18n.t(
                "Scroll Builder arrancó sin fichero de configuración: cambia sus proyectos en el "
                "código que lo arranca."
            )
        )
    return config_ruta


def quitar(store: Store, cfg: Config, config_ruta: Path | None, sid: str, at: str) -> str:
    """Quita el proyecto y devuelve su nombre. `KeyError` si no existe o ya está quitado;
    `Trabajando` si alguna conversación suya está en marcha o en cola."""
    from bandeja.proyecto_nuevo import nombre_de

    with proyectos._candado:
        nombre = nombre_de(store, cfg, sid)
        if nombre is None or cfg.quitado(sid):
            raise KeyError(i18n.t("proyecto desconocido: {0}").format(sid))
        ruta = _con_ruta(config_ruta)
        guardados = proyectos.quitados_de(ruta)
        antes = cfg.quitados
        # Desde aquí no entra ningún mensaje nuevo.
        cfg.quitados = frozenset({*guardados, sid}) - (cfg.scopes.keys() - {sid})
        try:
            if n := en_marcha(store, sid):
                texto = (
                    i18n.t("Hay una conversación trabajando en «{0}». Espera a que acabe o párala.")
                    if n == 1
                    else i18n.t(
                        "Hay {1} conversaciones trabajando en «{0}». Espera a que acaben o páralas."
                    )
                )
                raise Trabajando(texto.format(nombre, n))
            apunte = {"name": nombre, "at": at}
            if sid in cfg.scopes:
                _sacar_de_config(ruta, sid, apunte)
            else:
                _guardar(ruta, {**guardados, sid: apunte})
        except OSError as e:
            cfg.quitados = antes
            raise ValueError(_no_escribe(ruta, e)) from None
        except BaseException:
            cfg.quitados = antes
            raise
        cfg.scopes = {k: v for k, v in cfg.scopes.items() if k != sid}
        try:
            _marcar(store, sid, nombre, at, True)
        except Exception:  # ya está quitado y se puede recuperar: `fichas` la pone al día
            log.exception("no se pudo marcar la ficha del proyecto quitado")
    return nombre


def recuperar(store: Store, cfg: Config, config_ruta: Path | None, sid: str, at: str) -> str:
    """Devuelve un proyecto quitado, con su id y su config de antes. Devuelve su nombre."""
    with proyectos._candado:
        guardados = proyectos.quitados_de(config_ruta)
        if config_ruta is None or sid not in guardados or sid in cfg.scopes:
            raise KeyError(i18n.t("proyecto desconocido: {0}").format(sid))
        apunte = guardados[sid]
        try:
            alta = _volver_a_config(config_ruta, sid, apunte) if "config" in apunte else None
            _marcar(store, sid, apunte["name"], at, False)
            _guardar(config_ruta, {k: v for k, v in guardados.items() if k != sid})
        except OSError as e:
            raise ValueError(_no_escribe(config_ruta, e)) from None
        if alta is not None:
            cfg.scopes = {**cfg.scopes, sid: alta}
        cfg.quitados = frozenset(guardados) - cfg.scopes.keys() - {sid}
    return str(apunte["name"])


def _volver_a_config(config_ruta: Path, sid: str, apunte: dict[str, Any]) -> ScopeCfg:
    destino, texto, datos, previa, modo = _leer(config_ruta)
    if sid in previa.scopes:  # un intento anterior llegó hasta aquí, o se puso a mano
        return previa.scopes[sid]
    tabla = proyectos.tabla_de(datos)
    texto = proyectos.sin_en_linea(texto, datos, tabla)
    revisada = proyectos.reemplazar(
        destino,
        proyectos.con_tabla(texto, tabla, sid, apunte["config"]),
        modo,
        previa,
        lambda c: (
            sid in c.scopes and {k: v for k, v in c.scopes.items() if k != sid} == previa.scopes
        ),
        i18n.t(
            "No puedo añadirlo sin tocar lo que ya tienes. Añádelo a mano en "
            "{0} con una tabla [{1}.{2}] y reinicia Scroll Builder."
        ).format(destino, tabla, sid),
    )
    return revisada.scopes[sid]


def _no_escribe(config_ruta: Path, e: OSError) -> str:
    return i18n.t("No pude escribir en {0} ({1}). Revisa sus permisos.").format(
        config_ruta, e.strerror
    )


def quitados(cfg: Config, config_ruta: Path | None) -> list[dict[str, str]]:
    """Los que se pueden recuperar, el último quitado primero."""
    suyos = [
        (sid, a) for sid, a in proyectos.quitados_de(config_ruta).items() if sid not in cfg.scopes
    ]
    suyos.sort(key=lambda x: x[1]["at"], reverse=True)
    return [{"id": sid, "name": a["name"]} for sid, a in suyos]
