"""Las guardas de git del paquete, sobre repos inventados en una carpeta temporal."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from bandeja import guardas
from bandeja.config import GitPermisos
from bandeja.guardas import git_push, limpieza


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _commit(repo: Path, fichero: str) -> None:
    (repo / fichero).parent.mkdir(parents=True, exist_ok=True)
    (repo / fichero).write_text("x\n")
    _git(repo, "add", fichero)
    _git(repo, "commit", "-qm", fichero)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un repo en `main`, con remoto, y un commit de código en `main` sin subir."""
    for clave, valor in (("NAME", "Prueba"), ("EMAIL", "prueba@example.com")):
        monkeypatch.setenv(f"GIT_AUTHOR_{clave}", valor)
        monkeypatch.setenv(f"GIT_COMMITTER_{clave}", valor)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    remoto, repo = tmp_path / "remoto.git", tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    _git(repo, "remote", "add", "origin", str(remoto))
    _commit(repo, "README.md")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "branch", "--set-upstream-to=origin/main")
    _commit(repo, "src/app.py")
    return repo


@pytest.fixture(autouse=True)
def ajustes() -> None:
    git_push.AJUSTES.update(lang="es", push=True, directo=False)


@pytest.mark.parametrize(
    "orden",
    [
        "git push origin main",
        "git push",
        "sh -c 'git push -uf origin otra'",
        "git push origin +otra",
        "git push origin :otra",
        "git push --mirror",
        "git push --prune origin",
        "R=otra; git push origin $R",
        "git switch -c rama && git switch main; git push",
    ],
)
def test_para_el_push_peligroso(repo: Path, orden: str) -> None:
    assert git_push.evaluar(orden, str(repo))


def test_deja_subir_una_rama_y_dice_como_hacerlo(repo: Path) -> None:
    motivo = git_push.evaluar("git push origin main", str(repo))
    assert motivo and "abre un PR" in motivo
    _git(repo, "switch", "-qc", "feat/x")
    assert git_push.evaluar("git push -u origin feat/x", str(repo)) is None
    assert git_push.evaluar("git status && git log --oneline", str(repo)) is None


def test_respeta_los_permisos_del_proyecto(repo: Path) -> None:
    git_push.AJUSTES.update(directo=True)  # sin PRs, se entrega subiendo a main
    assert git_push.evaluar("git push origin main", str(repo)) is None
    assert git_push.evaluar("git push -f origin main", str(repo))
    git_push.AJUSTES.update(push=False)
    assert git_push.evaluar("env git push origin main", str(repo))


def _worktree(repo: Path, rama: str) -> Path:
    ruta = repo.parent / rama
    _git(repo, "worktree", "add", "-q", "-b", rama, str(ruta))
    return ruta


def test_quita_el_worktree_solo_si_no_se_pierde_nada(repo: Path) -> None:
    ruta = _worktree(repo, "tarea")
    orden = f"git worktree remove --force {ruta}"
    assert limpieza.evaluar(orden, str(repo)) is None
    (ruta / "nuevo.txt").write_text("sin guardar")
    assert limpieza.evaluar(orden, str(repo))
    (ruta / "nuevo.txt").unlink()
    _git(repo, "worktree", "lock", str(ruta))
    assert limpieza.evaluar(f"git worktree remove -ff {ruta}", str(repo))


def test_borra_la_rama_solo_si_sus_commits_estan_a_salvo(repo: Path) -> None:
    _git(repo, "branch", "en-main")
    assert limpieza.evaluar("git branch -D en-main", str(repo)) is None
    ruta = _worktree(repo, "suelta")
    _commit(ruta, "otro.py")
    _git(repo, "branch", "copia", "suelta")
    # que esté en otra rama no basta: la misma orden podría borrarla también
    assert limpieza.evaluar("git branch -D suelta && git branch -D copia", str(repo))
    _git(repo, "update-ref", "refs/remotes/origin/suelta", "suelta")
    assert limpieza.evaluar("git branch -D suelta", str(repo)) is None
    assert limpieza.evaluar("git branch -D main", str(repo))
    assert limpieza.evaluar("git branch -D $RAMA", str(repo))


def _correr(modulo: str, orden: str, cwd: Path, *args: str) -> str:
    entrada = {"tool_name": "Bash", "tool_input": {"command": orden}, "cwd": str(cwd)}
    r = subprocess.run(
        [sys.executable, "-I", "-m", f"bandeja.guardas.{modulo}", *args],
        input=json.dumps(entrada),
        capture_output=True,
        text=True,
        check=True,
    )
    return r.stdout


