"""SB-813: la tarea que crea una conversación con proyecto es de ese proyecto."""

import json
from pathlib import Path
from typing import Any

import pytest

from bandeja import cli_tablero
from bandeja.cli import main
from bandeja.store import Store


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Store:
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    monkeypatch.delenv("BANDEJA_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for variable in ("BANDEJA_SESSION", "BANDEJA_SESION", "BANDEJA_SCOPE"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(cli_tablero, "CGROUP", tmp_path / "cgroup")
    s = Store(tmp_path / "t.db")
    s.set("sessions", "web", {"scope": "web"}, None)
    s.set("sessions", "suelta", {"scope": ""}, None)
    return s


def _crear(store: Store, como: str, datos: dict[str, Any], tid: str = "A") -> dict[str, Any]:
    tarea = {"title": "Algo", "source": "usuario", "status": "frontier", **datos}
    if como == "set":
        orden = ["set", "--coll", "tasks", "--id", tid, "--data", json.dumps(tarea)]
    else:
        lote = [{"op": "set", "collection": "tasks", "doc_id": tid, "data": tarea}]
        orden = ["batch", "--data", json.dumps(lote)]
    assert main(["tablero", *orden]) == 0
    doc = store.get("tasks", tid)
    assert doc is not None
    return dict(doc["data"])


@pytest.mark.parametrize("como", ["set", "batch"])
@pytest.mark.parametrize("datos", [{}, {"project": "mi-carpeta"}, {"scope": None}])
def test_sin_scope_toma_el_de_la_conversacion(
    store: Store, monkeypatch: pytest.MonkeyPatch, como: str, datos: dict[str, Any]
) -> None:
    monkeypatch.setenv("BANDEJA_SESSION", "web")
    assert _crear(store, como, datos)["scope"] == "web"


@pytest.mark.parametrize("como", ["set", "batch"])
@pytest.mark.parametrize("scope", ["otro", ""])
def test_el_scope_que_se_dice_se_respeta(
    store: Store, monkeypatch: pytest.MonkeyPatch, como: str, scope: str
) -> None:
    monkeypatch.setenv("BANDEJA_SESSION", "web")
    assert _crear(store, como, {"scope": scope})["scope"] == scope


@pytest.mark.parametrize("sesion", ["suelta", "desconocida", None])
def test_sin_proyecto_sigue_siendo_para_todos(
    store: Store, monkeypatch: pytest.MonkeyPatch, sesion: str | None
) -> None:
    if sesion:
        monkeypatch.setenv("BANDEJA_SESSION", sesion)
    assert "scope" not in _crear(store, "set", {})


def test_reescribir_una_tarea_para_todos_no_la_mueve(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.set("tasks", "A", {"title": "Algo", "status": "frontier"}, None)
    monkeypatch.setenv("BANDEJA_SESSION", "web")
    lote = [
        {
            "op": "set",
            "collection": "tasks",
            "doc_id": "A",
            "data": {"title": "Otra"},
            "if_version": 1,
        }
    ]
    assert main(["tablero", "batch", "--data", json.dumps(lote)]) == 0
    doc = store.get("tasks", "A")
    assert doc is not None and "scope" not in doc["data"]
