"""Permisos de la bandeja: lo inofensivo se permite, lo grave se deniega."""

import json
import re
from fnmatch import fnmatch
from pathlib import Path

import pytest

from bandeja.cli import _parser
from bandeja.config import Config
from bandeja.permisos import carpetas_escribibles, reglas_deny, reglas_nucleo
from bandeja.runner import (
    REGLA_CARPETA_PLUGINS,
    REGLA_RAMA,
    REGLA_SIN_GIT,
    REGLA_SIN_REMOTO,
    argv_claude,
)


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    base = tmp_path / "Mi Carpeta"  # con espacio: rompió `--allowedTools`
    repo = base / "web"
    otro = base / "docs"
    for d in (repo, otro):
        d.mkdir(parents=True)
    plugin = base / "plugin"  # trae la guarda de limpieza
    (plugin / "hooks").mkdir(parents=True)
    (plugin / "hooks" / "guard_limpieza.py").write_text("# guarda\n")
    return Config.model_validate(
        {
            "plugin_dir": str(plugin),
            "proyectos": {
                "web": {"repo": str(repo), "name": "Mi web"},
                "docs": {"repo": str(otro), "name": "Docs"},
            },
            "add_dirs": [str(base / "_worktrees"), str(base / "_wt")],
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path / "runs"),
        }
    )


@pytest.fixture
def reglas(cfg: Config, tmp_path: Path) -> dict[str, list[str]]:
    return reglas_nucleo(cfg, tmp_path / "datos", cfg.scope("web").repo)


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(cd *)",
        "Bash(printenv*)",
        "Bash(date*)",
        "Bash(mkdir -p *)",
        "Bash(uv run pytest *)",
        "Bash(uv run bandeja tablero *)",
        "Bash(bandeja tablero *)",
        "Bash(export *)",
        "Bash(git fetch*)",
        "Bash(git worktree *)",
        "Bash(git push)",
        "Bash(git push origin *)",
        "Bash(git push -u origin *)",
        "Bash(gh pr create*)",
        "Bash(gh pr merge*)",
    ],
)
def test_allow_incluye_lo_inofensivo(reglas: dict[str, list[str]], regla: str) -> None:
    assert regla in reglas["allow"]


def test_la_herramienta_de_preguntas_esta_permitida(reglas: dict[str, list[str]]) -> None:
    from bandeja.preguntas import NOMBRE_COMPLETO

    assert NOMBRE_COMPLETO == "mcp__bandeja__preguntar"
    assert NOMBRE_COMPLETO in reglas["allow"]


def test_la_herramienta_de_visuales_esta_permitida(reglas: dict[str, list[str]]) -> None:
    # Enseñar una captura o un HTML al usuario no debe pasar por el clasificador.
    assert "mcp__bandeja__mostrar" in reglas["allow"]
    assert "mcp__bandeja__mostrar" not in reglas["deny"]


def test_el_nucleo_no_nombra_herramientas_de_extensiones(reglas: dict[str, list[str]]) -> None:
    """`imaginar` y las integraciones no son del núcleo: sus reglas las pone quien las aporte."""
    assert "mcp__bandeja__imaginar" not in reglas["allow"]
    assert not any("integraciones" in r for r in reglas["allow"] + reglas["deny"])


def test_el_push_ya_no_se_permite_con_comodin_ancho(reglas: dict[str, list[str]]) -> None:
    assert "Bash(git push*)" not in reglas["allow"]
    assert not any(r.startswith("Bash(git -C * push*") for r in reglas["allow"])


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(git push*--mirror*)",
        "Bash(git push*+*)",
        "Bash(git push*--delete*)",
        "Bash(git push origin -*)",
        "Bash(git -C * push*--mirror*)",
        "Bash(git -C * push*+*)",
        "Bash(git reset --hard*)",
        "Bash(git -C * reset --hard*)",
        "Bash(rm -rf /)",
        "Bash(rm -rf ~)",
        "Bash(rm -rf $HOME)",
        "Bash(find * -delete*)",
        "Bash(systemctl --user stop bandeja*)",
        "Bash(systemctl --user disable bandeja*)",
        "Bash(systemctl --user mask bandeja*)",
    ],
)
def test_deny_incluye_lo_grave(reglas: dict[str, list[str]], regla: str) -> None:
    assert regla in reglas["deny"]


