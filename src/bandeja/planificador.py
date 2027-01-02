"""Planificador de la bandeja: el respaldo del store (si hay `respaldo_repo`), la limpieza de
adjuntos sin usar, los trabajos que
registran las extensiones (`Extension.trabajos`) y las tareas automáticas (`bandeja.automaticas`).

Da una vuelta cada `TICK_S` y al acabarla devuelve al sistema la memoria libre (glibc la retiene).
Un trabajo con `cada_minutos` se lanza cuando toca y su hora queda en `config/bandeja-planificador`,
así que un reinicio no lo repite. Uno sin `cada_minutos` se llama en cada vuelta y decide él. Un
trabajo que falla no para a los demás.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from bandeja import (
    asesor,
    automaticas,
    cola,
    comprobar,
    git_tareas,
    i18n,
    integradas,
    limpieza,
    resueltas,
    turno_gpu,
)
from bandeja.adjuntos import Adjuntos
from bandeja.extensiones import Nucleo, Registro
from bandeja.respaldo import respaldar as respaldar_git
from bandeja.store import Store, VersionConflict

log = logging.getLogger(__name__)
DOC = "bandeja-planificador"
TICK_S = 60
RESPALDO = "respaldo"
GITHUB = "github"
INTEGRADAS = "integradas"
ADJUNTOS = "adjuntos"
ADJUNTOS_CADA_MIN = 6 * 60
# Un respaldo que falla no cuenta como hecho: se reintenta a los `REINTENTO_RESPALDO_MIN` minutos, y
# a la `FALLOS_AVISO`-ésima vez seguida se avisa al usuario, y otra vez cada
# `REPETIR_AVISO_H` horas mientras siga fallando: un aviso único se pierde y nadie se entera.
REINTENTO_RESPALDO_MIN = 15
FALLOS_AVISO = 2
REPETIR_AVISO_H = 24
# Lo devuelto a partir de lo cual merece una línea en el registro.
AVISAR_MB = 50

Respaldar = Callable[[Store, Path], Any]


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instante(valor: str) -> datetime:
    dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _estado(store: Store) -> tuple[dict[str, Any], int | None]:
    doc = store.get("config", DOC)
    if doc is None:
        return {"ultimo": {}}, None
    datos = doc["data"]
    datos.setdefault("ultimo", {})
    return datos, doc["version"]


def toca(ultimo: str | None, ahora: datetime, cada_minutos: int) -> bool:
    return ultimo is None or ahora - _instante(ultimo) >= timedelta(minutes=cada_minutos)


def _toca_respaldo(estado: dict[str, Any], ahora: datetime, cada_minutos: int) -> bool:
    """Toca por su ritmo normal; tras un fallo, antes: a los `REINTENTO_RESPALDO_MIN` minutos."""
    if estado.get("respaldo_fallos") and estado.get("respaldo_intento"):
        espera = min(cada_minutos, REINTENTO_RESPALDO_MIN)
        return toca(str(estado["respaldo_intento"]), ahora, espera)
    return toca(estado["ultimo"].get(RESPALDO), ahora, cada_minutos)


async def _respaldo_fallido(
    nucleo: Nucleo, estado: dict[str, Any], ahora: datetime, exc: Exception
) -> None:
    """Anota el fallo (sin dar el respaldo por hecho); a la segunda vez seguida avisa al móvil y lo
    repite cada día. Solo cuenta como avisado si llegó a algún móvil."""
    fallos = int(estado.get("respaldo_fallos") or 0) + 1
    estado["respaldo_fallos"] = fallos
    estado["respaldo_intento"] = _iso(ahora)
    avisado = estado.get("respaldo_avisado")  # la hora; `True` en versiones anteriores
    reciente = isinstance(avisado, str) and not toca(avisado, ahora, REPETIR_AVISO_H * 60)
    if fallos < FALLOS_AVISO or reciente:
        return
    push = nucleo.extra.get("push")
    if push is None:
        log.error(i18n.t("respaldo: %d fallos seguidos y sin push al que avisar"), fallos)
        return
    ultimo = estado["ultimo"].get(RESPALDO)
    desde = i18n.t(" Último bueno: {0}.").format(ultimo[:10]) if ultimo else ""
    aviso = {
        "title": i18n.t("El respaldo del tablero no funciona"),
        "body": i18n.t("Falló {0} veces seguidas.{1} {2}").format(
            fallos, desde, str(exc)[:120] or type(exc).__name__
        ),
    }
    try:
        cuenta = await asyncio.to_thread(push.avisar, aviso)
    except Exception:
        log.exception(i18n.t("respaldo: no pude avisar del fallo"))
        return
    if cuenta.get("enviados"):
        estado["respaldo_avisado"] = _iso(ahora)


async def ronda(
    nucleo: Nucleo,
    *,
    ahora: datetime,
    respaldar: Respaldar = respaldar_git,
) -> list[str]:
    """Lanza lo que toque ahora; devuelve los trabajos hechos (`respaldo`, `<ext>:<trabajo>`)."""
    store, cfg = nucleo.store, nucleo.cfg
    registro = nucleo.registro or Registro()
    estado, version = _estado(store)
    ultimo: dict[str, str] = estado["ultimo"]
    hechos: list[str] = []
    cambiado = False
    if cfg.respaldo_repo is not None and _toca_respaldo(estado, ahora, cfg.backup_every_minutes):
        try:
            await asyncio.to_thread(respaldar, store, cfg.respaldo_repo)
        except Exception as exc:
            # Un push sin red no es un fallo de Scroll Builder (ya avisa a la persona aparte).
            log.exception("respaldo fallido", extra={"esperado": isinstance(exc, RuntimeError)})
            await _respaldo_fallido(nucleo, estado, ahora, exc)
        else:
            ultimo[RESPALDO] = _iso(ahora)
            for clave in ("respaldo_fallos", "respaldo_intento", "respaldo_avisado"):
                estado.pop(clave, None)
            hechos.append(RESPALDO)
        cambiado = True
    # Sin carpeta de adjuntos no hay nada que limpiar ni hora que guardar.
    if cfg.adjuntos.is_dir() and toca(ultimo.get(ADJUNTOS), ahora, ADJUNTOS_CADA_MIN):
        try:
            almacen = Adjuntos(cfg.adjuntos)
            borrados = await asyncio.to_thread(almacen.limpiar, store, ahora.timestamp())
        except Exception:
            log.exception("adjuntos: limpieza fallida")
        else:
            if borrados:
                log.info("adjuntos: %d sin usar borrados", borrados)
                hechos.append(ADJUNTOS)
        ultimo[ADJUNTOS] = _iso(ahora)
        cambiado = True
    for ext, trabajo in registro.trabajos():
        clave = f"{ext.nombre}:{trabajo.nombre}"
        if trabajo.cada_minutos is not None and not toca(
            ultimo.get(clave), ahora, trabajo.cada_minutos
        ):
            continue
        try:
            hecho = await trabajo.fn(nucleo, ahora)
        except Exception:
            log.exception("%s: trabajo fallido", clave)
            hecho = False
        if trabajo.cada_minutos is not None:
            ultimo[clave] = _iso(ahora)  # también si falló: se reintenta en la siguiente ventana
            cambiado = True
        if hecho:
            hechos.append(clave)
    # La rama, el PR y la fase de cada tarea; sin proyectos no hay de dónde leerlos.
    con_github = bool(cfg.scopes) and not registro.sigue_git()
    if con_github and toca(ultimo.get(GITHUB), ahora, git_tareas.CADA_MIN):
        ultimo[GITHUB] = _iso(ahora)  # también si falla: se reintenta en la siguiente ventana
        cambiado = True
        try:
            if await asyncio.to_thread(git_tareas.actualizar, cfg, store, ahora):
                hechos.append(GITHUB)
        except Exception:
            log.exception("GitHub de las tareas: lectura fallida")
    # Lo ya fusionado e instalado que nadie entregó; lee `git`, lo rellene quien lo rellene.
    if cfg.scopes and toca(ultimo.get(INTEGRADAS), ahora, git_tareas.CADA_MIN):
        ultimo[INTEGRADAS] = _iso(ahora)
        cambiado = True
        try:
            if await asyncio.to_thread(integradas.pasada, cfg, store, ahora):
                hechos.append(INTEGRADAS)
        except Exception:
            log.exception(i18n.t("tareas integradas: pasada fallida"))
    try:  # que no quede a la vista el turno de GPU de un proceso muerto
        if await asyncio.to_thread(turno_gpu.limpiar, store):
            hechos.append("gpu")
    except Exception:
        log.exception("turno de GPU: limpieza fallida")
    try:  # las comprobaciones en este equipo de los proyectos que la persona encendió
        fallos = await asyncio.to_thread(comprobar.de(cfg).pasada)
        push = nucleo.extra.get("push")
        if push is not None:
            for aviso in comprobar.avisos(cfg, fallos):
                await asyncio.to_thread(push.avisar, aviso)
    except Exception:
        log.exception("comprobaciones: pasada fallida")
    try:  # lo que tarda en publicarse; sin base, nadie ha encendido la cola
        if (cola.carpeta_cola(cfg) / "cola.db").is_file():
            tarde = await asyncio.to_thread(cola.Cola(cfg, store).vigilar, ahora)
            if tarde:
                hechos.append("cola")
    except Exception:
        log.exception("cola: vigilancia fallida")
    try:  # las tareas automáticas: apagadas de serie, y nunca si una extensión ya lanza
        if await automaticas.pasada(nucleo, ahora):
            hechos.append("automaticas")
    except Exception:
        log.exception("tareas automáticas: pasada fallida")
    try:  # la pasada de limpieza con Claude: apagada de serie y en segundo plano
        if await limpieza.pasada_programada(nucleo, ahora):
            hechos.append("limpieza")
    except Exception:
        log.exception("limpieza: pasada fallida")
    # Las fallidas que ya resolvió otra tarea: se buscan sin modelo y se cierran en segundo plano
    try:
        if await resueltas.pasada(nucleo, ahora):
            hechos.append("resueltas")
    except Exception:
        log.exception(i18n.t("fallidas ya resueltas: pasada fallida"))
    try:  # el resumen semanal del asesor, si la persona lo pidió
        if await asesor.ronda(nucleo, ahora):
            hechos.append("asesor")
    except Exception:
        log.exception("asesor: resumen semanal fallido")
    if cambiado:
        try:
            store.set("config", DOC, estado, version)
        except VersionConflict:
            log.warning(
                i18n.t("planificador: estado cambiado a la vez; se recalcula en la próxima ronda")
            )
    return hechos


def _trim() -> Callable[[int], int] | None:
    """`malloc_trim` de glibc, o None donde no existe (macOS, Windows, musl)."""
    try:
        return getattr(ctypes.CDLL(None), "malloc_trim", None)
    except (OSError, TypeError):
        return None


def residente_mb() -> int | None:
    """Memoria residente de este proceso en MB, o None si no hay `/proc`."""
    try:
        with open("/proc/self/statm", encoding="ascii") as f:
            paginas = int(f.read().split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return paginas * os.sysconf("SC_PAGE_SIZE") // (1024 * 1024)


def devolver_memoria() -> tuple[int, int] | None:
    """Devuelve al sistema la memoria ya liberada que glibc se queda en sus zonas de reserva: tras
    leer muchos docs grandes, el proceso sigue ocupando gigas que no usa. Dice (MB antes, MB
    después), o None si aquí no se puede.

    Si devuelve mucha lo deja en el registro: es la medida de cuánta estaba retenida."""
    trim = _trim()
    antes = residente_mb()
    if trim is None or antes is None:
        return None
    trim(0)
    despues = residente_mb() or antes
    if antes - despues >= AVISAR_MB:
        log.info("memoria: %d MB residentes, %d MB tras devolver la libre", antes, despues)
    return antes, despues


async def bucle(
    nucleo: Nucleo,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    iteraciones: int | None = None,
    respaldar: Respaldar = respaldar_git,
) -> None:
    n = 0
    while iteraciones is None or n < iteraciones:
        try:
            await ronda(nucleo, ahora=clock(), respaldar=respaldar)
        except Exception:
            log.exception("planificador: ronda fallida")
        # Lo leído en la ronda y por la web desde la anterior ya está suelto: que vuelva al sistema.
        try:
            await asyncio.to_thread(devolver_memoria)
        except Exception:
            log.exception("planificador: no se pudo devolver la memoria")
        await sleep(TICK_S)
        n += 1


__all__ = ["DOC", "RESPALDO", "TICK_S", "bucle", "ronda", "toca"]
