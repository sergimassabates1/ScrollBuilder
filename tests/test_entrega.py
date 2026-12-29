"""`entrega.py`: qué falta para que un cambio esté en producción, sobre un git de verdad."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

RAIZ = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("entrega", RAIZ / "entrega.py")
assert _spec and _spec.loader
entrega = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(entrega)

FICHERO = "src/bandeja/a.py"


def git(carpeta: Path, *args: str) -> str:
    identidad = ("-c", "user.name=Ana", "-c", "user.email=ana@example.com")
    r = subprocess.run(
        ["git", *identidad, *args], cwd=carpeta, check=True, capture_output=True, text=True
    )
    return r.stdout.strip()


class Mundo:
    """Un repo con su `origin`, el PR que contestaría `gh` y la carpeta de lo instalado."""

    def __init__(self, tmp: Path) -> None:
        self.repo, self.paquete = tmp / "repo", tmp / "instalado"
        self.pr: dict[str, Any] | None = None
        self.permiso = "READ"  # quien mira: `ADMIN` es quien mantiene el repo
        self.bateria: dict[str, str] = {}  # estado `ci-local` de cada commit
        git(tmp, "init", "-q", "--bare", "-b", "main", "origin.git")
        git(tmp, "clone", "-q", "origin.git", "repo")
        git(self.repo, "checkout", "-q", "-b", "main")
        self.escribir("uno\n")
        git(self.repo, "push", "-q", "origin", "main")
        self.paquete.mkdir()
        (self.paquete / "a.py").write_text("uno\n")

    def escribir(self, texto: str, commit: bool = True) -> None:
        ruta = self.repo / FICHERO
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(texto)
        if commit:
            git(self.repo, "add", ".")
            git(self.repo, "commit", "-qm", "cambio")

    def abrir_pr(self, **campos: Any) -> str:
        sha = git(self.repo, "rev-parse", "HEAD")
        self.pr = {
            "number": 7, "state": "OPEN", "baseRefName": "main", "headRefOid": sha, "mergeable": "MERGEABLE",
            "mergeCommit": None, "statusCheckRollup": [], "comments": [], **campos,
        }  # fmt: skip
        return sha

    def fusionar(self) -> None:
        rama = git(self.repo, "branch", "--show-current")
        sha = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "PR", rama)
        git(self.repo, "push", "-q", "origin", "main")
        fusion = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", rama)
        self.abrir_pr(state="MERGED", headRefOid=sha, mergeCommit={"oid": fusion})


@pytest.fixture
def mundo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mundo:
    m = Mundo(tmp_path)
    real = entrega.orden

    def orden(*args: str) -> str | None:
        if args[:2] == ("gh", "api"):
            return m.bateria.get(args[2].split("/")[-2], "")
        if args[:3] == ("gh", "repo", "view"):
            return json.dumps({"url": entrega.REPO, "viewerPermission": m.permiso})
        if args[0] == "gh":
            return json.dumps(m.pr) if m.pr else None
        return None if args[0] == "systemctl" else real(*args)

    monkeypatch.chdir(m.repo)
    monkeypatch.setattr(entrega, "orden", orden)
    monkeypatch.setattr(entrega, "instalado", lambda: m.paquete)
    monkeypatch.setattr(entrega.sys, "argv", ["entrega.py"])
    return m


def _paso(capsys: pytest.CaptureFixture[str], codigo: int = 1) -> str:
    assert entrega.main() == codigo
    return capsys.readouterr().out.strip().splitlines()[-1]


def test_de_editar_en_main_a_produccion(mundo: Mundo, capsys: pytest.CaptureFixture[str]) -> None:
    """El recorrido entero: cada paso que falta es el que dice, y solo acaba con lo instalado."""
    mundo.escribir("dos\n", commit=False)
    assert "crear tu rama desde origin/main" in _paso(capsys)
    git(mundo.repo, "checkout", "-q", "-b", "fix/x")
    assert "hacer commit" in _paso(capsys)
    mundo.escribir("dos\n")
    assert "git push -u origin fix/x" in _paso(capsys)
    git(mundo.repo, "push", "-q", "-u", "origin", "fix/x")
    assert "gh pr create" in _paso(capsys)
    sha = mundo.abrir_pr()
    assert "ci-local.sh --publicar" in _paso(capsys)
    verde = [{"context": "ci-local", "state": "SUCCESS"}]
    mundo.abrir_pr(statusCheckRollup=verde)
    assert "revisión de alguien que no lo haya escrito" in _paso(capsys)
    ok = {"authorAssociation": "OWNER", "body": f"APROBADO (revisión independiente, commit {sha})"}
    mundo.abrir_pr(statusCheckRollup=verde, comments=[ok])
    assert "gh pr merge 7" in _paso(capsys)
    mundo.fusionar()
    assert f"esperar al despliegue (faltan {FICHERO})" in _paso(capsys)
    (mundo.paquete / "a.py").write_text("dos\n")
    assert _paso(capsys, codigo=0) == "EN PRODUCCIÓN"


def test_quien_mantiene_entrega_directo_a_main(
    mundo: Mundo, capsys: pytest.CaptureFixture[str]
) -> None:
    mundo.permiso = "ADMIN"
    git(mundo.repo, "checkout", "-q", "-b", "fix/x")
    assert "hacer commit" in _paso(capsys)  # recién creada: no es «en producción»
    (mundo.repo / "src/bandeja/b.py").write_text("b\n")
    git(mundo.repo, "add", ".")
    git(mundo.repo, "commit", "-qm", "primero")
    mundo.escribir("dos\n")
    assert "git push origin HEAD:main" in _paso(capsys)
    git(mundo.repo, "checkout", "-q", "main")
    (mundo.repo / "otro.md").write_text("de otra sesión\n")
    git(mundo.repo, "add", ".")
    git(mundo.repo, "commit", "-qm", "otro")
    git(mundo.repo, "push", "-q", "origin", "main")
    git(mundo.repo, "checkout", "-q", "fix/x")
    assert "git merge origin/main" in _paso(capsys)
    git(mundo.repo, "merge", "-q", "--no-edit", "origin/main")
    git(mundo.repo, "push", "-q", "origin", "HEAD:main")
    sha = git(mundo.repo, "rev-parse", "HEAD")
    assert "batería completa en verde antes de instalar" in _paso(capsys)
    mundo.bateria[sha] = "failure"
    assert "salió roja" in _paso(capsys)
    git(mundo.repo, "commit", "-q", "--allow-empty", "-m", "arreglo")
    git(mundo.repo, "push", "-q", "origin", "HEAD:main")
    mundo.bateria[git(mundo.repo, "rev-parse", "HEAD")] = "success"  # un commit que lo contiene
    git(mundo.repo, "reset", "-q", "--keep", sha)
    assert "esperar al despliegue" in _paso(capsys)
    (mundo.paquete / "a.py").write_text("dos\n")
    assert "src/bandeja/b.py" in _paso(capsys)  # también lo del primer commit
    (mundo.paquete / "b.py").write_text("b\n")
    assert _paso(capsys, codigo=0) == "EN PRODUCCIÓN"


def test_con_un_pr_abierto_o_sin_mantener_el_repo_se_va_por_pr(
    mundo: Mundo, capsys: pytest.CaptureFixture[str]
) -> None:
    git(mundo.repo, "checkout", "-q", "-b", "fix/x")
    mundo.escribir("dos\n")
    assert "git push -u origin fix/x" in _paso(capsys)
    mundo.permiso = "ADMIN"
    git(mundo.repo, "push", "-q", "origin", "fix/x")
    mundo.abrir_pr()
    assert "ci-local.sh --publicar" in _paso(capsys)


def test_un_cambio_posterior_en_el_mismo_fichero_tambien_vale(
    mundo: Mundo, capsys: pytest.CaptureFixture[str]
) -> None:
    git(mundo.repo, "checkout", "-q", "-b", "fix/x")
    mundo.escribir("dos\n")
    mundo.fusionar()
    git(mundo.repo, "checkout", "-q", "main")
    mundo.escribir("tres\n")
    git(mundo.repo, "push", "-q", "origin", "main")
    git(mundo.repo, "checkout", "-q", "fix/x")
    (mundo.paquete / "a.py").write_text("tres\n")
    assert entrega.main() == 0
    salida = capsys.readouterr().out
    assert salida.endswith("EN PRODUCCIÓN\n")
    assert "sin comprobaciones en verde" in salida and "sin aprobar" in salida  # se saltó pasos


def test_un_pr_que_avanzo_sin_esta_copia_o_que_no_va_a_main(
    mundo: Mundo, capsys: pytest.CaptureFixture[str]
) -> None:
    """«Update branch» en GitHub mueve el PR: aquí parecía que no había nada que entregar."""
    git(mundo.repo, "checkout", "-q", "-b", "fix/x")
    mundo.escribir("dos\n")
    git(mundo.repo, "push", "-q", "origin", "fix/x")
    mundo.escribir("tres\n")
    git(mundo.repo, "push", "-q", "origin", "fix/x")
    delante = mundo.abrir_pr()
    git(mundo.repo, "checkout", "-q", "-B", "fix/x", "HEAD~1")
    assert f"git merge --ff-only {delante}" in _paso(capsys)
    mundo.abrir_pr(state="MERGED", baseRefName="otra")
    assert "tiene que ir a main" in _paso(capsys)


def test_un_servicio_parado_no_esta_en_marcha(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    git(mundo.repo, "checkout", "-q", "-b", "fix/x")
    mundo.escribir("dos\n")
    mundo.fusionar()
    assert mundo.pr
    fusion, previa, estado = mundo.pr["mergeCommit"]["oid"], entrega.orden, "active"

    def orden(*args: str) -> str | None:
        if args[0] != "systemctl":
            return previa(*args)
        return "@9999999999" if "show" in args else (estado if estado == "active" else None)

    monkeypatch.setattr(entrega, "orden", orden)
    assert entrega.arrancado_despues(mundo.paquete, f"{fusion}^1", fusion)
    estado = "inactive"
    assert not entrega.arrancado_despues(mundo.paquete, f"{fusion}^1", fusion)


def test_solo_aprueba_el_dueno_este_commit_y_el_ultimo_veredicto() -> None:
    sha = "a" * 40
    bien = {"authorAssociation": "OWNER", "body": f"APROBADO {sha}\n\ndetalle"}
    no = {"authorAssociation": "OWNER", "body": "CAMBIOS SOLICITADOS"}
    assert entrega.aprobado([no, bien], sha)
    assert not entrega.aprobado([bien, no], sha)
    assert not entrega.aprobado([bien], "b" * 40)
    assert not entrega.aprobado([{**bien, "authorAssociation": "NONE"}], sha)
    assert not entrega.aprobado([{**bien, "body": f"APROBADO {sha[:9]}"}], sha)


def test_checks_verdes() -> None:
    def ci(fin: str) -> dict[str, str]:
        return {"name": f"t-{fin}", "workflowName": "CI", "conclusion": fin}

    rojo = {"context": "ci-local", "state": "FAILURE"}
    assert not entrega.checks_verdes([])  # sin comprobaciones no es verde
    assert entrega.checks_verdes([ci("SUCCESS"), ci("SKIPPED")])
    assert not entrega.checks_verdes([ci("SUCCESS"), ci("FAILURE")])
    assert not entrega.checks_verdes([ci("SUCCESS"), rojo])
    assert entrega.checks_verdes([ci("FAILURE"), {"context": "ci-local", "state": "SUCCESS"}])
