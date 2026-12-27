"""Las estrellas de los plugins: suman en Scroll Builder, sin cuenta de GitHub.

Dar una estrella manda al servidor de Scroll Builder dos cosas: qué plugin público es y una
**marca** al azar, distinta para cada plugin. La marca solo sirve para no contar dos
veces la misma y para poder quitarla; no lleva a la persona, ni junta sus estrellas
entre sí, ni es el identificador de las estadísticas opcionales. Solo sale cuando
alguien pulsa la estrella.

Sin red, o en una copia sin servidor, la estrella queda guardada en el equipo; lo pendiente se
manda al volver a abrir «Plugins». El estado vive en `plugins/estrellas.json`.
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bandeja import i18n
from bandeja.plugins import INCLUIDOS, _escribir
from bandeja.telemetria import PLUGINS, TIMEOUT_S, _SinRedireccion

log = logging.getLogger("bandeja.estrellas")

RESPUESTA_MAX = 1024 * 1024
REINTENTOS_POR_VUELTA = 20
# (método, url, cuerpo) → respuesta. Se sustituye en los tests.
Pedir = Callable[[str, str, bytes | None], bytes]


def pedir_https(metodo: str, url: str, cuerpo: bytes | None) -> bytes:
    if not url.startswith("https://"):
        raise OSError(i18n.t("solo https"))
    req = urllib.request.Request(
        url,
        data=cuerpo,
        method=metodo,
        headers={"Content-Type": "application/json", "User-Agent": "bandeja-estrellas/1"},
    )
    with urllib.request.build_opener(_SinRedireccion).open(req, timeout=TIMEOUT_S) as r:
        return bytes(r.read(RESPUESTA_MAX))


def incluidos() -> frozenset[str]:
    """Los que vienen con Scroll Builder: los únicos sin repo cuyo nombre puede salir del equipo."""
    return frozenset(PLUGINS) | {d.name for d in INCLUIDOS.iterdir() if d.is_dir()}


class Estrellas:
    def __init__(self, raiz: Path, endpoint: str, pedir: Pedir | None = None) -> None:
        self.ruta = raiz / "estrellas.json"
        self.url = f"{endpoint.rstrip('/')}/v1/estrellas" if endpoint else ""
        self._pedir = pedir
        self._cerrojo = threading.Lock()  # el fichero
        self._envio = threading.Lock()  # de una en una: dos toques seguidos llegan en orden

    def _leer(self) -> dict[str, dict[str, Any]]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
            return {
                k: v
                for k, v in datos.items()
                if isinstance(v, dict) and isinstance(v.get("marca"), str)
            }
        except (OSError, ValueError, AttributeError):
            return {}

    def _guardar(self, datos: dict[str, dict[str, Any]]) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _escribir(self.ruta, json.dumps(datos).encode())

    def _llamar(self, metodo: str, cuerpo: dict[str, Any] | None = None) -> dict[str, Any] | None:
        crudo = None if cuerpo is None else json.dumps(cuerpo).encode()
        try:
            datos = json.loads((self._pedir or pedir_https)(metodo, self.url, crudo))
        except urllib.error.HTTPError as e:
            log.info(i18n.t("estrellas: el servidor contestó %s"), e.code)
            return {"rechazada": True} if e.code == 400 else None
        except (OSError, ValueError) as e:
            log.info(i18n.t("estrellas: sin respuesta (%s)"), type(e).__name__)
            return None
        return datos if isinstance(datos, dict) else None

    def poner(self, clave: str, puesta: bool) -> int | None:
        """Apunta la estrella (o que se quita) y la manda. Devuelve el total nuevo de ese plugin, o
        None si no se pudo mandar: queda pendiente."""
        clave = clave.lower()
        if not self.url:
            return None
        with self._cerrojo:
            datos = self._leer()
            if clave not in datos and not puesta:
                return None  # nunca salió de este equipo: no hay nada que quitar
            marca = datos.get(clave, {}).get("marca") or str(uuid.uuid4())
            datos[clave] = {"marca": marca, "puesta": puesta, "enviada": False}
            self._guardar(datos)
        return self._enviar(clave)

    def _enviar(self, clave: str) -> int | None:
        with self._envio:
            with self._cerrojo:
                e = self._leer().get(clave)
            if e is None or e.get("enviada"):
                return None
            puesta = e.get("puesta") is True
            r = self._llamar("POST", {"plugin": clave, "marca": e["marca"], "puesta": puesta})
            total = r.get("total") if r else None
            rechazada = bool(r and r.get("rechazada"))  # reintentarla no serviría de nada
            if not isinstance(total, int) and not rechazada:
                return None
            with self._cerrojo:
                datos = self._leer()
                if datos.get(clave) == e:  # si cambió mientras tanto, sigue pendiente
                    if puesta and not rechazada:
                        datos[clave] = {**e, "enviada": True}
                    else:
                        del datos[clave]
                    self._guardar(datos)
            return total if isinstance(total, int) else None

    def totales(self) -> dict[str, int]:
        """Cuántas estrellas tiene cada plugin. De paso, manda lo que quedó pendiente."""
        if not self.url:
            return {}
        pendientes = [k for k, e in self._leer().items() if not e.get("enviada")]
        nuevos: dict[str, int] = {}
        for clave in pendientes[:REINTENTOS_POR_VUELTA]:
            total = self._enviar(clave)
            if total is not None:
                nuevos[clave] = total
            elif clave in self._leer():
                break  # sin red no se insiste
        r = self._llamar("GET")
        leidos = r.get("estrellas") if r else None
        if not isinstance(leidos, dict):
            return nuevos
        return {k: n for k, n in leidos.items() if isinstance(n, int)} | nuevos
