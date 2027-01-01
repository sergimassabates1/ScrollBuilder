"""Análisis del consumo de la suscripción: dónde se va, por qué modelo y en qué trabajo.

Cuenta los **tokens ponderados** (la escala única de `bandeja.pesos`; es un SUPUESTO, Anthropic no
publica los pesos del límite) por componente, modelo, tipo de trabajo, actividad, proyecto y tarea,
y los reparte entre las entregas cerradas de la ventana.

De dónde sale cada cifra (nada se inventa):

* **Tokens**: los transcripts de Claude Code, mensaje a mensaje (`bandeja.transcripts.Indice`, la
  misma lectura que `bandeja coste`). Por eso las cifras de una ventana cuadran con `bandeja coste`
  sesión a sesión.
* **A qué ejecución, tipo, tarea y proyecto pertenece cada mensaje**: el store (`runs`,
  `sessions` y `tasks`). Un mensaje cae en la ejecución de su sesión que estaba en marcha en ese
  instante.
* **Por qué NO se suman los `tokens` de las ejecuciones (`runs`)**: en una sesión reanudada, el
  `result` de Claude Code trae el total acumulado de toda la sesión, no solo el de ese turno, y la
  ejecución lo guarda tal cual (sin `tokensBase`). Sumar ejecuciones cuenta varias veces lo
  mismo. `sumar_runs` lo mide para dejarlo a la vista (`inflado_por`).

La métrica norte es «tokens ponderados por tarea cerrada y aprobada a la primera»:
consumo ponderado de la ventana ÷ tareas `done` de la ventana que no se reabrieron ni arrancaron
dos veces (no existe un campo «devuelta por la revisión»: es una aproximación).
"""

from __future__ import annotations

import re
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from bandeja import i18n, pesos
from bandeja.tareas import estado
from bandeja.transcripts import epoch

# --- constantes -------------------------------------------------------------------------------

COMPONENTES = ("cacheRead", "cacheWrite", "output", "input")
NOMBRE_COMPONENTE = {
    "cacheRead": "Caché leída",
    "cacheWrite": "Escritura de caché",
    "output": "Salida (lo que escribe el modelo)",
    "input": "Entrada nueva",
}
SIN_TIPO = "Sin tipo (antiguas)"
SIN_PROYECTO = "Sin proyecto"
SIN_TAREA = "Sin tarea enlazada"
NO_EJECUCION = "Fuera de una ejecución"
MARGEN_ANTES_S = 5.0
MARGEN_DESPUES_S = 90.0
ID_TAREA = re.compile(r"\b([A-Z]{2,4}-\d{1,4})\b")
# Los dos únicos grupos de actividad que no dependen de quién lanza el trabajo.
CHAT_FUERA = "Chat del PC fuera de la bandeja"
ENTRE_EJECUCIONES = "Entre ejecuciones"

Cierre = Callable[[dict[str, Any]], datetime | None]


def _visible(clave: str) -> str:
    """El nombre de un grupo: los de relleno, en el idioma de la app."""
    propias = (SIN_TIPO, SIN_PROYECTO, CHAT_FUERA, ENTRE_EJECUCIONES)
    return i18n.t(clave) if clave in propias else clave


# --- ventanas ---------------------------------------------------------------------------------


def parsear_semana(semana: str) -> tuple[datetime, datetime]:
    """«2026-W51» → (lunes 00:00 UTC, lunes siguiente 00:00 UTC). La semana de la suscripción
    empieza el lunes a las 00:00 UTC (`uso.DOC_SEMANAS`), igual que la ISO."""
    m = re.fullmatch(r"(\d{4})-W(\d{2})", semana)
    if not m:
        texto = i18n.t("semana no válida: {0} (usa AAAA-Wnn, p. ej. 2026-W51)")
        raise ValueError(texto.format(repr(semana)))
    lunes = date.fromisocalendar(int(m[1]), int(m[2]), 1)
    ini = datetime(lunes.year, lunes.month, lunes.day, tzinfo=UTC)
    return ini, ini + timedelta(days=7)


