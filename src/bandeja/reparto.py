"""Reparto del uso de la suscripción: en qué se va la semana.

Modelo → tipo de tarea → proyecto, el corte por quién lo puso en marcha (tú, lanzado por ti,
automático), lo que más pesa y la tendencia frente a la semana pasada.

De dónde sale cada dato (nada se inventa):

* **Tokens**: los transcripts de Claude Code (`bandeja.transcripts`), mensaje a mensaje y con la
  misma lectura que `bandeja coste`. Así entran también los chats del PC que no están en el store.
  De cada uno solo se cuentan tokens: su texto no se guarda ni se enseña.
* **Proyecto, tipo y origen**: el store (`sessions` y `runs`). El proyecto de una sesión que no
  está en él sale de su carpeta.
* **% de la cuota**: la unidad de la suscripción es el % de la ventana semanal que da el propio
  Claude Code (`uso/claude`, y el último punto de cada semana pasada en `uso/semanas`). Ese % se
  reparte entre los trozos en proporción a sus tokens ponderados (`bandeja.pesos`: un SUPUESTO,
  porque Anthropic no publica los pesos del límite, y la web lo dice). Es un reparto, no una medida
  por mensaje. Nunca se habla de dinero.
"""

from __future__ import annotations

import threading
import weakref
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bandeja import i18n, pesos, uso
from bandeja.consumo import NOMBRES_DE_GASTO, gasto_suelto
from bandeja.coste import PROYECTOS_CLAUDE
from bandeja.extensiones import GASTOS_SUELTOS
from bandeja.modelos import TIPOS
from bandeja.store import Store
from bandeja.transcripts import SEMANA_S, SEMANAS, Indice, Msg, codificar, epoch

if TYPE_CHECKING:
    from bandeja.config import Config

MAX_HIJOS = 5  # por nodo; el resto se pliega en «Otras»
SIN_CLASIFICAR = "Sin clasificar"
SIN_PROYECTO = "Sin proyecto"
ORIGENES = ("suyo", "lanzado", "automatico")
ETIQUETA_ORIGEN = {"suyo": "Tuyo", "lanzado": "Lanzado por ti", "automatico": "Automático"}
AYUDA_ORIGEN = {
    "suyo": "Las conversaciones que llevas tú, en la web o en el PC.",
    "lanzado": "Lo que pusiste en marcha y corrió solo: subagentes de tus chats, tareas a mano.",
    "automatico": "Lo que corre sin ti: tareas automáticas y trabajos programados.",
}


@dataclass(frozen=True)
class Opciones:
    """Lo que cambia de una instalación a otra. `proyectos`: id → (nombre, carpeta)."""

    proyectos: Mapping[str, tuple[str, Path]] = field(default_factory=dict)
    etiquetas_origen: Mapping[str, str] = field(default_factory=lambda: ETIQUETA_ORIGEN)
    ayudas_origen: Mapping[str, str] = field(default_factory=lambda: AYUDA_ORIGEN)
    sin_proyecto: str = SIN_PROYECTO
    # Campos de una sesión que dicen que la persona ha escrito en ella (deja de ser automática).
    campos_usuario: tuple[str, ...] = ("usuarioAt",)


# --- semanas y cuota --------------------------------------------------------------------------


