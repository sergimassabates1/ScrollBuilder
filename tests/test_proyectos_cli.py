"""`bandeja proyectos` y lo que `objetivos cambiar` rechaza, desde una instalación limpia: dos
proyectos en `config.toml` y el tablero vacío."""

import json

import pytest

from bandeja.cli import main
from bandeja.store import Store


@pytest.fixture
def instalacion(tmp_path, monkeypatch):
    for var in ("BANDEJA_DB", "BANDEJA_SESSION", "BANDEJA_SCOPE"):
        monkeypatch.delenv(var, raising=False)
    config = tmp_path / "config.toml"
    config.write_text(
        f'data_dir = "{tmp_path / "datos"}"\n'
        f'[proyectos.pan]\nname = "Panadería"\nrepo = "{tmp_path}"\n'
        f'[proyectos.clases]\nname = "Clases"\nrepo = "{tmp_path}"\n'
    )
    monkeypatch.setenv("BANDEJA_CONFIG", str(config))
    return Store(tmp_path / "datos" / "tablero.db")


def _cambiar(goal, datos, version=None):
    orden = ["objetivos", "cambiar", "--id", goal, "--data", json.dumps(datos)]
    orden += ["--by", "yo", "--motivo", "prueba", "--origen", "persona"]
    return main(orden + (["--if-version", str(version)] if version else []))


def test_saca_solo_id_y_nombre(instalacion, capsys):
    assert main(["proyectos"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"id": "pan", "nombre": "Panadería"},
        {"id": "clases", "nombre": "Clases"},
    ]


def test_cambiar_rechaza_proyecto_y_fecha_que_no_existen(instalacion, capsys):
    nuevo = {"title": "Vender", "horizon": "semana"}
    assert _cambiar("a", {**nuevo, "scope": "panaderia"}) == 1
    assert "pan, clases" in capsys.readouterr().err
    assert _cambiar("a", {**nuevo, "scope": "pan", "due": "2026-13-99"}) == 1
    assert instalacion.list("goals") == []
    assert _cambiar("a", {**nuevo, "scope": "pan", "due": "2026-12-31"}) == 0


def test_el_de_un_proyecto_quitado_se_puede_cerrar(instalacion):
    datos = {"type": "goal", "scope": "viejo", "title": "Algo", "decidedBy": "yo"}
    instalacion.set("goals", "v", {**datos, "status": "activo", "due": "pronto"}, None)
    assert _cambiar("v", {"status": "abandonado"}, version=1) == 0
    assert _cambiar("v", {"scope": "otro"}, version=2) == 1
