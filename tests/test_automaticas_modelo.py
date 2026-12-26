"""Qué va primero, con qué modelo y cuántas veces se sube a Opus."""

from datetime import timedelta
from pathlib import Path

import pytest
from test_automaticas import Mundo, _dar, _iso, _mundo
from test_automaticas_topes import _responder
from test_automaticas_web import _cliente

from bandeja import automaticas, modelo_tarea, runner
from bandeja.cli import main
from bandeja.extensiones import Extension


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    return _mundo(tmp_path)


def _lanzados(m: Mundo) -> list[tuple[str, str]]:
    docs = sorted(m.store.list("sessions"), key=lambda d: d["id"])
    return [(d["data"]["task"], d["data"]["model"]) for d in docs if d["data"].get("launcher")]


def _fallar(m: Mundo) -> None:
    m.pasada(11)
    m.acabar("failed", error="error_max_turns")


def test_a_igual_prioridad_va_antes_la_que_vence_antes(m: Mundo) -> None:
    m.tarea("T-1", priority=2)
    m.tarea("T-2", priority=2, due="2027-02-01")
    m.tarea("T-3", priority=2, due="2027-01-05", createdAt=_iso(m.ahora))
    m.tarea("T-4", priority=1)
    m.encender("web")
    for tid in ("T-4", "T-3", "T-2", "T-1"):
        m.pasada()
        assert _lanzados(m)[-1][0] == tid
        m.cambiar(tid, status="done", lane={"__delete__": True})
        m.acabar()


