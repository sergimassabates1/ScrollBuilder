"""«Tus cambios»: la cola de todos los proyectos como la lee quien pidió el cambio (SB-684). Un
cambio, una fila, con su último intento; cuatro estados y nada de git (`docs/diseno/tus-cambios-*`).

Los textos salen ya en el idioma de la instalación; la pantalla solo los pinta."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import statistics
import subprocess
from typing import Any

from bandeja import actualizacion, actualizador, cola, i18n

log = logging.getLogger("bandeja.cola")

# Lo que la web distingue: parado, publicando, esperando y hecho.
EN_PRODUCCION_MAX = 20
_FASES = {"probar": "Probando", "instalar": "Instalando", "guardar": "Guardando"}


def _t(texto: str, *huecos: object) -> str:
    return i18n.t(texto).format(*huecos)


def aviso_llano(aviso: str) -> str:
    """El aviso guardado es el técnico (lo lee quien lo arregla); en pantalla, sin jerga."""
    if not aviso:
        return ""
    # El aviso se guardó en el idioma que hubiera entonces: se reconoce en todos.
    for plantilla in i18n.variantes("{0} ya falla: {1}"):
        patron = re.escape(plantilla).replace(r"\{0\}", r"\S+").replace(r"\{1\}", "")
        if re.match(patron, aviso):
            return i18n.t(
                "Lo que ya hay publicado no pasa las comprobaciones. No se sube nada más."
            )
    llanos = {
        "Publicado, pero falló tras-publicar.sh": (
            "Publicado, pero ha fallado un paso posterior. Pídele a Claude que lo mire."
        ),
        "no sé cómo probar este proyecto: escribe la orden en sus ajustes": (
            "No sé cómo probar este proyecto: escríbelo en «Pruebas»."
        ),
        "guardado sin instalar: la actualización sola está apagada": (
            "Publicado, sin instalar: la actualización sola está apagada."
        ),
        "la actualización sola está apagada": (
            "Publicado, sin instalar: la actualización sola está apagada."
        ),
    }
    for tecnico, llano in llanos.items():
        if aviso in i18n.variantes(tecnico):
            return i18n.t(llano)
    return i18n.t("La publicación está parada por un problema. Pídele a Claude que lo mire.")


def motivo_llano(f: sqlite3.Row | dict[str, Any]) -> str:
    """Por qué está parado o devuelto, en llano. Lo parado antes de guardarse el llano se deduce."""
    if f["estado"] == cola.DEVUELTO:
        return _t("La revisión pide cambios")
    if f["llano"]:
        return str(f["llano"])
    motivo = str(f["motivo"])
    if motivo in i18n.variantes("choca con lo publicado"):
        return _t("Choca con otro cambio que ya está publicado. Hay que rehacerlo.")
    if motivo.startswith(i18n.prefijos("al instalarlo falló ({0}); sigue la anterior")):
        return _t("Al instalarlo ha fallado. Sigue la versión anterior.")
    return _t("No ha pasado las comprobaciones. Lo anterior sigue funcionando.")


def motivo_corto(f: sqlite3.Row | dict[str, Any]) -> str:
    """Lo de `motivo_llano` en dos o tres palabras: lo que se lee de un vistazo en «En directo»."""
    if f["estado"] == cola.DEVUELTO:
        return _t("Piden cambios")
    motivo = str(f["motivo"])
    if motivo in i18n.variantes("choca con lo publicado"):
        return _t("Choca con otro")
    if motivo.startswith(i18n.prefijos("al instalarlo falló ({0}); sigue la anterior")):
        return _t("Falla al instalar")
    return _t("Fallan las pruebas")


def _proyecto(c: cola.Cola, pid: str) -> dict[str, Any]:
    doc = c.store.get("scopes", pid)
    d = doc["data"] if doc else {}
    ambito = c.cfg.scopes.get(pid)
    nombre = d.get("name") or (ambito.name if ambito else "") or pid
    return {"pid": pid, "proyecto": str(nombre), "color": str(d.get("color") or "")}


def _del_proyecto(c: cola.Cola, pid: str) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    ajustes = c.ajustes(pid)
    proyecto = _proyecto(c, pid)
    mandan = c.mandan(pid)
    tandas = {
        i: t["fase"]
        for t in c._todos("SELECT fase, miembros FROM tandas WHERE pid=?", pid)
        for i in json.loads(t["miembros"])
    }
    segundos = [
        f["segundos"]
        for f in c._todos(
            "SELECT segundos FROM pruebas WHERE pid=? AND ok=1 ORDER BY rowid DESC LIMIT 10", pid
        )
    ]
    suele = round(statistics.median(segundos) / 60) if segundos else 0
    pasos: list[str] = []
    if any(f["estado"] == cola.PUBLICANDO for f in mandan):
        es_app = actualizador.es_la_app(c._origen(pid, c._repo(pid)))
        pasos = ["probar", "instalar", "guardar"] if es_app else ["probar", "guardar"]
    sola = actualizacion.leer_estado().get("consentimiento") == "si"
    aviso = str(ajustes["aviso"])

    filas: list[dict[str, Any]] = []
    en_cola = 0
    for f in sorted(mandan, key=lambda x: (x["solo"], x["id"])):
        estado, linea, motivo, paso, reintentable = "esperando", "", "", 0, False
        at = f["at"]
        if f["estado"] == cola.DENTRO:
            estado, at = "hecho", f["dentro_at"] or at
            if f["en_app"] and not c._puesta_contiene(pid, f["en_app"]):
                if sola:
                    estado = "esperando"
                    linea = _t("Se instala en cuanto no haya nada abierto")
                else:
                    estado, motivo = "parado", _t("La actualización automática está apagada")
        elif f["estado"] == cola.PUBLICANDO:
            estado = "publicando"
            fase = tandas.get(f["id"], "probar")
            paso = pasos.index(fase) + 1 if fase in pasos else 1
            linea = _t("{0}, paso {1} de {2}", _t(_FASES[fase]), paso, len(pasos))
            if suele:
                linea += " · " + _t("suele tardar {0} min", suele)
        elif f["estado"] == cola.ESPERANDO:
            if not c._aprobado(ajustes, f):
                linea = _t("Falta revisarlo")
            else:
                linea = _t("En cola") if en_cola or tandas else _t("El siguiente")
                en_cola += 1
        elif f["estado"] == cola.DEVUELTO:
            por = cola.devuelto_por(f["motivo"])
            if por == "cerrado":
                continue
            if por == "posterior":
                linea = _t("Falta revisar lo último")
            else:
                estado, motivo = "parado", motivo_llano(f)
        else:
            estado, motivo, reintentable = "parado", motivo_llano(f), True
        sesion = str(f["autor"])
        filas.append(
            {
                **proyecto,
                "id": f["id"],
                "titulo": cola.titulo_llano(f["titulo"]),
                "estado": estado,
                "linea": linea or motivo,
                "motivo": motivo,
                "paso": paso,
                "pasos": len(pasos) if estado == "publicando" else 0,
                "sesion": sesion if c.store.get("sessions", sesion) else "",
                "reintentable": reintentable,
                "at": at,
            }
        )
    atasco = {**proyecto, "texto": aviso_llano(aviso)} if aviso else None
    return filas, atasco


def lista(c: cola.Cola) -> dict[str, Any]:
    """Los cambios de los proyectos con la cola encendida, por grupos ya ordenados."""
    cambios: list[dict[str, Any]] = []
    avisos: list[dict[str, Any]] = []
    encendidos = c.encendidos()
    for pid in encendidos:
        try:
            filas, atasco = _del_proyecto(c, pid)
        except (cola.ErrorCola, OSError, subprocess.SubprocessError):
            log.exception("tus cambios: %s", pid)
            avisos.append({**_proyecto(c, pid), "texto": _t("No puedo mirar este proyecto ahora.")})
            continue
        cambios += filas
        if atasco:
            avisos.append(atasco)
    grupos = {
        g: [x for x in cambios if x["estado"] == g]
        for g in ("parado", "publicando", "esperando", "hecho")
    }
    for g in ("parado", "hecho"):  # lo último, arriba; lo que espera, en el orden en que entrará
        grupos[g].sort(key=lambda x: (x["at"], x["id"]), reverse=True)
    grupos["hecho"] = grupos["hecho"][:EN_PRODUCCION_MAX]
    return {"encendida": bool(encendidos), "avisos": avisos, "grupos": grupos}
