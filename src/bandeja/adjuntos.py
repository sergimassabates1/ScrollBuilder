"""Archivos e imágenes adjuntos al chat de la bandeja.

Como en Claude Code: el usuario adjunta un archivo y Claude lo recibe con su ruta en el equipo, y lo
lee con Read (que también ve las imágenes y los PDF). Se guardan fuera de los repos y del volcado
que va a GitHub: `<carpeta>/<id>.<ext>`, con sus datos en `<id>.meta.json` al lado. El nombre
original solo se guarda como texto: nunca forma parte de una ruta.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import i18n

TAMANO_MAX = 20 * 1024 * 1024  # por archivo; el túnel de Cloudflare admite hasta 100 MB
POR_MENSAJE_MAX = 10
CUOTA_MAX = 2 * 1024 * 1024 * 1024  # toda la carpeta: subir sin parar no llena el disco del PC
NOMBRE_MAX = 120
# Lo que la web puede pintar como imagen. SVG no: abierto en la misma web podría ejecutar scripts.
IMAGENES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_ID = re.compile(r"^[0-9a-f]{32}$")
_EXT = re.compile(r"^[a-z0-9]{1,10}$")


class Demasiado(ValueError):
    """El archivo supera TAMANO_MAX."""


class Lleno(ValueError):
    """La carpeta de adjuntos supera CUOTA_MAX."""


def _nombre(valor: str) -> str:
    """El nombre tal y como lo verá el usuario (y Claude): sin rutas ni caracteres de control."""
    nombre = valor.replace("\\", "/").rsplit("/", 1)[-1]
    nombre = "".join(c for c in nombre if c.isprintable()).strip()
    return nombre[:NOMBRE_MAX] or "archivo"


def _ext(nombre: str) -> str:
    _, punto, ext = nombre.rpartition(".")
    ext = ext.lower()
    return ext if punto and _EXT.match(ext) else "bin"


def _tipo(valor: str) -> str:
    tipo = valor.split(";", 1)[0].strip().lower()
    return tipo if re.match(r"^[a-z0-9.+-]+/[a-z0-9.+-]+$", tipo) else "application/octet-stream"


def _tamano(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


class Adjuntos:
    def __init__(self, carpeta: Path) -> None:
        self.carpeta = carpeta

    async def guardar(self, nombre: str, tipo: str, trozos: AsyncIterator[bytes]) -> dict[str, Any]:
        """Guarda lo que llega en `trozos`; pasado TAMANO_MAX no deja nada y lanza Demasiado."""
        self.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        ocupado = sum(f.stat().st_size for f in self.carpeta.iterdir() if f.is_file())
        if ocupado >= CUOTA_MAX:
            raise Lleno(i18n.t("la carpeta de adjuntos ya ocupa {0}").format(_tamano(ocupado)))
        nombre = _nombre(nombre)
        aid = uuid.uuid4().hex
        destino = self.carpeta / f"{aid}.{_ext(nombre)}"
        parcial = destino.with_suffix(destino.suffix + ".parcial")
        total = 0
        try:
            with parcial.open("wb") as f:
                async for trozo in trozos:
                    total += len(trozo)
                    if total > TAMANO_MAX:
                        raise Demasiado(i18n.t("el archivo supera {0}").format(_tamano(TAMANO_MAX)))
                    f.write(trozo)
            if total == 0:
                raise ValueError(i18n.t("archivo vacío"))
            parcial.rename(destino)
        finally:
            parcial.unlink(missing_ok=True)
        meta = {
            "id": aid,
            "nombre": nombre,
            "tipo": _tipo(tipo),
            "tamano": total,
            "fichero": destino.name,
            "subidoAt": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        }
        self._ruta_meta(aid).write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
        return self.publico(meta)

    def meta(self, aid: str) -> dict[str, Any]:
        """Los datos de un adjunto con su `ruta` absoluta; KeyError si no existe."""
        if not isinstance(aid, str) or not _ID.match(aid):
            raise KeyError(f"adjunto desconocido: {aid}")
        try:
            meta = json.loads(self._ruta_meta(aid).read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            raise KeyError(f"adjunto desconocido: {aid}") from None
        ruta = self.carpeta / str(meta.get("fichero") or "")
        if ruta.parent != self.carpeta or ruta == self._ruta_meta(aid) or not ruta.is_file():
            raise KeyError(f"adjunto desconocido: {aid}")
        return {**self.publico(meta), "ruta": str(ruta)}

    def resolver(self, ids: Any) -> list[dict[str, Any]]:
        """Los adjuntos de un mensaje (lista de ids, sin repetir), validados."""
        if ids is None:
            return []
        if not isinstance(ids, list) or len(ids) > POR_MENSAJE_MAX:
            raise ValueError(i18n.t("adjuntos: una lista de hasta {0}").format(POR_MENSAJE_MAX))
        vistos: list[str] = []
        for aid in ids:
            if aid not in vistos:
                vistos.append(aid)
        return [self.meta(aid) for aid in vistos]

    def _ruta_meta(self, aid: str) -> Path:
        # `.meta.json` y no `.json`: un adjunto `x.json` se guarda como `<id>.json`.
        return self.carpeta / f"{aid}.meta.json"

    @staticmethod
    def publico(meta: dict[str, Any]) -> dict[str, Any]:
        """Lo que ve la web y se guarda en el run: sin la ruta del PC."""
        return {k: meta[k] for k in ("id", "nombre", "tipo", "tamano") if k in meta}


def bloque(adjuntos: Sequence[dict[str, Any]]) -> str:
    """Lo que se añade al prompt para que Claude sepa qué se adjuntó y dónde está."""
    if not adjuntos:
        return ""
    lineas = [
        f"- {a['nombre']} ({a['tipo']}, {_tamano(int(a['tamano']))}): {a['ruta']}" for a in adjuntos
    ]
    return (
        "\n\nArchivos adjuntos (el usuario los ha subido desde la bandeja; léelos con Read, que "
        "también abre imágenes y PDF):\n" + "\n".join(lineas)
    )
