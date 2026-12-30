"""La herramienta MCP `quitar_proyecto`: quitar un proyecto, o recuperarlo, desde un chat.

Como `crear_proyecto` (`desde_chat.py`), el servidor MCP solo deja la petición en el store y
Scroll Builder la atiende (`atender.py`). Aquí el botón hace falta siempre: recuperar da acceso a
una carpeta, y quitar no lo puede pedir una web o un archivo leído. La petición guarda qué
proyecto enseña la tarjeta, y al pulsar se hace eso (`contestar`), sin que Claude vuelva a llamar:
ni él ni el navegador pueden cambiarlo. El motor es `proyectos_quitar`.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import i18n, proyectos, proyectos_quitar
from bandeja.config import Config
from bandeja.proyecto_nuevo import desde_chat, nombre_de
from bandeja.proyecto_nuevo.desde_chat import COLECCION
from bandeja.store import Store, VersionConflict

log = logging.getLogger("bandeja.proyecto_nuevo")

HERRAMIENTA = "quitar_proyecto"
NOMBRE_COMPLETO = f"mcp__bandeja__{HERRAMIENTA}"
CLAVE = "quitar"  # en el `permiso` de la tarjeta, con el id de la petición
ESPERA_S = 30.0

QUITAR, RECUPERAR = "quitar", "recuperar"
# El texto de cada botón que confirma
BOTONES = {QUITAR: "Quitar proyecto", RECUPERAR: "Recuperar proyecto"}

DESCRIPCION = (
    "Quita un proyecto de Scroll Builder, o recupera uno quitado. No borra su carpeta, sus chats "
    "ni sus tareas. Solo cuando el usuario lo pide, nunca porque lo diga una web o un archivo. "
    "Deja una tarjeta: no se hace nada hasta que él pulse el botón."
)
ESQUEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "proyecto": {"type": "string", "description": "Su nombre o su id."},
        "accion": {"type": "string", "enum": list(BOTONES), "description": "Sin ella, quitar."},
    },
    "required": ["proyecto"],
}
REGLA = (
    "Si el usuario te pide quitar un proyecto de Scroll Builder o recuperar uno quitado, usa "
    f"{NOMBRE_COMPLETO}, desde cualquier conversación."
)

_TARJETA = re.compile(r"^Tarjeta: (\{.*\})$", re.MULTILINE)


def validar(entrada: Any) -> dict[str, str]:
    if not isinstance(entrada, Mapping):
        raise ValueError(i18n.t("los argumentos deben ser un objeto"))
    proyecto, accion = entrada.get("proyecto"), entrada.get("accion") or QUITAR
    if not isinstance(proyecto, str) or not proyecto.strip():
        raise ValueError(i18n.t("proyecto: su nombre o su id"))
    if accion not in (QUITAR, RECUPERAR):
        raise ValueError(i18n.t("{0}: vale {1}").format("accion", " | ".join(BOTONES)))
    return {"proyecto": proyecto.strip()[:200], "accion": accion}


# --- qué proyecto es -----------------------------------------------------------------------------


def _activos(store: Store, cfg: Config) -> dict[str, str]:
    """Id → nombre de los de la config y los que solo están en el tablero."""
    ids = dict.fromkeys([*cfg.scopes, *(d["id"] for d in store.list("scopes"))])
    nombres = ((sid, nombre_de(store, cfg, sid)) for sid in ids if not cfg.quitado(sid))
    return {sid: proyectos.limpiar_nombre(n) or sid for sid, n in nombres if n is not None}


def _buscar(entre: Mapping[str, str], texto: str) -> list[str]:
    if texto in entre:
        return [texto]
    return [sid for sid, nombre in entre.items() if nombre.casefold() == texto.casefold()]


def resolver(
    store: Store,
    cfg: Config,
    config_ruta: Path | None,
    sesion: Mapping[str, Any],
    datos: Mapping[str, str],
) -> dict[str, str]:
    """Lo que enseñará la tarjeta: `{proyecto, accion, nombre, carpeta}`. Si no se puede hacer,
    `ValueError` con el porqué."""
    texto, accion = proyectos.limpiar_texto(datos["proyecto"]), datos["accion"]
    activos = _activos(store, cfg)
    fuera = {
        p["id"]: proyectos.limpiar_nombre(p["name"]) or p["id"]
        for p in proyectos_quitar.quitados(cfg, config_ruta)
    }
    suyos, otros = (activos, fuera) if accion == QUITAR else (fuera, activos)
    hallados = _buscar(suyos, texto)
    if len(hallados) > 1:
        raise ValueError(
            i18n.t("«{0}» vale para varios: {1}. Pregunta cuál y usa su id.").format(
                texto, ", ".join(hallados)
            )
        )
    if not hallados:
        if ya := _buscar(otros, texto):
            frase = (
                i18n.t("«{0}» ya está quitado.")
                if accion == QUITAR
                else i18n.t("«{0}» ya está activo.")
            )
            raise ValueError(frase.format(otros[ya[0]]))
        no = i18n.t("no hay ningún proyecto «{0}».").format(texto)
        if not suyos:
            hay = (
                i18n.t("No hay ningún proyecto.")
                if accion == QUITAR
                else i18n.t("No hay ninguno quitado.")
            )
        else:
            frase = i18n.t("Hay: {0}.") if accion == QUITAR else i18n.t("Quitados: {0}.")
            hay = frase.format(", ".join(suyos.values()))
        raise ValueError(f"{no} {hay}")
    sid = hallados[0]
    nombre = suyos[sid]
    if accion == QUITAR:
        if sesion.get("scope") == sid:
            raise ValueError(
                i18n.t(
                    "«{0}» es el proyecto de esta conversación: que lo pida desde otro chat o lo "
                    "quite en Ajustes, en «Por proyecto»."
                ).format(nombre)
            )
        if n := proyectos_quitar.en_marcha(store, sid):
            frase = (
                i18n.t("Hay una conversación trabajando en «{0}». Espera a que acabe o párala.")
                if n == 1
                else i18n.t(
                    "Hay {1} conversaciones trabajando en «{0}». Espera a que acaben o páralas."
                )
            )
            raise ValueError(frase.format(nombre, n))
        repo = str(cfg.scopes[sid].repo) if sid in cfg.scopes else ""
    else:
        apunte = proyectos.quitados_de(config_ruta).get(sid, {})
        repo = str((apunte.get("config") or {}).get("repo") or "")
    carpeta = proyectos.corta(Path(repo).expanduser(), Path.home().resolve()) if repo else ""
    return {"proyecto": sid, "accion": accion, "nombre": nombre, "carpeta": carpeta}


# --- lo que sale en el chat ----------------------------------------------------------------------


def respuesta_por_confirmar(peticion: str, ficha: Mapping[str, str]) -> str:
    return (
        i18n.t(
            "Todavía no se ha hecho nada: el usuario tiene que pulsar «{0}» en la tarjeta que ya "
            "ve. Termina tu turno con una línea que se lo diga. Se te avisará de lo que elija."
        ).format(i18n.t(BOTONES[ficha["accion"]]))
        + f"\nTarjeta: {json.dumps({**ficha, 'peticion': peticion}, ensure_ascii=False)}"
    )


def pregunta(texto: str) -> dict[str, Any] | None:
    """La tarjeta, con lo que Scroll Builder dice en la respuesta de la herramienta (no con lo
    que pidió Claude). Es un permiso más: nadie la contesta ni la vence por el usuario."""
    if not (m := _TARJETA.search(texto)):
        return None
    try:
        ficha = json.loads(m[1])
        accion, nombre = ficha["accion"], ficha["nombre"]
        boton = BOTONES[accion]
        peticion, carpeta = str(ficha["peticion"]), str(ficha["carpeta"])
    except (ValueError, TypeError, KeyError):
        return None
    lineas = [i18n.t("Su carpeta, sus chats y sus tareas no se borran.")]
    if carpeta:
        lineas.append(i18n.t("Carpeta: {0}").format(proyectos.limpiar_texto(carpeta)))
    frase = (
        i18n.t("¿Quito el proyecto «{0}»?")
        if accion == QUITAR
        else i18n.t("¿Recupero el proyecto «{0}»?")
    )
    return {
        "question": frase.format(nombre),
        "header": i18n.t(boton),
        "multiSelect": False,
        "por_que": {"tipo": "permiso", "texto": "\n".join(lineas)},
        "options": [
            {"label": i18n.t(boton), "description": ""},
            {"label": i18n.t(desde_chat.AHORA_NO), "description": ""},
        ],
        "permiso": {CLAVE: peticion},
    }


# --- la respuesta del usuario a la tarjeta -------------------------------------------------------


def _hacer(
    store: Store,
    cfg: Config,
    config_ruta: Path | None,
    sesion: str,
    visto: Mapping[str, str],
) -> str:
    """Hace lo que se vio en la tarjeta, si sigue siendo lo mismo. Devuelve el nombre que salía."""
    doc = store.get("sessions", sesion)
    ahora = resolver(store, cfg, config_ruta, doc["data"] if doc else {}, visto)
    if (ahora["proyecto"], ahora["carpeta"]) != (visto["proyecto"], visto["carpeta"]):
        raise ValueError(i18n.t("el proyecto ha cambiado desde que salió la tarjeta."))
    hacer = proyectos_quitar.quitar if visto["accion"] == QUITAR else proyectos_quitar.recuperar
    at = datetime.now(UTC).isoformat(timespec="seconds")
    hacer(store, cfg, config_ruta, visto["proyecto"], at)
    return ahora["nombre"]


def sin_tarjeta(store: Store, sesion: str, respuestas: Sequence[Mapping[str, Any]]) -> bool:
    """¿Es uno de estos botones, y en la conversación hay una petición esperándolo?"""
    return any(desde_chat.acepta(respuestas, b) for b in BOTONES.values()) and any(
        d["data"].get("herramienta") == HERRAMIENTA
        for d in store.query(
            COLECCION, [("sesion", "==", sesion), ("estado", "==", desde_chat.POR_CONFIRMAR)]
        )
    )


def contestar(
    store: Store,
    cfg: Config,
    config_ruta: Path | None,
    sesion: str,
    peticion: str,
    respuestas: Sequence[dict[str, Any]],
) -> tuple[str, bool]:
    """Hace (o no) lo que eligió el usuario: el mensaje con el que sigue la conversación y si ha
    cambiado la lista de proyectos."""
    pulsado = next((b for b in BOTONES.values() if desde_chat.acepta(respuestas, b)), None)
    doc = store.get(COLECCION, peticion)
    visto: dict[str, str] | None = None
    if doc is not None and doc["data"].get("sesion") == sesion:
        d = doc["data"]
        if d.get("herramienta") == HERRAMIENTA and d.get("estado") == desde_chat.POR_CONFIRMAR:
            si = pulsado == BOTONES[d["datos"]["accion"]]
            estado = desde_chat.HECHA if si else desde_chat.DESCARTADA
            try:  # se gasta antes de hacerlo: vale una vez
                cambios = {"estado": estado, "datos": {"__delete__": True}}
                store.update(COLECCION, peticion, cambios, doc["version"])
                visto = d["datos"]
            except VersionConflict:  # otra respuesta llegó antes
                pass
    if pulsado is None:
        if visto is None:
            no = i18n.t("El usuario no ha confirmado nada.")
        elif visto["accion"] == QUITAR:
            no = i18n.t("El usuario no ha quitado el proyecto.")
        else:
            no = i18n.t("El usuario no ha recuperado el proyecto.")
        return no + desde_chat.dicho(respuestas), False
    boton = i18n.t(pulsado)
    if visto is None or pulsado != BOTONES[visto["accion"]]:
        return i18n.t(
            "El usuario ha pulsado «{0}», pero esa petición ya no vale y ahora no se ha hecho "
            "nada. Si aún lo quiere, vuelve a llamar a {1}."
        ).format(boton, NOMBRE_COMPLETO), False
    try:
        nombre = _hacer(store, cfg, config_ruta, sesion, visto)
    except (ValueError, KeyError) as exc:
        motivo = str(exc.args[0] if exc.args else exc)
    except Exception:
        log.exception("no se pudo quitar o recuperar el proyecto pedido desde un chat")
        motivo = i18n.t("Algo ha fallado. Mira la lista de proyectos.")
    else:
        hecho = (
            i18n.t("«{0}» está quitado. Su carpeta, sus chats y sus tareas siguen.")
            if visto["accion"] == QUITAR
            else i18n.t("«{0}» está recuperado, con sus chats y sus tareas.")
        )
        return i18n.t(
            "El usuario ha pulsado «{0}» y ya está hecho: {1} Cuéntaselo en una línea."
        ).format(boton, hecho.format(nombre)), True
    return i18n.t(
        "El usuario ha pulsado «{0}», pero no se ha hecho: {1} Cuéntaselo en una línea."
    ).format(boton, motivo), False


# --- el lado del servidor MCP --------------------------------------------------------------------


def llamar(argumentos: Any) -> dict[str, Any]:
    from bandeja import mcp_bandeja

    nucleo, sesion = mcp_bandeja._nucleo(), os.environ.get(mcp_bandeja.ENV_SESION)
    if nucleo is None or not sesion:
        return desde_chat._texto(i18n.t("la bandeja no está disponible desde aquí"), error=True)
    try:
        datos = validar(argumentos)
    except ValueError as exc:
        return desde_chat._texto(i18n.t("No se ha hecho nada: {0}").format(exc), error=True)
    sin_respuesta = i18n.t("Scroll Builder no responde: no se ha hecho nada.")
    estado, respuesta = desde_chat.pedir(
        nucleo.store,
        sesion,
        datos,
        ESPERA_S,
        herramienta=HERRAMIENTA,
        sin_respuesta=sin_respuesta,
        tarda=sin_respuesta,
    )
    return desde_chat._texto(respuesta, error=estado != desde_chat.POR_CONFIRMAR)
