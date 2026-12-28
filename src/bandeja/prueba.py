"""`scrollbuilder try`: probarlo una vez, sin instalar nada.

Dos procesos. El de fuera crea una carpeta temporal, lanza el de dentro con `BANDEJA_BASE` apuntando
a ella y, cuando acaba (Ctrl+C, cerrar la terminal o un fallo), mata lo que quede y la borra. El de
dentro es un Scroll Builder normal en un puerto libre de 127.0.0.1, con su config, sus datos y un
usuario de contraseña aleatoria que nadie ve: se entra por un enlace de un solo uso, el mismo canje
que el QR del móvil (`movil.py`).

El código del canje no puede viajar en los argumentos de un proceso (los lee cualquier usuario del
equipo), así que al navegador se le da `/entrar`, sin secreto: el servidor mira de qué usuario es la
conexión y solo al que lanzó la prueba le redirige con el código. Donde eso no se puede saber (WSL,
que abre el navegador de Windows), no se abre nada: el enlace con el código se imprime y se copia.

No instala servicio, no toca `~/.config/bandeja` ni una instalación que ya haya, y usa la sesión de
Claude Code de la persona (que guarda su historial en `~/.claude`, como siempre).
"""

from __future__ import annotations

import asyncio
import contextlib
import getpass
import json
import os
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import NoReturn

from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

from bandeja import i18n, instalar, movil
from bandeja.acceso import Acceso, ErrorAcceso
from bandeja.config import cargar_config, ruta_config
from bandeja.extensiones import Extension

PREFIJO = "scrollbuilder-try-"
COOKIE = "scrollbuilder_try"
TABLAS_TCP = (Path("/proc/net/tcp"), Path("/proc/net/tcp6"))
# 127.0.0.1 y ::ffff:127.0.0.1 como los escribe el núcleo de Linux.
_LOOPBACK = {"0100007F", "0000000000000000FFFF00000100007F"}
AVISO = (
    "Prueba: al cerrarla se borran chats, tareas y objetivos. "
    "Los ficheros de tus proyectos se quedan."
)
DESDE_OTRA_WEB = "Este enlace no se abre desde otra web: pégalo en la barra del navegador."
NO_ERES_TU = "Este enlace solo abre la prueba a quien la ha lanzado."
YA_USADO = "Este enlace ya se ha usado. Pulsa Intro en la terminal para volver a abrirlo."
INSTALAR = "curl -LsSf https://github.com/sergimassabates1/scrollbuilder/raw/main/install.sh | sh"
SIN_ACCESO_FUERA = (
    "En la prueba no hay acceso desde fuera. Instala Scroll Builder para conectar el móvil."
)


def _t(texto: str, *huecos: object) -> str:
    return i18n.t(texto).format(*huecos)


def _decir(texto: str) -> None:
    """Si la terminal ya se ha cerrado, no decirlo no puede impedir el borrado."""
    with contextlib.suppress(OSError):
        print(texto, flush=True)


class SinAccesoFuera(Acceso):
    """El acceso desde fuera escribe servicios y publica puertos de todo el equipo, y la prueba se
    borra al cerrar: ahí no se activa ni se apaga nada."""

    def _no(self, *_: object, **__: object) -> NoReturn:
        raise ErrorAcceso("prueba", i18n.t(SIN_ACCESO_FUERA))

    local = cancelar = tailscale = temporal = _no
    cloudflare_tunel = cloudflare_direccion = rotar_token = abrir_solo = _no


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def restos(base: Path) -> list[int]:
    """Procesos que aún llevan el entorno de esta prueba (un servidor que dejó una conversación y
    ya no cuelga de nadie). Solo en Linux y WSL: en Mac no se puede leer así."""
    marca = f"BANDEJA_BASE={base}".encode()
    pids = []
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if marca in (proc / "environ").read_bytes().split(b"\0"):
                pids.append(int(proc.name))
        except OSError:
            continue  # de otro usuario o ya muerto
    return [p for p in pids if p != os.getpid()]


