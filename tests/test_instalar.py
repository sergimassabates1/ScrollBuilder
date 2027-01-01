import json
import plistlib
import re
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from bandeja import instalar
from bandeja.auth import Auth
from bandeja.cli import main
from bandeja.config import Config, cargar_config, dir_datos, huella_instalacion
from bandeja.permisos import reglas_git
from bandeja.plugins import Plugins

PASS = "una-contraseña-larga"
PUERTO_OCUPADO = instalar.puerto_ocupado  # la de verdad: `conftest` la sustituye en cada test


class Sistema:
    """Un equipo de mentira: anota cada comando y contesta como se le diga."""

    def __init__(self, *, sesion: bool = True, systemd: bool = True, linger: bool = True) -> None:
        self.llamadas: list[list[str]] = []
        self.sesion = sesion
        self.systemd = systemd
        self.linger = linger

    def __call__(self, argv: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        self.llamadas.append(list(argv))
        if argv[1:3] == ["auth", "status"]:
            return subprocess.CompletedProcess(argv, 0, json.dumps({"loggedIn": self.sesion}), "")
        if argv[:2] == ["loginctl", "enable-linger"] and not self.linger:
            return subprocess.CompletedProcess(argv, 1, "", "Access denied")
        if argv[:2] == ["systemctl", "--user"] and not self.systemd:
            return subprocess.CompletedProcess(argv, 1, "", "Failed to connect to bus")
        if argv[:3] == ["systemctl", "--user", "is-active"]:
            return subprocess.CompletedProcess(argv, 0, "active\n", "")
        if argv[:3] == ["systemctl", "--user", "is-enabled"]:
            return subprocess.CompletedProcess(argv, 0, "enabled\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")


def _ok(nombre: str) -> instalar.Comprobacion:
    return instalar.Comprobacion(nombre, "ok", "")


FIJAR_IDIOMA = instalar.fijar_idioma


@pytest.fixture(autouse=True)
def _mensajes_en_espanol(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un equipo de prueba es nuevo y hablaría inglés: estos tests miran el español. El idioma
    que toca en cada caso se prueba en `test_instalar_idioma.py`."""
    monkeypatch.setattr(instalar, "fijar_idioma", lambda *a: None)


@pytest.fixture
def equipo_sin_web(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """HOME y XDG en una carpeta de prueba, con `claude` y `uv` «instalados»; la web, la real."""
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "BANDEJA_CONFIG"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(
        instalar.shutil,
        "which",
        lambda n: f"/opt/bin/{n}" if n in {"claude", "uv", "node"} else None,
    )
    monkeypatch.setattr(
        instalar, "probar_login", lambda *a: instalar.Comprobacion("login", "ok", "ok")
    )
    return tmp_path


@pytest.fixture
def equipo(equipo_sin_web: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Lo mismo, con una web de mentira que es la de esta instalación (con su huella)."""

    def mia(_puerto: int) -> dict[str, object]:
        ruta = instalar.ruta_config()
        cfg = cargar_config(ruta if ruta.exists() else None)
        return {"bandeja": True, "instalacion": huella_instalacion(cfg.data_dir)}

    monkeypatch.setattr(instalar, "web_responde", lambda p, e=0.0: True)
    monkeypatch.setattr(instalar, "salud_de", lambda p: mia(p))
    return equipo_sin_web


def _init(ejec: Sistema, salida: list[str], **kw: object) -> int:
    base: dict[str, object] = {
        "usuario": "ana",
        "password": PASS,
        "abrir": False,
    }
    return instalar.init(None, ejec=ejec, salida=salida.append, **(base | kw))  # type: ignore[arg-type]


def test_init_linux_crea_config_usuario_y_unidad(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    ejec, salida = Sistema(), []
    assert _init(ejec, salida) == 0, salida
    cfg = equipo / ".config" / "bandeja"
    assert "port = 8790" in (cfg / "config.toml").read_text(encoding="utf-8")
    assert (cfg / "auth.json").stat().st_mode & 0o777 == 0o600
    assert Auth(cfg / "auth.json").check("ana", PASS, "192.0.2.1")
    unidad = (equipo / ".config/systemd/user/bandeja.service").read_text(encoding="utf-8")
    assert f"ExecStart={sys.executable} -m bandeja --config {cfg / 'config.toml'} serve" in unidad
    assert "Environment=PATH=/opt/bin:" in unidad
    assert "WantedBy=default.target" in unidad
    sd = [c[2:4] for c in ejec.llamadas if c[:2] == ["systemctl", "--user"]]
    assert sd[1][:1] == ["daemon-reload"] or ["daemon-reload"] in [x[:1] for x in sd]
    assert ["enable", "bandeja.service"] in sd and ["restart", "bandeja.service"] in sd
    assert any(c[:2] == ["loginctl", "enable-linger"] for c in ejec.llamadas)


def test_init_linux_avisa_si_no_se_puede_activar_linger(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    salida: list[str] = []
    assert _init(Sistema(linger=False), salida) == 0, salida
    assert any(x.startswith("! arranque automático") and "enable-linger" in x for x in salida), (
        salida
    )


def test_init_no_pisa_config_ni_usuario(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    assert _init(Sistema(), []) == 0
    cfg = equipo / ".config" / "bandeja"
    (cfg / "config.toml").write_text("port = 9001\n", encoding="utf-8")
    antes = (cfg / "auth.json").read_text(encoding="utf-8")
    assert _init(Sistema(), [], usuario="otra", password="otra-contraseña-larga") == 0
    assert (cfg / "config.toml").read_text(encoding="utf-8") == "port = 9001\n"
    assert (cfg / "auth.json").read_text(encoding="utf-8") == antes


def test_init_mac_instala_launchd(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "mac")
    ejec, salida = Sistema(), []
    assert _init(ejec, salida) == 0, salida
    plist = plistlib.loads((equipo / "Library/LaunchAgents/com.bandeja.serve.plist").read_bytes())
    assert plist["Label"] == "com.bandeja.serve"
    assert plist["ProgramArguments"][:3] == [sys.executable, "-m", "bandeja"]
    assert plist["ProgramArguments"][-1] == "serve"
    assert plist["RunAtLoad"] is True
    assert plist["EnvironmentVariables"]["PATH"].startswith("/opt/bin")
    lc = [c[1] for c in ejec.llamadas if c[0] == "launchctl"]
    assert lc == ["bootout", "bootstrap", "kickstart"]
    assert not any(c[0] == "systemctl" for c in ejec.llamadas)


def test_init_sin_sesion_de_claude_no_toca_nada(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    salida: list[str] = []
    assert _init(Sistema(sesion=False), salida) == 1
    assert "claude auth login" in "\n".join(salida)
    assert not (equipo / ".config").exists()


def test_un_paso_que_falla_dice_como_arreglarlo_y_donde_contarlo_sin_enviar_nada(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    envios: list[object] = []

    def sin_red(*a: object, **_k: object) -> None:
        envios.append(a)  # `_apuntar_init` se traga las excepciones: se comprueba al final
        raise OSError("el instalador no puede mandar nada solo")

    monkeypatch.setattr("socket.socket.connect", sin_red)
    monkeypatch.setattr(instalar.shutil, "which", lambda n: None if n == "claude" else f"/bin/{n}")
    salida: list[str] = []
    assert _init(Sistema(), salida) == 1
    texto = "\n".join(salida)
    assert "Instala Claude Code" in texto
    assert salida[-1] == instalar.AYUDA_FALLO and instalar.INCIDENCIA_INSTALAR in salida[-1]
    assert not envios


def test_init_sin_claude(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    monkeypatch.setattr(instalar.shutil, "which", lambda n: "/opt/bin/uv" if n == "uv" else None)
    salida: list[str] = []
    assert _init(Sistema(), salida) == 1
    assert "no está en el PATH" in "\n".join(salida)


def test_init_wsl_sin_systemd_explica_como_activarlo(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "wsl")
    monkeypatch.setattr(instalar, "web_responde", lambda p, e=0.0: False)
    salida: list[str] = []
    assert _init(Sistema(systemd=False), salida) == 0  # instalada: se arranca a mano
    texto = "\n".join(salida)
    assert "/etc/wsl.conf" in texto and "systemd=true" in texto
    assert "Instalada. Arráncala con `scrollbuilder serve`" in texto
    assert not (equipo / ".config/systemd/user/bandeja.service").exists()
    assert (equipo / ".config/bandeja/auth.json").is_file()  # lo demás sí queda hecho


@pytest.mark.parametrize("interop", [True, False])
def test_init_wsl_sujeta_la_distro_o_avisa(
    equipo: Path, monkeypatch: pytest.MonkeyPatch, interop: bool
) -> None:
    """WSL apaga la distro al cerrar la ventana: o queda un `wsl.exe` abierto, o se dice."""
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "wsl")
    monkeypatch.setattr(instalar, "web_responde", lambda p, e=0.0: True)
    monkeypatch.setattr(instalar, "comprobar_web", lambda *a, **k: _ok("web"))
    monkeypatch.setattr(instalar, "probar_login", lambda *a: _ok("login"))
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu-24.04")
    sistema = Sistema()

    def ejec(argv: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        if argv[0].endswith("wsl.exe") and not interop:
            return subprocess.CompletedProcess(argv, 126, "", "Exec format error")
        return sistema(argv)

    salida: list[str] = []
    assert _init(ejec, salida) == 0, salida
    carpeta = equipo / ".config/systemd/user"
    sujeta = carpeta / "bandeja-wsl.service"
    assert sujeta.is_file() is interop
    assert ("Wants=bandeja-wsl.service" in (carpeta / "bandeja.service").read_text()) is interop
    assert ("WSL apaga Scroll Builder" in "\n".join(salida)) is not interop
    if interop:
        assert "-d Ubuntu-24.04 --exec sleep infinity" in sujeta.read_text()
    assert any(c[:2] == ["loginctl", "enable-linger"] for c in sistema.llamadas)


def test_ejecutar_un_binario_que_no_arranca_no_revienta(tmp_path: Path) -> None:
    """En WSL sin interop `wsl.exe` existe, pero Linux no lo puede ejecutar."""
    exe = tmp_path / "wsl.exe"
    exe.write_bytes(b"\x00\x01\x02\x03")
    exe.chmod(0o755)
    r = instalar.ejecutar([str(exe)])
    assert r.returncode == 126 and r.stderr


def test_init_sin_servicio(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    monkeypatch.setattr(instalar, "web_responde", lambda p, e=0.0: False)
    ejec, salida = Sistema(), []
    assert _init(ejec, salida, servicio=False) == 0
    assert not (equipo / ".config/systemd").exists()
    assert not any(c[0] in {"systemctl", "loginctl"} for c in ejec.llamadas)
    assert "scrollbuilder serve" in "\n".join(salida)


def test_init_sin_usuario_ni_contrasena(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    assert _init(Sistema(), [], usuario=None, password=None) == 1


def test_init_pregunta_usuario_solo_con_los_requisitos_bien(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    preguntas: list[str] = []

    def pedir(_u: str | None, _p: str | None) -> tuple[str, str]:
        preguntas.append("usuario")
        return "ana", PASS

    sin_datos: dict[str, object] = {"usuario": None, "password": None, "pedir": pedir}
    assert _init(Sistema(sesion=False), [], **sin_datos) == 1
    assert preguntas == []
    assert _init(Sistema(), [], **sin_datos) == 0
    assert preguntas == ["usuario"]


@pytest.mark.parametrize(
    ("sistema", "entorno", "hay"),
    [
        ("linux", {}, False),
        ("linux", {"DISPLAY": ":0"}, True),
        ("linux", {"DISPLAY": ":0", "SSH_CONNECTION": "x"}, False),
        ("mac", {}, True),
    ],
)
def test_solo_abre_navegador_con_escritorio(
    monkeypatch: pytest.MonkeyPatch, sistema: instalar.Sistema, entorno: dict[str, str], hay: bool
) -> None:
    for var in ("DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION"):
        monkeypatch.delenv(var, raising=False)
    for var, valor in entorno.items():
        monkeypatch.setenv(var, valor)
    assert instalar.hay_escritorio(sistema) is hay


def test_unidad_con_espacios_y_porcentajes() -> None:
    texto = instalar.texto_unidad(Path("/home/a b/c%d.toml"), "/x:/y")
    assert '"/home/a b/c%%d.toml"' in texto
    assert 'Environment="PATH=/x:/y"' not in texto  # sin espacios no lleva comillas
    assert "Environment=PATH=/x:/y" in texto


def test_doctor_dice_que_falla(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    monkeypatch.setattr(instalar, "web_responde", lambda p, e=0.0: False)
    salida: list[str] = []
    assert instalar.doctor(ejec=Sistema(sesion=False), salida=salida.append) == 1
    texto = "\n".join(salida)
    assert "✗ claude: sesión" in texto
    assert "✗ usuario" in texto and "bandeja usuario" in texto
    assert "! arranque automático: no instalado" in texto  # sin exigir es un aviso
    assert "✗ web" in texto


def test_doctor_en_verde_tras_init(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    assert _init(Sistema(), []) == 0
    salida: list[str] = []
    assert instalar.doctor(servicio_exigido=True, ejec=Sistema(), salida=salida.append) == 0, salida


def test_doctor_servicio_parado_falla(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    assert _init(Sistema(), []) == 0

    class Parado(Sistema):
        def __call__(self, argv: Sequence[str]) -> "subprocess.CompletedProcess[str]":
            if argv[:3] == ["systemctl", "--user", "is-active"]:
                return subprocess.CompletedProcess(argv, 3, "failed\n", "")
            return super().__call__(argv)

    salida: list[str] = []
    assert instalar.doctor(ejec=Parado(), salida=salida.append) == 1
    assert "✗ arranque automático: bandeja.service: failed" in "\n".join(salida)


def test_login_con_cookie_secure_en_loopback_es_aviso(monkeypatch: pytest.MonkeyPatch) -> None:
    class Resp:
        headers: ClassVar[dict[str, str]] = {"set-cookie": "bandeja_sesion=x; HttpOnly; Secure"}

        def __enter__(self) -> "Resp":
            return self

        def __exit__(self, *a: object) -> None:
            return None

    monkeypatch.setattr(instalar.urllib.request, "urlopen", lambda *a, **k: Resp())
    assert instalar.probar_login(8790, "ana", PASS).estado == "aviso"


def test_cli_usuario_password_stdin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    ruta = tmp_path / "auth.json"
    conf = tmp_path / "c.toml"
    conf.write_text(f'auth_path = "{ruta}"\n', encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO(PASS + "\n"))
    assert main(["--config", str(conf), "usuario", "ana", "--password-stdin"]) == 0
    assert Auth(ruta).check("ana", PASS, "192.0.2.1")
    assert PASS not in capsys.readouterr().out


def test_cli_usuario_password_stdin_corta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    ruta = tmp_path / "auth.json"
    conf = tmp_path / "c.toml"
    conf.write_text(f'auth_path = "{ruta}"\n', encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO("corta\n"))
    assert main(["--config", str(conf), "usuario", "ana", "--password-stdin"]) == 2
    assert not ruta.exists()
    assert "12" in capsys.readouterr().err


def test_cli_init_no_interactivo_sin_usuario(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    conf = tmp_path / "c.toml"
    conf.write_text(f'auth_path = "{tmp_path / "auth.json"}"\n', encoding="utf-8")
    assert main(["--config", str(conf), "init", "--no-interactivo"]) == 2
    assert "--password-stdin" in capsys.readouterr().err


# --- El servidor de otra persona en mi puerto no da verde ------------------------------


class Web:
    """Un servidor HTTP de verdad en un puerto libre, con las respuestas que se le digan."""

    def __init__(self, rutas: dict[str, tuple[int, object]]) -> None:
        def handler_for(rutas: dict[str, tuple[int, object]]) -> type[BaseHTTPRequestHandler]:
            class H(BaseHTTPRequestHandler):
                def do_GET(self) -> None:
                    codigo, cuerpo = rutas.get(self.path, (404, {"error": "no"}))
                    datos = json.dumps(cuerpo).encode()
                    self.send_response(codigo)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(datos)))
                    self.end_headers()
                    self.wfile.write(datos)

                def log_message(self, *a: object) -> None:
                    return None

            return H

        self.srv = HTTPServer(("127.0.0.1", 0), handler_for(rutas))
        self.puerto: int = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def cerrar(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


class Puerto:
    """`ss` y `ps` de mentira: dicen qué proceso escucha y con qué argumentos se lanzó."""

    def __init__(self, pid: int | None, args: str, servicio_pid: int = 0) -> None:
        self.pid, self.args, self.servicio_pid = pid, args, servicio_pid

    def __call__(self, argv: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        if argv[0] == "ss":
            if self.pid is None:
                return subprocess.CompletedProcess(argv, 0, "", "")
            salida = f'LISTEN 0 5 127.0.0.1:8790 0.0.0.0:* users:(("python3",pid={self.pid},fd=5))'
            return subprocess.CompletedProcess(argv, 0, salida, "")
        if argv[0] == "systemctl":  # `show -p MainPID`: el pid del servicio, si lo hay
            return subprocess.CompletedProcess(argv, 0, f"{self.servicio_pid}\n", "")
        if argv[0] == "ps":
            return subprocess.CompletedProcess(argv, 0, self.args + "\n", "")
        return subprocess.CompletedProcess(argv, 127, "", "")


@pytest.fixture
def ocupado(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Web]]:
    """Un servidor de mentira hace de puerto de siempre, y `init` mira los puertos de verdad."""
    servidores: list[Web] = []

    def poner(rutas: dict[str, tuple[int, object]] | None = None) -> Web:
        servidores.append(Web(rutas or {}))
        monkeypatch.setattr(instalar, "puerto_ocupado", PUERTO_OCUPADO)
        monkeypatch.setattr(instalar, "PUERTO_POR_DEFECTO", servidores[-1].puerto)
        return servidores[-1]

    yield poner
    for s in servidores:
        s.cerrar()


def test_puerto_ocupado_ve_quien_escucha() -> None:
    web = Web({})
    try:
        assert PUERTO_OCUPADO(web.puerto)
    finally:
        web.cerrar()
    assert not PUERTO_OCUPADO(web.puerto)


def test_init_con_el_puerto_ocupado_elige_otro_y_lo_dice(
    equipo_sin_web: Path, monkeypatch: pytest.MonkeyPatch, ocupado: Callable[..., Web]
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    ajeno, salida = ocupado(), []
    ejec = Sistema()
    assert _init(ejec, salida, servicio=False) == 0, salida
    puerto = cargar_config(instalar.ruta_config()).port
    assert puerto > ajeno.puerto
    aviso = f"El {ajeno.puerto} lo usa otro programa: este Scroll Builder va en el {puerto}"
    assert any(aviso in x for x in salida), salida
    cookie = cargar_config(instalar.ruta_config()).cookie
    assert re.fullmatch(r"bandeja_sesion_[a-z]{8}", cookie), cookie
    assert any(f"http://127.0.0.1:{puerto}" in x for x in salida), salida


def test_el_servicio_y_el_navegador_usan_el_puerto_elegido(
    equipo: Path, monkeypatch: pytest.MonkeyPatch, ocupado: Callable[..., Web]
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    monkeypatch.setattr(instalar, "hay_escritorio", lambda s: True)
    abiertas: list[str] = []
    monkeypatch.setattr(instalar, "abrir_navegador", lambda s, url: abiertas.append(url))
    ajeno = ocupado()
    # `equipo` contesta la web y la huella; la del puerto de siempre es de otro.
    mia = instalar.salud_de
    monkeypatch.setattr(instalar, "salud_de", lambda p: None if p == ajeno.puerto else mia(p))
    assert _init(Sistema(), [], abrir=True) == 0
    puerto = cargar_config(instalar.ruta_config()).port
    assert puerto != ajeno.puerto
    assert abiertas == [f"http://127.0.0.1:{puerto}"]


def test_el_puerto_de_esta_misma_instalacion_no_se_cambia(
    equipo_sin_web: Path, monkeypatch: pytest.MonkeyPatch, ocupado: Callable[..., Web]
) -> None:
    """Se borró la config con su servicio en marcha: al reinstalar sigue en su puerto."""
    huella = huella_instalacion(dir_datos())
    mia = ocupado(
        {
            "/api/yo": (401, {}),
            "/api/salud": (200, {"bandeja": True, "instalacion": huella}),
        }
    )
    ruta = equipo_sin_web / "config.toml"
    assert instalar.puerto_para_instalar(ruta, Puerto(None, "")) == (mia.puerto, True)


def test_una_config_que_ya_existe_no_cambia_de_puerto(
    equipo_sin_web: Path, monkeypatch: pytest.MonkeyPatch, ocupado: Callable[..., Web]
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    ajeno = ocupado()
    ruta = instalar.ruta_config()
    ruta.parent.mkdir(parents=True)
    texto = f"port = {ajeno.puerto}\n"
    ruta.write_text(texto, encoding="utf-8")
    salida: list[str] = []
    _init(Sistema(), salida, servicio=False)
    assert ruta.read_text(encoding="utf-8") == texto
    assert not any("lo usa otro programa" in x for x in salida), salida


def test_la_cookie_propia_se_queda_y_el_login_la_busca(
    equipo: Path, monkeypatch: pytest.MonkeyPatch, ocupado: Callable[..., Web]
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    buscadas: list[str] = []

    def login(puerto: int, usuario: str, password: str, galleta: str) -> instalar.Comprobacion:
        buscadas.append(galleta)
        return instalar.Comprobacion("login", "ok", "ok")

    monkeypatch.setattr(instalar, "probar_login", login)
    ajeno = ocupado()
    mia = instalar.salud_de
    monkeypatch.setattr(instalar, "salud_de", lambda p: None if p == ajeno.puerto else mia(p))
    assert _init(Sistema(), []) == 0
    antes = instalar.ruta_config().read_text(encoding="utf-8")
    assert buscadas == [cargar_config(instalar.ruta_config()).cookie] != ["bandeja_sesion"]
    assert _init(Sistema(), []) == 0
    assert instalar.ruta_config().read_text(encoding="utf-8") == antes


def test_en_el_puerto_de_siempre_la_cookie_no_cambia(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    salida: list[str] = []
    assert _init(Sistema(), salida) == 0
    assert cargar_config(instalar.ruta_config()).cookie == "bandeja_sesion"
    assert "cookie =" not in instalar.ruta_config().read_text(encoding="utf-8")
    assert not any("sin su config" in x for x in salida), salida


def test_sin_config_pero_con_la_suya_en_marcha_en_otro_puerto_lo_mantiene(
    equipo_sin_web: Path, monkeypatch: pytest.MonkeyPatch, ocupado: Callable[..., Web]
) -> None:
    huella = huella_instalacion(dir_datos())
    mia = ocupado(
        {
            "/api/yo": (401, {}),
            "/api/salud": (200, {"bandeja": True, "instalacion": huella}),
        }
    )
    # El de siempre está libre; la suya escucha uno más arriba.
    monkeypatch.setattr(instalar, "PUERTO_POR_DEFECTO", mia.puerto - 1)
    monkeypatch.setattr(instalar, "puerto_ocupado", lambda p: p == mia.puerto)
    ruta = equipo_sin_web / "config.toml"
    assert instalar.puerto_para_instalar(ruta, Puerto(None, "")) == (mia.puerto, True)


def test_si_habia_un_servicio_en_marcha_sin_config_lo_dice(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    unidad = instalar.ruta_unidad()
    unidad.parent.mkdir(parents=True)
    unidad.write_text("ExecStart=/x -m bandeja serve\n", encoding="utf-8")
    salida: list[str] = []
    assert _init(Sistema(), salida) == 0
    assert any("sin su config: ahora va en el 8790" in x for x in salida), salida


@pytest.fixture
def mi_config(equipo_sin_web: Path) -> tuple[Config, Path]:
    ruta = equipo_sin_web / "config.toml"
    ruta.write_text("", encoding="utf-8")
    return cargar_config(ruta), ruta.resolve()


def _con_puerto(cfg: Config, puerto: int) -> Config:
    return cfg.model_copy(update={"port": puerto})


def test_web_puerto_libre_falla_como_siempre(mi_config: tuple[Config, Path]) -> None:
    cfg, ruta = mi_config
    libre = Web({})
    puerto = libre.puerto
    libre.cerrar()
    c = instalar.comprobar_web(_con_puerto(cfg, puerto), ruta, ejec=Puerto(None, ""))
    assert (c.estado, "no responde" in c.detalle) == ("falla", True)


def test_web_de_otra_persona_con_401_no_da_verde(mi_config: tuple[Config, Path]) -> None:
    cfg, ruta = mi_config
    ajeno = Web({"/api/yo": (401, {"error": "sin sesión"})})  # sin /api/salud: no es esta bandeja
    try:
        ejec = Puerto(4242, "/usr/bin/python3 -m otra_app serve --port 8790")
        c = instalar.comprobar_web(_con_puerto(cfg, ajeno.puerto), ruta, ejec=ejec)
    finally:
        ajeno.cerrar()
    assert c.estado == "falla"
    assert (
        "otro servidor en el puerto" in c.detalle and "pid=4242" in c.detalle
    )  # con la salida de ss


def test_web_de_otra_bandeja_con_otra_huella_no_da_verde(mi_config: tuple[Config, Path]) -> None:
    cfg, ruta = mi_config
    otra = Web(
        {
            "/api/yo": (401, {}),
            "/api/salud": (200, {"bandeja": True, "instalacion": "0123456789abcdef"}),
        }
    )
    try:
        c = instalar.comprobar_web(_con_puerto(cfg, otra.puerto), ruta, ejec=Puerto(4242, ""))
    finally:
        otra.cerrar()
    assert c.estado == "falla" and "otro servidor" in c.detalle


def test_web_propia_con_huella_da_verde(mi_config: tuple[Config, Path]) -> None:
    cfg, ruta = mi_config
    propia = Web(
        {
            "/api/yo": (401, {}),
            "/api/salud": (200, {"bandeja": True, "instalacion": huella_instalacion(cfg.data_dir)}),
        }
    )
    try:
        c = instalar.comprobar_web(_con_puerto(cfg, propia.puerto), ruta, ejec=Puerto(None, ""))
    finally:
        propia.cerrar()
    assert (c.estado, "pide login" in c.detalle) == ("ok", True)


def test_web_propia_de_version_anterior_sin_huella_no_se_toma_por_ajena(
    mi_config: tuple[Config, Path],
) -> None:
    cfg, ruta = mi_config
    vieja = Web({"/api/yo": (401, {"error": "sin sesión"})})
    try:
        ejec = Puerto(4242, f"/venv/bin/python -m bandeja --config {ruta} serve")
        c = instalar.comprobar_web(_con_puerto(cfg, vieja.puerto), ruta, ejec=ejec)
    finally:
        vieja.cerrar()
    assert c.estado == "ok" and "versión anterior" in c.detalle


def test_web_sin_huella_y_sin_ver_el_proceso_avisa_y_en_init_falla(
    mi_config: tuple[Config, Path],
) -> None:
    cfg, ruta = mi_config
    web = Web({"/api/yo": (401, {})})
    try:
        cfg2 = _con_puerto(cfg, web.puerto)
        aviso = instalar.comprobar_web(cfg2, ruta, ejec=Puerto(None, ""))
        estricto = instalar.comprobar_web(cfg2, ruta, ejec=Puerto(None, ""), estricto=True)
    finally:
        web.cerrar()
    assert aviso.estado == "aviso" and "no puedo comprobar que sea la tuya" in aviso.detalle
    assert estricto.estado == "falla"


def test_web_sin_huella_del_servicio_de_systemd_es_la_mia(mi_config: tuple[Config, Path]) -> None:
    cfg, ruta = mi_config
    vieja = Web({"/api/yo": (401, {})})
    try:
        ejec = Puerto(4242, "sb serve", servicio_pid=4242)  # otro nombre de proceso, mi servicio
        c = instalar.comprobar_web(_con_puerto(cfg, vieja.puerto), ruta, ejec=ejec)
    finally:
        vieja.cerrar()
    assert c.estado == "ok" and "versión anterior" in c.detalle


def test_bandeja_de_otro_usuario_con_otra_config_no_es_la_mia(
    mi_config: tuple[Config, Path],
) -> None:
    cfg, ruta = mi_config
    vieja = Web({"/api/yo": (401, {})})
    try:
        ejec = Puerto(4242, "/venv/bin/python -m bandeja --config /home/otra/c.toml serve")
        c = instalar.comprobar_web(_con_puerto(cfg, vieja.puerto), ruta, ejec=ejec)
    finally:
        vieja.cerrar()
    assert c.estado == "falla"


def test_doctor_y_init_con_servidor_ajeno_devuelven_error(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    assert _init(Sistema(), []) == 0
    monkeypatch.setattr(instalar, "salud_de", lambda p: None)  # ahora contesta otro programa
    monkeypatch.setattr(instalar, "dueno_del_puerto", lambda p, e=instalar.ejecutar: (4242, "ss"))
    monkeypatch.setattr(instalar, "_es_mi_proceso", lambda *a: False)
    salida: list[str] = []
    assert instalar.doctor(ejec=Sistema(), salida=salida.append) == 1
    assert "✗ web: hay otro servidor en el puerto" in "\n".join(salida)
    salida = []
    assert _init(Sistema(), salida) == 1
    assert "✗ web: hay otro servidor en el puerto" in "\n".join(salida)


def test_informe_no_lleva_datos_personales(
    equipo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import getpass
    import socket

    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    monkeypatch.setattr(getpass, "getuser", lambda: "marisol")
    monkeypatch.setattr(socket, "gethostname", lambda: "portatil-de-marisol.local")
    assert _init(Sistema(), [], usuario="marisol-web") == 0
    # una línea de salida con de todo lo que no debe salir
    sucio = (
        f"{equipo}/.config/bandeja/config.toml, /home/marisol/x, marisol-web, "
        "portatil-de-marisol.local, ana@ejemplo.es, token=abc123, sk-ant-" + "api03-ABCDEFGHIJKL, "
        "ghp_" + "ABCDEFGHIJKLMNOPQRST, 0123456789abcdef0123456789abcdef"
    )
    limpio = instalar.anonimizar(sucio, [*instalar._nombres_propios(None), "marisol-web"])
    for rastro in (
        "marisol",
        "ana@ejemplo.es",
        "abc123",
        "sk-ant",
        "ghp_",
        "0123456789abcdef",
        str(equipo),
    ):
        assert rastro not in limpio, (rastro, limpio)
    assert "~/.config/bandeja/config.toml" in limpio
    salida: list[str] = []
    assert (
        instalar.doctor(servicio_exigido=True, informe=True, ejec=Sistema(), salida=salida.append)
        == 0
    )
    texto = "\n".join(salida)
    assert texto.startswith("Informe de `bandeja doctor`")
    assert str(equipo) not in texto and "marisol" not in texto and "~/" in texto
    assert "✓ web" in texto
    assert main(
        ["--config", str(equipo / ".config" / "bandeja" / "config.toml"), "doctor", "--informe"]
    ) in (0, 1)
    assert str(equipo) not in capsys.readouterr().out


def test_una_instalacion_nueva_no_sube_ni_fusiona_y_se_puede_encender(tmp_path: Path) -> None:
    """Si la config de `init` dejara subir o fusionar, Claude lo haría en el equipo de un
    desconocido sin preguntar; y si encenderlo como dice el comentario no valiera, nadie podría."""
    ruta = tmp_path / "config.toml"
    instalar.crear_config(ruta)
    # Un proyecto añadido después desde la web hereda lo mismo (se escribe al final del fichero).
    proyecto = f'\n[proyectos.web]\nrepo = "{tmp_path}"\nname = "Web"\n'
    ruta.write_text(ruta.read_text(encoding="utf-8") + proyecto, encoding="utf-8")
    allow, deny = reglas_git(cargar_config(ruta).git_de("web"))
    assert {"Bash(git push*)", "Bash(git -C * push*)", "Bash(gh pr merge*)"} <= set(deny)
    assert "Bash(gh pr create*)" in deny
    assert not [r for r in allow if "push" in r or "gh pr" in r]

    encendida = re.sub(r"(push|merge) = false", r"\1 = true", ruta.read_text("utf-8"))
    ruta.write_text(encendida, encoding="utf-8")
    allow, deny = reglas_git(cargar_config(ruta).git_de("web"))
    assert {"Bash(git push origin *)", "Bash(gh pr merge*)"} <= set(allow)
    assert "Bash(gh pr create*)" in deny
    assert "Bash(git push*)" not in deny


def test_una_clave_anadida_al_final_de_la_config_nueva_no_la_rompe(tmp_path: Path) -> None:
    """Si lo que `init` escribe de git abriera una tabla, el `cuentas_url` que la guía manda añadir
    caería dentro y la app no arrancaría; y `doctor` tiene que decir qué clave sobra."""
    ruta = tmp_path / "config.toml"
    instalar.crear_config(ruta)
    with ruta.open("a", encoding="utf-8") as f:
        f.write('cuentas_url = "https://cuentas.ejemplo.com"\n')
    cfg = cargar_config(ruta)
    assert cfg.cuentas_url == "https://cuentas.ejemplo.com"
    assert (cfg.git.push, cfg.git.merge) == (False, False)
    with ruta.open("a", encoding="utf-8") as f:
        f.write("sobra = 1\n")
    assert "sobra: " in instalar.comprobar_config(ruta)[0].detalle


def test_solo_una_instalacion_nueva_trae_lanza_tu_marca(equipo: Path) -> None:
    """Si el plugin de serie no queda puesto al instalar, la persona no lo ve; si volviera al
    repetir `init`, reaparecería uno que ella quitó."""
    assert _init(Sistema(), []) == 0
    caja = Plugins(cargar_config(instalar.ruta_config()).data_dir)
    assert "redes.publicar" in caja.registro()["lanza-tu-marca"]["manifiesto"]["permisos"]
    caja.quitar("lanza-tu-marca")
    assert _init(Sistema(), []) == 0
    assert caja.registro() == {}
