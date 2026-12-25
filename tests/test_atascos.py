"""Tareas paradas: qué enseña «En directo», qué hace su botón y cuándo se retoman solas."""

from typing import Any

import pytest
from test_automaticas import VIEJA, Mundo, _mundo

from bandeja import atascos, directo


@pytest.fixture
def m(tmp_path: Any) -> Mundo:
    mundo = _mundo(tmp_path)
    mundo.uso()
    return mundo


def _lista(m: Mundo) -> dict[str, dict[str, Any]]:
    d = atascos.lista(m.store, m.ahora, directo.sin_proceso(m.store, m.ahora))
    return {x["id"]: x for x in [*d["sinProceso"], *d["atascadas"]]}


def _de_un_terminal(m: Mundo, tid: str, **datos: Any) -> None:
    lane = {"by": "web", "where": "terminal", "beatAt": VIEJA}
    m.tarea(tid, status="running", **{"lane": lane, **datos})


def test_cada_parada_dice_por_que_y_su_boton_la_desatasca(m: Mundo) -> None:
    _de_un_terminal(m, "A-1")
    m.tarea("A-2", status="failed")
    m.tarea("A-3", status="cancelled")
    m.tarea("A-4", status="pending", blockedBy=["A-3"])
    m.tarea("A-5", status="blocked-question", question={"to": "web-cos", "answer": "sí"})
    m.tarea("A-6", owner="yo", status="failed")  # lo tuyo no está atascado: es tuyo
    m.tarea("A-7", status="failed", later=True)
    lista = _lista(m)
    assert {i: x["accion"] for i, x in lista.items()} == {
        "A-1": "retomar",
        "A-2": "reintentar",
        "A-4": "desbloquear",
        "A-5": "seguir",
    }
    assert lista["A-4"]["porque"] == "Espera a algo que ya no va a llegar: «Tarea A-3»."
    for tid, x in lista.items():
        atascos.desatascar(m.store, tid, x["accion"], x["version"], m.ahora)
        assert m.datos(tid)["status"] == "frontier"
    assert m.datos("A-4")["blockedBy"] == []
    assert "lane" not in m.datos("A-1")
    assert _lista(m) == {}
    with pytest.raises(atascos.NoSePuede):  # ya no está parada: el botón no hace nada
        doc = m.store.get("tasks", "A-2")
        assert doc is not None
        atascos.desatascar(m.store, "A-2", "reintentar", doc["version"], m.ahora)


def test_con_las_automaticas_encendidas_se_retoma_la_que_no_tiene_a_nadie(m: Mundo) -> None:
    _de_un_terminal(m, "A-1")
    _de_un_terminal(m, "A-2", labels=["servicio"])
    _de_un_terminal(m, "A-3", lane={"by": "yo", "beatAt": VIEJA})
    _de_un_terminal(m, "B-1", scope="blog", owner="blog")  # proyecto apagado
    m.pasada()
    assert m.datos("A-1")["status"] == "running"  # sin encender no se toca nada
    m.encender("web")
    m.pasada(20)
    assert m.datos("A-1")["timeline"][0]["status"] == "frontier"
    for tid in ("A-2", "A-3", "B-1"):
        assert m.datos(tid)["status"] == "running" and "timeline" not in m.datos(tid)


def test_en_pausa_o_con_latido_reciente_no_se_retoma(m: Mundo) -> None:
    m.encender("web")
    m.store.set("config", "bloqueos", {"todo": True, "scopes": []}, None)
    _de_un_terminal(m, "A-1")
    m.pasada(20)
    assert m.datos("A-1")["status"] == "running"
    doc = m.store.get("config", "bloqueos")
    assert doc is not None
    m.store.delete("config", "bloqueos", doc["version"])
    m.cambiar("A-1", lane={"beatAt": "2026-12-23T09:00:00Z"})  # hace 3 h: puede seguir ahí
    m.pasada(20)
    assert m.datos("A-1")["status"] == "running"


def _chat(m: Mundo, sid: str, status: str, tarea: str | None = "A-1", **run: Any) -> None:
    datos = {"scope": "web", "createdAt": VIEJA, **({"task": tarea} if tarea else {})}
    m.store.set("sessions", sid, datos, None)
    m.store.set(
        "runs", f"r-{sid}", {"session": sid, "status": status, "createdAt": VIEJA, **run}, None
    )


@pytest.mark.parametrize("status", ["running", "queued"])
@pytest.mark.parametrize("apuntado_en", ["session.task", "lane"])
def test_con_su_chat_vivo_o_en_cola_no_se_toca(m: Mundo, status: str, apuntado_en: str) -> None:
    lane = {"by": "web", "beatAt": VIEJA}
    if apuntado_en == "lane":
        lane["bandejaSession"] = "c1"
    _de_un_terminal(m, "A-1", lane=lane)
    version = m.store.get("tasks", "A-1")["version"]  # type: ignore[index]  # lo que se pintó
    _chat(m, "c1", status, "A-1" if apuntado_en == "session.task" else None)
    assert _lista(m) == {}
    with pytest.raises(atascos.NoSePuede):  # el botón lo vuelve a mirar al pulsar
        atascos.desatascar(m.store, "A-1", "retomar", version, m.ahora)
    m.encender("web")
    m.store.set("config", "automaticas-estado", {"vigilar": ["web"]}, None)
    m.pasada()
    assert m.datos("A-1")["status"] == "running" and m.datos("A-1")["lane"] == lane


