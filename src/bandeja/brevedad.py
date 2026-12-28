"""Regla de brevedad de las conversaciones: respuestas de Claude más cortas.

`CLAUDE.md` ya pedía «respuestas cortas y directas» y aun así salían respuestas de 20 líneas: la
instrucción vaga no se cumple, una con número sí (medido sin conexión: 22 → 7 líneas, -48 % de
tokens de salida con la regla A). Esta regla se añade al system prompt de las conversaciones de la
persona (no de las tareas automáticas) y se apaga en Ajustes.

La configuración vive en `config/brevedad`: `{"modo": ..., "historial": [...]}`.
- `off`: sin regla extra.
- `a` (de serie): «máximo 5 líneas, la conclusión primero».
- `b`: «máximo 3 líneas»: más corta aún; en la prueba perdía bastante contenido útil.
- `ab`: experimento: cada conversación nueva recibe `a` o ninguna regla, al azar y para siempre
  (se guarda en la sesión como `brevedad`: `a` o `control`), para comparar luego.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from bandeja import i18n
from bandeja.store import Doc, Store, VersionConflict

COLECCION = "config"
DOC_ID = "brevedad"
QUIEN = "ajustes"
DEFECTO = "a"
CAMPO_SESION = "brevedad"

MODOS: dict[str, dict[str, str]] = {
    "off": {"nombre": "Sin regla", "ayuda": "Claude responde como antes, sin límite de longitud."},
    "a": {
        "nombre": "Corta (5 líneas)",
        "ayuda": "Máximo 5 líneas salvo que pidas más; la conclusión primero y los datos en "
        "tabla o gráfico.",
    },
    "b": {
        "nombre": "Muy corta (3 líneas)",
        "ayuda": "Máximo 3 líneas. Más corta, pero se queda sin matices.",
    },
    "ab": {
        "nombre": "Experimento",
        "ayuda": "La mitad de las conversaciones nuevas con la regla corta y la otra mitad sin "
        "ella, para medir qué cambia.",
    },
}

REGLAS: dict[str, str] = {
    "a": (
        "Brevedad: responde en 5 líneas como máximo salvo que la persona pida más detalle (el "
        "código, los ficheros, las tablas y los gráficos no cuentan). Empieza por la conclusión. "
        "Cuando haya datos, enséñalos en una tabla o un gráfico, no en prosa. No repitas lo "
        "que la persona ya sabe ni resumas lo que acabas de hacer."
    ),
    "b": (
        "Brevedad: 3 líneas como máximo (unas 60 palabras) salvo que la persona pida más (el "
        "código, los ficheros, las tablas y los gráficos no cuentan). Cuando haya datos, "
        "enséñalos en una tabla o un gráfico, no en prosa. "
        "Primero la conclusión o la decisión; "
        "después, solo lo imprescindible. Sin preámbulos, sin cierres y sin listas largas; si "
        "quiere más, lo pedirá."
    ),
}
HISTORIAL_MAX = 20


def _doc(store: Store) -> Doc | None:
    return store.get(COLECCION, DOC_ID)


def modo(store: Store) -> str:
    doc = _doc(store)
    valor = doc["data"].get("modo") if doc else None
    return valor if isinstance(valor, str) and valor in MODOS else DEFECTO


def leer(store: Store) -> dict[str, Any]:
    doc = _doc(store)
    historial = doc["data"].get("historial") if doc else None
    return {
        "modo": modo(store),
        "defecto": DEFECTO,
        "historial": [x for x in historial if isinstance(x, dict)]
        if isinstance(historial, list)
        else [],
        "version": doc["version"] if doc else 0,
    }


def guardar(store: Store, nuevo: str, if_version: int, by: str = QUIEN) -> Doc:
    """Cambia el modo. ValueError si no existe; VersionConflict si otro escribió antes."""
    if nuevo not in MODOS:
        raise ValueError(f"modo desconocido: {nuevo!r}")
    doc = _doc(store)
    actual = doc["version"] if doc else 0
    if if_version != actual:
        raise VersionConflict(COLECCION, DOC_ID, actual)
    previo = leer(store)
    entrada = {
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "by": by,
        "summary": f"{i18n.t(MODOS[previo['modo']]['nombre'])} → {i18n.t(MODOS[nuevo]['nombre'])}",
    }
    data = {
        "modo": nuevo,
        "historial": [*previo["historial"], entrada][-HISTORIAL_MAX:],
        "lastAction": {"by": by, "summary": i18n.t("Regla de brevedad cambiada en Ajustes")},
    }
    return store.set(COLECCION, DOC_ID, data, doc["version"] if doc else None)


def es_conversacion(sesion: Mapping[str, Any]) -> bool:
    """Una conversación de la persona: no una tarea ni una revisión ni una ronda automática."""
    return not any(
        sesion.get(k) for k in ("auto", "task", "review", "launcher", "orquestador", "trabajo")
    )


def azar(session_id: str) -> str:
    """Brazo del experimento, fijo por conversación y repartido al 50 %."""
    return "a" if hashlib.sha256(session_id.encode()).digest()[0] % 2 == 0 else "control"


def para_sesion(store: Store, session_id: str, sesion: Mapping[str, Any]) -> tuple[str | None, str]:
    """`(variante a anotar en la sesión, texto de la regla)`.

    La variante es `a`, `b` o `control` (solo en el experimento); sin regla, el texto es vacío.
    Con el interruptor en `off`, o en una tarea automática, devuelve `(None, "")`: no se aplica ni
    se anota nada, aunque la sesión ya tuviera una variante."""
    ajuste = modo(store)
    if ajuste == "off" or not es_conversacion(sesion):
        return None, ""
    if ajuste == "ab":
        previa = sesion.get(CAMPO_SESION)
        variante = previa if previa in ("a", "control") else azar(session_id)
    else:
        variante = ajuste
    return variante, i18n.t(REGLAS.get(variante, ""))
