"""La pestaña «Terminal» en un navegador real: teclear, ver el resultado, recargar y cerrar.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta. Servidor real con uvicorn y una shell de
verdad en un directorio temporal."""

from pathlib import Path

import pytest
from navegador import carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.store import Store
from bandeja.terminal import extension

pytestmark = requiere_playwright


def test_terminal_en_el_navegador(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHELL", "/bin/bash")
    ext = extension()
    with servidor(tmp_path, Store(tmp_path / "t.db"), registro=Registro([ext])) as url:
        r = guion("terminal_navegador.js", url, carpeta_capturas(tmp_path))
    assert r["errores"] == []
    assert r["ejecuta"], "lo que se teclea se ejecuta y se ve"
    assert r["pestanas"] == 1
    lineas = r["ultimo"].splitlines()
    assert lineas[0].endswith("echo uno; echo dos") and lineas[1:] == ["uno", "dos"], r["ultimo"]
    assert "calculado=42" in r["todo"] and "dos" in r["todo"]
    assert r["seleccionable"] == "text" and r["panelCerrado"]
    assert r["recupera"] and r["tras"] == 1, "recargar la página recupera la terminal viva"
    assert r["cerrada"] == 1
    assert (
        r["notaTerminal"] == "La terminal solo se abre por Tailscale"
    )  # en «Más», junto a la entrada
