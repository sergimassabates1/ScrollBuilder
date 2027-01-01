import json
from pathlib import Path

import pytest

from bandeja.config import (
    Config,
    GitPermisos,
    GitPermisosParcial,
    cargar_config,
    modelo_para,
    ruta_config,
)
from bandeja.entorno import scrubbed_env


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return Config.model_validate(
        {
            "data_dir": str(tmp_path / "datos"),
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Mi web"}},
        }
    )


def test_defaults_sin_nada() -> None:
    cfg = Config()
    assert cfg.port == 8790
    assert cfg.hosts == ["127.0.0.1", "localhost"]
    assert cfg.plugin_dir is None
    assert cfg.scopes == {}
    assert cfg.add_dirs == []
    assert cfg.extensiones == []
    assert cfg.ext == {}
    assert cfg.respaldo_repo is None
    assert cfg.owner_chat == "{scope}"
    assert cfg.servicios_protegidos == ["bandeja", "bandeja-cloudflared"]
    assert "~/.ssh/**" in cfg.rutas_protegidas


def test_los_defaults_no_se_comparten_entre_instancias() -> None:
    a, b = Config(), Config()
    a.hosts.append("otro")
    a.extensiones.append("x:y")
    assert b.hosts == ["127.0.0.1", "localhost"]
    assert b.extensiones == []


def test_derivadas_cuelgan_de_data_dir(tmp_path: Path) -> None:
    cfg = Config(data_dir=tmp_path / "d")
    assert cfg.adjuntos == tmp_path / "d" / "adjuntos"
    assert cfg.visuales == tmp_path / "d" / "visuales"
    assert cfg.store_path == tmp_path / "d" / "tablero.db"
    assert cfg.runs.name == "runs"
    assert tmp_path / "d" not in cfg.runs.parents  # los runs, fuera de los datos y de los repos


def test_derivadas_explicitas_ganan(tmp_path: Path) -> None:
    cfg = Config(data_dir=tmp_path / "d", adjuntos_dir=tmp_path / "a", runs_dir=tmp_path / "r")
    assert cfg.adjuntos == tmp_path / "a"
    assert cfg.runs == tmp_path / "r"
    assert cfg.visuales == tmp_path / "d" / "visuales"


def test_rutas_con_tilde_se_expanden() -> None:
    cfg = Config.model_validate(
        {"data_dir": "~/x", "plugin_dir": "~/p", "add_dirs": ["~/w"], "respaldo_repo": "~/r"}
    )
    for ruta in (cfg.data_dir, cfg.plugin_dir, cfg.add_dirs[0], cfg.respaldo_repo):
        assert ruta is not None and ruta.is_absolute()
        assert "~" not in str(ruta)


def test_scopes_se_escriben_proyectos_pero_se_aceptan_por_nombre(tmp_path: Path) -> None:
    uno = {"repo": str(tmp_path), "name": "Uno"}
    assert Config.model_validate({"proyectos": {"a": uno}}).scope("a").name == "Uno"
    assert Config.model_validate({"scopes": {"a": uno}}).scope("a").name == "Uno"
    assert Config.model_validate({"proyectos": {"a": uno}}).scope("a").repo.is_absolute()


def test_scope_desconocido_error(cfg: Config) -> None:
    with pytest.raises(KeyError, match="pais-x"):
        cfg.scope("pais-x")


def test_claves_desconocidas_se_rechazan() -> None:
    with pytest.raises(ValueError):
        Config.model_validate({"harness": "/tmp/h"})


def test_modelo_por_defecto_sonnet(cfg: Config) -> None:
    assert modelo_para(cfg, "web-cto") == "sonnet"
    assert modelo_para(cfg, "lo-que-sea") == "sonnet"


def test_modelo_explicito_gana_y_luego_el_primer_patron(cfg: Config) -> None:
    cfg.models.clear()
    cfg.models.update({"web-cto": "haiku", "web-*": "opus"})
    assert modelo_para(cfg, "web-cto") == "haiku"
    assert modelo_para(cfg, "web-cmo") == "opus"
    assert modelo_para(cfg, "otro") == "sonnet"


def test_owner_de_sustituye_el_scope(cfg: Config) -> None:
    assert cfg.owner_de("web") == "web"
    cfg.owner_chat = "{scope}-cos"
    assert cfg.owner_de("web") == "web-cos"


def test_owner_chat_sin_scope_se_rechaza() -> None:
    with pytest.raises(ValueError, match="owner_chat"):
        Config(owner_chat="fijo")


def test_modo_de_permisos_por_defecto_auto() -> None:
    assert Config().permission_mode == "auto"


