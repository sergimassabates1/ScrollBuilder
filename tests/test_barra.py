"""Qué barra trae una instalación (SB-650): la nueva la sencilla; la que ya se usaba, la de siempre hasta un sí."""

from pathlib import Path

from navegador import CLAVE, USUARIO, WEB, RunnerFalso, config
from starlette.testclient import TestClient

from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.store import Store


def _barra(tmp_path: Path, store: Store) -> dict[str, object]:
    crear_usuario(tmp_path / "auth.json", USUARIO, CLAVE)
    crear_app(
        store, RunnerFalso(store), Auth(tmp_path / "auth.json"), config(tmp_path), static_dir=WEB
    )
    doc = store.get("config", "barra")
    assert doc
    return doc["data"]


def test_una_instalacion_nueva_trae_la_sencilla_y_una_usada_no_cambia_sin_un_si(
    tmp_path: Path,
) -> None:
    """Si a quien ya la usaba le cambia la barra al actualizar, o un reinicio pisa su elección."""
    nueva, usada = Store(tmp_path / "n.db"), Store(tmp_path / "u.db")
    usada.set("sessions", "s1", {"scope": "demo", "title": "Hola"}, None)
    assert _barra(tmp_path, nueva) == {"simple": True, "ofrecer": False}
    assert _barra(tmp_path, usada) == {"simple": False, "ofrecer": True}
    usada.set("config", "barra", {"simple": True, "ofrecer": False}, 1)
    assert _barra(tmp_path, usada) == {"simple": True, "ofrecer": False}


def test_elegir_cierra_la_oferta_y_pide_sesion(tmp_path: Path) -> None:
    """Si el post de la barra vuelve después de elegir, o cualquiera sin sesión la cambia."""
    store = Store(tmp_path / "t.db")
    store.set("tasks", "PRJ-1", {"scope": "demo", "status": "frontier", "title": "x"}, None)
    crear_usuario(tmp_path / "auth.json", USUARIO, CLAVE)
    app = crear_app(
        store, RunnerFalso(store), Auth(tmp_path / "auth.json"), config(tmp_path), static_dir=WEB
    )
    with TestClient(app, base_url="http://localhost") as c:
        assert c.post("/api/barra", json={"simple": True}).status_code in (401, 403)
