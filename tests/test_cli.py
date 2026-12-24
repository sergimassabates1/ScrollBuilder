import os
import shutil
from pathlib import Path

import pytest

from bandeja.auth import Auth, crear_usuario
from bandeja.cli import _claude_al_alcance, main


def test_serve_no_admite_host_publico(capsys: pytest.CaptureFixture[str]) -> None:
    """No hay `--host`: la bandeja solo escucha en local y desde fuera se entra por un túnel."""
    with pytest.raises(SystemExit) as salida:
        main(["serve", "--host", "0.0.0.0"])
    assert salida.value.code == 2
    assert "--host" in capsys.readouterr().err


def test_usuario_repite_hasta_que_la_password_vale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    larga = "una-contraseña-larga"
    respuestas = iter(["corta", larga, "otra-contraseña-larga", larga, larga])
    monkeypatch.setattr("getpass.getpass", lambda *_a, **_k: next(respuestas))
    ruta = tmp_path / "auth.json"
    conf = tmp_path / "c.toml"
    conf.write_text(f'auth_path = "{ruta}"\n', encoding="utf-8")
    assert main(["--config", str(conf), "usuario", "ana"]) == 0
    assert Auth(ruta).check("ana", larga, "192.0.2.1")
    texto = capsys.readouterr().out
    assert "al menos 12" in texto and "No coinciden" in texto


def test_usuario_cancelado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fin(*_a: object, **_k: object) -> str:
        raise EOFError

    monkeypatch.setattr("getpass.getpass", fin)
    ruta = tmp_path / "auth.json"
    conf = tmp_path / "c.toml"
    conf.write_text(f'auth_path = "{ruta}"\n', encoding="utf-8")
    assert main(["--config", str(conf), "usuario", "ana"]) == 130
    assert not ruta.exists()


def test_usuario_crea(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("getpass.getpass", lambda *_a, **_k: "una-contraseña-larga")
    ruta = tmp_path / "auth.json"
    conf = tmp_path / "c.toml"
    conf.write_text(f'auth_path = "{ruta}"\n', encoding="utf-8")
    assert main(["--config", str(conf), "usuario", "ana"]) == 0
    assert Auth(ruta).check("ana", "una-contraseña-larga", "192.0.2.1")


def test_serve_sin_usuario_avisa(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    conf = tmp_path / "c.toml"
    conf.write_text(f'auth_path = "{tmp_path / "no.json"}"\n', encoding="utf-8")
    assert main(["--config", str(conf), "serve"]) == 2
    assert "bandeja usuario" in capsys.readouterr().err


def test_config_explicita_inexistente_falla(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        main(["--config", str(tmp_path / "no.toml"), "serve"])


def test_el_flag_config_llega_a_los_runs_por_entorno(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BANDEJA_CONFIG", "previo")  # se restaura al acabar el test
    conf = tmp_path / "c.toml"
    conf.write_text(f'auth_path = "{tmp_path / "no.json"}"\n', encoding="utf-8")
    main(["--config", str(conf), "serve"])
    import os

    assert os.environ["BANDEJA_CONFIG"] == str(conf.resolve())


def test_puerto_por_defecto_8790() -> None:
    from bandeja.cli import _parser

    assert _parser().parse_args(["serve"]).port is None  # sin flag, el de la config
    assert _parser().parse_args(["serve", "--port", "9100"]).port == 9100
    from bandeja.config import Config

    assert Config().port == 8790


def test_serve_arranca_en_local_y_apaga_rapido(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import uvicorn

    visto: dict[str, object] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: visto.update(kw))
    auth = tmp_path / "auth.json"
    crear_usuario(auth, "ana", "una-contraseña-larga")
    conf = tmp_path / "c.toml"
    conf.write_text(
        f'auth_path = "{auth}"\ndata_dir = "{tmp_path / "datos"}"\nport = 9200\n', encoding="utf-8"
    )
    monkeypatch.setenv("BANDEJA_CONFIG", str(conf))
    assert main(["serve"]) == 0
    assert visto["timeout_graceful_shutdown"] == 5
    assert visto["host"] == "127.0.0.1"
    assert visto["port"] == 9200
    assert (tmp_path / "datos").is_dir()


def test_serve_el_flag_port_gana_a_la_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import uvicorn

    visto: dict[str, object] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: visto.update(kw))
    auth = tmp_path / "auth.json"
    crear_usuario(auth, "ana", "una-contraseña-larga")
    conf = tmp_path / "c.toml"
    conf.write_text(f'auth_path = "{auth}"\ndata_dir = "{tmp_path}"\nport = 9200\n')
    monkeypatch.setenv("BANDEJA_CONFIG", str(conf))
    assert main(["serve", "--port", "9300"]) == 0
    assert visto["port"] == 9300


def test_serve_encuentra_claude_aunque_no_este_en_el_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude = tmp_path / ".local" / "bin" / "claude"
    claude.parent.mkdir(parents=True)
    claude.write_text("#!/bin/sh\n")
    claude.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "vacia"))
    _claude_al_alcance()
    assert shutil.which("claude") == str(claude)
    path = os.environ["PATH"]
    _claude_al_alcance()  # ya se encuentra: el PATH no cambia
    assert os.environ["PATH"] == path
