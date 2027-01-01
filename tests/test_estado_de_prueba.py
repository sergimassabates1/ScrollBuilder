"""Dos bandejas del mismo usuario (la de verdad y una de prueba) no se tocan los ficheros: la
instalada se queda la carpeta de estado y la de prueba va aparte."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from bandeja import config, modelos
from bandeja.config import Config
from bandeja.runner import Runner
from bandeja.store import Store


@pytest.fixture(autouse=True)
def _carpetas(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "datos"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "estado"))


def _viejo(ruta: Path) -> None:
    antes = time.time() - 30 * 24 * 3600
    os.utime(ruta, (antes, antes))


def _arrancar(data_dir: Path) -> tuple[Config, Runner, Store]:
    cfg = Config.model_validate({"data_dir": str(data_dir)})
    data_dir.mkdir(parents=True, exist_ok=True)
    store = Store(cfg.store_path)
    return cfg, Runner(store, cfg), store


def _declarar(data_dir: Path, ruta: Path | None = None) -> Path:
    ruta = ruta or config.dir_config() / "config.toml"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(f'data_dir = "{data_dir}"\n')
    return ruta


@pytest.fixture(autouse=True)
def _sin_config_de_otro_test(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))


# Los tres casos: el de verdad con los datos de serie; con `data_dir` propio y además un tablero de
# serie; y con `data_dir` propio a secas.
CASOS = [("serie", False), ("propio", True), ("propio", False)]


@pytest.mark.parametrize(("donde", "tablero_de_serie"), CASOS)
def test_el_de_prueba_no_toca_al_real(tmp_path: Path, donde: str, tablero_de_serie: bool) -> None:
    datos = config.dir_datos() if donde == "serie" else tmp_path / "mios"
    if donde == "propio":
        _declarar(datos)
    if donde == "serie" or tablero_de_serie:
        config.dir_datos().mkdir(parents=True)
        Store(config.dir_datos() / "tablero.db")
    estado = config.dir_estado()
    log = estado / "runs" / "del-real.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text("{}\n")
    plugin = estado / "plugin-web"
    plugin.mkdir()
    _viejo(log)
    _viejo(plugin)

    # La prueba arranca antes que el real (código nuevo sin instalar todavía).
    cfg_prueba, prueba, store = _arrancar(tmp_path / "prueba")
    modelos.podar_plugins(store, prueba.runs_dir.parent / "plugin")
    prueba.limpiar_logs()
    _, real, _ = _arrancar(datos)

    assert log.is_file() and plugin.is_dir()
    assert real.runs_dir == estado / "runs"  # el real no se muda
    assert prueba.runs_dir.parent != real.runs_dir.parent
    assert prueba.estado_opencode() != real.estado_opencode()
    assert _arrancar(tmp_path / "prueba")[0].runs == cfg_prueba.runs


def test_manda_la_config_del_servicio(tmp_path: Path, monkeypatch) -> None:
    """Instalada con `--config` en otro sitio y con un `config.toml` viejo en el de serie."""
    servicio = _declarar(tmp_path / "mios", tmp_path / "otra" / "bandeja.toml")
    _declarar(tmp_path / "viejos")
    monkeypatch.setattr(config, "_config_del_servicio", lambda: servicio)
    assert Config.model_validate({"data_dir": str(tmp_path / "mios")}).runs == (
        config.dir_estado() / "runs"
    )
    otra = Config.model_validate({"data_dir": str(tmp_path / "viejos")}).runs
    assert otra.parent.name.startswith("instalacion-")


def test_sin_nada_instalado_nadie_se_muda(tmp_path: Path) -> None:
    cfg = Config.model_validate({"data_dir": str(tmp_path / "mios")})
    assert cfg.runs == config.dir_estado() / "runs"


@pytest.mark.parametrize("texto", ["data_dir = [", "data_dir = 3"])
def test_una_config_instalada_rota_no_impide_cargar(tmp_path: Path, texto: str) -> None:
    ruta = config.dir_config() / "config.toml"
    ruta.parent.mkdir(parents=True)
    ruta.write_text(texto)
    cfg = Config.model_validate({"data_dir": str(tmp_path / "mios")})
    assert cfg.runs == config.dir_estado() / "runs"