def _limpiar(base: Path) -> bool:
    """Mata lo que quede y borra la carpeta. `False` si algo de ella sigue en el disco."""
    for _ in range(3):
        for pid in restos(base):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        # Carpetas sin permiso de escritura (la caché de módulos de Go) no se pueden vaciar.
        for carpeta, hijas, _ficheros in os.walk(base):
            for ruta in (carpeta, *(os.path.join(carpeta, h) for h in hijas)):
                with contextlib.suppress(OSError):
                    modo = os.lstat(ruta).st_mode
                    if not stat.S_ISLNK(modo):
                        os.chmod(ruta, stat.S_IMODE(modo) | stat.S_IRWXU)
        shutil.rmtree(base, ignore_errors=True)
        if not base.exists():
            return True
        time.sleep(0.3)
    return False


def _cerrar(base: Path, codigo: int) -> int:
    """Borra la prueba y dice lo que de verdad ha pasado."""
    sueltos = sum(f.is_file() for f in (base / "data" / "bandeja" / "sin-proyecto").rglob("*"))
    if not _limpiar(base):
        _decir(_t("\nNo se ha podido borrar todo. Borra tú esta carpeta:\n  {0}", base))
        return 1
    if codigo != 0:
        _decir(_t("La prueba ha fallado (mira el mensaje de arriba). No ha quedado nada."))
        return 1
    if sueltos:
        _decir(_t("Se han borrado {0} ficheros creados sin proyecto.", sueltos))
    _decir(
        _t(
            "\nPrueba cerrada y borrada. Claude Code guarda su propio historial de las "
            "conversaciones, como siempre.\nPara instalarlo:\n  {0}",
            INSTALAR,
        )
    )
    return 0


def probar(puerto: int | None = None, *, abrir: bool = True) -> int:
    """El proceso de fuera: requisitos, carpeta temporal, lanzar y borrar."""
    i18n.fijar("en")
    if instalar.detectar_sistema() is None:
        _decir(_t("✗ sistema: Windows no está soportado\n    → Usa WSL"))
        return 1
    fallos = [c for c in instalar.comprobar_claude() if c.estado == "falla"]
    if fallos:
        for c in fallos:
            _decir(c.linea())
        return 1
    base = Path(tempfile.mkdtemp(prefix=PREFIJO)).resolve()
    hijo: subprocess.Popen[bytes] | None = None

    def parar(*_: object) -> None:
        if hijo is not None:
            hijo.terminate()

    # Antes de lanzar: una señal en ese hueco no puede dejar la carpeta sin borrar. Con Ctrl+C la
    # terminal avisa a los dos; aquí solo se reenvía (como SIGTERM, que no fuerza el apagado).
    anteriores = {
        s: signal.signal(s, parar) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    }
    codigo, resultado = 1, 1
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith("BANDEJA_")}
        env["BANDEJA_BASE"] = str(base)
        env["BANDEJA_CONFIG"] = str(base / "config" / "bandeja" / "config.toml")
        env["BANDEJA_PRUEBA_PADRE"] = str(os.getpid())
        argv = [sys.executable, "-m", "bandeja", "try", "--servir"]
        argv += ["--port", str(puerto or puerto_libre())]
        if not abrir:
            argv.append("--no-abrir")
        _decir(_t("Scroll Builder de prueba: nada se instala y todo se borra al cerrar."))
        hijo = subprocess.Popen(argv, env=env)
        codigo = hijo.wait()
    finally:
        resultado = _cerrar(base, codigo)
        for s, anterior in anteriores.items():
            signal.signal(s, anterior)
    return resultado


def se_puede_comprobar(sistema: instalar.Sistema) -> bool:
    """¿Se puede saber aquí de qué usuario es una conexión local? En WSL no: el navegador es de
    Windows."""
    if sistema == "linux":
        return TABLAS_TCP[0].is_file()
    return sistema == "mac" and shutil.which("lsof") is not None