def test_con_senales_recientes_se_dice_que_puede_que_nadie_y_no_se_suelta(m: Mundo) -> None:
    m.encender("web")
    _de_un_terminal(m, "A-1", lane={"by": "web", "beatAt": "2026-12-23T09:00:00Z"})  # hace 3 h
    # Latido viejo, pero su ejecución larga acabó hace 5 min
    _de_un_terminal(m, "A-2", lane={"by": "web", "beatAt": VIEJA, "session": "c2"})
    _chat(m, "c2", "done", None, endedAt="2026-12-23T11:55:00Z")
    lista = _lista(m)
    assert lista["A-1"]["accion"] is None and lista["A-2"]["accion"] is None
    assert lista["A-1"]["porque"].endswith("puede que nadie la esté trabajando.")
    m.pasada()
    assert m.datos("A-1")["status"] == m.datos("A-2")["status"] == "running"


def test_un_chat_viejo_no_acorta_el_plazo_de_quien_la_tiene_ahora(m: Mundo) -> None:
    m.encender("web")
    at = "2026-12-23T09:00:00Z"  # la cogió un terminal hace 3 h, sin latido
    _de_un_terminal(m, "A-1", lane={"by": "web"}, lastAction={"at": at}, updatedAt=at)
    _chat(m, "c1", "done", endedAt=VIEJA)  # la empezó otro chat, ya acabado
    assert _lista(m)["A-1"]["accion"] is None
    m.pasada()
    assert m.datos("A-1")["status"] == "running" and m.datos("A-1")["lane"] == {"by": "web"}


def test_al_devolverla_solo_se_cambia_la_nota_anterior_no_lo_que_escribio_la_persona() -> None:
    desc = "↻ Repetir cada lunes\n\nLlama a Ana ↻ si no contesta"
    lane = {"by": "web", "note": "a medias"}
    for dia in ("2026-12-20", "2026-12-21"):
        task = {"id": "A-1", "desc": desc, "lane": lane}
        desc = atascos.de_vuelta(task, f"{dia}T10:00:00Z", "web", "x")["desc"]
    assert desc.startswith("↻ Repetir cada lunes\n\nLlama a Ana ↻ si no contesta\n\n↻ ")
    assert "(2026-12-21)" in desc and "(2026-12-20)" not in desc


@pytest.mark.parametrize("quien", ["boton", "solo"])
def test_al_devolverla_queda_escrito_quien_la_tenia_y_donde(m: Mundo, quien: str) -> None:
    lane = {"by": "web", "where": "rama feat/api", "note": "faltan las pruebas", "beatAt": VIEJA}
    _de_un_terminal(m, "A-1", lane=lane, desc="Haz la API")
    if quien == "boton":
        atascos.desatascar(m.store, "A-1", "retomar", _lista(m)["A-1"]["version"], m.ahora)
    else:
        m.encender("web")
        m.pasada()
    desc = m.datos("A-1")["desc"]
    assert desc.startswith("Haz la API")
    assert "web · rama feat/api · faltan las pruebas." in desc and "()" not in desc


def test_un_grupo_con_hijas_en_marcha_no_esta_parado(m: Mundo) -> None:
    _de_un_terminal(m, "A-1", kind="plan-epic")
    m.tarea("A-2", epic="A-1", status="running", lane={"beatAt": "2026-12-23T11:59:00Z"})
    assert "A-1" not in _lista(m)
    m.cambiar("A-2", status="done")
    assert _lista(m)["A-1"] == {**_lista(m)["A-1"], "accion": None}
    assert _lista(m)["A-1"]["porque"] == "Sus tareas ya están cerradas: falta cerrarla."


def test_lo_pausado_sin_boton_y_la_respondida_vuelve_a_esperar_a_otra(m: Mundo) -> None:
    _de_un_terminal(m, "A-1", later=True)
    m.tarea("A-2")
    pregunta = {"to": "web-cos", "answer": "sí"}
    m.tarea("A-3", status="blocked-question", question=pregunta, blockedBy=["A-2"])
    lista = _lista(m)
    assert lista["A-1"]["accion"] is None and lista["A-1"]["porque"] == "Aparcada."
    assert lista["A-3"]["porque"] == "Su pregunta ya está respondida y sigue parada."
    atascos.desatascar(m.store, "A-3", "seguir", lista["A-3"]["version"], m.ahora)
    assert m.datos("A-3")["status"] == "pending"
