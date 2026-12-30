"""La página HTML del informe de consumo (`bandeja consumo informe`).

Autocontenida (un solo fichero, sin red) y con el estilo de la web (`DESIGN.md`): fondo `--bg`,
tarjetas de 1 px con radio 12, un solo acento, fuente monoespaciada para las cifras y los colores de
serie `--viz-1..3`. Todo texto dinámico pasa por `html.escape`.

El glosario, los límites, las palancas («qué recortar») y la nota de la línea base los puede poner
quien llama (`Textos`): dependen de cómo lanza cada uno el trabajo.
"""

from __future__ import annotations

import html
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bandeja import consumo as cs
from bandeja import hoja, i18n
from bandeja.reparto import nombre_tipo

CSS = """
:root{--bg:#f7f7f9;--panel:#fff;--line:#e4e5ea;--hover:#f0f0f4;--text:#1c1d21;--muted:#6c7079;--faint:#9a9ea7;
--accent:#5e6ad2;--ok:#1baf7a;--urgent:#eb6834;--v1:#2a78d6;--v2:#eb6834;--v3:#1baf7a;--v4:#8d929b}
@media (prefers-color-scheme:dark){:root{--bg:#0f1012;--panel:#16171a;--line:#25272c;--hover:#1d1f23;--text:#e7e8eb;
--muted:#8d929b;--faint:#5f636b;--accent:#7c86ea;--v1:#3987e5;--v2:#d95926;--v3:#199e70}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 Inter,system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:960px;margin:0 auto;padding:20px 16px 64px}
h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:28px 0 8px}h3{font-size:13px;margin:0 0 6px}
.mono,td.n,.k{font-family:"JetBrains Mono",ui-monospace,Menlo,monospace}
.sub{color:var(--muted);font-size:12.5px;margin:0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:8px 0}
.concl{font-size:16px;font-weight:600;line-height:1.4;border-left:3px solid var(--accent)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px;margin:8px 0}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.kpi .k{font-size:26px;font-weight:600;display:block}.kpi .l{color:var(--muted);font-size:12px}
table{width:100%;border-collapse:collapse;font-size:13px}th{color:var(--muted);font-weight:500;text-align:left;
font-size:12px;padding:6px 8px;border-bottom:1px solid var(--line)}td{padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
td.n,th.n{text-align:right;white-space:nowrap}tr:last-child td{border-bottom:0}
.bar{height:8px;border-radius:4px;background:var(--hover);min-width:60px}.bar i{display:block;height:100%;border-radius:4px;background:var(--accent)}
.tag{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:0 8px;font-size:11.5px;color:var(--muted)}
.up{color:var(--urgent)}.down{color:var(--ok)}.warn{background:var(--hover);border-radius:8px;padding:8px 10px;color:var(--muted);font-size:12.5px}
dl{margin:0}dt{font-weight:600;margin-top:8px}dd{margin:2px 0 0;color:var(--muted)}
ul{margin:4px 0;padding-left:20px}li{margin:3px 0}
svg text{fill:var(--muted);font-size:11px;font-family:Inter,system-ui,sans-serif}svg .t{fill:var(--text)}
.leg{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-top:6px}.leg b{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px}
"""


def _t(texto: str, *huecos: object) -> str:
    """`texto` en el idioma de la app, con sus `{0}` rellenos."""
    s = i18n.t(texto)
    return s.format(*huecos) if huecos else s


def e(v: Any) -> str:
    return html.escape(str(v), quote=True)


def num(v: float | None, dec: int = 0) -> str:
    if v is None:
        return "—"
    s = f"{v:,.{dec}f}"
    if i18n.idioma() == "en":
        return s
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def mill(v: float | None, dec: int = 0) -> str:
    return "—" if v is None else f"{num(v / 1e6, dec)} M"


def pct(v: float | None, dec: int = 1) -> str:
    return "—" if v is None else f"{num(v, dec)} %"


def variacion(antes: float | None, despues: float | None, menor_es_mejor: bool = True) -> str:
    if not antes or despues is None:
        return "—"
    d = (despues - antes) / antes * 100
    clase = "down" if (d < 0) == menor_es_mejor else "up"
    signo = "+" if d > 0 else ""
    return f'<span class="{clase}">{signo}{num(d, 0)} %</span>'


