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


def activar(pid: str, config: Path, ejec: instalar.Ejecutor = instalar.ejecutar) -> str:
    """Pone las unidades y enciende la del proyecto. Devuelve el motivo si no se puede."""
    if motivo := motivo_no_disponible(ejec):
        return motivo
    if not re.fullmatch(r"[\w-]+", pid):  # va en el nombre de la unidad
        return i18n.t("el id del proyecto no sirve para un servicio")
    preparado = act.lanzador()
    arranque = [str(preparado)] if preparado.is_file() else [sys.executable, "-m", "bandeja"]
    orden = [*arranque, "--config", str(config), "cola", "pasada"]
    entorno = [f"PATH={instalar._path_servicio()}"]
    claves = ("BANDEJA_DATA_DIR", "BANDEJA_BASE", "BANDEJA_UNIDAD", "XDG_DATA_HOME")
    entorno += [f"{k}={os.environ[k]}" for k in claves if k in os.environ]
    servicio = act._ruta_unidad(f"{_base()}.service")
    servicio.parent.mkdir(parents=True, exist_ok=True)
    servicio.write_text(
        f"[Unit]\nDescription={i18n.t('Cola de publicación')} (%i)\n\n"
        "[Service]\nType=oneshot\n"
        f"ExecStart={' '.join(instalar._sd(a) for a in orden)} %i\n"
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
