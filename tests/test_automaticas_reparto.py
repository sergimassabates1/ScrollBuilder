"""El reparto entre proyectos de las tareas automáticas: una semana simulada con tres proyectos,
lo que se guarda, quién no puede tocarlo y la carta semanal."""

from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, Runner

from bandeja import automaticas, cli_tablero, cuotas, cuotas_carta
from bandeja.cli import main
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.store import Store

PROYECTOS = ("web", "blog", "app")


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    for nombre in PROYECTOS:
        (tmp_path / nombre).mkdir()
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path / "datos"),
            "proyectos": {p: {"repo": str(tmp_path / p), "name": p.title()} for p in PROYECTOS},
        }
    )
    store = Store(tmp_path / "t.db")
    runner = Runner(store)
    nucleo = Nucleo(store=store, cfg=cfg, runner=runner, registro=Registro(()))
    m = Mundo(store, runner, nucleo, [])
    m.renueva = "2026-12-28T12:00:00Z"
    return m


def _tareas(m: Mundo, **cuantas: int) -> None:
    for scope, n in cuantas.items():
        for i in range(n):
            m.tarea(f"{scope}-{i:02d}", scope)


def _semana(m: Mundo, vueltas: int) -> Counter[str]:
    """`vueltas` pasadas: cada una arranca lo que quepa, y eso acaba gastando lo mismo."""
    hechas: Counter[str] = Counter()
    for _ in range(vueltas):
        m.pasada()
        assert len(m.vivos()) <= automaticas.a_la_vez(m.store)
        for sid in m.vivos():
            sesion = m.store.get("sessions", sid)
            assert sesion is not None
            tid = sesion["data"]["task"]
            hechas[sesion["data"]["scope"]] += 1
            m.cambiar(tid, status="done")
        for d in m.store.list("runs"):
            if d["data"]["status"] == "running":
                tokens = {"claude-sonnet-5": {"input": 500_000, "output": 100_000}}
                fin = {"status": "done", "tokens": tokens}
                m.store.update("runs", d["id"], fin, d["version"])
    return hechas


def _elegir(m: Mundo, **pct: float) -> None:
    automaticas.guardar_reparto(m.store, m.nucleo.cfg, {"pct": pct}, m.ahora)


def test_una_semana_con_tres_proyectos_respeta_lo_elegido_y_los_limites(m: Mundo) -> None:
    _tareas(m, web=60, blog=60, app=60)
    m.encender(*PROYECTOS, a_la_vez=2)
    _elegir(m, web=60, blog=30, app=10)
    assert _semana(m, 20) == Counter(web=24, blog=12, app=4)
    m.semana = 0.7  # el límite semanal manda sobre cualquier reparto
    assert not _semana(m, 3)


def test_sin_elegir_a_partes_iguales_y_lo_que_sobra_lo_usan_los_demas(m: Mundo) -> None:
    _tareas(m, web=60, blog=60, app=2)
    m.encender(*PROYECTOS)
    assert _semana(m, 6) == Counter(web=2, blog=2, app=2)
    assert _semana(m, 8) == Counter(web=4, blog=4)  # app se quedó sin nada


def test_a_cero_no_arranca_y_el_recien_encendido_tiene_su_parte(m: Mundo) -> None:
    _tareas(m, web=30, blog=30, app=30)
    m.encender("web", "blog")
    _elegir(m, web=100, blog=0)
    assert _semana(m, 4) == Counter(web=4)
    resumen = automaticas.resumen(m.nucleo, m.ahora)
    assert {f["motivo"] for f in resumen["frenadas"]} == {"su parte del reparto es 0 %"}
    m.encender(*PROYECTOS)
    assert automaticas.partes(m.store, PROYECTOS) == pytest.approx(
        {"web": 2 / 3, "blog": 0, "app": 1 / 3}
    )
    assert _semana(m, 6)["app"] >= 3  # va por detrás: se pone al día
    m.encender("blog")  # el único encendido no se queda sin nada por un reparto anterior
    assert _semana(m, 2) == Counter(blog=2)