def base_a_dict(filas: list[dict[str, str]]) -> dict[str, Any] | None:
    """Lo que la tabla «antes → después» necesita del CSV de la línea base."""
    if not filas:
        return None
    d: dict[str, Any] = {"etiqueta": filas[0]["periodo"], "pct": {}}
    for r in filas:
        try:
            v = float(r["ponderados"])
        except ValueError:
            continue
        if r["dimension"] == "total":
            d["ponderados"] = v
        elif r["dimension"] == "entregas":
            d[r["clave"]] = v
        elif r["dimension"] in {"componente", "modelo", "tipo"}:
            d["pct"][f"{r['dimension']}:{r['clave']}"] = float(r["pct_del_total"] or 0)
    try:
        a, b = d["etiqueta"].replace("base ", "").split("→")
        d["dias"] = (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days
    except (ValueError, KeyError):
        d["dias"] = None
    return d


# Los nombres que pone el propio informe (no un título ni un proyecto de la persona).
_DE_RELLENO = frozenset(
    {
        cs.SIN_TIPO,
        cs.SIN_PROYECTO,
        cs.SIN_TAREA,
        cs.NO_EJECUCION,
        cs.CHAT_FUERA,
        cs.ENTRE_EJECUCIONES,
        "Otros",
    }
)


def _nombre(texto: str) -> str:
    """El nombre de un grupo: los de relleno, en el idioma de la app; los demás, tal cual."""
    return i18n.t(texto) if texto in _DE_RELLENO else texto


def _barras(items: list[dict[str, Any]], maximo: int = 8, nombre: str = "nombre") -> str:
    filas = []
    for x in items[:maximo]:
        filas.append(
            f'<tr><td>{e(_nombre(x[nombre]))}</td><td class="n">{mill(x["ponderados"], 1)}</td>'
            f'<td class="n">{pct(x["pct"])}</td>'
            f'<td style="width:28%"><div class="bar"><i style="width:{min(max(x["pct"], 0), 100):.1f}%"></i></div></td></tr>'
        )
    resto = items[maximo:]
    if resto:
        p = sum(x["ponderados"] for x in resto)
        q = sum(x["pct"] for x in resto)
        filas.append(
            f'<tr><td class="sub">{e(_t("Otras ({0})", len(resto)))}</td><td class="n">{mill(p, 1)}</td>'
            f'<td class="n">{pct(q)}</td><td></td></tr>'
        )
    return (
        f"<table><tr><th></th><th class='n'>{_t('Ponderados')}</th>"
        f"<th class='n'>{_t('% del total')}</th><th></th></tr>" + "".join(filas) + "</table>"
    )


def _grafico(periodos: list[dict[str, Any]], previas: list[dict[str, str]]) -> str:
    """Columnas apiladas por semana (modelo) y, encima, el consumo por entrega (la métrica norte)."""
    modelos = ["Sonnet", "Opus", "Fable", "Haiku"]
    colores = {
        "Sonnet": "var(--v1)",
        "Opus": "var(--v2)",
        "Fable": "var(--v3)",
        "Haiku": "var(--v4)",
        "Otros": "var(--faint)",
    }
    cols = []
    for p in periodos:
        if p["mensajes"] == 0:
            continue
        por = {m["clave"]: m["ponderados"] for m in p["modelos"]}
        cols.append((p["etiqueta"], por, p["ponderados"], p["norte"], p.get("en_curso", False)))
    if not cols:
        return f'<p class="warn">{_t("Sin transcripts de ninguna semana: no hay gráfico.")}</p>'
    mx = max(c[2] for c in cols) or 1
    w, h, pad = 640, 220, 34
    ancho = (w - 2 * pad) / len(cols)
    out = [
        f'<svg viewBox="0 0 {w} {h + 40}" role="img" '
        f'aria-label="{_t("Tokens ponderados por semana y modelo")}" width="100%">'
    ]
    for i, (et, por, tot, norte, curso) in enumerate(cols):
        x = pad + i * ancho + ancho * 0.18
        bw = ancho * 0.64
        y = h
        for m in [*modelos, "Otros"]:
            v = por.get(m, 0.0)
            if v <= 0:
                continue
            alto = v / mx * (h - 30)
            y -= alto
            out.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{alto:.1f}" rx="2" fill="{colores[m]}"><title>{e(_nombre(m))}: {mill(v, 0)}</title></rect>'
            )
        out.append(
            f'<text class="t" x="{x + bw / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle">{mill(tot, 0)}</text>'
        )
        out.append(
            f'<text x="{x + bw / 2:.1f}" y="{h + 14}" text-anchor="middle">{e(et[5:])}{_t(" · en curso") if curso else ""}</text>'
        )
        out.append(
            f'<text x="{x + bw / 2:.1f}" y="{h + 28}" text-anchor="middle">{_t("por entrega {0}", mill(norte, 1)) if norte else _t("sin entregas")}</text>'
        )
    out.append(f'<line x1="{pad}" x2="{w - pad}" y1="{h}" y2="{h}" stroke="var(--line)"/>')
    out.append("</svg>")
    leg = "".join(f'<span><b style="background:{colores[m]}"></b>{m}</span>' for m in modelos)
    return "".join(out) + f'<div class="leg">{leg}</div>'