def nombre_semana(ini: datetime) -> str:
    iso = ini.astimezone(UTC).isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def semana_anterior(semana: str) -> str:
    ini, _ = parsear_semana(semana)
    return nombre_semana(ini - timedelta(days=7))


# --- tokens ponderados ------------------------------------------------------------------------


def componentes(modelo: str, tokens: tuple[int, int, int, int]) -> dict[str, float]:
    """Tokens ponderados de un mensaje, por componente. `tokens` = (input, output, cacheRead,
    cacheWrite), el orden de `transcripts.Msg`. La suma es `pesos.ponderar`."""
    inp, out, cr, cw = tokens
    w = pesos.peso_modelo(modelo)
    return {
        "input": w * inp,
        "output": w * out,
        "cacheWrite": w * cw,
        "cacheRead": w * pesos.PESO_CACHE_READ * cr,
    }


# --- clasificar una ejecución ----------------------------------------------------------------


@dataclass(frozen=True)
class Ejecucion:
    """Lo que hace falta de un `run` del store."""

    id: str
    sesion: str
    ini: float
    fin: float
    tipo: str
    modelo: str
    actividad: str
    tarea: str | None
    segundos: float
    estado: str
    sin_tipo: bool


def tarea_de(display: str, prompt: str, sesion: dict[str, Any] | None) -> str | None:
    """La tarea a la que sirve una ejecución: el id del texto que la lanzó (su `display`), si no el
    `task` de su sesión y, por último, el id del `prompt` (p. ej. «Contexto de la tarea AA-12»)."""
    m = ID_TAREA.search(display)
    if m:
        return m[1]
    t = (sesion or {}).get("task")
    if isinstance(t, str) and t:
        return t
    m = ID_TAREA.search(prompt[:200])
    return m[1] if m else None


def ejecuciones(
    runs: Iterable[tuple[str, dict[str, Any]]],
    sesiones: dict[str, dict[str, Any]],
    actividad_de: Callable[[str, str, str], str],
) -> list[Ejecucion]:
    """`actividad_de(display, prompt, tipo)`: quién pidió cada ejecución. Lo decide quien llama,
    porque depende de cómo lanza el trabajo."""
    out: list[Ejecucion] = []
    for rid, r in runs:
        ini = epoch(r.get("startedAt"))
        if ini is None:
            continue
        fin = epoch(r.get("endedAt"))
        sid = str(r.get("session"))
        ses = sesiones.get(sid)
        tipo = r.get("tipo") if isinstance(r.get("tipo"), str) and r.get("tipo") else ""
        modelo = r.get("modelo") if isinstance(r.get("modelo"), str) and r.get("modelo") else ""
        display = str(r.get("display") or "")
        prompt = str(r.get("prompt") or "")[:300]
        seg = r.get("seconds")
        out.append(
            Ejecucion(
                id=rid,
                sesion=sid,
                ini=ini,
                fin=fin if fin is not None else float("inf"),
                tipo=tipo or str((ses or {}).get("tipo") or ""),
                modelo=str(modelo),
                actividad=actividad_de(display, prompt, str(tipo)),
                tarea=tarea_de(display, prompt, ses),
                segundos=float(seg) if isinstance(seg, int | float) else 0.0,
                estado=str(r.get("status") or ""),
                sin_tipo=not tipo and not modelo,
            )
        )
    return out


def _por_sesion(runs: list[Ejecucion]) -> dict[str, list[Ejecucion]]:
    d: dict[str, list[Ejecucion]] = defaultdict(list)
    for r in runs:
        d[r.sesion].append(r)
    for lista in d.values():
        lista.sort(key=lambda r: r.ini)
    return d


def buscar_ejecucion(lista: list[Ejecucion], ts: float) -> Ejecucion | None:
    """La ejecución de la sesión en marcha en `ts` (con un margen); si hay solape, la última."""
    hallada: Ejecucion | None = None
    for r in lista:
        if r.ini - MARGEN_ANTES_S <= ts <= r.fin + MARGEN_DESPUES_S:
            hallada = r
        elif r.ini > ts:
            break
    return hallada