def test_como_hook_deniega_en_los_dos_idiomas(repo: Path) -> None:
    for modulo, orden in (("git_push", "git push -f"), ("limpieza", "git branch -D main")):
        for idioma, texto in (("es", "Lo para"), ("en", "Stopped")):
            salida = json.loads(_correr(modulo, orden, repo, idioma))["hookSpecificOutput"]
            assert salida["permissionDecision"] == "deny"
            assert salida["permissionDecisionReason"].startswith(texto)
        assert _correr(modulo, "git status", repo, "es") == ""


def test_se_ponen_las_dos_con_los_permisos_del_proyecto() -> None:
    ordenes = guardas.hooks(GitPermisos(pr=False, merge=False), "es")["PreToolUse"][0]["hooks"]
    assert [o["command"].split(" -m ")[1].split()[0] for o in ordenes] == [
        "bandeja.guardas.git_push",
        "bandeja.guardas.limpieza",
    ]
    assert "--directo" in ordenes[0]["command"]
    assert all(o["onFailure"] == "block" for o in ordenes)


def _hook(guarda: str, orden: str, cwd: Path) -> int:
    """Como lo ejecuta Claude Code: la orden del hook con `sh -c`. 2 = bloqueada."""
    entrada = {"tool_name": "Bash", "tool_input": {"command": orden}, "cwd": str(cwd)}
    return subprocess.run(
        ["sh", "-c", guardas.comando(guarda, ["es"])],
        input=json.dumps(entrada),
        capture_output=True,
        text=True,
    ).returncode


@pytest.mark.parametrize("averia", ["excepcion", "falta-el-fichero", "python-no-arranca"])
def test_si_la_guarda_falla_se_deniega_lo_peligroso_y_pasa_lo_demas(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, averia: str
) -> None:
    falso = tmp_path / "python-roto"
    if averia == "excepcion":
        falso.write_text(f"#!/bin/sh\nexec {sys.executable} -c 'raise RuntimeError'\n")
    elif averia == "falta-el-fichero":
        falso.write_text(f"#!/bin/sh\nexec {sys.executable} {tmp_path / 'no-esta.py'}\n")
    falso.touch()  # sin permiso de ejecución ni contenido: no arranca
    if averia != "python-no-arranca":
        falso.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(falso))
    for guarda, ordenes in (
        ("git_push", ["git push -f", "git push origin :rama", "git push origin '+a:b'"]),
        ("git_push", ["git -C x push --delete origin a", "git push --mirror"]),
        ("limpieza", ["git worktree remove --force ../w", "git -C x branch -D a"]),
        ("limpieza", ["git worktree remove -f w", "git branch -d -f a", 'git branch "-D" a']),
    ):
        for orden in ordenes:
            assert _hook(guarda, orden, repo) == 2, orden
        for orden in ("ls -la", "git status", "git branch -d a"):
            assert _hook(guarda, orden, repo) == 0, orden
        # sin guarda no se sabe qué lleva un push: con ella rota no sale ninguno
        esperado = 2 if guarda == "git_push" else 0
        assert _hook(guarda, "git push -u origin rama", repo) == esperado


def test_un_fallo_interno_no_se_traga(monkeypatch: pytest.MonkeyPatch) -> None:
    def rota(*_: object) -> None:
        raise RuntimeError

    for modulo in (git_push, limpieza):
        monkeypatch.setattr(modulo, "entrada", lambda: ("git status", "."))
        monkeypatch.setattr(modulo, "evaluar", rota)
        with pytest.raises(RuntimeError):
            modulo.main(["es"])


QUITA = "git worktree remove --force"
FUERZA = "git push -f origin feat"


@pytest.mark.parametrize(
    "orden",
    [
        f"ls ../tarea # nada\n{QUITA} ../tarea",
        f"{QUITA} ../tarea # limpio\ngit worktree prune",
        f"{QUITA} \\\n ../tarea",
        "git branch -D \\\n tarea",
        f"ls # x\r\n{QUITA} ../tarea",
        f"echo $'it\\'s # no' # x\n{FUERZA}",
        f"git status # miro\n{FUERZA}",
        "git push # subo\ngit status",
        "git push \\\n --force origin feat",
        f"cat <<EOF > nota\ndon't\nEOF\nls # x\n{FUERZA}\necho 'fin'",
        "git push --mirr",
        "git push --pru origin",
        "git push origin --del rama",
        "ksh -c 'git push -f origin feat'",
        "bash <<< 'git push -f origin feat'",
        "echo 'git push -f origin feat' | sh",
        "git config alias.p 'push -f' && git p",
        "git push ../remoto.git feat/x:main",
        "bash <<EOF\ngit push origin feat \\\n --force\nEOF",
        "bash <<'EOF'\ngit push origin feat \\\n --force\nEOF",
        "bash <<EOF\ngit pu\\\nsh -f origin feat\nEOF",
        "bash <<-EOF\n\tgit pu\\\n\tsh -f origin feat\n\tEOF",
        f"cat <<EOF > s.sh\n{QUITA} \\\n ../tarea\nEOF\nsh s.sh",
        # sin comillas, bash deja `\\` en `\` y la shell de dentro une la línea
        "bash <<EOF\ngit push origin feat \\\\\n --force\nEOF",
        "bash <<EOF\ngit pu\\\\\nsh -f origin feat\nEOF",
        "bash <<-EOF\n\tgit pu\\\\\n\tsh -f origin feat\n\tEOF",
        f"cat <<EOF > s.sh\n{QUITA} \\\\\n ../tarea\nEOF\nsh s.sh",
        # lo que entra en una shell por la entrada también se lee con las líneas unidas
        'bash <<< "git push origin feat \\\n --force"',
        'bash <<< "git push origin feat \\\\\n --force"',
        'echo "git push origin feat \\\\\n --force" | sh',
    ],
)
def test_ni_comentarios_ni_lineas_partidas_ni_atajos(repo: Path, orden: str) -> None:
    ruta = _worktree(repo, "tarea")
    _commit(ruta, "sin_subir.py")
    (ruta / "sin_guardar.txt").write_text("x")
    assert git_push.evaluar(orden, str(repo)) or limpieza.evaluar(orden, str(repo))