def _tabla_antes_despues(
    actual: dict[str, Any], periodos: list[dict[str, Any]], base: dict[str, Any] | None
) -> str:
    previa = periodos[-2] if len(periodos) >= 2 and periodos[-2]["mensajes"] else None
    comp = {c["clave"]: c["pct"] for c in actual["componentes"]}
    tip = {t["clave"]: t["pct"] for t in actual["tipos"]}
    mod = {m["clave"]: m["pct"] for m in actual["modelos"]}

    def celda_b(clave: str) -> float | None:
        return None if base is None else base["pct"].get(clave)

    dias_a = max(actual["dias_con_datos"], 1e-9)
    dias_b = (base or {}).get("dias")
    filas: list[tuple[str, str, str, str, str]] = []

    def fila(
        nombre: str,
        b: float | None,
        pr: float | None,
        a: float | None,
        fmt: Any,
        mejor_menor: bool = True,
    ) -> None:
        filas.append((nombre, fmt(b), fmt(pr), fmt(a), variacion(b, a, mejor_menor)))

    ent = actual["entregas"]
    fila(
        _t("Tokens ponderados por tarea cerrada y aprobada a la primera (la métrica norte)"),
        (base or {}).get("norte"),
        previa["norte"] if previa else None,
        actual["norte"],
        lambda v: mill(v, 1),
    )
    fila(
        _t("Tokens ponderados por día"),
        None if base is None or not dias_b else base.get("ponderados", 0) / dias_b,
        previa["ponderados"] / 7 if previa else None,
        actual["ponderados"] / dias_a,
        lambda v: mill(v, 0),
    )
    fila(
        _t("Segundos de ejecución por tarea cerrada a la primera"),
        None
        if base is None or not base.get("cerradas_a_la_primera")
        else base.get("segundos_de_ejecucion", 0) / base["cerradas_a_la_primera"],
        previa["segundos_por_entrega"] if previa else None,
        actual["segundos_por_entrega"],
        lambda v: "—" if v is None else f"{num(v / 3600, 1)} h",
    )
    fila(
        _t("Acierto: % de tareas cerradas a la primera"),
        None
        if base is None or not base.get("tareas_cerradas")
        else base.get("cerradas_a_la_primera", 0) / base["tareas_cerradas"] * 100,
        previa["entregas"]["acierto_pct"] if previa else None,
        ent["acierto_pct"],
        lambda v: pct(v),
        mejor_menor=False,
    )
    fila(
        _t("Parte de la cuota que se va en caché leída"),
        celda_b("componente:cacheRead"),
        None
        if not previa
        else next((c["pct"] for c in previa["componentes"] if c["clave"] == "cacheRead"), None),
        comp.get("cacheRead"),
        pct,
    )
    fila(
        _t("Parte de la cuota que se va en Opus"),
        celda_b("modelo:Opus"),
        None
        if not previa
        else next((m["pct"] for m in previa["modelos"] if m["clave"] == "Opus"), None),
        mod.get("Opus"),
        pct,
    )
    fila(
        _t("Parte que se va en conversaciones"),
        celda_b("tipo:conversacion"),
        None
        if not previa
        else next((t["pct"] for t in previa["tipos"] if t["clave"] == "conversacion"), None),
        tip.get("conversacion"),
        pct,
    )
    etiqueta_base = (base or {}).get("etiqueta") or _t("sin línea base")
    en_curso = _t(" (en curso)") if actual.get("en_curso") else ""
    cab = (
        f'<tr><th>{_t("Medida")}</th><th class="n">{_t("Línea base")}<br>'
        f'<span class="sub">{e(etiqueta_base)}</span></th>'
        f'<th class="n">{_t("Semana anterior")}</th><th class="n">{_t("Esta semana")}<br>'
        f'<span class="sub">{e(actual["etiqueta"])}{en_curso}</span></th>'
        f'<th class="n">{_t("Cambio vs base")}</th></tr>'
    )
    cuerpo = "".join(
        f'<tr><td>{e(n)}</td><td class="n">{b}</td><td class="n">{p}</td><td class="n">{a}</td><td class="n">{v}</td></tr>'
        for n, b, p, a, v in filas
    )
    return f"<table>{cab}{cuerpo}</table>"


