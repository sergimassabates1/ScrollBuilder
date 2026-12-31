"""La carta «Rumbo» del Feed: cómo va cada proyecto, qué espera tu respuesta, cuánto queda de la
suscripción y qué irá primero. Apagada de serie (Ajustes, «Rumbo»), cada día o cada semana, y sin
gasto de suscripción: la monta el código con lo que ya hay en el tablero.
Con las tareas automáticas encendidas lleva su plan en orden (`automaticas.plan`).

- `GET  /api/rumbo`: la frecuencia y si hay un cambio de prioridad que deshacer.
- `PUT  /api/rumbo` `{frecuencia}`: `nunca`, `dia` o `semana`.
- `PUT  /api/rumbo/carta` `{periodo, primero?}`: la carta se da por vista y, con `primero`, esa
  tarea pasa a ser la primera de su proyecto (las demás urgentes listas bajan a alta).
- `POST /api/rumbo/deshacer`: devuelve las prioridades a como estaban.

Sale como mucho una carta por periodo, a partir de las 8:00, solo si algo ha cambiado desde la
anterior. Con «Pausar todo» no sale, y un proyecto en pausa no entra.
"""

from __future__ import annotations

import copy
import json
import logging
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import automaticas, bandeja, bloqueos, ciclo, i18n, objetivos, piezas, uso
from bandeja.config import Config
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Registro, Trabajo
from bandeja.store import DELETE, Store

log = logging.getLogger(__name__)

COLECCION, DOC = "config", "rumbo_feed"
CLAVE = "rumbo"  # la de `/api/bandeja`
FRECUENCIAS = ("nunca", "dia", "semana")
DESDE_HORA = 8
CADA_MINUTOS = 15
MAX_OBJETIVOS = 2
MAX_OTRAS = 2
_CERCA = ("semana", "dia", "mes", "destino")  # lo más concreto primero


def _datos(store: Store) -> dict[str, Any]:
    doc = store.get(COLECCION, DOC)
    return dict(doc["data"]) if doc else {}


def _guardar(store: Store, cambios: dict[str, Any]) -> None:
    doc = store.get(COLECCION, DOC)
    nuevo = {**(doc["data"] if doc else {}), **cambios}
    store.set(COLECCION, DOC, nuevo, doc["version"] if doc else None)


def frecuencia(store: Store) -> str:
    valor = _datos(store).get("frecuencia")
    return valor if valor in FRECUENCIAS else "nunca"


def periodo(cada: str, local: datetime, desde_hora: int = DESDE_HORA) -> str | None:
    if cada == "nunca" or local.hour < desde_hora:
        return None
    return local.date().isoformat() if cada == "dia" else local.strftime("%G-W%V")


def _esperas(store: Store, ahora: datetime) -> list[dict[str, Any]]:
    """Las preguntas que el Feed tiene puestas: sin lo dejado para más tarde ni lo descartado."""
    d = bandeja.items(store, None, ahora)
    return sorted([*d["preguntas"], *d["preguntas_chat"]], key=lambda i: str(i["since"]))


def _objetivo(store: Store, o: dict[str, Any], hoy: str) -> dict[str, Any]:
    doc = store.get(objetivos.COLECCION, o["id"])
    g = doc["data"] if doc else {}
    return {
        "id": o["id"],
        "titulo": str(g.get("short") or o["title"]),
        "hechas": o["hechas"],
        "total": o["total"],
        "vencido": isinstance(g.get("due"), str) and g["due"][:10] < hoy,
    }


def _proyecto(
    store: Store, cfg: Config, scope: str, esperas: list[dict[str, Any]], hoy: str
) -> dict[str, Any]:
    vivos = [o for o in objetivos.arbol(store, scope)["objetivos"] if o["status"] == "activo"]
    vivos.sort(key=lambda o: _CERCA.index(o["horizon"]))
    esperan = [i for i in esperas if i["scope"] == scope]
    return {
        "id": scope,
        "nombre": cfg.scopes[scope].name,
        "objetivos": [_objetivo(store, o, hoy) for o in vivos[:MAX_OBJETIVOS]],
        "esperan": [i["id"] for i in esperan],
        "espera": str(esperan[0]["title"]) if esperan else "",
    }