@pytest.mark.parametrize(
    "orden",
    [
        "git status # antes de git push -f origin main",
        "# no borrar: git branch -D main\ngit branch",
        "git commit -m 'arregla #12 # y más' && git log -1",
        "git config user.name x && git log | grep sh",
        # con comillas en el cierre, `\\` llega tal cual y la línea no se une
        "bash <<'EOF'\necho git push origin feat \\\\\n --force\nEOF",
    ],
)
def test_una_orden_normal_con_comentarios_pasa(repo: Path, orden: str) -> None:
    assert git_push.evaluar(orden, str(repo)) is None
    assert limpieza.evaluar(orden, str(repo)) is None


def test_la_principal_del_remoto_tambien_cuenta(repo: Path) -> None:
    _git(repo, "update-ref", "refs/remotes/origin/develop", "HEAD~1")
    _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
    motivo = git_push.evaluar("git push origin HEAD:develop", str(repo))
    assert motivo and "Abrir PRs" in motivo


def _sube(repo: Path, fichero: str) -> str | None:
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _commit(repo, fichero)
    return git_push.evaluar("git push origin main", str(repo))


@pytest.mark.parametrize(
    "fichero",
    [".claude/skills/x/SKILL.md", ".github/x.md", ".husky/pre-commit", "bin/x", "a.py"],
)
def test_el_codigo_y_las_carpetas_ocultas_van_por_pr(repo: Path, fichero: str) -> None:
    assert _sube(repo, fichero)


@pytest.mark.parametrize("fichero", ["docs/guia.md", "NOTAS.md", ".gitignore", "datos/a.csv"])
def test_la_documentacion_sigue_subiendo_directa(repo: Path, fichero: str) -> None:
    assert _sube(repo, fichero) is None


@pytest.mark.parametrize("orden", ["git push", "git push --al upstream"])
def test_sin_origin_mira_el_remoto_al_que_va_de_verdad(repo: Path, orden: str) -> None:
    _git(repo, "remote", "rename", "origin", "upstream")
    _git(repo, "update-ref", "refs/remotes/upstream/develop", "HEAD~1")
    _git(repo, "symbolic-ref", "refs/remotes/upstream/HEAD", "refs/remotes/upstream/develop")
    _git(repo, "switch", "-qc", "develop")
    _git(repo, "config", "branch.develop.remote", "upstream")
    _git(repo, "config", "branch.develop.merge", "refs/heads/develop")
    motivo = git_push.evaluar(orden, str(repo))
    assert motivo and "develop" in motivo


@pytest.mark.parametrize(
    "fichero",
    [
        "a.php", "a.rb", "a.cs", "a.swift", "a.vue", "a.svelte", "a.dart", "a.lua", "a.ps1",
        "a.scala", "a.ex", "a.ipynb", "main.tf", "Dockerfile", "Makefile", "package.json",
        "Gemfile", "requirements.txt", "CMakeLists.txt", "logo.svg", "a.mdx", "sin_extension",
        "src/LEEME.md", "app/.claude/x.md", "docs/conf.py",
    ],
)  # fmt: skip
def test_lo_que_no_es_documentacion_reconocida_es_codigo(repo: Path, fichero: str) -> None:
    assert _sube(repo, fichero)


@pytest.mark.parametrize(
    "fichero",
    ["README", "LICENSE", "LICENSE.txt", "CHANGELOG.md", "docs/a.rst", "img/a.png", "a.pdf"],
)
def test_la_documentacion_reconocida_pasa(repo: Path, fichero: str) -> None:
    assert _sube(repo, fichero) is None