def frase(actual: dict[str, Any]) -> str:
    comp = {c["clave"]: c["pct"] for c in actual["componentes"]}
    cuota = (
        _t(" (≈ {0} % de la cuota semanal)", num(actual["cuota_u"] * 100, 0))
        if actual.get("cuota_u") is not None
        else ""
    )
    ent = actual["entregas"]
    prim = (
        _t(
            "; cada una de las {0} tareas cerradas a la primera costó de media {1}",
            ent["primera"],
            mill(actual["norte"], 1),
        )
        if actual["norte"]
        else _t("; no hay tareas cerradas a la primera para repartir el gasto")
    )
    top = actual["actividades"][0] if actual["actividades"] else None
    donde = (
        _t(" y lo que más pesa es «{0}» ({1})", top["nombre"], pct(top["pct"], 0)) if top else ""
    )
    return _t(
        "En {0} se han consumido {1} de tokens ponderados{2}: el {3} es contexto que se relee o se "
        "guarda, no texto nuevo{4}{5}.",
        actual["etiqueta"],
        mill(actual["ponderados"], 0),
        cuota,
        pct(comp.get("cacheRead", 0) + comp.get("cacheWrite", 0), 0),
        donde,
        prim,
    )


GLOSARIO = (
    ("Token", "La unidad en la que Claude lee y escribe: más o menos tres cuartos de una palabra."),
    (
        "Token ponderado",
        "Un token multiplicado por lo que pesa su modelo en el límite de uso (Opus 2, Sonnet 1, "
        "Haiku 0,35, Fable 4; la caché leída, 0,05). Anthropic no publica esos pesos: son una "
        "estimación.",
    ),
    (
        "Caché leída / escritura de caché",
        "Claude Code guarda lo ya dicho en la conversación para no recalcularlo (escritura) y lo "
        "vuelve a leer en cada turno (lectura). Es la mayor parte del consumo: cuanto más larga la "
        "conversación y más turnos, más pesa.",
    ),
    ("Salida", "Lo que el modelo escribe de nuevo. Es una parte pequeña del consumo."),
    (
        "Ejecución",
        "Cada vez que la web lanza a Claude con un texto (un turno de una tarea, una revisión…). "
        "Una sesión puede tener varias.",
    ),
    (
        "Tipo de trabajo",
        "La etiqueta con la que se clasifica una ejecución: conversación, código, revisión, "
        "investigación…",
    ),
    (
        "Tarea cerrada a la primera",
        "Tarea terminada (`done`) que arrancó una sola vez y no se reabrió. Es una aproximación a "
        "«aprobada a la primera»: el tablero no guarda si la revisión la devolvió.",
    ),
    (
        "Métrica norte",
        "El número que conviene bajar: tokens ponderados gastados por cada tarea cerrada a la "
        "primera.",
    ),
)

LIMITES = (
    "Los pesos por modelo son una estimación: si el límite real pesa distinto a Opus, Fable o la "
    "caché, cambian las partes.",
    "«A la primera» es una aproximación (un solo arranque y sin reapertura): no distingue por qué "
    "se repitió una tarea ni si la devolvió la revisión.",
    "El consumo por entrega reparte todo el gasto de la ventana entre las tareas cerradas en ella: "
    "incluye conversaciones que no pertenecen a ninguna tarea concreta.",
    "Los transcripts de Claude Code se conservan unos 30 días: de las semanas más antiguas solo "
    "queda la fila publicada en `tendencia.csv`.",
)


@dataclass(frozen=True)
class Textos:
    """Lo que depende de cómo trabaja cada uno. Sin pasar nada, textos genéricos y sin palancas.

    `palancas(periodo)` devuelve filas `{nombre, supuesto, ahorro, pct_total, pct_cuota}`; sin
    ella no sale «Qué recortar». `metodo` es HTML de confianza."""

    glosario: tuple[tuple[str, str], ...] | None = None
    limites: tuple[str, ...] | None = None
    palancas: Callable[[dict[str, Any]], list[dict[str, Any]]] | None = None
    nota_base: str = ""
    metodo: str = ""


