"""Archivos e imágenes adjuntos al chat de la bandeja.

Como en Claude Code: el usuario adjunta un archivo y Claude lo recibe con su ruta en el equipo, y lo
lee con Read (que también ve las imágenes y los PDF). Se guardan fuera de los repos y del volcado
que va a GitHub: `<carpeta>/<id>.<ext>`, con sus datos en `<id>.meta.json` al lado. El nombre
original solo se guarda como texto: nunca forma parte de una ruta.

Lo que se sube y no llega a usarse (quitado del cuadro, o de un mensaje que no se envió) se borra al
cabo de `SIN_USAR_S` (`limpiar`). Lo usado no se borra nunca.
"""

from __future__ import annotations

import contextlib
import json
import re
import time
import uuid
from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import i18n
from bandeja.store import Store

TAMANO_MAX = 20 * 1024 * 1024  # por archivo; el túnel de Cloudflare admite hasta 100 MB
POR_MENSAJE_MAX = 10
CUOTA_MAX = 2 * 1024 * 1024 * 1024  # toda la carpeta: subir sin parar no llena el disco del PC
NOMBRE_MAX = 120
SIN_USAR_S = 24 * 60 * 60  # lo que vive un adjunto que nadie ha usado
# Lo que la web puede pintar como imagen. SVG no: abierto en la misma web podría ejecutar scripts.
IMAGENES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_ID = re.compile(r"^[0-9a-f]{32}$")
_EXT = re.compile(r"^[a-z0-9]{1,10}$")
_FICHERO = re.compile(r"^([0-9a-f]{32})\.")  # lo que ha escrito `guardar`: lo demás no se toca
# Un tramo entero de hexadecimal: dentro puede haber un id con letras o cifras pegadas (`%20<id>`,
# o el `\u00e9<id>` que escribe `json.dumps` tras una tilde), así que se miran todas sus ventanas.
_TRAMOS = re.compile(r"[0-9a-f]{32,}")
# Subidas en curso por carpeta: hay varios `Adjuntos` sobre la misma (app y extensiones).
_EN_CURSO: dict[Path, int] = {}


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


def _ids_en(texto: str) -> Iterator[str]:
    """Todo lo que en `texto` podría ser un id, también solapado. De más solo hace que un adjunto
    se conserve. De uno en uno: un tramo largo no llena la memoria."""
    for m in _TRAMOS.finditer(texto):
        for i in range(m.start(), m.end() - 31):
            yield texto[i : i + 32]


def _ocupado(carpeta: Path) -> int:
    """Lo que pesa la carpeta, sin las subidas a medias. La limpieza puede borrar a la vez."""
    total = 0
    for f in carpeta.iterdir():
        if f.suffix == ".parcial":
            continue
        with contextlib.suppress(FileNotFoundError):
            if f.is_file():
                total += f.stat().st_size
    return total


class Adjuntos:
    def __init__(self, carpeta: Path) -> None:
        self.carpeta = carpeta

    async def guardar(self, nombre: str, tipo: str, trozos: AsyncIterator[bytes]) -> dict[str, Any]:
        """Guarda lo que llega en `trozos`; pasado TAMANO_MAX no deja nada y lanza Demasiado."""
        self.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        ocupado = _ocupado(self.carpeta)
        # Cada subida en curso reserva TAMANO_MAX: en paralelo tampoco se pasa de la cuota más
        # que con una sola.
        if ocupado + _EN_CURSO.get(self.carpeta, 0) * TAMANO_MAX >= CUOTA_MAX:
            raise Lleno(i18n.t("la carpeta de adjuntos ya ocupa {0}").format(_tamano(ocupado)))
        _EN_CURSO[self.carpeta] = _EN_CURSO.get(self.carpeta, 0) + 1
        try:
            return await self._escribir(nombre, tipo, trozos)
        finally:
            _EN_CURSO[self.carpeta] -= 1

    async def _escribir(
        self, nombre: str, tipo: str, trozos: AsyncIterator[bytes]
    ) -> dict[str, Any]:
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
        encontrados = [self.meta(aid) for aid in vistos]
        for aid in vistos:  # todos existen: quedan como usados y la limpieza no los toca
            self.marcar(aid)
        return encontrados

    def marcar(self, aid: str) -> None:
        """Apunta que el adjunto se ha usado, aunque luego desaparezca quien lo citaba."""
        ruta = self._ruta_meta(aid)
        meta = json.loads(ruta.read_text("utf-8"))
        if "usadoAt" in meta:
            return
        meta["usadoAt"] = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        nuevo = ruta.with_name(f"{ruta.name}.{uuid.uuid4().hex}.parcial")
        nuevo.write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
        nuevo.replace(ruta)

    def _usado(self, aid: str) -> bool:
        try:
            return "usadoAt" in json.loads(self._ruta_meta(aid).read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return False

    def limpiar(self, store: Store, ahora: float | None = None) -> int:
        """Borra los adjuntos sin usar de más de `SIN_USAR_S` y los restos de subidas rotas;
        devuelve cuántos. Usado es el que está marcado (`usadoAt`) o citado en cualquier documento
        del store (runs, preguntas, identidad de un proyecto…): así no se borra lo enviado antes
        de que existiera la marca."""
        # Un store sin ningún run no es el de esta carpeta (o no hay con qué saber qué se envió).
        if not self.carpeta.is_dir() or not store.versiones("runs"):
            return 0
        limite = (time.time() if ahora is None else ahora) - SIN_USAR_S
        grupos: dict[str, list[Path]] = {}
        recientes: set[str] = set()
        for f in self.carpeta.iterdir():
            if not (m := _FICHERO.match(f.name)):
                continue
            with contextlib.suppress(FileNotFoundError):
                if f.stat().st_mtime >= limite:
                    recientes.add(m[1])
                grupos.setdefault(m[1], []).append(f)
        viejos = {a for a in grupos if a not in recientes and not self._usado(a)}
        for coll in store.collections() if viejos else ():
            for doc in store.recorrer(coll):  # los runs enteros no caben a la vez
                viejos.difference_update(_ids_en(json.dumps(doc["data"])))
        borrados = 0
        for aid in viejos:
            if self._usado(aid):  # enviado mientras se miraba
                continue
            for f in grupos[aid]:
                f.unlink(missing_ok=True)
            borrados += 1
        return borrados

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
    return i18n.t(
        "\n\nArchivos adjuntos (el usuario los ha subido desde la bandeja; léelos con Read, que "
        "también abre imágenes y PDF):\n"
    ) + "\n".join(lineas)