def semanas(store: Store, ahora: datetime) -> list[dict[str, Any]]:
    """Las semanas de la suscripción, de la actual hacia atrás: `{inicio, fin, actual, u}`.

    El fin de la actual es el `resetsAt` de la ventana semanal; sin él, el próximo lunes 00:00 UTC.
    `u` (0-1) es el % de la cuota de esa semana: el último dato de la actual, el guardado en
    `uso/semanas` para las pasadas, o `None` si no se conoce."""
    ventana = uso.leer(store, ahora)["windows"].get(uso.VENTANA_SEMANAL) or {}
    fin = uso.fecha(ventana["resetsAt"]) if ventana.get("resetsAt") else None
    if fin is None:
        hoy = ahora.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        fin = hoy + timedelta(days=7 - hoy.weekday())
    doc = store.get(uso.COLECCION, uso.DOC_SEMANAS)
    guardadas = (doc["data"].get("u") if doc else None) or {}
    out = []
    for k in range(SEMANAS):
        f = fin - timedelta(days=7 * k)
        iso = f.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        u = ventana.get("utilization") if k == 0 else guardadas.get(iso)
        out.append(
            {
                "inicio": (f - timedelta(days=7))
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z"),
                "fin": iso,
                "actual": k == 0,
                "u": min(max(float(u), 0.0), 1.0) if isinstance(u, int | float) else None,
            }
        )
    return out


# --- clasificar un mensaje --------------------------------------------------------------------


def origen(
    sesion: dict[str, Any] | None,
    entrypoint: str | None,
    sub: bool,
    campos_usuario: tuple[str, ...] = ("usuarioAt",),
) -> str:
    """Quién la puso en marcha. Una sesión con `auto` es automática, salvo que la persona haya
    escrito en ella (como `esAuto` de la web): entonces vale como las demás. Una que abrió es suya
    (el hilo principal) y lo que lanzó desde ella, los subagentes, corrió solo; una tarea que
    arrancó a mano (con `task`) también. Una sesión fuera del store es un chat del PC, salvo que
    Claude Code la arrancara desde el SDK (`claude -p` de un script): automática."""
    if sesion is not None:
        if sesion.get("auto") and not any(sesion.get(c) for c in campos_usuario):
            return "automatico"
        if sesion.get("task") or sub:
            return "lanzado"
        return "suyo"
    if entrypoint and entrypoint.startswith("sdk"):
        return "automatico"
    return "lanzado" if sub else "suyo"


@dataclass
class _Ctx:
    sesiones: dict[str, dict[str, Any]]
    runs: dict[str, list[tuple[float, float | None, str]]]  # sesión → (inicio, fin, tipo)
    scopes: dict[str, str]  # id → nombre
    proyectos: dict[str, str]  # carpeta codificada → id de proyecto
    sin_proyecto: str = SIN_PROYECTO
    gastos: list[dict[str, Any]] = field(default_factory=list)  # consultas sueltas (`gastos`)

    def tipo(self, sid: str, ts: float) -> str:
        for ini, fin, tipo in self.runs.get(sid, []):
            if ini <= ts <= (fin if fin is not None else ts):
                return tipo
        sesion = self.sesiones.get(sid) or {}
        t = sesion.get("tipo")
        return t if isinstance(t, str) and t else SIN_CLASIFICAR

    def proyecto(self, sid: str, proyecto: str) -> str:
        scope = (self.sesiones.get(sid) or {}).get("scope")
        if isinstance(scope, str) and scope:
            return scope
        return self.proyectos.get(proyecto, "")

    def nombre(self, scope: str) -> str:
        return self.scopes.get(scope) or (scope if scope else i18n.t(self.sin_proyecto))


def nombre_tipo(clave: str) -> str:
    """Nombre del tipo de tarea tal como sale en Ajustes (`modelos.TIPOS`)."""
    t = TIPOS.get(clave)
    if t is None and clave in NOMBRES_DE_GASTO:
        return i18n.t(NOMBRES_DE_GASTO[clave])
    return i18n.t(str(t["nombre"]) if t else clave)


