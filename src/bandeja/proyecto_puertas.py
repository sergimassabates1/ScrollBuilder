"""Lo que hay detrás de las cuatro puertas de un proyecto en «Proyectos»: marca, trabajo, finanzas y
contenido. Solo lee lo que la app ya guarda; lo que no tiene fuente sale vacío, nunca estimado.

De finanzas no hay ni ingresos ni gastos por proyecto: solo las tareas del área."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from bandeja import ajustes_proyecto_web, areas, publicar, reparto
from bandeja.extensiones import Nucleo
from bandeja.objetivos_vista import SIN_AVANZAR, terminada
from bandeja.proyecto_nuevo.marca import texto_identidad
from bandeja.tareas import KIND_RECORDATORIO, lane_vivo
from bandeja.tareas import estado as estado_tarea
from bandeja.visuales import Visuales

_HEX = re.compile(r"#[0-9a-fA-F]{6}")
HECHAS_MAX = 20
FINANZAS_MAX = 30
PIEZAS_MAX = 24
CERRADAS = ("done", "cancelled")


def _letra(nucleo: Nucleo, sid: str) -> str | None:
    """La letra con la que nació, si se creó con «Crear logo y marca»."""
    for doc in nucleo.store.list("proyecto_nuevo"):
        datos = doc["data"]
        if doc["id"].startswith("creado-") and datos["respuesta"]["id"] == sid:
            letra = (datos.get("marca") or {}).get("fuente")
            return letra if isinstance(letra, str) and letra else None
    return None


def marca(nucleo: Nucleo, sid: str) -> dict[str, Any]:
    doc = nucleo.store.get("scopes", sid) or {"id": sid, "data": {}, "version": 0}
    x = ajustes_proyecto_web.identidad(nucleo, sid, doc)
    guardada = doc["data"].get("identidad")
    lista = guardada.get("colores") if isinstance(guardada, dict) else None
    colores = [c for c in lista or [] if isinstance(c, str) and _HEX.fullmatch(c)]
    letra = _letra(nucleo, sid)
    texto = str(x["texto"]).strip()
    # La frase que puso la app al crearlo repite colores y letra: no se enseña dos veces.
    if colores and texto == texto_identidad(colores, letra):
        texto = ""
    return {
        "logo": x["logo"],
        "colores": colores,
        "letra": letra,
        "texto": texto,
        "imagenes": [{"id": i["id"], "pie": i["pie"]} for i in x["imagenes"] if not i["falta"]],
        "web": x["web"],
    }


def _titulo(t: Mapping[str, Any]) -> str:
    return str(t.get("title") or t["id"])


def _de(nucleo: Nucleo, sid: str) -> list[dict[str, Any]]:
    return [
        {"id": d["id"], **d["data"]}
        for d in nucleo.store.list("tasks")
        if d["data"].get("scope") == sid and d["data"].get("kind") != KIND_RECORDATORIO
    ]


def _hechas(tareas: list[dict[str, Any]]) -> list[tuple[datetime, dict[str, Any]]]:
    hechas = [(c, t) for t in tareas if estado_tarea(t) == "done" and (c := terminada(t))]
    return sorted(hechas, key=lambda x: (x[0], x[1]["id"]), reverse=True)


def _trabajo(tareas: list[dict[str, Any]], ahora: datetime) -> dict[str, Any]:
    abiertas = [t for t in tareas if estado_tarea(t) not in CERRADAS]
    semana = [t for c, t in _hechas(tareas) if ahora - c <= SIN_AVANZAR]
    return {
        "abiertas": len(abiertas),
        "enMarcha": sum(estado_tarea(t) == "running" and lane_vivo(t, ahora) for t in abiertas),
        "enCola": sum(estado_tarea(t) == "frontier" for t in abiertas),
        "hechasSemana": len(semana),
        "hecho": [{"id": t["id"], "titulo": _titulo(t)} for t in semana[:HECHAS_MAX]],
    }


def _finanzas(tareas: list[dict[str, Any]]) -> dict[str, Any]:
    suyas = [t for t in tareas if areas.area_de(t) == "finanzas" and estado_tarea(t) != "cancelled"]
    suyas.sort(key=lambda t: (estado_tarea(t) == "done", t["id"]))
    return {
        "total": len(suyas),
        "tareas": [
            {"id": t["id"], "titulo": _titulo(t), "hecha": estado_tarea(t) == "done"}
            for t in suyas[:FINANZAS_MAX]
        ],
    }


def _publicada(nucleo: Nucleo, sid: str) -> str | None:
    """La dirección de su web, solo si lo publicado se comprobó que responde: la del destino al
    que salió la versión actual (la receta puede haber cambiado después)."""
    doc = nucleo.store.get(publicar.COLECCION, sid)
    d = doc["data"] if doc else {}
    if not d.get("publicada"):
        return None
    versiones = {v["id"]: v for v in d.get("versiones") or []}
    url = ((versiones.get(d.get("actual")) or {}).get("destino") or {}).get("url")
    return url if isinstance(url, str) and url.startswith(("https://", "http://")) else None


def _retirada(t: Mapping[str, Any]) -> bool:
    """Cancelada o con el encargo abandonado: lo suyo no cuenta como entregado."""
    veredicto = t.get("veredicto")
    abandonada = isinstance(veredicto, dict) and veredicto.get("accion") == "abandonar"
    return abandonada or estado_tarea(t) == "cancelled"


def _contenido(nucleo: Nucleo, sid: str, tareas: list[dict[str, Any]]) -> dict[str, Any]:
    """Lo que entregaron sus tareas (lo más reciente primero; `total` cuenta también lo que no
    cabe) y la web publicada."""
    almacen = Visuales(nucleo.cfg.visuales, ())
    piezas: list[dict[str, Any]] = []
    vistas: set[str] = set()
    for t in sorted(tareas, key=lambda t: str(t.get("doneAt") or t.get("updatedAt") or ""))[::-1]:
        entrega = t.get("deliverable")
        if _retirada(t) or not isinstance(entrega, dict):
            continue
        for vid in entrega.get("visuales") or []:
            if isinstance(vid, str) and vid not in vistas and (ficha := almacen.ficha(vid)):
                vistas.add(vid)
                piezas.append({**ficha, "tarea": _titulo(t)})
    return {
        "piezas": piezas[:PIEZAS_MAX],
        "total": len(piezas),
        "web": _publicada(nucleo, sid),
    }


def puertas(nucleo: Nucleo, sid: str, ahora: datetime) -> dict[str, Any]:
    tareas = _de(nucleo, sid)
    gasto = reparto.compartido(nucleo.store, nucleo.cfg).de_proyecto(sid, ahora, espera=0.5)
    return {
        "marca": marca(nucleo, sid),
        "trabajo": {**_trabajo(tareas, ahora), "tokens": gasto},
        "finanzas": _finanzas(tareas),
        "contenido": _contenido(nucleo, sid, tareas),
    }
