"""`install.sh` sin red ni Docker: uv, git, claude y systemctl son falsos y HOME es de prueba.

Las distribuciones limpias se prueban a mano con `tests/contenedor/instalador.py`.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "install.sh"
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="install.sh es de sh")

# Lo mínimo del sistema que usa el script: el PATH de la prueba no lleva nada más.
UTILES = (
    "sh",
    "cat",
    "uname",
    "id",
    "sed",
    "grep",
    "sort",
    "tail",
    "head",
    "tr",
    "wc",
    "rm",
    "dirname",
    "mkdir",
    "chmod",
    "ln",
    "mv",
    "readlink",
    "sleep",
)

UV = """\
echo "uv $*" >> "$HOME/llamadas"
case "$1 $2" in
  "tool dir") if [ "${3:-}" = --bin ]; then echo "$HOME/.local/bin"; else echo "$HOME/tools"; fi ;;
  "tool install")
    d="$HOME/tools/bandeja"
    mkdir -p "$HOME/.local/bin" "$d/bin" "$d/lib/python3.13/site-packages/bandeja-0.4.0.dist-info"
    printf '#!/bin/sh\\necho "bandeja $*" >> "$HOME/llamadas"\\n' > "$d/bin/bandeja"
    chmod +x "$d/bin/bandeja"
    ln -sf "$d/bin/bandeja" "$HOME/.local/bin/bandeja" ;;
  "tool list") echo "bandeja v0.4.0" ;;
esac
"""
GIT = """\
if [ "$1" = ls-remote ]; then
  printf 'x\\trefs/tags/v0.9.0\\nx\\trefs/tags/v0.10.0\\nx\\trefs/tags/v1.0.0-rc1\\n'