def mismo_usuario(
    host: str,
    cliente: int,
    servidor: int,
    *,
    tablas: tuple[Path, ...] = TABLAS_TCP,
    uid: int | None = None,
) -> bool:
    """¿La conexión de `host`:`cliente` a 127.0.0.1:`servidor` la abrió este usuario? `False` si
    no se sabe: solo vale un cliente en 127.0.0.1 con exactamente una conexión así."""
    # Desde 127.0.0.2 otro usuario puede usar el mismo puerto que una conexión de la víctima.
    if host != "127.0.0.1":
        return False
    uid = os.getuid() if uid is None else uid
    duenos: list[int] = []
    for tabla in tablas:
        try:
            filas = tabla.read_text(encoding="ascii").splitlines()[1:]
        except OSError:
            continue
        for fila in filas:
            campos = fila.split()
            (ip_a, _, a), (ip_b, _, b) = campos[1].partition(":"), campos[2].partition(":")
            if (int(a, 16), int(b, 16)) == (cliente, servidor) and {ip_a, ip_b} <= _LOOPBACK:
                duenos.append(int(campos[7]))
    if duenos or tablas[0].is_file():
        return duenos == [uid]
    # Mac: sin root, `lsof -u` solo ve los procesos propios.
    r = instalar.ejecutar(
        ["lsof", "-a", "-u", str(uid), "-nP", f"-iTCP:{cliente}", "-sTCP:ESTABLISHED", "-Fn"]
    )
    return r.stdout.splitlines().count(f"n127.0.0.1:{cliente}->127.0.0.1:{servidor}") == 1


class Puerta:
    """`/entrar` deja pasar una vez cada vez que la terminal la abre, y caduca."""

    def __init__(self) -> None:
        self._hasta = 0.0
        self._candado = threading.Lock()

    def abrir(self) -> None:
        with self._candado:
            self._hasta = time.monotonic() + movil.CADUCA_S

    def pasar(self) -> bool:
        with self._candado:
            abierta, self._hasta = time.monotonic() < self._hasta, 0.0
            return abierta


def extension_entrar(puerta: Puerta, codigos: movil.Movil, puerto: int) -> Extension:
    async def entrar(request: Request) -> Response:
        # Otra web no puede abrirlo (ni gastarlo). Al teclearlo, pegarlo o abrirlo desde el
        # sistema el navegador manda `none`; los que no mandan la cabecera, pasan.
        if request.headers.get("sec-fetch-site", "none") not in ("none", "same-origin"):
            return PlainTextResponse(i18n.t(DESDE_OTRA_WEB), 403, headers=movil.SIN_RASTRO)
        host, cliente = request.client if request.client else ("", 0)
        if not await asyncio.to_thread(mismo_usuario, host, cliente, puerto):
            return PlainTextResponse(i18n.t(NO_ERES_TU), 403, headers=movil.SIN_RASTRO)
        if not puerta.pasar():
            return PlainTextResponse(i18n.t(YA_USADO), 410, headers=movil.SIN_RASTRO)
        # El código va en la respuesta, por el socket ya comprobado: nunca en una orden.
        destino = f"/movil#{codigos.crear()[0]}"
        return RedirectResponse(destino, 303, headers=movil.SIN_RASTRO)

    return Extension(nombre="prueba", rutas=lambda _: [Route("/entrar", entrar)])


