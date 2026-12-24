"""Recordatorios: una tarea de la persona (`kind: "recordatorio"`, `owner: "yo"`) que vuelve al
Feed cuando toca, con «Hecho», «Más tarde» y «Descartar». Nunca bloquea a otra tarea.

`recordatorio.recordarEl` es cuándo toca: `AAAA-MM-DD` (desde las 9:00) o `AAAA-MM-DDTHH:MM`, en la
hora del equipo. «Más tarde» es el `snoozeUntil` de cualquier tarea. Todo local, sin modelos.

Se engancha a la extensión del Mazo con `@recordatorios.enganchar`; Claude los crea con
`bandeja tablero recordar`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, time
from typing import TYPE_CHECKING, Any

from starlette.responses import JSONResponse
from starlette.routing import Route

from bandeja import i18n, mazo_voz
from bandeja.linea import anadir, entrada
from bandeja.store import Doc, Store, VersionConflict
from bandeja.tareas import KIND_RECORDATORIO, es_recordatorio

if TYPE_CHECKING:
    from starlette.requests import Request

    from bandeja.config import Config
    from bandeja.extensiones import Extension, Nucleo

ABIERTOS = ("frontier", "pending", "running")
HORA = time(9)  # la de un recordatorio con día y sin hora
PREFIJO = "REC"
FRASE_VOZ = "Hay un recordatorio."
REGLA = (
    "Si la persona te pide que le recuerdes algo, créalo con `bandeja tablero recordar "
    '--titulo "…" --cuando AAAA-MM-DD[THH:MM]` (hora del equipo; `--detalle` es opcional). '
    "No es para tu propio trabajo."
)


def _iso(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def instante(valor: Any) -> datetime | None:
    """El momento que dice `recordarEl` (o un `snoozeUntil`); None si no se entiende."""
    if not isinstance(valor, str):
        return None
    try:
        d = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if len(valor.strip()) == 10:
        d = datetime.combine(d.date(), HORA)
    return d if d.tzinfo else d.astimezone()  # sin zona: la del equipo


def _cuando(t: dict[str, Any]) -> datetime | None:
    r = t.get("recordatorio")
    return instante(r.get("recordarEl")) if isinstance(r, dict) else None


def llegado(t: dict[str, Any], ahora: datetime) -> bool:
    """¿Ha llegado su fecha? Sin fecha (o ilegible) toca ya: mejor verlo que perderlo."""
    d = _cuando(t)
    return d is None or d <= ahora


def tarjetas(store: Store, scope: str | None, ahora: datetime) -> list[dict[str, Any]]:
    """Los recordatorios que tocan ahora, el que más lleva esperando primero."""
    out = []
    for doc in store.list("tasks"):
        t = doc["data"]
        if (
            not es_recordatorio(t)
            or t.get("owner") != "yo"
            or t.get("status") not in ABIERTOS
            or t.get("later")
            or (scope and t.get("scope") != scope)
            or not llegado(t, ahora)
        ):
            continue
        pospuesto = instante(t.get("snoozeUntil"))
        if pospuesto and pospuesto > ahora:
            continue
        desde = max((d for d in (_cuando(t), pospuesto) if d), default=None)
        since = _iso(desde) if desde else str(t.get("createdAt") or "")
        out.append(
            {
                "key": f"r:{doc['id']}@{since}"[:200],
                "id": doc["id"],
                "scope": str(t.get("scope") or ""),
                "title": str(t.get("title") or doc["id"]),
                "texto": str(t.get("desc") or ""),
                "since": since,
                "version": doc["version"],
            }
        )
    return sorted(out, key=lambda c: (c["since"], c["id"]))


def nuevo(
    store: Store,
    *,
    titulo: str,
    cuando: str,
    detalle: str = "",
    scope: str = "",
    ahora: datetime | None = None,
) -> tuple[str, dict[str, Any]]:
    """El id libre y el documento de un recordatorio, sin escribirlo."""
    titulo = " ".join(titulo.split())
    if not titulo:
        raise ValueError(i18n.t("falta el título del recordatorio"))
    if instante(cuando) is None:
        raise ValueError(i18n.t("la fecha va como AAAA-MM-DD o AAAA-MM-DDTHH:MM"))
    at = _iso(ahora or datetime.now(UTC))
    # aquí dentro: `llamada.encargo` importa `bandeja.bandeja`, que importa este módulo
    from bandeja.llamada.encargo import siguiente_id

    return siguiente_id(store, PREFIJO), {
        "scope": scope,
        "owner": "yo",
        "kind": KIND_RECORDATORIO,
        "status": "frontier",
        "priority": 2,
        "title": titulo,
        "desc": detalle.strip(),
        "recordatorio": {"recordarEl": cuando.strip()},
        "blockedBy": [],
        "createdAt": at,
        "updatedAt": at,
        "lastAction": {"at": at, "by": "yo", "summary": i18n.t("Recordatorio creado")},
        "timeline": [entrada(at, "frontier", "yo")],
    }


def cerrar(store: Store, tid: str, *, if_version: int, hecho: bool, ahora: datetime) -> Doc:
    """«Hecho» la deja en `done`; «Descartar», en `cancelled`."""
    doc = store.get("tasks", tid)
    if doc is None:
        raise KeyError(tid)
    if doc["version"] != if_version:
        raise VersionConflict("tasks", tid, doc["version"])
    t = doc["data"]
    if not es_recordatorio(t) or t.get("status") not in ABIERTOS:
        raise ValueError(i18n.t("{0} no es un recordatorio abierto").format(tid))
    at, estado = _iso(ahora), "done" if hecho else "cancelled"
    resumen = i18n.t("Recordatorio hecho") if hecho else i18n.t("Recordatorio descartado")
    return store.update(
        "tasks",
        tid,
        {
            "status": estado,
            "timeline": anadir(t.get("timeline"), entrada(at, estado, "yo")),
            "updatedAt": at,
            "lastAction": {"at": at, "by": "yo", "summary": resumen},
            **({"doneOn": ahora.astimezone().date().isoformat()} if hecho else {}),
        },
        if_version,
    )


def rutas(n: Nucleo) -> list[Route]:
    assert n.protegido and n.leer_json and n.version and n.ahora  # los pone el servidor
    leer, version, ahora = n.leer_json, n.version, n.ahora

    def ruta(accion: str, hecho: bool) -> Route:
        async def responder(request: Request) -> JSONResponse:
            body = await leer(request)
            tid = request.path_params["id"]
            doc = cerrar(n.store, tid, if_version=version(body), hecho=hecho, ahora=ahora())
            return JSONResponse(doc)

        protegida = n.protegido(True)(responder)  # type: ignore[misc]
        return Route(f"/api/recordatorios/{{id}}/{accion}", protegida, methods=["POST"])

    return [ruta("hecho", True), ruta("descartar", False)]


def editar(store: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
    """Con el Feed, un recordatorio tiene su carta: fuera de «acciones»; pospuesto, se marca para
    que «Pospuestas» lo traiga o lo descarte como recordatorio."""

    def es(it: dict[str, Any]) -> bool:
        doc = store.get("tasks", str(it.get("id")))
        return doc is not None and es_recordatorio(doc["data"])

    return {
        **items,
        "acciones_tuyas": [i for i in items.get("acciones_tuyas") or [] if not es(i)],
        "pospuestas": [
            {**i, "tipo": "recordatorio"} if es(i) else i for i in items.get("pospuestas") or []
        ],
    }


def avisos(store: Store, ahora: datetime) -> list[tuple[str, dict[str, Any]]]:
    """Un push por cada vez que toca: posponerlo y que vuelva da otro."""
    return [
        (
            f"rec:{c['id']}:{c['since']}",
            {
                "title": i18n.t("Recordatorio: {0}").format(c["title"])[:120],
                "body": (c["texto"] or i18n.t("Hecho, más tarde o descartar."))[:200],
                "tag": f"sb-rec-{c['id']}",
                "mazo": c["key"],
                "tarea": c["id"],
            },
        )
        for c in tarjetas(store, None, ahora)
    ]


def _voz_fuente(store: Store, ahora: datetime) -> dict[str, Any]:
    return {"recordatorios": tarjetas(store, None, ahora)}


def _voz_carta(it: dict[str, Any], ahora: datetime) -> tuple[mazo_voz.Carta, int]:
    nivel = mazo_voz.nivel_cubo(ahora)
    t = mazo_voz.tarjeta_simple(
        key=it["key"],
        titulo=it["title"],
        tipo="recordatorio",
        clave="recordatorio",
        proyecto=it["scope"] or None,
        prioridad=mazo_voz.prioridad_de(nivel),
    )
    return mazo_voz.Carta(t, "recordatorio", it, resoluble=False), nivel


def enganchar(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Suma los recordatorios a la extensión que da `fabrica`, sin pisar lo que ya traiga."""

    def con(cfg: Config) -> Extension:
        e = fabrica(cfg)
        mazo_voz.registrar_fuente(_voz_fuente)
        mazo_voz.registrar_cartas("recordatorios", _voz_carta)
        mazo_voz.registrar_fuera("recordatorio", i18n.t(FRASE_VOZ))
        rutas_e, items_e, editar_e, avisos_e = e.rutas, e.bandeja, e.editar_bandeja, e.avisos_push

        def rutas_todas(n: Nucleo) -> list[Any]:
            return [*(rutas_e(n) if rutas_e else ()), *rutas(n)]

        def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
            previos = items_e(store, scope, ahora) if items_e else {}
            return {**previos, "recordatorios": tarjetas(store, scope, ahora)}

        def editar_todo(store: Store, b: dict[str, Any], ahora: datetime) -> dict[str, Any]:
            return editar(store, editar_e(store, b, ahora) if editar_e else b, ahora)

        def avisos_todos(n: Nucleo, store: Store, ahora: datetime) -> list[Any]:
            return [*(avisos_e(n, store, ahora) if avisos_e else ()), *avisos(store, ahora)]

        return replace(
            e,
            rutas=rutas_todas,
            bandeja=items,
            editar_bandeja=editar_todo,
            avisos_push=avisos_todos,
            reglas=(*e.reglas, i18n.t(REGLA)),
        )

    return con