def test_renombrar_codigo_a_texto_tambien_cuenta(repo: Path) -> None:
    git_push.AJUSTES.update(directo=False)
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "mv", "src/app.py", "app.md")
    _git(repo, "commit", "-qm", "renombra")
    motivo = git_push.evaluar("git push origin main", str(repo))
    assert motivo and "src/app.py" in motivo


@pytest.mark.parametrize("averia", ["tarda", "no-arranca", "error"])
def test_si_git_falla_al_comparar_no_se_sube(
    repo: Path, monkeypatch: pytest.MonkeyPatch, averia: str
) -> None:
    real = subprocess.run

    def roto(args: list[str], **kw: object) -> object:
        if "diff" not in args:
            return real(args, **kw)  # type: ignore[call-overload]
        if averia == "tarda":
            raise subprocess.TimeoutExpired(args, 10)
        if averia == "no-arranca":
            raise OSError("sin git")
        return subprocess.CompletedProcess(args, 128, "", "fatal: bad object")

    monkeypatch.setattr(git_push.subprocess, "run", roto)
    motivo = git_push.evaluar("git push origin main", str(repo))
    assert motivo and "git ha fallado" in motivo and "rama nueva" in motivo


def test_sin_rama_remota_es_el_primer_push(repo: Path) -> None:
    _git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    assert git_push.evaluar("git push -u origin main", str(repo)) is None


@pytest.mark.parametrize(
    "orden",
    [
        "git push --m origin",
        "git push --mi origin",
        "git push --de origin rama",
        "gh api -X PUT repos/a/b/contents/x.py -f message=m -f content=eA==",
        "gh api --method=DELETE repos/a/b/contents/x.py -f message=m -f sha=1",
        "gh api -X PUT repos/a/b/contents/x.py -f branch=main -f message=m",
        "gh api repos/a/b/merges -f base=main -f head=feat",
        "gh api graphql -f query='mutation { createCommitOnBranch(input: {}) { x } }'",
    ],
)
def test_abreviaturas_y_gh_api_que_mueven_la_principal(repo: Path, orden: str) -> None:
    assert git_push.evaluar(orden, str(repo))


@pytest.mark.parametrize(
    "orden",
    [
        "gh api repos/a/b/contents/README.md",
        "gh api -X PUT repos/a/b/contents/x.py -f branch=feat/x -f message=m",
        "gh api repos/a/b/merges -f base=feat/x -f head=main",
        "gh api repos/a/b/pulls/3/comments -f body=merges",
    ],
)
def test_gh_api_que_no_toca_la_principal_pasa(repo: Path, orden: str) -> None:
    assert git_push.evaluar(orden, str(repo)) is None


def test_rota_solo_mira_la_orden_no_la_carpeta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    casa = tmp_path / "github" / "pushups-app"
    casa.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "no-hay-python"))
    for orden in ("ls", 'echo "hola"', "npm test"):
        assert _hook("git_push", orden, casa) == 0, orden
    for orden in ("git push", 'echo "a" && git push', "git add -A\ngit push"):
        assert _hook("git_push", orden, casa) == 2, orden


def test_monitor_tambien_pasa_por_la_guarda(repo: Path) -> None:
    assert guardas.hooks(GitPermisos(), "es")["PreToolUse"][0]["matcher"] == "Bash|Monitor"
    entrada = {"tool_name": "Monitor", "tool_input": {"command": "git push -f"}, "cwd": str(repo)}
    r = subprocess.run(
        [sys.executable, "-I", "-m", "bandeja.guardas.git_push"],
        input=json.dumps(entrada),
        capture_output=True,
        text=True,
        check=True,
    )
    assert '"deny"' in r.stdout


def test_la_guarda_no_carga_pydantic() -> None:
    codigo = "import bandeja.guardas.limpieza, sys; print('pydantic' in sys.modules)"
    r = subprocess.run(
        [sys.executable, "-I", "-c", codigo], capture_output=True, text=True, check=True
    )
    assert r.stdout.strip() == "False"


@pytest.mark.parametrize(
    "fichero", ["CLAUDE.md", "AGENTS.md", "docs/GEMINI.md", "a/b/SKILL.md", "claude.md"]
)
def test_lo_que_da_ordenes_a_los_agentes_va_por_pr(repo: Path, fichero: str) -> None:
    assert _sube(repo, fichero)


@pytest.mark.parametrize("orden", ["git push", "git push origin HEAD", "git push -u origin @"])
def test_si_git_no_dice_la_rama_no_se_sube(repo: Path, orden: str) -> None:
    (repo / ".git" / "refs" / "heads" / "main").write_text("basura\n")  # git contesta 128
    motivo = git_push.evaluar(orden, str(repo))
    assert motivo and "git ha fallado" in motivo


def test_fuera_de_un_repo_git_falla_solo(tmp_path: Path) -> None:
    assert git_push.evaluar("git push", str(tmp_path)) is None
