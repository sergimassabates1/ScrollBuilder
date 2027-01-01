"""`bandeja init` y `bandeja doctor`: instalar la bandeja en el equipo y decir qué falla.

`init` hace, en este orden y sin preguntar nada que se pueda deducir:
1. comprueba Python, `uv` y que `claude` tiene la sesión iniciada;
2. crea la config (si no existe) y el usuario de la web;
3. instala el arranque automático (systemd de usuario en Linux y WSL, launchd en macOS);
4. comprueba que la web responde, que el login real funciona y abre http://127.0.0.1:<puerto>.

Nunca lee `~/.claude/` ni imprime nada de la sesión de Claude: solo pregunta a `claude auth status`
si hay sesión. Los comandos del sistema (`systemctl`, `launchctl`) pasan por `ejecutar` para que los
tests no toquen el equipo.
"""

from __future__ import annotations

import contextlib
import getpass
import json
import os
import platform
import plistlib
import re
import secrets
import shutil
import socket
import string
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from bandeja import __version__, desde_movil, i18n, plugins
from bandeja.config import (
    PUERTO_POR_DEFECTO,
    Config,
    cargar_config,
    dir_datos,
    dir_estado,
    huella_instalacion,
    ruta_config,
)
from bandeja.desde_movil import Preparado

Sistema = Literal["linux", "wsl", "mac"]
# Los plugins incluidos que una instalación nueva trae puestos.
DE_SERIE = ("lanza-tu-marca",)
Estado = Literal["ok", "aviso", "falla"]

PYTHON_MIN = (3, 13)
# Cuántos puertos, desde el de siempre, mira `init` al crear la config.
PUERTOS_A_MIRAR = 20
COOKIE = "bandeja_sesion"  # la de serie (`Config.cookie`)
UNIDAD = "bandeja.service"
UNIDAD_WSL = "bandeja-wsl.service"  # solo en WSL
ETIQUETA = "com.bandeja.serve"
ETIQUETA_ACTUALIZAR = "com.bandeja.actualizar"  # la pasada del actualizador (macOS)
INTENTOS_LAUNCHD = 30  # uno por segundo: launchd da 20 s a un proceso para cerrarse
ESPERA_WEB_S = 25.0
RUTAS_BASE = ["/usr/local/bin", "/usr/bin", "/bin", "/opt/homebrew/bin"]

AVISO_BETA = (
    "Scroll Builder está en beta. Cuenta los fallos en "
    "https://github.com/sergimassabates1/scrollbuilder/issues"
)

INCIDENCIA_INSTALAR = (
    "https://github.com/sergimassabates1/scrollbuilder/issues/new?template=installed.yml"
)
# Lo último que ve quien no consigue instalar: la telemetría no lo cuenta (no llegó a decir sí).
AYUDA_FALLO = (
    "¿Sigue fallando? Cuéntalo (es público, no pongas datos personales; no se envía nada solo):\n"
    "Still stuck? Tell us (public, no personal data; nothing is sent automatically):\n"
    f"  {INCIDENCIA_INSTALAR}"
)

PLANTILLA_CONFIG = """\
# Configuración de la bandeja. Todo es opcional; los valores de abajo son los de por defecto.
# Guía completa: README de la bandeja.
port = {port}{cookie}
# Idioma de la app: "en" o "es". Se cambia también en Ajustes.
{idioma}
# hosts = ["127.0.0.1", "localhost"]   # añade aquí el nombre de fuera (Tailscale, un túnel)

# Lo que viene encendido: el Mazo (lo que espera tu respuesta, en cartas), Integraciones (claves y
# Gmail), imágenes, plugins, reuniones, las demos, los objetivos y los reportes de tus proyectos, el
# círculo de «En directo» con el límite de cada proyecto, «Consumo» (en qué se va la suscripción) y
# «Autonomía» (cuánto trabaja Claude sin preguntarte).
# Sin claves ni límites puestos no hacen nada, y los reportes vienen apagados (cada uno gasta
# suscripción), como el informe de consumo de cada lunes: `[ext.consumo] informe_semanal = true`.
# Quita de la lista lo que no quieras.
extensiones = [
  "bandeja.mazo_ext:extension",
  "bandeja.plugins_ext:extension",
  "bandeja.integraciones_ext:extension",
  "bandeja.imagen_ext:extension",
  "bandeja.reunion_ext:extension",
  "bandeja.demos_ext:extension",
  "bandeja.circulo_ext:extension",
  "bandeja.reportes_ext:extension",
  "bandeja.objetivos_ext:extension",
  "bandeja.consumo_ext:extension",
  "bandeja.autonomia_ext:extension",
]

# GitHub: en una instalación nueva Claude hace commits en tu equipo, pero no sube ni fusiona.
# Para encenderlo, cambia a `true` en esta línea lo que quieras y reinicia la web:
# `push` es `git push` (también a `main`) y `merge` es comentar y fusionar los PR que abran otros
# (Scroll Builder nunca los abre). No añadas además una tabla `[git]`: la config no cargaría.
git = {{ push = false, merge = false }}

# Un proyecto es una carpeta donde trabajan las conversaciones. Se añaden desde la web o aquí:
# [proyectos.mi-proyecto]
# repo = "~/ruta/al/proyecto"
# name = "Mi proyecto"

# Servicios que el dictado nunca congela al ceder la GPU (patrones sobre la unidad o el proceso):
# gpu_no_congelar = ["mi-demo"]
"""

