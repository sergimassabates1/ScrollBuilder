"""La carta «Resultado», el recordatorio que se decide y lo que hace falta para «no me lo preguntes»."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, _mundo

from bandeja import (
    automaticas,
    bloqueos,
    ciclo,
    git_tareas,
    piezas,
    recordatorios,
    resultados,
    revision,
    valoraciones,
)
from bandeja.cli import main
from bandeja.extensiones import Registro
from bandeja.store import Store

AHORA = datetime(2026, 12, 25, 10, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    resultados.marcar_desde(s, AHORA - timedelta(days=1))
    return s


def _entregada(store: Store, tid: str, **extra: Any) -> None:
    entrega = {"at": "2026-12-25T09:00:00Z", "done": ["Hecho el informe"]}
    base = {"scope": "demo", "status": "done", "title": tid, "pedida": entrega["at"]}
    store.set("tasks", tid, {**base, "deliverable": entrega, **extra}, None)


def _cartas(store: Store) -> list[str]:
    return [
        c["id"]
        for c in resultados.tarjetas(store, None, AHORA, lambda _v: None, lambda: lambda _t: False)
    ]


def test_solo_sale_lo_que_la_persona_pidio_y_es_nuevo(store: Store) -> None:
    _entregada(store, "A")
    _entregada(store, "SOLA", pedida=None)
    _entregada(store, "MIA", owner="yo")
    _entregada(store, "PLAN", kind="plan-epic")
    _entregada(store, "VIEJA", deliverable={"at": "2026-12-01T09:00:00Z", "done": ["x"]})
    assert _cartas(store) == ["A"]


def test_rehacer_devuelve_la_tarea_y_una_entrega_vieja_no_se_contesta(store: Store) -> None:
    _entregada(store, "A")
    cuerpo = {"accion": "rehacer", "entrega": "2026-12-25T09:00:00Z", "comentario": "Más corto"}
    resultados.cerrar(store, "A", cuerpo, ahora=AHORA)
    t = store.get("tasks", "A")
    assert t and t["data"]["status"] == "frontier" and "deliverable" not in t["data"]
    assert t["data"]["veredicto"]["accion"] == "rehacer"
    assert _cartas(store) == []
    with pytest.raises(resultados.EntregaCambiada):
        resultados.cerrar(store, "A", cuerpo, ahora=AHORA)


def test_el_comentario_de_rehacer_no_se_recorta(store: Store) -> None:
    _entregada(store, "A")
    largo = "cambio " * 1000
    resultados.cerrar(
        store,
        "A",
        {"accion": "rehacer", "entrega": "2026-12-25T09:00:00Z", "comentario": largo},
        ahora=AHORA,
    )
    entero = " ".join(largo.split())
    (v,) = valoraciones.recientes(store)
    assert v["comentario"] == entero
    # Y llega a quien la rehace; con otra entrega ya no se repite.
    t = store.get("tasks", "A")["data"]
    assert entero in ciclo.prompt_de({**t, "id": "A"})
    assert entero not in ciclo.prompt_de({**t, "id": "A", "deliverable": {"at": "x"}})


def test_un_recordatorio_con_opciones_se_decide_una_vez(store: Store) -> None:
    for opciones in (["una"], ["a", "b", "c", "d", "e"]):
        with pytest.raises(ValueError, match="de 2 a 4"):
            recordatorios.nuevo(
                store, titulo="X", cuando="2026-12-24", pregunta="¿?", opciones=opciones
            )
    tid, datos = recordatorios.nuevo(
        store, titulo="X", cuando="2026-12-24", pregunta="¿Cuál?", opciones=["a", "b"]
    )
    store.set("tasks", tid, datos, None)
    largo = "b" * 5000  # con sus palabras: no se recorta
    recordatorios.decidir(store, tid, largo, if_version=1, ahora=AHORA)
    hecho = store.get("tasks", tid)
    assert hecho and hecho["data"]["status"] == "done"
    assert hecho["data"]["recordatorio"]["respuesta"]["eleccion"] == largo


@pytest.mark.parametrize("con_piezas", [True, False])
def test_lo_que_claude_crea_en_una_conversacion_queda_como_pedido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, con_piezas: bool
) -> None:
    db = tmp_path / "cli.db"
    monkeypatch.setenv("BANDEJA_DB", str(db))
    monkeypatch.delenv("BANDEJA_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("BANDEJA_SESSION", "s1")
    store = Store(db)
    store.set("sessions", "s1", {"scope": "demo"}, None)
    piezas.marcar(store, con_piezas)
    base = '{"scope": "demo", "title": "Informe", "status": "frontier"'
    sueltas = {"D-1": "}", "D-2": ', "from": "D-1"}', "D-3": ', "epic": "D-4"}'}
    sueltas["D-4"] = ', "kind": "plan-epic"}'
    for tid, resto in sueltas.items():
        orden = ["tablero", "set", "--coll", "tasks", "--id", tid, "--data", base + resto]
        assert main(orden) == 0
    marcadas = [d["id"] for d in store.list("tasks") if "pedida" in d["data"]]
    assert marcadas == (["D-1"] if con_piezas else [])


def test_no_promete_que_claude_la_retoma_si_algo_la_para(tmp_path: Path) -> None:
    m: Mundo = _mundo(tmp_path)
    m.uso()
    m.tarea("A-1", status="done", deliverable={"at": "2026-12-23T11:00:00Z", "done": ["x"]})

    def retoma() -> bool:
        return automaticas.quien_retoma(m.store, m.nucleo.cfg, Registro(), m.ahora)("A-1")

    assert not retoma()  # apagadas
    m.encender("web")
    assert retoma()
    m.store.set("pausas", "A-1", {"at": "2026-12-23T11:00:00Z"}, None)
    assert not retoma()
    m.store.delete("pausas", "A-1", 1)
    bloqueos.guardar(m.store, {"todo": True}, m.ahora, "yo", [])
    assert not retoma()
    bloqueos.guardar(m.store, {"todo": False}, m.ahora, "yo", [])
    m.semana = 0.9
    m.uso()
    assert not retoma()  # pasado del límite semanal


def test_aceptar_o_abandonar_sin_revisar_no_la_deja_en_marcha(tmp_path: Path) -> None:
    m: Mundo = _mundo(tmp_path)
    resultados.marcar_desde(m.store, m.ahora - timedelta(days=30))
    entrega = {"at": "2026-12-23T11:00:00Z", "done": ["x"]}
    for tid in ("A-1", "A-2"):
        lane = {"entregada": entrega["at"]}
        m.tarea(tid, status="running", pedida=entrega["at"], deliverable=entrega, lane=lane)
    cuerpo = {"accion": "aceptar", "entrega": entrega["at"]}
    resultados.cerrar(m.store, "A-1", cuerpo, ahora=m.ahora)
    aceptada = m.store.get("tasks", "A-1")
    assert aceptada and aceptada["data"]["status"] == "done" and "lane" not in aceptada["data"]
    assert asyncio.run(resultados._abandonar(m.nucleo, "A-2", entrega["at"], m.ahora))
    cuerpo = {"accion": "abandonar", "entrega": entrega["at"]}
    resultados.cerrar(m.store, "A-2", cuerpo, ahora=m.ahora, cancelada=True)
    dejada = m.store.get("tasks", "A-2")
    assert dejada and dejada["data"]["status"] == "cancelled"
    assert dejada["data"]["veredicto"]["accion"] == "abandonar"


def test_aceptar_con_el_cambio_sin_publicar_no_falla_y_se_cierra_al_publicarse(
    tmp_path: Path,
) -> None:
    m: Mundo = _mundo(tmp_path)
    resultados.marcar_desde(m.store, m.ahora - timedelta(days=30))
    entrega = {"at": "2026-12-23T11:00:00Z", "done": ["x"]}
    abierto = {"prs": [{"n": 120, "state": "open"}]}
    lane = {"entregada": entrega["at"]}
    m.tarea("A-1", status="running", pedida=entrega["at"], deliverable=entrega, lane=lane)
    doc = m.store.get("tasks", "A-1")
    assert doc
    m.store.update("tasks", "A-1", {"git": abierto}, doc["version"])
    # antes daba 400: ahora solo dice que falta publicar
    assert asyncio.run(resultados._falta_publicar(m.nucleo, "A-1", entrega["at"]))
    cuerpo = {"accion": "aceptar", "entrega": entrega["at"]}
    resultados.cerrar(m.store, "A-1", cuerpo, ahora=m.ahora, publicando=True)
    with pytest.raises(resultados.EntregaCambiada):  # la carta se va: no se pregunta dos veces
        resultados.por_contestar(m.store, "A-1", entrega["at"])
    assert git_tareas.cerrar_aceptadas(m.store, ["A-1"], m.ahora) == []
    doc = m.store.get("tasks", "A-1")
    assert doc and doc["data"]["status"] == "running"
    assert not revision.pendientes(m.store).entregas  # ya la aceptó: no se gasta en revisarla
    # reabierta y en manos de otro run (sin `entregada`): no se la cierra a mitad
    m.store.update(
        "tasks",
        "A-1",
        {"lane": {"by": "otro"}, "git": {"prs": [{"state": "merged"}]}},
        doc["version"],
    )
    assert git_tareas.cerrar_aceptadas(m.store, ["A-1"], m.ahora) == []
    doc = m.store.get("tasks", "A-1")
    assert doc
    m.store.update("tasks", "A-1", {"lane": lane, "git": abierto}, doc["version"])
    doc = m.store.get("tasks", "A-1")
    assert doc
    fusionado = {"prs": [{"n": 120, "state": "merged"}], "fase": "desplegado"}
    m.store.update("tasks", "A-1", {"git": fusionado}, doc["version"])
    assert git_tareas.cerrar_aceptadas(m.store, ["A-1"], m.ahora) == ["A-1"]
    doc = m.store.get("tasks", "A-1")
    assert doc and doc["data"]["status"] == "done" and "lane" not in doc["data"]


def test_si_el_cambio_aceptado_se_descarta_no_se_cierra_y_vuelve_al_feed(tmp_path: Path) -> None:
    m: Mundo = _mundo(tmp_path)
    resultados.marcar_desde(m.store, m.ahora - timedelta(days=30))
    entrega = {"at": "2026-12-23T11:00:00Z", "done": ["x"]}
    lane = {"entregada": entrega["at"]}
    m.tarea("A-1", status="running", pedida=entrega["at"], deliverable=entrega, lane=lane)
    cuerpo = {"accion": "aceptar", "entrega": entrega["at"]}
    resultados.cerrar(m.store, "A-1", cuerpo, ahora=m.ahora, publicando=True)
    doc = m.store.get("tasks", "A-1")
    assert doc
    m.store.update("tasks", "A-1", {"git": {"prs": [{"state": "closed"}]}}, doc["version"])
    assert git_tareas.cerrar_aceptadas(m.store, ["A-1"], m.ahora) == []
    assert resultados.por_contestar(m.store, "A-1", entrega["at"])["data"]["status"] == "running"


def test_una_pregunta_mal_escrita_deja_el_recordatorio_sin_ella(store: Store) -> None:
    opciones = ["a", "b"]
    for n, (pregunta, sale) in enumerate(
        [
            ({"text": "¿?"}, None),
            ({"text": "¿?", "options": "a,b"}, None),
            ({"text": "¿?", "options": [1, 2]}, None),
            (
                {"text": "¿?", "options": opciones, "recommendation": "b"},
                {"text": "¿?", "options": opciones, "recommended": "b"},
            ),
        ]
    ):
        recordatorio = {"recordarEl": "2026-12-24", "pregunta": pregunta}
        tarea = {"scope": "demo", "kind": "recordatorio", "owner": "yo", "status": "frontier"}
        store.set("tasks", f"R-{n}", {**tarea, "title": "X", "recordatorio": recordatorio}, None)
        (carta,) = [c for c in recordatorios.tarjetas(store, None, AHORA) if c["id"] == f"R-{n}"]
        assert carta.get("pregunta") == sale


def test_la_que_paraste_la_retoma_al_mandarla_rehacer(tmp_path: Path) -> None:
    m: Mundo = _mundo(tmp_path)
    m.uso()
    m.tarea("A-1")
    m.encender("web")
    m.pasada()
    m.acabar("stopped")
    entrega = {"at": "2026-12-23T11:00:00Z", "done": ["x"]}
    m.cambiar("A-1", status="done", deliverable=entrega, lane=None)
    m.runner.reloj += timedelta(minutes=1)
    m.uso()
    assert automaticas.quien_retoma(m.store, m.nucleo.cfg, Registro(), m.ahora)("A-1")
