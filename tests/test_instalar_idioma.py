"""`bandeja init` y `doctor` hablan el idioma de la instalación."""

import base64
import json
import re
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from bandeja import i18n, instalar
from bandeja.cli import main
from bandeja.config import cargar_config

# Restos de español en una línea en inglés (sin contar órdenes entre comillas invertidas).
ESPANOL = re.compile(
    r"[áéíóúñ¿¡]|\b(el|la|los|las|que|con|sin|para|del|hay|está|ejecuta|mira|usuario|sistema|"
    r"contraseña|arranque)\b",
    re.IGNORECASE,
)


@pytest.fixture
def equipo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un equipo nuevo, sin red ni systemd de verdad, con la web contestando como propia."""
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "BANDEJA_CONFIG"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(instalar.shutil, "which", lambda n: f"/opt/bin/{n}")
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    monkeypatch.setattr(instalar, "web_responde", lambda p, e=0.0: False)
    monkeypatch.setattr(instalar, "dueno_del_puerto", lambda p, e=None: (None, ""))
    return tmp_path


def _sistema(
    *, sesion: bool = True, systemd: bool = True, falla: str = ""
) -> Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]:
    def ejec(argv: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        if argv[1:3] == ["auth", "status"]:
            return subprocess.CompletedProcess(argv, 0, json.dumps({"loggedIn": sesion}), "")
        if argv[0] in ("systemctl", "loginctl") and (not systemd or falla in argv):
            return subprocess.CompletedProcess(argv, 1, "", "denied")
        return subprocess.CompletedProcess(argv, 0, "inactive\n", "")

    return ejec


def _ingles(lineas: list[str]) -> None:
    """Fuera las órdenes, las rutas y las direcciones, no queda español."""
    ayuda = getattr(instalar, "AYUDA_FALLO", None)  # va en los dos idiomas a propósito
    for linea in "\n".join(x for x in lineas if x != ayuda).splitlines():
        limpia = re.sub(r"`[^`]*`|--[a-z-]+ <[^>]*>|\S*/\S*", "", linea)
        assert not ESPANOL.search(limpia), linea


@pytest.mark.parametrize(
    "caso",
    [{"sesion": False}, {"systemd": False}, {"falla": "restart"}, {"falla": "enable-linger"}],
)
def test_init_en_un_equipo_nuevo_habla_ingles(equipo: Path, caso: dict[str, object]) -> None:
    salida: list[str] = []
    instalar.init(
        None,
        usuario="ana",
        password="una-contrasena-larga",
        abrir=False,
        ejec=_sistema(**caso),  # type: ignore[arg-type]
        salida=salida.append,
    )
    assert i18n.idioma() == "en"
    assert any("→" in x for x in salida), salida  # trae el arreglo
    _ingles(salida)


@pytest.mark.parametrize("sistema", ["linux", "wsl", "mac", None])
def test_doctor_sin_nada_instalado_habla_ingles(
    equipo: Path, monkeypatch: pytest.MonkeyPatch, sistema: str | None
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: sistema)
    monkeypatch.setattr(instalar.shutil, "which", lambda n: None)
    salida: list[str] = []
    ejec = _sistema(systemd=sistema != "wsl")
    assert instalar.doctor(None, informe=True, ejec=ejec, salida=salida.append) == 1
    _ingles(salida)


def test_doctor_con_la_config_rota_sigue_en_su_idioma(equipo: Path) -> None:
    ruta = equipo / "config.toml"
    ruta.write_text('idioma = "en"\nport = "mal\n', encoding="utf-8")
    salida: list[str] = []
    assert instalar.doctor(ruta, ejec=_sistema(), salida=salida.append) == 1
    assert "Fix it or delete it" in "\n".join(salida)


def test_en_espanol_como_antes(equipo: Path) -> None:
    ruta = equipo / "config.toml"
    ruta.write_text('idioma = "es"\n', encoding="utf-8")
    salida: list[str] = []
    assert instalar.doctor(ruta, ejec=_sistema(sesion=False), salida=salida.append) == 1
    texto = "\n".join(salida)
    assert "✗ claude: sesión: sin sesión iniciada" in texto
    assert "→ Créalo con `bandeja usuario <nombre>` o `bandeja init`" in texto


def test_quien_ya_la_usaba_sigue_en_espanol(equipo: Path) -> None:
    ruta = equipo / ".config" / "bandeja" / "config.toml"
    ruta.parent.mkdir(parents=True)
    (ruta.parent / "auth.json").write_text("{}", encoding="utf-8")
    instalar.fijar_idioma(ruta)
    assert i18n.idioma() == "es"


def test_los_errores_de_init_antes_de_instalar(
    equipo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["init", "--no-interactivo"]) == 2
    assert "no user: pass `--usuario <name>`" in capsys.readouterr().err
    assert main(["init", "--desde-movil", "roto!"]) == 2
    assert "phone code is not valid" in capsys.readouterr().err
    # El idioma elegido en el móvil manda en una instalación nueva.
    codigo = base64.urlsafe_b64encode(json.dumps({"v": 1, "l": "es"}).encode()).decode()
    assert main(["init", "--no-interactivo", "--desde-movil", codigo.rstrip("=")]) == 2
    assert "sin usuario" in capsys.readouterr().err


def test_las_preguntas_de_la_terminal_en_ingles(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from bandeja import cli

    i18n.fijar("en")
    respuestas = iter(["corta", "una-contrasena-larga", "otra", "x" * 12, "x" * 12])
    preguntas: list[str] = []
    monkeypatch.setattr(cli.getpass, "getpass", lambda p: preguntas.append(p) or next(respuestas))
    assert cli._pedir_password() == "x" * 12
    _ingles([capsys.readouterr().out, *preguntas])


@pytest.mark.parametrize(
    "entorno,idioma",
    [
        ({}, "en"),
        ({"LANG": "en_US.UTF-8"}, "en"),
        ({"LANG": "es_ES.UTF-8"}, "es"),
        ({"LANG": "es_MX.UTF-8", "LC_ALL": ""}, "es"),
        ({"LANG": "es_ES.UTF-8", "LC_MESSAGES": "en_GB.UTF-8"}, "en"),
        ({"LANG": "en_US.UTF-8", "LC_ALL": "es_AR.UTF-8"}, "es"),
        ({"LANG": "et_EE.UTF-8"}, "en"),
    ],
)
def test_una_instalacion_nueva_habla_como_el_equipo(
    equipo: Path, monkeypatch: pytest.MonkeyPatch, entorno: dict[str, str], idioma: str
) -> None:
    for var, valor in entorno.items():
        monkeypatch.setenv(var, valor)
    ruta = equipo / "config.toml"
    instalar.fijar_idioma(ruta)
    assert i18n.idioma() == idioma
    assert instalar.crear_config(ruta)
    assert cargar_config(ruta).idioma == idioma


def test_lo_elegido_en_el_movil_manda_sobre_el_equipo(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANG", "es_ES.UTF-8")
    ruta = equipo / "config.toml"
    assert instalar.crear_config(ruta, idioma_elegido="en")
    assert cargar_config(ruta).idioma == "en"