def test_con_la_guarda_la_limpieza_ya_no_se_deniega_por_texto(reglas: dict[str, list[str]]) -> None:
    """Lo decide la guarda `hooks/guard_limpieza.py`, que comprueba que no se pierde
    trabajo; las reglas solo lo dejan pasar. `reset --hard` sigue denegado."""
    git_deny = [r for r in reglas["deny"] if r.startswith(("Bash(git ", "Bash(git -C"))]
    assert not any(" worktree" in r or " branch" in r for r in git_deny)
    for pref in ("git", "git -C *"):
        assert f"Bash({pref} reset --hard*)" in reglas["deny"]
    assert "Bash(git worktree *)" in reglas["allow"]
    assert "Bash(git branch*)" in reglas["allow"]


def test_los_servicios_protegidos_salen_de_la_config(tmp_path: Path) -> None:
    cfg = Config(servicios_protegidos=["bandeja", "cloudflared"], data_dir=tmp_path)
    deny = reglas_nucleo(cfg, tmp_path / "datos", None)["deny"]
    assert "Bash(systemctl --user stop cloudflared*)" in deny
    assert "Bash(systemctl --user mask cloudflared*)" in deny
    sin = Config(servicios_protegidos=[], data_dir=tmp_path)
    assert not any("systemctl" in r for r in reglas_nucleo(sin, tmp_path / "datos", None)["deny"])


def test_rm_rf_de_los_repos_y_de_los_datos(
    cfg: Config, reglas: dict[str, list[str]], tmp_path: Path
) -> None:
    for p in (cfg.scope("web").repo, cfg.scope("docs").repo, tmp_path / "datos", Path.home()):
        assert f"Bash(rm -rf {p})" in reglas["deny"]
        assert f"Bash(rm -rf {p}/)" in reglas["deny"]
    # ninguna regla con comodín: casaría también con la limpieza del scratch y los worktrees
    assert not any(r.startswith("Bash(rm") and "*" in r for r in reglas["deny"])


def test_escribir_en_worktrees_repos_y_tmp(cfg: Config, reglas: dict[str, list[str]]) -> None:
    base = cfg.scope("web").repo.parent
    esperadas = [
        f"/{base}/_worktrees/**",
        f"/{base}/_wt/**",
        f"/{cfg.scope('web').repo}/**",
        f"/{cfg.scope('docs').repo}/**",
        "//tmp/**",
    ]
    for e in esperadas:
        assert f"Edit({e})" in reglas["allow"], e
    assert not any(r.startswith("Write(") for r in reglas["allow"] + reglas["deny"])
    assert Path("/tmp") in carpetas_escribibles(cfg, Path("/d"), None)


def test_carpetas_escribibles_sin_repetidos(cfg: Config) -> None:
    repo = cfg.scope("web").repo
    carpetas = carpetas_escribibles(cfg, Path("/d"), repo)
    assert len(carpetas) == len(set(carpetas))
    assert carpetas[0] == Path("/d")
    # un chat de cualquier proyecto puede editar los plugins propios
    assert Path.home() / "scrollbuilder-plugins" in carpetas


@pytest.mark.parametrize(
    "ruta",
    [
        "~/.claude/settings*",
        "~/.claude/CLAUDE.md",
        "~/.claude/plugins/**",
        "~/.claude.json",
        "~/.config/bandeja/**",
        "~/.cloudflared/**",
        "~/.ssh/**",
    ],
)
def test_config_del_pc_no_se_toca(reglas: dict[str, list[str]], ruta: str) -> None:
    assert f"Edit({ruta})" in reglas["deny"]


