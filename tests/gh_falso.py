"""Un `gh` de mentira en el PATH: contesta como GitHub, apunta cada llamada y nunca sale a la red."""

import os
import sys
from pathlib import Path

import pytest

from bandeja import github_estado

# `conftest.py` la sustituye para que ningún test llame a GitHub: aquí el `gh` es el de mentira.
EJECUTAR = github_estado.ejecutar

SCRIPT = r"""
import json, pathlib, sys
aqui = pathlib.Path(__file__).parent
a = sys.argv[1:]
with (aqui / "llamadas.txt").open("a") as f:
    f.write(" ".join(a) + "\n")
fallo = aqui / "fallo"
if fallo.exists():
    codigo, texto = fallo.read_text().split(" ", 1)
    sys.stderr.write(texto + "\n")
    sys.exit(int(codigo))
ruta = a[1]
def run(n, estado, rama):
    return {"id": n, "status": estado, "conclusion": "success" if estado == "completed" else None,
            "head_branch": rama, "name": "CI", "created_at": "2026-12-01T10:00:00Z",
            "html_url": f"https://github.com/ejemplo/demo/actions/runs/{n}"}
def job(n, estado="completed", res="success"):
    return {"name": n, "status": estado, "conclusion": res, "steps": [1],
            "html_url": "https://github.com/ejemplo/demo/actions/runs/1"}
if ruta.endswith("/actions/runners"):
    if (aqui / "sin_admin").exists():
        sys.stderr.write("gh: Resource not accessible by personal access token (HTTP 403)\n")
        sys.exit(1)
    out = {"runners": [{"name": "equipo-1", "status": "online", "busy": True},
                       {"name": "equipo-2", "status": "online", "busy": False},
                       {"name": "equipo-3", "status": "offline", "busy": False}]}
elif "/actions/runs?status=" in ruta:
    lista = []
    if "status=in_progress" in ruta:
        lista = [run(10, "in_progress", "feat/una-rama-con-un-nombre-bastante-largo")]
    if (aqui / "mucho").exists() and "status=in_progress" in ruta:
        lista = [run(100 + n, "in_progress", f"feat/{n}") for n in range(6)]
        out = {"total_count": 15, "workflow_runs": lista}
    else:
        out = {"total_count": len(lista), "workflow_runs": lista}
elif "/jobs?" in ruta:
    if "/10/jobs" in ruta:
        out = {"jobs": [job("tests", "in_progress", None), job("estilo", "queued", None)]}
    else:
        out = {"jobs": [job("tests"), job("estilo", res="failure")]}
    if (aqui / "mucho").exists():  # más trabajos de los que caben en la página
        out["total_count"] = 145
elif "/workflows?" in ruta:
    out = {"workflows": [
        {"name": "CI", "state": "active", "path": ".github/workflows/ci.yml"},
        {"name": "Apagado", "state": "disabled_manually", "path": ".github/workflows/no.yml"},
        {"name": "Dependabot", "state": "active", "path": "dynamic/dependabot"},
    ]}
    if (aqui / "mucho").exists():
        out["workflows"] += [{"name": f"Flujo {n:02}", "state": "active",
                              "path": f".github/workflows/f{n}.yml"} for n in range(19)]
else:
    ultimo = run(1, "completed", "main")
    if (aqui / "mucho").exists():
        ultimo["conclusion"] = "failure"
    out = {"workflow_runs": [ultimo]}
print(json.dumps(out))
"""


class GhFalso:
    def __init__(self, carpeta: Path) -> None:
        self.carpeta = carpeta

    @property
    def llamadas(self) -> list[str]:
        f = self.carpeta / "llamadas.txt"
        return f.read_text().splitlines() if f.exists() else []

    def fallar(self, codigo: int, texto: str) -> None:
        (self.carpeta / "fallo").write_text(f"{codigo} {texto}")


def poner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GhFalso:
    carpeta = tmp_path / "bin"
    carpeta.mkdir()
    gh = carpeta / "gh"
    gh.write_text(f"#!{sys.executable}\n{SCRIPT}")
    gh.chmod(0o755)
    monkeypatch.setattr(github_estado, "ejecutar", EJECUTAR)
    monkeypatch.setenv("PATH", f"{carpeta}{os.pathsep}{os.environ['PATH']}")
    return GhFalso(carpeta)
