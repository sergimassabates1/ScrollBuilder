"""La carta «Encender y empezar» del Feed: lo que la persona pidió en un proyecto con las tareas
automáticas apagadas no empieza solo, y aquí se le dice y se le ofrece en un toque.

Se contesta con `POST /api/automaticas/ofrecer`. Encender gasta su suscripción: lo dice la carta y
nunca se enciende sin ese toque.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from bandeja import (
    apagado,
    automaticas,
    bloqueos,
    i18n,
    piezas,
    resultados,
    solo_carpeta,
    uso,
)
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro
from bandeja.linea import iso
from bandeja.store import Store, VersionConflict
from bandeja.tareas import es_ia, estado

log = logging.getLogger(__name__)

CLAVE = "encender_tareas"  # la de `/api/bandeja`
COLECCION, DOC_NO = "config", "automaticas-ofrecidas"  # las que contestó «Ahora no»
ESPERA_USO_S = 100  # lo que se espera a la lectura de uso antes de dejarlo a la siguiente pasada


def _rechazadas(store: Store) -> set[str]:
    doc = store.get(COLECCION, DOC_NO)
    ids = doc["data"].get("ids") if doc else None
    return {x for x in ids if isinstance(x, str)} if isinstance(ids, list) else set()


def sin_empezar(
    store: Store, cfg: Config, registro: Registro, ahora: datetime, *, con_rechazadas: bool = False
) -> list[tuple[str, dict[str, Any]]]:
    """Las que la persona pidió, que solo esperan a que se encienda su proyecto. Las que
    contestó «Ahora no» ya no se ofrecen; `con_rechazadas` las cuenta."""
    if registro.lanza_tareas() or solo_carpeta.activo(cfg) or apagado.modo(store) != "encendido":
        return []
    activos = set(automaticas.leer(store).proyectos)
    frenos = bloqueos.leer(store)
    vistas = set() if con_rechazadas else _rechazadas(store)

    def espera(t: dict[str, Any]) -> bool:
        return (
            t.get("scope") in cfg.scopes
            and t["scope"] not in activos
            and not frenos.bloquea(t["scope"])
            and estado(t) in ("frontier", "pending")
            and es_ia(t)
            and resultados.pedida(t)
        )

    candidatas = []
    for d in store.list("tasks"):
        try:
            if d["id"] not in vistas and espera(d["data"]):
                candidatas.append(d["id"])
        except Exception:  # una tarea mal escrita no para a las demás
            log.exception(i18n.t("%s: no se pudo mirar si está lista"), d["id"])
    if not candidatas:
        return []
    foto = automaticas.foto_del_tablero(store, ahora, cfg)
    out = []
    for tid in candidatas:
        try:
            tarea = foto.tablero.tasks.get(tid)
            # Se mira como quedará al tocar el botón, firmada por la persona: así lo recién
            # escrito (`updatedAt` incluido) no cuenta como «alguien en ello»
            tras_el_toque = {**tarea, "lastAction": {"by": "yo"}} if tarea else None
            if tras_el_toque and automaticas.puede_empezar(foto, tras_el_toque, registro, ahora):
                out.append((tid, foto.tablero.tasks[tid]))
        except Exception:
            log.exception(i18n.t("%s: no se pudo mirar si está lista"), tid)
    return sorted(out, key=lambda x: (str(x[1].get("createdAt") or ""), x[0]))


def aviso(
    store: Store, cfg: Config | None, registro: Registro | None, tid: str, ahora: datetime
) -> str | None:
    """Lo que el chat que apunta una tarea pedida tiene que decir si no va a empezar sola. La
    tarjeta solo se promete si va a salir; sin `registro` no se puede saber."""
    doc = store.get("tasks", tid)
    if doc is None or (registro is not None and registro.lanza_tareas()):
        return None
    texto = automaticas.aviso_apagada(store, doc["data"])
    if texto is None or cfg is None or registro is None:
        return texto
    if tid not in dict(sin_empezar(store, cfg, registro, ahora)):
        return texto
    carta = i18n.t("En su Feed tiene la tarjeta «Encender y empezar» (gasta su suscripción).")
    return f"{texto} {carta}"


def tarjetas(
    store: Store, cfg: Config, registro: Registro, scope: str | None, ahora: datetime
) -> list[dict[str, Any]]:
    """Una sola carta con todo lo que espera, o nada."""
    suyas = [x for x in sin_empezar(store, cfg, registro, ahora) if scope in (None, x[1]["scope"])]
    if not suyas:
        return []
    ids = [tid for tid, _ in suyas]
    marca = hashlib.sha256("\n".join(ids).encode()).hexdigest()[:12]
    proyectos = list(dict.fromkeys(t["scope"] for _, t in suyas))
    return [
        {
            "key": f"et:{marca}",
            "id": marca,
            "scope": proyectos[0] if len(proyectos) == 1 else "*",
            "since": str(suyas[-1][1].get("createdAt") or iso(ahora)),
            "tareas": ids,
            "titulos": [str(t.get("title") or tid) for tid, t in suyas],
            "proyectos": [cfg.scopes[s].name for s in proyectos],
        }
    ]


def contestar(
    store: Store,
    cfg: Config,
    registro: Registro,
    ids: list[str],
    empezar: bool,
    ahora: datetime,
) -> bool:
    """«Encender y empezar» o «Ahora no» sobre las tareas de la carta. True si encendió algo."""
    suyas = {tid: t for tid, t in sin_empezar(store, cfg, registro, ahora) if tid in ids}
    if not suyas:
        return False
    if not empezar:
        doc = store.get(COLECCION, DOC_NO)
        todas = sorted(_rechazadas(store) | set(suyas))
        store.set(COLECCION, DOC_NO, {"ids": todas[-500:]}, doc["version"] if doc else None)
        return False
    a = automaticas.leer(store)
    nuevos = [t["scope"] for t in suyas.values()]
    automaticas.encender(
        store,
        proyectos=list(dict.fromkeys([*a.proyectos, *nuevos])),
        if_version=a.version,
        conocidos=cfg.scopes,
    )
    soltar(store, suyas, ahora)
    return True


def soltar(store: Store, ids: Iterable[str], ahora: datetime) -> None:
    """La persona acaba de encender su proyecto: lo escrito al crearlas ya no las retiene unos
    minutos."""
    for tid in ids:
        doc = store.get("tasks", tid)
        if doc is None:
            continue
        accion = {"at": iso(ahora), "by": "yo", "summary": i18n.t("Encender y empezar")}
        try:
            store.update("tasks", tid, {"lastAction": accion}, doc["version"])
        except VersionConflict:
            log.info(i18n.t("%s: cambió a la vez; empezará en cuanto quede quieta"), tid)


async def arrancar_ya(nucleo: Nucleo) -> None:
    """Recién encendidas: pide el dato de uso si falta y hace una pasada sin esperar al minuto."""
    try:
        store = nucleo.store
        limite = automaticas.limite_semanal(store)
        sin_dato = automaticas.freno(store, datetime.now(UTC), limite) == automaticas.SIN_DATO
        pedir = nucleo.extra.get("sondeo_uso")
        if sin_dato and pedir and pedir():
            for _ in range(ESPERA_USO_S):
                await asyncio.sleep(1)
                if not uso.viejo(uso.leer(store)):
                    break
        await automaticas.pasada(nucleo, datetime.now(UTC))
    except Exception:  # la pasada de cada minuto lo recoge
        log.exception(i18n.t("automáticas: no se pudo arrancar al encender"))


def enganchar(fabrica: Any) -> Any:
    """Suma la carta a la extensión que da `fabrica` (el Mazo), sin pisar lo que ya traiga."""

    def con(cfg: Config) -> Extension:
        e: Extension = fabrica(cfg)
        previos, antes_de = e.bandeja, e.al_arrancar
        visto: dict[str, Registro] = {}

        def al_arrancar(n: Nucleo) -> Any:
            visto["registro"] = n.registro or Registro()
            return antes_de(n) if antes_de else None

        def items(store: Store, scope: str | None, ahora: datetime) -> Mapping[str, Any]:
            antes = previos(store, scope, ahora) if previos else {}
            if not piezas.activas(store):
                return antes
            registro = visto.get("registro") or Registro()
            return {**antes, CLAVE: tarjetas(store, cfg, registro, scope, ahora)}

        return replace(e, bandeja=items, al_arrancar=al_arrancar)

    return con
