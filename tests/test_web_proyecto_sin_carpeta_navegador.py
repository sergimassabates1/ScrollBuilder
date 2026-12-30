"""Un proyecto creado en otro sitio sale en el selector sin recargar y se le pone carpeta al tocarlo.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import subprocess
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    dar_de_alta,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja.config import Config
from bandeja.store import Store

pytestmark = requiere_playwright

NOMBRES = ["Tienda", "Blog", "App", "Taller"]


@pytest.mark.parametrize("ancho", [1280, 375])
def test_sale_sin_recargar_y_se_le_pone_carpeta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    """Si se rompe, un proyecto recién creado no se puede elegir para conversar."""
    casa = tmp_path / "casa"
    repos = [casa / "proyectos" / n for n in ("otra-cosa", "club-lectura")]
    for repo in repos:
        repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.setenv("HOME", str(casa))
    datos = config(tmp_path).model_dump()
    datos["data_dir"] = tmp_path / "datos"  # los datos, fuera de las carpetas que se ofrecen
    datos["scopes"] = {f"p{i}": {"repo": str(tmp_path), "name": n} for i, n in enumerate(NOMBRES)}
    ruta = tmp_path / "config.toml"
    ruta.write_text("")
    store = Store(tmp_path / "t.db")
    dar_de_alta(store, list(datos["scopes"]), "2025-01-01T00:00:00Z")
    carpeta = carpeta_capturas(tmp_path)
    senal = carpeta / "llega"
    senal.unlink(missing_ok=True)
    fin = threading.Event()

    def llega() -> None:
        while not fin.wait(0.1):
            if senal.exists():
                store.set("scopes", "club", {"name": "Club de Lectura", "prefix": "CL"}, None)
                return

    hilo = threading.Thread(target=llega)
    hilo.start()
    cfg = Config.model_validate(datos)
    try:
        with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg, config_ruta=ruta) as url:
            res = guion(
                "proyecto_sin_carpeta_navegador.js", url, carpeta, timeout=90, extra=[str(ancho)]
            )
    finally:
        fin.set()
        hilo.join(5)
    assert res["errores"] == []
    assert res["antes"] == NOMBRES[:3]
    assert res["despues"][0] == "Club de Lectura"
    assert res["titulo"] == "¿Dónde trabaja «Club de Lectura»?"
    assert "Club lectura" in res["primera"]
    assert res["trasCerrar"] == ["Tienda"]  # sin carpeta no se elige
    assert res["elegido"] == ["Club de Lectura"]
    assert res["texto"] == "lo que iba a pedir"
    assert res["envio"] == "club"
    assert (casa / "Club de Lectura").is_dir()


@pytest.mark.parametrize("ancho", [1280, 375])
def test_boton_en_directo_y_en_ajustes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    """Si se rompe, a un proyecto sin carpeta no se le puede poner desde donde se ve que le falta."""
    casa = tmp_path / "casa"
    casa.mkdir()
    monkeypatch.setenv("HOME", str(casa))
    datos = config(tmp_path).model_dump()
    datos["data_dir"] = tmp_path / "datos"
    datos["scopes"] = {"p0": {"repo": str(tmp_path), "name": "Tienda"}}
    ruta = tmp_path / "config.toml"
    ruta.write_text("")
    store = Store(tmp_path / "t.db")
    dar_de_alta(store, ["p0"], "2025-01-01T00:00:00Z")
    store.set("scopes", "club", {"name": "Club de Lectura"}, None)
    store.set("scopes", "coro", {"name": "Coro"}, None)
    store.set("scopes", "viejo", {"name": "Viejo", "cerrada": True}, None)
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    semana = {"at": ahora, "windows": {"seven_day": {"utilization": 0.2}}}
    store.set("uso", "claude", semana, None)
    carpeta = carpeta_capturas(tmp_path)
    cfg = Config.model_validate(datos)
    senal = carpeta / "llega-ajustes"
    senal.unlink(missing_ok=True)
    fin = threading.Event()

    def llega() -> None:
        while not fin.wait(0.1):
            if senal.exists():
                store.set("scopes", "huerto", {"name": "Huerto"}, None)
                return

    hilo = threading.Thread(target=llega)
    hilo.start()
    try:
        with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg, config_ruta=ruta) as url:
            res = guion(
                "ponerle_carpeta_navegador.js", url, carpeta, timeout=90, extra=[str(ancho)]
            )
    finally:
        fin.set()
        hilo.join(5)
    assert res["errores"] == [] and res["desborda"] is False
    assert res["directo"] == 0 and res["ajustes"] == 0  # hecho, el botón se va
    assert res["cerrado"] == 0  # a uno cerrado no se le ofrece
    assert res["focos"] == ["club", "BODY no"]  # el foco no se pierde al terminar
    assert res["llega"] == 1 and res["desdeDirecto"] == 0  # Ajustes, al día sin recargar
    assert {"club", "coro"} <= set(cfg.scopes)  # el mismo id: sus tareas y su límite siguen