def test_las_rutas_protegidas_de_la_config_se_deniegan(tmp_path: Path) -> None:
    cfg = Config(rutas_protegidas=["~/.mi-secreto/**"], data_dir=tmp_path)
    deny = reglas_nucleo(cfg, tmp_path / "d", None)["deny"]
    assert "Edit(~/.mi-secreto/**)" in deny
    assert "Edit(~/.ssh/**)" not in deny  # lo de serie se sustituye, no se suma


def test_el_plugin_desplegado_y_sus_enlaces_no_se_editan(cfg: Config, tmp_path: Path) -> None:
    """Editar por `<estado>/plugin/…` (enlaces a `_deploy`) deja la copia desplegada con
    cambios y el despliegue deja de avanzarla."""
    deploy = tmp_path / "_deploy" / "copia"  # fuera de las carpetas de trabajo
    deploy.mkdir(parents=True)
    cfg = cfg.model_copy(update={"plugin_dir": deploy, "scratch": tmp_path / "scratch"})
    deny = reglas_nucleo(cfg, tmp_path / "datos", cfg.scope("web").repo)["deny"]
    estado = cfg.runs.parent
    assert f"Edit(/{estado}/plugin/**)" in deny
    assert f"Edit(/{estado}/plugin-*/**)" in deny
    assert f"Edit(/{deploy}/**)" in deny


def test_si_el_plugin_es_una_carpeta_de_trabajo_solo_se_niegan_los_enlaces(cfg: Config) -> None:
    """Sin `plugin_dir` aparte el plugin es el repo, que sí se edita (en su rama y su worktree)."""
    repo = cfg.scope("web").repo
    cfg = cfg.model_copy(update={"plugin_dir": repo})
    deny = reglas_nucleo(cfg, cfg.data_dir, repo)["deny"]
    assert f"Edit(/{cfg.runs.parent}/plugin/**)" in deny
    assert f"Edit(/{repo}/**)" not in deny


def test_sin_plugin_dir_no_hay_reglas_de_plugin(cfg: Config) -> None:
    cfg = cfg.model_copy(update={"plugin_dir": None})
    deny = reglas_nucleo(cfg, cfg.data_dir, cfg.scope("web").repo)["deny"]
    assert not any(
        r.startswith("Edit(") and "plugin" in r and str(cfg.runs.parent) in r for r in deny
    )


def test_la_memoria_de_claude_no_se_deniega(reglas: dict[str, list[str]]) -> None:
    assert not any("~/.claude/**" in r or "projects" in r for r in reglas["deny"])


def test_reglas_deny_solo_con_lo_que_se_le_pasa() -> None:
    deny = reglas_deny((Path("/x/repo"),), ["svc"], ["~/y/**"])
    assert "Bash(rm -rf /x/repo)" in deny
    assert "Bash(systemctl --user stop svc*)" in deny
    assert "Edit(~/y/**)" in deny
    assert reglas_deny()  # sin nada, sigue habiendo lo grave de git y rm


def test_rutas_con_espacios_viajan_en_settings_json(cfg: Config, tmp_path: Path) -> None:
    repo = cfg.scope("web").repo
    argv = argv_claude(
        session_id="s",
        resume=False,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path / "datos",
        repo=repo,
    )
    perms = json.loads(argv[argv.index("--settings") + 1])["permissions"]
    assert f"Edit(/{repo}/**)" in perms["allow"]
    assert perms["deny"]
    assert "--allowedTools" not in argv
    assert "bypassPermissions" not in " ".join(argv)
    assert argv[argv.index("--permission-mode") + 1] == "auto"


def test_sin_duplicados(reglas: dict[str, list[str]]) -> None:
    for lista in reglas.values():
        assert len(lista) == len(set(lista))


def test_con_scratch_solo_se_escribe_en_el_y_no_en_todo_tmp(cfg: Config, tmp_path: Path) -> None:
    """`/tmp` entero era escribible; con `scratch` solo lo es esa carpeta."""
    scratch = Path("/tmp/bandeja-pruebas")
    acotada = cfg.model_copy(update={"scratch": scratch})
    reglas = reglas_nucleo(acotada, tmp_path / "datos", None)
    assert f"Edit(/{scratch}/**)" in reglas["allow"]
    assert "Edit(//tmp/**)" not in reglas["allow"]
    assert scratch in carpetas_escribibles(acotada, Path("/d"), None)
    assert Path("/tmp") not in carpetas_escribibles(acotada, Path("/d"), None)
    assert "/tmp" not in reglas["additionalDirectories"]