def test_el_modelo_elegido_para_la_tarea_manda_y_no_se_sube(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    modelo_tarea.fijar(m.store, "T-1", "haiku")
    modelo_tarea.fijar_veces(m.store, 5)
    _fallar(m)
    _fallar(m)
    assert _lanzados(m) == [("T-1", "haiku")] * 2
    modelo_tarea.fijar(m.store, "T-1", None)
    _fallar(m)
    assert _lanzados(m)[-1] == ("T-1", "opus")


def test_sin_pedirlo_una_tarea_que_falla_no_sube_de_modelo(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    _fallar(m)
    _fallar(m)
    assert _lanzados(m) == [("T-1", "sonnet")] * 2


def test_sube_tras_fallar_hasta_el_maximo_de_la_semana(m: Mundo) -> None:
    modelo_tarea.fijar_veces(m.store, 1)
    m.tarea("T-1", priority=1)
    m.tarea("T-2", priority=2)
    m.encender("web")
    _fallar(m)  # T-1, a la primera, con lo de siempre
    m.pasada()  # la que falló va detrás: T-2
    m.acabar("failed", error="error_max_turns")
    _fallar(m)
    _fallar(m)
    assert [x[1] for x in _lanzados(m)] == ["sonnet", "sonnet", "opus", "sonnet"]
    subidas = [d for d in m.store.list("sessions") if d["data"].get("subida")]
    assert len(subidas) == 1
    # La semana siguiente vuelve a haber una
    m.runner.reloj += timedelta(days=8)
    m.renueva = _iso(m.ahora + timedelta(days=6))
    _fallar(m)  # T-1 ya gastó la suya
    _fallar(m)
    assert sorted(_lanzados(m)[-2:]) == [("T-1", "sonnet"), ("T-2", "opus")]


def test_con_opus_sin_cuota_no_sube_ni_se_para(m: Mundo, monkeypatch: pytest.MonkeyPatch) -> None:
    modelo_tarea.fijar_veces(m.store, 3)
    m.tarea("T-1")
    m.encender("web")
    _fallar(m)
    monkeypatch.setattr(modelo_tarea.uso, "agotado", lambda s, modelo, a: modelo == "opus")
    _fallar(m)
    assert _lanzados(m) == [("T-1", "sonnet")] * 2


def test_una_tarea_reabierta_no_pasa_de_tres_veces(m: Mundo) -> None:
    """El tope de la semana no hace falta: la cuenta no se renueva sola."""
    m.tarea("T-1")
    m.encender("web")
    for _ in range(3):
        m.pasada(11)
        m.cambiar("T-1", status="done", lane={"__delete__": True})
        m.acabar()
        m.cambiar("T-1", status="frontier")
    m.pasada(60 * 24 * 8)
    assert len(_lanzados(m)) == 3 and m.datos("T-1")["status"] == "blocked-question"


def test_la_ficha_y_los_ajustes_por_la_web(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path)
    ruta = "/api/tareas/T-1/modelo"
    assert c.put(ruta, json={"modelo": "opus"}).status_code == 403
    r = c.put(ruta, json={"modelo": "opus"}, headers=csrf)
    assert r.json()["modelo"] == {"elegido": "opus", "serie": "sonnet", "sube": False}
    assert c.put(ruta, json={"modelo": "gpt"}, headers=csrf).status_code == 400
    assert c.put("/api/tareas/T-9/modelo", json={"modelo": None}, headers=csrf).status_code == 404
    r = c.put(ruta, json={"modelo": None}, headers=csrf)
    assert r.json()["modelo"]["elegido"] is None

    assert c.get("/api/automaticas").json()["subir"] == 0
    subir = "/api/automaticas/subir"
    assert c.put(subir, json={"veces": 3}, headers=csrf).json()["subir"] == 3
    assert c.put(subir, json={"veces": 2}, headers=csrf).status_code == 400


def test_con_otro_lanzador_no_se_escribe(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path, Extension(nombre="propia", lanza_tareas=True))
    assert c.put("/api/automaticas/subir", json={"veces": 3}, headers=csrf).status_code == 403
    r = c.put("/api/tareas/T-1/modelo", json={"modelo": "opus"}, headers=csrf)
    assert r.status_code == 403
    assert "modelo" not in c.get("/api/tareas/T-1/quien").json()


def test_una_tarea_solo_sube_una_vez(m: Mundo) -> None:
    modelo_tarea.fijar_veces(m.store, 5)
    m.tarea("T-1")
    m.encender("web")
    _fallar(m)
    _fallar(m)
    _fallar(m)
    m.pasada(11)  # tope de intentos: pregunta, y la persona se la vuelve a dar
    _contestar_y_dar(m, "T-1")
    _fallar(m)
    _fallar(m)
    assert [x[1] for x in _lanzados(m)] == ["sonnet", "opus", "sonnet", "sonnet", "sonnet"]


def _contestar_y_dar(m: Mundo, tid: str) -> None:
    _responder(m, tid)
    m.acabar()
    m.pasada(11)
    _dar(m, tid)


@pytest.mark.parametrize(
    "como",
    ["parada", "reinicio", "limite", "529", "reabierta", "pregunto"],
)
def test_sin_haber_fallado_no_sube(m: Mundo, como: str) -> None:
    modelo_tarea.fijar_veces(m.store, 5)
    m.tarea("T-1")
    m.encender("web")
    m.pasada(11)
    errores = {
        "reinicio": runner.REINICIO,
        "limite": "Claude usage limit reached",
        "529": "API Error: 529 Overloaded",
    }
    if como == "parada":
        m.acabar("stopped")
        m.runner.reloj += timedelta(minutes=1)
        _dar(m, "T-1", claude=False)
        _dar(m, "T-1")
    elif como in errores:
        m.acabar("failed", error=errores[como], trabajo=True)
    elif como == "reabierta":
        m.entregar("T-1")
        m.pasada()
        m.cambiar(
            "T-1",
            status="done",
            lane={"__delete__": True},
            deliverable={"verdict": "cumple", "check": {"result": "pasa"}},
        )
        m.acabar()
        m.cambiar("T-1", status="frontier")
    else:
        pregunta = {"id": "q1", "at": _iso(m.ahora), "to": "yo", "text": "¿Cuál?"}
        m.cambiar("T-1", status="blocked-question", question=pregunta, lane={"__delete__": True})
        m.acabar()
        m.cambiar("T-1", status="frontier", question={**pregunta, "answer": "la primera"})
    m.pasada(61)
    trabajos = [x for x in _lanzados(m) if x[0] == "T-1"]
    assert trabajos == [("T-1", "sonnet")] * 2


@pytest.mark.parametrize("como", ["sin_entregar", "sin_margen", "devuelta"])
def test_lo_que_si_es_un_fallo_sube(m: Mundo, como: str) -> None:
    modelo_tarea.fijar_veces(m.store, 5)
    m.tarea("T-1")
    m.encender("web")
    m.pasada(11)
    assert "Opus" not in str(automaticas.modelo_en_ficha(m.store, "T-1", m.ahora))
    assert automaticas.modelo_en_ficha(m.store, "T-1", m.ahora)["modelo"]["sube"] is False
    if como == "sin_entregar":
        m.acabar()
        m.cambiar("T-1", status="frontier", lane={"__delete__": True})
    elif como == "sin_margen":
        m.acabar("failed", error="error_max_turns")
    else:
        m.entregar("T-1")
        m.pasada()
        m.cambiar(
            "T-1",
            status="frontier",
            lane={"__delete__": True},
            deliverable={"verdict": "parcial", "check": {"result": "no-pasa"}},
        )
        m.acabar()
    m.pasada(11)
    assert _lanzados(m)[-1] == ("T-1", "opus")


def test_un_modelo_sin_cuota_no_para_a_las_demas(m: Mundo, monkeypatch: pytest.MonkeyPatch) -> None:
    m.tarea("T-1", priority=1)
    m.tarea("T-2", "blog", priority=2)
    m.tarea("T-3", priority=3, labels=["tipo:supervision"])  # Opus de serie
    m.tarea("T-4", priority=4)
    modelo_tarea.fijar(m.store, "T-1", "opus")
    m.encender("web", "blog", a_la_vez=3)
    sin_opus = lambda s, modelo="", ahora=None: modelo == "opus"  # noqa: E731
    for donde in (automaticas.uso, modelo_tarea.uso):
        monkeypatch.setattr(donde, "agotado", sin_opus)
    m.pasada()
    assert sorted(x[0] for x in _lanzados(m)) == ["T-2", "T-4"]
    motivo = automaticas.ficha(m.store, m.nucleo.cfg, "T-1", m.ahora)["motivo"]
    assert "Opus" in motivo and "sin cuota" in motivo


@pytest.mark.parametrize("fecha", ["01/02/2027", "pronto", 20270101, ["2027-01-01"]])
def test_una_fecha_que_no_se_entiende_va_detras(m: Mundo, fecha: object) -> None:
    m.tarea("T-1", due=fecha)
    m.tarea("T-2", due="2027-03-01")
    m.encender("web")
    m.pasada()
    assert _lanzados(m) == [("T-2", "sonnet")]


@pytest.mark.parametrize(
    "orden",
    [
        [
            "set",
            "--coll",
            "config",
            "--id",
            "modelos",
            "--data",
            '{"porDefecto":{"codigo":"opus"}}',
        ],
        ["update", "--coll", "tasks", "--id", "T-1", "--data", '{"labels":["tipo:supervision"]}'],
    ],
)
def test_una_tarea_automatica_no_se_sube_de_modelo(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], orden: list[str]
) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sid = m.runner.lanzados[0][0]
    monkeypatch.setenv("BANDEJA_DB", str(m.store.path))
    monkeypatch.setenv("BANDEJA_SESSION", sid)
    doc = m.store.get(orden[2], orden[4])
    antes = doc["data"] if doc else None
    version = ["--if-version", str(doc["version"])] if doc else []
    assert main(["tablero", *orden, *version]) != 0
    despues = m.store.get(orden[2], orden[4])
    assert (despues["data"] if despues else None) == antes
    assert orden[0] != "update" or "proyecto" in capsys.readouterr().err


@pytest.mark.parametrize(
    "como", ["cierra la otra", "quita la dependencia", "reabre la cerrada", "reabre la cancelada"]
)
def test_la_que_quedo_esperando_a_otra_o_cerrada_no_sube_al_volver(m: Mundo, como: str) -> None:
    modelo_tarea.fijar_veces(m.store, 5)
    m.tarea("T-1")
    m.encender("web")
    m.pasada(11)
    m.tarea("T-9", owner="yo")
    queda = {"status": "frontier", "blockedBy": ["T-9"]}
    if como.startswith("reabre"):
        queda = {"status": "done" if como.endswith("cerrada") else "cancelled"}
    m.cambiar("T-1", **queda, lane={"__delete__": True})
    m.acabar()
    m.pasada(11)
    if como == "cierra la otra":
        m.cambiar("T-9", status="done", updatedAt=_iso(m.ahora))
    else:
        m.cambiar("T-1", status="frontier", blockedBy=[])
    m.pasada(61)
    assert [x for x in _lanzados(m) if x[0] == "T-1"] == [("T-1", "sonnet")] * 2
