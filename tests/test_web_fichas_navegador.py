"""Instalación limpia: un proyecto sale en las vistas sin que nadie haya escrito en el tablero.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.config import cargar_config
from bandeja.store import Store

pytestmark = requiere_playwright


def test_proyecto_anadido_por_la_web(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    casa = tmp_path / "casa"
    for carpeta in ("demo", "web"):
        (casa / carpeta).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(casa))
    ruta = tmp_path / "config.toml"
    ruta.write_text(
        f'data_dir = "{tmp_path / "datos"}"\nauth_path = "{tmp_path / "auth.json"}"\n'
        f'adjuntos_dir = "{tmp_path / "a"}"\nvisuales_dir = "{tmp_path / "v"}"\n'
        f'[proyectos.demo]\nrepo = "{casa / "demo"}"\nname = "Demo"\n',
        encoding="utf-8",
    )
    store = Store(tmp_path / "t.db")
    for tid, sid in (("T-1", "demo"), ("T-2", "mi-web")):
        store.set(
            "tasks",
            tid,
            {"title": f"Tarea {tid}", "scope": sid, "status": "frontier", "due": "2099-01-05"},
            None,
        )
    cfg = cargar_config(ruta)
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg, config_ruta=ruta) as url:
        res: dict[str, Any] = guion(
            "fichas_navegador.js", url, carpeta_capturas(tmp_path), timeout=90
        )
    assert res["errores"] == [] and res["alta"] == 200
    assert [t.strip() for t in res["proyectos"]] == ["Demo", "Mi web"]
    assert res["titulo"] == "Mi web"
    assert res["etiquetas"] == []  # un proyecto sin tipo no dice «Personal»
    assert [t.strip() for t in res["cronograma"]] == ["Mi web"]
    assert [t.strip() for t in res["filtros"]] == ["Todos", "Demo", "Mi web"]
