"""Terminal de la bandeja: una shell real en el equipo, dentro de la web (pestaña «Terminal»).

Es una extensión del núcleo (ver `extensiones.py`): rutas con el login y el CSRF de siempre, y una
vista que carga xterm.js. La salida llega por SSE (como el chat) y lo que se teclea, por POST: no
hace falta WebSocket ni dependencias nuevas, y el SSE pasa por el túnel igual que el resto.

Cada terminal es una shell con su pty. Se guarda un trozo de lo último que escribió (`MAX_BUFFER`)
para que recargar la página, o volver desde el móvil, recupere la pantalla. Se apagan solas tras un
rato sin nadie mirando (`INACTIVA_S`) y todas al parar el servidor. Se desactiva con
`terminal = false` en la config.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import fcntl
import json
import logging
import os
import pty
import secrets
import signal
import struct
import subprocess
import termios
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from bandeja import actualizacion, i18n
from bandeja.entorno import scrubbed_env
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Vista

if TYPE_CHECKING:
    from starlette.routing import BaseRoute

log = logging.getLogger("bandeja.terminal")

MAX_TERMINALES = 4
MAX_BUFFER = 256 * 1024  # lo último que se guarda de la pantalla (bytes)
MAX_ENTRADA = 64 * 1024  # lo máximo que se escribe de una vez
LECTURA = 64 * 1024
INACTIVA_S = 8 * 3600  # sin que nadie mire ni escriba
KEEPALIVE_S = 15  # latido del SSE: Cloudflare no corta un flujo callado
ESTATICOS = Path(__file__).parent / "web_terminal"
SOLO_TAILSCALE = "La terminal solo se abre por Tailscale"
_FILAS, _COLUMNAS = 24, 80


def _entorno() -> dict[str, str]:
    """El entorno de la shell: el del servidor sin lo que es del servidor (su venv, su
    configuración), para que `python` o `claude` sean los del usuario."""
    env = scrubbed_env({"TERM": "xterm-256color", "COLORTERM": "truecolor"})
    venv = env.pop("VIRTUAL_ENV", None)
    for k in [k for k in env if k.startswith("BANDEJA_")]:
        del env[k]
    if venv:
        env["PATH"] = os.pathsep.join(
            d for d in env.get("PATH", "").split(os.pathsep) if d != str(Path(venv) / "bin")
        )
    return env


def _tamano(fd: int, filas: int, columnas: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", filas, columnas, 0, 0))


def _limite(valor: Any, minimo: int, maximo: int, defecto: int) -> int:
    try:
        n = int(valor)
    except (TypeError, ValueError):
        return defecto
    return max(minimo, min(maximo, n))


@dataclass
class Terminal:
    id: str
    titulo: str
    cwd: str
    proceso: subprocess.Popen[bytes]
    fd: int
    creada: float
    buffer: bytearray = field(default_factory=bytearray)
    inicio: int = 0  # posición absoluta del primer byte de `buffer`
    fin: int = 0  # posición absoluta tras el último byte escrito
    codigo: int | None = None  # el código de salida de la shell, cuando termina
    usada: float = 0.0
    pendiente: bytearray = field(default_factory=bytearray)  # tecleado que el pty aún no aceptó
    escribiendo: bool = False  # hay un `add_writer` esperando a que el pty admita más
    cerrando: bool = False  # el pty ya se cerró; falta recoger la shell
    _aviso: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def vivo(self) -> bool:
        return self.codigo is None

    def anadir(self, datos: bytes) -> None:
        self.buffer += datos
        self.fin += len(datos)
        sobra = len(self.buffer) - MAX_BUFFER
        if sobra > 0:
            del self.buffer[:sobra]
            self.inicio += sobra
        self._despertar()

    def _despertar(self) -> None:
        self._aviso.set()
        self._aviso = asyncio.Event()

    def desde(self, pos: int) -> tuple[int, bytes]:
        """Lo escrito desde la posición `pos` (o desde lo más viejo que se guarda)."""
        pos = max(pos, self.inicio)
        return pos, bytes(self.buffer[pos - self.inicio :])

    def publico(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "titulo": self.titulo,
            "cwd": self.cwd,
            "vivo": self.vivo,
            "codigo": self.codigo,
            "creada": self.creada,
        }


class Terminales:
    """Las terminales abiertas. Todo corre en el bucle de asyncio del servidor."""

    def __init__(self, *, reloj: Any = time.monotonic, inactiva_s: float = INACTIVA_S) -> None:
        self._por_id: dict[str, Terminal] = {}
        self._reloj = reloj
        self._inactiva_s = inactiva_s

    def lista(self) -> list[Terminal]:
        return sorted(self._por_id.values(), key=lambda t: t.creada)

    def get(self, tid: str) -> Terminal:
        try:
            return self._por_id[tid]
        except KeyError:
            raise KeyError(i18n.t("no hay terminal {0}").format(tid)) from None

    def abrir(self, titulo: str, cwd: Path, shell: str, filas: int, columnas: int) -> Terminal:
        self.limpiar()
        if len(self._por_id) >= MAX_TERMINALES:
            raise ErrorHttp(
                409,
                {
                    "error": "demasiadas",
                    "detalle": i18n.t("Ya hay {0} terminales abiertas: cierra alguna.").format(
                        MAX_TERMINALES
                    ),
                },
            )
        maestro, esclavo = pty.openpty()
        try:
            _tamano(esclavo, filas, columnas)
            proceso = subprocess.Popen(
                [shell, "-i"],
                stdin=esclavo,
                stdout=esclavo,
                stderr=esclavo,
                cwd=cwd,
                env=_entorno(),
                start_new_session=True,
                # `start_new_session` hace el `setsid`; esto le da el pty como terminal de control.
                preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
            )
        except BaseException:
            os.close(maestro)
            raise
        finally:
            os.close(esclavo)
        os.set_blocking(maestro, False)
        ahora = self._reloj()
        t = Terminal(
            id=secrets.token_hex(6),
            titulo=titulo,
            cwd=str(cwd),
            proceso=proceso,
            fd=maestro,
            creada=time.time(),
            usada=ahora,
        )
        self._por_id[t.id] = t
        asyncio.get_running_loop().add_reader(maestro, self._leer, t)
        return t

    def _leer(self, t: Terminal) -> None:
        try:
            datos = os.read(t.fd, LECTURA)
        except BlockingIOError:
            return
        except OSError:  # EIO: la shell cerró el pty
            datos = b""
        if datos:
            t.anadir(datos)
            return
        self._acabar(t)

    def revisar(self, t: Terminal) -> None:
        """Una shell que salió dejando un trabajo en segundo plano con el pty abierto no da EIO:
        se detecta aquí (en el latido del flujo y al limpiar)."""
        if t.vivo and t.proceso.poll() is not None:
            self._matar_grupo(t, signal.SIGHUP)
            self._acabar(t)

    def _acabar(self, t: Terminal) -> None:
        """Cierra el pty y recoge la shell sin bloquear el bucle: si no muere sola, SIGKILL."""
        if t.cerrando:
            return
        t.cerrando = True
        loop = asyncio.get_running_loop()
        with contextlib.suppress(Exception):
            loop.remove_reader(t.fd)
            loop.remove_writer(t.fd)
        with contextlib.suppress(OSError):
            os.close(t.fd)
        self._cosechar(t, 0)

    def _cosechar(self, t: Terminal, intento: int) -> None:
        codigo = t.proceso.poll()
        if codigo is None:
            if intento == 10:
                self._matar_grupo(t, signal.SIGKILL)
            asyncio.get_running_loop().call_later(0.2, self._cosechar, t, intento + 1)
            return
        t.codigo = codigo
        t._despertar()

    @staticmethod
    def _matar_grupo(t: Terminal, senal: int) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(t.proceso.pid, senal)

    def escribir(self, tid: str, datos: bytes) -> None:
        """Lo tecleado va a una cola por terminal que el pty vacía a su ritmo (un pegado grande no
        cabe de una vez); si la cola se llena, se rechaza entero en vez de perder un trozo."""
        t = self.get(tid)
        if not t.vivo or t.cerrando:
            raise ErrorHttp(
                409, {"error": "terminada", "detalle": i18n.t("La terminal ya terminó.")}
            )
        if len(t.pendiente) + len(datos) > MAX_ENTRADA:
            raise ErrorHttp(
                429,
                {"error": "ocupada", "detalle": i18n.t("La terminal no lee: espera un momento.")},
            )
        t.usada = self._reloj()
        t.pendiente += datos
        self._vaciar(t)

    def _vaciar(self, t: Terminal) -> None:
        loop = asyncio.get_running_loop()
        while t.pendiente:
            try:
                n = os.write(t.fd, t.pendiente)
            except BlockingIOError:
                if not t.escribiendo:
                    t.escribiendo = True
                    loop.add_writer(t.fd, self._vaciar, t)
                return
            except OSError:  # la shell ya cerró el pty
                t.pendiente.clear()
                break
            del t.pendiente[:n]
        if t.escribiendo:
            t.escribiendo = False
            with contextlib.suppress(Exception):
                loop.remove_writer(t.fd)

    def redimensionar(self, tid: str, filas: int, columnas: int) -> None:
        t = self.get(tid)
        if t.vivo and not t.cerrando:
            _tamano(t.fd, filas, columnas)

    def cerrar(self, tid: str) -> None:
        t = self._por_id.pop(self.get(tid).id)
        if t.vivo and not t.cerrando:
            self._matar_grupo(t, signal.SIGHUP)
            self._acabar(t)

    def cerrar_todas(self) -> None:
        """Al parar el servidor: sin bucle al que volver, así que aquí sí se espera a las shells."""
        for t in list(self._por_id.values()):
            if not t.cerrando:
                self._matar_grupo(t, signal.SIGHUP)
                with contextlib.suppress(Exception):
                    asyncio.get_running_loop().remove_reader(t.fd)
                    asyncio.get_running_loop().remove_writer(t.fd)
                with contextlib.suppress(OSError):
                    os.close(t.fd)
                t.cerrando = True
            try:
                t.proceso.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._matar_grupo(t, signal.SIGKILL)
                t.proceso.wait()
        self._por_id.clear()

    def limpiar(self) -> None:
        """Da por terminadas las shells que salieron y apaga las que nadie usa."""
        ahora = self._reloj()
        for t in list(self._por_id.values()):
            self.revisar(t)
            if ahora - t.usada > self._inactiva_s:
                self.cerrar(t.id)

    async def flujo(
        self, t: Terminal, desde: int, desconectado: Any, keepalive_s: float = KEEPALIVE_S
    ) -> AsyncIterator[str]:
        """El SSE de una terminal: `data` lleva `{n, d}` (posición final y bytes en base64);
        al terminar la shell, un evento `fin` con el código."""
        yield ": conectado\n\n"
        pos = desde
        while True:
            t.usada = self._reloj()
            aviso = t._aviso
            pos, datos = t.desde(pos)
            if datos:
                pos += len(datos)
                carga = json.dumps({"n": pos, "d": base64.b64encode(datos).decode("ascii")})
                yield f"id: {pos}\ndata: {carga}\n\n"
                continue
            if not t.vivo:
                yield f"event: fin\ndata: {json.dumps({'codigo': t.codigo})}\n\n"
                return
            try:
                await asyncio.wait_for(aviso.wait(), timeout=keepalive_s)
            except TimeoutError:
                self.revisar(t)
                if await desconectado():
                    return
                yield ": ping\n\n"


def _shell() -> str:
    candidata = os.environ.get("SHELL", "")
    return candidata if candidata and os.access(candidata, os.X_OK) else "/bin/bash"


def _carpetas(nucleo: Nucleo) -> dict[str, tuple[str, Path]]:
    """Dónde se puede abrir una terminal: la casa y el repo de cada proyecto de la config."""
    out = {"casa": (i18n.t("Inicio"), Path.home())}
    for sid, s in nucleo.cfg.scopes.items():
        if s.repo.is_dir():
            out[sid] = (s.name, s.repo)
    return out


def por_tunel(request: Request) -> bool:
    """¿Llegó por el túnel de Cloudflare? Sus cabeceras `cf-*` lo delatan."""
    return any(k.lower().startswith("cf-") for k in request.headers)


def rutas(nucleo: Nucleo, terminales: Terminales) -> list[BaseRoute]:
    assert nucleo.protegido is not None and nucleo.leer_json is not None
    protegido_base, leer_json = nucleo.protegido, nucleo.leer_json

    def protegido(escribe: bool) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """El login y el CSRF de siempre y, antes que nada, el 403 a lo que llega por el túnel: una
        shell en el equipo no se abre por Cloudflare, que descifra el tráfico."""

        def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
            dentro = protegido_base(escribe)(fn)

            async def envuelto(request: Request) -> Response:
                if por_tunel(request):
                    return JSONResponse(
                        {
                            "error": "tunel",
                            "detalle": i18n.t(f"{SOLO_TAILSCALE}. Ábrela por Tailscale."),
                        },
                        status_code=403,
                    )
                respuesta: Response = await dentro(request)
                return respuesta

            return envuelto

        return deco

    @protegido(False)
    async def listar(request: Request) -> Response:
        terminales.limpiar()
        return JSONResponse(
            {
                "terminales": [t.publico() for t in terminales.lista()],
                "carpetas": [{"id": k, "nombre": n} for k, (n, _) in _carpetas(nucleo).items()],
                "maximo": MAX_TERMINALES,
            }
        )

    @protegido(True)
    async def crear(request: Request) -> Response:
        cuerpo = await leer_json(request)
        carpetas = _carpetas(nucleo)
        donde = str(cuerpo.get("carpeta") or "casa")
        if donde not in carpetas:
            raise ValueError(i18n.t("carpeta desconocida"))
        nombre, cwd = carpetas[donde]
        t = terminales.abrir(
            f"{nombre} · {len(terminales.lista()) + 1}",
            cwd,
            _shell(),
            _limite(cuerpo.get("filas"), 2, 200, _FILAS),
            _limite(cuerpo.get("columnas"), 2, 500, _COLUMNAS),
        )
        return JSONResponse(t.publico(), status_code=201)

    @protegido(False)
    async def salida(request: Request) -> Response:
        t = terminales.get(request.path_params["id"])
        # Al reconectar solo, el navegador manda el último `id` recibido.
        crudo = request.headers.get("last-event-id") or request.query_params.get("desde") or "0"
        desde = _limite(crudo, 0, 2**62, 0)
        return StreamingResponse(
            terminales.flujo(t, desde, request.is_disconnected),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @protegido(True)
    async def entrada(request: Request) -> Response:
        cuerpo = await leer_json(request)
        texto = cuerpo.get("d")
        if not isinstance(texto, str):
            raise ValueError(i18n.t("falta `d` (el texto que se teclea)"))
        datos = texto.encode("utf-8")
        if len(datos) > MAX_ENTRADA:
            raise ErrorHttp(
                413, {"error": "grande", "detalle": i18n.t("Demasiado texto de una vez.")}
            )
        terminales.escribir(request.path_params["id"], datos)
        return JSONResponse({"ok": True})

    @protegido(True)
    async def tamano(request: Request) -> Response:
        cuerpo = await leer_json(request)
        terminales.redimensionar(
            request.path_params["id"],
            _limite(cuerpo.get("filas"), 2, 200, _FILAS),
            _limite(cuerpo.get("columnas"), 2, 500, _COLUMNAS),
        )
        return JSONResponse({"ok": True})

    @protegido(True)
    async def cerrar(request: Request) -> Response:
        terminales.cerrar(request.path_params["id"])
        return JSONResponse({"ok": True})

    return [
        Route("/api/terminal", listar),
        Route("/api/terminal", crear, methods=["POST"]),
        Route("/api/terminal/{id}/salida", salida),
        Route("/api/terminal/{id}/entrada", entrada, methods=["POST"]),
        Route("/api/terminal/{id}/tamano", tamano, methods=["POST"]),
        Route("/api/terminal/{id}/cerrar", cerrar, methods=["POST"]),
    ]


ICONO = (
    '<rect x="1.5" y="2.5" width="11" height="9" rx="1.5" fill="none" stroke="currentColor" '
    'stroke-width="1.4"/><path d="M4 5.5l2 1.5-2 1.5M7.5 8.5h2.5" fill="none" '
    'stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>'
)


def extension() -> Extension:
    """La extensión «terminal»; la shell de cada terminal se apaga al parar el servidor."""
    terminales = Terminales()
    # Reiniciar cerraría las terminales: el actualizador espera a que no haya ninguna.
    actualizacion.OCUPANTES.append(lambda: bool(terminales.lista()))

    async def parar(_nucleo: Nucleo) -> None:
        terminales.cerrar_todas()

    return Extension(
        nombre="terminal",
        rutas=lambda nucleo: rutas(nucleo, terminales),
        vistas=[
            Vista(
                id="terminal",
                nombre="Terminal",
                script="terminal.js",
                css=("xterm.css", "terminal.css"),
                grupo="mas",
                icono=ICONO,
            )
        ],
        estaticos=ESTATICOS,
        al_parar=parar,
    )