def _corta(t: dict[str, Any]) -> dict[str, Any]:
    return {"id": t["id"], "titulo": str(t.get("title") or t["id"])}


def foto(store: Store, cfg: Config, registro: Registro, ahora: datetime) -> dict[str, Any] | None:
    """Lo que dice la carta. None sin nada que contar (ni objetivos, ni esperas, ni tareas)."""
    parado = bloqueos.leer(store)
    scopes = [s for s in cfg.scopes if not parado.bloquea(s)]
    esperas = _esperas(store, ahora)
    hoy = ahora.astimezone().date().isoformat()
    proyectos = [_proyecto(store, cfg, s, esperas, hoy) for s in scopes]
    leido = automaticas.foto_del_tablero(store, ahora, cfg)
    primera, otras, encendidas, listas = automaticas.siguientes(store, cfg, registro, ahora, leido)
    if not primera and not any(p["objetivos"] or p["esperan"] for p in proyectos):
        return None
    primero = None
    if primera:
        scope = str(primera["scope"])
        primero = {**_corta(primera), "scope": scope, "proyecto": cfg.scopes[scope].name}
    semana = uso.leer(store, ahora)["windows"].get(uso.VENTANA_SEMANAL)
    return {
        "proyectos": proyectos,
        "primero": primero,
        "otras": [_corta(t) for t in otras[:MAX_OTRAS]],
        # Las que había al salir la carta, para no pisar lo que se cambie después
        "prioridades": {t["id"]: t.get("priority") for t in listas},
        "encendidas": encendidas,
        "plan": _plan(store, cfg, registro, ahora, leido),
        # Sin dato no se inventa: la carta lo dice
        "queda": max(0, round((1 - float(semana["utilization"])) * 100)) if semana else None,
        "renueva": semana.get("resetsAt") if semana else None,
    }


def _plan(
    store: Store, cfg: Config, registro: Registro, ahora: datetime, leido: Any
) -> dict[str, Any] | None:
    try:
        return automaticas.plan(store, cfg, registro, ahora, foto=leido)
    except Exception:  # sin plan la carta sigue; la Bandeja no se cae por él
        log.exception("rumbo: no se pudo calcular el plan")
        return None


