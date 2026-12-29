"""Las tareas que esperan algo de la persona, en el Feed: las que son suyas (`owner: "yo"`) y se
pueden hacer ya. Sus preguntas, recordatorios y resultados tienen cada uno su carta; esto es el
resto, que antes solo se veía en «En directo».

Para no inundar, por proyecto salen solas como mucho `SUELTAS` (las que frenan trabajo de Claude o
vencen pronto) y las demás van juntas en una carta con su lista.

Se engancha a la extensión del Mazo con `@esperan.enganchar`. Todo local, sin modelos.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from bandeja import automaticas, bandeja, directo, i18n, mazo_voz
from bandeja.store import Store
from bandeja.tareas import es_recordatorio, espera_al_usuario

if TYPE_CHECKING:
    from bandeja.config import Config
    from bandeja.extensiones import Extension

CLAVE = "esperan"  # la de `/api/bandeja`
SUELTAS = 3  # cartas propias por proyecto
PRONTO = timedelta(days=3)  # una que vence antes va en su propia carta
RESUMEN_MAX = 220
DETALLE_MAX = 1500
FRASE_VOZ = "Hay tareas que esperan algo tuyo."


def _plano(texto: str) -> str:
    """El markdown de una descripción, como texto corrido."""
    sin_enlaces = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    return " ".join(re.sub(r"[*`#>]+", "", sin_enlaces).split())


def _corto(texto: str, tope: int) -> str:
    return texto if len(texto) <= tope else texto[: tope - 1].rsplit(" ", 1)[0] + "…"


def _se_ve_entera(t: dict[str, Any]) -> bool:
    """Si la carta enseña todo lo que Claude recibiría: sin encargo aparte (`prompt`), sin cortar la
    descripción y sin perder ningún enlace. Si no, antes de dársela hay que abrir la tarea."""
    desc = str(t.get("desc") or "")
    entero = _plano(desc)
    if t.get("prompt") or len(entero) > DETALLE_MAX or "](" in desc:
        return False
    return all(u in entero for u in re.findall(r"https?://[^\s)\]>]+", desc))


def _vence_pronto(t: dict[str, Any], ahora: datetime) -> bool:
    due = str(t.get("due") or "")[:10]
    return bool(due) and due <= (ahora + PRONTO).date().isoformat()


def _esperando(store: Store, cfg: Config, ahora: datetime) -> list[tuple[dict[str, Any], Any]]:
    """(fila de `directo.humanas`, tarea) de lo que ya se puede hacer, en su orden. Cuentan los
    proyectos del foco y los de las tareas automáticas: en ellos Claude trabaja y puede quedarse
    esperando."""
    activos = set(automaticas.leer(store).proyectos)
    filas = directo.humanas(store, ahora, tambien=activos)["t"]
    tareas = {d["id"]: d for d in store.list("tasks")}
    fichas = {d["id"]: d["data"] for d in store.list("scopes")}
    con_run = directo.tareas_con_run(store)
    out = []
    for fila in filas:
        doc = tareas.get(fila["id"])
        if doc is None or fila["pregunta"]:
            continue  # las preguntas ya tienen su carta
        t = doc["data"]
        ficha = fichas.get(fila["s"]) or {}
        if ficha.get("type") == "personal" or (ficha.get("fuera") and "quitado" in ficha):
            continue
        if fila["s"] not in cfg.scopes or es_recordatorio(t) or espera_al_usuario(t):
            continue
        lane: dict[str, Any] = t["lane"] if isinstance(t.get("lane"), dict) else {}
        en_otras_manos = t.get("status") == "running" and lane.get("by") not in (None, "", "yo")
        # Recién contestada y sin ser expresamente suya: la tiene Claude, ya no la persona.
        q = t.get("question")
        contestada = isinstance(q, dict) and bool(q.get("answer")) and t.get("owner") != "yo"
        if t.get("status") == "blocked-question" or fila["id"] in con_run or en_otras_manos:
            continue
        if contestada and t.get("status") == "running":
            continue
        out.append((fila, doc))
    return out


def tarjetas(store: Store, cfg: Config, scope: str | None, ahora: datetime) -> list[dict[str, Any]]:
    """Las cartas: primero las sueltas y luego, por proyecto, la que junta el resto."""
    por_proyecto: dict[str, list[tuple[dict[str, Any], Any]]] = {}
    for fila, doc in _esperando(store, cfg, ahora):
        if scope is None or fila["s"] == scope:
            por_proyecto.setdefault(fila["s"], []).append((fila, doc))
    sueltas: list[dict[str, Any]] = []
    juntas: list[dict[str, Any]] = []
    for pid, todas in sorted(por_proyecto.items()):
        urgentes = [
            (f, d) for f, d in todas if f["bloquea"] > 0 or _vence_pronto(d["data"], ahora)
        ][:SUELTAS]
        resto = [(f, d) for f, d in todas if all(f["id"] != u["id"] for u, _ in urgentes)]
        if len(resto) == 1:  # una lista de una sola no junta nada
            urgentes, resto = [*urgentes, *resto], []
        for fila, doc in urgentes:
            sueltas.append(_suelta(store, cfg, fila, doc))
        if resto:
            desde = min(f["desde"] for f, _ in resto)
            juntas.append(
                {
                    "key": f"y:resto-{pid}",
                    "id": pid,
                    "scope": pid,
                    "proyecto": cfg.scopes[pid].name,
                    "title": i18n.t("Te esperan en {0}").format(cfg.scopes[pid].name),
                    "since": desde,
                    "tareas": [{"id": f["id"], "title": f["titulo"]} for f, _ in resto],
                }
            )
    apartadas = {d["id"]: d["data"] for d in store.list(bandeja.MAZO)}
    return [c for c in [*sueltas, *juntas] if not bandeja._apartada(apartadas.get(c["key"]), ahora)]


def _suelta(store: Store, cfg: Config, fila: dict[str, Any], doc: Any) -> dict[str, Any]:
    t = doc["data"]
    desc = str(t.get("desc") or "")
    primero = _plano(next((p for p in desc.split("\n\n") if _plano(p)), ""))
    entero = _plano(desc)
    return {
        "key": f"y:{fila['id']}@{fila['desde']}"[:200],
        "id": fila["id"],
        "scope": fila["s"],
        "title": fila["titulo"],
        "texto": _corto(primero, RESUMEN_MAX),
        "detalle": _corto(entero, DETALLE_MAX) if len(entero) > len(primero[:RESUMEN_MAX]) else "",
        "since": fila["desde"],
        "due": str(t["due"]) if t.get("due") else None,
        "bloquea": fila["bloquea"],
        "version": doc["version"],
        "claude": _se_ve_entera(t) and automaticas.puede_darse(store, cfg, t),
    }


_CFG: list[Config] = []  # la de la instalación, para la voz


def _voz_fuente(store: Store, ahora: datetime) -> dict[str, Any]:
    return {CLAVE: tarjetas(store, _CFG[-1], None, ahora)}


def _voz_carta(it: dict[str, Any], ahora: datetime) -> tuple[mazo_voz.Carta, int]:
    nivel = mazo_voz.nivel_cubo(ahora)
    t = mazo_voz.tarjeta_simple(
        key=it["key"],
        titulo=it["title"],
        tipo="esperan",
        clave="esperan",
        proyecto=it["scope"] or None,
        prioridad=mazo_voz.prioridad_de(nivel),
    )
    return mazo_voz.Carta(t, "esperan", it, resoluble=False), nivel


def enganchar(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Suma estas cartas a la extensión que da `fabrica`, sin pisar lo que ya traiga."""

    def con(cfg: Config) -> Extension:
        e = fabrica(cfg)
        items_e = e.bandeja
        _CFG[:] = [cfg]
        mazo_voz.registrar_fuente(_voz_fuente)
        mazo_voz.registrar_cartas(CLAVE, _voz_carta)
        mazo_voz.registrar_fuera("esperan", i18n.t(FRASE_VOZ))

        def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
            previos = items_e(store, scope, ahora) if items_e else {}
            return {**previos, CLAVE: tarjetas(store, cfg, scope, ahora)}

        return replace(e, bandeja=items)

    return con