def test_cd_a_worktrees_y_tmp_es_posible(cfg: Config, reglas: dict[str, list[str]]) -> None:
    extra = reglas["additionalDirectories"]
    base = cfg.scope("web").repo.parent
    assert {str(base / "_worktrees"), str(base / "_wt"), "/tmp"} <= set(extra)
    assert str(cfg.scope("docs").repo) in extra  # otro proyecto distinto del cwd


def test_el_sqlite_del_store_no_se_abre_a_mano(reglas: dict[str, list[str]]) -> None:
    """El store puede guardar datos de terceros; el SQLite no se lee ni se nombra."""
    assert "Bash(*tablero.db*)" in reglas["deny"]
    assert "Read(**/tablero.db*)" in reglas["deny"]
    assert not any("bandeja tablero" in r for r in reglas["deny"])  # la CLI sigue permitida


def test_sin_plugin_ni_proyectos_tambien_hay_reglas(tmp_path: Path) -> None:
    reglas = reglas_nucleo(Config(data_dir=tmp_path), tmp_path / "datos", None)
    assert reglas["allow"] and reglas["deny"]
    assert "//tmp/**" in " ".join(reglas["allow"])


def test_las_sesiones_no_leen_las_claves_de_los_proveedores(tmp_path: Path) -> None:
    """`claves.json` (voz en la nube…) ni se lee ni se copia, esté donde esté."""
    cfg = Config.model_validate({"claves_path": str(tmp_path / "sec" / "mis-claves.json")})
    deny = reglas_nucleo(cfg, tmp_path / "datos", None)["deny"]
    assert f"Read(/{tmp_path / 'sec' / 'mis-claves.json'})" in deny
    assert "Bash(*mis-claves.json*)" in deny


def test_las_sesiones_no_leen_el_login_ni_los_secretos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    conf = tmp_path / ".config" / "bandeja"
    cfg = Config.model_validate(
        {
            "auth_path": str(conf / "auth.json"),
            "opencode_claves": str(conf / "secretos" / "opencode.json"),
            "push_path": str(tmp_path / "webpush.json"),  # un fichero suelto en el home
        }
    )
    deny = reglas_nucleo(cfg, tmp_path / "datos", None)["deny"]
    for ruta in (conf / "auth.json", conf / "secretos" / "opencode.json", cfg.push):
        assert f"Read(/{ruta})" in deny
    assert f"Read(/{conf / 'secretos'}/**)" in deny
    bash = [r[len("Bash(") : -1] for r in deny if r.startswith("Bash(*")]
    for orden in (
        f"cat {conf}/auth.json",
        "cat ~/.config/bandeja/auth.json",
        "cp $HOME/.config/bandeja/secretos/cloudflare.token /tmp/x",
        "cat ~/webpush.json",
    ):
        assert any(fnmatch(orden, r) for r in bash), orden
    # Un proyecto puede tener los suyos: se deniega la ruta, no el nombre.
    for orden in (
        "cat auth.json",
        "cat ~/proyectos/web/auth.json",
        "cat opencode.json",
        "cat proyectos/web/webpush.json",
        "ls src/secretos",
        "cat ~/.config/bandeja/config.toml",
    ):
        assert not any(fnmatch(orden, r) for r in bash), orden


def test_los_secretos_se_deniegan_tambien_por_la_ruta_con_enlace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    casa, real = tmp_path / "casa", tmp_path / "otro-disco"
    (real / "bandeja" / "secretos").mkdir(parents=True)
    casa.mkdir()
    (casa / ".config").symlink_to(real)
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    cfg = Config.model_validate({"auth_path": str(casa / ".config" / "bandeja" / "auth.json")})
    deny = reglas_nucleo(cfg, tmp_path / "datos", None)["deny"]
    for base in (casa / ".config", real):
        assert f"Read(/{base / 'bandeja' / 'auth.json'})" in deny
        assert f"Read(/{base / 'bandeja' / 'secretos'}/**)" in deny
    bash = [r[len("Bash(") : -1] for r in deny if r.startswith("Bash(*")]
    for orden in ("cat ~/.config/bandeja/auth.json", f"cat {real}/bandeja/auth.json"):
        assert any(fnmatch(orden, r) for r in bash), orden


