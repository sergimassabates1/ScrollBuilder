"""Cuándo etiqueta `etiquetar.yml` según cómo salió `macos.yml`: se ejecuta su paso con `gh` falso."""

import os
import subprocess
import textwrap
from pathlib import Path

import pytest

_FLUJO = Path(__file__).parents[1] / ".github/workflows/etiquetar.yml"


def _git(cwd: Path, *args: str) -> str:
    quien = ["-c", "user.name=ci", "-c", "user.email=ci@example.com"]
    orden = ["git", *quien, *args]
    return subprocess.run(orden, cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.mark.parametrize(
    ("macs", "pasos", "etiqueta"),
    [
        ("", "0", True),  # aún no hay ninguna
        ("3 success", "0", True),
        ("3 cancelled", "0", True),  # sin máquina: no dice nada
        ("3 failure", "8", False),
        ("3 cancelled", "5", False),  # cortado a medias
    ],
)
def test_solo_un_mac_que_fallo_de_verdad_impide_etiquetar(
    tmp_path: Path, macs: str, pasos: str, etiqueta: bool
) -> None:
    paso = textwrap.dedent(_FLUJO.read_text().split("        run: |\n")[-1])
    origen, copia = tmp_path / "origen.git", tmp_path / "copia"
    _git(tmp_path, "init", "--bare", "-b", "main", str(origen))
    _git(tmp_path, "clone", str(origen), str(copia))
    (copia / "pyproject.toml").write_text('version = "1.2.3"\n')
    _git(copia, "add", ".")
    _git(copia, "commit", "-m", "uno")
    _git(copia, "push", "origin", "HEAD:main")

    gh = tmp_path / "bin/gh"
    gh.parent.mkdir()
    gh.write_text(f'#!/bin/sh\ncase "$2" in */jobs) echo {pasos};; *) echo "{macs}";; esac\n')
    gh.chmod(0o755)
    entorno = os.environ | {
        "PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}",
        "HAY_CLAVE": "true",
        "GITHUB_REPOSITORY": "ejemplo/demo",
    }
    hecho = subprocess.run(["bash", "-e", "-c", paso], cwd=copia, env=entorno, check=False)

    assert (hecho.returncode == 0) is etiqueta
    assert ("v1.2.3" in _git(origen, "tag")) is etiqueta
