"""La guarda del propio repositorio (`.claude/hooks/guard_repo_publico.py`), con datos inventados."""

import json
import runpy
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
GUARDA = RAIZ / ".claude" / "hooks" / "guard_repo_publico.py"
evaluar = runpy.run_path(str(GUARDA))["evaluar"]


@pytest.fixture
def clon(tmp_path: Path) -> str:
    """Una copia de la guarda en un repo cuyo `origin` es un «público» de ejemplo."""
    repo = tmp_path / "herramienta"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    url = "https://github.com/cuenta-ejemplo/herramienta.git"
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", url], check=True)
    return str(repo)


@pytest.fixture
def guarda(clon: str, monkeypatch: pytest.MonkeyPatch):
    g = runpy.run_path(str(GUARDA))
    monkeypatch.setitem(g["publico"].__globals__, "RAIZ", Path(clon))
    return lambda orden, autor=lambda s, c: False: g["evaluar"](orden, clon, autor)


@pytest.mark.parametrize(
    "orden",
    [
        'gh pr create -t "arreglo" -b "falla en /home/ana/proyecto"',
        "gh issue comment 3 --body 'escribe a ana@" + "correo.es'",
        'gh pr comment 3 -b "$(cat notas.txt)"',
        "gh api repos/cuenta-ejemplo/herramienta/issues -f body=/Users/ana/x",
        "git push origin gh-pages",
        "cd . && sh -c 'git push -f origin HEAD:gh-pages'",
        "gh pr checkout 7",
        "git fetch origin pull/7/head",
    ],
)
def test_lo_que_no_debe_salir_ni_entrar(guarda, orden: str) -> None:
    """Si falla, un dato del equipo acaba publicado o el código de un extraño se ejecuta en él."""
    assert guarda(orden)


@pytest.mark.parametrize(
    "orden",
    [
        'gh pr create -t "arreglo" -b "ver ana@example.com y 1+a@users.noreply.github.com"',
        "gh pr view 3",
        "git push origin HEAD:main",
        "gh pr create -R otra/cosa -t x -b /home/ana/x",
    ],
)
def test_lo_normal_pasa(guarda, orden: str) -> None:
    """Si falla, la guarda estorba el trabajo diario."""
    assert guarda(orden) is None


def test_el_pr_propio_se_puede_bajar(guarda) -> None:
    """Si falla, quien mantiene el repo no puede bajar sus propios PR."""
    assert guarda("gh pr checkout 7", autor=lambda s, c: True) is None


def test_el_revisor_propio_tambien_manda(guarda, clon: str, tmp_path: Path) -> None:
    """Si falla, los nombres privados de la lista de cada uno se publican."""
    revisor = tmp_path / "revisor.py"
    revisor.write_text(
        "import sys, pathlib\nsys.exit('secreto' in pathlib.Path(sys.argv[-1]).read_text())\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", clon, "config", "revision.script", str(revisor)], check=True)
    assert guarda("gh pr comment 1 -b 'el cliente secreto'")


def test_el_hook_registrado_deniega() -> None:
    """Si falla, el fichero existe pero Claude Code no lo llama o no entiende su respuesta."""
    ajustes = json.loads((RAIZ / ".claude" / "settings.json").read_text("utf-8"))
    orden = ajustes["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    args = shlex.split(orden.replace("$CLAUDE_PROJECT_DIR", str(RAIZ)))
    llamada = {
        "tool_name": "Bash",
        "cwd": str(RAIZ),
        "tool_input": {"command": "gh pr comment 1 -b /home/ana/x"},
    }
    r = subprocess.run(
        [sys.executable, *args[1:]], input=json.dumps(llamada), capture_output=True, text=True
    )
    if not evaluar("git push origin gh-pages", str(RAIZ)):
        pytest.skip("copia sin `origin`: no hay repo público que proteger")
    assert '"deny"' in r.stdout, r.stderr