@pytest.mark.parametrize("plugin_dir", [None, "otro-plugin"])
def test_sin_la_guarda_de_limpieza_siguen_denegados_por_regla(
    cfg: Config, tmp_path: Path, plugin_dir: str | None
) -> None:
    """Sin `hooks/guard_limpieza.py` en el plugin, nadie comprueba que no se pierde
    trabajo y `worktree remove --force` y `branch -D` vuelven al deny."""
    otro = tmp_path / "otro-plugin"
    otro.mkdir()
    sin = cfg.model_copy(update={"plugin_dir": otro if plugin_dir else None})
    deny = reglas_nucleo(sin, tmp_path / "datos", cfg.scope("web").repo)["deny"]
    for pref in ("git", "git -C *"):
        for regla in (
            "worktree remove*--force*",
            "worktree remove -f*",
            "worktree remove * -f*",
            "branch -D*",
            "branch * -D*",
            "branch -d -f*",
            "branch*--delete*--force*",
        ):
            assert f"Bash({pref} {regla})" in deny, (pref, regla)


def test_gpu_usar_no_se_permite_solo_y_los_demas_subcomandos_siguen(
    reglas: dict[str, list[str]], tmp_path: Path
) -> None:
    """`gpu usar -- <orden>` corre cualquier programa: con un permiso ancho sería un `uv run *`."""
    casa = [r[5:-1] for r in reglas["allow"] if r.startswith("Bash(")]

    def permitida(orden: str) -> bool:
        return any(fnmatch(orden, patron) for patron in casa)

    prefijos = ["", f"BANDEJA_DATA_DIR={tmp_path / 'datos'} ", "X=1 "]
    for antes in prefijos:
        for orden in ("gpu usar -- x", "gpu usar --gb 1 -- rm -rf /", "--config c gpu usar -- x"):
            assert not permitida(f"{antes}uv run bandeja {orden}"), antes + orden
    (sub,) = [a for a in _parser()._actions if a.dest == "cmd"]
    # Encender la actualización sola o cambiar de canal es de la persona: nunca sin preguntar.
    assert not permitida("uv run bandeja actualizar activar")
    # La pasada de la cola la lanza su temporizador, no una conversación.
    assert not permitida("uv run bandeja cola pasada")
    # Vincular decide quién puede entrar en este equipo: nunca sin preguntar.
    assert not permitida("uv run bandeja vincular")
    antes_valian = [
        c for c in (sub.choices or {}) if c not in ("gpu", "actualizar", "cola", "vincular")
    ]  # type: ignore[union-attr]
    for c in (*antes_valian, "proyectos", "gpu estado"):
        for antes in prefijos[:2]:
            assert permitida(f"{antes}uv run bandeja {c}"), c
            assert permitida(f"{antes}uv run bandeja {c} --x y"), c


def test_las_ordenes_que_dictan_las_reglas_de_carpeta_estan_permitidas(
    reglas: dict[str, list[str]],
) -> None:
    """Se comprueba la orden tal como se le dicta a Claude: permitir solo `uv run …` no la cubre."""
    patrones = [r[5:-1] for r in reglas["allow"] if r.startswith("Bash(")]
    textos = (REGLA_RAMA, REGLA_SIN_REMOTO, REGLA_SIN_GIT, REGLA_CARPETA_PLUGINS)
    dictadas = [o for t in textos for o in re.findall(r"`(bandeja [^`]*)`", t)]
    assert "bandeja versiones volver ayer" in dictadas
    for orden in (*dictadas, "bandeja versiones volver hoy"):
        orden = orden.replace("<id>", "mi-plugin")
        assert any(fnmatch(orden, p) for p in patrones), orden
