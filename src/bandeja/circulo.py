"""El círculo de «En directo» y el límite semanal de tokens de cada proyecto (lógica, sin web).

- `tareas`: cada tarea abierta del tablero como `{i, s, w, e, l, x?, sp?}` (id, proyecto, quién,
  estado, título, estrella y «sin proceso»). Estados: `r` en curso, `a` espera algo (fallida, con
  una pregunta, en curso sin nadie detrás o pendiente de otra tarea, de la persona, de un límite o
  de reintentarse), `n` próxima (la puede coger el lanzador: `automaticas._causa`) y `b` backlog
  (todo lo demás). Con las automáticas apagadas, próximas son las que cogería al encenderlas.
- `consumo`: los tokens ponderados (`bandeja.pesos`) que ha gastado cada proyecto esta semana en los
  runs **de esta bandeja** y en el resumen de sus reportes. Lo que gastes con Claude Code por tu
  cuenta no está aquí.
- `frena`: con el límite de un proyecto alcanzado, el runner no lanza `claude` en él. Lo que ya está
  en marcha no se corta ni cuenta hasta que acaba, así que varias conversaciones a la vez pueden
  pasarse del límite.

La semana es la de la suscripción: parte de la última renovación que dijo Claude Code, aunque ya
haya pasado, y avanza de 7 en 7 días. Sin ese dato nunca, de lunes 00:00 UTC a lunes.
"""

from __future__ import annotations

import logging
import math
import threading
import weakref
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja import atascos, directo, i18n, pesos, uso
from bandeja import tareas as tablero
from bandeja.config import Config
from bandeja.extensiones import GASTOS_SUELTOS, LIMITE_PROYECTO, Registro
from bandeja.store import Store, VersionConflict

log = logging.getLogger(__name__)

COLECCION = "circulo"
DOC = "limites"
LIMITE_MAX = 100_000.0  # millones: por encima es un dedo de más, no un límite
# Los de la paleta de los gráficos y otros que se distinguen en claro y oscuro (sin morado).
COLORES = ("#2a78d6", "#eb6834", "#1baf7a", "#b88a00", "#c9557a", "#00929e", "#8a9a3b", "#8a6f52")