def _abrir(url: str, sistema: instalar.Sistema) -> None:
    """El navegador se lanza desde un proceso aparte y sin el entorno de la prueba: si cuelga de
    ella, cerrar la prueba cerraría también el navegador de la persona."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("BANDEJA_")}
    orden = "import sys; from bandeja import instalar as i; i.abrir_navegador(*sys.argv[1:])"
    subprocess.Popen(
        [sys.executable, "-c", orden, sistema, url],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def servir_prueba(puerto: int, *, abrir: bool = True) -> int:
    """El proceso de dentro: solo lo lanza `probar`, con `BANDEJA_BASE` ya puesta."""
    from bandeja import cli
    from bandeja.auth import crear_usuario
    from bandeja.runner import matar_descendientes

    base = os.environ.get("BANDEJA_BASE")
    if not base:
        print("error: `--servir` is internal; run `scrollbuilder try`", file=sys.stderr)
        return 2
    padre = int(os.environ.get("BANDEJA_PRUEBA_PADRE") or os.getppid())
    i18n.fijar("en")
    ruta = ruta_config()
    instalar.crear_config(ruta, puerto, "en")
    # Sin demos ni cuentas: una demo es un servicio aparte que sobreviviría al borrado,
    # y vincular en la prueba dejaría el equipo dado de alta o su cookie de un año.
    texto = ruta.read_text(encoding="utf-8").replace('  "bandeja.demos_ext:extension",\n', "")
    extra = f'\ncookie = "{COOKIE}"\naviso_fijo = {json.dumps(AVISO, ensure_ascii=False)}\n'
    ruta.write_text(
        f'cuentas_url = ""\n{texto}{extra}',
        encoding="utf-8",
    )
    cfg = cargar_config(ruta)
    crear_usuario(cfg.auth_path, getpass.getuser(), secrets.token_urlsafe(32))
    codigos = movil.Movil()
    puerta = Puerta()
    sistema = instalar.detectar_sistema() or "linux"
    con_puerta = se_puede_comprobar(sistema)
    minutos = movil.CADUCA_S // 60

    def enlace() -> str:
        url = f"http://127.0.0.1:{puerto}"
        if con_puerta:
            puerta.abrir()
            return f"{url}/entrar"
        return f"{url}/movil#{codigos.crear()[0]}"

    def recibir() -> None:
        if not instalar.web_responde(puerto, instalar.ESPERA_WEB_S):
            return
        url = enlace()
        if con_puerta and abrir and instalar.hay_escritorio(sistema):
            _abrir(url, sistema)
            _decir(_t("Abriendo tu navegador. Si no se abre, usa este enlace:"))
        else:
            _decir(_t("Abre este enlace en el navegador de este equipo:"))
        _decir(f"  {url}")
        _decir(_t("Vale una vez y caduca en {0} minutos.", minutos))
        _decir(_t("Ctrl+C para cerrar la prueba y borrarla."))
        if sys.stdin.isatty():
            _decir(_t("Pulsa Intro para otro enlace."))
            while sys.stdin.readline():
                _decir(f"  {enlace()}")

    cerrando = (signal.SIGINT, signal.SIGTERM)

    def parar(*_: object) -> None:
        for s in cerrando:  # una sola vez: la segunda no puede cortar la limpieza
            signal.signal(s, signal.SIG_IGN)
        raise KeyboardInterrupt

    def vigilar() -> None:
        """Si matan al de fuera (`kill -9`), este no se queda sirviendo."""
        while os.getppid() == padre:
            time.sleep(1)
        os.kill(os.getpid(), signal.SIGTERM)

    # uvicorn apaga con orden y vuelve a lanzar la señal: sin esto, SIGTERM mataría el proceso
    # antes de cortar lo que las conversaciones dejaron en marcha.
    for s in cerrando:
        signal.signal(s, parar)
    signal.signal(signal.SIGHUP, lambda *_: os.kill(os.getpid(), signal.SIGTERM))
    threading.Thread(target=recibir, daemon=True).start()
    threading.Thread(target=vigilar, daemon=True).start()
    try:
        return cli.servir(
            cfg,
            config_ruta=ruta,
            extra=(extension_entrar(puerta, codigos, puerto),),
            clase_acceso=SinAccesoFuera,
            codigos_movil=codigos,
            nivel_log="warning",
        )
    except KeyboardInterrupt:
        return 0
    finally:
        for s in cerrando:
            signal.signal(s, signal.SIG_IGN)
        matar_descendientes(os.getpid())
        if os.getppid() != padre:
            _limpiar(Path(base))