def _contexto(store: Store, op: Opciones) -> _Ctx:
    sesiones = {d["id"]: d["data"] for d in store.list("sessions")}
    runs: dict[str, list[tuple[float, float | None, str]]] = defaultdict(list)
    for d in store.list("runs", sin=("steps",)):
        r = d["data"]
        ini = epoch(r.get("startedAt"))
        if ini is None:
            continue
        tipo = r.get("tipo")
        runs[str(r.get("session"))].append(
            (ini, epoch(r.get("endedAt")), tipo if isinstance(tipo, str) and tipo else "")
        )
    # Un run sin tipo no pisa el de la sesión: se resuelve al consultar.
    limpias = {sid: sorted((i, f, t) for i, f, t in lista if t) for sid, lista in runs.items()}
    proyectos: dict[str, str] = {}
    for scope, (_, carpeta) in op.proyectos.items():
        proyectos.setdefault(codificar(carpeta), scope)
    nombres = {k: v[0] for k, v in op.proyectos.items()}
    gastos = [d["data"] for d in store.list(GASTOS_SUELTOS)]
    return _Ctx(sesiones, limpias, nombres, proyectos, op.sin_proyecto, gastos)


# --- el cálculo -------------------------------------------------------------------------------


@dataclass
class _Fila:
    sid: str
    msg: Msg | None  # None: una consulta suelta, sin transcripción
    modelo: str
    tipo: str
    scope: str
    origen: str
    ponderados: float
    tokens: int


def _filas(indice: Indice, ctx: _Ctx, op: Opciones, desde: float, hasta: float) -> list[_Fila]:
    filas: list[_Fila] = []
    for sid, msgs in indice.sesiones().items():
        ep, proyecto = indice.info(sid)
        sesion = ctx.sesiones.get(sid)
        scope = ctx.proyecto(sid, proyecto)
        for m in msgs.values():
            if not desde <= m.ts < hasta:
                continue
            filas.append(
                _Fila(
                    sid=sid,
                    msg=m,
                    modelo=pesos.familia(m.modelo),
                    tipo=ctx.tipo(sid, m.ts),
                    scope=scope,
                    origen=origen(sesion, ep, m.sub, op.campos_usuario),
                    ponderados=pesos.ponderado(m.modelo, m.tokens),
                    tokens=sum(m.tokens),
                )
            )
    for g in ctx.gastos:
        ts = epoch(g.get("createdAt"))
        if ts is None or not desde <= ts < hasta:
            continue
        for modelo, tokens in gasto_suelto(g):
            clave = str(g.get("tipo") or "consulta")
            filas.append(
                _Fila(
                    sid=f"gasto:{clave}",
                    msg=None,
                    modelo=pesos.familia(modelo),
                    tipo=clave,
                    scope=str(g.get("scope") or ""),
                    origen="automatico",
                    ponderados=pesos.ponderado(modelo, tokens),
                    tokens=sum(tokens),
                )
            )
    return filas


def _nodo(clave: str, nombre: str, filas: list[_Fila], escala: float | None) -> dict[str, Any]:
    p = sum(f.ponderados for f in filas)
    return {
        "clave": clave,
        "nombre": nombre,
        "ponderados": round(p, 1),
        "tokens": sum(f.tokens for f in filas),
        "pct": None if escala is None else p * escala * 100,
    }


def _agrupar(
    filas: list[_Fila],
    niveles: list[tuple[str, Callable[[_Fila], str], Callable[[str], str]]],
    escala: float | None,
) -> list[dict[str, Any]]:
    if not niveles:
        return []
    campo, clave, nombre = niveles[0]
    grupos: dict[str, list[_Fila]] = defaultdict(list)
    for f in filas:
        grupos[clave(f)].append(f)
    ordenados = sorted(grupos.items(), key=lambda kv: -sum(f.ponderados for f in kv[1]))
    nodos = []
    for k, fs in ordenados[: MAX_HIJOS if campo != "modelo" else None]:
        n = _nodo(k, nombre(k), fs, escala)
        n["hijos"] = _agrupar(fs, niveles[1:], escala)
        nodos.append(n)
    resto = [f for _, fs in ordenados[MAX_HIJOS:] for f in fs] if campo != "modelo" else []
    if resto:
        n = _nodo("__otras__", i18n.t("Otras"), resto, escala)
        n["hijos"] = []
        nodos.append(n)
    return nodos