def _fecha(valor: Any) -> datetime | None:
    if not isinstance(valor, str):
        return None
    try:
        dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def colores(propios: Iterable[str], fichas: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """El color de cada proyecto, el mismo en todas las pantallas: el de su ficha y, sin él, uno de
    la paleta por orden (los de la config primero). Los quitados de la config no cuentan para el
    orden; los que tienen color lo conservan (lo que gastaron sigue en «Consumo»)."""
    ids = dict.fromkeys([*propios, *(p for p, f in fichas.items() if not f.get("fuera"))])
    quitados = {p: str(f["color"]) for p, f in fichas.items() if f.get("fuera") and f.get("color")}
    return quitados | {
        pid: str(fichas.get(pid, {}).get("color") or COLORES[i % len(COLORES)])
        for i, pid in enumerate(ids)
    }


def proyectos(cfg: Config, store: Store) -> list[dict[str, str]]:
    """Los proyectos de la config y los que solo salen en el tablero, con su color: el de su
    `scopes/<id>` si lo tiene y, si no, uno de la paleta por orden de aparición."""
    fichas = {d["id"]: d["data"] for d in store.list("scopes")}
    nombres = {pid: sc.name for pid, sc in cfg.scopes.items()}
    for pid, ficha in fichas.items():
        if not ficha.get("fuera"):  # quitado de la config (`bandeja.fichas`)
            nombres.setdefault(pid, str(ficha.get("name") or pid))
    color = colores(cfg.scopes, fichas)
    return [{"id": pid, "name": nombre, "color": color[pid]} for pid, nombre in nombres.items()]


# --- las tareas ---------------------------------------------------------------------------------

# Qué es cada tarea abierta para el círculo: `(id, tarea, estado, quién la lleva, dueño)` →
# `(e, sin proceso)`, o None si no sale.
Regla = Callable[[str, dict[str, Any], str, str, str], tuple[str, bool] | None]


def repartir(todas: Mapping[str, dict[str, Any]], regla: Regla) -> list[dict[str, Any]]:
    """Las tareas abiertas de `todas` como entradas `{i, s, w, e, x?, sp?}`, según `regla`: el
    cálculo del círculo, el mismo para quien ponga sus propias reglas."""
    out = []
    for id_, t in todas.items():
        st = directo.estado(t)
        if st in ("done", "cancelled"):
            continue
        lane: dict[str, Any] = t["lane"] if isinstance(t.get("lane"), dict) else {}
        por = lane["by"] if isinstance(lane.get("by"), str) else ""
        if st == "running" and t.get("kind") == "plan-epic" and not por:
            continue  # una epic abierta no es trabajo de nadie: lo son sus hijas
        owner = t["owner"] if isinstance(t.get("owner"), str) and t["owner"] else "yo"
        que = regla(id_, t, st, por, owner)
        if que is None:
            continue
        e, sin = que
        item: dict[str, Any] = {
            "i": id_,
            "s": str(t.get("scope") or ""),
            "w": (por or owner) if e in ("r", "a") else owner,
            "e": e,
        }
        if sin:
            item["sp"] = 1
        destacado = t.get("destacado")
        if t.get("priority") == 1 or (
            isinstance(destacado, dict) and destacado.get("decision") == "si"
        ):
            item["x"] = 1
        out.append(item)
    out.sort(key=lambda x: (x["s"], x["w"], x["e"], x["i"]))
    return out


# Los grupos de `automaticas._causa` que son «espera algo»; los demás son backlog
_ESPERAN = (
    tablero.ESPERA_OTRA,
    tablero.ESPERA_PERSONA,
    tablero.FALLO_RECIENTE,
    tablero.EN_LIMITE,
)


class _UnaVez(Registro):
    """Los frenos de `registro`, preguntados una vez por proyecto: el del límite relee el gasto."""

    def __init__(self, registro: Registro) -> None:
        super().__init__()
        self._registro = registro
        self._dicho: dict[str, str | None] = {}

    def frena_run(self, store: Store, sesion: Mapping[str, Any]) -> str | None:
        pid = str(sesion.get("scope"))
        if pid not in self._dicho:
            self._dicho[pid] = self._registro.frena_run(store, sesion)
        return self._dicho[pid]


def calcular(
    cfg: Config, store: Store, ahora: datetime, registro: Registro
) -> list[dict[str, Any]]:
    from bandeja import automaticas  # llega hasta el runner, que importa este módulo

    store = store.foto()  # el tablero se lee una vez, para todo lo de abajo
    todas = {d["id"]: d["data"] for d in store.list("tasks")}
    # Lo mismo que la lista «Trabajando ahora», para que el círculo y ella cuenten igual
    con_run = directo.tareas_con_run(store)
    en_marcha = directo.ids_en_marcha(store, ahora)
    listadas = atascos.ids_sin_proceso(store, ahora, directo.sin_proceso(store, ahora, con_run))
    lanzador = automaticas.foto_del_tablero(store, ahora, cfg)
    activos = {x for x in automaticas.leer(store).proyectos if x in cfg.scopes}
    lanzador.sin_parte = automaticas._sin_parte(store, activos)
    frenos = _UnaVez(registro)

    def regla(id_: str, t: dict[str, Any], estado: str, por: str, owner: str) -> tuple[str, bool]:
        if estado == "running":
            # Se pinta en marcha solo lo que cuenta: una entregada sin revisor espera algo
            # «sin proceso» son las de la lista de «En directo», ni una más
            return "r" if id_ in en_marcha else "a", id_ in listadas
        if estado in ("failed", "blocked-question"):
            return "a", False
        task = lanzador.tablero.tasks.get(id_)
        if task is None:  # sin proyecto: el lanzador no la mira
            return "b", False
        try:
            causa = automaticas._causa(lanzador, task, frenos, ahora)
        except Exception:  # una tarea mal escrita no para a las demás
            log.exception("%s: no se pudo mirar si está lista", id_)
            return "b", False
        if causa is None:
            return "n" if task["scope"] in cfg.scopes else "b", False
        return "a" if causa[1] in _ESPERAN else "b", False

    return repartir(todas, regla)


def con_titulos(store: Store, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cada entrada con `l`, el título de hoy (una tarea borrada, su id)."""
    titulos = {d["id"]: d["data"].get("title") for d in store.list("tasks")}
    return [{**x, "l": str(titulos.get(x["i"]) or x["i"])} for x in items]


def tareas(cfg: Config, store: Store, ahora: datetime, registro: Registro) -> list[dict[str, Any]]:
    store = store.foto()
    return con_titulos(store, calcular(cfg, store, ahora, registro))


# --- el gasto y el límite -----------------------------------------------------------------------


def semana(store: Store, ahora: datetime) -> tuple[datetime, datetime]:
    # El documento crudo: `uso.leer` descarta la ventana caducada y su renovación sigue valiendo.
    doc = store.get(uso.COLECCION, uso.DOC)
    ventana = ((doc["data"].get("windows") or {}) if doc else {}).get(uso.VENTANA_SEMANAL) or {}
    fin = _fecha(ventana.get("resetsAt"))
    if fin is None:
        hoy = ahora.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        fin = hoy + timedelta(days=7 - hoy.weekday())
    elif fin <= ahora:
        fin += timedelta(days=7) * ((ahora - fin) // timedelta(days=7) + 1)
    return fin - timedelta(days=7), fin


def millones(tokens: Mapping[str, Mapping[str, int]]) -> float:
    """Los tokens de un run (por modelo), ponderados, en millones."""
    return (
        sum(
            pesos.ponderar(
                modelo,
                input=t.get("input", 0),
                output=t.get("output", 0),
                cache_write=t.get("cacheWrite", 0),
                cache_read=t.get("cacheRead", 0),
            )
            for modelo, t in tokens.items()
        )
        / 1_000_000
    )


# (versión, cuándo, proyecto, millones) de cada run ya leído.
_Run = tuple[int, datetime | None, str, float]


class _Gasto:
    """Los runs ya leídos de un store. La comprobación del límite corre en el bucle del servidor:
    solo se relee lo que cambió, no la historia entera en cada mensaje."""

    def __init__(self) -> None:
        self.candado = threading.Lock()
        self.runs: dict[str, _Run] = {}
        self.proyecto: dict[str, str] = {}  # sesión → proyecto

    def al_dia(self, store: Store) -> list[_Run]:
        with self.candado:
            versiones = store.versiones("runs")
            for rid in self.runs.keys() - versiones.keys():
                del self.runs[rid]
            nuevos = [
                rid
                for rid, v in versiones.items()
                if rid not in self.runs or self.runs[rid][0] != v
            ]
            if len(nuevos) > 200:  # la primera vez: una sola consulta
                docs = store.list("runs", sin=("steps", "prompt"))
                self.proyecto = {
                    d["id"]: str(d["data"].get("scope") or "") for d in store.list("sessions")
                }
            else:
                docs = [d for rid in nuevos if (d := store.get("runs", rid)) is not None]
            for d in docs:
                r = d["data"]
                sid = str(r.get("session"))
                if not self.proyecto.get(sid):
                    sesion = store.get("sessions", sid)
                    self.proyecto[sid] = str(sesion["data"].get("scope") or "") if sesion else ""
                # `tokensSinResultado`: lo visto en un run que acabó sin `result`.
                tokens = r.get("tokens") or r.get("tokensSinResultado")
                self.runs[d["id"]] = (
                    d["version"],
                    _fecha(r.get("createdAt")),
                    self.proyecto[sid],
                    millones(tokens) if isinstance(tokens, dict) else 0.0,
                )
            return list(self.runs.values())


_GASTOS: weakref.WeakKeyDictionary[Store, _Gasto] = weakref.WeakKeyDictionary()


def consumo(store: Store, ahora: datetime) -> dict[str, float]:
    """Millones de tokens ponderados de cada proyecto en la semana en curso."""
    store = store.origen()  # lo ya leído se guarda por store, no por cada `foto()`
    desde, _ = semana(store, ahora)
    out: dict[str, float] = {}
    for _v, creado, pid, gastado in _GASTOS.setdefault(store, _Gasto()).al_dia(store):
        if pid and gastado and creado and creado >= desde:
            out[pid] = out.get(pid, 0.0) + gastado
    for doc in store.list(GASTOS_SUELTOS):  # pocos: uno por resumen de reporte
        g = doc["data"]
        creado = _fecha(g.get("createdAt"))
        suyo = g.get("scope")  # sin proyecto (la limpieza): no cuenta para ningún límite
        if suyo and creado and creado >= desde:
            out[suyo] = out.get(suyo, 0.0) + millones(g["tokens"])
    return out


def limites(store: Store) -> dict[str, float]:
    doc = store.get(COLECCION, DOC)
    return dict(doc["data"].get("millones") or {}) if doc else {}


def en_pct(store: Store) -> dict[str, dict[str, float]]:
    """Los límites puestos en % de la semana (`bandeja.directo_semana`): `{pct, punto}`, con los
    millones que eran un 1 % entonces. Sus millones se recalculan al avanzar la semana."""
    doc = store.get(COLECCION, DOC)
    return dict(doc["data"].get("pct") or {}) if doc else {}


def recalcular(store: Store, nuevos: Mapping[str, tuple[float, float]]) -> None:
    """Pone al día los millones de los límites en %: `{proyecto: (%, millones)}`. El que la persona
    haya cambiado entretanto no se toca."""
    doc = store.get(COLECCION, DOC)
    if doc is None:
        return
    millones_, pct = dict(doc["data"].get("millones") or {}), doc["data"].get("pct") or {}
    for pid, (puesto, m) in nuevos.items():
        if (pct.get(pid) or {}).get("pct") == puesto and pid in millones_:
            millones_[pid] = m
    if millones_ != doc["data"].get("millones"):
        with suppress(VersionConflict):  # la persona acaba de cambiar uno: a la siguiente
            store.set(COLECCION, DOC, {**doc["data"], "millones": millones_}, doc["version"])


def fijar(
    cfg: Config, store: Store, pid: str, limite: Any, pct: dict[str, float] | None = None
) -> None:
    """Pone (número, en millones a la semana; 0 = no lanzar nada) o quita (`None`) un límite.
    `pct`: el que se puso en % (ver `en_pct`)."""
    if all(p["id"] != pid for p in proyectos(cfg, store)):
        cfg.scope(pid)  # KeyError: el proyecto no existe
    if limite is not None and (
        isinstance(limite, bool)
        or not isinstance(limite, int | float)
        or not math.isfinite(limite)
        or not 0 <= limite <= LIMITE_MAX
    ):
        raise ValueError(i18n.t("el límite es un número de millones de tokens, 0 o más, o nada"))
    for _ in range(5):
        doc = store.get(COLECCION, DOC)
        actual = dict(doc["data"].get("millones") or {}) if doc else {}
        if limite is None:
            actual.pop(pid, None)
        else:
            actual[pid] = float(limite)
        en = {k: v for k, v in en_pct(store).items() if k != pid}
        if pct is not None and limite is not None:
            en[pid] = pct
        datos = {"millones": actual, **({"pct": en} if en else {})}
        try:
            store.set(COLECCION, DOC, datos, doc["version"] if doc else None)
            return
        except VersionConflict:
            continue
    raise ValueError(i18n.t("no se pudo guardar el límite: vuelve a probar"))


def _cifra(n: float) -> str:
    return f"{n:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def frena(cfg: Config, store: Store, pid: str, ahora: datetime) -> str | None:
    """Por qué no se puede lanzar un run en ese proyecto; None si se puede."""
    limite = limites(store).get(pid)
    if limite is None:
        return None
    gastado = consumo(store, ahora).get(pid, 0.0)
    if gastado < limite:
        return None
    nombre = cfg.scopes[pid].name if pid in cfg.scopes else pid
    return i18n.t(
        "{0}: «{1}» lleva {2} M de tokens esta semana y su límite es {3} M. Este mensaje no se "
        "ha enviado a Claude. Sube o quita el límite en «En directo» → «Límites por proyecto» y "
        "vuelve a enviarlo."
    ).format(i18n.t(LIMITE_PROYECTO), nombre, _cifra(gastado), _cifra(limite))


def vista(cfg: Config, store: Store, ahora: datetime, registro: Registro) -> dict[str, Any]:
    store = store.foto()
    desde, fin = semana(store, ahora)
    return {
        "proyectos": proyectos(cfg, store),
        "tareas": tareas(cfg, store, ahora, registro),
        "enMarcha": directo.en_marcha_por_proyecto(store, ahora),
        "semana": {"inicio": _iso(desde), "fin": _iso(fin)},
        "consumo": {k: round(v, 3) for k, v in consumo(store, ahora).items()},
        "limites": limites(store),
        "conLimite": [p["id"] for p in proyectos(cfg, store)],
    }
