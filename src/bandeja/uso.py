"""Uso de la suscripción de Claude: cuánto queda de cada ventana de límite.

La fuente es el evento `rate_limit_event` que emite el propio Claude Code en stream-json
(`rate_limit_info.unifiedWindows`: `{ventana: {utilization 0-1, resetsAt epoch}}`). Nunca se lee
el token OAuth del usuario ni se llama a la API por fuera de Claude Code. Se guarda el último dato
de cada ventana en `uso/claude`, colección interna del núcleo (como `runs`), no del tablero.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import tempfile
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja import i18n
from bandeja.entorno import scrubbed_env
from bandeja.store import Store, VersionConflict

COLECCION = "uso"
DOC = "claude"
HISTORIAL = "historial"
DOC_LECTURA = "lectura"  # `uso/lectura`: {"apagada": bool}, lo que dice la config al arrancar
DOC_SEMANAS = "semanas"  # `uso/semanas`: {"u": {resetsAt de la semana: % final 0-1}}
VENTANA_SEMANAL = "seven_day"
FRESCO_S = 15 * 60  # con un dato más viejo, la web pide un sondeo
SONDEO_TIMEOUT_S = 90
REINTENTOS = 3
HISTORIAL_MIN_S = 5 * 60  # separación mínima entre los puntos que se conservan del historial
LIMITE_LINEA = 32 * 1024 * 1024  # un hook o plugin puede escribir una línea larga
log = logging.getLogger("bandeja.uso")


def _iso(epoch: Any) -> str | None:
    try:
        dt = datetime.fromtimestamp(float(epoch), UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def _ventana(utilizacion: Any, resets: Any) -> dict[str, Any] | None:
    try:
        u = float(utilizacion)
    except (TypeError, ValueError):
        return None
    if u != u:  # NaN
        return None
    return {"utilization": min(max(u, 0.0), 1.0), "resetsAt": _iso(resets)}


def ventanas(info: Any) -> dict[str, dict[str, Any]]:
    """Ventanas con dato de un `rate_limit_info` (`five_hour`, `seven_day`, `seven_day_opus`…)."""
    if not isinstance(info, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    tipo = info.get("rateLimitType")
    if isinstance(tipo, str) and "utilization" in info:
        v = _ventana(info.get("utilization"), info.get("resetsAt"))
        if v:
            out[tipo] = v
    unificadas = info.get("unifiedWindows")
    if isinstance(unificadas, dict):
        for nombre, w in unificadas.items():
            if isinstance(nombre, str) and isinstance(w, dict):
                v = _ventana(w.get("utilization"), w.get("resetsAt"))
                if v:
                    out[nombre] = v
    return out


def _ahora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def registrar(store: Store, info: Any, fuente: str) -> bool:
    """Funde las ventanas del evento con las guardadas. Devuelve si había algo que guardar."""
    nuevas = ventanas(info)
    if not nuevas:
        return False
    for _ in range(REINTENTOS):
        doc = store.get(COLECCION, DOC)
        guardadas: dict[str, Any] = dict(doc["data"].get("windows") or {}) if doc else {}
        ahora = _ahora()
        # Cada ventana con su hora: un evento que solo trae una no rejuvenece las demás.
        if doc:
            guardadas = {k: {"at": doc["data"].get("at"), **w} for k, w in guardadas.items()}
        guardadas.update({k: {**w, "at": ahora} for k, w in nuevas.items()})
        datos = {
            "windows": guardadas,
            "status": str(info.get("status") or ""),
            "at": ahora,
            "source": fuente,
        }
        try:
            if doc is None:
                store.set(COLECCION, DOC, datos, None)
            else:
                store.update(COLECCION, DOC, datos, doc["version"])
        except VersionConflict:
            continue  # otro run escribió a la vez: se relee
        semanal = nuevas.get(VENTANA_SEMANAL)
        if semanal:
            try:
                anadir_punto(store, ahora, semanal)
            except Exception:  # el historial es accesorio: nunca debe perder el dato de uso
                log.warning(i18n.t("no se pudo añadir el punto al historial de uso"), exc_info=True)
        return True
    return False


def fecha(iso: Any) -> datetime | None:
    """ISO 8601 (con `Z` o desplazamiento) a datetime con zona; None si no se puede leer."""
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None


def guardar_semana(store: Store, resets: str, u: float) -> None:
    """Apunta el % final de una semana que acaba de cerrarse (guarda las 12 últimas)."""
    for _ in range(REINTENTOS):
        doc = store.get(COLECCION, DOC_SEMANAS)
        previas = dict((doc["data"].get("u") if doc else None) or {})
        previas[resets] = u
        datos = {"u": dict(sorted(previas.items())[-12:])}
        try:
            if doc is None:
                store.set(COLECCION, DOC_SEMANAS, datos, None)
            else:
                store.update(COLECCION, DOC_SEMANAS, datos, doc["version"])
            return
        except VersionConflict:
            continue


def _cerrar_semana(store: Store, puntos: list[dict[str, Any]]) -> None:
    """Antes de vaciar el historial, apunta el % final de la semana que se cierra: sin
    él, el gráfico de uso de una semana pasada no sabría cuánta cuota fue. Es accesorio."""
    try:
        ultimo = max(puntos, key=lambda p: str(p.get("at")))
        guardar_semana(store, str(ultimo["resetsAt"]), float(ultimo["u"]))
    except Exception:
        log.warning(i18n.t("no se pudo guardar el % final de la semana"), exc_info=True)


def anadir_punto(store: Store, at: str, semanal: dict[str, Any], doc_id: str = HISTORIAL) -> None:
    """Añade un punto a `uso/historial` (o al histórico `doc_id` de otra suscripción). Sin
    `resetsAt` o de una semana anterior (evento atrasado)
    no se toca nada; de una semana posterior reinicia la lista. Con 2 o más puntos, si el nuevo está
    a menos de `HISTORIAL_MIN_S` del penúltimo sustituye al último (provisional); si no, se añade.
    Así queda un punto cada ~5 min, también en ráfagas largas, más el más reciente."""
    resets = fecha(semanal.get("resetsAt")) if semanal.get("resetsAt") else None
    nuevo_at = fecha(at)
    if resets is None or nuevo_at is None:
        return
    punto = {"at": at, "u": semanal["utilization"], "resetsAt": semanal["resetsAt"]}
    for _ in range(REINTENTOS):
        doc = store.get(COLECCION, doc_id)
        puntos = list(doc["data"].get("puntos") or []) if doc else []
        guardados = [f for f in (fecha(p.get("resetsAt")) for p in puntos) if f is not None]
        if guardados and resets < max(guardados):
            return  # evento atrasado de la semana anterior
        if guardados and resets > max(guardados):
            if doc_id == HISTORIAL:  # el % final por semana solo es de Claude
                _cerrar_semana(store, puntos)
            puntos = []  # semana nueva
        ancla = fecha(puntos[-2].get("at")) if len(puntos) >= 2 else None
        if ancla is not None and (nuevo_at - ancla).total_seconds() < HISTORIAL_MIN_S:
            puntos[-1] = punto  # el último es provisional; el ancla es el punto anterior
        else:
            puntos.append(punto)
        datos = {"puntos": puntos}
        try:
            if doc is None:
                store.set(COLECCION, doc_id, datos, None)
            else:
                store.update(COLECCION, doc_id, datos, doc["version"])
            return
        except VersionConflict:
            continue
    log.warning(i18n.t("conflicto al añadir el punto al historial de uso"))


def pendiente(store: Store, ahora: datetime, ventana: timedelta, minimo: timedelta) -> float | None:
    """Ritmo real (fracción de la semana por hora) en la última `ventana` del historial, del primer
    punto al último; None con menos de 2 puntos o si abarcan menos de `minimo`."""
    doc = store.get(COLECCION, HISTORIAL)
    brutos = doc["data"].get("puntos") if doc else None
    puntos: list[tuple[datetime, float]] = []
    for p in brutos if isinstance(brutos, list) else []:
        at = fecha(p.get("at")) if isinstance(p, dict) else None
        u = p.get("u") if isinstance(p, dict) else None
        if at is not None and ahora - ventana <= at <= ahora and isinstance(u, int | float):
            puntos.append((at, float(u)))
    puntos.sort(key=lambda p: p[0])
    if len(puntos) < 2 or puntos[-1][0] - puntos[0][0] < minimo:
        return None
    (a, ua), (b, ub) = puntos[0], puntos[-1]
    return (ub - ua) / ((b - a).total_seconds() / 3600)


def leer(store: Store, ahora: datetime | None = None) -> dict[str, Any]:
    """El último dato, sin las ventanas que ya se reiniciaron (su % ya no vale)."""
    ahora = ahora or datetime.now(UTC)
    doc = store.get(COLECCION, DOC)
    if doc is None:
        return {"windows": {}, "at": None}
    d = doc["data"]
    vigentes = {}
    for nombre, w in (d.get("windows") or {}).items():
        resets = w.get("resetsAt")
        if resets and datetime.fromisoformat(resets.replace("Z", "+00:00")) <= ahora:
            continue
        vigentes[nombre] = w
    return {"windows": vigentes, "at": d.get("at"), "status": d.get("status")}


def agotado(store: Store, modelo: str, ahora: datetime | None = None) -> bool:
    """¿Ha llegado Claude al tope de una ventana que cuenta para `modelo`? Una ventana ya
    reiniciada no cuenta (`leer` la quita) y sin dato se supone que queda. Si lo último que dijo
    Claude es que rechazó la petición, basta con que la ventana esté casi llena."""
    dato = leer(store, ahora)
    windows, tope = dato["windows"], 0.95 if dato.get("status") == "rejected" else 1
    return any(
        float((windows.get(v) or {}).get("utilization") or 0) >= tope
        for v in ("five_hour", VENTANA_SEMANAL, f"{VENTANA_SEMANAL}_{modelo}")
    )


def agota_at(u: float, ritmo: float | None, ahora: datetime) -> str | None:
    """Cuándo se llega al 100 % de la ventana si sigue el ritmo real (fracción por hora): ahora +
    (1 - u) / ritmo, en ISO UTC. None sin ritmo o con ritmo nulo o negativo (no se agota)."""
    if ritmo is None or not ritmo > 0:
        return None
    try:
        cuando = ahora + timedelta(hours=max(1.0 - u, 0.0) / ritmo)
    except OverflowError:  # un ritmo ínfimo: ni en siglos
        return None
    return cuando.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def viejo(dato: dict[str, Any], ahora: datetime | None = None) -> bool:
    if not dato.get("at"):
        return True
    ahora = ahora or datetime.now(UTC)
    at = datetime.fromisoformat(str(dato["at"]).replace("Z", "+00:00"))
    return (ahora - at).total_seconds() > FRESCO_S


def con_clave() -> bool:
    """Con clave de API no hay ventanas de suscripción y la lectura se pagaría: no se hace."""
    return bool(scrubbed_env({}).get("ANTHROPIC_API_KEY"))


def anotar_lectura(store: Store, encendida: bool) -> None:
    """Deja en el store si la lectura de cuota está apagada, para que las pantallas lo digan."""
    doc = store.get(COLECCION, DOC_LECTURA)
    if (doc is None and not encendida) or (doc and doc["data"].get("apagada") == encendida):
        with contextlib.suppress(VersionConflict):  # otro proceso lo está apuntando
            version = doc["version"] if doc else None
            store.set(COLECCION, DOC_LECTURA, {"apagada": not encendida}, version)


def lectura_apagada(store: Store) -> bool:
    doc = store.get(COLECCION, DOC_LECTURA)
    return bool(doc and doc["data"].get("apagada"))


def argv_sondeo(claude_bin: str) -> list[str]:
    """El `claude -p` más barato posible: Haiku, sin herramientas, sin MCP y sin guardar sesión.
    Solo se quiere su `rate_limit_event`."""
    return [
        claude_bin,
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        "haiku",
        "--max-turns",
        "1",
        "--tools",
        "",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]


class Sondeo:
    """Refresca `uso/claude` con un `claude -p` mínimo: uno a la vez y, salga bien o mal, como
    mucho uno cada `FRESCO_S` (un sondeo que falla no se repite en bucle)."""

    def __init__(self, store: Store, claude_bin: str = "claude", encendido: bool = True) -> None:
        anotar_lectura(store, encendido)
        self.encendido = encendido
        self.store = store
        self.claude_bin = claude_bin
        self._tarea: asyncio.Task[None] | None = None
        self._ultimo: float | None = None  # time.monotonic() del último intento

    def activo(self) -> bool:
        return self._tarea is not None and not self._tarea.done()

    def lanzar(self) -> bool:
        """Arranca un sondeo en segundo plano si toca. Devuelve si hay uno en curso."""
        if not self.encendido:
            return False
        if self.activo():
            return True
        if self._ultimo is not None and time.monotonic() - self._ultimo < FRESCO_S:
            return False
        if con_clave():
            return False
        self._ultimo = time.monotonic()
        self._tarea = asyncio.create_task(self.sondear())
        self._tarea.add_done_callback(_avisar_si_falla)
        return True

    async def sondear(self) -> None:
        with tempfile.TemporaryDirectory() as cwd:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *argv_sondeo(self.claude_bin),
                    cwd=cwd,
                    env=scrubbed_env({}),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    limit=LIMITE_LINEA,
                    start_new_session=True,
                )
            except (FileNotFoundError, PermissionError):
                return
            try:
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write(b"Responde solo: ok")
                await proc.stdin.drain()
                proc.stdin.close()
                await asyncio.wait_for(self._leer(proc), SONDEO_TIMEOUT_S)
            except (TimeoutError, OSError, ValueError):  # ValueError: línea más larga que el límite
                log.warning(i18n.t("el sondeo de uso no trajo dato"))
            finally:
                if proc.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(proc.wait(), 10)

    async def _leer(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        async for linea in proc.stdout:
            try:
                ev = json.loads(linea)
            except json.JSONDecodeError:
                continue
            if isinstance(ev, dict) and ev.get("type") == "rate_limit_event":
                registrar(self.store, ev.get("rate_limit_info"), "sondeo")
            elif isinstance(ev, dict) and ev.get("type") == "result":
                return


def _avisar_si_falla(tarea: asyncio.Task[None]) -> None:
    if not tarea.cancelled() and tarea.exception() is not None:
        log.error(i18n.t("el sondeo de uso falló"), exc_info=tarea.exception())
