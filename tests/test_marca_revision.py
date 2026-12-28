"""`revision.yml`: cuándo arranca y el paso que marca el commit, con un `gh` falso."""

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "revision.yml"
SHA = "0123456789abcdef0123456789abcdef01234567"


def test_la_marca_pendiente_cuelga_del_ci() -> None:
    """Si el CI cambia de nombre o vuelve `pull_request_target` (bloqueado), no nace la marca."""
    texto = WORKFLOW.read_text(encoding="utf-8")
    ci = WORKFLOW.with_name("ci.yml").read_text(encoding="utf-8")
    nombre = next(x for x in ci.splitlines() if x.startswith("name: ")).removeprefix("name: ")
    assert f"  workflow_run:\n    workflows: [{nombre}]\n" in texto
    assert "\n  pull_request_target:" not in texto
    assert "\n  pull_request:\n" in ci


@pytest.mark.parametrize(
    ("linea", "verde"),
    [
        (f"APROBADO (revisión independiente, commit {SHA}).", True),
        (f"APROBADO {SHA}.", True),
        (f"APROBADO (revisión independiente, commit {SHA[:7]}).", False),
    ],
)
def test_marca_de_revision(tmp_path: Path, linea: str, verde: bool) -> None:
    """Si el punto final deja un PR aprobado parado, o un sha de 7 lo pone en verde."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("sin bash")
    paso = WORKFLOW.read_text(encoding="utf-8").split("name: marcar o desmarcar el commit")[1]
    guion = textwrap.dedent(paso.split("run: |\n")[1])
    gh = tmp_path / "gh"
    gh.write_text(
        f'#!/bin/sh\ncase "$2" in */pulls/*) echo {SHA} ;; *) echo "$*" >> "$LOG" ;; esac\n'
    )
    gh.chmod(0o755)
    log = tmp_path / "log"
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "LOG": str(log),
        "BODY": f"{linea}\r\nsin hallazgos",
        "PR": "1",
        "GITHUB_REPOSITORY": "ana/notas",
    }
    subprocess.run([bash, "-e", "-c", guion], env=env, check=False, capture_output=True)
    assert ("state=success" in (log.read_text() if log.exists() else "")) is verde
