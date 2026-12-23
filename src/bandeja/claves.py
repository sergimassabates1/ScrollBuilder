"""Claves de los proveedores de la nube: un JSON 0600 fuera del repo y de los datos.

Forma `{"version": 1, "proveedores": {id: {"clave": …}}}`: una extensión que ya guarde ahí las
claves de sus integraciones puede apuntar `claves_path` a ese fichero y compartirlas (la de
OpenRouter, por ejemplo, es la misma del chat).
La web solo ve los 4 últimos caracteres; las sesiones de Claude tienen denegada la carpeta de
config (`rutas_protegidas`). Escritura atómica y 0600 desde el primer byte.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from bandeja import i18n

CLAVE_MAX = 500
_CERROJO = threading.Lock()


def enmascarar(clave: str | None) -> str | None:
    """«…1234»: lo único de la clave que vuelve a la web."""
    if not clave:
        return None
    return "…" + clave[-4:] if len(clave) > 8 else "…"


def validar(valor: Any) -> str:
    if not isinstance(valor, str):
        raise ValueError(i18n.t("la clave debe ser un texto"))
    limpia = valor.strip()
    if not limpia or len(limpia) > CLAVE_MAX:
        raise ValueError(i18n.t("la clave debe tener de 1 a {0} caracteres").format(CLAVE_MAX))
    if any(c.isspace() or not c.isprintable() for c in limpia):
        raise ValueError(i18n.t("la clave no puede llevar espacios ni caracteres de control"))
    return limpia


class Claves:
    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta.expanduser()

    def _leer(self) -> dict[str, Any]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"version": 1, "proveedores": {}}
        if not isinstance(datos, dict) or not isinstance(datos.get("proveedores"), dict):
            return {"version": 1, "proveedores": {}}
        return datos

    def obtener(self, id_: str) -> str | None:
        conf = self._leer()["proveedores"].get(id_)
        clave = conf.get("clave") if isinstance(conf, dict) else None
        return clave if isinstance(clave, str) and clave else None

    def mascara(self, id_: str) -> str | None:
        return enmascarar(self.obtener(id_))

    def _escribir(self, datos: dict[str, Any]) -> None:
        carpeta = self.ruta.parent
        carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        carpeta.chmod(0o700)
        tmp = carpeta / f".{self.ruta.name}.{uuid.uuid4().hex}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.ruta)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()
            raise
        self.ruta.chmod(0o600)

    def guardar(self, id_: str, clave: str) -> None:
        clave = validar(clave)
        with _CERROJO:
            datos = self._leer()
            conf = datos["proveedores"].get(id_)
            datos["proveedores"][id_] = {**(conf if isinstance(conf, dict) else {}), "clave": clave}
            self._escribir(datos)

    def borrar(self, id_: str) -> None:
        with _CERROJO:
            datos = self._leer()
            conf = datos["proveedores"].get(id_)
            if isinstance(conf, dict) and "clave" in conf:
                conf = {k: v for k, v in conf.items() if k != "clave"}
                datos["proveedores"][id_] = conf
                self._escribir(datos)