# --- filas ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Fila:
    """Un mensaje del asistente, ya clasificado."""

    sesion: str
    ts: float
    modelo: str  # familia
    sub: bool
    comp: dict[str, float] = field(compare=False)
    tokens: int = 0
    tipo: str = SIN_TIPO
    actividad: str = ""
    proyecto: str = SIN_PROYECTO
    tarea: str | None = None
    ejecucion: str | None = None

    @property
    def ponderados(self) -> float:
        return sum(self.comp.values())


def filas(
    mensajes: dict[str, dict[str, Any]],
    runs: list[Ejecucion],
    sesiones: dict[str, dict[str, Any]],
    tareas: dict[str, dict[str, Any]],
    proyecto_carpeta: Callable[[str], str],
    t0: float,
    t1: float,
) -> list[Fila]:
    """Clasifica los mensajes de `[t0, t1)`. `mensajes`: sesión → {id → `transcripts.Msg`}."""
    por_ses = _por_sesion(runs)
    out: list[Fila] = []
    for sid, msgs in mensajes.items():
        ses = sesiones.get(sid)
        lista = por_ses.get(sid, [])
        for m in msgs.values():
            if not t0 <= m.ts < t1:
                continue
            run = buscar_ejecucion(lista, m.ts)
            if run is not None:
                tipo = run.tipo or SIN_TIPO
                act = run.actividad
                tarea = run.tarea
                rid: str | None = run.id
            else:
                tipo = str((ses or {}).get("tipo") or "") or SIN_TIPO
                act = ENTRE_EJECUCIONES if ses is not None or lista else CHAT_FUERA
                t = (ses or {}).get("task")
                tarea = t if isinstance(t, str) and t else None
                rid = None
            scope = (ses or {}).get("scope")
            if not (isinstance(scope, str) and scope) and tarea and tarea in tareas:
                scope = tareas[tarea].get("scope")
            proyecto = scope if isinstance(scope, str) and scope else proyecto_carpeta(sid)
            out.append(
                Fila(
                    sesion=sid,
                    ts=m.ts,
                    modelo=pesos.familia(m.modelo),
                    sub=m.sub,
                    comp=componentes(m.modelo, m.tokens),
                    tokens=sum(m.tokens),
                    tipo=tipo,
                    actividad=act,
                    proyecto=proyecto or SIN_PROYECTO,
                    tarea=tarea,
                    ejecucion=rid,
                )
            )
    return out


NOMBRES_DE_GASTO = {
    "consulta": "Consultas sueltas",
    "limpieza": "Limpieza",
    "oportunidades": "Oportunidades",
    "siguientes": "Siguientes objetivos",
    "juntar": "Juntar pruebas antiguas",
}


def gasto_suelto(g: Mapping[str, Any]) -> list[tuple[str, tuple[int, int, int, int]]]:
    """De un documento de `gastos` (una llamada sin transcripción): (modelo, (input, output,
    cacheRead, cacheWrite)) por cada modelo que usó."""
    claves = ("input", "output", "cacheRead", "cacheWrite")
    tokens = g.get("tokens")
    out: list[tuple[str, tuple[int, int, int, int]]] = []
    for modelo, t in tokens.items() if isinstance(tokens, dict) else ():
        a, b, c, d = (int(t.get(k) or 0) for k in claves)
        out.append((str(modelo), (a, b, c, d)))
    return out