class Memo:
    """La foto de la carta, para no rehacerla en cada lectura de la Bandeja. Vale mientras no se
    escriba nada en la base de datos (de los runs solo cuenta cuáles siguen vivos: sus pasos se
    escriben sin parar) y como mucho un minuto, por lo que solo cambia con la hora."""

    def __init__(self) -> None:
        self.seq: int | None = None
        self.clave: tuple[Any, ...] = ()
        self.valor: dict[str, Any] | None = None

    def foto(
        self, store: Store, cfg: Config, registro: Registro, ahora: datetime
    ) -> dict[str, Any] | None:
        seq, cambios = store.changes_since(self.seq if self.seq is not None else 1 << 62)
        vivos = store.list_in("runs", "status", list(ciclo.VIVOS), sin=("steps",))
        clave = (
            str(store.path),
            int(ahora.timestamp() // 60),
            tuple(sorted((r["id"], r["data"].get("status")) for r in vivos)),
        )
        if clave != self.clave or self.seq is None or seq < self.seq or _cuenta(cambios):
            self.valor = foto(store, cfg, registro, ahora)
            self.clave = clave
            if store.seq is not None:  # de una foto: lo escrito después de hacerla no está visto
                seq = min(seq, store.seq)
        self.seq = seq
        return copy.deepcopy(self.valor)


def _cuenta(cambios: list[tuple[str, str]]) -> bool:
    return any(coll != "runs" for coll, _ in cambios)


class Cambiada(ValueError):
    """Las prioridades ya no son las que enseñaba la carta: no se pisa lo que se cambió después."""


def _firma(f: dict[str, Any]) -> str:
    """Lo que cuenta como cambio: objetivos y su avance, lo que espera y qué va primero. El uso de
    la suscripción cambia solo y no cuenta."""
    return json.dumps(
        [
            [[p["id"], p["objetivos"], p["esperan"]] for p in f["proyectos"]],
            (f["primero"] or {}).get("id"),
        ],
        sort_keys=True,
    )


def preparar(
    store: Store, cfg: Config, registro: Registro, ahora: datetime, desde_hora: int = DESDE_HORA
) -> bool:
    """La carta de este periodo, si toca y hay algo nuevo. True si ha salido una."""
    previo = _datos(store)
    clave = periodo(frecuencia(store), ahora.astimezone(), desde_hora)
    if clave is None or previo.get("periodo") == clave or bloqueos.leer(store).todo:
        return False
    f = foto(store, cfg, registro, ahora)
    if f is None or (firma := _firma(f)) == previo.get("firma"):
        return False
    _publicar(store, clave, f, firma, ahora)
    return True


def _publicar(store: Store, clave: str, f: dict[str, Any], firma: str, ahora: datetime) -> None:
    at = ahora.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    _guardar(store, {"periodo": clave, "firma": firma, "carta": {**f, "at": at}, "visto": False})


def al_dia(store: Store, cfg: Config, registro: Registro, ahora: datetime) -> None:
    """Rehace la carta que está puesta con lo de ahora, sin esperar al periodo siguiente."""
    f = foto(store, cfg, registro, ahora)
    if f is None:
        _guardar(store, {"visto": True})
    else:
        _publicar(store, _datos(store)["periodo"], f, _firma(f), ahora)


def tarjetas(
    store: Store,
    cfg: Config,
    registro: Registro,
    scope: str | None,
    ahora: datetime,
    memo: Memo | None = None,
) -> list[dict[str, Any]]:
    """La carta pendiente, o nada. Es de todos los proyectos: no sale al mirar uno solo.

    Lo que dice se lee al enseñarla (la semana, qué va primero y quién espera); de cuando salió
    quedan las prioridades, para no pisar lo que se cambie después."""
    d = _datos(store)
    carta = d.get("carta")
    if scope or not carta or d.get("visto") or frecuencia(store) == "nunca":
        return []
    if bloqueos.leer(store).todo:
        return []
    mirar = memo.foto if memo else foto
    if (viva := mirar(store, cfg, registro, ahora)) is None:
        return []
    return [
        {
            **viva,
            "prioridades": carta["prioridades"],
            "key": f"ru:{d['periodo']}",
            "id": d["periodo"],
            "scope": "*",
            "since": carta["at"],
        }
    ]


def _prioridad(store: Store, tid: str, valor: int | None, resumen: str, ahora: datetime) -> None:
    doc = store.get("tasks", tid)
    assert doc is not None
    at = ahora.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    patch = {
        "priority": {DELETE: True} if valor is None else valor,
        "updatedAt": at,
        "lastAction": {"at": at, "by": "yo", "summary": resumen},
    }
    store.update("tasks", tid, patch, doc["version"])


def primero(store: Store, cfg: Config, registro: Registro, tid: str, ahora: datetime) -> None:
    """Esa tarea, la primera de su proyecto. `Cambiada` si ya no está lista o si las prioridades
    no son las que enseñaba la carta."""
    primera, otras, _, _ = automaticas.siguientes(store, cfg, registro, ahora)
    doc = store.get("tasks", tid)
    listas = ([primera] if primera else []) + otras
    vistas = (_datos(store).get("carta") or {}).get("prioridades") or {}
    cambiada = any(
        t.get("priority") != vistas[t["id"]] if t["id"] in vistas else t.get("priority") == 1
        for t in listas  # una urgente nueva también bajaría sin haberla visto
    )
    if doc is None or cambiada or tid not in {t["id"] for t in listas}:
        raise Cambiada(
            i18n.t("Las prioridades han cambiado desde que salió la carta: no he tocado nada.")
        )
    previas: dict[str, list[int | None]] = {}
    for t in listas:
        antes = t.get("priority")
        if t["id"] != tid and antes == 1:
            previas[t["id"]] = [antes, 2]
    previas[tid] = [doc["data"].get("priority"), 1]
    # Antes de escribir: aunque se corte a medias, se puede deshacer
    _guardar(store, {"cambio": previas})
    for i, (antes, despues) in previas.items():
        if antes != despues:
            resumen = i18n.t("Rumbo: va primero") if i == tid else i18n.t("Rumbo: baja a alta")
            _prioridad(store, i, despues, resumen, ahora)


def deshacer(store: Store, ahora: datetime) -> None:
    """Las prioridades de antes, salvo en las tareas que alguien haya cambiado después."""
    for tid, (antes, despues) in (_datos(store).get("cambio") or {}).items():
        doc = store.get("tasks", tid)
        if doc is not None and doc["data"].get("priority") == despues and antes != despues:
            _prioridad(store, tid, antes, i18n.t("Rumbo: prioridad deshecha"), ahora)
    _guardar(store, {"cambio": None})


def rutas(n: Nucleo) -> list[BaseRoute]:
    assert n.protegido and n.leer_json and n.ahora
    protegido, leer_json, ahora = n.protegido, n.leer_json, n.ahora
    activa = piezas.propias(n.cfg)  # con las piezas de otra extensión, su Rumbo es el suyo

    def estado() -> dict[str, Any]:
        return {
            "disponible": activa,
            "frecuencia": frecuencia(n.store),
            "deshacer": bool(_datos(n.store).get("cambio")),
        }

    def disponible() -> None:
        if not activa:
            raise ErrorHttp(404, {"error": "no disponible"})

    @protegido(False)
    async def ver(_request: Request) -> Response:
        return JSONResponse(estado())

    @protegido(True)
    async def configurar(request: Request) -> Response:
        disponible()
        cada = (await leer_json(request)).get("frecuencia")
        if cada not in FRECUENCIAS:
            raise ValueError(i18n.t("frecuencia: nunca, dia o semana"))
        _guardar(n.store, {"frecuencia": cada})
        preparar(n.store, n.cfg, n.registro or Registro(), ahora(), desde_hora=0)
        return JSONResponse(estado())

    @protegido(True)
    async def contestar(request: Request) -> Response:
        disponible()
        body = await leer_json(request)
        if body.get("periodo") != _datos(n.store).get("periodo"):
            raise ErrorHttp(409, {"error": i18n.t("Esa carta ya no vale.")})
        if tid := body.get("primero"):
            try:
                primero(n.store, n.cfg, n.registro or Registro(), str(tid), ahora())
            except Cambiada as exc:  # la web avisa y recarga: sale ya como está
                al_dia(n.store, n.cfg, n.registro or Registro(), ahora())
                raise ErrorHttp(409, {"error": str(exc)}) from None
        _guardar(n.store, {"visto": True})
        return JSONResponse(estado())

    @protegido(True)
    async def volver(request: Request) -> Response:
        disponible()
        deshacer(n.store, ahora())
        if (await leer_json(request)).get("carta"):  # deshecho desde el Feed: la carta vuelve
            _guardar(n.store, {"visto": False})
        return JSONResponse(estado())

    return [
        Route("/api/rumbo", ver),
        Route("/api/rumbo", configurar, methods=["PUT"]),
        Route("/api/rumbo/carta", contestar, methods=["PUT"]),
        Route("/api/rumbo/deshacer", volver, methods=["POST"]),
    ]


async def _vuelta(n: Nucleo, ahora: datetime) -> bool:
    return preparar(n.store, n.cfg, n.registro or Registro(), ahora)


def enganchar(fabrica: Any) -> Any:
    """Suma la carta y su trabajo a la extensión que da `fabrica` (el Mazo)."""

    def con(cfg: Config) -> Extension:
        e: Extension = fabrica(cfg)
        previos, sus_rutas = e.bandeja, e.rutas
        memo = Memo()
        nucleo: dict[str, Nucleo] = {}  # para que la carta cuente los límites como su trabajo

        def con_nucleo(n: Nucleo) -> Any:
            nucleo["n"] = n
            return sus_rutas(n) if sus_rutas else []

        def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
            antes = previos(store, scope, ahora) if previos else {}
            registro = (n.registro if (n := nucleo.get("n")) else None) or Registro()
            return {**antes, CLAVE: tarjetas(store, cfg, registro, scope, ahora, memo)}

        trabajo = Trabajo("rumbo", _vuelta, cada_minutos=CADA_MINUTOS)
        return replace(e, rutas=con_nucleo, bandeja=items, trabajos=[*e.trabajos, trabajo])

    return con
