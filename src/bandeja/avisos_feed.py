"""Lo que hay en el Feed, para el aviso «3 consultas en el Feed» y el número del icono.

Se cuenta todo (también resultados, objetivos, el Rumbo y lo que puede esperar), igual que lo cuenta
la web (`repartir` y `separarPreguntas` de `mazo_web/cartas-puro.js`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bandeja import bandeja, mazo_voz
from bandeja import mazo_preferencias as preferencias
from bandeja.extensiones import Registro
from bandeja.store import Store

# Las claves de `/api/bandeja` que el Feed reparte como cartas: `FUENTES` de cartas-puro.js y las
# que registra cada tipo (`fuentes: [{clave}]`). `test_avisos_feed.py` falla si la web tiene otra.
CLAVES = (
    "preguntas",
    "preguntas_chat",
    "visuales_por_juzgar",
    "avisos_editor",
    "recordatorios",
    "al_renovar",
    "resultados",
    "rumbo",
    "oportunidades",
    "reparto_semanal",
    "encender_tareas",
    "objetivos_por_validar",
    "objetivos_cumplidos",
    "siguientes",
    "esperan",
    "publicar_pendientes",
)


@dataclass(frozen=True)
class Carta:
    titulo: str
    n: int = 1  # una consulta con varias preguntas son varias publicaciones
    since: str = ""  # desde cuándo está: el aviso dice la última


def _titulo(it: dict[str, Any]) -> str:
    redaccion = it.get("redaccion") or {}
    propio = it.get("titulo") or it.get("title") or it.get("nombre")  # `siguientes`: el proyecto
    return str(redaccion.get("titulo") or propio or "").strip()


def _publicaciones(it: dict[str, Any], hechas: Any) -> int:
    """Las preguntas de una consulta que faltan; con todas guardadas, vuelven todas."""
    n = len(it.get("questions") or [])
    faltan = n - len(hechas) if isinstance(hechas, dict) else n
    return max(1, faltan if faltan > 0 else n)


def cartas(
    store: Store,
    registro: Registro | None,
    ahora: datetime,
    ficha_de: Callable[[str], dict[str, Any] | None] | None,
) -> dict[str, Carta]:
    """Clave → carta de todo lo que el Feed enseña ahora, sin los tipos silenciados. `ficha_de`
    (`Visuales.ficha`), como en `/api/bandeja`: sin ella cuenta los conceptos ya construidos."""
    foto = store.foto()
    b = bandeja.items(foto, None, ahora, ficha_de, registro)
    fuera: set[str] = set()
    if callar := preferencias.silenciados(store):
        todas = mazo_voz.cartas(foto, ahora, con_ocultas=True)
        dentro = {c.tarjeta.key for c in preferencias.filtrar(todas, callar)}
        fuera = {c.tarjeta.key for c in todas} - dentro
    parciales = b.get("parciales") or {}
    out: dict[str, Carta] = {}
    for clave in CLAVES:
        lista = b.get(clave)
        for it in lista if isinstance(lista, list) else []:
            key = it.get("key") if isinstance(it, dict) else None
            # Un envío que espera la hora no pide nada: no es una consulta.
            if not key or key in fuera or it.get("espera"):
                continue
            n = _publicaciones(it, parciales.get(it.get("id"))) if clave == "preguntas_chat" else 1
            out[str(key)] = Carta(_titulo(it), n, str(it.get("since") or ""))
    return out