PLANTILLA_CONFIG_EN = """\
# Scroll Builder settings. Everything is optional; the values below are the defaults.
# Full guide: the Scroll Builder README.
port = {port}{cookie}
# App language: "en" or "es". You can also change it in Settings.
{idioma}
# hosts = ["127.0.0.1", "localhost"]   # add your outside name here (Tailscale, a tunnel)

# What comes switched on: the Feed (what is waiting for your answer, as cards), Integrations (keys
# and Gmail), images, plugins, meetings, demos, your projects' goals and reports, the "Live" circle
# with each project's limit, "Usage" (where your subscription goes) and "Autonomy" (how much
# Claude works without asking you).
# With no keys or limits set they do nothing, and reports come switched off (each one uses your
# subscription), as does the Monday usage report: `[ext.consumo] informe_semanal = true`.
# Remove whatever you don't want from the list.
extensiones = [
  "bandeja.mazo_ext:extension",
  "bandeja.plugins_ext:extension",
  "bandeja.integraciones_ext:extension",
  "bandeja.imagen_ext:extension",
  "bandeja.reunion_ext:extension",
  "bandeja.demos_ext:extension",
  "bandeja.circulo_ext:extension",
  "bandeja.reportes_ext:extension",
  "bandeja.objetivos_ext:extension",
  "bandeja.consumo_ext:extension",
  "bandeja.autonomia_ext:extension",
]

# GitHub: on a new install Claude commits on your computer, but does not push or merge.
# To switch it on, set to `true` on this line whatever you want and restart the web app:
# `push` is `git push` (to `main` too) and `merge` is commenting and merging PRs that others open
# (Scroll Builder never opens them). Do not also add a `[git]` table: the config would not load.
git = {{ push = false, merge = false }}

# A project is a folder where conversations work. Add them from the web app or here:
# [proyectos.my-project]
# repo = "~/path/to/project"
# name = "My project"

# Services that dictation never freezes when it takes the GPU (patterns on the unit or process):
# gpu_no_congelar = ["my-demo"]
"""

Ejecutor = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]
# Recibe el usuario y la contraseña que ya se tengan y devuelve los dos.
Pedir = Callable[[str | None, str | None], tuple[str, str]]


def _t(texto: str, *huecos: object) -> str:
    """`texto` en el idioma de la instalación, con sus `{0}` rellenos."""
    return i18n.t(texto).format(*huecos)


def _marca(es: str, en: str) -> str:
    """Un hueco entre `<>`: el catálogo conserva el marcado, así que no puede traducirlo."""
    return f"<{en if i18n.idioma() == 'en' else es}>"


def _ya_usada(ruta: Path) -> bool:
    """Quien ya usaba la bandeja sin fichero de config la tenía en español: se queda así."""
    return (ruta.parent / "auth.json").exists() or (dir_datos() / "tablero.db").exists()


def idioma_del_equipo() -> str:
    """El de una instalación nueva: español si el sistema está en español y, si no, inglés."""
    local = next((v for x in ("LC_ALL", "LC_MESSAGES", "LANG") if (v := os.environ.get(x))), "")
    return "es" if re.match(r"es($|[_.@])", local) else "en"


def fijar_idioma(ruta: Path, movil: Preparado | None = None) -> None:
    """Antes del primer mensaje: el idioma de la instalación, exista ya su config o no."""
    if not ruta.exists():
        elegido = movil.idioma if movil else None
        i18n.fijar("es" if _ya_usada(ruta) else elegido or idioma_del_equipo())
        return
    try:
        i18n.fijar(cargar_config(ruta).idioma)
    except Exception:  # config rota: justo cuando más falta hace entender el arreglo
        texto = ""
        with contextlib.suppress(OSError):
            texto = ruta.read_text(encoding="utf-8", errors="replace")
        linea = re.search(r"""^\s*idioma\s*=\s*["'](en|es)["']""", texto, re.MULTILINE)
        i18n.fijar(linea[1] if linea else "es")


