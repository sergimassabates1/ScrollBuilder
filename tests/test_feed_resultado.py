"""La carta «Resultado», el recordatorio que se decide y lo que hace falta para «no me lo preguntes»."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, _mundo

from bandeja import (
    automaticas,
    bandeja,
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
from bandeja.mazo_ext import extension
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


def test_comentar_solo_guarda_el_texto_y_la_carta_sigue_esperando(store: Store) -> None:
    _entregada(store, "A")
    base = {"entrega": "2026-12-25T09:00:00Z"}
    comentar = {**base, "accion": "comentar", "comentario": "Muy bien"}
    resultados.cerrar(store, "A", comentar, ahora=AHORA)
    t = store.get("tasks", "A")["data"]
    assert t["status"] == "done" and t["deliverable"] and "veredicto" not in t
    assert valoraciones.recientes(store) == []
    (carta,) = resultados.tarjetas(store, None, AHORA, lambda _v: None, lambda: lambda _t: False)
    assert carta["comentario"] == "Muy bien"
    # el 👍 lo adjunta aunque el móvil no lo mande
    resultados.cerrar(store, "A", {**base, "accion": "aceptar"}, ahora=AHORA)
    t = store.get("tasks", "A")["data"]
    assert t["veredicto"]["comentario"] == "Muy bien" and "comentarioEntrega" not in t
    (v,) = valoraciones.recientes(store)
    assert (v["voto"], v["comentario"]) == ("like", "Muy bien")


def test_el_comentario_guardado_se_borra_y_no_pasa_a_otra_entrega(store: Store) -> None:
    _entregada(store, "A")
    base = {"accion": "comentar", "entrega": "2026-12-25T09:00:00Z"}
    resultados.cerrar(store, "A", {**base, "comentario": "uno"}, ahora=AHORA)
    resultados.cerrar(store, "A", {**base, "comentario": ""}, ahora=AHORA)
    assert "comentarioEntrega" not in store.get("tasks", "A")["data"]
    resultados.cerrar(store, "A", {**base, "comentario": "dos"}, ahora=AHORA)
    doc = store.get("tasks", "A")
    nueva = {"at": "2026-12-25T09:30:00Z", "done": ["Otra"]}
    store.update("tasks", "A", {"deliverable": nueva}, doc["version"])
    (carta,) = resultados.tarjetas(store, None, AHORA, lambda _v: None, lambda: lambda _t: False)
    assert carta["comentario"] == ""
    resultados.cerrar(store, "A", {"accion": "aceptar", "entrega": nueva["at"]}, ahora=AHORA)
    assert "comentario" not in store.get("tasks", "A")["data"]["veredicto"]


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
    sueltas = {
        "SUELTA": "}",
        "PARTIDA": ', "from": "SUELTA"}',  # Claude parte la suya
        "HIJA": ', "epic": "PLAN"}',
        "PLAN": ', "kind": "plan-epic"}',
        "IDEA": ', "source": "ia:cto"}',  # se le ocurrió a Claude, sin `from`
        "CON-FROM": ', "source": "usuario", "from": "SUELTA"}',  # la pidió la persona
        "CON-EPIC": ', "source": "yo", "epic": "PLAN"}',
        "CON-NOMBRE": ', "source": "ana:conversacion"}',
        "MIA": ', "source": "usuario", "owner": "yo"}',
    }
    for tid, resto in sueltas.items():
        orden = ["tablero", "set", "--coll", "tasks", "--id", tid, "--data", base + resto]
        assert main(orden) == 0
    marcadas = [d["id"] for d in store.list("tasks") if "pedida" in d["data"]]
    pedidas = ["CON-EPIC", "CON-FROM", "CON-NOMBRE", "SUELTA"]
    assert sorted(marcadas) == (pedidas if con_piezas else [])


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


VISUALES = {
    "captura": {"clase": "imagen", "origen": "captura"},
    "dibujo": {"clase": "html"},
    "concepto": {"clase": "imagen", "origen": "generada"},
    "pr": {"clase": "url", "url": "https://github.com/a/b/pull/1"},
}


@pytest.mark.parametrize(
    ("entrega", "vale"),
    [
        ({"visuales": ["captura"]}, True),
        ({"visuales": ["dibujo"]}, True),  # lo interno: un antes → después dibujado
        ({"check": {"evidence": ["pytest: 3 passed", "https://ejemplo.invalid/a"]}}, True),
        ({}, False),
        ({"visuales": ["concepto"]}, False),  # es lo que podría haber
        ({"visuales": ["no-existe"]}, False),
        ({"visuales": ["pr"]}, False),
        ({"check": {"evidence": ["http://localhost:8000", "https://github.com/a/b"]}}, False),
        (
            {"check": {"evidence": ["http://[::]:8000/", "http://0.0.0.0:80", "http://127.1"]}},
            False,
        ),
        ({"check": {"evidence": "comprobado\nhttps://ejemplo.invalid/a\n"}}, True),
        ({"check": {"evidence": "curl https://ejemplo.invalid/api -> 200"}}, False),
    ],
)
def test_que_cuenta_como_prueba(entrega: dict[str, Any], vale: bool) -> None:
    assert resultados.hay_prueba(entrega, VISUALES.get) is vale


def test_un_encargo_no_se_entrega_sin_prueba(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "cli.db"
    monkeypatch.setenv("BANDEJA_DB", str(db))
    monkeypatch.delenv("BANDEJA_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("BANDEJA_SESSION", "s1")
    store = Store(db)
    store.set("sessions", "s1", {"scope": "demo"}, None)
    piezas.marcar(store, True)
    base = {"scope": "demo", "title": "X", "status": "running"}
    pedida = {**base, "pedida": "2026-12-25T08:00:00Z"}
    store.set("tasks", "PEDIDA", pedida, None)
    store.set("tasks", "SOLA", base, None)
    store.set("tasks", "MEDIAS", pedida, None)

    def cambiar(tid: str, cambios: dict[str, Any]) -> int:
        orden = ["tablero", "update", "--coll", "tasks", "--id", tid, "--if-version", "1"]
        return main([*orden, "--data", json.dumps(cambios)])

    entrega = {"at": "2026-12-25T09:00:00Z", "done": ["x"]}
    hecha = {"status": "done", "deliverable": entrega}
    assert cambiar("SOLA", hecha) == 0
    assert cambiar("PEDIDA", hecha) == 2
    assert "mcp__bandeja__mostrar" in capsys.readouterr().err
    # sin revisar (`lane.entregada`) también es entregar, y por lotes no se cuela
    datos = {"lane": {"entregada": "x"}, "deliverable": entrega}
    lote = {"op": "update", "collection": "tasks", "doc_id": "PEDIDA", "if_version": 1}
    assert main(["tablero", "batch", "--data", json.dumps([{**lote, "data": datos}])]) == 2
    enlace = {**entrega, "check": {"evidence": ["https://ejemplo.invalid/informe"]}}
    assert cambiar("PEDIDA", {"status": "done", "deliverable": enlace}) == 0
    # dos escrituras en un lote: cuenta cómo queda, ni se cuela ni se rechaza de más
    store.set("tasks", "LOTE", pedida, None)

    def lotear(*cambios: dict[str, Any]) -> int:
        version = store.get("tasks", "LOTE")["version"]
        base_w = {"op": "update", "collection": "tasks", "doc_id": "LOTE"}
        lista = [{**base_w, "if_version": version + i, "data": c} for i, c in enumerate(cambios)]
        return main(["tablero", "batch", "--data", json.dumps(lista)])

    con = {"at": "2026-12-25T09:00:00Z", "check": {"evidence": ["https://ejemplo.invalid/a"]}}
    lane = {"entregada": "x"}
    assert lotear({"lane": lane, "deliverable": con}, {"deliverable": entrega}) == 2
    assert lotear({"deliverable": con}, {"status": "done"}) == 0
    # un `set` que se deja la marca ni se salta el rechazo ni la borra
    store.set("tasks", "ENTERA", pedida, None)
    orden = ["tablero", "set", "--coll", "tasks", "--id", "ENTERA", "--if-version", "1", "--data"]
    assert main([*orden, json.dumps({"scope": "demo", **hecha})]) == 2
    assert main([*orden, json.dumps({"scope": "demo", "status": "running"})]) == 0
    assert store.get("tasks", "ENTERA")["data"]["pedida"] == pedida["pedida"]
    # quien revisa anota su comprobación sobre lo entregado sin prueba, pero no quita la que había
    store.set("tasks", "REVISION", {**pedida, "lane": lane, "deliverable": entrega}, None)
    visto = {**entrega, "check": {"evidence": ["repetido ok"]}}
    assert cambiar("REVISION", {"status": "done", "deliverable": visto}) == 0
    store.set("tasks", "CON-PRUEBA", {**pedida, "lane": lane, "deliverable": con}, None)
    assert cambiar("CON-PRUEBA", {"deliverable": visto}) == 2
    # dejarla a medias no pide nada
    assert cambiar("MEDIAS", {"status": "frontier", "deliverable": entrega}) == 0


def test_recupera_una_vez_lo_ya_pedido(store: Store) -> None:
    piezas.marcar(store, True)
    sin = {"pedida": None, "source": "yo", "epic": "P"}
    _entregada(store, "ABIERTA", **sin, status="frontier", deliverable=None)
    _entregada(store, "HECHA-HOY", **sin)
    _entregada(store, "VIEJA", **sin, deliverable={"at": "2026-12-01T09:00:00Z"})
    _entregada(store, "IA", pedida=None, source="ia:cto", status="frontier")
    _entregada(store, "SIN-SOURCE", pedida=None, status="frontier")
    assert sorted(resultados.recuperar(store, AHORA)) == ["ABIERTA", "HECHA-HOY"]
    assert _cartas(store) == ["HECHA-HOY"]
    _entregada(store, "DESPUES", **sin, status="frontier")
    assert resultados.recuperar(store, AHORA) == []


A, B, C, D = (x * 32 for x in "abcd")
VISTA = "2026-12-25T08:45:00Z"  # cuándo valoró la imagen
FICHAS = {
    A: {"origen": "captura"},
    B: {"origen": "captura"},
    C: {"origen": "generada"},
    D: {"origen": "dibujo"},
}


def _ensenada(store: Store, *ids: str) -> None:
    """Una conversación que enseñó esas imágenes, cada una como publicación suelta."""
    at = "2026-12-25T08:30:00Z"
    pasos = [
        {"visual": {"clase": "imagen", "id": v, "titulo": v[0], "origen": "captura"}} for v in ids
    ]
    store.set(
        "runs", "r1", {"session": "s1", "status": "done", "endedAt": at, "steps": pasos}, None
    )
    sesion = {"scope": "demo", "title": "Charla", "lastRun": {"id": "r1", "endedAt": at}}
    store.set("sessions", "s1", sesion, None)


def _feed(store: Store) -> tuple[list[str], list[str]]:
    """(resultados, imágenes sueltas) que salen a la vez en el Feed."""
    cartas = resultados.tarjetas(store, None, AHORA, FICHAS.get, lambda: lambda _t: False)
    sueltas = bandeja.items(store, None, AHORA, FICHAS.get)["visuales_por_juzgar"]
    return [c["id"] for c in cartas], [v["id"] for v in sueltas]


def _con_visuales(store: Store, *ids: str, **extra: Any) -> None:
    entrega = {"at": "2026-12-25T09:00:00Z", "done": ["Hecho"], "visuales": list(ids)}
    _entregada(store, "T", deliverable=entrega, **extra)


@pytest.mark.parametrize("accion", ["aceptar", "rehacer"])
def test_la_imagen_de_un_resultado_no_sale_ademas_suelta(store: Store, accion: str) -> None:
    piezas.marcar(store, True)
    _ensenada(store, A, B)
    assert _feed(store) == ([], [A, B])
    _con_visuales(store, A)
    assert _feed(store) == (["T"], [B])  # la otra imagen no es de esa entrega: sigue
    cuerpo = {"accion": accion, "entrega": "2026-12-25T09:00:00Z", "comentario": "x"}
    resultados.cerrar(store, "T", cuerpo, ahora=AHORA)
    assert _feed(store) == ([], [B])  # contestada una vez, no vuelve suelta


def test_lo_que_el_resultado_no_ensena_sigue_saliendo_suelto(store: Store) -> None:
    piezas.marcar(store, True)
    _ensenada(store, A, B)
    otras = [x * 32 for x in "def"]
    fichas = {**FICHAS, **{o: {"origen": "captura"} for o in otras}}
    _con_visuales(store, *otras, A)  # la carta enseña tres: A no cabe
    sueltas = bandeja.items(store, None, AHORA, fichas.get)["visuales_por_juzgar"]
    assert [v["id"] for v in sueltas] == [A, B]


@pytest.mark.parametrize(
    ("ids", "juzgadas", "extra", "sale"),
    [
        ([A], {A: "esta"}, {}, False),
        ([A, C], {A: "esta"}, {}, False),  # el concepto ya no se enseña con la captura
        ([A, B], {A: "esta"}, {}, True),  # hay una que no ha visto
        ([A], {A: "ajustar"}, {}, True),  # pidió cambiarla
        ([C], {C: "esta"}, {}, True),  # un concepto no es lo construido
        ([A], {A: "esta"}, {"status": "running", "lane": {"entregada": "x"}}, True),  # cierra
        ([], {}, {}, True),
        ([D], {D: "esta"}, {}, True),  # un boceto tampoco
        ([A, "e" * 32], {A: "esta"}, {}, True),  # de una no se sabe nada: puede no haberla visto
        ([A], {A: "esta"}, {"dadaAt": "2026-12-25T08:50:00Z"}, True),  # la devolvió después
        ([A], {A: "esta"}, {"dadaAt": "2026-12-25T08:40:00Z"}, False),
        (
            [A],
            {A: "esta"},
            {"timeline": [{"at": "2026-12-25T08:50:00Z", "status": "frontier", "by": "yo"}]},
            True,
        ),  # la reabrió
        (
            [A],
            {A: "esta"},
            {"timeline": [{"at": "2026-12-25T08:50:00Z", "status": "running", "by": "yo"}, "mal"]},
            False,
        ),  # contestó una pregunta
    ],
)
def test_un_resultado_ya_visto_y_valorado_no_se_vuelve_a_preguntar(
    store: Store, ids: list[str], juzgadas: dict[str, str], extra: dict[str, Any], sale: bool
) -> None:
    for vid, tipo in juzgadas.items():
        store.set("veredictos", vid, {"tipo": tipo, "at": VISTA}, None)
    _con_visuales(store, *ids, **extra)
    assert _feed(store)[0] == (["T"] if sale else [])


def _otra_entrega(store: Store, *ids: str) -> None:
    t = store.get("tasks", "T")
    assert t is not None
    entrega = {"at": "2026-12-25T09:30:00Z", "done": ["Corregido"], "visuales": list(ids)}
    store.update("tasks", "T", {"status": "done", "deliverable": entrega}, t["version"])


def test_lo_que_mando_rehacer_vuelve_aunque_traiga_la_misma_imagen(store: Store) -> None:
    piezas.marcar(store, True)
    _con_visuales(store, A, B)
    store.set("veredictos", A, {"tipo": "esta", "at": VISTA}, None)
    cuerpo = {"accion": "rehacer", "entrega": "2026-12-25T09:00:00Z", "comentario": "Falta algo"}
    resultados.cerrar(store, "T", cuerpo, ahora=datetime(2026, 12, 25, 9, 10, tzinfo=UTC))
    _otra_entrega(store, A)
    assert _feed(store)[0] == ["T"]


def test_aceptada_la_segunda_version_la_primera_no_vuelve_suelta(store: Store) -> None:
    piezas.marcar(store, True)
    _ensenada(store, A)
    _con_visuales(store, A)
    cuerpo = {"accion": "rehacer", "entrega": "2026-12-25T09:00:00Z", "comentario": "Otra"}
    resultados.cerrar(store, "T", cuerpo, ahora=AHORA)
    _otra_entrega(store, B)
    cuerpo = {"accion": "aceptar", "entrega": "2026-12-25T09:30:00Z"}
    resultados.cerrar(store, "T", cuerpo, ahora=AHORA)
    assert _feed(store) == ([], [])


def test_quitar_la_imagen_repetida_no_lee_fichas_de_mas_ni_se_cae(store: Store) -> None:
    piezas.marcar(store, True)
    _con_visuales(store, A)
    leidas: list[str] = []

    def ilegible(vid: str) -> dict[str, Any]:
        leidas.append(vid)
        raise UnicodeDecodeError("utf-8", b"x", 0, 1, "ficha rota")

    def en_carta(*ids: str, scope: str | None = None) -> set[str]:
        return resultados.imagenes_en_resultado(store, ilegible, set(ids), scope, set())

    assert en_carta(A, B) == {A} and leidas == []
    assert en_carta(B) == set() and leidas == []
    assert en_carta(A, scope="otro") == set()  # con ese filtro, su carta no se ve
    assert resultados.imagenes_en_resultado(store, None, {A}, None, set()) == {A}  # la voz
    _otra_entrega(store, A, B, C, D)
    assert en_carta(A, D) == {A} and leidas  # cuatro: la que no cabe sigue suelta


@pytest.mark.parametrize("vista", ["2026-12-25T08:45:00Z", "2026-12-25T09:05:00Z"])
@pytest.mark.parametrize(
    "algo_mas",
    [
        {"check": {"evidence": ["https://demo.example/"]}},  # ya se puede probar
        {"verdict": "parcial"},
        {"log": [{"at": "2026-12-25T08:50:00Z", "visuales": [A]}]},  # el 👍 fue a otra versión
    ],
)
def test_lo_valorado_a_medias_vuelve_si_la_entrega_trae_algo_mas(
    store: Store, algo_mas: dict[str, Any], vista: str
) -> None:
    store.set("veredictos", A, {"tipo": "esta", "at": vista}, None)
    extra = dict(algo_mas)
    log = extra.pop("log", None)
    entrega = {"at": "2026-12-25T09:00:00Z", "done": ["Hecho"], "visuales": [A], **extra}
    _entregada(store, "T", deliverable=entrega, **({"deliverableLog": log} if log else {}))
    # valorada después de entregarse, ya no hay nada nuevo que enseñar
    assert _feed(store)[0] == (["T"] if vista < entrega["at"] else [])


def test_lo_de_una_entrega_que_devolvio_otro_sigue_por_ver(store: Store) -> None:
    piezas.marcar(store, True)
    _ensenada(store, A)
    entrega = {"at": "2026-12-25T09:00:00Z", "done": ["Hecho"], "visuales": [B]}
    log = [{"at": "2026-12-25T08:50:00Z", "visuales": [A]}]  # la devolvió el revisor
    _entregada(store, "T", deliverable=entrega, deliverableLog=log)
    resultados.cerrar(store, "T", {"accion": "aceptar", "entrega": entrega["at"]}, ahora=AHORA)
    assert _feed(store) == ([], [A])


def test_la_llamada_lee_la_imagen_de_un_resultado(store: Store) -> None:
    """La voz no tiene carta «Resultado»: sin la imagen no diría nada de ese trabajo."""
    piezas.marcar(store, True)
    _ensenada(store, A)
    _con_visuales(store, A)
    assert [v["id"] for v in bandeja.items(store, None, AHORA)["visuales_por_juzgar"]] == [A]
    assert _feed(store) == (["T"], [])


def test_el_chat_de_la_persona_sabe_que_apunte_lo_que_no_acaba(
    store: Store, tmp_path: Path
) -> None:
    piezas.marcar(store, True)
    chat = {"scope": "demo"}
    assert resultados.regla(store, chat) == resultados.REGLA
    for otra in ({}, {**chat, "task": "A"}, {**chat, "auto": True}):
        assert resultados.regla(store, otra) is None, otra
    escrita = {**chat, "auto": True, "usuarioAt": "2026-12-25T09:00:00Z"}
    assert resultados.regla(store, escrita) == resultados.REGLA
    cfg = _mundo(tmp_path).nucleo.cfg
    assert resultados.REGLA in "".join(Registro([extension(cfg)]).reglas_siempre(store, chat))