def test_efectivas_suman_uno_salvo_con_todo_a_cero() -> None:
    for elegido in ({}, {"a": 1.0}, {"a": 0.0, "b": 1.0}, {"z": 1.0}, {"a": "x", "b": -1}):
        for activos in (["a"], ["a", "b"], ["a", "b", "c"]):
            assert sum(cuotas.efectivas(elegido, activos).values()) == pytest.approx(1)
    assert cuotas.efectivas({"a": 1.0, "b": 0.0, "c": 0.0}, ["b", "c"]) == {"b": 0.0, "c": 0.0}


def test_apagar_el_que_tenia_el_resto_no_enciende_a_los_de_cero(m: Mundo) -> None:
    _tareas(m, web=5, blog=5, app=5)
    m.encender(*PROYECTOS)
    _elegir(m, web=100, blog=0, app=0)
    m.encender("blog", "app")
    assert not _semana(m, 3)


@pytest.mark.parametrize("roto", [None, 3])
def test_un_historial_roto_no_impide_guardar(m: Mundo, roto: Any) -> None:
    m.encender("web", "blog")
    previo = {"pct": {"web": 0.5, "blog": 0.5}}
    m.store.set("config", "reparto", {"vigente": previo, "historial": roto}, None)
    _elegir(m, web=80, blog=20)
    assert cuotas.leer(m.store)[0]["historial"] == [previo]
    doc = m.store.get("config", "reparto")
    assert doc is not None
    m.store.update("config", "reparto", {"historial": roto}, doc["version"])
    automaticas.guardar_reparto(m.store, m.nucleo.cfg, {"pct": None}, m.ahora)
    assert cuotas.vigente(m.store) == {}


def test_un_reparto_guardado_ilegible_no_para_nada(m: Mundo) -> None:
    _tareas(m, web=5, blog=5)
    m.encender("web", "blog")
    m.store.set("config", "reparto", {"vigente": "roto"}, None)
    assert _semana(m, 4) == Counter(web=2, blog=2)


def test_lo_que_no_vale_no_se_guarda(m: Mundo) -> None:
    m.encender("web", "blog")
    for mal in (
        {"pct": {"web": 50, "blog": 40}},
        {"pct": {"web": 101, "blog": -1}},
        {"pct": {"web": "50", "blog": 50}},
        {"pct": {"web": 100}},  # no son los encendidos
        {"cartaSemanal": "sí"},
        {"otro": 1},
    ):
        with pytest.raises(ValueError):
            automaticas.guardar_reparto(m.store, m.nucleo.cfg, mal, m.ahora)
    assert m.store.get("config", "reparto") is None


def test_bandeja_tablero_no_toca_el_reparto(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("BANDEJA_DB", str(m.store.path))
    orden = ["tablero", "set", "--coll", "config", "--id", "reparto", "--data", "{}"]
    assert main(orden) == cli_tablero.INVALIDO
    assert "config/reparto" in capsys.readouterr().err
    assert m.store.get("config", "reparto") is None


def test_la_carta_semanal_apagada_de_serie_y_una_vez_por_semana(m: Mundo) -> None:
    def cartas() -> list[dict[str, Any]]:
        return cuotas_carta.tarjetas(m.store, m.nucleo.cfg, None, m.ahora)

    m.encender("web", "blog")
    assert cartas() == []
    automaticas.guardar_reparto(m.store, m.nucleo.cfg, {"cartaSemanal": True}, m.ahora)
    [carta] = cartas()
    assert carta["pct"] == {"blog": 50, "web": 50} and carta["nombres"]["web"] == "Web"
    _elegir(m, web=80, blog=20)  # validar o cambiar: esta semana ya no vuelve
    assert cartas() == []
    m.runner.reloj = m.ahora.replace(year=2027, month=1, day=6)
    assert cartas()[0]["pct"] == {"blog": 20, "web": 80}
    m.encender("web")  # con uno solo no hay nada que repartir
    assert cartas() == []
