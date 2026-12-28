"""La carta «Resultado» del Feed: lo que la persona pidió y Claude ya entregó, para aceptarlo o
mandarlo rehacer con un pulgar.

Sale la entrega (`deliverable`) de una tarea que pidió la persona: la que creó Claude en una
conversación suya (`pedida`), la de un encargo por voz o la que ella le volvió a dar (`dadaAt`). No
salen las que Claude se crea solo ni nada entregado antes de tener esta carta. Con las tareas
automáticas encendidas en el proyecto, sale cuando ya está revisada (`done`); sin ellas, al
entregarla.

- `POST /api/resultados/{id}/cerrar` `{accion, entrega, comentario?}`: `aceptar` (👍; la que
  seguía sin revisar queda `done`; con su cambio sin publicar, se acepta igual y se cierra sola
  al publicarse), `rehacer` (👎, la tarea vuelve a `frontier` con el
  comentario) o `abandonar` (la que seguía abierta se cancela). 409 si la entrega ya no es la
  que espera respuesta. El pulgar se guarda como cualquier otra valoración.

Se engancha a la extensión del Mazo con `@resultados.enganchar`. Todo local, sin modelos.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from starlette.responses import JSONResponse
from starlette.routing import Route

from bandeja import automaticas, cancelar, git_tareas, i18n, valoraciones
from bandeja.linea import anadir, entrada
from bandeja.store import Doc, Store, VersionConflict
from bandeja.tareas import es_recordatorio
from bandeja.visuales import Visuales

if TYPE_CHECKING:
    from starlette.requests import Request

    from bandeja.config import Config
    from bandeja.extensiones import Extension, Nucleo

CONFIG, DOC = "config", "feed_resultados"  # desde cuándo salen
ACCIONES = ("aceptar", "rehacer", "abandonar")
LOG_ENTREGAS = 5
_URL = re.compile(r"https?://[^\s)\]>\"']+")
_QUIEN = "usuario"  # el `source` de un encargo por voz empieza así


class EntregaCambiada(LookupError):
    """La entrega que se contesta ya no es la que espera respuesta."""


def _iso(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instante(valor: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else None


def marcar_desde(store: Store, ahora: datetime) -> None:
    """La primera vez que arranca con esta carta: lo entregado antes no sale."""
    if store.get(CONFIG, DOC) is None:
        store.set(CONFIG, DOC, {"desde": _iso(ahora)}, None)


def pedida(t: dict[str, Any]) -> bool:
    return bool(t.get("pedida") or t.get("dadaAt")) or str(t.get("source") or "").startswith(_QUIEN)


def _entrega(t: dict[str, Any], revisada: bool) -> dict[str, Any] | None:
    """La entrega que se puede enseñar, o `None`. `revisada`: hace falta que ya esté en `done`."""
    d, lane = t.get("deliverable"), t.get("lane")
    if not isinstance(d, dict) or _instante(d.get("at")) is None:
        return None
    entregada = isinstance(lane, dict) and lane.get("entregada")
    if t.get("status") == "done" or (entregada and not revisada):
        return d
    return None


def pendiente(t: dict[str, Any], desde: datetime, revisada: bool) -> dict[str, Any] | None:
    """La entrega de `t` que espera a la persona, o `None`."""
    plan = t.get("kind") in ("epic", "plan-epic")
    if not pedida(t) or es_recordatorio(t) or plan or t.get("owner") == "yo":
        return None
    d = _entrega(t, revisada)
    if d is None or t.get("status") == "cancelled":
        return None
    at = _instante(d["at"])
    veredicto = t.get("veredicto")
    if at is None or at < desde:
        return None
    # aceptar y abandonar son definitivos; rehacer, hasta que haya otra entrega, y también lo
    # aceptado que no llegó a cerrarse (esperaba publicarse y la revisión lo devolvió)
    if isinstance(veredicto, dict):
        accion = veredicto.get("accion")
        reabrible = accion == "rehacer" or (accion == "aceptar" and t.get("status") != "done")
        if not reabrible or veredicto.get("entrega") == d["at"]:
            return None
    return d


def _textos(valor: Any, maximo: int = 3) -> list[str]:
    valores = valor if isinstance(valor, list) else [valor]
    return [str(x)[:200] for x in valores if isinstance(x, str) and x.strip()][:maximo]


def _enlace(d: dict[str, Any]) -> str | None:
    check = d.get("check")
    evidencia = check.get("evidence") if isinstance(check, dict) else None
    for texto in _textos(evidencia, 10):
        if m := _URL.search(texto):
            return m.group(0).rstrip(".,;")
    return None


def tarjetas(
    store: Store,
    scope: str | None,
    ahora: datetime,
    ficha_de: Callable[[str], dict[str, Any] | None],
    retoma: Callable[[], Callable[[str], bool]],
) -> list[dict[str, Any]]:
    """Las cartas «Resultado» que esperan respuesta, la más antigua primero."""
    marca = store.get(CONFIG, DOC)
    desde = _instante(marca["data"].get("desde")) if marca else None
    if desde is None:
        return []
    revisados = set(automaticas.leer(store).proyectos)
    pospuestas = {
        d["id"]: _instante(d["data"].get("hasta"))
        for d in store.list("mazo")
        if d["data"].get("estado") == "pospuesta"
    }
    out: list[dict[str, Any]] = []
    cogera: Callable[[str], bool] | None = None  # solo se calcula si hay alguna carta
    for doc in store.list("tasks"):
        t = doc["data"]
        if scope and t.get("scope") != scope:
            continue
        d = pendiente(t, desde, t.get("scope") in revisados)
        if d is None:
            continue
        clave = f"e:{doc['id']}@{d['at']}"[:200]
        hasta = pospuestas.get(clave)
        if hasta is not None and hasta > ahora:
            continue
        ids = d.get("visuales")
        medios = [f for v in (ids if isinstance(ids, list) else []) if (f := ficha_de(str(v)))]
        # La entrega guarda el concepto y la captura; con la captura, el concepto ya no se enseña.
        if any(m.get("origen") == "captura" for m in medios):
            medios = [m for m in medios if m.get("origen") != "generada"]
        hecho = _textos(d.get("done"))
        previas = t.get("deliverableLog")
        impacto = t.get("impacto")
        metricas = impacto.get("metricas") if isinstance(impacto, dict) else None
        cogera = cogera or retoma()
        out.append(
            {
                "key": clave,
                "id": doc["id"],
                "scope": str(t.get("scope") or ""),
                "title": str(t.get("title") or doc["id"]),
                "resumen": hecho[0] if hecho else "",
                "hecho": hecho[1:],
                "enlace": _enlace(d),
                "visuales": medios[:3],
                "cifras": [m for m in (metricas or []) if isinstance(m, dict)][:3],
                "ronda": (len(previas) if isinstance(previas, list) else 0) + 1,
                # si se manda rehacer, ¿Claude la coge sola? El aviso no promete lo que no pasa
                "retoma": cogera(doc["id"]),
                "entrega": d["at"],
                "since": d["at"],
                "version": doc["version"],
            }
        )
    return sorted(out, key=lambda c: (c["since"], c["id"]))


def por_contestar(store: Store, tid: str, entrega: Any) -> Doc:
    """La tarea cuya entrega `entrega` sigue esperando respuesta; si no, `EntregaCambiada`."""
    doc = store.get("tasks", tid)
    if doc is None:
        raise KeyError(tid)
    marca = store.get(CONFIG, DOC)
    desde = _instante(marca["data"].get("desde")) if marca else None
    revisada = doc["data"].get("scope") in set(automaticas.leer(store).proyectos)
    d = pendiente(doc["data"], desde, revisada) if desde else None
    if d is None:
        raise EntregaCambiada(i18n.t("Esta entrega ya no espera respuesta"))
    if d["at"] != entrega:
        raise EntregaCambiada(i18n.t("Hay una entrega más nueva"))
    return doc


def cerrar(
    store: Store,
    tid: str,
    cuerpo: dict[str, Any],
    *,
    ahora: datetime,
    retoma: Callable[[str], bool] = lambda _tid: False,
    cancelada: bool = False,
    publicando: bool = False,
) -> dict[str, Any]:
    """Guarda la respuesta a una entrega. Aceptar cierra la que seguía sin revisar: la revisión es
    la de la persona. `cancelada`: el abandono ya la canceló y falta apuntar el veredicto.
    `publicando`: su cambio aún no está publicado; lo aceptado queda apuntado y la cierra
    `git_tareas.cerrar_aceptadas` cuando lo esté."""
    accion = cuerpo.get("accion")
    if accion not in ACCIONES:
        raise ValueError(f"accion: {', '.join(ACCIONES)}")
    comentario = " ".join(str(cuerpo.get("comentario") or "").split())
    entrega = cuerpo.get("entrega")
    cogera = accion == "rehacer" and retoma(tid)
    for _ in range(3):
        if cancelada:
            doc = store.get("tasks", tid)
            if doc is None:
                raise KeyError(tid)
            d = doc["data"].get("deliverable") or {}
        else:
            doc = por_contestar(store, tid, entrega)
            d = doc["data"]["deliverable"]
        t = doc["data"]
        at = _iso(ahora)
        cambios: dict[str, Any] = {
            "veredicto": {"accion": accion, "entrega": d["at"], "at": at},
            "updatedAt": at,
        }
        resumen = {
            "aceptar": i18n.t("Entrega aceptada"),
            "abandonar": i18n.t("Encargo abandonado"),
            "rehacer": i18n.t("A rehacer"),
        }[accion]
        if comentario:
            cambios["veredicto"]["comentario"] = comentario  # entero: `ciclo.prompt_de` lo lee
            resumen = f"{resumen}: «{comentario}»"
        cambios["lastAction"] = {"at": at, "by": "yo", "summary": resumen[:400]}
        if accion == "aceptar" and publicando and t.get("status") != "done":
            cambios["lastAction"]["summary"] = i18n.t("Entrega aceptada: se cierra al publicarse")
        elif accion == "aceptar" and t.get("status") != "done":
            cambios |= {
                "status": "done",
                "doneOn": ahora.astimezone().date().isoformat(),
                "lane": {"__delete__": True},
                "timeline": anadir(t.get("timeline"), entrada(at, "done", "yo")),
            }
        if accion == "rehacer":
            previas = [x for x in t.get("deliverableLog") or [] if isinstance(x, dict)]
            cambios |= {
                "status": "frontier",
                "deliverable": {"__delete__": True},
                "deliverableLog": [*previas, d][-LOG_ENTREGAS:],
                "doneOn": {"__delete__": True},
                "doneAt": {"__delete__": True},
                "lane": {"__delete__": True},
                "dadaAt": at,  # se la vuelve a dar: los intentos empiezan de cero
                "timeline": anadir(t.get("timeline"), entrada(at, "frontier", "yo")),
            }
        try:
            nuevo: Doc = store.update("tasks", tid, cambios, doc["version"])
        except VersionConflict:
            continue
        if accion != "abandonar":
            valoraciones.apuntar(
                store,
                {
                    "que": {"tipo": "carta", "id": f"e:{tid}@{d['at']}"[:200]},
                    "voto": "like" if accion == "aceptar" else "dislike",
                    "comentario": comentario,
                    "titulo": str(t.get("title") or tid),
                    "clase": "resultado",
                    "proyecto": t.get("scope"),
                },
                ahora=ahora,
            )
        return {"version": nuevo["version"], "retoma": cogera}
    raise VersionConflict("tasks", tid, None)


def _quien_retoma(n: Nucleo, ahora: datetime) -> Callable[[str], bool]:
    from bandeja.extensiones import Registro  # aquí: `extensiones` importa medio núcleo

    return automaticas.quien_retoma(n.store, n.cfg, n.registro or Registro(), ahora)


async def _falta_publicar(n: Nucleo, tid: str, entrega: Any) -> bool:
    """Aceptar la que seguía sin revisar la dejaría `done`: con su cambio sin publicar todavía no
    puede, así que se acepta igual y se cierra después."""
    from bandeja.extensiones import Registro

    antes = por_contestar(n.store, tid, entrega)["data"]
    if antes.get("status") == "done" or (n.registro or Registro()).sigue_git():
        return False
    despues = {**antes, "status": "done"}
    motivo = await asyncio.to_thread(git_tareas.motivo_no_cerrar, n.cfg, tid, antes, despues)
    return motivo is not None


async def _abandonar(n: Nucleo, tid: str, entrega: Any, ahora: datetime) -> bool:
    """Cancela por el camino de siempre (se deshace reabriéndola) la que aún no estaba cerrada.
    True si la canceló."""
    from bandeja.extensiones import Registro

    doc = por_contestar(n.store, tid, entrega)
    if doc["data"].get("status") == "done":
        return False
    registro = n.registro or Registro()
    await cancelar.cancelar(
        n.store,
        n.runner,
        tid,
        ahora,
        if_version=doc["version"],
        motivo=i18n.t("Encargo abandonado"),
        nombre=registro.directo().yo,
        reglas=registro.al_cancelar(),
    )
    return True


def rutas(n: Nucleo) -> list[Route]:
    assert n.protegido and n.leer_json and n.ahora  # los pone el servidor
    leer, ahora = n.leer_json, n.ahora

    async def responder(request: Request) -> JSONResponse:
        cuerpo = await leer(request)
        tid, cuando = request.path_params["id"], ahora()
        try:
            publicando = cuerpo.get("accion") == "aceptar" and await _falta_publicar(
                n, tid, cuerpo.get("entrega")
            )
            cancelada = cuerpo.get("accion") == "abandonar" and await _abandonar(
                n, tid, cuerpo.get("entrega"), cuando
            )
            coge = _quien_retoma(n, cuando)
            return JSONResponse(
                cerrar(
                    n.store,
                    tid,
                    cuerpo,
                    ahora=cuando,
                    retoma=coge,
                    cancelada=cancelada,
                    publicando=publicando,
                )
            )
        except EntregaCambiada as exc:
            return JSONResponse({"error": "entrega", "detalle": str(exc)}, status_code=409)

    return [Route("/api/resultados/{id}/cerrar", n.protegido(True)(responder), methods=["POST"])]


def enganchar(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Suma la carta «Resultado» a la extensión que da `fabrica`, sin pisar lo que ya traiga."""

    def con(cfg: Config) -> Extension:
        e = fabrica(cfg)
        rutas_e, items_e, arrancar_e = e.rutas, e.bandeja, e.al_arrancar
        visuales = Visuales(cfg.visuales, ())

        def ficha_de(vid: str) -> dict[str, Any] | None:
            try:
                meta = visuales.meta(vid)
            except (OSError, ValueError, KeyError):
                return None
            if not meta:
                return None
            claves = ("id", "clase", "titulo", "origen", "url", "vista", "nombre")
            return {k: meta[k] for k in claves if k in meta}

        nucleo: list[Nucleo] = []  # el del servidor, para saber si Claude la retomará

        def rutas_todas(n: Nucleo) -> list[Any]:
            nucleo.append(n)
            return [*(rutas_e(n) if rutas_e else ()), *rutas(n)]

        def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
            previos = items_e(store, scope, ahora) if items_e else {}

            def retoma() -> Callable[[str], bool]:
                return _quien_retoma(nucleo[-1], ahora) if nucleo else lambda _tid: False

            return {**previos, "resultados": tarjetas(store, scope, ahora, ficha_de, retoma)}

        def al_arrancar(n: Nucleo) -> Any:
            marcar_desde(n.store, n.ahora() if n.ahora else datetime.now(UTC))
            return arrancar_e(n) if arrancar_e else None

        return replace(e, rutas=rutas_todas, bandeja=items, al_arrancar=al_arrancar)

    return con
