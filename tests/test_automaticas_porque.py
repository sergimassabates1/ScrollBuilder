"""Por qué no arranca nada y por qué no se revisa una entrega: lo que dicen «En directo», Ajustes y
la ficha."""

from typing import Any

import pytest
from test_automaticas import Mundo, _mundo

from bandeja import automaticas, directo_web
from bandeja.extensiones import Extension


@pytest.fixture
def m(tmp_path: Any) -> Mundo:
    mundo = _mundo(tmp_path)
    mundo.uso()
    return mundo


def _frase(m: Mundo) -> str | None:
    return automaticas.frase_de_parada(automaticas.resumen(m.nucleo, m.ahora))


def test_sin_nada_listo_se_cuenta_por_que(m: Mundo) -> None:
    m.tarea("A-1")
    m.tarea("A-2", blockedBy=["A-1"])
    m.tarea("A-3", blockedBy=["A-1"])
    m.tarea("A-4", later=True)
    m.encender("web")
    assert _frase(m) is None  # hay una lista
    m.cambiar("A-1", later=True)
    assert _frase(m) == "No hay tareas listas: 2 esperan a otra · 2 aparcadas."


def test_con_todo_a_cero_en_el_reparto_se_dice(m: Mundo) -> None:
    m.tarea("A-1")
    m.tarea("B-1", "blog")
    m.encender("web", "blog")
    m.store.set("config", "reparto", {"vigente": {"pct": {"web": 0.0, "blog": 0.0}}}, None)
    assert _frase(m) == "Todos los proyectos encendidos están a 0 % en el reparto."


def _sin_revisar(m: Mundo) -> str | None:
    ficha = automaticas.ficha(m.store, m.nucleo.cfg, "A-1", m.ahora, m.nucleo.registro)
    return ficha.get("sinRevisar")


def test_la_entrega_que_nadie_va_a_revisar_lo_dice(m: Mundo) -> None:
    m.tarea("A-1", status="running", lane={"entregada": "2026-12-23T11:00:00Z"})
    assert _sin_revisar(m) == "Las tareas automáticas están apagadas en este proyecto."
    m.pasada()
    assert not m.sesiones("review")
    m.encender("web")
    m.semana = 0.9
    m.uso()
    assert _sin_revisar(m).startswith("Has llegado al 70 %")  # type: ignore[union-attr]
    m.semana = 0.1
    m.uso()
    assert _sin_revisar(m) is None
    m.pasada()
    assert m.sesiones("review") == ["A-1"] and _sin_revisar(m) is None


def test_el_modelo_sin_cuota_se_dice_en_directo_y_en_la_ficha(m: Mundo) -> None:
    m.tarea("A-1", status="running", lane={"entregada": "2026-12-23T11:00:00Z"})
    m.tarea("A-2")
    m.encender("web")
    at = m.ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
    llena = {"utilization": 1.0, "resetsAt": "2027-01-01T00:00:00Z"}
    libre = {"utilization": 0.1, "resetsAt": "2027-01-01T00:00:00Z"}
    ventanas = {"seven_day": libre, "seven_day_sonnet": llena, "seven_day_opus": llena}
    doc = m.store.get("uso", "claude")
    assert doc is not None
    m.store.set("uso", "claude", {"windows": ventanas, "at": at}, doc["version"])
    assert "está agotado" in str(_frase(m)) and "está agotado" in str(_sin_revisar(m))
    m.semana = None  # que la pasada no pise ese dato
    m.pasada()
    assert not m.sesiones("review") and not m.sesiones("task")


def test_lo_que_fallo_o_esta_en_su_limite_no_cuenta_como_lista(tmp_path: Any) -> None:
    ext = Extension(nombre="tope", frena_run=lambda _s, d: "tope" if d["scope"] == "blog" else None)
    m = _mundo(tmp_path, ext)
    m.uso()
    m.tarea("A-1")
    m.tarea("B-1", "blog")
    m.encender("web", "blog")
    m.pasada()
    m.acabar("failed", error="algo se rompió", trabajo=True)
    m.pasada()  # la devuelve a la cola
    m.cambiar("A-1", status="frontier", lane={})
    d = automaticas.resumen(m.nucleo, m.ahora)
    assert [p["listas"] for p in d["proyectos"]] == [0, 0]
    assert automaticas.frase_de_parada(d) == (
        "No hay tareas listas: 1 falló hace poco · 1 en un proyecto en su límite."
    )


def test_en_directo_cuenta_las_listas_igual_que_el_motivo(m: Mundo) -> None:
    m.tarea("A-1", later=True)
    m.tarea("B-1", "blog")
    assert "listas" not in directo_web._por_que(m.nucleo, m.ahora)  # nada encendido
    m.encender("web")
    assert directo_web._por_que(m.nucleo, m.ahora) == {
        "motivo": "No hay tareas listas: 1 aparcada.",
        "listas": {"web": 0},
    }
    m.encender("web", "blog")
    assert directo_web._por_que(m.nucleo, m.ahora)["listas"] == {"web": 0, "blog": 1}