def renderizar(
    actual: dict[str, Any],
    periodos: list[dict[str, Any]],
    previas: list[dict[str, str]],
    base_filas: list[dict[str, str]],
    textos: Textos | None = None,
) -> str:
    tx = textos or Textos()
    base = base_a_dict(base_filas)
    ent = actual["entregas"]
    a = actual["aparte"]
    pal = tx.palancas(actual) if tx.palancas else []
    cuota = actual.get("cuota_u")
    kpis = [
        (
            mill(actual["ponderados"], 0),
            _t("tokens ponderados gastados")
            + (_t(" (semana en curso)") if actual.get("en_curso") else ""),
        ),
        (pct(None if cuota is None else cuota * 100, 0), _t("de la cuota semanal usada")),
        (num(ent["cerradas"]), _t("tareas cerradas · {0} a la primera", num(ent["primera"]))),
        (mill(actual["norte"], 1), _t("por tarea cerrada a la primera (norte)")),
    ]
    kp = "".join(
        f'<div class="kpi"><span class="k">{e(k)}</span><span class="l">{e(etiqueta)}</span></div>'
        for k, etiqueta in kpis
    )
    titulo = e(_t("Consumo de la suscripción · {0}", actual["etiqueta"]))
    curso = (
        _t(" · semana en curso: {0} de 7 días", num(actual["dias_con_datos"], 1))
        if actual.get("en_curso")
        else ""
    )
    periodo = _t(
        "Del {0} al {1} (UTC){2}. Generado el {3}.",
        actual["t0"][:10],
        actual["t1"][:10],
        curso,
        datetime.now().strftime("%Y-%m-%d %H:%M"),
    )
    nota = f"<p class='sub'>{e(_t(tx.nota_base))}</p>" if tx.nota_base else ""
    tipos = [dict(t, nombre=_nombre_tipo(t["clave"])) for t in actual["tipos"]]
    partes = [
        f"<!doctype html><html lang='{i18n.idioma()}'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{titulo}</title><style>{CSS}</style></head><body><main>",
        f"<h1>{titulo}</h1>",
        f"<p class='sub'>{e(periodo)}</p>",
        f"<div class='card concl'>{e(frase(actual))}</div>",
        f"<div class='kpis'>{kp}</div>",
        f"<h2>{_t('Antes → después')}</h2><div class='card'>"
        + _tabla_antes_despues(actual, periodos, base)
        + nota
        + "</div>",
        f"<h2>{_t('Semana a semana')}</h2><div class='card'>"
        + _grafico(periodos, previas)
        + "</div>",
        f"<h2>{_t('Dónde se va')}</h2>",
        f"<div class='card'><h3>{_t('Por componente (de qué está hecho el consumo)')}</h3>"
        + _barras(actual["componentes"])
        + "</div>",
        f"<div class='card'><h3>{_t('Por modelo')}</h3>" + _barras(actual["modelos"]) + "</div>",
        f"<div class='card'><h3>{_t('Por tipo de trabajo')}</h3>" + _barras(tipos) + "</div>",
        f"<div class='card'><h3>{_t('Por actividad (quién lo pidió)')}</h3>"
        + _barras(actual["actividades"])
        + "</div>",
        f"<div class='card'><h3>{_t('Por proyecto')}</h3>"
        + _barras(actual["proyectos"])
        + "</div>",
        f"<h2>{_t('Las 10 cosas que más pesan')}</h2><div class='card'>"
        + _top(actual["top"])
        + "</div>",
        _aparte(actual, a),
        _palancas(pal),
        f"<h2>{_t('Límites: qué NO se puede concluir')}</h2><div class='card'><ul>"
        + "".join(f"<li>{e(_t(x))}</li>" for x in (LIMITES if tx.limites is None else tx.limites))
        + "</ul></div>",
        f"<h2>{_t('Qué significa cada concepto')}</h2><div class='card'><dl>"
        + "".join(
            f"<dt>{e(_t(t))}</dt><dd>{e(_t(d))}</dd>"
            for t, d in (GLOSARIO if tx.glosario is None else tx.glosario)
        )
        + "</dl></div>",
        "<p class='sub'>"
        + _t(
            "Cifras: {0} y {1}.",
            f"<span class='mono'>{e(actual['etiqueta'])}.csv</span>",
            "<span class='mono'>tendencia.csv</span>",
        )
        + " "
        + (
            tx.metodo
            or _t(
                "Método: transcripts de Claude Code (los mismos que lee {0}) + el tablero.",
                "<span class='mono'>bandeja coste</span>",
            )
        )
        + "</p>",
        f"</main>{hoja.firma()}</body></html>",
    ]
    return "".join(partes)


