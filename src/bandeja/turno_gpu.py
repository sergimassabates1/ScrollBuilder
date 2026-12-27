"""El turno de la tarjeta gráfica: que los trabajos que la usan no se pisen ni dejen el equipo sin
memoria.

El turno vive en el tablero (`gpu/main`: `holder` y `queue`), que «En directo» ya enseña. Lo pide
`bandeja gpu usar -- <orden>`: espera su sitio en la cola y a que haya memoria, corre la orden y lo
suelta. Cada entrada de la orden lleva su proceso (`pid` e `inicio`): si muere, sea como sea, el
siguiente la quita; mientras la orden siga viva el turno es suyo, así que nadie la corta a medias.
Las entradas sin `pid` (escritas a mano en el tablero) se respetan.

Sin una gráfica que se pueda leer (macOS, un equipo sin ella) la orden corre tal cual, sin turno y
sin escribir nada.
"""

from __future__ import annotations

import logging
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from bandeja import concurrencia, i18n, recursos
from bandeja.linea import instante, iso
from bandeja.store import Store, VersionConflict, Write

log = logging.getLogger(__name__)

COLECCION, DOC = "gpu", "main"
PROC = Path("/proc")
POR = "gpu"
MARGEN_GB = 1.0  # sin decir cuánto pide, no arranca con menos libre que esto
CADA_S = 5.0  # cada cuánto mira quien espera
LATIDO_S = 60.0
A_MANO_MAX = timedelta(hours=2)  # una entrada de la cola escrita a mano deja de frenar
PROHIBIDAS = ("git", "gh")  # envueltas aquí, no las verían los permisos de git del proyecto
DENTRO = re.compile(r"\b(git|gh)\s+(push|pr|remote|stash)\b")  # dentro de un `sh -c`
CLAVES = ("pid", "inicio", "hijo", "hijoInicio", "adoptado")  # lo que ata una entrada a su proceso
HEREDADO = "BANDEJA_GPU_TURNO"  # lo hereda la orden: un `gpu usar` suyo no se espera a sí mismo


# --- los procesos ---------------------------------------------------------------------------------