@pytest.mark.parametrize("modo", ["bypassPermissions", "otro"])
def test_modo_de_permisos_rechaza_bypass(modo: str) -> None:
    with pytest.raises(ValueError):
        Config.model_validate({"permission_mode": modo})


def test_sin_tope_de_turnos_por_defecto() -> None:
    assert Config().max_turns is None


def test_puerto_fuera_de_rango() -> None:
    with pytest.raises(ValueError):
        Config(port=0)
    with pytest.raises(ValueError):
        Config(port=70000)


def test_git_de_sin_override_es_el_estandar(cfg: Config) -> None:
    g = cfg.git_de("web")
    assert (g.push, g.merge, g.remote) == (True, True, "origin")
    assert cfg.git_de(None) == cfg.git
    assert cfg.git_de("no-existe") == cfg.git


def test_git_de_aplica_el_override_del_proyecto(tmp_path: Path) -> None:
    cfg = Config.model_validate(
        {
            "git": {"remote": "upstream"},
            "proyectos": {
                "a": {"repo": str(tmp_path), "name": "A", "git": {"merge": False}},
                "b": {"repo": str(tmp_path), "name": "B"},
            },
        }
    )
    a, b = cfg.git_de("a"), cfg.git_de("b")
    assert (a.merge, a.push, a.remote) == (False, True, "upstream")
    assert b.merge is True
    assert isinstance(a, GitPermisos)


@pytest.mark.parametrize("remoto", ["", "-x", "a b", "a;b", "$(x)"])
def test_remoto_de_git_invalido(remoto: str) -> None:
    with pytest.raises(ValueError):
        GitPermisos(remote=remoto)


def test_cargar_config_toml(tmp_path: Path) -> None:
    f = tmp_path / "c.toml"
    f.write_text(
        "port = 9000\n"
        'hosts = ["127.0.0.1", "equipo.ts.net"]\n'
        'extensiones = ["paquete.mod:ext"]\n'
        "[proyectos.web]\n"
        f'repo = "{tmp_path}"\n'
        'name = "Mi web"\n'
        "[ext.mi-ext]\n"
        "algo = 1\n",
        encoding="utf-8",
    )
    cfg = cargar_config(f)
    assert cfg.port == 9000
    assert cfg.hosts == ["127.0.0.1", "equipo.ts.net"]
    assert cfg.extensiones == ["paquete.mod:ext"]
    assert cfg.scope("web").name == "Mi web"
    assert cfg.ext == {"mi-ext": {"algo": 1}}


def test_cargar_config_json(tmp_path: Path) -> None:
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"port": 9001}), encoding="utf-8")
    assert cargar_config(f).port == 9001


def test_cargar_config_inexistente_con_ruta_explicita_falla(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        cargar_config(tmp_path / "no.toml")


def test_cargar_config_sin_fichero_usa_lo_de_serie(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BANDEJA_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert cargar_config().port == 8790


def test_cargar_config_con_bandeja_config_a_un_fichero_que_no_existe_falla(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La variable la pone la bandeja a los runs; un fichero que falta no es «sin
    configuración»."""
    monkeypatch.setenv("BANDEJA_CONFIG", str(tmp_path / "no-existe.toml"))
    with pytest.raises(FileNotFoundError):
        cargar_config()


def test_ruta_config_respeta_el_entorno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANDEJA_CONFIG", str(tmp_path / "x.toml"))
    assert ruta_config() == tmp_path / "x.toml"
    monkeypatch.delenv("BANDEJA_CONFIG")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert ruta_config() == tmp_path / "xdg" / "bandeja" / "config.toml"


def test_los_datos_van_a_xdg_data_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "datos"))
    assert Config().data_dir == (tmp_path / "datos" / "bandeja").resolve()


@pytest.mark.parametrize(("linea", "quita"), [("", False), ("quitar_claves_api = true", True)])
def test_la_clave_de_api_solo_se_quita_si_se_pide(
    linea: str, quita: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-mia")
    ruta = tmp_path / "config.toml"
    ruta.write_text(linea, encoding="utf-8")
    cargar_config(ruta)
    assert ("ANTHROPIC_API_KEY" not in scrubbed_env({})) is quita


@pytest.mark.parametrize("extra", [{}, {"merge": True}])
def test_quien_tenia_prs_apagados_no_gana_el_permiso_de_fusionar(extra: dict[str, bool]) -> None:
    for modelo in (GitPermisos, GitPermisosParcial):
        assert modelo.model_validate({"pr": False, **extra}).merge is False
    assert GitPermisos.model_validate({"pr": True}).merge is True
    assert GitPermisosParcial.model_validate({"pr": True}).merge is None
