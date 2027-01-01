"""El servicio aparte de la cola: un temporizador de systemd de usuario por proyecto, para que dos
proyectos no se esperen, todo siga sin ninguna conversación abierta y un reinicio de la app (al
instalar) no lo corte."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from bandeja import actualizacion as act
from bandeja import i18n, instalar


def _base() -> str:
    return act.unidad().removesuffix(".service") + "-cola@"


def motivo_no_disponible(ejec: instalar.Ejecutor = instalar.ejecutar) -> str:
    if sys.platform != "linux" or not instalar.systemd_de_usuario(ejec):
        return i18n.t("La cola necesita Linux o WSL con systemd de usuario.")
    return ""


def _arranque(config: Path) -> tuple[list[str], list[str]]:
    """Con qué se llama a la app desde una unidad, y su entorno."""
    preparado = act.lanzador()
    arranque = [str(preparado)] if preparado.is_file() else [sys.executable, "-m", "bandeja"]
    orden = [*arranque, "--config", str(config)]
    entorno = [f"PATH={instalar._path_servicio()}"]
    claves = ("BANDEJA_DATA_DIR", "BANDEJA_BASE", "BANDEJA_UNIDAD", "XDG_DATA_HOME")
    entorno += [f"{k}={os.environ[k]}" for k in claves if k in os.environ]
    return orden, entorno


def activar(pid: str, config: Path, ejec: instalar.Ejecutor = instalar.ejecutar) -> str:
    """Pone las unidades y enciende la del proyecto. Devuelve el motivo si no se puede."""
    if motivo := motivo_no_disponible(ejec):
        return motivo
    if not re.fullmatch(r"[\w-]+", pid):  # va en el nombre de la unidad
        return i18n.t("el id del proyecto no sirve para un servicio")
    orden, entorno = _arranque(config)
    servicio = act._ruta_unidad(f"{_base()}.service")
    servicio.parent.mkdir(parents=True, exist_ok=True)
    servicio.write_text(
        f"[Unit]\nDescription={i18n.t('Cola de publicación')} (%i)\n\n"
        "[Service]\nType=oneshot\n"
        f"ExecStart={' '.join(instalar._sd(a) for a in [*orden, 'cola', 'pasada'])} %i\n"
        + "".join(f"Environment={instalar._sd(x)}\n" for x in entorno)
        + "TimeoutStartSec=6h\nNice=10\n",
        encoding="utf-8",
    )
    act._ruta_unidad(f"{_base()}.timer").write_text(
        f"[Unit]\nDescription={i18n.t('Cola de publicación')} (%i)\n\n"
        "[Timer]\nOnActiveSec=10s\nOnUnitInactiveSec=1min\n\n"
        "[Install]\nWantedBy=timers.target\n",
        encoding="utf-8",
    )
    ejec(["systemctl", "--user", "daemon-reload"])
    r = ejec(["systemctl", "--user", "enable", "--now", f"{_base()}{pid}.timer"])
    return "" if r.returncode == 0 else r.stderr.strip()[-300:]


def desactivar(pid: str, ejec: instalar.Ejecutor = instalar.ejecutar) -> None:
    """Para el temporizador; una pasada en marcha se corta sola antes de su fase siguiente."""
    ejec(["systemctl", "--user", "disable", "--now", f"{_base()}{pid}.timer"])


def _base_version() -> str:
    return act.unidad().removesuffix(".service") + "-version@"


def activar_version(pid: str, config: Path, ejec: instalar.Ejecutor = instalar.ejecutar) -> str:
    """La versión periódica (`cola_version`): cada 12 horas, sin Claude. Devuelve el motivo si no
    se puede."""
    if motivo := motivo_no_disponible(ejec):
        return motivo
    if not re.fullmatch(r"[\w-]+", pid):
        return i18n.t("el id del proyecto no sirve para un servicio")
    orden, entorno = _arranque(config)
    orden = [*orden, "cola", "version"]
    servicio = act._ruta_unidad(f"{_base_version()}.service")
    servicio.parent.mkdir(parents=True, exist_ok=True)
    servicio.write_text(
        f"[Unit]\nDescription={i18n.t('Versión periódica')} (%i)\n\n"
        "[Service]\nType=oneshot\n"
        f"ExecStart={' '.join(instalar._sd(a) for a in orden)} %i\n"
        + "".join(f"Environment={instalar._sd(x)}\n" for x in entorno)
        + "TimeoutStartSec=30min\n",
        encoding="utf-8",
    )
    act._ruta_unidad(f"{_base_version()}.timer").write_text(
        f"[Unit]\nDescription={i18n.t('Versión periódica')} (%i)\n\n"
        "[Timer]\nOnCalendar=*-*-* 09,21:00:00\nPersistent=true\n\n"
        "[Install]\nWantedBy=timers.target\n",
        encoding="utf-8",
    )
    ejec(["systemctl", "--user", "daemon-reload"])
    r = ejec(["systemctl", "--user", "enable", "--now", f"{_base_version()}{pid}.timer"])
    return "" if r.returncode == 0 else r.stderr.strip()[-300:]


def desactivar_version(pid: str, ejec: instalar.Ejecutor = instalar.ejecutar) -> None:
    ejec(["systemctl", "--user", "disable", "--now", f"{_base_version()}{pid}.timer"])
