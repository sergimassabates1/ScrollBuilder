"""Análisis del consumo: ponderados por componente, modelo, tipo, proyecto y tarea."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import consumo as cs
from bandeja import pesos
from bandeja.coste import measure
from bandeja.transcripts import Indice, Msg

T0 = datetime(2026, 12, 14, tzinfo=UTC)  # 2026-W51
T1 = T0 + timedelta(days=7)
_ids = iter(range(10**6))


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def _msg(
    t: datetime,
    modelo: str = "claude-sonnet-5-5",
    tokens: tuple[int, int, int, int] = (10, 100, 1000, 200),
    sub: bool = False,
) -> Msg:
    return Msg(t.timestamp(), modelo, tokens, sub)


def _run(rid: str, sid: str, ini: datetime, fin: datetime, **extra: Any) -> dict[str, Any]:
    return {
        "session": sid,
        "startedAt": _iso(ini),
        "endedAt": _iso(fin),
        "status": "done",
        "seconds": (fin - ini).total_seconds(),
        **extra,
    }


def _transcript_row(ts: datetime, modelo: str, out: int, cr: int) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "timestamp": _iso(ts),
            "message": {
                "id": f"m{next(_ids)}",
                "model": modelo,
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": out,
                    "cache_read_input_tokens": cr,
                    "cache_creation_input_tokens": 50,
                },
            },
        }
    )


def _actividad(display: str, prompt: str, tipo: str) -> str:
    """Quién pidió cada ejecución lo decide quien llama: aquí, el propio texto."""
    return display or "A mano"


def _cierre(task: dict[str, Any]) -> datetime | None:
    hechas = [e["at"] for e in task.get("timeline") or [] if e["status"] == "done"]
    return datetime.fromisoformat(hechas[-1].replace("Z", "+00:00")) if hechas else None


def test_semana_iso_en_utc() -> None:
    ini, fin = cs.parsear_semana("2026-W51")
    assert ini == T0 and fin == T1
    assert cs.nombre_semana(ini) == "2026-W51"
    assert cs.semana_anterior("2026-W51") == "2026-W50"
    assert cs.semana_anterior("2027-W01") == "2026-W53"
    with pytest.raises(ValueError):
        cs.parsear_semana("2026-51")


def test_componentes_suman_lo_mismo_que_ponderar() -> None:
    tokens = (10, 500, 100_000, 2_000)
    for modelo in (
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
        "claude-fable-5-2",
        "otro",
    ):
        c = cs.componentes(modelo, tokens)
        esperado = pesos.ponderar(
            modelo, input=10, output=500, cache_read=100_000, cache_write=2_000
        )
        assert sum(c.values()) == pytest.approx(esperado)
    assert cs.componentes("claude-sonnet-5-5", tokens)["cacheRead"] == pytest.approx(5_000)


def test_la_tarea_de_una_ejecucion() -> None:
    """Si falla, el gasto de una revisión se cuenta en otra tarea o en ninguna."""
    assert cs.tarea_de("Revisión · BB-194", "", None) == "BB-194"
    assert cs.tarea_de("", "", {"task": "CC-9"}) == "CC-9"
    assert cs.tarea_de("", "Contexto de la tarea AA-12 (algo)", None) == "AA-12"
    assert cs.tarea_de("Ronda de triaje", "/triaje-tablero x", None) is None


def _entradas() -> tuple[
    dict[str, dict[str, Msg]], list[cs.Ejecucion], dict[str, Any], dict[str, Any]
]:
    a = T0 + timedelta(hours=1)
    runs: dict[str, dict[str, Any]] = {
        "r1": _run(
            "r1",
            "s1",
            a,
            a + timedelta(minutes=10),
            tipo="codigo",
            modelo="sonnet",
            display="Lanzada por el orquestador · AA-1 cara",
        ),
        "r2": _run(
            "r2",
            "s1",
            a + timedelta(hours=1),
            a + timedelta(hours=1, minutes=5),
            tipo="supervision",
            modelo="opus",
            display="Revisión · AA-1",
        ),
        "r3": _run(
            "r3",
            "s2",
            a,
            a + timedelta(minutes=3),
            display="Ronda de triaje",
            prompt="/triaje-tablero proy-a",
        ),
    }
    sesiones: dict[str, dict[str, Any]] = {
        "s1": {"scope": "proy-a", "task": "AA-1", "tipo": "codigo"},
        "s2": {"scope": "proy-a", "auto": True},
    }
    tareas = {"AA-1": {"scope": "proy-a", "title": "Cara", "status": "done"}}
    msgs = {
        "s1": {
            "a": _msg(a + timedelta(minutes=2)),
            "b": _msg(a + timedelta(hours=1, minutes=1), "claude-opus-5-5"),
            "c": _msg(a + timedelta(hours=5)),  # fuera de toda ejecución
            "d": _msg(a + timedelta(minutes=3), sub=True),  # subagente dentro de r1
        },
        "s2": {"e": _msg(a + timedelta(minutes=1), "claude-haiku-5-5")},
        "pc": {"f": _msg(a + timedelta(minutes=1))},  # chat del PC: ni store ni runs
        "viejo": {"g": _msg(T0 - timedelta(hours=1))},  # antes de la semana: no cuenta
    }
    ej = cs.ejecuciones(((k, v) for k, v in runs.items()), sesiones, _actividad)
    return msgs, ej, sesiones, tareas


def test_filas_clasifican_cada_mensaje() -> None:
    msgs, ej, ses, tareas = _entradas()
    fs = cs.filas(msgs, ej, ses, tareas, lambda sid: "", T0.timestamp(), T1.timestamp())
    assert len(fs) == 6  # el de la semana anterior queda fuera
    por = {(f.sesion, round(f.ts - T0.timestamp())): f for f in fs}
    a = por[("s1", 3600 + 120)]
    assert (a.tipo, a.actividad, a.tarea, a.ejecucion, a.proyecto) == (
        "codigo",
        "Lanzada por el orquestador · AA-1 cara",
        "AA-1",
        "r1",
        "proy-a",
    )
    b = por[("s1", 7200 + 60)]
    assert (b.modelo, b.actividad, b.tipo) == ("Opus", "Revisión · AA-1", "supervision")
    c = por[("s1", 3600 + 5 * 3600)]
    assert c.ejecucion is None and c.actividad == "Entre ejecuciones" and c.tarea == "AA-1"
    assert any(f.sub for f in fs)
    pc = por[("pc", 3660)]
    assert pc.actividad == "Chat del PC fuera de la bandeja" and pc.tarea is None
    tri = por[("s2", 3660)]
    assert tri.actividad == "Ronda de triaje" and tri.tarea is None and tri.tipo == cs.SIN_TIPO


def test_cada_dimension_suma_el_total() -> None:
    msgs, ej, ses, tareas = _entradas()
    p = cs.calcular_periodo(
        "2026-W51",
        T0.timestamp(),
        T1.timestamp(),
        mensajes=msgs,
        runs=ej,
        runs_dump=[],
        sesiones=ses,
        tareas=tareas,
        proyecto_carpeta=lambda sid: "",
        cierre=_cierre,
        cuota_u=0.5,
    )
    for clave in ("componentes", "modelos", "tipos", "actividades", "proyectos"):
        assert sum(x["ponderados"] for x in p[clave]) == pytest.approx(p["ponderados"]), clave
    assert sum(x["ponderados"] for x in p["cruce"]) == pytest.approx(p["ponderados"])
    assert p["aparte"]["sin_tarea"]["ponderados"] > 0
    assert p["aparte"]["fuera_de_ejecucion"]["ponderados"] > 0
    assert p["aparte"]["sin_tipo"]["ejecuciones"] == 1  # la ronda de triaje sin tipo ni modelo
    assert p["segundos"] == pytest.approx(600 + 300 + 180)
    # La cuota se reparte en proporción: el total entero es la cuota entera.
    assert cs.pct_cuota(p["ponderados"], p) == pytest.approx(50.0)
    assert cs.pct_cuota(p["ponderados"] / 4, p) == pytest.approx(12.5)
    assert cs.pct_cuota(1.0, {**p, "cuota_u": None}) is None
    filas = cs.filas_csv(p)
    assert all(len(f) == len(cs.CABECERA_CSV) for f in filas)
    assert {f[1] for f in filas} >= {
        "total",
        "componente",
        "modelo",
        "tipo",
        "actividad",
        "proyecto",
        "top10",
        "aparte",
        "entregas",
    }
    assert len(cs.fila_tendencia(p)) == len(cs.CABECERA_TENDENCIA)


def _tarea(estado: str, arranques: int, cierre: datetime, **extra: Any) -> dict[str, Any]:
    tl: list[dict[str, Any]] = [{"at": _iso(cierre - timedelta(hours=9)), "status": "frontier"}]
    for i in range(arranques):
        tl.append({"at": _iso(cierre - timedelta(hours=8 - i)), "status": "running"})
    tl.append({"at": _iso(cierre), "status": estado})
    return {"scope": "proy-a", "status": estado, "timeline": tl, **extra}


def test_entregas_a_la_primera() -> None:
    dentro = T0 + timedelta(days=2)
    tareas = {
        "A-1": _tarea("done", 1, dentro),
        "A-2": _tarea("done", 2, dentro),  # arrancó dos veces: no es a la primera
        "A-3": _tarea("done", 1, dentro, deliverableLog=[{"at": "x"}]),  # reabierta
        "A-4": _tarea("done", 1, T0 - timedelta(days=1)),  # semana anterior
        "A-5": _tarea("frontier", 1, dentro),  # no cerrada
        "A-6": _tarea(
            "done",
            1,
            dentro,
            cost={
                "naturaleza": "medido",
                "byModel": {
                    "claude-sonnet-5-5": {
                        "input": 0,
                        "output": 1000,
                        "cacheRead": 0,
                        "cacheWrite": 0,
                    }
                },
            },
        ),
    }
    e = cs.entregas(tareas, T0.timestamp(), T1.timestamp(), _cierre)
    assert e["cerradas"] == 4 and e["primera"] == 2 and e["devueltas"] == 2
    assert e["acierto_pct"] == 50.0
    assert e["ids_primera"] == ["A-1", "A-6"]
    assert e["coste_directo_mediana"] == 1000 and e["coste_directo_n"] == 1
    vacio = cs.entregas({}, T0.timestamp(), T1.timestamp(), _cierre)
    assert vacio["acierto_pct"] is None and vacio["coste_directo_mediana"] is None


def test_norte_es_el_consumo_entre_las_primeras() -> None:
    msgs, ej, ses, tareas = _entradas()
    tareas["AA-1"] = _tarea("done", 1, T0 + timedelta(days=1), scope="proy-a")
    p = cs.calcular_periodo(
        "2026-W51",
        T0.timestamp(),
        T1.timestamp(),
        mensajes=msgs,
        runs=ej,
        runs_dump=[],
        sesiones=ses,
        tareas=tareas,
        proyecto_carpeta=lambda sid: "",
        cierre=_cierre,
    )
    assert p["entregas"]["primera"] == 1
    assert p["norte"] == pytest.approx(p["ponderados"])
    sin = cs.calcular_periodo(
        "x",
        T0.timestamp(),
        T1.timestamp(),
        mensajes=msgs,
        runs=ej,
        runs_dump=[],
        sesiones=ses,
        tareas={},
        proyecto_carpeta=lambda sid: "",
        cierre=_cierre,
    )
    assert sin["norte"] is None


def test_sumar_ejecuciones_infla_en_sesiones_reanudadas() -> None:
    # Dos ejecuciones de la misma sesión: la segunda guarda el total acumulado (no el suyo).
    r1 = {"startedAt": _iso(T0), "tokens": {"claude-sonnet-5-5": {"output": 1000}}}
    r2 = {
        "startedAt": _iso(T0 + timedelta(hours=1)),
        "tokens": {"claude-sonnet-5-5": {"output": 1500}},
    }
    fuera = {
        "startedAt": _iso(T0 - timedelta(days=1)),
        "tokens": {"claude-sonnet-5-5": {"output": 9}},
    }
    assert (
        cs.sumar_runs([r1, r2, fuera, {"startedAt": _iso(T0)}], T0.timestamp(), T1.timestamp())
        == 2500
    )


def test_cuadra_con_coste_sesion_a_sesion(tmp_path: Path) -> None:
    raiz = tmp_path / "proyectos"
    carpeta = raiz / "-p"
    carpeta.mkdir(parents=True)
    a = T0 + timedelta(hours=2)
    filas = [
        _transcript_row(
            a + timedelta(minutes=i),
            "claude-opus-5-5" if i % 2 else "claude-sonnet-5-5",
            100 + i,
            5000 * i,
        )
        for i in range(6)
    ]
    (carpeta / "s1.jsonl").write_text("\n".join(filas) + "\n")
    sub = carpeta / "s1" / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-1.jsonl").write_text(
        _transcript_row(a + timedelta(minutes=1), "claude-haiku-5-5", 7, 100) + "\n"
    )
    ind = Indice(raiz)
    ind.refrescar(T0 - timedelta(days=1))
    p = cs.calcular_periodo(
        "2026-W51",
        T0.timestamp(),
        T1.timestamp(),
        mensajes=ind.sesiones(),
        runs=[],
        runs_dump=[],
        sesiones={},
        tareas={},
        proyecto_carpeta=lambda sid: "",
        cierre=_cierre,
    )
    medido = measure("s1", T0, T1 - timedelta(microseconds=1), raiz)
    assert p["tokens"] == sum(medido["total"].values())
    assert p["ponderados"] == pytest.approx(pesos.ponderados_por_modelo(medido["byModel"]))
