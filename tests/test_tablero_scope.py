"""`bandeja tablero` reconoce una tarea automática también por su scope de systemd."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bandeja import cli_tablero, directivas
from bandeja.cli import main
from bandeja.store import Store


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Store:
    config = tmp_path / "config.toml"
    config.write_text('scopes_legado = ["antes-run-"]\n', encoding="utf-8")
    monkeypatch.setenv("BANDEJA_CONFIG", str(config))
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    for variable in ("BANDEJA_SESSION", "BANDEJA_SESION"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(cli_tablero, "CGROUP", tmp_path / "cgroup")
    s = Store(tmp_path / "t.db")
    s.set(
        "tasks", "V", {"scope": "web", "owner": "web", "area": "legal", "status": "frontier"}, None
    )
    veto = {"tipo": "veto", "scope": "web", "areas": ["legal"], "cita": "no"}
    directivas.crear(s, veto, datetime.now(UTC), "yo")
    s.set("sessions", "auto", {"launcher": True, "task": "T-1"}, None)
    s.set("sessions", "chat", {"task": None}, None)
    s.set("runs", "r-auto", {"session": "auto"}, None)
    s.set("runs", "r-chat", {"session": "chat"}, None)
    return s


def _en(tmp_path: Path, unidad: str) -> None:
    ruta = f"0::/user.slice/app.slice/{unidad}\n"
    (tmp_path / "cgroup").write_text(ruta, encoding="utf-8")


def _cambiar_area(store: Store) -> int:
    doc = store.get("tasks", "V")
    assert doc is not None
    base = ["tablero", "update", "--coll", "tasks", "--id", "V", "--if-version"]
    return main([*base, str(doc["version"]), "--data", json.dumps({"area": "tech"})])


@pytest.mark.parametrize(
    "unidad", ["bandeja-run-r-auto.scope", "antes-run-r-auto.scope", "bandeja-run-r-auto.scope/x"]
)
def test_sin_la_variable_el_scope_del_run_sigue_frenando(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unidad: str
) -> None:
    _en(tmp_path, unidad)
    assert _cambiar_area(store) == cli_tablero.INVALIDO
    # Tampoco diciendo que es la conversación de la persona
    monkeypatch.setenv("BANDEJA_SESSION", "chat")
    assert _cambiar_area(store) == cli_tablero.INVALIDO
    doc = store.get("tasks", "V")
    assert doc is not None and doc["data"]["area"] == "legal"


@pytest.mark.parametrize(
    "unidad",
    [
        "vte-spawn-1.scope",  # una terminal
        "bandeja-run-r-chat.scope",  # una conversación que abre la persona
        "bandeja-run-desconocido.scope",
        None,  # macOS: no hay cgroup
    ],
)
def test_la_persona_no_queda_mas_limitada(store: Store, tmp_path: Path, unidad: str | None) -> None:
    if unidad:
        _en(tmp_path, unidad)
    assert _cambiar_area(store) == 0


def test_el_scope_manda_sobre_la_variable_de_otra_automatica(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Desde el scope de una automática no se toca lo de otra diciendo que se es ella."""
    tarea = {"scope": "web", "owner": "web", "status": "frontier", "later": True}
    store.set("tasks", "B-1", tarea, None)
    store.set("sessions", "otra", {"launcher": True, "task": "B-1"}, None)
    _en(tmp_path, "bandeja-run-r-auto.scope")
    monkeypatch.setenv("BANDEJA_SESSION", "otra")
    cambio = json.dumps({"status": "running", "later": False})
    base = ["tablero", "update", "--coll", "tasks", "--id", "B-1", "--if-version", "1"]
    assert main([*base, "--data", cambio]) == cli_tablero.INVALIDO
    doc = store.get("tasks", "B-1")
    assert doc is not None and doc["data"] == tarea


@pytest.mark.parametrize(
    ("usuario_at", "sale"),
    [
        (None, cli_tablero.INVALIDO),  # nadie le ha escrito
        ("2027-01-01T09:00:00Z", cli_tablero.INVALIDO),  # escribió antes: el turno va solo
        ("2027-01-01T10:00:00Z", 0),  # contestó: este turno lo pidió la persona
    ],
)
def test_el_turno_que_pide_la_persona_cierra_lo_que_decidio(
    store: Store, tmp_path: Path, usuario_at: str | None, sale: int
) -> None:
    """Contestar «ciérralas» a una automática no puede acabar en «abre otro chat y pídelo»."""
    sesion = {"launcher": True, "task": "T-1", "usuarioAt": usuario_at}
    store.set("sessions", "auto", sesion, 1)
    run = {"session": "auto", "createdAt": "2027-01-01T10:00:00.250Z"}
    store.set("runs", "r-auto", run, 1)
    store.set("tasks", "B-1", {"scope": "web", "owner": "web", "status": "frontier"}, None)
    _en(tmp_path, "bandeja-run-r-auto.scope")
    base = ["tablero", "update", "--coll", "tasks", "--id", "B-1", "--if-version", "1"]
    assert main([*base, "--data", json.dumps({"status": "done"})]) == sale
    # Lo demás sigue siendo de una automática: no pone frenos
    freno = ["tablero", "set", "--coll", "directivas", "--id", "d", "--data", "{}"]
    assert main(freno) == cli_tablero.INVALIDO
