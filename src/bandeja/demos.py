"""Las demos de los proyectos: una por proyecto, y dónde corre la elige el usuario.

Una demo es una **receta** (cómo se enciende y en qué dirección se abre) en uno de tres sitios:

- `local`: un comando en la carpeta del proyecto, en este equipo. Se abre en `localhost`.
- `servidor`: un comando en un servidor del usuario, por SSH (con su clave de siempre: aquí no se
  guarda ninguna). Se abre en la URL que diga la receta.
- `externo`: ya publicada en un servicio (Vercel, Netlify, Fly…). Solo hay una URL: siempre está
  encendida y la bandeja comprueba que responde.

El sitio se elige una vez para todos los proyectos y cada proyecto puede tener el suyo. La receta
la escribe Claude desde una sesión del proyecto (`demos_mcp`).

**Quién decide qué se ejecuta.** El comando lo lanza la bandeja, fuera de los permisos de la sesión
que lo escribió. Por eso un comando nuevo o cambiado no corre hasta que el usuario lo ha visto y ha
pulsado «Activar»: la web manda la `firma` de lo que enseñaba y se guarda como aprobada. Después,
una sesión puede encender y apagar esa misma receta; si la cambia, vuelve a hacer falta el toque.

El estado vive en el store (`demos/<proyecto>` y `demos_config/main`), que ven igual el servidor web
y el servidor MCP. El proceso local va en su propia unidad de systemd si la hay (sobrevive a un
reinicio de la bandeja y al final de la sesión que lo encendió) y, si no, en su propio grupo de
procesos.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from bandeja import i18n
from bandeja.config import Config
from bandeja.store import Store, VersionConflict

log = logging.getLogger("bandeja.demos")

COLECCION = "demos"
CONFIG = ("demos_config", "main")
SITIOS = ("local", "servidor", "externo")
HORAS_MIN, HORAS_MAX, HORAS_DEFECTO = 1, 24, 4
COMANDO_MAX, URL_MAX, NOTA_MAX = 1000, 500, 1000
ARRANQUE = timedelta(minutes=3)  # lo que puede tardar en responder antes de darla por fallida
LANZANDO = timedelta(minutes=2)  # reservada pero aún sin proceso: otro la está lanzando
CACHE_URL_S = 8.0
# Un nombre o alias de SSH, con usuario opcional. Nunca empieza por «-» (sería una opción de ssh).
_DESTINO = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(@[A-Za-z0-9][A-Za-z0-9.-]*)?")

_SIN_ACTIVO: dict[str, Any] = {"activo": None, "until": None, "desde": None}

Ejecutor = Callable[..., "subprocess.CompletedProcess[str]"]


class ErrorDemo(Exception):
    """Lo que no se pudo hacer, en llano. `codigo` es lo que la web distingue."""

    def __init__(self, detalle: str, codigo: str = "demo") -> None:
        super().__init__(detalle)
        self.codigo = codigo


class DemoPropia(Protocol):
    """Una demo que lleva otra extensión (con su puerta, su GPU…) y sale en la misma lista."""

    id: str
    nombre: str
    proyecto: str  # el proyecto al que pertenece: ocupa su fila

    def horas(self) -> dict[str, int]: ...

    # {"on": bool, "until": iso | None, "url": str | None, "estado"?, "nota"?, "fallo"?: str}
    def estado(self) -> dict[str, Any]: ...

    # Si no puede ahora pero se puede insistir, `ErrorDemo(…, "ocupada")`.
    def encender(self, horas: int, forzar: bool) -> None: ...

    def apagar(self) -> None: ...


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instante(valor: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(valor).replace("Z", "+00:00")) if valor else None
    except ValueError:
        return None


# --- validar --------------------------------------------------------------------------------------


def _texto(valor: Any, que: str, maximo: int) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError(f"falta {que}")
    limpio = valor.strip()
    # `isprintable` deja fuera los caracteres invisibles y los que cambian la dirección del texto:
    # con ellos, el comando que se aprueba podría leerse distinto del que se ejecuta.
    if len(limpio) > maximo or not limpio.isprintable():
        raise ValueError(
            i18n.t("{0}: una línea de hasta {1} caracteres, sin ninguno invisible").format(
                que, maximo
            )
        )
    return limpio


def validar_url(valor: Any) -> str:
    url = _texto(valor, i18n.t("la dirección (`url`)"), URL_MAX)
    partes = urlsplit(url)
    try:
        _ = partes.port  # un puerto que no es un número lanza aquí, no al comprobar si responde
    except ValueError:
        raise ValueError(i18n.t("el puerto de la dirección no vale")) from None
    if " " in url:
        raise ValueError(i18n.t("la dirección no lleva espacios"))
    if partes.scheme not in ("http", "https") or not partes.hostname or partes.username:
        raise ValueError(i18n.t("la dirección empieza por https:// (o http://) y no lleva usuario"))
    return url


def validar_servidor(valor: Any) -> str:
    destino = str(valor or "").strip()
    if len(destino) > 200 or not _DESTINO.fullmatch(destino):
        raise ValueError(
            i18n.t(
                "Escribe el servidor como en tu terminal: usuario@servidor.ejemplo.com, "
                "o su alias de SSH."
            )
        )
    return destino


def _puerto(valor: Any) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or not 1024 <= valor <= 65535:
        raise ValueError(i18n.t("`puerto` es un número entre 1024 y 65535"))
    return valor


def validar_receta(sitio: str, datos: Mapping[str, Any]) -> dict[str, Any]:
    """La receta limpia para ese sitio: lo que falta o sobra, `ValueError`."""
    campos = {
        "local": {"comando", "puerto"},
        "servidor": {"comando", "puerto", "carpeta", "url"},
        "externo": {"url"},
    }[sitio]
    sobran = {k for k, v in datos.items() if v is not None} - campos
    if sobran:
        raise ValueError(
            i18n.t("en «{0}» la receta lleva solo {1}; sobra {2}").format(
                sitio, ", ".join(sorted(campos)), ", ".join(sorted(sobran))
            )
        )
    receta: dict[str, Any] = {}
    if "comando" in campos:
        receta["comando"] = _texto(
            datos.get("comando"), i18n.t("el comando (`comando`)"), COMANDO_MAX
        )
        receta["puerto"] = _puerto(datos.get("puerto"))
    if "carpeta" in campos:
        receta["carpeta"] = _texto(datos.get("carpeta"), i18n.t("la carpeta (`carpeta`)"), 300)
    if "url" in campos:
        receta["url"] = validar_url(datos.get("url"))
    return receta


# --- procesos en este equipo ----------------------------------------------------------------------


def _ejecutar(argv: Sequence[str], **kw: Any) -> subprocess.CompletedProcess[str]:
    """Nunca lanza: sin el programa, 127; si tarda demasiado, 124."""
    try:
        return subprocess.run(
            list(argv), capture_output=True, text=True, check=False, **{"timeout": 30, **kw}
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(
            list(argv), 127, "", i18n.t("no está instalado: {0}").format(argv[0])
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(list(argv), 124, "", i18n.t("tardó demasiado"))


def puerto_abierto(puerto: int) -> bool:
    try:
        with socket.create_connection(("localhost", puerto), timeout=0.6):
            return True
    except OSError:
        return False


def _shell(comando: str) -> list[str]:
    """Shell de entrada (lee el perfil del usuario: `node`, `uv`… suelen estar en su PATH)."""
    bash = shutil.which("bash")
    return [bash, "-lc", comando] if bash else ["/bin/sh", "-c", comando]


def _entorno(puerto: int) -> dict[str, str]:
    """Solo lo básico: la demo no hereda las claves que tenga el proceso de la bandeja."""
    quedan = ("HOME", "USER", "LOGNAME", "PATH", "LANG", "LC_ALL", "SHELL", "TMPDIR", "TZ")
    env = {k: os.environ[k] for k in quedan if os.environ.get(k)}
    env["PATH"] = f"{env.get('PATH', '/usr/bin:/bin')}:{Path.home() / '.local/bin'}"
    env["PORT"] = str(puerto)
    return env


class Procesos:
    """Lanza, mira y para el proceso de una demo en este equipo. `marca` es lo que hay que guardar
    para volver a encontrarlo desde otro proceso."""

    def __init__(self, logs: Path, ejecutor: Ejecutor = _ejecutar) -> None:
        self.logs = logs
        self.ejecutor = ejecutor
        self._systemd: bool | None = None

    def con_systemd(self) -> bool:
        if self._systemd is None:
            self._systemd = bool(shutil.which("systemd-run")) and (
                self.ejecutor(["systemctl", "--user", "show-environment"]).returncode == 0
            )
        return self._systemd

    def log(self, pid: str) -> Path:
        return self.logs / f"{pid}.log"

    @staticmethod
    def unidad(pid: str) -> str:
        return f"bandeja-demo-{pid}.service"

    def lanzar(self, pid: str, comando: str, carpeta: Path, puerto: int) -> dict[str, Any]:
        self.logs.mkdir(parents=True, exist_ok=True, mode=0o700)
        ruta = self.log(pid)
        ruta.write_text("", encoding="utf-8")
        env = _entorno(puerto)
        if self.con_systemd():
            # `env -i`: la unidad hereda el entorno de systemd del usuario, que puede tener claves.
            # `$$`: systemd cambia `$X` por su cuenta; así bash recibe lo que se aprobó.
            orden = ["env", "-i", *(f"{k}={v}" for k, v in env.items()), *_shell(comando)]
            r = self.ejecutor(
                [
                    *("systemd-run", "--user", "--quiet", "--collect"),
                    f"--unit={self.unidad(pid)}",
                    f"--working-directory={carpeta}",
                    f"--property=StandardOutput=append:{ruta}",
                    f"--property=StandardError=append:{ruta}",
                    "--",
                    *(a.replace("$", "$$") for a in orden),
                ]
            )
            if r.returncode != 0:
                if r.returncode == 124:  # tardó: pudo quedar lanzada
                    self.ejecutor(["systemctl", "--user", "stop", self.unidad(pid)], timeout=100)
                raise ErrorDemo(
                    i18n.t("No se pudo arrancar: {0}").format((r.stderr or r.stdout).strip()[:300])
                )
            return {"unidad": self.unidad(pid)}
        with ruta.open("ab") as salida:
            p = subprocess.Popen(
                _shell(comando),
                cwd=carpeta,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=salida,
                stderr=salida,
                start_new_session=True,
            )
        threading.Thread(target=p.wait, daemon=True).start()  # se recoge al acabar: sin zombis
        return {"pid": p.pid, "inicio": self._inicio(p.pid)}

    def _inicio(self, pid: int) -> str:
        """Cuándo arrancó: un pid se reutiliza, la pareja pid + hora no."""
        return self.ejecutor(["ps", "-o", "lstart=", "-p", str(pid)]).stdout.strip()

    def vivo(self, marca: Mapping[str, Any]) -> bool:
        if marca.get("unidad"):
            r = self.ejecutor(["systemctl", "--user", "is-active", str(marca["unidad"])])
            return r.stdout.strip() in ("active", "activating", "reloading")
        pid = marca.get("pid")
        if not isinstance(pid, int) or pid <= 1:
            return False
        inicio = self._inicio(pid)
        return bool(inicio) and inicio == marca.get("inicio")

    @staticmethod
    def _grupo_vivo(pgid: int) -> bool:
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):  # en macOS, un grupo ya muerto da permiso
            return False
        return True

    def parar(self, marca: Mapping[str, Any]) -> None:
        if marca.get("unidad"):
            r = self.ejecutor(["systemctl", "--user", "stop", str(marca["unidad"])], timeout=100)
            if r.returncode != 0 and self.vivo(marca):
                raise ErrorDemo(i18n.t("No se pudo parar: {0}").format(r.stderr.strip()[:300]))
            return
        if not self.vivo(marca):
            return
        for sig, espera in ((signal.SIGTERM, 5.0), (signal.SIGKILL, 2.0)):
            try:
                os.killpg(int(marca["pid"]), sig)
            except ProcessLookupError:
                return
            fin = time.monotonic() + espera
            while time.monotonic() < fin:
                if not self._grupo_vivo(int(marca["pid"])):  # el grupo: un hijo puede tardar más
                    return
                time.sleep(0.1)
        raise ErrorDemo(i18n.t("No se pudo parar: el proceso no responde."))

    def cola(self, pid: str, lineas: int = 12) -> str:
        """Las últimas líneas de la salida, para decir por qué falló."""
        try:
            with self.log(pid).open("rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 8000))
                texto = f.read().decode("utf-8", "replace")
        except OSError:
            return ""
        texto = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", texto)  # sin colores de terminal
        return "\n".join(texto.strip().splitlines()[-lineas:])[-2000:]


# --- un servidor del usuario, por SSH -------------------------------------------------------------

_CABEZA = """\
echo dentro
set -eu
d="$HOME/.bandeja-demos"; mkdir -p "$d"; p="$d/{pid}.pid"
arranque() {{ cat /proc/sys/kernel/random/boot_id 2>/dev/null || echo x; }}
viva() {{ [ -f "$p" ] && read -r n b < "$p" && [ "$b" = "$(arranque)" ] && kill -s 0 -- "-$n" 2>/dev/null; }}
"""  # noqa: E501
_ENCENDER = """\
if viva; then exit 0; fi
cd -- {carpeta}
export PORT={puerto}
if command -v bash > /dev/null; then s="bash -lc"; else s="sh -c"; fi
t=""; if command -v timeout > /dev/null; then t="timeout -k 10 {tope}"; fi
nohup setsid $t $s {comando} > "$d/{pid}.log" 2>&1 < /dev/null &
echo "$! $(arranque)" > "$p"
sleep 1
if ! viva; then tail -n 12 "$d/{pid}.log" >&2; rm -f "$p"; exit 9; fi
"""
_APAGAR = """\
if viva; then
  kill -s TERM -- "-$n" 2>/dev/null || true
  i=0; while viva && [ $i -lt 5 ]; do sleep 1; i=$((i+1)); done
  if viva; then kill -s KILL -- "-$n" 2>/dev/null || true; fi
