"""Ninguna prueba abre las claves del equipo (`casa`): que la vigilancia funciona."""

import os
import subprocess
import sys
from pathlib import Path

import casa
import pytest

from bandeja import auth, codex, config, integraciones


@pytest.fixture
def registro(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Los intentos de estas pruebas van aparte: si no, las harían fallar a ellas."""
    ruta = str(tmp_path / "accesos")
    monkeypatch.setenv(casa.ACCESOS, ruta)
    return ruta


def test_abrir_una_clave_se_niega_y_se_apunta(registro: str) -> None:
    claves = [Path.home() / ".claude" / ".credentials.json", Path.home() / ".codex" / "auth.json"]
    claves += [Path(casa.real()) / ".ssh" / "id_ed25519", Path(casa.real()) / "repo" / ".env"]
    for ruta in claves:
        with pytest.raises(PermissionError):
            ruta.read_text()
    assert len(casa.accesos(registro)) == len(claves)


def test_tambien_en_los_python_que_lanza_una_prueba(registro: str) -> None:
    guion = "from pathlib import Path; (Path.home() / '.claude.json').read_text()"
    r = subprocess.run([sys.executable, "-c", guion], capture_output=True, text=True, check=False)
    assert r.returncode != 0 and "los tests no abren claves" in r.stderr
    assert casa.accesos(registro) == ["~/.claude.json"]


def test_las_rutas_de_la_carpeta_personal_caen_en_la_de_mentira(
    registro: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    casa_de_mentira = os.environ[casa.CASA]
    assert str(Path.home()) == casa_de_mentira != casa.real()
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    for ruta in (codex.casa(), config.dir_config()):
        assert ruta.is_relative_to(casa_de_mentira)
    for ruta in (auth.AUTH_POR_DEFECTO, integraciones.POR_DEFECTO):
        assert not ruta.is_relative_to(casa.real()) or ruta.is_relative_to(casa_de_mentira)
    assert not [t for t in casa.TOKENS if t in os.environ]
