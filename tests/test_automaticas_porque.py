"""Por qué no arranca nada y por qué no se revisa una entrega: lo que dicen «En directo», Ajustes y
la ficha."""

from typing import Any

import pytest
from test_automaticas import Mundo, _mundo

from bandeja import automaticas, concurrencia, directo_web, recursos
from bandeja.extensiones import Extension
from bandeja.recursos import Lectura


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
        "motivo": "Sitio libre para 1. No hay tareas listas: 1 aparcada.",
        "listas": {"web": 0},
    }
    m.encender("web", "blog")
    assert directo_web._por_que(m.nucleo, m.ahora)["listas"] == {"web": 0, "blog": 1}


def test_la_revision_parada_a_mano_lo_dice(m: Mundo) -> None:
    m.tarea("A-1")
    m.encender("web")
    m.pasada()
    m.entregar("A-1")
    m.pasada()
    assert m.sesiones("review") == ["A-1"]
    m.acabar("stopped")
    assert _sin_revisar(m) == "Paraste su revisión: en unos minutos te la devuelvo."


def test_bajar_cuantas_a_la_vez_por_la_api_baja_el_minimo_y_la_media(m: Mundo) -> None:
    m.encender("web", a_la_vez=3)
    automaticas.ajustar(m.store, {"min": 2, "media": 3}, m.ahora)
    m.encender("web", a_la_vez=1)
    assert concurrencia.objetivos(m.store) == (1, 1)
    automaticas.ajustar(m.store, {"techo": 0.8}, m.ahora)  # y lo demás se puede seguir cambiando


def test_con_el_tope_de_revisiones_no_promete_devolverla(m: Mundo) -> None:
    m.tarea("A-1")
    m.encender("web")
    m.pasada()
    m.entregar("A-1")
    for _ in range(automaticas.MAX_INTENTOS):
        m.pasada(11)
        m.acabar("stopped" if len(m.sesiones("review")) == automaticas.MAX_INTENTOS else "done")
    assert _sin_revisar(m) == "Ha llegado al tope de revisiones."


def _ficha(m: Mundo, tid: str) -> dict[str, Any]:
    return automaticas.ficha(m.store, m.nucleo.cfg, tid, m.ahora, m.nucleo.registro)


def _espera(m: Mundo, tid: str = "A-2") -> str | None:
    return _ficha(m, tid).get("espera")


def test_con_el_cupo_lleno_la_ficha_de_una_lista_dice_que_espera_sitio(m: Mundo) -> None:
    m.tarea("A-1", priority=1)
    m.tarea("A-2")
    m.encender("web", a_la_vez=1)
    assert _espera(m) is None  # hay sitio: no espera a nada
    m.pasada()
    assert m.sesiones("task") == ["A-1"]
    assert _espera(m) == "Espera sitio: van 1 de 1 a la vez"
    m.cambiar("A-2", later=True)  # lo suyo va primero
    ficha = _ficha(m, "A-2")
    assert ficha["motivo"] and "espera" not in ficha


def test_con_mas_en_marcha_que_el_tope_nuevo_la_ficha_lo_dice_claro(m: Mundo) -> None:
    m.tarea("A-1", priority=1)
    m.tarea("A-3", priority=1)
    m.tarea("A-2")
    m.encender("web", a_la_vez=2)
    m.pasada()
    m.encender("web", a_la_vez=1)
    assert _espera(m) == "Espera sitio: hay 2 en marcha y tu máximo es 1"


@pytest.mark.parametrize(
    ("semana", "empieza"),
    [(0.9, "Has llegado al 70 %"), (None, "Sin dato de uso")],
)
def test_la_ficha_de_una_lista_dice_el_freno_de_todas_igual_que_en_directo(
    tmp_path: Any, semana: float | None, empieza: str
) -> None:
    m = _mundo(tmp_path)
    m.semana = semana
    m.uso()
    m.tarea("A-2")
    m.encender("web")
    assert str(_espera(m)).startswith(empieza)
    assert _espera(m) == _frase(m)
    assert "motivo" not in _ficha(m, "A-2")


def test_sin_sitio_en_el_equipo_la_ficha_lo_dice(m: Mundo, monkeypatch: pytest.MonkeyPatch) -> None:
    lectura = Lectura(mem_disponible_gb=3, swap_libre_gb=0, load1=0, ncpu=8, mem_total_gb=16)
    monkeypatch.setattr(recursos, "leer", lambda *_a: lectura)
    m.tarea("A-2")
    m.encender("web")
    automaticas.ajustar(m.store, {"max": 7}, m.ahora)
    assert _espera(m) == "Sin memoria libre en el equipo: arranco cuando quede sitio."
    assert _espera(m) == _frase(m)
