"""Si alguien arregla lo atascado en la cola (`cola_arreglo`, lo que dice «En directo»)."""

from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, _mundo

from bandeja import cola, cola_web
from bandeja.extensiones import Extension


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    mundo = _mundo(tmp_path)
    mundo.uso()
    return mundo


def _atascado(m: Mundo, tarea: str = "", autor: str = "a", **otros: Any) -> dict[str, Any]:
    """Mete un cambio parado y devuelve cómo sale en `/api/vias`."""
    c = cola.Cola(m.nucleo.cfg, m.store)
    c.poner("web", encendida=True)
    fila = {"titulo": "T-1: Ordenar la lista", "estado": cola.PARADO, "motivo": "falla x", **otros}
    c._hacer(
        "INSERT INTO cambios(pid, sha, autor, titulo, tarea, estado, motivo, at)"
        " VALUES(?,?,?,?,?,?,?,?)",
        *("web", "a" * 40, autor, fila["titulo"], tarea, fila["estado"], fila["motivo"]),
        "2026-12-20T08:00:00Z",
    )
    (x,) = cola_web.vias(m.nucleo)["cambios"]
    return dict(x)


def test_con_una_conversacion_trabajando_dice_que_se_arregla(m: Mundo) -> None:
    """Si falla, sale como parado algo que Claude ya está corrigiendo."""
    m.tarea("T-1", status="running")
    m.store.set("sessions", "s1", {"task": "T-1", "scope": "web"}, None)
    run = {"session": "s1", "status": "running", "createdAt": "2026-12-20T09:00:00Z"}
    m.store.set("runs", "r1", run, None)
    x = _atascado(m, "T-1")
    assert x["titulo"] == "Tarea T-1" and x["sesion"] == "s1"
    assert x["arreglo"]["arreglo"] == "arreglando"
    assert x["arreglo"]["desde"] == "2026-12-20T09:00:00Z"


def test_lo_que_cogeran_las_automaticas_espera_turno(m: Mundo) -> None:
    """Si falla, asusta con algo que arranca solo."""
    m.tarea("T-1")
    m.encender("web")
    assert _atascado(m, "T-1")["arreglo"]["arreglo"] == "turno"


def test_la_tarea_de_arreglo_cuenta_aunque_la_suya_este_hecha(m: Mundo) -> None:
    """Si falla, no se ve que otra tarea («Arreglar y publicar») ya lo lleva."""
    m.tarea("ARREGLO-1", arregla="Ordenar la lista")
    m.encender("web")
    x = _atascado(m, titulo="Ordenar la lista")
    assert (x["arreglo"]["arreglo"], x["arreglo"]["de"]) == ("turno", "ARREGLO-1")


@pytest.mark.parametrize(
    ("datos", "nivel", "detalle"),
    [
        ({}, "parado", "Las tareas automáticas están apagadas en este proyecto"),
        ({"owner": "yo"}, "parado", "Su tarea es tuya: Claude no la coge"),
        (
            {"status": "blocked-question", "question": {"to": "yo", "text": "¿Azul?"}},
            "tuyo",
            "Contesta su pregunta en el Feed",
        ),
    ],
)
def test_lo_que_nadie_va_a_coger_lo_dice_con_su_causa(
    m: Mundo, datos: dict[str, Any], nivel: str, detalle: str
) -> None:
    """Si falla, promete un arreglo que nadie hará o no dice qué lo frena."""
    m.tarea("T-1", **datos)
    assert _atascado(m, "T-1")["arreglo"] == {"arreglo": nivel, "detalle": detalle, "de": "T-1"}


def test_sin_tarea_abierta_esta_parado_del_todo(m: Mundo) -> None:
    x = _atascado(m)
    assert x["titulo"] == "Ordenar la lista"  # sin el código
    assert x["arreglo"]["arreglo"] == "parado"
    assert x["arreglo"]["detalle"] == "No tiene ninguna tarea abierta"


def test_un_devuelto_dice_en_llano_que_la_revision_pide_cambios(m: Mundo) -> None:
    x = _atascado(m, estado=cola.DEVUELTO, motivo="falta `x` en y.py")
    assert (x["llano"], x["motivo"]) == ("La revisión pide cambios", "falta `x` en y.py")


def test_con_otro_lanzador_no_dice_que_las_automaticas_esten_apagadas(tmp_path: Path) -> None:
    """Si falla, con una extensión que lanza las tareas todo lo atascado sale como parado."""
    m = _mundo(tmp_path, Extension(nombre="propia", lanza_tareas=True))
    m.tarea("T-1")
    assert _atascado(m, "T-1")["arreglo"] == {"arreglo": "turno", "detalle": "", "de": "T-1"}


@pytest.mark.parametrize(("tarea_del_chat", "nivel"), [("", "arreglando"), ("T-9", "parado")])
def test_el_chat_que_lo_pidio_cuenta_aunque_no_lleve_la_tarea(
    m: Mundo, tarea_del_chat: str, nivel: str
) -> None:
    """Si falla, sale parado lo que su propio chat está corrigiendo (o al revés, si va a otra)."""
    m.tarea("T-1", status="running")
    m.store.set("sessions", "s1", {"scope": "web", "task": tarea_del_chat}, None)
    run = {"session": "s1", "status": "running", "createdAt": "2026-12-20T09:00:00Z"}
    m.store.set("runs", "r1", run, None)
    assert _atascado(m, "T-1", autor="s1")["arreglo"]["arreglo"] == nivel


def test_el_tablero_se_lee_una_vez_por_muchos_atascos_que_haya(
    m: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si falla, «En directo», que se pide sola cada pocos segundos, carga el equipo."""
    m.encender("web")
    m.tarea("T-1")
    _atascado(m, "T-1")
    leidas: list[str] = []
    de_verdad = m.store.list

    def contar(coleccion: str, *a: Any, **k: Any) -> Any:
        leidas.append(coleccion)
        return de_verdad(coleccion, *a, **k)

    monkeypatch.setattr(m.store, "list", contar)

    def lecturas() -> tuple[int, int]:
        leidas.clear()
        cambios = cola_web.vias(m.nucleo)["cambios"]
        return len(cambios), sum(x in ("tasks", "sessions", "goals") for x in leidas)

    uno = lecturas()
    c = cola.Cola(m.nucleo.cfg, m.store)
    for i in range(2, 7):
        m.tarea(f"T-{i}")
        c._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, tarea, estado, motivo, at)"
            " VALUES('web',?,'a',?,?,?,'falla x','2026-12-20T08:00:00Z')",
            *(f"{i:040d}", f"Otra {i}", f"T-{i}", cola.PARADO),
        )
    assert (uno[0], lecturas()) == (1, (6, uno[1]))