def inicio(pid: int) -> str:
    """El instante de arranque del proceso: con el `pid`, lo identifica. Vacío si ya no existe (o
    quedó zombi)."""
    try:
        campos = (PROC / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
        return "" if campos[0] == "Z" else campos[19]
    except (OSError, IndexError):
        return ""


def _vive(pid: Any, desde: Any) -> bool:
    return isinstance(pid, int) and bool(desde) and inicio(pid) == desde


def con_proceso(entrada: Any) -> bool:
    return isinstance(entrada, dict) and isinstance(entrada.get("pid"), int)


def vive(entrada: dict[str, Any]) -> bool:
    """Sigue vivo quien pidió el turno o la orden que lanzó."""
    return _vive(entrada.get("pid"), entrada.get("inicio")) or _vive(
        entrada.get("hijo"), entrada.get("hijoInicio")
    )


def _muerta(entrada: Any) -> bool:
    return con_proceso(entrada) and not vive(entrada)


def _sin_proceso(entrada: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in entrada.items() if k not in CLAVES}


# --- el documento ---------------------------------------------------------------------------------


def _leer(store: Store) -> tuple[dict[str, Any], int | None]:
    doc = store.get(COLECCION, DOC)
    return (dict(doc["data"]), doc["version"]) if doc else ({}, None)


def _cambiar(store: Store, cambio: Callable[[dict[str, Any]], str | None]) -> bool:
    """Aplica `cambio` a `gpu/main` con su versión; si otro escribe a la vez, lo repite. `cambio`
    devuelve el resumen de lo que hizo, o None si no hay nada que escribir. False si no pudo."""
    for _ in range(20):
        datos, version = _leer(store)
        resumen = cambio(datos)
        if resumen is None:
            return True
        datos["lastAction"] = {"at": iso(datetime.now(UTC)), "by": POR, "summary": resumen}
        datos.setdefault("queue", [])
        datos.setdefault("holder", None)
        try:
            store.set(COLECCION, DOC, datos, version)
            return True
        except VersionConflict:
            time.sleep(0.05)
    return False


def _quitar_muertas(datos: dict[str, Any]) -> bool:
    """Suelta el turno y saca de la cola lo de procesos que ya no existen."""
    hecho = False
    holder = datos.get("holder")
    if holder and _muerta(holder):
        # El escrito a mano sigue siendo de su tarea aunque muera la orden que lo usaba
        datos["holder"] = _sin_proceso(holder) if holder.get("adoptado") else None
        hecho = True
    cola = datos.get("queue") or []
    vivas = [q for q in cola if not _muerta(q)]
    if len(vivas) != len(cola):
        datos["queue"] = vivas
        hecho = True
    return hecho


def limpiar(store: Store) -> bool:
    """La pasada del núcleo: que no quede a la vista el turno de un proceso muerto."""
    datos, _ = _leer(store)
    if not _quitar_muertas(datos):
        return False
    _cambiar(store, lambda d: i18n.t("Turno de GPU libre") if _quitar_muertas(d) else None)
    return True


def escritura_de_soltar(store: Store, task: str, at: str, por: str, resumen: str) -> Write | None:
    """La escritura (para `Store.batch`) que suelta el turno si es de `task`; None si no lo es."""
    doc = store.get(COLECCION, DOC)
    holder = doc["data"].get("holder") if doc else None
    if doc is None or not isinstance(holder, dict) or holder.get("task") != task:
        return None
    return {
        "op": "update",
        "collection": COLECCION,
        "doc_id": DOC,
        "data": {"holder": None, "lastAction": {"at": at, "by": por, "summary": resumen}},
        "if_version": doc["version"],
    }


def tomar(
    store: Store, task: str, by: str, at: str, *, nota: str, por: str, resumen: str
) -> list[tuple[int, Any]]:
    """Da el turno a `task` y la saca de la cola; devuelve lo que sacó, con su posición.
    `RuntimeError` si lo tiene otra y `VersionConflict` si alguien escribió a la vez."""
    datos, version = _leer(store)
    if datos.get("holder"):
        raise RuntimeError("GPU ocupada")
    cola = list(datos.get("queue") or [])
    sacadas = [(i, q) for i, q in enumerate(cola) if isinstance(q, dict) and q.get("task") == task]
    fuera = {i for i, _ in sacadas}
    cambios = {
        "holder": {"task": task, "by": by, "since": at, "beatAt": at, "note": nota},
        "queue": [q for i, q in enumerate(cola) if i not in fuera],
        "lastAction": {"at": at, "by": por, "summary": resumen},
    }
    if version is None:
        store.set(COLECCION, DOC, cambios, None)
    else:
        store.update(COLECCION, DOC, cambios, version)
    return sacadas


# --- la memoria -----------------------------------------------------------------------------------


def leer_memoria(drm: Path = recursos.DRM) -> tuple[float, float, float] | None:
    """`(usada, total, libre)` en GB; None sin una gráfica que se pueda leer (o sin saber si un
    proceso sigue vivo: fuera de Linux). Con memoria compartida, lo libre no pasa de la RAM que
    queda. `recursos.SinLectura` si la hay pero ahora no se puede leer."""
    if not inicio(os.getpid()) or (g := recursos.tarjeta(drm, estricta=True)) is None:
        return None
    libre = max(0.0, g.total_gb - g.usada_gb)
    if g.compartida and (equipo := recursos.leer(drm=drm)) is not None:
        libre = min(libre, equipo.mem_disponible_gb)
    return g.usada_gb, g.total_gb, libre


def falta_memoria(
    memoria: tuple[float, float, float], pide_gb: float | None, tope_gb: float | None
) -> str | None:
    """Por qué aún no se puede arrancar por memoria; None si cabe."""
    usada, _, libre = memoria
    pide = pide_gb if pide_gb is not None else MARGEN_GB
    if tope_gb is not None and (usada >= tope_gb or usada + (pide_gb or 0) > tope_gb):
        libre = min(libre, max(0.0, tope_gb - usada))
    elif libre >= pide:
        return None
    return i18n.t("Espera memoria: pide {0} GB y quedan {1}").format(f"{pide:g}", f"{libre:.1f}")


def no_cabe(total_gb: float, pide_gb: float | None, tope_gb: float | None) -> str | None:
    """Una petición que no cabrá nunca: se rechaza en vez de dejarla esperando para siempre."""
    techo = min(total_gb, tope_gb) if tope_gb is not None else total_gb
    if pide_gb is None or pide_gb <= techo:
        return None
    return i18n.t("Pide {0} GB y aquí como mucho caben {1}.").format(f"{pide_gb:g}", f"{techo:.1f}")


# --- el turno de una orden ------------------------------------------------------------------------


class Turno:
    """El sitio de un proceso en `gpu/main`. `task` es la tarea del tablero o el nombre de la
    orden; si la tarea ya tenía el turno escrito a mano, se apunta a él y al acabar lo deja como
    estaba."""

    def __init__(
        self,
        store: Store,
        task: str,
        by: str,
        nota: str,
        pide_gb: float | None = None,
        leer: Callable[[], tuple[float, float, float] | None] = leer_memoria,
    ) -> None:
        self.store, self.task, self.by, self.nota = store, task, by, nota
        self.pide_gb, self.leer = pide_gb, leer
        self.pid = os.getpid()
        self.marca = {"pid": self.pid, "inicio": inicio(self.pid)}
        self.espera: str | None = None  # por qué no le toca aún
        self.sin_lectura = False  # y si es porque no se puede leer la memoria
        self.total: float | None = None  # memoria de la tarjeta, cuando se ha podido leer

    def _mio(self, entrada: Any) -> bool:
        return isinstance(entrada, dict) and all(entrada.get(k) == v for k, v in self.marca.items())

    def _tope(self) -> float | None:
        return concurrencia.propios(self.store).gpu_max_gb

    def intentar(self) -> bool:
        """Un paso: se pone en la cola y, si le toca y cabe, toma el turno. True si ya es suyo."""
        memoria, ilegible = None, False
        try:
            memoria = self.leer()
        except recursos.SinCifras:
            pass  # no la va a dar: basta con el turno
        except recursos.SinLectura:
            ilegible = True
        if memoria:
            self.total = memoria[1]
        conseguido = False

        def cambio(datos: dict[str, Any]) -> str | None:
            nonlocal conseguido
            conseguido = False
            limpio = _quitar_muertas(datos)
            at = iso(datetime.now(UTC))
            holder = datos.get("holder")
            if self._mio(holder):
                conseguido = True
                return None
            cola = list(datos.get("queue") or [])
            if (
                isinstance(holder, dict)
                and holder.get("task") == self.task
                and not con_proceso(holder)
            ):
                datos["holder"] = {**holder, **self.marca, "adoptado": True, "beatAt": at}
                datos["queue"] = [q for q in cola if not self._mio(q)]
                conseguido = True
                return i18n.t("Turno de GPU para {0}").format(self.task)
            mio = next((i for i, q in enumerate(cola) if self._mio(q)), None)
            nuevo = mio is None
            if mio is None:
                previo = next(
                    (
                        i
                        for i, q in enumerate(cola)
                        if isinstance(q, dict) and q.get("task") == self.task and not con_proceso(q)
                    ),
                    None,
                )
                entrada = {"task": self.task, "by": self.by, "at": at, "note": self.nota}
                if previo is None:
                    mio = len(cola)
                    cola.append({**entrada, **self.marca})
                else:
                    mio = previo
                    cola[mio] = {**cola[mio], **self.marca}
            delante = any(_frena(q) for q in cola[:mio])
            self.sin_lectura = False
            if holder or delante:
                self.espera = i18n.t("Espera a que la GPU quede libre")
            elif ilegible:
                self.sin_lectura = True
                self.espera = i18n.t(
                    "Espera: nvidia-smi no contesta y no se sabe qué memoria queda"
                )
            else:
                self.espera = memoria and falta_memoria(memoria, self.pide_gb, self._tope())
            if not self.espera:
                entrada = cola.pop(mio)
                datos["holder"] = {
                    **entrada,
                    "note": self.nota,
                    "since": at,
                    "beatAt": at,
                }
                datos["holder"].pop("at", None)
                datos["queue"] = cola
                conseguido = True
                return i18n.t("Turno de GPU para {0}").format(self.task)
            nota = f"{self.nota} · {self.espera}"
            cambiada = cola[mio].get("note") != nota
            cola[mio] = {**cola[mio], "note": nota}
            datos["queue"] = cola
            return (
                i18n.t("En la cola de GPU: {0}").format(self.task)
                if (nuevo or cambiada or limpio)
                else None
            )

        return _cambiar(self.store, cambio) and conseguido

    def apuntar(self, **campos: Any) -> None:
        """Escribe en el turno (latido, proceso de la orden), si sigue siendo suyo."""

        def cambio(datos: dict[str, Any]) -> str | None:
            if not self._mio(datos.get("holder")):
                return None
            datos["holder"] = {**datos["holder"], **campos, "beatAt": iso(datetime.now(UTC))}
            return i18n.t("Turno de GPU para {0}").format(self.task)

        _cambiar(self.store, cambio)

    def soltar(self) -> None:
        def cambio(datos: dict[str, Any]) -> str | None:
            cola = datos.get("queue") or []
            fuera = [q for q in cola if not self._mio(q)]
            holder = datos.get("holder")
            if holder and self._mio(holder):
                # El que se escribió a mano sigue siendo de su tarea: se suelta como se tomó
                datos["holder"] = _sin_proceso(holder) if holder.get("adoptado") else None
            elif len(fuera) == len(cola):
                return None
            datos["queue"] = fuera
            return i18n.t("Turno de GPU libre")

        _cambiar(self.store, cambio)


def _frena(entrada: Any) -> bool:
    """¿Quien va delante en la cola hace esperar? Un proceso vivo sí; lo escrito a mano, 2 h."""
    if con_proceso(entrada):
        return True  # las muertas ya se quitaron
    if not isinstance(entrada, dict) or not entrada.get("task"):
        return False
    try:
        return datetime.now(UTC) - instante(str(entrada.get("at"))) < A_MANO_MAX
    except ValueError:
        return True


def _prohibida(orden: Sequence[str]) -> bool:
    return Path(orden[0]).name in PROHIBIDAS or bool(DENTRO.search(" ".join(orden)))


def _codigo(salida: int) -> int:
    return 128 - salida if salida < 0 else salida


def _aviso(texto: str) -> None:
    print(f"gpu: {texto}", file=sys.stderr, flush=True)


def _correr(orden: Sequence[str]) -> int:
    try:
        return _codigo(subprocess.call(list(orden)))
    except OSError as exc:
        return _no_arranca(orden, exc)


def _no_arranca(orden: Sequence[str], exc: OSError) -> int:
    """Como el shell: 127 si no existe y 126 si no se puede ejecutar."""
    _aviso(i18n.t("No se puede ejecutar «{0}»: {1}").format(orden[0], exc.strerror or exc))
    return 127 if isinstance(exc, FileNotFoundError) else 126


def usar(
    store: Store,
    orden: Sequence[str],
    *,
    task: str,
    by: str,
    pide_gb: float | None = None,
    leer: Callable[[], tuple[float, float, float] | None] = leer_memoria,
    cada_s: float = CADA_S,
    espera_max_s: float | None = None,
) -> int:
    """Corre `orden` con el turno de la GPU y devuelve su código de salida (2: no se puede; 75: se
    cansó de esperar)."""
    if _prohibida(orden):
        _aviso(i18n.t("git y gh no usan la GPU: córrelos sin `gpu usar`."))
        return 2
    ilegible = sin_cifras = False
    try:
        memoria = leer()
    except recursos.SinCifras:  # hay gráfica: turno de uno en uno, sin mirar la memoria
        memoria, sin_cifras = None, True
    except recursos.SinLectura:  # hay gráfica: se pide turno igual y no se da la memoria por buena
        memoria, ilegible = None, True
    if memoria is None and not (
        ilegible or sin_cifras
    ):  # sin gráfica: ni turno ni nada que enseñar
        return _correr(orden)
    holder = _leer(store)[0].get("holder")
    if (
        holder
        and con_proceso(holder)
        and str(holder["pid"]) == os.environ.get(HEREDADO)
        and vive(holder)
    ):
        return _correr(orden)  # ya corre dentro de este turno
    if sin_cifras:
        _aviso(
            i18n.t(
                "La tarjeta no dice cuánta memoria usa: va con turno, de una en una, sin comprobar "
                "la memoria ni --gb."
            )
        )
    tope = concurrencia.propios(store).gpu_max_gb
    if memoria and (motivo := no_cabe(memoria[1], pide_gb, tope)):
        _aviso(motivo)
        return 2
    turno = Turno(store, task, by, " ".join(orden)[:80], pide_gb, leer)
    previas = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
    hijo: subprocess.Popen[bytes] | None = None

    def cortar(numero: int, _: Any) -> None:
        if hijo is None:
            raise SystemExit(128 + numero)  # aún esperando: se quita de la cola
        hijo.send_signal(numero)

    for s in previas:
        signal.signal(s, cortar)
    try:
        desde, dicho = time.monotonic(), None
        while not turno.intentar():
            if turno.espera != dicho:
                dicho = turno.espera
                _aviso(str(dicho))
                if turno.sin_lectura:  # puede no volver nunca: cómo salir
                    _aviso(
                        i18n.t(
                            "Ctrl+C para dejarlo. Si acabas de actualizar el driver, reinicia; si "
                            "la orden no usa la gráfica, lánzala sin «gpu usar»."
                        )
                    )
            # Si al empezar no se pudo leer, lo que no cabe nunca se ve en cuanto se lea
            if turno.total and (motivo := no_cabe(turno.total, pide_gb, tope)):
                _aviso(motivo)
                return 2
            if espera_max_s is not None and time.monotonic() - desde >= espera_max_s:
                return 75
            time.sleep(cada_s)
        try:
            hijo = subprocess.Popen(list(orden), env={**os.environ, HEREDADO: str(turno.pid)})
        except OSError as exc:
            return _no_arranca(orden, exc)
        turno.apuntar(hijo=hijo.pid, hijoInicio=inicio(hijo.pid))
        while True:
            try:
                return _codigo(hijo.wait(timeout=LATIDO_S))
            except subprocess.TimeoutExpired:
                turno.apuntar()
            except KeyboardInterrupt:  # la orden recibe la señal: se espera a que acabe
                continue
    except KeyboardInterrupt:
        return 130
    finally:
        # Si salimos con la orden viva, el turno se queda a su nombre hasta que muera
        if hijo is None or hijo.poll() is not None:
            turno.soltar()
        for s, previa in previas.items():
            signal.signal(s, previa)


def estado(store: Store, drm: Path = recursos.DRM) -> dict[str, Any] | None:
    """Lo que hay ahora: memoria, quién tiene el turno y la cola. None sin gráfica."""
    try:
        if (memoria := leer_memoria(drm)) is None:
            return None
        aviso = ""
    except recursos.SinCifras:
        memoria = None
        aviso = i18n.t("La tarjeta no dice cuánta memoria usa: el turno es de uno en uno")
    except recursos.SinLectura:
        memoria = None
        aviso = i18n.t("nvidia-smi no contesta: no se sabe qué memoria queda")
    limpiar(store)
    datos, _ = _leer(store)
    turno = {"holder": datos.get("holder"), "queue": datos.get("queue") or []}
    if memoria is None:
        return {"aviso": aviso, **turno}
    usada, total, libre = memoria
    gb = {"usadaGb": round(usada, 1), "totalGb": round(total, 1), "libreGb": round(libre, 1)}
    return {**gb, **turno}


# --- la orden `bandeja gpu` -----------------------------------------------------------------------


def registrar(sub: Any) -> None:
    gp = sub.add_parser(
        "gpu", help=i18n.t("Turno de la tarjeta gráfica: que dos trabajos no se pisen")
    )
    acciones = gp.add_subparsers(dest="action", required=True)
    u = acciones.add_parser(
        "usar", help=i18n.t("Espera turno y memoria, corre la orden y lo suelta")
    )
    u.add_argument("--gb", type=float, help=i18n.t("Memoria de GPU que pide, en GB"))
    u.add_argument("--tarea", help=i18n.t("Tarea del tablero (de serie, la de esta conversación)"))
    u.add_argument("--espera-max", type=float, help=i18n.t("Minutos de espera como mucho"))
    u.add_argument("orden", nargs="+", help=i18n.t("La orden, tras `--`"))
    acciones.add_parser("estado", help=i18n.t("Memoria, quién tiene el turno y la cola"))


def _quien(store: Store, orden: Sequence[str]) -> tuple[str, str]:
    """`(tarea, de quién)`: la de la conversación que lo pide o, a mano, el nombre de la orden."""
    sid = os.environ.get("BANDEJA_SESSION") or ""
    doc = store.get("sessions", sid) if sid else None
    datos = doc["data"] if doc else {}
    return str(datos.get("task") or Path(orden[0]).name), str(datos.get("owner") or "yo")


def main(args: Any, store: Store) -> int:
    if args.action == "estado":
        import json

        hay = estado(store)
        sin = i18n.t("Este equipo no tiene una tarjeta gráfica que se pueda leer.")
        print(sin if hay is None else json.dumps(hay, ensure_ascii=False))
        return 0
    task, by = _quien(store, args.orden)
    espera = None if args.espera_max is None else args.espera_max * 60
    return usar(
        store, args.orden, task=args.tarea or task, by=by, pide_gb=args.gb, espera_max_s=espera
    )