def calcular(
    store: Store,
    op: Opciones,
    indice: Indice,
    semana: int = 0,
    ahora: datetime | None = None,
) -> dict[str, Any]:
    """El reparto de la semana `semana` (0 = la actual, 1 = la anterior…)."""
    ahora = ahora or datetime.now(UTC)
    todas = semanas(store, ahora)
    semana = min(max(semana, 0), len(todas) - 1)
    sel = todas[semana]
    ini = uso.fecha(sel["inicio"])
    fin = uso.fecha(sel["fin"])
    assert ini is not None and fin is not None
    t0, t1 = ini.timestamp(), min(fin.timestamp(), ahora.timestamp())  # nada del futuro
    ctx = _contexto(store, op)
    filas = _filas(indice, ctx, op, t0, t1)
    total_p = sum(f.ponderados for f in filas)
    u = sel["u"]
    escala = (u / total_p) if (u is not None and total_p > 0) else None
    arbol = _agrupar(
        filas,
        [
            ("modelo", lambda f: f.modelo, lambda k: k),
            ("tipo", lambda f: f.tipo, nombre_tipo),
            ("scope", lambda f: f.scope, ctx.nombre),
        ],
        escala,
    )
    por_origen = []
    for o in ORIGENES:
        fs = [f for f in filas if f.origen == o]
        n = _nodo(o, i18n.t(op.etiquetas_origen[o]), fs, escala)
        n["ayuda"] = i18n.t(op.ayudas_origen[o])
        n["parte"] = (n["ponderados"] / total_p * 100) if total_p else 0.0
        por_origen.append(n)
    # Top 5: las sesiones que más pesan
    por_sesion: dict[str, list[_Fila]] = defaultdict(list)
    for f in filas:
        por_sesion[f.sid].append(f)
    top = []
    for sid, fs in sorted(por_sesion.items(), key=lambda kv: -sum(f.ponderados for f in kv[1]))[:5]:
        s = ctx.sesiones.get(sid)
        n = _nodo(sid, "", fs, escala)
        modelos: dict[str, float] = defaultdict(float)
        for f in fs:
            modelos[f.modelo] += f.ponderados
        if sid.startswith("gasto:"):
            n["nombre"] = nombre_tipo(sid[6:])
        elif s:
            n["nombre"] = str(s.get("title") or sid[:8])
        else:
            n["nombre"] = i18n.t("Chat del PC · {0}").format(sid[:8])
        n["empresa"] = ctx.nombre(fs[0].scope)
        por_origen_s: dict[str, float] = defaultdict(float)
        for f in fs:
            por_origen_s[f.origen] += f.ponderados
        n["origen"] = max(por_origen_s, key=lambda k: por_origen_s[k])  # el que más pesa
        n["modelo"] = max(modelos, key=lambda k: modelos[k])
        top.append(n)
    # Tendencia: la semana pasada hasta el mismo punto de la semana (si esta ya acabó, entera)
    trans = min(max(ahora.timestamp() - t0, 0.0), SEMANA_S) if semana == 0 else SEMANA_S
    previa = _filas(indice, ctx, op, t0 - SEMANA_S, t0 - SEMANA_S + trans)
    p_prev = sum(f.ponderados for f in previa)
    por_modelo_prev: dict[str, float] = defaultdict(float)
    for f in previa:
        por_modelo_prev[f.modelo] += f.ponderados
    modelos_act = {n["nombre"]: n["ponderados"] for n in arbol}
    tendencia = {
        "ponderados": round(total_p, 1),
        "previa": round(p_prev, 1),
        "variacion": ((total_p - p_prev) / p_prev * 100) if p_prev > 0 else None,
        "tokens": sum(f.tokens for f in filas),
        "tokens_previa": sum(f.tokens for f in previa),
        "hasta": datetime.fromtimestamp(t0 - SEMANA_S + trans, UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z"),
        "modelos": [
            {
                "nombre": m,
                "ponderados": round(modelos_act.get(m, 0.0), 1),
                "previa": round(por_modelo_prev.get(m, 0.0), 1),
            }
            for m in sorted(set(modelos_act) | set(por_modelo_prev))
        ],
    }

    from bandeja import circulo  # llega hasta el runner, que importa este módulo

    fichas = {d["id"]: d["data"] for d in store.list("scopes")}
    colores = circulo.colores(op.proyectos, fichas)

    def titulo_tarea(tid: str) -> str:
        doc = store.get("tasks", tid)
        return str((doc["data"].get("title") if doc else "") or "")

    return {
        "semanas": todas,
        "semana": semana,
        "u": u,
        "total": {
            "ponderados": round(total_p, 1),
            "tokens": sum(f.tokens for f in filas),
            "pct": None if escala is None else total_p * escala * 100,
            "mensajes": len(filas),
        },
        "pesos": pesos.para_web(),
        "arbol": arbol,
        "origen": por_origen,
        "top": top,
        "tendencia": tendencia,
        "cubo": _cubo(filas, ctx, op, titulo_tarea, colores),
    }


def _cubo(
    filas: list[_Fila],
    ctx: _Ctx,
    op: Opciones,
    titulos: Callable[[str], str],
    colores: dict[str, str],
) -> dict[str, Any]:
    """Lo gastado en la semana por cada combinación de modelo, tipo, proyecto, origen y tarea: con
    él, la vista reparte por cualquiera de los cinco y filtra por los demás sin volver a pedir.

    `dims` nombra los valores de cada dimensión (de más a menos gasto) y cada fila de `filas` lleva
    un índice por dimensión, en ese orden, y sus tokens ponderados; un proyecto lleva además su
    color. Una sesión sin tarea del tablero cuenta como su propia «tarea», con el título de la
    conversación."""
    grupos: dict[tuple[str, ...], float] = defaultdict(float)
    for f in filas:
        tarea = (ctx.sesiones.get(f.sid) or {}).get("task")
        clave = tarea if isinstance(tarea, str) and tarea else f"s:{f.sid}"
        grupos[(f.modelo, f.tipo, f.scope, f.origen, clave)] += f.ponderados

    def nombre_tarea(clave: str) -> str:
        if not clave.startswith("s:"):
            return titulos(clave) or clave
        sesion = ctx.sesiones.get(clave[2:])
        if clave.startswith("s:gasto:"):
            return nombre_tipo(clave[8:])
        if sesion is None:
            return i18n.t("Chat del PC · {0}").format(clave[2:10])
        return str(sesion.get("title") or clave[2:10])

    nombres: tuple[tuple[str, Callable[[str], str]], ...] = (
        ("modelo", lambda k: k),
        ("tipo", nombre_tipo),
        ("proyecto", ctx.nombre),
        ("origen", lambda k: i18n.t(op.etiquetas_origen[k])),
        ("tarea", nombre_tarea),
    )
    dims: dict[str, list[dict[str, str]]] = {}
    indices: list[dict[str, int]] = []
    for i, (dim, nombre) in enumerate(nombres):
        suma: dict[str, float] = defaultdict(float)
        for k, p in grupos.items():
            suma[k[i]] += p
        claves = sorted(suma, key=lambda c: (-suma[c], c))
        dims[dim] = [{"clave": c, "nombre": nombre(c)} for c in claves]
        indices.append({c: n for n, c in enumerate(claves)})
    for d in dims["proyecto"]:
        d["color"] = colores.get(d["clave"], "")
    return {
        "dims": dims,
        "filas": [
            [*(indices[i][c] for i, c in enumerate(k)), round(p, 1)] for k, p in grupos.items()
        ],
    }


def consumo_de(
    store: Store, op: Opciones, indice: Indice, scope: str, desde: float, hasta: float
) -> dict[str, Any]:
    """Lo gastado por un proyecto entre dos instantes: sus tokens y qué parte es de todo lo gastado
    en ese tiempo (por tokens ponderados, como los gráficos). `indice`, ya refrescado."""
    filas = _filas(indice, _contexto(store, op), op, desde, hasta)
    total = sum(f.ponderados for f in filas)
    suyas = [f for f in filas if f.scope == scope]
    parte = sum(f.ponderados for f in suyas) / total * 100 if total > 0 else None
    return {"tokens": sum(f.tokens for f in suyas), "parte": parte}


# --- el servicio de la web -------------------------------------------------------------------


@dataclass(frozen=True)
class PorProyecto:
    """Tokens ponderados de una semana por proyecto («» es lo de fuera de ellos), los de las últimas
    24 h y el uso (0-1) que da Claude Code, si se conoce."""

    u: float | None
    total: float
    semana: Mapping[str, float]
    dia: Mapping[str, float]
    tokens: Mapping[str, int] = field(default_factory=dict)  # sin ponderar, de esa semana


class Reparto:
    """Lo que usa la web: el índice de transcripts se lee en segundo plano (varios GB la primera
    vez) y la web ve «calculando» hasta que está."""

    def __init__(
        self,
        store: Store,
        opciones: Opciones | Callable[[], Opciones],
        raiz: Path = PROYECTOS_CLAUDE,
        reloj: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.reloj = reloj
        self.store = store
        # Una función se pregunta en cada cálculo: los proyectos pueden cambiar en caliente.
        self.opciones = opciones if callable(opciones) else lambda: opciones
        self.indice = Indice(raiz)
        self._hilo: threading.Thread | None = None
        self._listo_desde: datetime | None = None
        self._lock = threading.Lock()
        self._ultimo: float = 0.0
        # Las cuentas por proyecto y con qué lectura y qué semana se hicieron.
        self._proyectos: tuple[tuple[float, str], list[PorProyecto]] | None = None

    def _trabajar(self, desde: datetime) -> None:
        try:
            self.indice.refrescar(desde)
            with self._lock:
                # Lo de antes ya leído sigue leído: una semana vieja de «Consumo» no se repite.
                self._listo_desde = min(desde, self._listo_desde or desde)
                self._ultimo = datetime.now(UTC).timestamp()
        except OSError:
            pass

    def _al_dia(
        self, desde: datetime, ahora: datetime, espera: float = 0.0, fresco_ya: bool = False
    ) -> bool:
        """¿El índice cubre desde `desde`? Si no, o si tiene más de un minuto, lo pone a leer.
        `fresco_ya`: espera también a esa relectura, y solo vale si acaba a tiempo."""
        with self._lock:
            cubre = self._listo_desde is not None and self._listo_desde <= desde
            fresco = cubre and ahora.timestamp() - self._ultimo < 60
            if not fresco and (self._hilo is None or not self._hilo.is_alive()):
                self._hilo = threading.Thread(
                    target=self._trabajar, args=(desde,), daemon=True, name="uso-reparto"
                )
                self._hilo.start()
            hilo = self._hilo
        falta = not fresco if fresco_ya else not cubre
        if falta and espera and hilo is not None:
            hilo.join(espera)
            with self._lock:
                cubre = self._listo_desde is not None and self._listo_desde <= desde
                fresco = cubre and not hilo.is_alive()
        return fresco if fresco_ya else cubre

    def pedir(
        self, semana: int, ahora: datetime | None = None, espera: float = 0.0
    ) -> dict[str, Any]:
        """El reparto de la semana, o `{"calculando": True, ...}` si el índice aún no la cubre.
        Con un índice que la cubre pero tiene más de un minuto, devuelve ese y lo refresca."""
        ahora = ahora or self.reloj()
        todas = semanas(self.store, ahora)
        semana = min(max(semana, 0), len(todas) - 1)
        # Para la tendencia hace falta también la semana anterior.
        desde = uso.fecha(todas[min(semana + 1, len(todas) - 1)]["inicio"]) or ahora
        if not self._al_dia(desde, ahora, espera):
            return {
                "calculando": True,
                "hechos": self.indice.hechos,
                "total": self.indice.total,
                "semanas": todas,
                "semana": semana,
            }
        return calcular(self.store, self.opciones(), self.indice, semana, ahora)

    def por_proyecto(
        self, ahora: datetime, espera: float = 0.0, exigir: bool = False
    ) -> list[PorProyecto] | None:
        """Lo gastado por proyecto en la semana actual y en la anterior; None mientras se leen las
        conversaciones por primera vez o, con `exigir`, si en `espera` segundos no están al día. Las
        cuentas se rehacen con cada lectura nueva; el uso, que es barato, siempre es el de ahora."""
        todas = semanas(self.store, ahora)[:2]
        desde = uso.fecha(todas[-1]["inicio"]) or ahora
        fresco = self._al_dia(desde, ahora, espera, fresco_ya=True)
        if not fresco and (exigir or not self._al_dia(desde, ahora)):
            return None
        with self._lock:
            clave, hecho = (self._ultimo, str(todas[0]["inicio"])), self._proyectos
        if hecho is None or hecho[0] != clave:
            op = self.opciones()
            ctx = _contexto(self.store, op)
            cuentas = []
            for s in todas:
                ini, fin = uso.fecha(s["inicio"]), uso.fecha(s["fin"])
                assert ini is not None and fin is not None
                semana: dict[str, float] = defaultdict(float)
                dia: dict[str, float] = defaultdict(float)
                tokens: dict[str, int] = defaultdict(int)
                for f in _filas(self.indice, ctx, op, ini.timestamp(), fin.timestamp()):
                    semana[f.scope] += f.ponderados
                    tokens[f.scope] += f.tokens
                    if f.msg is not None and f.msg.ts >= ahora.timestamp() - 86400:
                        dia[f.scope] += f.ponderados
                total = sum(semana.values())
                cuentas.append(PorProyecto(None, total, dict(semana), dict(dia), dict(tokens)))
            hecho = (clave, cuentas)
            with self._lock:
                self._proyectos = hecho
        return [
            PorProyecto(s["u"], c.total, c.semana, c.dia, c.tokens)
            for s, c in zip(todas, hecho[1], strict=False)
        ]

    def de_proyecto(
        self, scope: str, ahora: datetime, espera: float = 0.0
    ) -> dict[str, Any] | None:
        """Tokens de un proyecto en la semana de la suscripción y en la anterior entera, y qué parte
        es de lo de esta (por tokens ponderados); None mientras se leen las conversaciones. Sale
        de las cuentas de `por_proyecto`, que no se rehacen en cada consulta."""
        cuentas = self.por_proyecto(ahora, espera)
        if cuentas is None:
            return None
        esta, antes = cuentas
        parte = esta.semana.get(scope, 0.0) / esta.total * 100 if esta.total > 0 else None
        return {
            "tokens": esta.tokens.get(scope, 0),
            "parte": parte,
            "previos": antes.tokens.get(scope, 0),
        }


_CREAR = threading.Lock()
_COMPARTIDOS: weakref.WeakKeyDictionary[Store, Reparto] = weakref.WeakKeyDictionary()


def compartido(store: Store, cfg: Config) -> Reparto:
    """El de «Consumo» y «En directo»: las conversaciones se leen y se guardan una sola vez."""
    from bandeja import consumo_informe  # importa este módulo

    with _CREAR:
        if store not in _COMPARTIDOS:
            _COMPARTIDOS[store] = Reparto(store, lambda: consumo_informe.opciones_de(cfg))
        return _COMPARTIDOS[store]
