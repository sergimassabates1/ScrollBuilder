"""Ajustes, «Comprobaciones (CI)», en un navegador real y con un `gh` de mentira.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import subprocess
from pathlib import Path

import gh_falso
import pytest
from navegador import (
    USUARIO,
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_cada_proyecto_ensena_lo_suyo_y_nada_se_pide_sin_mirar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    for nombre, origen in (("local", None), ("web", "git@github.com:ejemplo/demo.git")):
        (tmp_path / nombre).mkdir()
        subprocess.run(["git", "-C", str(tmp_path / nombre), "init", "-q"], check=True)
        if origen:
            git = ["git", "-C", str(tmp_path / nombre), "remote", "add", "origin", origen]
            subprocess.run(git, check=True)
    demo = cfg.scopes.pop("demo")
    cfg.scopes["local"] = demo.model_copy(update={"repo": tmp_path / "local", "name": "Sin GitHub"})
    cfg.scopes["web"] = demo.model_copy(update={"repo": tmp_path / "web", "name": "Mi web"})
    gh = gh_falso.poner(tmp_path, monkeypatch)
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        r = guion(
            "ajustes_ci_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho)],
        )
    assert r["errores"] == []
    # ni antes de abrir Ajustes ni con el panel fuera de la pantalla
    assert r["antesDeAbrir"] == 0 and r["debajo"] and r["sinVerlo"] == 0 and gh.llamadas
    # sin GitHub no falta nada: se comprueba en este ordenador
    assert "En este ordenador".upper() in r["sinRepo"].upper()
    assert "GitHub" not in r["sinRepo"].replace("Sin GitHub", "")
    for trozo in ("equipo-1", "corriendo", "estilo", "Falló", "Última terminada"):
        assert trozo in r["texto"]
    assert r["desborda"] <= 0
    # de GitHub, solo lectura: nada que relance o cancele
    assert set(r["botones"]) == {"Sin GitHub", "Mi web", "Actualizar", "Comprobar ahora"}