fi
rm -f "$p"
"""


def _carpeta_remota(carpeta: str) -> str:
    """Entre comillas para la shell, dejando que `~/` sea la carpeta personal del servidor."""
    if carpeta == "~":
        return '"$HOME"'
    if carpeta.startswith("~/"):
        return f'"$HOME"/{shlex.quote(carpeta[2:])}'
    return shlex.quote(carpeta)


class Servidor:
    def __init__(self, ejecutor: Ejecutor = _ejecutar) -> None:
        self.ejecutor = ejecutor

    def _ssh(self, destino: str, guion: str, timeout: float = 40) -> None:
        argv = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
        r = self.ejecutor(
            [*argv, "--", validar_servidor(destino), "sh -s"], input=guion, timeout=timeout
        )
        if r.returncode == 0:
            return
        detalle = r.stderr.strip()
        # Si se cortó con el guion ya empezado, no se sabe si la demo arrancó.
        if r.returncode == 124 or (r.returncode == 255 and "dentro" in r.stdout):
            raise ErrorDemo(i18n.t("{0} no contestó a tiempo.").format(destino), "duda")
        if r.returncode == 255:
            if "Host key verification failed" in detalle:
                detalle = i18n.t(
                    "es la primera vez: conéctate una vez con «ssh {0}» y acéptalo"
                ).format(destino)
            elif "Permission denied" in detalle:
                detalle = i18n.t(
                    "no acepta tu clave de SSH: prueba «ssh {0}» en una terminal"
                ).format(destino)
            raise ErrorDemo(
                i18n.t("No se pudo entrar en {0}: {1}").format(destino, detalle[-300:]), "ssh"
            )
        raise ErrorDemo(
            i18n.t("Falló en el servidor: {0}").format(detalle[-600:] or i18n.t("sin detalle"))
        )

    def probar(self, destino: str) -> None:
        self._ssh(destino, "true\n", 20)

    def encender(self, destino: str, pid: str, receta: Mapping[str, Any]) -> None:
        guion = _CABEZA.format(pid=pid) + _ENCENDER.format(
            pid=pid,
            carpeta=_carpeta_remota(str(receta["carpeta"])),
            puerto=int(receta["puerto"]),
            tope=HORAS_MAX * 3600,  # si este equipo está apagado a su hora, se corta allí
            comando=shlex.quote(str(receta["comando"])),
        )
        self._ssh(destino, guion)

    def apagar(self, destino: str, pid: str) -> None:
        self._ssh(destino, _CABEZA.format(pid=pid) + _APAGAR)


def url_responde(url: str) -> bool:
    """¿Contesta algo? Un 401 o un 404 también es una web viva; un 502-504 es un proxy sin nada
    detrás."""
    try:
        pet = urllib.request.Request(url, headers={"User-Agent": "bandeja"})
        with urllib.request.urlopen(pet, timeout=4):
            return True
    except urllib.error.HTTPError as exc:
        return exc.code not in (502, 503, 504)
    except (OSError, ValueError, http.client.HTTPException):
        return False


# --- las demos ------------------------------------------------------------------------------------


@dataclass
class Demos:
    store: Store
    cfg: Config
    propias: Sequence[DemoPropia] = ()
    procesos: Procesos | None = None
    servidor: Servidor | None = None
    responde: Callable[[str], bool] = url_responde
    abierto: Callable[[int], bool] = puerto_abierto
    reloj: Callable[[], datetime] = lambda: datetime.now(UTC)

    def __post_init__(self) -> None:
        self.procesos_ = self.procesos or Procesos(self.cfg.data_dir / "demos")
        self.servidor_ = self.servidor or Servidor()
        # Uno por proyecto: un servidor que no contesta no para las demás demos.
        self._candados: defaultdict[str, threading.RLock] = defaultdict(threading.RLock)
        self._urls: dict[str, tuple[float, bool]] = {}

    # --- lo guardado ---

    def _poner(self, coll: str, doc_id: str, cambios: dict[str, Any]) -> None:
        """Cambia campos enteros (nunca mezcla dentro de ellos) y reintenta si otro escribió."""
        for intento in range(4):
            doc = self.store.get(coll, doc_id)
            datos = {**(doc["data"] if doc else {}), **cambios}
            datos = {k: v for k, v in datos.items() if v is not None}
            try:
                self.store.set(coll, doc_id, datos, doc["version"] if doc else None)
                return
            except VersionConflict:
                if intento == 3:
                    raise

    def _doc(self, pid: str) -> dict[str, Any]:
        doc = self.store.get(COLECCION, pid)
        return dict(doc["data"]) if doc else {}

    def config(self) -> dict[str, Any]:
        doc = self.store.get(*CONFIG)
        d = doc["data"] if doc else {}
        sitio = d.get("sitio")
        return {
            "sitio": sitio if sitio in SITIOS else None,
            "servidor": str(d.get("servidor") or ""),
        }

    def configurar(self, sitio: Any = None, servidor: Any = None) -> dict[str, Any]:
        cambios: dict[str, Any] = {}
        if servidor is not None:
            cambios["servidor"] = validar_servidor(servidor)
        if sitio is not None:
            if sitio not in SITIOS:
                raise ValueError(i18n.t("`sitio` es uno de: {0}").format(", ".join(SITIOS)))
            if sitio == "servidor" and not (cambios.get("servidor") or self.config()["servidor"]):
                raise ValueError(i18n.t("Falta tu servidor: escribe usuario@servidor.ejemplo.com."))
            cambios["sitio"] = sitio
        if not cambios:
            raise ValueError(i18n.t("nada que cambiar"))
        self._poner(*CONFIG, cambios)
        return self.config()

    def _propia(self, pid: str) -> DemoPropia | None:
        return next((d for d in self.propias if d.proyecto == pid), None)

    def _proyecto(self, pid: str) -> str:
        if pid not in self.cfg.scopes:
            raise KeyError(i18n.t("no existe el proyecto {0}").format(pid))
        return self.cfg.scopes[pid].name

    def sitio(self, pid: str, doc: Mapping[str, Any] | None = None) -> str | None:
        propio = (self._doc(pid) if doc is None else doc).get("sitio")
        elegido = propio if propio in SITIOS else self.config()["sitio"]
        return str(elegido) if elegido else None

    def _receta(self, sitio: str | None, doc: Mapping[str, Any]) -> dict[str, Any] | None:
        r = (doc.get("recetas") or {}).get(sitio) if sitio else None
        return dict(r) if isinstance(r, dict) else None

    def firma(self, pid: str, sitio: str, receta: Mapping[str, Any]) -> str:
        """Identifica exactamente qué se va a ejecutar y dónde."""
        que = {
            "sitio": sitio,
            **receta,
            "donde": self.config()["servidor"]
            if sitio == "servidor"
            else str(self.cfg.scopes[pid].repo),
        }
        return hashlib.sha256(json.dumps(que, sort_keys=True).encode()).hexdigest()[:24]

    # --- cambiar la receta ---

    def _sin_propia(self, pid: str) -> None:
        self._proyecto(pid)
        if self._propia(pid) is not None:
            raise ValueError(
                i18n.t("esta demo la lleva otra extensión: aquí solo se enciende y se apaga")
            )

    def _apagada(self, doc: Mapping[str, Any]) -> None:
        if doc.get("activo"):
            raise ErrorDemo(
                i18n.t("La demo está encendida: apágala antes de cambiarla."), "encendida"
            )

    def elegir_sitio(self, pid: str, sitio: Any) -> None:
        """`None` vuelve al de todos los proyectos."""
        self._sin_propia(pid)
        if sitio is not None and sitio not in SITIOS:
            raise ValueError(i18n.t("`sitio` es uno de: {0}").format(", ".join(SITIOS)))
        if sitio == "servidor" and not self.config()["servidor"]:
            raise ValueError(i18n.t("Falta tu servidor: escríbelo en Ajustes → Demos."))
        with self._candados[pid]:
            self._apagada(self._doc(pid))
            self._poner(COLECCION, pid, {"sitio": sitio, "fallo": None})

    def guardar_receta(self, pid: str, datos: Mapping[str, Any]) -> dict[str, Any]:
        self._sin_propia(pid)
        with self._candados[pid]:
            doc = self._doc(pid)
            sitio = self.sitio(pid, doc)
            if sitio is None:
                raise ErrorDemo(
                    i18n.t("El usuario aún no ha elegido dónde corren sus demos."), "sitio"
                )
            self._apagada(doc)
            receta = validar_receta(sitio, datos)
            recetas = {**(doc.get("recetas") or {}), sitio: receta}
            self._poner(COLECCION, pid, {"recetas": recetas, "fallo": None})
        return self.estado(pid)

    def preparando(self, pid: str, sesion: str, run: str) -> None:
        self._sin_propia(pid)
        datos = {"sesion": sesion, "run": run, "at": _iso(self.reloj())}
        self._poner(COLECCION, pid, {"preparando": datos, "fallo": None})

    # --- encender y apagar ---

    def encender(
        self, pid: str, *, horas: Any = None, firma: str | None = None, forzar: bool = False
    ) -> dict[str, Any]:
        """`firma`: la que vio el usuario al pulsar (la aprueba). Sin ella (una sesión), solo corre
        una receta ya aprobada."""
        self._proyecto(pid)
        propia = self._propia(pid)
        tope = propia.horas() if propia else {"max": HORAS_MAX, "defecto": HORAS_DEFECTO}
        horas = tope["defecto"] if horas is None else horas
        if isinstance(horas, bool) or not isinstance(horas, int):
            raise ValueError(i18n.t("`horas` es un número entero"))
        if not HORAS_MIN <= horas <= tope["max"]:
            raise ValueError(i18n.t("`horas` va de {0} a {1}").format(HORAS_MIN, tope["max"]))
        if propia is not None:
            propia.encender(horas, forzar)
            return self.estado(pid)
        with self._candados[pid]:
            doc = self._doc(pid)
            hasta = _iso(self.reloj() + timedelta(hours=horas))
            if doc.get("activo"):
                if self._estado_activo(doc, doc["activo"])[0] != "fallo":
                    self._poner(COLECCION, pid, {"until": hasta})  # solo cambia el plazo
                    return self.estado(pid)
                self._parar(pid, doc["activo"])  # caída o sin responder: se lanza de nuevo
                self._poner(COLECCION, pid, _SIN_ACTIVO)
            sitio = self.sitio(pid, doc)
            receta = self._receta(sitio, doc)
            if sitio is None:
                raise ErrorDemo(i18n.t("Elige antes dónde corren tus demos."), "sitio")
            if receta is None:
                raise ErrorDemo(i18n.t("Aún no está preparada."), "receta")
            if sitio == "externo":
                return self.estado(pid)  # siempre encendida: no hay nada que arrancar
            actual = self.firma(pid, sitio, receta)
            if firma is None and doc.get("aprobada") != actual:
                raise ErrorDemo(
                    i18n.t(
                        "El comando es nuevo o ha cambiado: el usuario tiene que verlo y pulsar "
                        "«Activar» en Demos una vez."
                    ),
                    "aprobar",
                )
            if firma is not None and firma != actual:
                raise ErrorDemo(i18n.t("La demo ha cambiado: revísala y pulsa otra vez."), "cambio")
            activo: dict[str, Any] = {"sitio": sitio, "puerto": receta["puerto"]}
            if sitio == "local":
                if self.abierto(receta["puerto"]):
                    raise ErrorDemo(
                        i18n.t(
                            "El puerto {0} ya lo usa otro programa. Ciérralo o pide a Claude "
                            "que cambie el puerto."
                        ).format(receta["puerto"]),
                        "puerto",
                    )
                activo["url"] = f"http://localhost:{receta['puerto']}"
            else:
                activo["destino"] = self.config()["servidor"]
                activo["url"] = receta["url"]
            # Se apunta antes de lanzar: si algo se corta a medias, consta y se apaga a su hora; y
            # si otro proceso (web y herramienta) la enciende a la vez, solo uno pasa de aquí.
            self._reservar(
                pid,
                {
                    "activo": {**activo, "lanzando": True},
                    "until": hasta,
                    "desde": _iso(self.reloj()),
                    "aprobada": actual,
                    "fallo": None,
                },
            )
            self._urls.clear()
            try:
                if sitio == "local":
                    proceso = self.procesos_.lanzar(
                        pid, receta["comando"], self.cfg.scopes[pid].repo, receta["puerto"]
                    )
                    self._poner(COLECCION, pid, {"activo": {**activo, "proceso": proceso}})
                else:
                    self.servidor_.encender(activo["destino"], pid, receta)
                    self._poner(COLECCION, pid, {"activo": activo})
            except (ErrorDemo, OSError) as exc:
                if isinstance(exc, ErrorDemo) and exc.codigo == "duda":
                    self._poner(COLECCION, pid, {"activo": activo})
                    raise ErrorDemo(
                        i18n.t(
                            "{0} Puede que haya arrancado: se queda como encendida y se apaga "
                            "a su hora."
                        ).format(exc),
                        "duda",
                    ) from exc
                self._poner(COLECCION, pid, _SIN_ACTIVO)
                raise
        return self.estado(pid)

    def _reservar(self, pid: str, cambios: dict[str, Any]) -> None:
        doc = self.store.get(COLECCION, pid)
        assert doc is not None  # hay receta
        datos = {k: v for k, v in {**doc["data"], **cambios}.items() if v is not None}
        try:
            if doc["data"].get("activo"):
                raise VersionConflict(COLECCION, pid, doc["version"])
            self.store.set(COLECCION, pid, datos, doc["version"])
        except VersionConflict as exc:
            raise ErrorDemo(
                i18n.t("Ya se está encendiendo: espera unos segundos."), "a_la_vez"
            ) from exc

    def _lanzando(self, doc: Mapping[str, Any]) -> bool:
        """Reservada y aún sin confirmar: otro proceso la está lanzando ahora mismo."""
        activo, desde = doc.get("activo") or {}, _instante(doc.get("desde"))
        return (
            bool(activo.get("lanzando")) and desde is not None and self.reloj() - desde < LANZANDO
        )

    def _viva(self, doc: Mapping[str, Any]) -> bool:
        """¿Sigue el proceso? En un servidor no se pregunta por SSH en cada vistazo: lo dice la
        URL."""
        activo = doc["activo"]
        return (
            activo.get("sitio") != "local"
            or self._lanzando(doc)
            or self.procesos_.vivo(activo.get("proceso") or {})
        )

    def _parar(self, pid: str, activo: Mapping[str, Any]) -> None:
        if activo.get("sitio") == "local":
            proceso = activo.get("proceso")
            if proceso is None and self.procesos_.con_systemd():  # se cortó justo al lanzarla
                proceso = {"unidad": self.procesos_.unidad(pid)}
            self.procesos_.parar(proceso or {})
        else:
            self.servidor_.apagar(str(activo.get("destino")), pid)
        self._urls.clear()

    def apagar(
        self, pid: str, fallo: str | None = None, *, olvidar: bool = False
    ) -> dict[str, Any]:
        """`olvidar`: si está en un servidor que ya no contesta, se da por apagada igualmente."""
        self._proyecto(pid)
        if (propia := self._propia(pid)) is not None:
            propia.apagar()
            return self.estado(pid)
        with self._candados[pid]:
            doc = self._doc(pid)
            if activo := doc.get("activo"):
                if self._lanzando(doc):
                    raise ErrorDemo(
                        i18n.t("Se está encendiendo: espera unos segundos."), "a_la_vez"
                    )
                try:
                    self._parar(pid, activo)  # si no se puede, sigue saliendo como encendida
                except ErrorDemo as exc:
                    if activo.get("sitio") == "local":
                        raise
                    if not olvidar:
                        raise ErrorDemo(
                            i18n.t("No se pudo apagar. {0}").format(exc), "parada"
                        ) from exc
                self._poner(COLECCION, pid, {**_SIN_ACTIVO, "fallo": fallo})
        return self.estado(pid)

    def revisar(self) -> bool:
        """Una vuelta del apagado automático: las que pasaron su hora y las que se cayeron."""
        hubo = False
        for doc in self.store.list(COLECCION):
            pid, d = doc["id"], doc["data"]
            if not d.get("activo") or pid not in self.cfg.scopes:
                continue
            try:
                hasta = _instante(d.get("until"))
                if hasta is None or self.reloj() >= hasta:
                    self.apagar(pid)
                    hubo = True
                elif not self._viva(d):
                    self.apagar(pid, i18n.t("Se ha cerrado sola."))
                    hubo = True
            except (ErrorDemo, OSError) as exc:
                log.warning(
                    i18n.t("demo %s: el apagado automático falló; se reintenta: %s"), pid, exc
                )
        return hubo

    # --- lectura ---

    def _responde(self, url: str) -> bool:
        ahora = time.monotonic()
        previo = self._urls.get(url)
        if previo is None or ahora - previo[0] > CACHE_URL_S:
            previo = (ahora, self.responde(url))
            self._urls[url] = previo
        return previo[1]

    def _run_vivo(self, prep: Mapping[str, Any]) -> bool:
        run = self.store.get("runs", str(prep.get("run") or ""))
        return bool(run and run["data"].get("status") in ("queued", "running"))

    def estado(self, pid: str) -> dict[str, Any]:
        """Una fila de la lista. `estado`: sin_preparar, preparando, apagada, arrancando,
        encendida o fallo."""
        base: dict[str, Any] = {"id": pid, "nombre": self._proyecto(pid), "fallo": None}
        if (propia := self._propia(pid)) is not None:
            est = propia.estado()
            return {
                **base,
                "propia": propia.id,
                "sitio": "local",
                "estado": est.get("estado") or ("encendida" if est["on"] else "apagada"),
                "until": est.get("until"),
                "url": est.get("url"),
                "nota": est.get("nota"),
                "fallo": est.get("fallo"),
                "horas": propia.horas(),
            }
        doc = self._doc(pid)
        activo = doc.get("activo")
        sitio = activo["sitio"] if activo else self.sitio(pid, doc)
        receta = self._receta(sitio, doc)
        prep = doc.get("preparando") or {}
        fila = {
            **base,
            "sitio": sitio,
            "sitioPropio": doc.get("sitio") in SITIOS,
            "receta": receta,
            "firma": self.firma(pid, sitio, receta) if sitio and receta else None,
            "sesion": prep.get("sesion"),
            "until": doc.get("until") if activo else None,
            "url": None,
            "fallo": doc.get("fallo"),
            "horas": {"min": HORAS_MIN, "max": HORAS_MAX, "defecto": HORAS_DEFECTO},
        }
        fila["aprobada"] = bool(fila["firma"]) and doc.get("aprobada") == fila["firma"]
        if activo:
            fila["url"] = activo["url"]
            fila["estado"], fila["fallo"] = self._estado_activo(doc, activo)
        elif prep and self._run_vivo(prep):
            fila["estado"] = "preparando"
        elif receta is None:
            fila["estado"] = "sin_preparar"
            if prep:
                fila["fallo"] = i18n.t("Claude terminó sin dejarla lista: mira qué dice.")
        elif sitio == "externo":
            fila["url"] = receta["url"]
            va = self._responde(receta["url"])
            fila["estado"] = "encendida" if va else "fallo"
            fila["fallo"] = None if va else i18n.t("La dirección no responde.")
        else:
            fila["estado"] = "fallo" if fila["fallo"] else "apagada"
        if fila["estado"] == "fallo" and sitio == "local":
            fila["log"] = self.procesos_.cola(pid)
        return fila

    def _estado_activo(
        self, doc: Mapping[str, Any], activo: Mapping[str, Any]
    ) -> tuple[str, str | None]:
        if not self._viva(doc):
            return "fallo", i18n.t("Se ha cerrado sola.")
        local = activo["sitio"] == "local"
        if self.abierto(activo["puerto"]) if local else self._responde(activo["url"]):
            return "encendida", None
        desde = _instante(doc.get("desde"))
        if desde is not None and self.reloj() - desde < ARRANQUE:
            return "arrancando", None
        donde = (
            i18n.t("en el puerto {0}").format(activo["puerto"])
            if local
            else i18n.t("en su dirección")
        )
        return "fallo", i18n.t("Está en marcha, pero no responde {0}.").format(donde)

    def _fila(self, pid: str) -> dict[str, Any]:
        """Una fila que no se puede leer no deja sin lista a las demás."""
        try:
            return self.estado(pid)
        except Exception:
            log.exception(i18n.t("demo %s: no se pudo leer su estado"), pid)
            return {
                "id": pid,
                "nombre": self._proyecto(pid),
                "sitio": None,
                "estado": "fallo",
                "fallo": i18n.t("No se pudo leer su estado."),
                "horas": {"min": HORAS_MIN, "max": HORAS_MAX, "defecto": HORAS_DEFECTO},
            }

    def todas(self) -> dict[str, Any]:
        ids = list(self.cfg.scopes)
        with ThreadPoolExecutor(max_workers=8) as hilos:  # cada una puede esperar a su URL
            filas = list(hilos.map(self._fila, ids))
        return {**self.config(), "demos": filas}

    def esperar(self, pid: str, segundos: float) -> dict[str, Any]:
        """Hasta que deje de arrancar (o se acabe el tiempo)."""
        fin = time.monotonic() + segundos
        while (fila := self.estado(pid))["estado"] == "arrancando" and time.monotonic() < fin:
            time.sleep(1)
            self._urls.clear()
        return fila


def de(n: Any) -> Demos:
    """Las demos de este `Nucleo` (una vez por proceso, en `n.extra`)."""
    d = n.extra.get(COLECCION)
    if d is None:
        propias: list[DemoPropia] = []
        for e in n.registro.extensiones if n.registro else ():
            if e.demos is not None:
                propias.extend(e.demos(n))
        d = n.extra[COLECCION] = Demos(n.store, n.cfg, propias)
    return d  # type: ignore[no-any-return]