def ejecutar(argv: Sequence[str], timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
    """Lanza un comando sin shell. Si no existe, tarda demasiado o no se puede ejecutar,
    devuelve rc 127, 124 o 126."""
    try:
        return subprocess.run(
            list(argv), capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(list(argv), 127, "", _t("no existe {0}", argv[0]))
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(list(argv), 124, "", _t("tardó demasiado"))
    except OSError as e:  # p. ej. `wsl.exe` en un WSL sin interop: «Exec format error»
        return subprocess.CompletedProcess(list(argv), 126, "", str(e))


@dataclass(frozen=True)
class Comprobacion:
    nombre: str
    estado: Estado
    detalle: str
    arreglo: str = ""

    def linea(self) -> str:
        marca = {"ok": "✓", "aviso": "!", "falla": "✗"}[self.estado]
        # `nombre` se queda en español: es la clave que cuenta la telemetría.
        texto = f"{marca} {_t(self.nombre)}: {self.detalle}"
        return f"{texto}\n    → {self.arreglo}" if self.arreglo and self.estado != "ok" else texto


def _version_kernel() -> str:
    try:
        return Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return ""


def detectar_sistema() -> Sistema | None:
    """`wsl` es Linux dentro de Windows; Windows a secas no está soportado."""
    if sys.platform == "darwin":
        return "mac"
    if sys.platform.startswith("linux"):
        return "wsl" if "microsoft" in _version_kernel() else "linux"
    return None


# --- requisitos --------------------------------------------------------------------------------


def comprobar_python() -> Comprobacion:
    v = sys.version_info
    texto = f"{v.major}.{v.minor}.{v.micro}"
    if (v.major, v.minor) >= PYTHON_MIN:
        return Comprobacion("python", "ok", texto)
    return Comprobacion(
        "python",
        "falla",
        _t("{0}; hace falta 3.13 o más", texto),
        _t(
            "Instálalo con `uv python install 3.13` y reinstala Scroll Builder con "
            "`uv tool install`"
        ),
    )


def comprobar_uv() -> Comprobacion:
    ruta = shutil.which("uv")
    if ruta:
        return Comprobacion("uv", "ok", ruta)
    return Comprobacion(
        "uv",
        "falla",
        _t("no está en el PATH"),
        _t("Instálalo: https://docs.astral.sh/uv/getting-started/installation/"),
    )


def comprobar_claude(ejec: Ejecutor = ejecutar) -> list[Comprobacion]:
    """`claude` instalado y con sesión. Solo se lee `loggedIn`: lo demás puede ser personal."""
    ruta = shutil.which("claude")
    if not ruta:
        return [
            Comprobacion(
                "claude",
                "falla",
                _t("no está en el PATH"),
                _t("Instala Claude Code: https://code.claude.com/docs/en/overview"),
            )
        ]
    res = [Comprobacion("claude", "ok", ruta)]
    r = ejec([ruta, "auth", "status"])
    try:
        sesion = bool(json.loads(r.stdout).get("loggedIn"))
    except (ValueError, AttributeError):
        sesion = False
    if sesion:
        res.append(Comprobacion("claude: sesión", "ok", _t("iniciada")))
    else:
        res.append(
            Comprobacion(
                "claude: sesión",
                "falla",
                _t("sin sesión iniciada"),
                _t("Ejecuta tú `claude auth login` en una terminal (no toco tus credenciales)"),
            )
        )
    return res


# --- config y usuario --------------------------------------------------------------------------


def crear_config(
    ruta: Path,
    puerto: int = PUERTO_POR_DEFECTO,
    idioma_elegido: str | None = None,
    cookie: str = "",
) -> bool:
    """Crea la config por defecto si no existe. Devuelve si la creó (nunca pisa la de nadie)."""
    if ruta.exists():
        return False
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    elegido = idioma_elegido or idioma_del_equipo()
    idioma = '# idioma = "es"' if _ya_usada(ruta) else f'idioma = "{elegido}"'
    ingles = idioma == 'idioma = "en"'
    plantilla = PLANTILLA_CONFIG_EN if ingles else PLANTILLA_CONFIG
    nota = (
        "Its own: does not clash with another app's session on 127.0.0.1."
        if ingles
        else "Propia: no pisa la sesión de otra app en 127.0.0.1."
    )
    propia = f'\n# {nota}\ncookie = "{cookie}"'
    texto = plantilla.format(port=puerto, cookie=propia if cookie else "", idioma=idioma)
    ruta.write_text(texto, encoding="utf-8")
    return True


def puerto_ocupado(puerto: int) -> bool:
    """¿Escucha ya alguien en ese puerto del loopback, o no se puede abrir?"""
    with contextlib.suppress(OSError):
        socket.create_connection(("127.0.0.1", puerto), timeout=1).close()
        return True
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", puerto))
        except OSError:
            return True
    return False


def puerto_para_instalar(config: Path, ejec: Ejecutor = ejecutar) -> tuple[int, bool]:
    """El puerto de una config que se va a crear y si es el de una instalación ya en marcha. Si
    esta misma escucha (se borró la config con el servicio vivo), se queda con su puerto; si no, el
    de siempre o, si lo usa otro programa, el siguiente libre."""
    base = PUERTO_POR_DEFECTO
    libre = None
    for p in range(base, base + PUERTOS_A_MIRAR):
        if not puerto_ocupado(p):
            libre = libre or p
            continue
        quien = identificar_servidor(Config(port=p), config, ejec)[0]
        if quien in ("propio", "propio_sin_huella"):
            return p, True
    return libre or base, False


def cookie_propia() -> str:
    """Un nombre de cookie para una instalación fuera del puerto de siempre: el navegador comparte
    las cookies de 127.0.0.1 entre puertos. Solo letras, para que lo lea cualquier versión."""
    return f"{COOKIE}_{''.join(secrets.choice(string.ascii_lowercase) for _ in range(8))}"


def _servicio_vivo(ejec: Ejecutor) -> bool:
    return (
        ruta_unidad().is_file()
        and ejec(["systemctl", "--user", "is-active", UNIDAD]).stdout.strip() == "active"
    )


def preinstalar_plugins(cfg: Config, salida: Callable[[str], None] = print) -> None:
    """Deja puestos los plugins que vienen de serie. Solo en una instalación nueva, y sin pisar
    uno que ya esté con su id. Se ven sus permisos en «Plugins», donde se puede quitar."""
    caja = plugins.Plugins(cfg.data_dir)
    for id_ in DE_SERIE:
        try:
            if id_ in caja.registro():
                continue
            visto = caja.mirar_incluido(f"incluido:{id_}")
            m = caja.instalar(f"incluido:{id_}", None, visto["manifiesto"]["permisos"])
        except (plugins.ErrorPlugin, OSError) as e:  # sin él, la instalación sigue
            salida(_t("! plugin {0}: no se pudo dejar puesto ({1})", id_, e))
            continue
        salida(_t("✓ plugin: {0} viene puesto. Sus permisos y «Quitar», en «Plugins».", m.nombre))


def comprobar_config(ruta: Path) -> tuple[Comprobacion, Config | None]:
    try:
        cfg = cargar_config(ruta if ruta.exists() else None)
    except Exception as e:  # TOML roto o campo desconocido: pydantic y tomllib dan el motivo
        motivo = str(e)
        if isinstance(e, ValidationError):  # la primera línea de pydantic no nombra la clave
            motivo = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
        return (
            Comprobacion(
                "config",
                "falla",
                f"{ruta}: {motivo}".splitlines()[0],
                _t("Corrígela o bórrala y ejecuta `bandeja init`"),
            ),
            None,
        )
    donde = str(ruta) if ruta.exists() else _t("{0} (no existe: valores por defecto)", ruta)
    return Comprobacion("config", "ok", donde), cfg


def comprobar_usuario(cfg: Config) -> Comprobacion:
    p = cfg.auth_path
    if not p.is_file():
        return Comprobacion(
            "usuario",
            "falla",
            _t("no hay {0}", p),
            _t("Créalo con `bandeja usuario {0}` o `bandeja init`", _marca("nombre", "name")),
        )
    try:
        nombre = json.loads(p.read_text(encoding="utf-8"))["usuario"]
    except (OSError, ValueError, KeyError):
        return Comprobacion(
            "usuario",
            "falla",
            _t("{0} está dañado", p),
            _t("Créalo otra vez con `bandeja usuario {0}`", _marca("nombre", "name")),
        )
    modo = p.stat().st_mode & 0o777
    if modo & 0o077:
        return Comprobacion(
            "usuario",
            "aviso",
            _t("{0}; {1} tiene permisos {2}", nombre, p, f"{modo:o}"),
            _t("Ejecuta `chmod 600 {0}`", p),
        )
    return Comprobacion("usuario", "ok", str(nombre))


# --- arranque automático -----------------------------------------------------------------------


def _path_servicio() -> str:
    """El PATH del servicio: no hereda el de tu terminal, y `claude` es un script de node."""
    dirs: list[str] = []
    for exe in ("claude", "node", "uv", "git", "gh"):
        ruta = shutil.which(exe)
        if ruta:
            dirs.append(str(Path(ruta).parent))
    dirs += [str(Path(sys.executable).parent), str(Path.home() / ".local" / "bin"), *RUTAS_BASE]
    return ":".join(dict.fromkeys(dirs))


def _argv_servicio(config: Path) -> list[str]:
    from bandeja import actualizacion as act  # tarde: ella importa este módulo

    programa = [sys.executable, "-m", "bandeja"]
    # Con la actualización sola puesta, el servicio sigue arrancando por su lanzador: con la ruta de
    # hoy, las versiones siguientes no llegarían a arrancar.
    if act.leer_estado().get("orden_original") and act.lanzador().is_file():
        programa = [str(act.lanzador())]
    return [*programa, "--config", str(config), "serve"]


def _sd(arg: str) -> str:
    """Un argumento de `ExecStart` de systemd: comillas si lleva espacios y `%` duplicado."""
    arg = arg.replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"')
    return f'"{arg}"' if any(c in arg for c in " \t") else arg


def texto_unidad(config: Path, path: str, sujetar: bool = False) -> str:
    return (
        "[Unit]\n"
        f"Description={_t('Scroll Builder (chats con Claude Code y tablero)')}\n"
        + (f"Wants={UNIDAD_WSL}\n" if sujetar else "")
        + "After=network.target\n\n"
        "[Service]\n"
        f"ExecStart={' '.join(_sd(a) for a in _argv_servicio(config))}\n"
        f"Environment={_sd('PATH=' + path)}\n"
        "Restart=on-failure\n"
        "RestartSec=5\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def texto_unidad_wsl(wsl_exe: str, distro: str) -> str:
    """WSL apaga la distro a los pocos segundos de cerrar su última ventana, y los servicios de
    systemd no cuentan. Un `wsl.exe` abierto desde dentro sí: la sujeta mientras Scroll Builder
    esté en marcha (`PartOf`: parar o reiniciar la app hace lo mismo con él)."""
    orden = (wsl_exe, "-d", distro, "--exec", "sleep", "infinity")
    return (
        "[Unit]\n"
        f"Description={_t('Mantiene WSL encendido mientras Scroll Builder está en marcha')}\n"
        f"PartOf={UNIDAD}\n\n"
        "[Service]\n"
        f"ExecStart={' '.join(_sd(a) for a in orden)}\n"
        "Restart=always\n"
        "RestartSec=30\n"
    )


def _wsl_para_sujetar(ejec: Ejecutor) -> tuple[str, str] | None:
    """(`wsl.exe`, distro) si desde aquí se puede abrir otra sesión de esta distro."""
    distro = os.environ.get("WSL_DISTRO_NAME", "")
    exe = shutil.which("wsl.exe") or "/mnt/c/Windows/System32/wsl.exe"
    if not distro or ejec([exe, "-d", distro, "--exec", "true"]).returncode != 0:
        return None
    return exe, distro


def _aviso_wsl() -> Comprobacion:
    return Comprobacion(
        "arranque automático",
        "aviso",
        _t("al cerrar la ventana de Ubuntu, WSL apaga Scroll Builder"),
        _t(ARREGLO_WSL_VENTANA),
    )


def ruta_unidad_wsl() -> Path:
    return ruta_unidad().with_name(UNIDAD_WSL)


def texto_plist(config: Path, path: str, log: Path) -> bytes:
    return plistlib.dumps(
        {
            "Label": ETIQUETA,
            "ProgramArguments": _argv_servicio(config),
            "EnvironmentVariables": {"PATH": path},
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "ThrottleInterval": 5,
            "StandardOutPath": str(log),
            "StandardErrorPath": str(log),
        }
    )


def ruta_unidad() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / UNIDAD


def ruta_plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{ETIQUETA}.plist"


def _dominio_launchd() -> str:
    return f"gui/{os.getuid()}"


def agente_cargado(etiqueta: str, ejec: Ejecutor) -> bool:
    return ejec(["launchctl", "print", f"{_dominio_launchd()}/{etiqueta}"]).returncode == 0


def descargar_agente(etiqueta: str, ejec: Ejecutor) -> None:
    """Lo quita de launchd y mata su proceso. Si no estaba, no pasa nada."""
    ejec(["launchctl", "bootout", f"{_dominio_launchd()}/{etiqueta}"])


def cargar_agente(plist: Path, etiqueta: str, ejec: Ejecutor) -> str:
    """Lo carga como está ahora en disco: launchd no relee el plist de algo ya cargado, ni con
    `kickstart`. `bootout` no espera a que el proceso acabe, así que `bootstrap` se reintenta.
    Devuelve el error, o "" si quedó cargado."""
    descargar_agente(etiqueta, ejec)
    error = ""
    for _ in range(INTENTOS_LAUNCHD):
        r = ejec(["launchctl", "bootstrap", _dominio_launchd(), str(plist)])
        if r.returncode == 0:
            return ""
        error = r.stderr.strip() or str(r.returncode)
        time.sleep(1)
    return f"launchctl bootstrap: {error}"


def systemd_de_usuario(ejec: Ejecutor = ejecutar) -> bool:
    return ejec(["systemctl", "--user", "show-environment"]).returncode == 0


ARREGLO_A_MANO = "Arranca Scroll Builder a mano con `scrollbuilder serve`"
ARREGLO_WSL = (
    "WSL necesita systemd: añade `[boot]` y `systemd=true` a /etc/wsl.conf (hace falta sudo, "
    "lo haces tú), ejecuta `wsl --shutdown` desde Windows y vuelve a abrir WSL. Mientras tanto "
    "arranca a mano con `scrollbuilder serve`"
)


ARREGLO_WSL_VENTANA = (
    "Deja esa ventana abierta (se puede minimizar), o añade a %UserProfile%\\.wslconfig, en "
    "Windows, `[general]` con `instanceIdleTimeout=-1` y `[wsl2]` con `vmIdleTimeout=-1`, y "
    "ejecuta `wsl --shutdown`"
)


def instalar_servicio(sistema: Sistema, config: Path, ejec: Ejecutor = ejecutar) -> Comprobacion:
    """Escribe el servicio, lo activa y lo arranca. Reemplaza el anterior si lo hay."""
    path = _path_servicio()
    if sistema == "mac":
        fichero = ruta_plist()
        log = dir_estado() / "bandeja.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        fichero.parent.mkdir(parents=True, exist_ok=True)
        fichero.write_bytes(texto_plist(config, path, log))
        dom = _dominio_launchd()
        ejec(["launchctl", "bootout", f"{dom}/{ETIQUETA}"])  # si no estaba, no pasa nada
        r = ejec(["launchctl", "bootstrap", dom, str(fichero)])
        if r.returncode != 0:
            return Comprobacion(
                "arranque automático",
                "falla",
                f"launchctl bootstrap: {r.stderr.strip() or r.returncode}",
                _t("Mira {0} y ejecuta `launchctl bootstrap {1} {2}`", fichero, dom, fichero),
            )
        ejec(["launchctl", "kickstart", "-k", f"{dom}/{ETIQUETA}"])
        return Comprobacion("arranque automático", "ok", f"launchd ({fichero})")

    if not systemd_de_usuario(ejec):
        return Comprobacion(
            "arranque automático",
            "falla",
            _t("systemd de usuario no está activo"),
            _t(ARREGLO_WSL if sistema == "wsl" else ARREGLO_A_MANO),
        )
    fichero = ruta_unidad()
    fichero.parent.mkdir(parents=True, exist_ok=True)
    sujeta = _wsl_para_sujetar(ejec) if sistema == "wsl" else None
    fichero.write_text(texto_unidad(config, path, sujeta is not None), encoding="utf-8")
    if sujeta:
        ruta_unidad_wsl().write_text(texto_unidad_wsl(*sujeta), encoding="utf-8")
    else:
        ruta_unidad_wsl().unlink(missing_ok=True)
    ejec(["systemctl", "--user", "daemon-reload"])
    r = ejec(["systemctl", "--user", "enable", UNIDAD])
    if r.returncode == 0:
        r = ejec(["systemctl", "--user", "restart", UNIDAD])
    if r.returncode != 0:
        return Comprobacion(
            "arranque automático",
            "falla",
            f"systemctl: {r.stderr.strip() or r.returncode}",
            _t("Mira `journalctl --user -u {0}`", UNIDAD),
        )
    # Sin «linger», el servicio de usuario no arranca al encender hasta que inicias sesión.
    usuario = os.environ.get("USER", "")
    linger = ejec(["loginctl", "enable-linger", usuario]).returncode == 0
    if sistema == "wsl" and sujeta is None:  # pesa más que el linger
        return _aviso_wsl()
    if not linger:
        return Comprobacion(
            "arranque automático",
            "aviso",
            _t(
                "systemd de usuario ({0}); sin «linger» no arranca hasta que inicies sesión",
                fichero,
            ),
            _t("Ejecuta `sudo loginctl enable-linger {0}`", usuario),
        )
    return Comprobacion("arranque automático", "ok", _t("systemd de usuario ({0})", fichero))


def comprobar_servicio(
    sistema: Sistema, *, exigido: bool, ejec: Ejecutor = ejecutar
) -> Comprobacion:
    """¿Está instalado y vivo el arranque automático? Sin instalar es un aviso, salvo `exigido`."""
    ausente: Estado = "falla" if exigido else "aviso"
    if sistema == "mac":
        if not ruta_plist().is_file():
            return Comprobacion(
                "arranque automático",
                ausente,
                _t("no instalado"),
                _t("Ejecuta `bandeja init`"),
            )
        if ejec(["launchctl", "print", f"{_dominio_launchd()}/{ETIQUETA}"]).returncode != 0:
            return Comprobacion(
                "arranque automático",
                "falla",
                _t("el plist existe pero launchd no lo tiene cargado"),
                _t("Ejecuta `bandeja init` (vuelve a cargarlo)"),
            )
        return Comprobacion("arranque automático", "ok", "launchd")
    if not systemd_de_usuario(ejec):
        return Comprobacion(
            "arranque automático",
            ausente,
            _t("systemd de usuario no está activo"),
            _t(ARREGLO_WSL if sistema == "wsl" else ARREGLO_A_MANO),
        )
    if not ruta_unidad().is_file():
        return Comprobacion(
            "arranque automático", ausente, _t("no instalado"), _t("Ejecuta `bandeja init`")
        )
    activa = ejec(["systemctl", "--user", "is-active", UNIDAD]).stdout.strip()
    habilitada = ejec(["systemctl", "--user", "is-enabled", UNIDAD]).stdout.strip()
    if activa != "active" or habilitada != "enabled":
        return Comprobacion(
            "arranque automático",
            "falla",
            f"{UNIDAD}: {activa or '?'}, {habilitada or '?'}",
            _t("Mira `journalctl --user -u {0}` y ejecuta `bandeja init`", UNIDAD),
        )
    if sistema == "wsl":
        sujeta_activa = ejec(["systemctl", "--user", "is-active", UNIDAD_WSL]).stdout.strip()
        if not ruta_unidad_wsl().is_file() or sujeta_activa != "active":
            return _aviso_wsl()
    return Comprobacion("arranque automático", "ok", _t("systemd de usuario"))


# --- la web ------------------------------------------------------------------------------------


def url_local(puerto: int) -> str:
    return f"http://127.0.0.1:{puerto}"


def web_responde(puerto: int, esperar_s: float = 0.0) -> bool:
    """La web está viva y protegida: `/api/yo` sin login da 401."""
    limite = time.monotonic() + esperar_s
    while True:
        try:
            urllib.request.urlopen(f"{url_local(puerto)}/api/yo", timeout=3)
            return True  # 200 sin login: viva, aunque no debería pasar
        except urllib.error.HTTPError as e:
            if e.code == 401:
                return True
        except (urllib.error.URLError, OSError):
            pass
        if time.monotonic() >= limite:
            return False
        time.sleep(0.5)


def salud_de(puerto: int) -> dict[str, object] | None:
    """`/api/salud` (sin login): `{bandeja: true, instalacion: <huella>}`. `None` si el servidor
    no la tiene (una bandeja de versión anterior, o un programa que no es una bandeja)."""
    try:
        with urllib.request.urlopen(f"{url_local(puerto)}/api/salud", timeout=3) as r:
            datos = json.loads(r.read(4096))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if isinstance(datos, dict) and datos.get("bandeja") is True and datos.get("instalacion"):
        return datos
    return None


def dueno_del_puerto(puerto: int, ejec: Ejecutor = ejecutar) -> tuple[int | None, str]:
    """Quién escucha en el puerto: `(pid, salida de ss -ltnp)`. Sin `ss` (Mac) se prueba `lsof`.
    El pid es `None` si no se ve (un proceso de otro usuario no deja verlo)."""
    r = ejec(["ss", "-ltnp", f"sport = :{puerto}"])
    if r.returncode == 0 and r.stdout.strip():
        m = re.search(r"pid=(\d+)", r.stdout)
        return (int(m.group(1)) if m else None), r.stdout.strip()
    r = ejec(["lsof", "-nP", f"-iTCP:{puerto}", "-sTCP:LISTEN"])
    if r.returncode == 0 and r.stdout.strip():
        lineas = r.stdout.strip().splitlines()
        partes = lineas[1].split() if len(lineas) > 1 else []
        return (
            int(partes[1]) if len(partes) > 1 and partes[1].isdigit() else None
        ), r.stdout.strip()
    return None, ""


def _es_mi_proceso(pid: int, config: Path, ejec: Ejecutor) -> bool:
    """¿Es mi servicio, o `bandeja serve` con mi config? Lo usan las versiones sin huella."""
    main = ejec(["systemctl", "--user", "show", "-p", "MainPID", "--value", UNIDAD])
    if main.returncode == 0 and main.stdout.strip() == str(pid):
        return True
    r = ejec(["ps", "-p", str(pid), "-o", "args="])
    args = r.stdout.strip()
    if r.returncode != 0 or not re.search(r"\bbandeja\b", args) or "serve" not in args.split():
        return False
    if "--config" in args:
        return f"--config {config}" in args
    return config == dir_config_defecto()  # sin --config usa la de por defecto


def dir_config_defecto() -> Path:
    from bandeja.config import dir_config

    return dir_config() / "config.toml"


Servidor = Literal["libre", "propio", "propio_sin_huella", "ajeno", "dudoso"]


def identificar_servidor(
    cfg: Config, config: Path, ejec: Ejecutor = ejecutar
) -> tuple[Servidor, str]:
    """¿Quién contesta en el puerto de mi config? La huella de `/api/salud` dice si es
    mi instalación. Sin huella no se condena ni se perdona: se mira qué proceso escucha."""
    if not web_responde(cfg.port):
        return "libre", ""
    salud = salud_de(cfg.port)
    if salud is not None:
        if salud["instalacion"] == huella_instalacion(cfg.data_dir):
            return "propio", ""
        return "ajeno", dueno_del_puerto(cfg.port, ejec)[1]
    pid, ss = dueno_del_puerto(cfg.port, ejec)
    if pid is None:
        return "dudoso", ss
    if _es_mi_proceso(pid, config, ejec):
        return "propio_sin_huella", ss
    return "ajeno", ss


def comprobar_web(
    cfg: Config,
    config: Path,
    esperar_s: float = 0.0,
    ejec: Ejecutor = ejecutar,
    *,
    estricto: bool = False,
) -> Comprobacion:
    """La web de ESTA bandeja responde. Un servidor ajeno en el puerto nunca da verde.

    `estricto` (el de `init`, que acaba de arrancar su servicio): si no puedo comprobar que sea la
    tuya, falla en vez de avisar."""
    puerto = cfg.port
    limite = time.monotonic() + esperar_s
    while True:
        clase, ss = identificar_servidor(cfg, config, ejec)
        if clase != "libre" or time.monotonic() >= limite:
            break
        time.sleep(0.5)
    url = url_local(puerto)
    if clase == "propio":
        return Comprobacion("web", "ok", _t("{0} responde y pide login", url))
    if clase == "propio_sin_huella":
        return Comprobacion(
            "web",
            "ok",
            _t(
                "{0} es tu Scroll Builder, de una versión anterior (todavía sin huella); "
                "se identificará al reiniciarlo",
                url,
            ),
        )
    if clase == "ajeno":
        return Comprobacion(
            "web",
            "falla",
            _t("hay otro servidor en el puerto {0} y no es este Scroll Builder", puerto)
            + (f":\n{ss}" if ss else ""),
            _t(
                "Cambia `port` en la config (por ejemplo a {0}) y ejecuta `bandeja init`; "
                "o para el otro programa",
                puerto + 1,
            ),
        )
    if clase == "dudoso":
        return Comprobacion(
            "web",
            "falla" if estricto else "aviso",
            _t(
                "algo responde en {0}, pero no puedo comprobar que sea la tuya "
                "(no se identifica y no veo qué proceso lo abrió)",
                url,
            ),
            _t(
                "Reinicia tu Scroll Builder (`bandeja init`) para que se identifique; si no es "
                "tuyo, cambia `port` en la config (por ejemplo a {0})",
                puerto + 1,
            ),
        )
    return Comprobacion(
        "web",
        "falla",
        _t("{0} no responde", url),
        _t(
            "¿Otro programa usa ese puerto? Cambia `port` en la config. Si está instalado como "
            "servicio: `journalctl --user -u {0}` (Linux) o {1} (Mac)",
            UNIDAD,
            dir_estado() / "bandeja.log",
        ),
    )


def probar_login(puerto: int, usuario: str, password: str, galleta: str = COOKIE) -> Comprobacion:
    """Login real contra la web: la cookie tiene que quedar guardada, también en Safari.

    Por eso en el loopback va sin `Secure` (ver `app._cookie_secure`)."""
    req = urllib.request.Request(
        f"{url_local(puerto)}/login",
        data=json.dumps({"usuario": usuario, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            cookie = r.headers.get("set-cookie", "")
    except (urllib.error.URLError, OSError) as e:
        return Comprobacion(
            "login",
            "falla",
            _t("no se pudo entrar: {0}", e),
            _t("Mira el servicio con `bandeja doctor`"),
        )
    if f"{galleta}=" not in cookie:
        return Comprobacion(
            "login",
            "falla",
            _t("la web no dio cookie de sesión"),
            _t("Mira el servicio con `bandeja doctor`"),
        )
    if "secure" in cookie.lower():
        return Comprobacion(
            "login",
            "aviso",
            _t("la cookie lleva `Secure` por http://127.0.0.1: Safari no la guardaría"),
            _t("Usa Chrome o Firefox, o entra por una dirección https"),
        )
    return Comprobacion("login", "ok", _t("usuario y contraseña entran, la cookie queda guardada"))


# --- el informe pegable --------------------------------------------------------------

_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_RUTA_PERSONAL = re.compile(r"(?:/home|/Users)/[^/\s:\"')]+|/root(?=[/\s:\"')]|$)")
_CLAVE_VALOR = re.compile(
    r"(?i)\b(token|secret|password|passwd|contraseña|clave|api[_-]?key|authorization)\b"
    r"(\s*[=:]\s*)(?:Bearer\s+)?\S+"
)
_TOKEN_CONOCIDO = re.compile(
    r"\b(?:sk-|ghp_|gho_|ghs_|github_pat_|xox[abp]-|eyJ)[A-Za-z0-9_.\-]{8,}"
)
_TOKEN_LARGO = re.compile(
    r"\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{32,}\b"
)
_HEX_LARGO = re.compile(r"\b[0-9a-fA-F]{16,}\b")


def _nombres_propios(cfg: Config | None) -> list[str]:
    """Nombres que no deben salir en el informe: usuario del sistema, el de la web y el equipo."""
    nombres: set[str] = set()
    with contextlib.suppress(KeyError, OSError):
        nombres.add(getpass.getuser())
    nombres.add(Path.home().name)
    equipo = socket.gethostname() or platform.node()
    nombres |= {equipo, equipo.split(".")[0], platform.node(), platform.node().split(".")[0]}
    if cfg is not None:
        with contextlib.suppress(OSError, ValueError, KeyError):
            nombres.add(str(json.loads(cfg.auth_path.read_text(encoding="utf-8"))["usuario"]))
    return sorted((n for n in nombres if len(n) >= 2), key=len, reverse=True)


def anonimizar(texto: str, nombres: Sequence[str] = ()) -> str:
    """Quita lo personal de un texto: /home/<usuario> pasa a `~`; correos, tokens, el usuario y
    el nombre del equipo se sustituyen por una etiqueta."""
    home = str(Path.home())
    if len(home) > 1:
        texto = texto.replace(home, "~")
    texto = _RUTA_PERSONAL.sub("~", texto)
    texto = _CORREO.sub(_marca("correo", "email"), texto)
    texto = _CLAVE_VALOR.sub(lambda m: f"{m.group(1)}{m.group(2)}<token>", texto)
    for patron in (_TOKEN_CONOCIDO, _TOKEN_LARGO, _HEX_LARGO):
        texto = patron.sub("<token>", texto)
    for n in nombres:
        texto = re.sub(rf"(?<![\w-]){re.escape(n)}(?![\w-])", _marca("nombre", "name"), texto)
    return texto


# --- los comandos -------------------------------------------------------------------------------


def requisitos(ejec: Ejecutor = ejecutar) -> list[Comprobacion]:
    return [comprobar_python(), comprobar_uv(), *comprobar_claude(ejec)]


def doctor(
    config: Path | None = None,
    *,
    servicio_exigido: bool = False,
    informe: bool = False,
    ejec: Ejecutor = ejecutar,
    salida: Callable[[str], None] = print,
) -> int:
    """Dice qué falla y cómo arreglarlo. Código 0 si nada falla (los avisos no cuentan).

    Con `informe`, la salida se puede pegar en una incidencia: sin rutas personales, usuarios,
    correos, tokens ni nombre del equipo (`anonimizar`)."""
    sistema = detectar_sistema()
    ruta = (config or ruta_config()).expanduser().resolve()
    fijar_idioma(ruta)
    res = [Comprobacion("sistema", "ok" if sistema else "falla", sistema or sys.platform)]
    if sistema is None:
        res[0] = Comprobacion(
            "sistema", "falla", sys.platform, _t("Windows no está soportado: usa WSL")
        )
    res += requisitos(ejec)
    c, cfg = comprobar_config(ruta)
    res.append(c)
    if cfg is not None:
        res.append(comprobar_usuario(cfg))
        if sistema:
            res.append(comprobar_servicio(sistema, exigido=servicio_exigido, ejec=ejec))
        res.append(comprobar_web(cfg, ruta, ejec=ejec))
    secretos = _nombres_propios(cfg)
    if informe:
        salida(_t("Informe de `bandeja doctor` (sin datos personales) · bandeja {0}", __version__))
    for r in res:
        salida(anonimizar(r.linea(), secretos) if informe else r.linea())
    return 1 if any(r.estado == "falla" for r in res) else 0


def hay_escritorio(sistema: Sistema) -> bool:
    """¿Hay dónde abrir un navegador? Por SSH o sin pantalla no: en Linux, `webbrowser` podría
    abrir uno de texto encima de la terminal."""
    if os.environ.get("SSH_CONNECTION"):
        return False
    if sistema == "linux":
        return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return True


def abrir_navegador(sistema: Sistema, url: str) -> None:
    """Abre la web. En WSL hay que pasar por Windows; si no se puede, se sigue sin él."""
    if sistema == "wsl" and shutil.which("wslview"):
        subprocess.run(["wslview", url], check=False, capture_output=True)
    elif sistema == "wsl" and shutil.which("explorer.exe"):
        subprocess.run(["explorer.exe", url], check=False, capture_output=True)
    else:
        webbrowser.open(url)


def _init(
    config: Path | None,
    *,
    usuario: str | None,
    password: str | None,
    servicio: bool = True,
    abrir: bool = True,
    ejec: Ejecutor = ejecutar,
    salida: Callable[[str], None] = print,
    pasos: list[Comprobacion] | None = None,
    pedir: Pedir | None = None,
    movil: Preparado | None = None,
    confirmar: Callable[[], bool] | None = None,
) -> int:
    """Instala la bandeja de principio a fin. Devuelve 0 si queda instalada (sin systemd, con el
    arranque a mano). `pasos` recoge cada comprobación (solo su nombre y su estado, para la
    telemetría si la persona la activa). `pedir` pregunta usuario y contraseña si hacen falta.
    `movil` es lo que dejó preparado en el teléfono (solo cuenta en una instalación nueva) y
    `confirmar` pregunta antes de crear las carpetas de sus proyectos."""
    from bandeja.auth import crear_usuario

    pasos = pasos if pasos is not None else []

    sistema = detectar_sistema()
    if sistema is None:
        salida(_t("✗ sistema: Windows no está soportado\n    → Usa WSL"))
        return 1
    ruta = (config or ruta_config()).expanduser().resolve()
    # 1. requisitos: sin ellos no se toca nada
    req = requisitos(ejec)
    for r in req:
        salida(r.linea())
    pasos.extend(req)
    if any(r.estado == "falla" for r in req):
        return 1
    # 2. config y usuario
    nueva = not ruta.exists()
    puerto, mio = puerto_para_instalar(ruta, ejec) if nueva else (PUERTO_POR_DEFECTO, False)
    huerfano = nueva and not mio and sistema != "mac" and _servicio_vivo(ejec)
    cookie = cookie_propia() if puerto != PUERTO_POR_DEFECTO else ""
    if crear_config(ruta, puerto, movil.idioma if movil else None, cookie):
        if puerto != PUERTO_POR_DEFECTO:
            aviso = (
                "! El {0} lo usa otro programa: este Scroll Builder va en el {1}"
                if puerto_ocupado(PUERTO_POR_DEFECTO)
                else "! Tu Scroll Builder ya corría en el {1}: la config nueva lo mantiene"
            )
            salida(_t(aviso, PUERTO_POR_DEFECTO, puerto))
        if huerfano:
            salida(
                _t(
                    "! Había un Scroll Builder en marcha sin su config: ahora va en el {0}. Si "
                    "publicabas su puerto (Tailscale o túnel), comprueba que apunta a este",
                    puerto,
                )
            )
        salida(_t("✓ config: creada {0}", ruta))
    c, cfg = comprobar_config(ruta)
    pasos.append(c)
    if cfg is None:
        salida(c.linea())
        return 1
    cfg.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    nuevo = not cfg.auth_path.is_file()
    if nuevo:
        usuario = usuario or (movil.usuario if movil else None)
        if pedir and (not usuario or not password):
            usuario, password = pedir(usuario, password)
        if not usuario or not password:
            salida(
                _t(
                    "✗ usuario: falta el nombre o la contraseña\n"
                    "    → Usa `--usuario {0}` y `--password-stdin`",
                    _marca("nombre", "name"),
                )
            )
            return 1
        # Antes de crear nada: si cancela aquí, la misma orden vuelve a empezar con todo.
        con_proyectos = bool(movil and movil.proyectos and (confirmar is None or confirmar()))
        crear_usuario(cfg.auth_path, usuario, password)
        salida(_t("✓ usuario: {0}", usuario))
        pasos.append(Comprobacion("usuario", "ok", ""))
        preinstalar_plugins(cfg, salida)
        if movil and con_proyectos:
            for linea in desde_movil.crear_proyectos(cfg, ruta, movil, ejec):
                salida(linea)
    else:
        if movil:
            salida(_t("! Ya estaba instalada: no aplico lo que preparaste en el móvil."))
        cu = comprobar_usuario(cfg)
        pasos.append(cu)
        salida(cu.linea())
    # 3. arranque automático: si falla, config y usuario ya quedan hechos y se dice cómo seguir
    if servicio and sistema != "mac" and not systemd_de_usuario(ejec):
        # Contenedores, WSL sin systemd…: no es un fallo, queda instalada y se arranca a mano.
        s = Comprobacion(
            "arranque automático",
            "aviso",
            _t("systemd de usuario no está activo: queda instalado, pero no arranca solo"),
            _t(ARREGLO_WSL if sistema == "wsl" else ARREGLO_A_MANO),
        )
        pasos.append(s)
        salida(s.linea())
        servicio = False
    if servicio:
        s = instalar_servicio(sistema, ruta, ejec)
        pasos.append(s)
        salida(s.linea())
        if s.estado == "falla":
            salida(
                _t("Config y usuario listos. Arranca a mano: `bandeja --config {0} serve`", ruta)
            )
            return 1
    # 4. la web viva, el login real y el navegador
    hecho = [comprobar_web(cfg, ruta, ESPERA_WEB_S, ejec, estricto=True)] if servicio else []
    if not servicio and web_responde(cfg.port):  # alguien la arrancó a mano
        hecho = [comprobar_web(cfg, ruta, ejec=ejec)]
    if hecho and hecho[0].estado == "ok" and nuevo and usuario and password:
        hecho.append(probar_login(cfg.port, usuario, password, cfg.cookie))
    for r in hecho:
        salida(r.linea())
    pasos.extend(hecho)
    if any(r.estado == "falla" for r in hecho):
        return 1
    if servicio and abrir and hay_escritorio(sistema):
        abrir_navegador(sistema, url_local(cfg.port))
    if servicio or hecho:
        salida(_t("Lista. Abre {0} y entra con tu usuario.", url_local(cfg.port)))
    else:
        orden = "scrollbuilder serve"
        if ruta != dir_config_defecto().resolve():
            orden = f"scrollbuilder --config {ruta} serve"
        salida(_t("Instalada. Arráncala con `{0}` y abre {1}.", orden, url_local(cfg.port)))
    salida(_t("En «Chat»: pregunta algo, añade un proyecto y conecta tu móvil."))
    salida(_t("Si algo falla: `scrollbuilder doctor`."))
    salida(_t(AVISO_BETA))
    return 0


def init(
    config: Path | None,
    *,
    usuario: str | None,
    password: str | None,
    servicio: bool = True,
    abrir: bool = True,
    ejec: Ejecutor = ejecutar,
    salida: Callable[[str], None] = print,
    pedir: Pedir | None = None,
    movil: Preparado | None = None,
    confirmar: Callable[[], bool] | None = None,
) -> int:
    """Instala la bandeja de principio a fin (ver `_init`) y apunta en este equipo cómo fue cada
    paso, por si la persona activa después la telemetría (`telemetria.py`; nada sale sin su sí)."""
    fijar_idioma((config or ruta_config()).expanduser().resolve(), movil)
    pasos: list[Comprobacion] = []
    try:
        codigo = _init(
            config,
            usuario=usuario,
            password=password,
            servicio=servicio,
            abrir=abrir,
            ejec=ejec,
            salida=salida,
            pasos=pasos,
            pedir=pedir,
            movil=movil,
            confirmar=confirmar,
        )
    except EOFError:  # quien cancela no ha tenido un fallo
        raise
    except Exception:
        salida(AYUDA_FALLO)
        raise
    if codigo != 0 or any(p.estado == "falla" for p in pasos):
        salida(AYUDA_FALLO)
    _apuntar_init(config, pasos, codigo == 0)
    return codigo


def _apuntar_init(config: Path | None, pasos: Sequence[Comprobacion], ok: bool) -> None:
    from bandeja import telemetria
    from bandeja.config import dir_datos

    try:
        ruta = (config or ruta_config()).expanduser().resolve()
        datos = cargar_config(ruta).data_dir if ruta.is_file() else dir_datos()
        tel = telemetria.Telemetria(datos)
        for p in pasos:
            palabra = p.nombre.split()[0].lower().rstrip(":") if p.nombre else "otro"
            # «claude: sesión» y «arranque automático» tienen que contar como claude y servicio.
            tel.init_paso("servicio" if palabra == "arranque" else palabra, p.estado)
        tel.init_fin(ok)
    except Exception:
        return
