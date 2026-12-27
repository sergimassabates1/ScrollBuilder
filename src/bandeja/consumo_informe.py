"""El informe semanal de consumo: CSV, JSON y página HTML de una semana, `tendencia.csv` y la
línea base de un periodo. Lee el store (`runs`, `sessions`, `tasks`, `uso`) y los transcripts de
Claude Code (solo para contar tokens); no escribe nada en el tablero.

`bandeja consumo` lo llama con la configuración de la instalación (`fuente_de`). Quien tenga su
propio lanzador pasa su `Fuente`: quién pidió cada ejecución, cuándo se cerró una tarea y los
textos del informe.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bandeja import consumo as cs
from bandeja import i18n, pesos, reparto, uso
from bandeja.consumo_html import Textos, renderizar
from bandeja.coste import PROYECTOS_CLAUDE, measure
from bandeja.extensiones import GASTOS_SUELTOS
from bandeja.store import Store
from bandeja.transcripts import Indice, codificar, epoch

if TYPE_CHECKING:
    from bandeja.config import Config

CARPETA = "consumo"  # dentro de la carpeta de datos
SEMANA = re.compile(r"\d{4}-W\d{2}")


def actividad_de(display: str, prompt: str, tipo: str) -> str:
    """Quién pidió una ejecución, con lo que deja la web de serie."""
    d = display.strip()
    if d.startswith(("Revisión", *i18n.prefijos("Revisión · {tid}"))) or tipo == "supervision":
        return i18n.t("Revisiones")
    if tipo == "conversacion" or not d:
        return i18n.t("Conversación y seguimiento")
    return i18n.t("Otras ejecuciones")


def cierre(task: dict[str, Any]) -> datetime | None:
    """Instante del último cierre; con solo `doneOn`, el final de ese día (hora del equipo)."""
    linea = task.get("timeline")
    marcas = [
        ts
        for e in (linea if isinstance(linea, list) else [])
        if isinstance(e, dict) and e.get("status") == "done"
        if (ts := epoch(e.get("at"))) is not None
    ]
    if marcas:
        return datetime.fromtimestamp(max(marcas), UTC)
    try:
        d = date.fromisoformat(str(task.get("doneOn")))
    except ValueError:
        return None
    return datetime(d.year, d.month, d.day, 23, 59, 59).astimezone()


@dataclass
class Fuente:
    """De dónde sale el informe y lo que depende de cada instalación."""

    store: Store
    opciones: reparto.Opciones = field(default_factory=reparto.Opciones)
    actividad_de: Callable[[str, str, str], str] = actividad_de
    cierre: cs.Cierre = cierre
    textos: Textos = field(default_factory=Textos)


def opciones_de(cfg: Config) -> reparto.Opciones:
    return reparto.Opciones(proyectos={k: (v.name, v.repo) for k, v in cfg.scopes.items()})


def fuente_de(cfg: Config, store: Store | None = None) -> Fuente:
    return Fuente(store or Store(cfg.store_path), opciones_de(cfg))


# --- entradas y cálculo -----------------------------------------------------------------------


def cargar_entradas(f: Fuente) -> dict[str, Any]:
    """Lo que el informe necesita del store: ejecuciones, sesiones y tareas (solo lectura)."""
    sesiones = {d["id"]: d["data"] for d in f.store.list("sessions")}
    runs_dump = [dict(d["data"], id=d["id"]) for d in f.store.list("runs", sin=("steps",))]
    tareas = {d["id"]: d["data"] for d in f.store.list("tasks")}
    carpetas: dict[str, str] = {}
    for scope, (_, carpeta) in f.opciones.proyectos.items():
        carpetas.setdefault(codificar(carpeta), scope)
    return {
        "sesiones": sesiones,
        "runs_dump": runs_dump,
        "runs": cs.ejecuciones(((r["id"], r) for r in runs_dump), sesiones, f.actividad_de),
        "tareas": tareas,
        "gastos": [d["data"] for d in f.store.list(GASTOS_SUELTOS)],
        "carpetas": carpetas,
        "nombres": {k: v[0] for k, v in f.opciones.proyectos.items()},
    }


def _u_de(store: Store, t0: datetime, ahora: datetime) -> float | None:
    """% de cuota (0-1) de la semana que empieza en `t0` (`reparto.semanas`, de Claude Code)."""
    for s in reparto.semanas(store, ahora):
        ini = uso.fecha(s["inicio"])
        if ini is not None and abs(ini.timestamp() - t0.timestamp()) < 3600:
            return None if s["u"] is None else float(s["u"])
    doc = store.get(uso.COLECCION, uso.DOC_SEMANAS)
    guardadas = (doc["data"].get("u") if doc else None) or {}
    fin = (t0 + timedelta(days=7)).isoformat(timespec="seconds").replace("+00:00", "Z")
    u = guardadas.get(fin)
    return float(u) if isinstance(u, int | float) else None


def calcular(
    f: Fuente,
    indice: Indice,
    etiqueta: str,
    t0: datetime,
    t1: datetime,
    ahora: datetime,
    entradas: dict[str, Any] | None = None,
    con_cuota: bool = True,
) -> dict[str, Any]:
    e = entradas or cargar_entradas(f)
    ind_info = {sid: indice.info(sid)[1] for sid in indice.sesiones()}
    carpetas = e["carpetas"]
    p = cs.calcular_periodo(
        etiqueta,
        t0.timestamp(),
        min(t1.timestamp(), ahora.timestamp()),
        mensajes=indice.sesiones(),
        runs=e["runs"],
        runs_dump=e["runs_dump"],
        sesiones=e["sesiones"],
        tareas=e["tareas"],
        gastos=e.get("gastos") or (),
        cierre=f.cierre,
        proyecto_carpeta=lambda sid: carpetas.get(ind_info.get(sid, ""), ""),
        nombre_proyecto=lambda k: e["nombres"].get(k) or k,
        cuota_u=_u_de(f.store, t0, ahora) if con_cuota else None,
    )
    p["t1_semana"] = t1.isoformat(timespec="seconds").replace("+00:00", "Z")
    p["en_curso"] = ahora < t1
    p["dias_con_datos"] = (min(t1, ahora) - t0).total_seconds() / 86400
    return p


def verificar(
    p: dict[str, Any], indice: Indice, t0: datetime, raiz: Path, clave: str = "coste"
) -> dict[str, Any]:
    """Cuadra el total y cada dimensión con `bandeja coste` (`coste.measure`) sesión a sesión."""
    fin = datetime.fromisoformat(p["t1"].replace("Z", "+00:00"))
    por_coste = 0.0
    tokens_coste = 0
    for sid in indice.sesiones():
        c = measure(sid, t0, fin - timedelta(microseconds=1), raiz)
        por_coste += pesos.ponderados_por_modelo(c["byModel"])
        tokens_coste += sum(c["total"].values())

    def dif(a: float, b: float) -> float:
        return abs(a - b) / b * 100 if b else 0.0

    sumas = {
        "componentes": sum(x["ponderados"] for x in p["componentes"]),
        "modelos": sum(x["ponderados"] for x in p["modelos"]),
        "tipos": sum(x["ponderados"] for x in p["tipos"]),
        "actividades": sum(x["ponderados"] for x in p["actividades"]),
        "proyectos": sum(x["ponderados"] for x in p["proyectos"]),
        "informe": p["ponderados"],
    }
    desvios = {k: round(dif(v, por_coste), 4) for k, v in sumas.items()}
    desvios["tokens"] = round(dif(p["tokens"], tokens_coste), 4)
    return {
        "periodo": p["etiqueta"],
        clave: {"ponderados": round(por_coste), "tokens": tokens_coste},
        "informe": {"ponderados": round(p["ponderados"]), "tokens": p["tokens"]},
        "desvio_pct": desvios,
        "cuadra": all(v <= 0.1 for v in desvios.values()),
    }


# --- ficheros ---------------------------------------------------------------------------------


def _escribir_csv(ruta: Path, cabecera: tuple[str, ...], filas: list[list[Any]]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cabecera)
        w.writerows(filas)


def leer_csv(ruta: Path | None) -> list[dict[str, str]]:
    if ruta is None or not ruta.is_file():
        return []
    with ruta.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def generar(
    f: Fuente,
    semana: str,
    salida: Path,
    *,
    semanas: int = 4,
    proyectos: Path | None = None,
    verificar_con_coste: bool = False,
    base: Path | None = None,
    ahora: datetime | None = None,
    clave_coste: str = "coste",
) -> dict[str, Any]:
    """Genera `AAAA-Wnn.csv`, `.json` y `.html`, `ultimo.html` y `tendencia.csv` en `salida` y
    devuelve el resumen. Solo lee el store."""
    ahora = ahora or datetime.now(UTC)
    t0, _ = cs.parsear_semana(semana)
    indice = Indice(proyectos or PROYECTOS_CLAUDE)
    n = max(semanas, 1)
    primero = t0 - timedelta(days=7 * (n - 1))
    print(
        i18n.t("Leyendo transcripts desde {0} (puede tardar unos minutos)…").format(
            f"{primero:%Y-%m-%d}"
        ),
        file=sys.stderr,
    )
    indice.refrescar(primero)
    entradas = cargar_entradas(f)
    periodos: list[dict[str, Any]] = []
    for k in range(n - 1, -1, -1):
        ini = t0 - timedelta(days=7 * k)
        if ini > ahora:
            continue
        periodos.append(
            calcular(
                f, indice, cs.nombre_semana(ini), ini, ini + timedelta(days=7), ahora, entradas
            )
        )
    if not periodos:
        raise ValueError(
            i18n.t("la semana {0} aún no ha empezado: no hay nada que medir").format(semana)
        )
    actual = periodos[-1]
    hist = leer_csv(salida / "tendencia.csv")
    previas = [h for h in hist if h["periodo"] not in {p["etiqueta"] for p in periodos}]
    html = renderizar(actual, periodos, previas, leer_csv(base), f.textos)
    salida.mkdir(parents=True, exist_ok=True)
    _escribir_csv(salida / f"{semana}.csv", cs.CABECERA_CSV, cs.filas_csv(actual))
    (salida / f"{semana}.html").write_text(html, encoding="utf-8")
    (salida / "ultimo.html").write_text(html, encoding="utf-8")
    (salida / f"{semana}.json").write_text(
        json.dumps(
            {"semana": semana, "periodos": periodos}, ensure_ascii=False, indent=1, default=str
        ),
        encoding="utf-8",
    )
    # La tendencia conserva lo publicado de las semanas que ya no se pueden recalcular.
    vivas = {p["etiqueta"]: cs.fila_tendencia(p) for p in periodos if p["mensajes"] > 0}
    previo = {
        h["periodo"]: [h[c] for c in cs.CABECERA_TENDENCIA]
        for h in hist
        if h["periodo"] not in vivas
    }
    todas = {**previo, **vivas}
    _escribir_csv(
        salida / "tendencia.csv", cs.CABECERA_TENDENCIA, [todas[k] for k in sorted(todas)]
    )
    resumen: dict[str, Any] = {
        "semana": semana,
        "ponderados": round(actual["ponderados"]),
        "cerradas": actual["entregas"]["cerradas"],
        "a_la_primera": actual["entregas"]["primera"],
        "norte": None if actual["norte"] is None else round(actual["norte"]),
        "csv": str(salida / f"{semana}.csv"),
        "html": str(salida / f"{semana}.html"),
    }
    if verificar_con_coste:
        resumen["verificacion"] = verificar(actual, indice, t0, indice.raiz, clave_coste)
    return resumen


def linea_base(
    f: Fuente,
    desde: str,
    hasta: str,
    salida: Path,
    *,
    proyectos: Path | None = None,
) -> dict[str, Any]:
    """Congela el periodo `[desde, hasta)` (AAAA-MM-DD, UTC) en el CSV `salida`."""
    ahora = datetime.now(UTC)
    t0, t1 = (
        datetime.combine(date.fromisoformat(d), datetime.min.time(), UTC) for d in (desde, hasta)
    )
    indice = Indice(proyectos or PROYECTOS_CLAUDE)
    indice.refrescar(t0)
    etiqueta = f"base {desde}→{hasta}"
    p = calcular(f, indice, etiqueta, t0, t1, ahora, con_cuota=False)
    _escribir_csv(salida, cs.CABECERA_CSV, cs.filas_csv(p))
    return {
        "base": etiqueta,
        "ponderados": round(p["ponderados"]),
        "norte": p["norte"],
        "cerradas": p["entregas"],
    }


# --- lo que sirve la web ----------------------------------------------------------------------


def listado(raiz: Path) -> dict[str, Any]:
    """Las semanas con informe, la más reciente primero."""
    semanas = sorted(
        (p.stem for p in raiz.glob("*-W??.html") if SEMANA.fullmatch(p.stem)), reverse=True
    )
    return {"semanas": semanas, "ultima": semanas[0] if semanas else None}


def pagina(semana: str, raiz: Path) -> str | None:
    """El HTML de la semana (`""` = la última), o `None` si no existe o no es una semana. La
    semana pasa por una expresión regular: nunca llega una ruta del cliente al disco."""
    if semana and not SEMANA.fullmatch(semana):
        return None
    ruta = raiz / (f"{semana}.html" if semana else "ultimo.html")
    try:
        return ruta.read_text(encoding="utf-8") if ruta.is_file() else None
    except OSError:
        return None