def filas_de_gastos(gastos: Iterable[Mapping[str, Any]], t0: float, t1: float) -> list[Fila]:
    out: list[Fila] = []
    for g in gastos:
        try:
            ts = datetime.fromisoformat(str(g.get("createdAt")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        if not t0 <= ts < t1:
            continue
        tipo = str(g.get("tipo") or "consulta")
        for modelo, tokens in gasto_suelto(g):
            out.append(
                Fila(
                    sesion=f"gasto:{tipo}",
                    ts=ts,
                    modelo=pesos.familia(modelo),
                    sub=False,
                    comp=componentes(modelo, tokens),
                    tokens=sum(tokens),
                    tipo=tipo,
                    actividad=NOMBRES_DE_GASTO.get(tipo, tipo),
                    proyecto=str(g.get("scope") or "") or SIN_PROYECTO,
                )
            )
    return out


# --- agregados --------------------------------------------------------------------------------


def total(fs: Iterable[Fila]) -> float:
    return sum(f.ponderados for f in fs)


def agrupar(
    fs: list[Fila], clave: Callable[[Fila], str], nombre: Callable[[str], str] | None = None
) -> list[dict[str, Any]]:
    """[{clave, nombre, ponderados, tokens, mensajes, pct}] de mayor a menor."""
    g: dict[str, list[Fila]] = defaultdict(list)
    for f in fs:
        g[clave(f)].append(f)
    t = total(fs)
    out = [
        {
            "clave": k,
            "nombre": (nombre or _visible)(k),
            "ponderados": total(v),
            "tokens": sum(f.tokens for f in v),
            "mensajes": len(v),
            "pct": (total(v) / t * 100) if t else 0.0,
        }
        for k, v in g.items()
    ]
    return sorted(out, key=lambda x: -x["ponderados"])


def _cruce(fs: list[Fila]) -> dict[tuple[str, str], float]:
    d: dict[tuple[str, str], float] = defaultdict(float)
    for f in fs:
        d[(f.actividad, f.modelo)] += f.ponderados
    return d


def por_componente(fs: list[Fila]) -> list[dict[str, Any]]:
    t = total(fs)
    out = []
    for c in COMPONENTES:
        p = sum(f.comp[c] for f in fs)
        out.append(
            {
                "clave": c,
                "nombre": i18n.t(NOMBRE_COMPONENTE[c]),
                "ponderados": p,
                "pct": p / t * 100 if t else 0.0,
            }
        )
    return out


def top_gasto(
    fs: list[Fila],
    tareas: dict[str, dict[str, Any]],
    sesiones: dict[str, dict[str, Any]],
    n: int = 10,
) -> list[dict[str, Any]]:
    """Las `n` unidades que más pesan: una tarea (todo lo que se le dedicó) o, sin tarea, una
    sesión. Cada una con su tipo de trabajo dominante, su modelo dominante y su proyecto."""
    g: dict[str, list[Fila]] = defaultdict(list)
    for f in fs:
        g[f"t:{f.tarea}" if f.tarea else f"s:{f.sesion}"].append(f)
    t = total(fs)
    out: list[dict[str, Any]] = []
    for k, v in g.items():
        p = total(v)
        mod: dict[str, float] = defaultdict(float)
        act: dict[str, float] = defaultdict(float)
        for f in v:
            mod[f.modelo] += f.ponderados
            act[f.actividad] += f.ponderados
        if k.startswith("t:"):
            tid = k[2:]
            info = tareas.get(tid) or {}
            nombre = f"{tid} · {str(info.get('title') or '')[:90]}".rstrip(" ·")
        else:
            ses = sesiones.get(k[2:]) or {}
            titulo = str(ses.get("title") or "").strip()
            nombre = titulo[:90] if titulo else i18n.t("Sesión {0}").format(k[2:10])
        out.append(
            {
                "clave": k[2:],
                "nombre": nombre,
                "proyecto": v[0].proyecto,
                "ponderados": p,
                "pct": p / t * 100 if t else 0.0,
                "modelo": max(mod, key=lambda x: mod[x]),
                "actividad": max(act, key=lambda x: act[x]),
                "ejecuciones": len({f.ejecucion for f in v if f.ejecucion}),
                "con_tarea": k.startswith("t:"),
            }
        )
    return sorted(out, key=lambda x: -float(x["ponderados"]))[:n]


# --- entregas (la métrica norte) --------------------------------------------------------------


def a_la_primera(task: dict[str, Any]) -> bool:
    """Aprobada a la primera, con lo que hay: un solo arranque (`running`) y sin reapertura
    (`deliverableLog`). No existe el campo «devuelta por la revisión»: es una aproximación y el
    informe lo dice."""
    arranques = sum(
        1
        for e in task.get("timeline") or []
        if isinstance(e, dict) and e.get("status") == "running"
    )
    return arranques <= 1 and not task.get("deliverableLog")


def peso_coste_tarea(task: dict[str, Any]) -> float | None:
    """Tokens ponderados medidos de la tarea (`cost.byModel`, de `sb coste`), si los hay."""
    cost = task.get("cost")
    if not isinstance(cost, dict) or cost.get("naturaleza") != "medido":
        return None
    by = cost.get("byModel")
    if not isinstance(by, dict):
        return None
    t = 0.0
    for modelo, v in by.items():
        if isinstance(v, dict):
            t += pesos.ponderar(
                str(modelo),
                input=v.get("input", 0),
                output=v.get("output", 0),
                cache_write=v.get("cacheWrite", 0),
                cache_read=v.get("cacheRead", 0),
            )
    return t


def entregas(
    tareas: dict[str, dict[str, Any]], t0: float, t1: float, cierre: Cierre
) -> dict[str, Any]:
    """Las tareas de un proyecto cerradas en la ventana. `cierre(tarea)`: cuándo se cerró."""
    cerradas: list[str] = []
    primera: list[str] = []
    for tid, t in tareas.items():
        if not isinstance(t.get("scope"), str) or estado(t) != "done":
            continue
        dt = cierre(t)
        if dt is None or not t0 <= dt.timestamp() < t1:
            continue
        cerradas.append(tid)
        if a_la_primera(t):
            primera.append(tid)
    costes = [c for tid in cerradas if (c := peso_coste_tarea(tareas[tid])) is not None]
    return {
        "cerradas": len(cerradas),
        "primera": len(primera),
        "devueltas": len(cerradas) - len(primera),
        "acierto_pct": (len(primera) / len(cerradas) * 100) if cerradas else None,
        "ids": sorted(cerradas),
        "ids_primera": sorted(primera),
        "coste_directo_mediana": statistics.median(costes) if costes else None,
        "coste_directo_n": len(costes),
    }


def sumar_runs(runs_dump: Iterable[dict[str, Any]], t0: float, t1: float) -> float:
    """Lo que daría sumar los `tokens` de las ejecuciones de la ventana (el método del análisis del
    17-12). En sesiones reanudadas es un total acumulado: sirve para medir cuánto infla."""
    tot = 0.0
    for r in runs_dump:
        ini = epoch(r.get("startedAt"))
        t = r.get("tokens")
        if ini is None or not t0 <= ini < t1 or not isinstance(t, dict):
            continue
        for modelo, v in t.items():
            if isinstance(v, dict):
                tot += pesos.ponderar(
                    str(modelo),
                    input=v.get("input", 0),
                    output=v.get("output", 0),
                    cache_write=v.get("cacheWrite", 0),
                    cache_read=v.get("cacheRead", 0),
                )
    return tot


# --- el informe -------------------------------------------------------------------------------


def calcular_periodo(
    etiqueta: str,
    t0: float,
    t1: float,
    *,
    mensajes: dict[str, dict[str, Any]],
    runs: list[Ejecucion],
    runs_dump: list[dict[str, Any]],
    sesiones: dict[str, dict[str, Any]],
    tareas: dict[str, dict[str, Any]],
    proyecto_carpeta: Callable[[str], str],
    cierre: Cierre,
    nombre_proyecto: Callable[[str], str] | None = None,
    cuota_u: float | None = None,
    gastos: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Todas las cifras de la ventana `[t0, t1)`. `cuota_u` (0-1): el % de la cuota semanal usado
    en esa ventana, si se conoce (solo vale para una semana entera)."""
    fs = filas(mensajes, runs, sesiones, tareas, proyecto_carpeta, t0, t1)
    fs += filas_de_gastos(gastos, t0, t1)
    t = total(fs)
    ent = entregas(tareas, t0, t1, cierre)
    en_ventana = [r for r in runs if t0 <= r.ini < t1]
    segundos = sum(r.segundos for r in en_ventana)
    sin_enlace = [f for f in fs if not f.tarea]
    sin_tipo = [f for f in fs if f.tipo == SIN_TIPO]
    fuera = [f for f in fs if f.ejecucion is None]
    sum_runs = sumar_runs(runs_dump, t0, t1)
    norte = t / ent["primera"] if ent["primera"] else None
    return {
        "etiqueta": etiqueta,
        "t0": datetime.fromtimestamp(t0, UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "t1": datetime.fromtimestamp(t1, UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "ponderados": t,
        "tokens": sum(f.tokens for f in fs),
        "mensajes": len(fs),
        "cuota_u": cuota_u,
        "componentes": por_componente(fs),
        "modelos": agrupar(fs, lambda f: f.modelo),
        "tipos": agrupar(fs, lambda f: f.tipo),
        "actividades": agrupar(fs, lambda f: f.actividad),
        "proyectos": agrupar(fs, lambda f: f.proyecto, nombre_proyecto),
        "cruce": [
            {"actividad": a, "modelo": m, "ponderados": v}
            for (a, m), v in sorted(_cruce(fs).items(), key=lambda kv: -kv[1])
        ],
        "subagentes": {
            "ponderados": total(f for f in fs if f.sub),
            "pct": (total(f for f in fs if f.sub) / t * 100) if t else 0.0,
        },
        "top": top_gasto(fs, tareas, sesiones),
        "entregas": ent,
        "norte": norte,
        "segundos": segundos,
        "ejecuciones": len(en_ventana),
        "segundos_por_entrega": segundos / ent["primera"] if ent["primera"] else None,
        "aparte": {
            "sin_tarea": {
                "ponderados": total(sin_enlace),
                "pct": (total(sin_enlace) / t * 100) if t else 0.0,
                "por_actividad": agrupar(sin_enlace, lambda f: f.actividad),
            },
            "sin_tipo": {
                "ponderados": total(sin_tipo),
                "pct": (total(sin_tipo) / t * 100) if t else 0.0,
                "ejecuciones": sum(1 for r in en_ventana if r.sin_tipo),
            },
            "fuera_de_ejecucion": {
                "ponderados": total(fuera),
                "pct": (total(fuera) / t * 100) if t else 0.0,
            },
        },
        "suma_de_runs": {
            "ponderados": sum_runs,
            "inflado_por": (sum_runs / t) if t else None,
        },
    }


def pct_cuota(ponderados: float, periodo: dict[str, Any]) -> float | None:
    """Los `ponderados` de un periodo expresados en % de la cuota semanal (o `None` si no se sabe
    cuánta cuota gastó esa semana). Es un reparto proporcional: una estimación."""
    u = periodo.get("cuota_u")
    if u is None or not periodo["ponderados"]:
        return None
    return float(ponderados / periodo["ponderados"] * u * 100)


# --- el CSV -----------------------------------------------------------------------------------

CABECERA_CSV = (
    "periodo",
    "dimension",
    "clave",
    "nombre",
    "ponderados",
    "tokens",
    "mensajes",
    "pct_del_total",
    "pct_de_la_cuota",
)


def filas_csv(p: dict[str, Any]) -> list[list[Any]]:
    out: list[list[Any]] = []

    def add(
        dim: str, clave: str, nombre: str, pond: float, tokens: Any, mens: Any, pct: float
    ) -> None:
        q = pct_cuota(pond, p)
        out.append(
            [
                p["etiqueta"],
                dim,
                clave,
                nombre,
                round(pond),
                "" if tokens is None else tokens,
                "" if mens is None else mens,
                round(pct, 3),
                "" if q is None else round(q, 3),
            ]
        )

    add(
        "total",
        "total",
        i18n.t("Todo el consumo medido en transcripts"),
        p["ponderados"],
        p["tokens"],
        p["mensajes"],
        100.0,
    )
    for dim, key in (
        ("componente", "componentes"),
        ("modelo", "modelos"),
        ("tipo", "tipos"),
        ("actividad", "actividades"),
        ("proyecto", "proyectos"),
    ):
        for x in p[key]:
            add(
                dim,
                x["clave"],
                x["nombre"],
                x["ponderados"],
                x.get("tokens"),
                x.get("mensajes"),
                x["pct"],
            )
    for i, x in enumerate(p["top"], 1):
        add(
            "top10",
            f"{i:02d}:{x['clave']}",
            f"{x['nombre']} [{x['proyecto']} · {x['modelo']} · {x['actividad']}]",
            x["ponderados"],
            None,
            None,
            x["pct"],
        )
    a = p["aparte"]
    add(
        "aparte",
        "sin_tarea",
        i18n.t("Sin tarea enlazada"),
        a["sin_tarea"]["ponderados"],
        None,
        None,
        a["sin_tarea"]["pct"],
    )
    add(
        "aparte",
        "sin_tipo",
        i18n.t("Sin tipo ni modelo (ejecuciones antiguas)"),
        a["sin_tipo"]["ponderados"],
        None,
        None,
        a["sin_tipo"]["pct"],
    )
    add(
        "aparte",
        "fuera_de_ejecucion",
        i18n.t("Fuera de una ejecución"),
        a["fuera_de_ejecucion"]["ponderados"],
        None,
        None,
        a["fuera_de_ejecucion"]["pct"],
    )
    add(
        "aparte",
        "dentro_de_subagentes",
        i18n.t("Dentro de subagentes (ya contado arriba)"),
        p["subagentes"]["ponderados"],
        None,
        None,
        p["subagentes"]["pct"],
    )
    e = p["entregas"]
    for k, v in (
        ("tareas_cerradas", e["cerradas"]),
        ("cerradas_a_la_primera", e["primera"]),
        ("devueltas_o_reabiertas", e["devueltas"]),
        ("ejecuciones", p["ejecuciones"]),
        ("segundos_de_ejecucion", round(p["segundos"])),
    ):
        out.append([p["etiqueta"], "entregas", k, k.replace("_", " "), v, "", "", "", ""])
    if p["norte"] is not None:
        out.append(
            [
                p["etiqueta"],
                "entregas",
                "norte",
                i18n.t("Tokens ponderados por tarea cerrada y aprobada a la primera"),
                round(p["norte"]),
                "",
                "",
                "",
                "",
            ]
        )
    return out


CABECERA_TENDENCIA = (
    "periodo",
    "dias",
    "ponderados",
    "pct_de_la_cuota_semanal",
    "tareas_cerradas",
    "cerradas_a_la_primera",
    "acierto_pct",
    "norte_ponderados_por_entrega",
    "segundos_por_entrega",
    "pct_cache_leida",
    "pct_cache_escritura",
    "pct_salida",
    "pct_opus",
    "pct_conversacion",
    "pct_revision",
)


def fila_tendencia(p: dict[str, Any]) -> list[Any]:
    comp = {c["clave"]: c["pct"] for c in p["componentes"]}
    mod = {m["clave"]: m["pct"] for m in p["modelos"]}
    tip = {t["clave"]: t["pct"] for t in p["tipos"]}
    dias = (
        datetime.fromisoformat(p["t1"].replace("Z", "+00:00"))
        - datetime.fromisoformat(p["t0"].replace("Z", "+00:00"))
    ).total_seconds() / 86400
    e = p["entregas"]

    def r(v: float | None, d: int = 1) -> float | str:
        return "" if v is None else round(v, d)

    return [
        p["etiqueta"],
        r(dias, 2),
        round(p["ponderados"]),
        r(None if p["cuota_u"] is None else p["cuota_u"] * 100),
        e["cerradas"],
        e["primera"],
        r(e["acierto_pct"]),
        "" if p["norte"] is None else round(p["norte"]),
        "" if p["segundos_por_entrega"] is None else round(p["segundos_por_entrega"]),
        r(comp.get("cacheRead")),
        r(comp.get("cacheWrite")),
        r(comp.get("output")),
        r(mod.get("Opus")),
        r(tip.get("conversacion")),
        r(tip.get("supervision")),
    ]
