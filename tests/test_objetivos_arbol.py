"""El árbol de objetivos del paquete: lo de antes se sigue leyendo y lo de la persona no lo mueve una
tarea automática."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from navegador import CLAVE, USUARIO, WEB, RunnerFalso, config
from starlette.testclient import TestClient

from bandeja import (
    cli_tablero,
    mazo_ext,
    objetivos,
    objetivos_cambiar,
    objetivos_ext,
    objetivos_momento,
    objetivos_vista,
)
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.extensiones import Registro
from bandeja.store import Store

AHORA = datetime(2026, 6, 16, 12, tzinfo=UTC)


def test_los_objetivos_simples_de_antes_se_leen_y_admiten_hijos(tmp_path: Path) -> None:
    """Quien ya tenía mes y semana (sin `decidedBy` ni `log`) no pierde nada al actualizar."""
    store = Store(tmp_path / "t.db")
    viejo = {"scope": "demo", "type": "goal", "status": "activo", "order": 1}
    store.set("goals", "mes", {**viejo, "title": "Vender 10", "horizon": "mes"}, None)
    store.set("goals", "sem", {**viejo, "title": "Web", "horizon": "semana", "parent": "mes"}, None)
    store.set("tasks", "T-1", {"scope": "demo", "status": "done", "goal": "sem"}, None)

    dia = objetivos.crear(store, "demo", "Publicar", "dia", "sem")

    por_id = {o["id"]: o for o in objetivos.arbol(store, "demo")["objetivos"]}
    assert set(por_id) == {"mes", "sem", dia}
    assert (por_id["mes"]["hechas"], por_id["mes"]["total"]) == (1, 1)
    (emp,) = objetivos_vista.vista(store, AHORA, nombres={"demo": "Demo"})["empresas"]
    assert emp["ahora"] and emp["mes"]["id"] == "mes"


# Como los guardaba la versión 0.8.0: sin `decidedBy` ni `log`.
SIMPLE = {"scope": "demo", "type": "goal", "title": "Vender 10", "horizon": "mes", "order": 1}


@pytest.mark.parametrize("duenyo", [{}, {"decidedBy": "coo"}], ids=["de-la-persona", "de-otro"])
@pytest.mark.parametrize(
    "write",
    [
        {"op": "update", "data": {"title": "Otra meta"}},
        {"op": "update", "data": {"status": "abandonado"}},
        {"op": "update", "data": {"decidedBy": "cto"}},
        {"op": "delete"},
    ],
    ids=["renombrar", "abandonar", "quedarselo", "borrar"],
)
def test_una_tarea_automatica_no_toca_objetivos_que_no_propuso(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    duenyo: dict[str, str],
    write: dict[str, object],
) -> None:
    store = Store(tmp_path / "t.db")
    store.set("goals", "mes", {**SIMPLE, **duenyo, "horizon": "semana"}, None)
    store.set("sessions", "auto", {"launcher": True, "task": "A-1"}, None)
    monkeypatch.setattr(cli_tablero, "_automatica", lambda s: s.get("sessions", "auto"))

    with pytest.raises((ValueError, objetivos_cambiar.NoPermitido)):
        cli_tablero._comprobar_manos(store, [{**write, "collection": "goals", "doc_id": "mes"}])


def _con_carta(tmp_path: Path, **tarea: object) -> tuple[Store, str]:
    """Un store con una pregunta de tarea y otra de conversación sobre la misma tarea."""
    store = Store(tmp_path / "t.db")
    pregunta = {"text": "¿Seguimos?", "to": "yo", "options": ["A) Sí", "B) No"]}
    base = {"scope": "demo", "owner": "yo", "status": "blocked-question", "question": pregunta}
    store.set("tasks", "A-1", {**base, **tarea}, None)
    return store, "A-1"


def _aparta(store: Store, tarea: str) -> dict[str, object]:
    carta = {"key": "c:1", "scope": "demo", "task": tarea, "questions": []}
    store.set(
        objetivos_momento.COLECCION,
        "m",
        {"key": "c:1", "aunNo": {"at": "2026-06-16T11:00:00Z"}},
        None,
    )
    return objetivos_momento.apartar(store, {"preguntas_chat": [carta]}, AHORA)


def test_el_orden_entre_objetivos_no_esconde_ninguna_carta(tmp_path: Path) -> None:
    """Solo la persona aparta: que un objetivo espere a otro no quita nada del Feed."""
    store, tarea = _con_carta(tmp_path, goal="despues")
    store.set("goals", "antes", {**SIMPLE, "horizon": "semana"}, None)
    store.set("goals", "despues", {**SIMPLE, "horizon": "semana", "dependsOn": ["antes"]}, None)
    items = {"preguntas": [{"key": "t:1", "scope": "demo", "id": tarea}]}

    out = objetivos_momento.apartar(store, items, AHORA)

    assert [x["key"] for x in out["preguntas"]] == ["t:1"] and out["para_despues"] == []


@pytest.mark.parametrize(
    "tarea", [{"area": "legal"}, {"due": "2026-06-17"}], ids=["area-legal", "vence-manana"]
)
def test_una_conversacion_hereda_lo_legal_y_la_fecha_de_su_tarea(
    tmp_path: Path, tarea: dict[str, str]
) -> None:
    """La carta de conversación no dice su área ni su fecha: esconderla dejaría pasar el plazo."""
    store, tid = _con_carta(tmp_path, **tarea)
    out = _aparta(store, tid)
    assert len(out["preguntas_chat"]) == 1 and "puedeApartar" not in out["preguntas_chat"][0]


def test_lo_apartado_vuelve_antes_de_la_fecha_de_su_tarea(tmp_path: Path) -> None:
    store, tid = _con_carta(tmp_path, due="2026-06-25")
    (apartada,) = _aparta(store, tid)["para_despues"]
    assert apartada["momento"]["hasta"] == "2026-06-22T23:59:00Z"  # no los 14 días


def test_aun_no_toca_aparta_una_carta_y_verla_ya_la_devuelve(tmp_path: Path) -> None:
    """Si apartar perdiera la carta, la persona dejaría de ver algo que espera su respuesta."""
    cfg = config(tmp_path).model_copy(
        update={"extensiones": ["bandeja.mazo_ext:extension", "bandeja.objetivos_ext:extension"]}
    )
    store = Store(tmp_path / "t.db")
    objetivos.crear(store, "demo", "Vender 10", "mes")
    pregunta = {"text": "¿Qué color?", "to": "yo", "options": ["A) Rojo", "B) Azul"]}
    store.set(
        "tasks",
        "A-1",
        {"scope": "demo", "owner": "yo", "status": "blocked-question", "question": pregunta},
        None,
    )
    crear_usuario(tmp_path / "auth.json", USUARIO, CLAVE)
    app = crear_app(
        store,
        RunnerFalso(store),
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=WEB,
        usuario=USUARIO,
        registro=Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)]),
    )
    c = TestClient(app, base_url="https://127.0.0.1")
    csrf = c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).json()["csrf"]
    (carta,) = c.get("/api/bandeja").json()["preguntas"]
    assert carta["puedeApartar"]

    def pedir(ruta: str, **extra: str) -> dict[str, list[dict[str, object]]]:
        r = c.post(ruta, json={"key": carta["key"], **extra}, headers={"x-csrf": csrf})
        assert r.status_code == 200, r.text
        return c.get("/api/bandeja").json()

    largo = "porqué " * 1000
    b = pedir("/api/mazo/aun-no", nota=largo)
    assert b["preguntas"] == [] and [x["key"] for x in b["para_despues"]] == [carta["key"]]
    assert b["para_despues"][0]["momento"]["nota"] == " ".join(largo.split())
    assert [x["key"] for x in pedir("/api/mazo/ya")["preguntas"]] == [carta["key"]]
