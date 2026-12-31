"""Actualizarse sola (Linux y WSL): qué hay instalado, qué eligió la persona y cómo se activa.

La pasada que baja, prueba y cambia de versión es `bandeja.actualizador`, en un proceso aparte que
lanza un temporizador de systemd. Aquí está lo que también usa la app.

En `<datos>/versiones/`: `actual` (enlace a la versión que corre), `bin/bandeja` (la arranca),
`<id>/` (un entorno completo por versión) y `estado.json`. El servicio arranca por `bin/bandeja`,
que resuelve el enlace al arrancar: cambiarlo no mueve nada bajo lo que ya está en marcha.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import tomllib
from collections.abc import Callable, MutableMapping
from importlib import metadata
from pathlib import Path
from typing import Any

from bandeja import i18n, instalar
from bandeja.config import dir_datos

ENSAYO = "BANDEJA_ENSAYO"  # carpeta de datos de la prueba: sin planificador, runs ni avisos
MARCA_COMMIT = "scrollbuilder-commit"  # en el entorno de una versión que puso el actualizador
CANALES = ("publicadas", "main")
# A quién llega la IP al buscar y bajar una versión.
SERVIDORES = "GitHub y PyPI"

Ejecutor = instalar.Ejecutor


def unidad() -> str:
    return os.environ.get("BANDEJA_UNIDAD") or instalar.UNIDAD


def _ruta_unidad(nombre: str | None = None) -> Path:
    return instalar.ruta_unidad().with_name(nombre or unidad())


def unidades_propias() -> tuple[str, str]:
    base = unidad().removesuffix(".service")
    return f"{base}-actualizar.service", f"{base}-actualizar.timer"


def dir_versiones() -> Path:
    return dir_datos() / "versiones"


def lanzador() -> Path:
    return dir_versiones() / "bin" / "bandeja"


# --- el estado -----------------------------------------------------------------------------------


def leer_estado() -> dict[str, Any]:
    try:
        datos = json.loads((dir_versiones() / "estado.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def guardar_estado(**cambios: Any) -> dict[str, Any]:
    """Cambia esos campos (con `None`, los quita). El fichero se sustituye entero y de golpe."""
    estado = {k: v for k, v in {**leer_estado(), **cambios}.items() if v is not None}
    carpeta = dir_versiones()
    carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = carpeta / f"estado.json.{os.getpid()}"
    tmp.write_text(json.dumps(estado, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(carpeta / "estado.json")
    return estado


# --- qué está instalado --------------------------------------------------------------------------


def _direct_url() -> dict[str, Any]:
    try:
        texto = metadata.distribution("bandeja").read_text("direct_url.json")
        datos = json.loads(texto or "{}")
    except (metadata.PackageNotFoundError, OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def commit_instalado() -> str:
    """El commit del programa que está corriendo, o "" si no se sabe (copia local, `.deb`)."""
    try:
        return (Path(sys.prefix) / MARCA_COMMIT).read_text(encoding="utf-8").strip()
    except OSError:
        return str(_direct_url().get("vcs_info", {}).get("commit_id", ""))


def firmantes() -> Path:
    """Quién puede firmar una versión publicada (formato `allowed_signers` de ssh)."""
    return Path(__file__).with_name("firmantes")


def hay_firmantes(fichero: Path | None = None) -> bool:
    try:
        lineas = (fichero or firmantes()).read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return any(x.strip() and not x.lstrip().startswith("#") for x in lineas)


def _recibo() -> tuple[list[str], str]:
    """(extras, motivo para no tocarla) según el recibo de `uv tool`, si lo hay."""
    try:
        recibo = tomllib.loads((Path(sys.prefix) / "uv-receipt.toml").read_text(encoding="utf-8"))
        requisitos = recibo["tool"]["requirements"]
    except (OSError, ValueError, KeyError):
        return list(leer_estado().get("extras", [])), ""
    if len(requisitos) != 1 or {"editable", "directory"} & set(requisitos[0]):
        return [], "Está instalado con paquetes o con una copia tuyos: actualízalo tú."
    return list(requisitos[0].get("extras", [])), ""


def repositorio() -> str:
    """De dónde se instaló: las versiones nuevas salen del mismo sitio."""
    url = str(leer_estado().get("repo") or _direct_url().get("url", ""))
    return url.removeprefix("git+").partition("?")[0]


def _orden_servicio() -> list[str]:
    """El `ExecStart` del servicio, o [] si no hay servicio o no es de Scroll Builder."""
    try:
        texto = _ruta_unidad().read_text(encoding="utf-8")
    except OSError:
        return []
    for linea in texto.splitlines():
        if linea.startswith("ExecStart="):
            try:
                orden = shlex.split(linea.removeprefix("ExecStart=").replace("%%", "%"))
            except ValueError:
                return []
            propio = "serve" in orden and any("bandeja" in x for x in orden[:4])
            return orden if propio else []
    return []


def por_lanzador() -> bool:
    """Si el servicio arranca por el enlace; no, si lo soltó el instalador o `desinstalar`."""
    return _orden_servicio()[:1] == [str(lanzador())]


def puesta() -> list[object]:
    """Lo que hay puesto. Cambia con cada cambio de versión, al soltar (el instalador) y mientras
    `uv` rehace su entorno: con eso una pasada sabe que alguien instaló mientras probaba."""
    entorno = (dir_versiones() / "actual").resolve()
    try:
        cuando = (entorno / "pyvenv.cfg" if entorno.is_dir() else entorno).stat().st_mtime_ns
    except OSError:
        try:
            cuando = entorno.stat().st_mtime_ns
        except OSError:
            cuando = 0
    return [str(entorno), cuando, leer_estado().get("soltado", 0)]


def config_del_servicio() -> Path | None:
    orden = _orden_servicio()
    if "--config" in orden[:-1]:
        return Path(orden[orden.index("--config") + 1])
    return None


def puerto_del_servicio(por_defecto: int) -> int:
    orden = _orden_servicio()
    if "--port" in orden[:-1]:
        return int(orden[orden.index("--port") + 1])
    return por_defecto


def motivo_no_disponible(ejec: Ejecutor = instalar.ejecutar) -> str:
    """Por qué esta copia no puede actualizarse sola; "" si puede."""
    if sys.platform != "linux":
        return "Solo en Linux y WSL: en este equipo se actualiza repitiendo el instalador."
    if not instalar.systemd_de_usuario(ejec) or not _orden_servicio():
        return "Hace falta el arranque automático de systemd: sin él, cambiar cortaría tu trabajo."
    if not commit_instalado() or not repositorio():
        return "No se instaló desde git con el instalador: actualízalo como lo instalaste."
    if not shutil.which("uv") or not shutil.which("git") or not shutil.which("ssh-keygen"):
        return "Faltan uv, git o ssh-keygen."
    return _recibo()[1]


# --- ponerla en marcha ---------------------------------------------------------------------------


def apuntar(enlace: Path, destino: Path) -> None:
    """Cambia un enlace de golpe: en ningún instante deja de existir."""
    enlace.parent.mkdir(parents=True, exist_ok=True)
    tmp = enlace.with_name(f".{enlace.name}.{os.getpid()}")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(destino)
    tmp.replace(enlace)


def _escribir_lanzador() -> None:
    ruta = lanzador()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(
        "#!/bin/sh\n"
        "# La versión que corre: se resuelve al arrancar, no después.\n"
        f"d=$(readlink -f {shlex.quote(str(dir_versiones() / 'actual'))}) || exit 1\n"
        'exec "$d/bin/python" -m bandeja "$@"\n',
        encoding="utf-8",
    )
    ruta.chmod(0o755)


def _ordenes_en_bin() -> list[Path]:
    carpeta = Path(os.environ.get("UV_TOOL_BIN_DIR") or Path.home() / ".local" / "bin")
    return [carpeta / "bandeja", carpeta / "scrollbuilder"]


def _cambiar_servicio(orden: list[str], ejec: Ejecutor) -> None:
    ruta = _ruta_unidad()
    nueva = "ExecStart=" + " ".join(instalar._sd(a) for a in orden)
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    lineas = [nueva if x.startswith("ExecStart=") else x for x in lineas]
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    ejec(["systemctl", "--user", "daemon-reload"])


def preparar(ejec: Ejecutor = instalar.ejecutar) -> str:
    """Deja el servicio arrancando por el enlace y el temporizador puesto. No baja ni reinicia nada:
    la versión que corre sigue siendo la misma. Devuelve el motivo si no se puede."""
    if motivo := motivo_no_disponible(ejec):
        return motivo
    orden = _orden_servicio()
    actual = dir_versiones() / "actual"
    original = leer_estado().get("orden_original")
    if orden[0] != str(lanzador()):
        original = orden
        apuntar(actual, Path(sys.prefix).resolve())
        guardar_estado(extras=_recibo()[0], repo=repositorio(), orden_original=orden)
    _escribir_lanzador()
    # `bandeja tablero` y compañía, los de la versión que corre. Solo enlaces que puso `uv tool`.
    enlaces = dict(leer_estado().get("enlaces", {}))
    for orden_bin in _ordenes_en_bin():
        if orden_bin.is_symlink() and "/uv/tools/bandeja/" in os.readlink(orden_bin):
            enlaces[str(orden_bin)] = os.readlink(orden_bin)
            apuntar(orden_bin, lanzador())
    guardar_estado(enlaces=enlaces, orden_original=original)

    resto = orden[min(orden.index(x) for x in ("--config", "serve") if x in orden) :]
    config = config_del_servicio()
    pasada = [str(lanzador()), *(["--config", str(config)] if config else [])]
    pasada += ["actualizar", "pasada"]
    entorno = [f"PATH={instalar._path_servicio()}"]
    entorno += [
        f"{k}={os.environ[k]}" for k in ("BANDEJA_BASE", "BANDEJA_UNIDAD") if k in os.environ
    ]
    servicio, temporizador = unidades_propias()
    _ruta_unidad(servicio).write_text(
        f"[Unit]\nDescription={i18n.t('Actualiza Scroll Builder')}\n\n"
        "[Service]\nType=oneshot\n"
        f"ExecStart={' '.join(instalar._sd(a) for a in pasada)}\n"
        + "".join(f"Environment={instalar._sd(x)}\n" for x in entorno)
        + "TimeoutStartSec=40min\nNice=10\n",
        encoding="utf-8",
    )
    _ruta_unidad(temporizador).write_text(
        f"[Unit]\nDescription={i18n.t('Actualiza Scroll Builder')}\n\n"
        "[Timer]\nOnActiveSec=1min\nOnBootSec=3min\nOnUnitInactiveSec=10min\n\n"
        "[Install]\nWantedBy=timers.target\n",
        encoding="utf-8",
    )
    _cambiar_servicio([str(lanzador()), *resto], ejec)
    r = ejec(["systemctl", "--user", "enable", "--now", temporizador])
    if r.returncode != 0:
        return f"systemctl: {r.stderr.strip() or r.returncode}"
    return ""


def _quitar_temporizador(ejec: Ejecutor) -> None:
    servicio, temporizador = unidades_propias()
    if _ruta_unidad(temporizador).exists():
        ejec(["systemctl", "--user", "disable", "--now", temporizador])
    for nombre in (servicio, temporizador):
        _ruta_unidad(nombre).unlink(missing_ok=True)


def soltar(ejec: Ejecutor = instalar.ejecutar) -> None:
    """Quita el temporizador y devuelve el servicio y las órdenes a como estaban (desinstalar, o
    reinstalar con el instalador). Lo que la persona eligió se conserva."""
    _quitar_temporizador(ejec)
    estado = leer_estado()
    for enlace, antes in estado.get("enlaces", {}).items():
        ruta = Path(enlace)
        if ruta.is_symlink() and os.readlink(ruta) == str(lanzador()):
            apuntar(ruta, Path(antes))
    original = estado.get("orden_original")
    if original and por_lanzador():
        _cambiar_servicio(list(original), ejec)
    veces = int(estado.get("soltado", 0)) + 1
    guardar_estado(orden_original=None, enlaces=None, en_curso=None, probada=None, soltado=veces)


# --- la prueba y si se puede reiniciar -----------------------------------------------------------

# Lo que un reinicio cortaría: cada uno dice si ahora mismo hay algo abierto.
OCUPANTES: list[Callable[[], bool]] = []


class Conexiones:
    """Cuenta los WebSocket abiertos (llamada, dictado, terminal): un reinicio los cortaría."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.abiertas = 0
        # Una sola por proceso: la de la app que sirve.
        OCUPANTES[:] = [f for f in OCUPANTES if getattr(f, "__func__", None) is not Conexiones.hay]
        OCUPANTES.append(self.hay)

    def hay(self) -> bool:
        return self.abiertas > 0

    async def __call__(self, scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "websocket":
            await self.app(scope, receive, send)
            return
        self.abiertas += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.abiertas -= 1


def ocupada() -> bool:
    return any(f() for f in OCUPANTES)


# --- lo que ve la app ----------------------------------------------------------------------------


def resumen(version: str, ejec: Ejecutor = instalar.ejecutar) -> dict[str, Any]:
    estado = leer_estado()
    canal = estado.get("canal", CANALES[0])
    motivo = motivo_no_disponible(ejec)
    # Sin nadie que firme las versiones publicadas no hay nada que ofrecer.
    if not motivo and canal == "publicadas" and not hay_firmantes():
        motivo = "Todavía no hay versiones firmadas: se actualiza repitiendo el instalador."
    consentimiento = estado.get("consentimiento")
    ultimo = estado.get("ultimo")
    return {
        "disponible": not motivo,
        "motivo": i18n.t(motivo) if motivo else "",
        "consentimiento": consentimiento,
        "pregunta": not motivo and consentimiento is None,
        "canal": canal,
        "version": version,
        "commit": commit_instalado()[:9],
        "ultimo": ultimo,
        "mirado": estado.get("mirado"),
        "servidores": i18n.t(SERVIDORES),
    }


def decidir(activar: bool, ejec: Ejecutor = instalar.ejecutar) -> str:
    """El sí o el no. Devuelve el motivo si dijo que sí y no se puede poner en marcha."""
    if not activar:
        guardar_estado(consentimiento="no")  # lo primero: una pasada en marcha lo mira
        # Si ya puso alguna versión, devolver el servicio a la de partida la arrancaría contra los
        # datos de hoy: se queda en la que corre y solo deja de buscar.
        if (dir_versiones() / "actual").resolve().parent == dir_versiones().resolve():
            _quitar_temporizador(ejec)
        else:
            soltar(ejec)
        return ""
    if motivo := preparar(ejec):
        return motivo
    guardar_estado(consentimiento="si")
    return ""


def al_arrancar(ejec: Ejecutor = instalar.ejecutar) -> None:
    """Dijo que sí y el temporizador no está (reinstaló con el instalador): se vuelve a poner."""
    if leer_estado().get("consentimiento") != "si":
        return
    if not _ruta_unidad(unidades_propias()[1]).exists():
        preparar(ejec)