def _aparte(actual: dict[str, Any], a: dict[str, Any]) -> str:
    def li(titulo: str, cuerpo: str) -> str:
        return f"<li><b>{e(titulo)}</b> {cuerpo}</li>"

    def parte(x: dict[str, Any]) -> str:
        return f"{mill(x['ponderados'], 0)} ({pct(x['pct'])})"

    sin_tarea = ", ".join(
        f"{e(_nombre(x['nombre']))} {pct(x['pct'], 0)}" for x in a["sin_tarea"]["por_actividad"][:4]
    )
    suma = actual["suma_de_runs"]
    inflado = num(suma["inflado_por"], 1) if suma["inflado_por"] else "—"
    return (
        f"<h2>{_t('Lo que no se puede atribuir (se muestra aparte, no se esconde)')}</h2>"
        "<div class='card'><ul>"
        + li(
            _t("Sin tarea enlazada:"),
            _t("{0}. Es lo que no pertenece a una tarea: {1}.", parte(a["sin_tarea"]), sin_tarea),
        )
        + li(
            _t("Sin tipo ni modelo (ejecuciones antiguas):"),
            _t(
                "{0}; {1} ejecuciones de esta ventana.",
                parte(a["sin_tipo"]),
                num(a["sin_tipo"]["ejecuciones"]),
            ),
        )
        + li(
            _t("Fuera de una ejecución"),
            _t("(chats del PC o mensajes entre ejecuciones): {0}.", parte(a["fuera_de_ejecucion"])),
        )
        + li(
            _t("Dentro de subagentes"),
            _t("(ya contado arriba): {0}.", parte(actual["subagentes"])),
        )
        + li(
            _t("Sumar las ejecuciones infla:"),
            _t(
                "sumar los `tokens` de las ejecuciones daría {0}, {1} veces lo medido en los "
                "transcripts, porque en una sesión reanudada cada ejecución guarda el total "
                "acumulado.",
                mill(suma["ponderados"], 0),
                inflado,
            ),
        )
        + "</ul></div>"
    )


def _palancas(pal: list[dict[str, Any]]) -> str:
    if not pal:
        return ""
    return (
        f"<h2>{_t('Qué recortar')}</h2><div class='card'><table><tr><th>{_t('Palanca')}</th>"
        f"<th class='n'>{_t('Ahorro estimado')}</th><th class='n'>{_t('% del consumo')}</th>"
        f"<th class='n'>{_t('% de la cuota semanal')}</th></tr>"
        + "".join(
            f"<tr><td>{e(x['nombre'])}<div class='sub'>{e(x['supuesto'])}</div></td>"
            f"<td class='n'>{mill(x['ahorro'], 0)}</td><td class='n'>{pct(x['pct_total'])}</td>"
            f"<td class='n'>{pct(x['pct_cuota'])}</td></tr>"
            for x in pal
        )
        + "</table><p class='warn'>"
        + _t(
            "Techos teóricos: calidad no medida. Las palancas no se suman entre sí sin comprobar "
            "que no se pisan."
        )
        + "</p></div>"
    )


def _nombre_tipo(clave: str) -> str:
    return i18n.t(clave) if clave == cs.SIN_TIPO else nombre_tipo(clave)


def _top(items: list[dict[str, Any]]) -> str:
    filas = "".join(
        f"<tr><td class='n'>{i}</td><td>{e(_nombre(x['nombre']))}"
        f"<div class='sub'>{e(_nombre(x['proyecto']))} · {e(_nombre(x['actividad']))}</div></td>"
        f"<td>{e(_nombre(x['modelo']))}</td><td class='n'>{mill(x['ponderados'], 1)}</td><td class='n'>{pct(x['pct'])}</td></tr>"
        for i, x in enumerate(items, 1)
    )
    return (
        f"<table><tr><th class='n'>#</th><th>{_t('Tarea o sesión')}</th><th>{_t('Modelo')}</th>"
        f"<th class='n'>{_t('Ponderados')}</th><th class='n'>%</th></tr>" + filas + "</table>"
    )