fi
"""


class Equipo:
    def __init__(self, raiz: Path) -> None:
        self.home = raiz / "casa"
        self.bin = raiz / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        for nombre in UTILES:
            ruta = shutil.which(nombre)
            assert ruta, nombre
            (self.bin / nombre).symlink_to(ruta)
        self.falso("uv", UV)
        self.falso("git", GIT)
        self.falso("claude", "echo '{\"loggedIn\": true}'\n")
        self.falso("systemctl", 'echo "systemctl $*" >> "$HOME/llamadas"\n')
        self.falso("launchctl", 'echo "launchctl $*" >> "$HOME/llamadas"\n')

    def falso(self, nombre: str, cuerpo: str) -> None:
        (self.bin / nombre).unlink(missing_ok=True)  # puede ser un enlace a la de verdad
        (self.bin / nombre).write_text(f"#!/bin/sh\n{cuerpo}", encoding="utf-8")
        (self.bin / nombre).chmod(0o755)

    def llamadas(self) -> str:
        f = self.home / "llamadas"
        return f.read_text(encoding="utf-8") if f.exists() else ""

    def instalar(
        self, *args: str, guion: str | None = None, **entorno: str
    ) -> "subprocess.CompletedProcess[str]":
        """Como `curl … | sh`: el script entra por la entrada estándar."""
        return subprocess.run(
            ["sh", "-s", "--", "--no-interactive", *args],
            input=SCRIPT.read_text(encoding="utf-8") if guion is None else guion,
            env={"HOME": str(self.home), "PATH": str(self.bin), **entorno},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )


@pytest.fixture
def equipo(tmp_path: Path) -> Equipo:
    return Equipo(tmp_path)


def test_instala_la_ultima_etiqueta_y_deja_init_pendiente(equipo: Equipo) -> None:
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    assert "scrollbuilder@v0.10.0" in equipo.llamadas()
    assert " init" in r.stdout
    assert "bandeja init" not in equipo.llamadas()  # sin terminal no hay a quién preguntar


def test_version_y_origen_eligen_la_fuente(equipo: Equipo, tmp_path: Path) -> None:
    assert equipo.instalar(BANDEJA_VERSION="v0.9.0").returncode == 0
    assert "scrollbuilder@v0.9.0" in equipo.llamadas()
    rueda = tmp_path / "bandeja-0.4.0-py3-none-any.whl"
    rueda.touch()
    assert equipo.instalar(BANDEJA_ORIGEN=str(rueda)).returncode == 0
    assert str(rueda) in equipo.llamadas()
    r = equipo.instalar(BANDEJA_ORIGEN=str(tmp_path / "no-esta"))
    assert r.returncode == 1 and "does not exist" in r.stderr


RESUMEN = "Bandeja móvil para Claude Code: chats y tablero"
UNIDAD = "ExecStart=/x/python -m bandeja --config {} serve\n"
PLIST = "<string>-m</string>\n<string>bandeja</string>\n"
ORIGEN = 'git = "https://github.com/sergimassabates1/bandeja?rev=v0.9.0"'


def _ya_instalada(equipo: Equipo, requisitos: str, resumen: str = RESUMEN) -> None:
    tool = equipo.home / "tools/bandeja"
    info = tool / "lib/python3.13/site-packages/bandeja-0.4.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Name: bandeja\nSummary: {resumen}\n", encoding="utf-8")
    (tool / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{requisitos}]\nentrypoints = [\n    {{ name = "bandeja" }},\n]\n',
        encoding="utf-8",
    )
    (tool / "bin").mkdir()
    (tool / "bin/bandeja").write_text("#!/bin/sh\n", encoding="utf-8")
    (tool / "bin/bandeja").chmod(0o755)
    (equipo.home / ".local/bin").mkdir(parents=True)
    (equipo.home / ".local/bin/bandeja").symlink_to(tool / "bin/bandeja")


def _escribir(ruta: Path, texto: str) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def _servicio(equipo: Equipo) -> Path:
    config = equipo.home / ".config/bandeja/config.toml"
    unidad = _escribir(equipo.home / ".config/systemd/user/bandeja.service", UNIDAD.format(config))
    plist = _escribir(equipo.home / "Library/LaunchAgents/com.bandeja.serve.plist", PLIST)
    return plist if os.uname().sysname == "Darwin" else unidad


def test_actualizar_respeta_extras_y_solo_reinicia_el_servicio(equipo: Equipo) -> None:
    _ya_instalada(equipo, f'{{ name = "bandeja", extras = ["voz"], {ORIGEN} }}')
    servicio = _servicio(equipo)
    antes = servicio.read_text(encoding="utf-8")
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    assert "bandeja[voz] @ git+" in equipo.llamadas()
    assert "restart bandeja.service" in equipo.llamadas() or "kickstart" in equipo.llamadas()
    assert "bandeja init" not in equipo.llamadas()
    assert servicio.read_text(encoding="utf-8") == antes


def test_con_paquetes_propios_usa_upgrade_y_avisa_de_la_etiqueta(equipo: Equipo) -> None:
    _ya_instalada(equipo, f'{{ name = "bandeja", {ORIGEN} }},\n{{ name = "mi-extension" }}')
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    assert "uv tool upgrade --reinstall-package bandeja bandeja" in equipo.llamadas()
    assert "tool install" not in equipo.llamadas()
    assert "still on v0.9.0" in r.stdout and "scrollbuilder@v0.10.0" in r.stdout


@pytest.mark.parametrize(
    ("requisitos", "resumen"),
    [
        ('{ name = "bandeja" }', "Otra cosa que también se llama así"),
        ('{ name = "bandeja", git = "https://example.com/otro/bandeja" }', RESUMEN),
    ],
)
def test_no_sustituye_una_herramienta_de_uv_ajena(
    equipo: Equipo, requisitos: str, resumen: str
) -> None:
    _ya_instalada(equipo, requisitos, resumen)
    r = equipo.instalar()
    assert r.returncode == 1 and "Nothing was changed" in r.stderr and "->" in r.stderr
    assert "tool install" not in equipo.llamadas() and "upgrade" not in equipo.llamadas()


def test_no_pisa_un_scrollbuilder_ajeno(equipo: Equipo) -> None:
    """Si `uv tool install --force` sobrescribe el programa `scrollbuilder` de otro."""
    propio = _escribir(equipo.home / ".local/bin/scrollbuilder", "#!/bin/sh\necho mio\n")
    r = equipo.instalar()
    assert r.returncode == 1 and "another program" in r.stderr
    assert "tool install" not in equipo.llamadas()
    assert propio.read_text(encoding="utf-8") == "#!/bin/sh\necho mio\n"


def test_desinstalar_con_un_scrollbuilder_ajeno_no_lo_borra(equipo: Equipo) -> None:
    """Si otro programa llamado `scrollbuilder` impide desinstalar, o la desinstalación lo borra."""
    _ya_instalada(equipo, '{ name = "bandeja" }')
    # Como `uv`: al desinstalar borra sus órdenes por la ruta, sean de quien sean.
    equipo.falso(
        "uv",
        UV + 'case "$1 $2" in "tool uninstall") rm -f "$HOME/.local/bin/scrollbuilder" ;; esac\n',
    )
    ajeno = _escribir(equipo.home / ".local/bin/scrollbuilder", "#!/bin/sh\necho mio\n")
    r = equipo.instalar("--uninstall")
    assert r.returncode == 0, r.stderr
    assert "uv tool uninstall bandeja" in equipo.llamadas()
    assert ajeno.read_text(encoding="utf-8") == "#!/bin/sh\necho mio\n"


def test_actualiza_una_instalacion_venida_del_repo_scrollbuilder(equipo: Equipo) -> None:
    """Si quien instaló desde `scrollbuilder` ya no puede actualizar («viene de otro repositorio»)."""
    origen = 'git = "https://github.com/sergimassabates1/scrollbuilder"'
    _ya_instalada(equipo, f'{{ name = "bandeja", {origen} }}')
    _servicio(equipo)
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    assert "tool install" in equipo.llamadas()


def test_una_instalacion_del_repo_antiguo_pasa_al_nuevo(equipo: Equipo) -> None:
    """El repo público cambió de nombre: quien instaló desde `bandeja` sigue pudiendo actualizar."""
    _ya_instalada(equipo, f'{{ name = "bandeja", {ORIGEN} }}')
    _servicio(equipo)
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    assert "git+https://github.com/sergimassabates1/scrollbuilder@v0.10.0" in equipo.llamadas()


@pytest.mark.parametrize("opciones", [(), ("--uninstall",)])
def test_no_toca_un_ejecutable_ni_un_servicio_ajenos(
    equipo: Equipo, opciones: tuple[str, ...]
) -> None:
    propio = _escribir(equipo.home / ".local/bin/bandeja", "#!/bin/sh\necho mio\n")
    r = equipo.instalar(*opciones)
    assert r.returncode == 1 and "another program" in r.stderr
    assert propio.read_text(encoding="utf-8") == "#!/bin/sh\necho mio\n"
    propio.unlink()
    unidad = _escribir(equipo.home / ".config/systemd/user/bandeja.service", "ExecStart=/x/otro\n")
    plist = _escribir(equipo.home / "Library/LaunchAgents/com.bandeja.serve.plist", "otro\n")
    r = equipo.instalar(*opciones)
    assert r.returncode == 1 and "does not run this program" in r.stderr
    assert unidad.exists() and plist.exists()
    assert "tool install" not in equipo.llamadas() and "tool uninstall" not in equipo.llamadas()


def test_avisa_cuando_cae_a_main(equipo: Equipo) -> None:
    equipo.falso("git", '[ "$1" != ls-remote ]\n')
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    assert (
        "could not read the release tags" in r.stdout and "scrollbuilder@main" in equipo.llamadas()
    )


def _con_acceso_remoto(equipo: Equipo) -> tuple[Path, Path]:
    config = equipo.home / ".config/bandeja"
    _escribir(config / "config.toml", "port = 8790\n")
    _escribir(config / "acceso.json", '{\n "modo": "tailscale"\n}')
    token = _escribir(config / "secretos/cloudflare.token", "x")
    orden = f"cloudflared tunnel run --token-file {token}\n"
    unidad = _escribir(
        equipo.home / ".config/systemd/user/bandeja-cloudflared.service", f"ExecStart={orden}"
    )
    plist = _escribir(equipo.home / "Library/LaunchAgents/com.bandeja.cloudflared.plist", orden)
    equipo.falso(
        "tailscale",
        'echo "tailscale $*" >> "$HOME/llamadas"\n'
        '[ "$2" != status ] || '
        'printf "https://equipo.example (tailnet only)\\n|-- / proxy http://127.0.0.1:8790\\n"\n',
    )
    return (plist if os.uname().sysname == "Darwin" else unidad), token


def test_desinstalar_apaga_primero_el_acceso_remoto(equipo: Equipo) -> None:
    _ya_instalada(equipo, '{ name = "bandeja" }')
    servicio = _servicio(equipo)
    tunel, token = _con_acceso_remoto(equipo)
    r = equipo.instalar("--uninstall")
    assert r.returncode == 0, r.stderr
    llamadas = equipo.llamadas()
    assert "tailscale serve --https=443 off" in llamadas
    assert llamadas.index("--https=443 off") < llamadas.index("uv tool uninstall bandeja")
    assert "bandeja-cloudflared" in llamadas or "com.bandeja.cloudflared" in llamadas
    assert not tunel.exists() and not token.exists() and not servicio.exists()


def _publicada(puerto: int, donde: str = "", ruta: str = "/") -> str:
    return f"https://equipo.example{donde} (tailnet only)\n|-- {ruta} proxy http://127.0.0.1:{puerto}\n"


AJENA = _publicada(8790)


@pytest.mark.parametrize(
    ("config", "publicado", "apagados"),
    [
        ("port = 8791\n", _publicada(8791), ["443"]),
        ("  port = 8791  # el mío\n", _publicada(8791), ["443"]),
        ("port = 8791\n", AJENA, []),
        ("port = 8791\n", AJENA + "\n" + _publicada(8791, ":8443"), ["8443"]),
        ("port = 8791\n", AJENA + "|-- /mio proxy http://127.0.0.1:8791\n", []),
        (None, AJENA, []),
        ("port = = 8790\n", AJENA, []),
        ("[ext.x]\nport = 8790\n", AJENA, []),
    ],
    ids=["mia", "espacios", "ajena", "mia-8443", "compartida", "borrada", "rota", "en-tabla"],
)
def test_desinstalar_solo_apaga_en_tailscale_lo_que_apunta_a_su_puerto(
    equipo: Equipo, config: str | None, publicado: str, apagados: list[str]
) -> None:
    """Otra app puede estar publicada en el 443, en el 8790 de siempre: esa no se toca."""
    _ya_instalada(equipo, '{ name = "bandeja" }')
    _servicio(equipo)
    _con_acceso_remoto(equipo)
    otra = equipo.home / "otra/config.toml"
    _escribir(otra.parent / "acceso.json", '{\n "modo": "tailscale"\n}')
    if config is not None:
        _escribir(otra, config)
    _escribir(equipo.home / ".config/systemd/user/bandeja.service", UNIDAD.format(otra))
    estado = _escribir(equipo.home / "serve.txt", publicado)
    equipo.falso(
        "tailscale",
        f'echo "tailscale $*" >> "$HOME/llamadas"\n[ "$2" != status ] || cat "{estado}"\n',
    )
    r = equipo.instalar("--uninstall")
    assert r.returncode == 0, r.stderr
    llamadas = equipo.llamadas().splitlines()
    assert [x for x in llamadas if x.startswith("tailscale") and x.endswith(" off")] == [
        f"tailscale serve --https={n} off" for n in apagados
    ]
    sin_puerto = config is None or "8790" in config
    assert ("did not turn off anything" in r.stdout) is sin_puerto


def test_si_no_entiende_lo_que_publica_su_puerto_no_quita_nada(equipo: Equipo) -> None:
    _ya_instalada(equipo, '{ name = "bandeja" }')
    servicio = _servicio(equipo)
    _con_acceso_remoto(equipo)
    equipo.falso("tailscale", '[ "$2" != status ] || echo "otro formato 127.0.0.1:8790"\n')
    r = equipo.instalar("--uninstall")
    assert r.returncode == 1 and "Nothing was removed" in r.stderr
    assert servicio.exists()


@pytest.mark.parametrize("cual", ["tailscale", "tunel"])
def test_si_no_puede_apagar_el_acceso_no_quita_nada(equipo: Equipo, cual: str) -> None:
    _ya_instalada(equipo, '{ name = "bandeja" }')
    servicio = _servicio(equipo)
    tunel, token = _con_acceso_remoto(equipo)
    if cual == "tailscale":
        equipo.falso(
            "tailscale",
            '[ "$2" = status ] && printf "https://equipo.example (tailnet only)\\n'
            '|-- / proxy http://127.0.0.1:8790\\n"\n',
        )
    else:
        # systemctl falla; en macOS, bootout falla y el servicio sigue cargado.
        equipo.falso("systemctl", "exit 1\n")
        equipo.falso("launchctl", '[ "$1" = print ]\n')
    r = equipo.instalar("--uninstall")
    assert r.returncode == 1 and "removed" in r.stderr and "->" in r.stderr
    assert servicio.exists() and tunel.exists() and token.exists()
    assert "tool uninstall" not in equipo.llamadas()


@pytest.mark.parametrize(("falta", "aviso"), [("git", "git is missing"), ("uv", "uv is missing")])
def test_sin_requisitos_para_y_dice_que_hacer(equipo: Equipo, falta: str, aviso: str) -> None:
    (equipo.bin / falta).unlink()
    r = equipo.instalar()
    assert r.returncode == 1 and aviso in r.stderr and "->" in r.stderr
    # El enlace a incidencias se enseña, no se abre ni se envía (el PATH de prueba no tiene curl).
    assert "github.com/sergimassabates1/scrollbuilder/issues/new" in r.stderr
    assert "tool install" not in equipo.llamadas()


def test_sin_claude_instala_y_da_el_enlace(equipo: Equipo) -> None:
    (equipo.bin / "claude").unlink()
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    assert "https://code.claude.com/docs/en/setup" in r.stdout
    assert "tool install" in equipo.llamadas()


def test_claude_fuera_del_path_se_da_con_la_ruta_completa(equipo: Equipo) -> None:
    """Si Claude Code se acaba de instalar, en esa terminal `claude` a secas no existe."""
    local = equipo.home / ".local" / "bin"
    local.mkdir(parents=True)
    (equipo.bin / "claude").unlink()
    (local / "claude").write_text("#!/bin/sh\necho '{\"loggedIn\": false}'\n", encoding="utf-8")
    (local / "claude").chmod(0o755)
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    assert f"{local}/claude auth login" in r.stdout


def test_dry_run_y_ayuda_no_cambian_nada(equipo: Equipo) -> None:
    for opcion in ("--dry-run", "--help"):
        r = equipo.instalar(opcion)
        assert r.returncode == 0, r.stderr
    assert "tool install" not in equipo.llamadas()
    assert not (equipo.home / ".local").exists()


@pytest.mark.parametrize("quitar", [6, 12, 40, 2000, 6000])
def test_descarga_cortada_no_ejecuta_nada(equipo: Equipo, quitar: int) -> None:
    r = equipo.instalar(guion=SCRIPT.read_text(encoding="utf-8")[:-quitar])
    assert equipo.llamadas() == ""
    assert "==>" not in r.stdout


def test_desinstalar_quita_servicio_y_programa_y_conserva_datos(equipo: Equipo) -> None:
    _ya_instalada(equipo, '{ name = "bandeja" }')
    servicio = _servicio(equipo)
    config = _escribir(equipo.home / ".config/bandeja/config.toml", "x\n")
    r = equipo.instalar("--uninstall")
    assert r.returncode == 0, r.stderr
    assert "uv tool uninstall bandeja" in equipo.llamadas()
    assert not servicio.exists()
    assert config.exists() and str(config.parent) in r.stdout


def _en_terminal(equipo: Equipo, teclas: str, *args: str) -> str:
    """Como `curl … | sh` en una terminal: el guion entra por una tubería y lo tecleado, por /dev/tty."""
    import pty

    pid, fd = pty.fork()
    if pid == 0:  # pragma: no cover - el proceso hijo
        orden = 'cat "$1" | { shift; sh -s -- "$@"; }'
        os.execve(
            str(equipo.bin / "sh"),
            ["sh", "-c", orden, "sh", str(SCRIPT), *args],
            {"HOME": str(equipo.home), "PATH": str(equipo.bin)},
        )
    os.write(fd, teclas.encode())
    salida = b""
    while True:
        try:
            trozo = os.read(fd, 4096)
        except OSError:  # la terminal se cierra al acabar
            break
        if not trozo:
            break
        salida += trozo
    os.close(fd)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0, salida.decode()
    return salida.decode()


@pytest.mark.parametrize(("teclas", "con_voz"), [("\n", True), ("n\n", False)])
def test_instalacion_nueva_pregunta_por_el_dictado(
    equipo: Equipo, teclas: str, con_voz: bool
) -> None:
    """Si quien instala no puede dictar al acabar (Enter no pone la voz) o la recibe tras decir que no."""
    (equipo.bin / "claude").unlink()  # sin `claude` ni `curl` no se ofrece nada más
    salida = _en_terminal(equipo, teclas)
    assert "400 MB" in salida and "500 MB" in salida
    assert ("bandeja[voz] @ git+" in equipo.llamadas()) is con_voz


def test_sin_terminal_no_pone_la_voz_y_las_opciones_mandan(equipo: Equipo) -> None:
    """Si una instalación por script descarga la voz sin que nadie lo pida, o `--voice` no hace nada."""
    r = equipo.instalar("--dry-run")
    assert "no terminal" in r.stdout and "[voz]" not in r.stdout
    assert equipo.instalar().returncode == 0
    assert "[voz]" not in equipo.llamadas()
    assert equipo.instalar("--voice").returncode == 0  # sobre lo que dejó la anterior
    assert "bandeja[voz] @ git+" in equipo.llamadas()


@pytest.mark.parametrize(
    ("extras", "opciones", "queda"),
    [
        ("", (), ""),
        ("", ("--voice",), "[voz]"),
        ('extras = ["voz"], ', ("--no-voice",), ""),
        ('extras = ["reunion", "voz"], ', (), "[reunion,voz]"),
        ('extras = ["reunion"], ', ("--voice",), "[reunion,voz]"),
        ('extras = ["reunion", "voz"], ', ("--no-voice",), "[reunion]"),
    ],
)
def test_actualizar_conserva_lo_elegido(
    equipo: Equipo, extras: str, opciones: tuple[str, ...], queda: str
) -> None:
    """Si una actualización quita la voz, la añade sin que se pida o no deja cambiar de idea."""
    _ya_instalada(equipo, f'{{ name = "bandeja", {extras}{ORIGEN} }}')
    _servicio(equipo)
    salida = _en_terminal(equipo, "\n", *opciones)  # hay terminal: aun así no pregunta
    assert "400 MB" not in salida
    # Con las reuniones puestas, quitar el dictado no se puede separar: tiene que decirlo.
    assert ("dictation stays" in salida) == (queda == "[reunion]")
    pedido = equipo.llamadas().split("--reinstall-package bandeja ")[1].splitlines()[0]
    assert pedido.startswith(f"bandeja{queda} @ git+" if queda else "git+")


def test_si_la_voz_no_se_puede_instalar_instala_sin_ella(equipo: Equipo) -> None:
    """Si en un equipo sin paquetes de voz, decir que sí deja a la persona sin programa."""
    equipo.falso("uv", 'case "$*" in *"[voz]"*) exit 1 ;; esac\n' + UV)
    r = equipo.instalar("--voice")
    assert r.returncode == 0, r.stderr
    assert "trying without it" in r.stdout
    assert "tool install" in equipo.llamadas() and "[voz]" not in equipo.llamadas()


def test_lo_preparado_en_el_movil_llega_a_init(equipo: Equipo) -> None:
    """Si el código del móvil se pierde por el camino, con sesión de Claude o sin ella."""
    r = equipo.instalar("--setup=eyJ2IjoxfQ")
    assert r.returncode == 0, r.stderr
    equipo.falso("claude", "echo '{\"loggedIn\": false}'\n")
    r = equipo.instalar("--setup=eyJ2IjoxfQ")
    assert "init --desde-movil eyJ2IjoxfQ" in r.stdout
    r = equipo.instalar("--setup=x;id")
    assert r.returncode == 1 and "phone code is not valid" in r.stderr


def test_con_terminal_init_recibe_el_codigo(equipo: Equipo) -> None:
    ayuda = 'case "$*" in *--help*) echo "--desde-movil CODIGO" ;; esac'
    equipo.falso("uv", UV.replace("/llamadas\"\\n'", f"/llamadas\"\\n{ayuda}\\n'"))
    _en_terminal(equipo, "n\n", "--setup=eyJ2IjoxfQ")
    assert "bandeja init --desde-movil eyJ2IjoxfQ" in equipo.llamadas()


def _desde_el_menu(equipo: Equipo) -> "subprocess.CompletedProcess[str]":
    """El lanzador del `.deb` con el PATH del menú y una terminal que hereda su entorno."""
    equipo.falso("xdg-terminal-exec", 'exec "$@"\n')
    return subprocess.run(
        [str(SCRIPT.parent / "deb" / "launch")],
        env={
            "HOME": str(equipo.home),
            "PATH": str(equipo.bin),
            "SCROLLBUILDER_SHARE": str(SCRIPT.parent),
            # Sin release de la que bajar: los tests no salen a la red.
            "SCROLLBUILDER_RELEASES": f"file://{equipo.home}/release",
        },
        stdin=subprocess.DEVNULL,
        start_new_session=True,  # sin /dev/tty: no hay a quién preguntar
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_desde_el_menu_encuentra_claude_de_nvm_sin_ejecutar_el_perfil(equipo: Equipo) -> None:
    (equipo.bin / "claude").unlink()
    for version, sesion in (("v9.11.0", "false"), ("v22.1.0", "true")):
        carpeta = equipo.home / ".nvm" / "versions" / "node" / version / "bin"
        carpeta.mkdir(parents=True)
        (carpeta / "claude").write_text("#!/usr/bin/env node\n", encoding="utf-8")
        (carpeta / "node").write_text(
            f"#!/bin/sh\necho '{{\"loggedIn\": {sesion}}}'\n", encoding="utf-8"
        )
        (carpeta / "claude").chmod(0o755)
        (carpeta / "node").chmod(0o755)
    for perfil in (".bashrc", ".profile"):
        (equipo.home / perfil).write_text('echo perfil >> "$HOME/llamadas"\n', encoding="utf-8")
    r = _desde_el_menu(equipo)
    assert r.returncode == 0, r.stderr
    assert "To finish the setup" in r.stdout
    assert "Claude Code" not in r.stdout  # ni «not installed» ni «no session»: usa la v22
    assert "perfil" not in equipo.llamadas()


def test_desde_el_menu_las_ordenes_valen_en_una_terminal_nueva(equipo: Equipo) -> None:
    """El lanzador añade ~/.local/bin a su PATH; la terminal que abra después la persona, no."""
    local = equipo.home / ".local" / "bin"
    local.mkdir(parents=True)
    (equipo.bin / "uv").rename(local / "uv")
    (equipo.bin / "claude").rename(local / "claude")
    (local / "claude").write_text("#!/bin/sh\necho '{\"loggedIn\": false}'\n", encoding="utf-8")
    r = _desde_el_menu(equipo)
    assert r.returncode == 0, r.stderr
    assert f"1. {local}/claude auth login" in r.stdout
    assert f"2. {local}/bandeja init" in r.stdout
    assert f"Run: {local}/uv tool update-shell" in r.stdout


@pytest.mark.parametrize(
    ("config", "bilingue"),
    [
        (None, False),  # instalación nueva: solo inglés
        ("[web]\nport = 8790\n", True),  # config de antes del idioma: líneas en los dos
        ('idioma = "en"\n[web]\nport = 8790\n', False),  # ya elegido en inglés
    ],
)
def test_idioma_del_instalador(equipo: Equipo, config: str | None, bilingue: bool) -> None:
    if config is not None:
        _escribir(equipo.home / ".config/bandeja/config.toml", config)
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    salida = r.stdout + r.stderr
    assert ("ES:" in salida) is bilingue, salida
    assert (" / " in salida) is bilingue, salida


@pytest.mark.parametrize(
    ("entorno", "bilingue"),
    [
        ({"LANG": "es_ES.UTF-8"}, True),
        ({"LANG": "es_ES.UTF-8", "LC_ALL": "en_US.UTF-8"}, False),
        ({"LANG": "et_EE.UTF-8"}, False),
    ],
)
def test_una_instalacion_nueva_en_un_equipo_en_espanol(
    equipo: Equipo, entorno: dict[str, str], bilingue: bool
) -> None:
    r = equipo.instalar(**entorno)
    assert r.returncode == 0, r.stderr
    assert ("ES:" in r.stdout + r.stderr) is bilingue, r.stdout + r.stderr


def _sin_git_ni_claude(equipo: Equipo) -> None:
    """Un Ubuntu recién puesto: `sudo`, `apt-get`, `curl` y `claude` falsos que hacen lo mínimo."""
    (equipo.bin / "git").unlink()
    (equipo.bin / "claude").unlink()
    (equipo.bin / "bash").symlink_to(str(equipo.bin / "sh"))
    equipo.falso("id", "echo 1000\n")
    equipo.falso("sudo", 'echo "sudo $*" >> "$HOME/llamadas"\n"$@"\n')
    git = "#!/bin/sh\\n" + 'echo "x refs/tags/v0.10.0"'
    equipo.falso(
        "apt-get",
        f'[ "$2" != update ] || exit 100\n'  # un repositorio ajeno roto
        f"[ \"$2\" != install ] || {{ printf '%b\\n' '{git}' > '{equipo.bin}/git'; "
        f"chmod +x '{equipo.bin}/git'; }}\n",
    )
    claude = (
        "#!/bin/sh\n"
        'echo "claude $*" >> "$HOME/llamadas"\n'
        '[ "$2" != login ] || : > "$HOME/sesion"\n'
        '[ "$2" != status ] || { [ -f "$HOME/sesion" ] && echo \'{"loggedIn": true}\'; }\n'
    )
    _escribir(equipo.home / "claude.falso", claude)
    equipo.falso(
        "curl",
        'echo "curl $*" >> "$HOME/llamadas"\n'
        'echo \'mkdir -p "$HOME/.local/bin"; cat "$HOME/claude.falso" > "$HOME/.local/bin/claude"; '
        'chmod +x "$HOME/.local/bin/claude"\'\n',
    )


def test_lo_que_falta_se_instala_con_permiso_y_llega_a_init(equipo: Equipo) -> None:
    """Si a quien le falta git y Claude Code se le vuelve a dejar con órdenes por escribir."""
    _sin_git_ni_claude(equipo)
    salida = _en_terminal(equipo, "\n\n\n\n\n")  # git, dictado, Claude Code, sesión
    llamadas = equipo.llamadas()
    assert "sudo apt-get -qq install -y -o DPkg::Lock::Timeout=120 git" in llamadas
    assert "claude.ai/install.sh" in llamadas
    assert llamadas.index("claude auth login") < llamadas.index("bandeja init")
    assert "To finish the setup" not in salida


@pytest.mark.parametrize(
    ("teclas", "queda"),
    [("\nn\n", "claude.ai/install.sh | bash"), ("\n\nn\n", "claude auth login")],
    ids=["sin-claude", "sin-sesion"],
)
def test_decir_que_no_deja_la_orden_para_copiar(equipo: Equipo, teclas: str, queda: str) -> None:
    """Si decir que no instala algo igualmente, o se da un enlace en vez de la orden."""
    _sin_git_ni_claude(equipo)
    salida = _en_terminal(equipo, "\n" + teclas)
    assert "To finish the setup" in salida and queda in salida.split("To finish the setup")[1]
    assert "claude auth login\n" not in equipo.llamadas()
    assert "bandeja init" not in equipo.llamadas()


def test_ctrl_c_en_el_inicio_de_sesion_dice_lo_que_queda(equipo: Equipo) -> None:
    """Si cortar el inicio de sesión mata el instalador y no dice cómo terminar."""
    _sin_git_ni_claude(equipo)
    falso = equipo.home / "claude.falso"
    falso.write_text(
        falso.read_text().replace(': > "$HOME/sesion"', "{ kill -INT $PPID; exit 130; }")
    )
    salida = _en_terminal(equipo, "\n\n\n\n\n")
    assert "claude auth login" in salida.split("To finish the setup")[1]


def test_sin_permiso_o_sin_terminal_no_se_instala_nada(equipo: Equipo) -> None:
    """Si git se instala con sudo sin que nadie haya dicho que sí."""
    _sin_git_ni_claude(equipo)
    r = equipo.instalar()
    assert r.returncode == 1 and "git is missing" in r.stderr
    assert equipo.llamadas() == ""


def test_con_todo_puesto_no_hay_preguntas_nuevas(equipo: Equipo) -> None:
    """Si quien ya tiene git, uv y Claude Code con sesión ve más preguntas que la del dictado."""
    salida = _en_terminal(equipo, "n\n")
    assert salida.count("[Y/n]") == 1 and "400 MB" in salida


def test_en_mac_abre_el_instalador_de_git_y_sigue_solo(equipo: Equipo) -> None:
    """Si en un Mac sin herramientas de desarrollo se vuelve a parar en vez de esperar a git."""
    _sin_git_ni_claude(equipo)
    equipo.falso("uname", "echo Darwin\n")
    git = 'echo "x refs/tags/v0.10.0"'
    equipo.falso(
        "xcode-select",
        f"echo xcode-select >> \"$HOME/llamadas\"\nprintf '#!/bin/sh\\n%s\\n' '{git}' > '{equipo.bin}/git'\n"
        f"chmod +x '{equipo.bin}/git'\n",
    )
    _en_terminal(equipo, "\n\n\n\n\n")
    llamadas = equipo.llamadas()
    assert "xcode-select" in llamadas and "sudo" not in llamadas
    assert "bandeja init" in llamadas


@pytest.mark.parametrize(
    ("so", "encontrado", "vale"),
    [
        ("wsl", "/mnt/c/Users/ana/AppData/claude", False),
        ("linux", "/mnt/d/ana/.local/bin/claude", True),
        ("wsl", "/home/ana/.local/bin/claude", True),
        ("wsl", "", False),
    ],
    ids=["el-de-windows", "disco-en-mnt-sin-wsl", "el-de-linux", "ninguno"],
)
def test_el_claude_de_windows_no_cuenta_en_wsl(so: str, encontrado: str, vale: bool) -> None:
    funcion = re.search(r"^have_claude\(\) \{.*?^\}", SCRIPT.read_text("utf-8"), re.M | re.S)
    assert funcion
    guion = f"SO={so}\ncommand() {{ echo '{encontrado}'; }}\n{funcion.group(0)}\nhave_claude"
    assert (subprocess.run(["sh", "-c", guion], check=False).returncode == 0) is vale


def test_actualizar_sin_claude_no_dice_que_no_hay_nada_instalado(equipo: Equipo) -> None:
    (equipo.bin / "claude").unlink()
    config = equipo.home / ".config" / "bandeja"
    config.mkdir(parents=True, exist_ok=True)
    (config / "auth.json").write_text("{}", encoding="utf-8")
    salida = _en_terminal(equipo, "n\n")
    assert "nothing has been installed" not in salida
    assert "I will offer to install it" not in salida


def _actualizandose_sola(equipo: Equipo) -> Path:
    """Como la deja el actualizador: las órdenes y el servicio apuntan a su lanzador."""
    _ya_instalada(equipo, f'{{ name = "bandeja", {ORIGEN} }}')
    lanzador = equipo.home / ".local/share/bandeja/versiones/bin/bandeja"
    _escribir(lanzador, '#!/bin/sh\necho "lanzador $*" >> "$HOME/llamadas"\n').chmod(0o755)
    for nombre in ("bandeja", "scrollbuilder"):
        (equipo.home / ".local/bin" / nombre).unlink(missing_ok=True)
        (equipo.home / ".local/bin" / nombre).symlink_to(lanzador)
    _escribir(
        equipo.home / ".config/systemd/user/bandeja.service",
        f"[Service]\nExecStart={lanzador} serve\n",
    )
    return lanzador


def test_suelta_el_actualizador_solo_con_el_programa_ya_instalado(equipo: Equipo) -> None:
    _actualizandose_sola(equipo)
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    llamadas = equipo.llamadas()
    assert llamadas.index("tool install") < llamadas.index("lanzador actualizar soltar")


@pytest.mark.parametrize("que", ["comprobacion", "instalacion"])
def test_si_no_llega_a_instalar_no_suelta_el_actualizador(equipo: Equipo, que: str) -> None:
    _actualizandose_sola(equipo)
    if que == "comprobacion":
        _escribir(equipo.home / ".local/bin/otro", "#!/bin/sh\n")
        (equipo.home / ".local/bin/scrollbuilder").unlink()
        _escribir(equipo.home / ".local/bin/scrollbuilder", "#!/bin/sh\n")
    else:
        equipo.falso("uv", UV.replace('"tool install")', '"tool install") exit 1 ;;\n  "nada")'))
    r = equipo.instalar()
    assert r.returncode != 0
    assert "actualizar soltar" not in equipo.llamadas()


def test_si_la_version_instalada_no_sabe_soltar_quita_el_temporizador(equipo: Equipo) -> None:
    lanzador = _actualizandose_sola(equipo)
    _escribir(lanzador, "#!/bin/sh\nexit 2\n")
    unidades = equipo.home / ".config/systemd/user"
    temporizador = _escribir(unidades / "bandeja-actualizar.timer", "[Timer]\n")
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    if os.uname().sysname != "Darwin":
        assert "disable --now bandeja-actualizar.timer" in equipo.llamadas()
    assert not temporizador.exists()


def _mac_que_se_actualizaba_sola(equipo: Equipo) -> Path:
    """Un Mac con el LaunchAgent del actualizador puesto. Devuelve su plist."""
    equipo.falso("uname", "echo Darwin\n")
    _ya_instalada(equipo, '{ name = "bandeja" }')
    _servicio(equipo)
    agentes = equipo.home / "Library/LaunchAgents"
    (agentes / "com.bandeja.actualizar.plist").write_text("<plist/>")
    lanzador = equipo.home / ".local/share/bandeja/versiones/bin/bandeja"
    lanzador.parent.mkdir(parents=True)
    # Como una versión que no sabe `actualizar soltar`: el script tiene que poder quitarlo solo.
    lanzador.write_text("#!/bin/sh\nexit 2\n")
    lanzador.chmod(0o755)
    return agentes / "com.bandeja.actualizar.plist"


def test_en_mac_desinstalar_quita_tambien_el_agente_del_actualizador(equipo: Equipo) -> None:
    agente = _mac_que_se_actualizaba_sola(equipo)
    r = equipo.instalar("--uninstall")
    assert r.returncode == 0, r.stderr
    assert not agente.exists() and not agente.with_name("com.bandeja.serve.plist").exists()
    assert re.search(r"launchctl bootout gui/\d+/com\.bandeja\.actualizar\n", equipo.llamadas())


def test_en_mac_reinstalar_vuelve_a_cargar_el_servicio_si_se_actualizaba_sola(
    equipo: Equipo,
) -> None:
    """Con `kickstart`, launchd seguiría arrancando el lanzador y la versión que puso el
    actualizador, no la recién instalada."""
    _mac_que_se_actualizaba_sola(equipo)
    r = equipo.instalar()
    assert r.returncode == 0, r.stderr
    llamadas = equipo.llamadas()
    assert re.search(r"bootout gui/\d+/com\.bandeja\.serve\n", llamadas)
    assert re.search(r"bootstrap gui/\d+ \S+com\.bandeja\.serve\.plist\n", llamadas)
    assert "kickstart" not in llamadas
