"""Ajustes, Comprobaciones, «En este ordenador», en un navegador real y con un `npm` de mentira.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import json
import os
from pathlib import Path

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

NPM = '#!/bin/sh\n[ "$1" = run ] || exit 0\nexec sh "./$2.sh"\n'


@pytest.mark.parametrize("ancho", [390, 1280])
def test_se_pulsa_y_dice_en_una_frase_como_esta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    """Si quien no programa pulsa y no sabe si su proyecto funciona, qué falla o si sigue en ello."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/npm").write_text(NPM)
    (tmp_path / "bin/npm").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    cfg = config(tmp_path)
    demo = cfg.scopes.pop("demo")
    roto = "sleep 2\necho 'El total del carrito no cuadra: 12 y no 10'\nexit 1\n"
    for sid, nombre, test in (
        ("tienda", "Mi tienda", "exit 0\n"),
        ("club", "Club de lectura", roto),
    ):
        repo = tmp_path / sid
        repo.mkdir()
        (repo / "package.json").write_text(json.dumps({"scripts": {"test": "x", "build": "x"}}))
        (repo / "test.sh").write_text(test)
        (repo / "build.sh").write_text("exit 0\n")
        git = f"git -C {repo} -c user.name=Ana -c user.email=ana@example.com"
        assert os.system(f"{git} init -q && {git} add -A && {git} commit -qm uno") == 0
        cfg.scopes[sid] = demo.model_copy(update={"repo": repo, "name": nombre})
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        r = guion(
            "ajustes_comprobar_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho)],
        )
    assert r["errores"] == [] and r["desborda"] <= 0
    assert r["plegado"] and "El total del carrito no cuadra" in r["detalle"]
    assert r["abierto"]  # cambiar el interruptor no pliega lo que se está leyendo
