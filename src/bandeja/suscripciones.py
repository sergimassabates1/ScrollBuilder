"""Las suscripciones de código de la persona (Claude, OpenCode Go, Codex) y cuál es la principal.

Cada una da sus ventanas de límite con el % que dice su proveedor; nunca se estima: sin dato, se
dice. De dónde sale cada una:

* **claude**: lo ya guardado por `uso.py` (el `rate_limit_event` de Claude Code).
* **opencode-go**: `/go/v1/usage` con la clave guardada en Ajustes (`opencode.uso_go`).
* **codex**: SOLO su CLI oficial, `codex app-server` por stdio (JSON-RPC). La bandeja no lee
  ninguna credencial de Codex. Sin CLI, sin sesión o con clave de API no está conectada.

OpenCode Go y Codex se piden en segundo plano y como mucho cada `TTL_S`: pintar la web nunca
espera a la red, y el fallo de una no toca a las demás.

La «principal» es la que se ve primero y en el gráfico de uso (`config/suscripciones`); qué motor
corre cada tarea se decide en Ajustes → Modelos.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import secrets
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n, opencode, uso
from bandeja.config import dir_estado
from bandeja.entorno import scrubbed_env
from bandeja.store import Store, VersionConflict

log = logging.getLogger("bandeja.suscripciones")

COLECCION = "config"
DOC = "suscripciones"
CONOCIDAS = {"claude": "Claude", "opencode-go": "OpenCode Go", "codex": "Codex"}
POR_DEFECTO = "claude"
TTL_S = 5 * 60
CODEX_TIMEOUT_S = 20
ENV_CODEX = "BANDEJA_CODEX_BIN"
CLAVES_DE_API_CODEX = ("OPENAI_API_KEY", "CODEX_API_KEY")
# Cómo se piden las cifras de OpenCode (None: por la red). Los tests lo sustituyen.
FETCH: opencode.Fetch | None = None

VENTANAS_CLAUDE = {
    "five_hour": "Sesión (5 h)",
    "seven_day": "Semana",
    "seven_day_opus": "Semana · Opus",
    "seven_day_sonnet": "Semana · Sonnet",
    "seven_day_oauth_apps": "Semana · apps",
}
VENTANAS_OPENCODE = {"rolling": "Sesión (5 h)", "weekly": "Semana", "monthly": "Mes"}
# Por duración en minutos, como las da Codex.
VENTANAS_CODEX = {
    300: ("five_hour", "Sesión (5 h)"),
    10080: ("seven_day", "Semana"),
    43200: ("thirty_day", "Mes"),
}
SEMANALES = ("seven_day", "weekly")
ORDEN_DURACION = ("five_hour", "rolling", "seven_day", "weekly", "thirty_day", "monthly")

# {"ventanas": […], "error": str | None, "cuenta"?: identificador, que solo se guarda firmado}
Lectura = dict[str, Any] | None  # None: no conectada


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _ventana(vid: str, nombre: str, porciento: Any, resets: datetime | None) -> dict[str, Any]:
    u = min(max(float(porciento) / 100, 0.0), 1.0)
    return {
        "id": vid,
        "nombre": i18n.t(nombre),
        "utilization": u,
        "resetsAt": _iso(resets) if resets else None,
    }


def _es_numero(valor: Any) -> bool:
    return isinstance(valor, int | float) and not isinstance(valor, bool) and valor == valor


def _sin_dato(ventanas: list[dict[str, Any]]) -> dict[str, Any]:
    return {"ventanas": ventanas, "error": None if ventanas else "sin dato"}


def leer_opencode(clave: str) -> Lectura:
    """Las ventanas de OpenCode Go. ValueError con el motivo si no se puede leer."""
    datos = opencode.uso_go(clave, FETCH)
    ventanas = []
    for vid, nombre in VENTANAS_OPENCODE.items():
        w = datos.get(vid)
        if isinstance(w, dict) and _es_numero(w.get("percent")):
            ventanas.append(_ventana(vid, nombre, w["percent"], uso.fecha(w.get("resetsAt"))))
    return _sin_dato(ventanas)


def _sal(ruta: Path) -> bytes:
    """La sal local de las firmas de cuenta: fuera del store, que se respalda."""
    try:
        with contextlib.suppress(FileExistsError):
            ruta.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(secrets.token_bytes(32))
        return ruta.read_bytes()
    except OSError:  # sin disco, el histórico vuelve a empezar en cada arranque
        return secrets.token_bytes(32)


def _con_cuenta(lectura: Lectura, cuenta: str) -> Lectura:
    return None if lectura is None else {**lectura, "cuenta": cuenta}


# --- Codex, por su CLI ----------------------------------------------------------------------


def binario_codex() -> str | None:
    """La ruta de `codex` (`BANDEJA_CODEX_BIN` o el PATH); None si no está instalado."""
    return shutil.which(os.environ.get(ENV_CODEX) or "codex")


class _RechazoCodex(ValueError):
    """`codex app-server` contestó con un error a una petición."""


def _matar(proc: subprocess.Popen[str]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)  # el binario de npm lanza un hijo


def _pedir(
    proc: subprocess.Popen[str], num: int, metodo: str, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    assert proc.stdin is not None and proc.stdout is not None
    peticion: dict[str, Any] = {"id": num, "method": metodo}
    if params is not None:
        peticion["params"] = params
    proc.stdin.write(json.dumps(peticion) + "\n")
    proc.stdin.flush()
    for linea in proc.stdout:
        try:
            msg = json.loads(linea)
        except ValueError:
            continue
        # Con `method` es un aviso o una petición del servidor, no nuestra respuesta.
        if not isinstance(msg, dict) or msg.get("id") != num or "method" in msg:
            continue
        resultado = msg.get("result")
        if isinstance(resultado, dict):
            return resultado
        raise _RechazoCodex(i18n.t("codex rechazó {0}").format(metodo))
    raise TimeoutError(i18n.t("codex no contestó a {0}").format(metodo))


def _ventanas_codex(limites: Any) -> list[dict[str, Any]]:
    if not isinstance(limites, dict):
        return []
    out = []
    for hueco in ("primary", "secondary"):
        w = limites.get(hueco)
        if not isinstance(w, dict) or not _es_numero(w.get("usedPercent")):
            continue
        mins = w.get("windowDurationMins")
        if mins in VENTANAS_CODEX:
            vid, nombre = VENTANAS_CODEX[mins]
        elif isinstance(mins, int) and mins > 0:
            dias = mins / 1440
            vid = hueco
            nombre = (
                i18n.t("{0} días").format(round(dias)) if dias >= 2 else f"{round(mins / 60)} h"
            )
        else:
            vid, nombre = hueco, i18n.t("Límite")
        resets = None
        if _es_numero(w.get("resetsAt")):
            with contextlib.suppress(ValueError, OverflowError, OSError):
                resets = datetime.fromtimestamp(w["resetsAt"], UTC)
        out.append(_ventana(vid, nombre, w["usedPercent"], resets))
    return out


def leer_codex(binario: str, timeout: float = CODEX_TIMEOUT_S) -> Lectura:
    """Los límites de la sesión de ChatGPT de `codex`. None sin sesión o con clave de API.
    OSError o ValueError si ni siquiera se pudo saber qué sesión hay."""
    env = {k: v for k, v in scrubbed_env({}).items() if k not in CLAVES_DE_API_CODEX}
    with tempfile.TemporaryDirectory() as cwd:
        proc = subprocess.Popen(
            [binario, "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=cwd,
            env=env,
            text=True,
            start_new_session=True,
        )
        reloj = threading.Timer(timeout, _matar, (proc,))
        reloj.start()
        try:
            _pedir(proc, 1, "initialize", {"clientInfo": {"name": "bandeja", "version": "1"}})
            assert proc.stdin is not None
            proc.stdin.write(json.dumps({"method": "initialized"}) + "\n")
            cuenta = _pedir(proc, 2, "account/read", {}).get("account")
            if not isinstance(cuenta, dict) or cuenta.get("type") != "chatgpt":
                return None
            try:
                limites = _pedir(proc, 3, "account/rateLimits/read").get("rateLimits")
            except (OSError, ValueError):
                return {"ventanas": [], "error": "sin dato"}
            lectura = _sin_dato(_ventanas_codex(limites))
            return {**lectura, "cuenta": str(cuenta.get("email") or "")}
        finally:
            reloj.cancel()
            _matar(proc)
            with contextlib.suppress(OSError):
                proc.communicate(timeout=5)


# --- la lista -------------------------------------------------------------------------------


@dataclass
class _Cache:
    firma: str
    conectada: bool
    ventanas: list[dict[str, Any]] = field(default_factory=list)
    at: str | None = None
    error: str | None = None
    cuenta: str | None = None  # firma de la cuenta; None hasta saberla
    intento: float | None = None
    hilo: threading.Thread | None = None


def _vigentes(ventanas: list[dict[str, Any]], ahora: datetime) -> list[dict[str, Any]]:
    """Sin las que ya se reiniciaron: su % ya no vale."""
    out = []
    for w in ventanas:
        resets = uso.fecha(w.get("resetsAt")) if w.get("resetsAt") else None
        if resets is None or resets > ahora:
            out.append(w)
    return out


def ventana_de_historico(ventanas: list[dict[str, Any]]) -> dict[str, Any] | None:
    """La semanal; sin ella, la más larga."""
    for w in ventanas:
        if w["id"] in SEMANALES:
            return w
    if not ventanas:
        return None
    return max(
        ventanas, key=lambda w: ORDEN_DURACION.index(w["id"]) if w["id"] in ORDEN_DURACION else -1
    )


class Suscripciones:
    def __init__(
        self,
        store: Store,
        claves: opencode.Claves,
        *,
        reloj: Callable[[], float] = time.monotonic,
        ahora: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.store = store
        self.claves = claves
        self.reloj = reloj
        self.ahora = ahora
        self._cache: dict[str, _Cache] = {}
        self._cerrojo = threading.Lock()
        self._sal = _sal(dir_estado() / "suscripciones.sal")

    def _firmar(self, cuenta: str) -> str:
        return hashlib.sha256(self._sal + cuenta.encode()).hexdigest()[:16]

    # --- la elección de la persona ---

    def eleccion(self) -> dict[str, Any]:
        doc = self.store.get(COLECCION, DOC)
        data = doc["data"] if doc else {}
        principal = data.get("principal")
        ocultas = data.get("ocultas")
        return {
            "principal": principal if principal in CONOCIDAS else POR_DEFECTO,
            "ocultas": [s for s in ocultas if s in CONOCIDAS] if isinstance(ocultas, list) else [],
            "version": doc["version"] if doc else 0,
        }

    def guardar(self, cambios: dict[str, Any], if_version: int) -> None:
        previo = self.eleccion()
        if if_version != previo["version"]:
            raise VersionConflict(COLECCION, DOC, previo["version"])
        principal = cambios.get("principal", previo["principal"])
        ocultas = cambios.get("ocultas", previo["ocultas"])
        if not isinstance(principal, str) or principal not in CONOCIDAS:
            raise ValueError(i18n.t("esa suscripción no existe"))
        if not isinstance(ocultas, list) or not all(
            isinstance(s, str) and s in CONOCIDAS for s in ocultas
        ):
            raise ValueError(i18n.t("`ocultas` es una lista de suscripciones conocidas"))
        if "principal" in cambios:
            ocultas = [s for s in ocultas if s != principal]
        elif principal in ocultas:
            raise ValueError(i18n.t("la principal no se puede ocultar"))
        data = {
            "principal": principal,
            "ocultas": sorted(set(ocultas)),
            "lastAction": {"by": "yo", "summary": i18n.t("Suscripciones cambiadas en la web")},
        }
        self.store.set(COLECCION, DOC, data, previo["version"] or None)

    # --- cada proveedor ---

    def _externa(
        self,
        sid: str,
        firma: str,
        conectada: bool,
        leer: Callable[[], Lectura],
        cuenta: str | None = None,
    ) -> _Cache:
        with self._cerrojo:
            c = self._cache.get(sid)
            if c is None or c.firma != firma:  # otra clave u otro binario: se empieza de cero
                c = self._cache[sid] = _Cache(firma, conectada, cuenta=cuenta)
            libre = c.hilo is None or not c.hilo.is_alive()
            if libre and (c.intento is None or self.reloj() - c.intento >= TTL_S):
                c.intento = self.reloj()
                c.hilo = threading.Thread(
                    target=self._refrescar, args=(sid, c, leer), daemon=True, name=f"uso-{sid}"
                )
                c.hilo.start()
            return c

    def _refrescar(self, sid: str, c: _Cache, leer: Callable[[], Lectura]) -> None:
        try:
            r = leer()
        except (OSError, ValueError) as exc:
            log.warning(i18n.t("no se pudo leer el uso de %s: %s"), sid, exc)
            c.error = str(exc) if sid == "opencode-go" else i18n.t("no se pudo leer el uso")
            return
        except Exception:
            log.exception(i18n.t("fallo al leer el uso de %s"), sid)
            c.error = i18n.t("no se pudo leer el uso")
            return
        if r is None:
            c.conectada, c.ventanas, c.at, c.error = False, [], None, None
            return
        c.conectada, c.error = True, r["error"]
        if "cuenta" in r:
            cuenta = self._firmar(r["cuenta"])
            if c.cuenta not in (None, cuenta):  # lo de la otra cuenta ya no vale
                c.ventanas, c.at = [], None
            c.cuenta = cuenta
        if not r["ventanas"]:
            return
        ahora = _iso(self.ahora())
        c.ventanas, c.at = r["ventanas"], ahora
        try:  # el histórico es accesorio: nunca debe perder el dato
            if self._cache.get(sid) is c:  # con la clave cambiada, esta lectura ya es vieja
                self._apuntar(sid, ahora, r["ventanas"], c.cuenta)
        except Exception:
            log.warning(i18n.t("no se pudo guardar el histórico de %s"), sid, exc_info=True)

    def _apuntar(
        self, sid: str, at: str, ventanas: list[dict[str, Any]], cuenta: str | None
    ) -> None:
        """El histórico es de UNA ventana de UNA cuenta: si cambia alguna, empieza de cero."""
        w = ventana_de_historico(ventanas)
        if w is None:
            return
        previo = self._historico(sid)
        puntos = previo.get("puntos") or []
        reinicio = uso.fecha(puntos[-1].get("resetsAt")) if puntos else None
        nuevo = uso.fecha(w["resetsAt"]) if w["resetsAt"] else None
        misma = previo.get("cuenta") == cuenta
        # Una lectura a la que le falta la semanal no la sustituye mientras su semana no acabe.
        vigente = reinicio is not None and reinicio > self.ahora()
        if misma and vigente and previo.get("ventana") in SEMANALES and w["id"] not in SEMANALES:
            return
        punto = dict(w)
        adelantado = False
        if nuevo and reinicio:
            # El proveedor puede mover unos segundos el reinicio: sigue siendo la misma ventana.
            if abs(nuevo - reinicio) < timedelta(hours=1):
                punto["resetsAt"] = puntos[-1]["resetsAt"]
            else:
                adelantado = nuevo < reinicio  # otro ciclo: sus puntos no pueden quedar fuera
        doc_id = f"{uso.HISTORIAL}-{sid}"
        if not misma or previo.get("ventana") != w["id"] or adelantado:
            vacio = {"puntos": [], "ventana": w["id"], "nombre": w["nombre"], "cuenta": cuenta}
            doc = self.store.get(uso.COLECCION, doc_id)
            self.store.set(uso.COLECCION, doc_id, vacio, doc["version"] if doc else None)
        if punto["resetsAt"]:
            uso.anadir_punto(self.store, at, punto, doc_id)

    def _historico(self, sid: str) -> dict[str, Any]:
        doc = self.store.get(uso.COLECCION, f"{uso.HISTORIAL}-{sid}")
        return dict(doc["data"]) if doc else {}

    def _claude(self, ahora: datetime) -> dict[str, Any]:
        dato = uso.leer(self.store, ahora)
        ventanas = [
            {
                "id": k,
                "nombre": i18n.t(VENTANAS_CLAUDE.get(k, k.replace("_", " "))),
                "utilization": w.get("utilization"),
                "resetsAt": w.get("resetsAt"),
            }
            for k, w in dato["windows"].items()
        ]
        return {"conectada": True, "ventanas": ventanas, "at": dato["at"], "error": None}

    def _caches(self) -> dict[str, _Cache]:
        out = {}
        conf = self.claves.proveedor("opencode-go")
        clave = str(conf.get("clave") or "")
        if clave and not conf.get("error"):
            firma = hashlib.sha256(clave.encode()).hexdigest()
            out["opencode-go"] = self._externa(
                "opencode-go",
                firma,
                True,
                lambda: _con_cuenta(leer_opencode(clave), clave),
                self._firmar(clave),
            )
        binario = binario_codex()
        if binario:
            out["codex"] = self._externa("codex", binario, False, lambda: leer_codex(binario))
        return out

    def estado(self, esperar: float = 0.0) -> dict[str, Any]:
        """Lo que se sabe ahora (sin esperar a la red, salvo `esperar` segundos) y la elección."""
        caches = self._caches()
        for c in caches.values():
            if esperar and c.hilo is not None:
                c.hilo.join(esperar)
        ahora = self.ahora()
        fichas: dict[str, dict[str, Any]] = {"claude": self._claude(ahora)}
        for sid in ("opencode-go", "codex"):
            cache = caches.get(sid)
            if cache is None or not cache.conectada:
                fichas[sid] = {"conectada": False, "ventanas": [], "at": None, "error": None}
            else:
                fichas[sid] = {
                    "conectada": True,
                    "ventanas": _vigentes(cache.ventanas, ahora),
                    "at": cache.at,
                    "error": cache.error,
                }
        eleccion = self.eleccion()
        principal = eleccion["principal"]
        if not fichas[principal]["conectada"]:
            principal = POR_DEFECTO  # la elegida ya no está: Claude siempre está
        ocultas = [s for s in eleccion["ocultas"] if s != principal]
        orden = sorted(CONOCIDAS, key=lambda s: s != principal)
        out: dict[str, Any] = {
            "principal": principal,
            "ocultas": ocultas,
            "version": eleccion["version"],
            "actualizando": any(c.hilo is not None and c.hilo.is_alive() for c in caches.values()),
            "suscripciones": [{"id": s, "nombre": CONOCIDAS[s], **fichas[s]} for s in orden],
        }
        if principal != "claude":  # la de Claude tiene su propio gráfico
            h = self._historico(principal)
            actual = caches[principal].cuenta
            if actual is not None and h.get("cuenta") != actual:
                h = {}  # de otra cuenta
            out["historial"] = {"ventana": h.get("nombre"), "puntos": h.get("puntos") or []}
        return out


Handler = Callable[[Request], Awaitable[Response]]


def rutas(
    servicio: Suscripciones,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    version: Callable[[dict[str, Any]], int],
) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(servicio.estado))

    @protegido(True)
    async def guardar(request: Request) -> Response:
        body = await leer_json(request)
        cambios: dict[str, Any] = {k: body[k] for k in ("principal", "ocultas") if k in body}
        if not cambios:
            raise ValueError(i18n.t("no hay nada que cambiar"))
        servicio.guardar(cambios, version(body))
        return JSONResponse(await asyncio.to_thread(servicio.estado))

    return [
        Route("/api/suscripciones", ver),
        Route("/api/suscripciones", guardar, methods=["PUT"]),
    ]
