"""Dictado ligero con TinyASR para equipos con poca memoria. **Apagado de serie.**

TinyASR (Telegram, Apache-2.0) ocupa ~80 MB en disco y ~0,1 GB de memoria por idioma, frente a
~1,5 GB de Parakeet Ultra, pero se equivoca bastante más y en español el vocabulario casi no le
ayuda. Por eso solo se usa si se pide: `BANDEJA_TINYASR=on` y su biblioteca en
`BANDEJA_TINYASR_DIR` (por defecto
`~/.local/share/bandeja/voz/tinyasr`). No hay paquete pip: la biblioteca se compila en cada sistema
(`docs/voz-y-reunion.md`). Los modelos se bajan solos la primera vez.

Reconoce **un idioma por pasada**: el que pida la web o el de la app.
"""

from __future__ import annotations

import ctypes
import gzip
import hashlib
import json
import logging
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from bandeja import i18n
from bandeja.voz import preferido
from bandeja.voz_parakeet import Descarga, OidoLigero

log = logging.getLogger("bandeja.voz")

MODELO = "tinyasr"
DIR_POR_DEFECTO = Path.home() / ".local" / "share" / "bandeja" / "voz" / MODELO
BIBLIOTECA = {"win32": "tinyasr.dll", "darwin": "libtinyasr.dylib"}.get(
    sys.platform, "libtinyasr.so"
)
# Un commit fijo del repositorio de modelos: las huellas de abajo son las de esos ficheros.
URL = "https://huggingface.co/TelegramMessenger/TinyASR/resolve/688bb321efd4609a4ff1378647faba0a6ce4e48e/models/"
# Un modelo por idioma: en inglés, el que además trae el español se equivoca más (FLEURS: 9,6 %
# de palabras mal frente a 8,1 %).
ASR = {"es": "en-es-it-pt.tzf", "en": "en-ru-uk.tzf"}
VAD = "silero_vad.onnx"
FICHEROS = {
    ASR["es"]: "93d31b5893148bc52012611ad0075fd84d1b51eee5b32bac8fca39fa1c8afdf3",
    ASR["en"]: "78ab8bfdf294829dcc804ec9403283bb9ce4e69483ea59812c49ea5934b7ee69",
    VAD: "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31",
}
HILOS = 4


def _carpeta() -> Path:
    return Path(os.environ.get("BANDEJA_TINYASR_DIR") or DIR_POR_DEFECTO)


def disponible() -> bool:
    """Pedido con `BANDEJA_TINYASR=on` y con su biblioteca compilada en la carpeta."""
    pedido = os.environ.get("BANDEJA_TINYASR", "").strip().lower() in ("on", "1", "si", "sí")
    return pedido and (_carpeta() / BIBLIOTECA).is_file()


class DescargaTiny(Descarga):
    """Los modelos, cada uno comprimido con gzip; se comprueban antes de dejarlos en su sitio."""

    def __init__(self, carpeta: Path | None = None, url: str = URL) -> None:
        super().__init__(carpeta or _carpeta(), url)

    def lista(self) -> bool:
        return all((self.carpeta / f).is_file() for f in FICHEROS)

    def _bajar(self) -> None:
        try:
            self.carpeta.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self.carpeta, prefix=".bajando-") as tmp:
                for k, (nombre, huella) in enumerate(FICHEROS.items()):
                    with urllib.request.urlopen(f"{self.url}{nombre}.gz", timeout=60) as r:
                        datos = gzip.decompress(r.read())
                    if hashlib.sha256(datos).hexdigest() != huella:
                        raise ValueError(i18n.t("{0} no es el esperado").format(nombre))
                    (Path(tmp) / nombre).write_bytes(datos)
                    self.hecho = (k + 1) / (len(FICHEROS) + 1)
                for nombre in FICHEROS:
                    (Path(tmp) / nombre).replace(self.carpeta / nombre)
            self.hecho = 1.0
            log.info(i18n.t("modelo de voz %s listo en %s"), MODELO, self.carpeta)
        except Exception as exc:  # sin red, disco lleno, fichero cambiado…
            self.error, self._fallo = str(exc), time.monotonic()
            log.warning(i18n.t("no se pudo bajar el modelo de voz %s: %s"), MODELO, exc)


class Reconocedor:
    """La API de C de TinyASR (`tinyasr.h`, versión 10) para un audio entero."""

    def __init__(self, carpeta: Path, hilos: int) -> None:
        lib = ctypes.CDLL(str(carpeta / BIBLIOTECA))
        p, s, n = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t
        u = ctypes.c_uint32
        firmas: dict[str, tuple[Any, list[Any]]] = {
            "load_file": (p, [s, s, s, n]),
            "free": (None, [p]),
            "set_threads": (None, [p, u]),
            "file_new": (p, [p, s, u, s, n]),
            "file_set_context": (None, [p, s, s, s, ctypes.c_float]),
            "file_push": (None, [p, p, n]),
            "file_finish": (None, [p]),
            "file_next": (s, [p]),
            "file_free": (None, [p]),
        }
        for nombre, (sale, entra) in firmas.items():
            f = getattr(lib, f"tinyasr_{nombre}")
            f.restype, f.argtypes = sale, entra
        self._lib = lib
        self._carpeta, self._hilos = carpeta, hilos
        self._modelos: dict[str, int] = {}  # cada idioma se carga la primera vez que se dicta

    def _modelo(self, idioma: str) -> int:
        if idioma not in self._modelos:
            err = ctypes.create_string_buffer(512)
            m = self._lib.tinyasr_load_file(
                os.fsencode(self._carpeta / ASR[idioma]),
                os.fsencode(self._carpeta / VAD),
                err,
                len(err),
            )
            if not m:
                raise RuntimeError(err.value.decode(errors="replace"))
            self._lib.tinyasr_set_threads(m, self._hilos)
            self._modelos[idioma] = m
        return self._modelos[idioma]

    def __del__(self) -> None:
        for m in getattr(self, "_modelos", {}).values():
            self._lib.tinyasr_free(m)

    def oir(self, pcm: Any, idioma: str, terminos: list[str]) -> list[dict[str, Any]]:
        """Las palabras `{ini, fin, texto}` de un PCM float32 de 16 kHz."""
        lib = self._lib
        err = ctypes.create_string_buffer(512)
        f = lib.tinyasr_file_new(self._modelo(idioma), idioma.encode(), 0, err, len(err))
        if not f:
            raise RuntimeError(err.value.decode(errors="replace"))
        try:
            if terminos:
                texto = ", ".join(terminos).encode()
                lib.tinyasr_file_set_context(f, None, texto, None, 0.0)
            pcm = pcm.astype("float32", order="C", copy=False)
            lib.tinyasr_file_push(f, pcm.ctypes.data, len(pcm))
            lib.tinyasr_file_finish(f)
            palabras: list[dict[str, Any]] = []
            while (trozo := lib.tinyasr_file_next(f)) is not None:
                for w in json.loads(trozo):
                    if not (texto_w := w["text"].strip()):
                        continue  # saltos de párrafo
                    if w.get("join") and palabras:
                        palabras[-1]["texto"] += texto_w
                        palabras[-1]["fin"] = w["end"]
                    else:
                        palabras.append({"ini": w["start"], "fin": w["end"], "texto": texto_w})
            return palabras
        finally:
            lib.tinyasr_file_free(f)


class OidoTiny(OidoLigero):
    """`OidoLigero` (texto en vivo, contexto, soltar el modelo sin uso) con TinyASR dentro."""

    modelo = MODELO

    def __init__(
        self,
        descarga: Descarga | None = None,
        *,
        ocioso_s: float | None = None,
        crear: Any = Reconocedor,
    ) -> None:
        super().__init__(descarga or DescargaTiny(), ocioso_s=ocioso_s, crear=crear)
        self.hilos = min(HILOS, os.cpu_count() or HILOS)

    def _cargado(self) -> tuple[Any, str]:
        with self._candado:
            if self._r is None:
                if not self.descarga.lista():
                    self.descarga.lanzar()
                    raise RuntimeError(self.falta())
                try:
                    self._r = self._crear(self.descarga.carpeta, self.hilos)
                except Exception as exc:
                    raise RuntimeError(
                        i18n.t("no carga el modelo de voz: {0}").format(exc)
                    ) from exc
            self._en_uso()
            return self._r, ""

    def falta(self) -> str:
        if self.descarga.bajando():
            return i18n.t(
                "Descargando el modelo de voz ({0}, unos 80 MB, solo esta vez). "
                "Inténtalo de nuevo en unos minutos."
            ).format(format(self.descarga.hecho, ".0%"))
        return super().falta()

    def poner_vocabulario(self, terminos: list[str]) -> None:
        self._terminos = list(terminos)

    def _oir(self, pcm: Any, idioma: str | None = None) -> Any:
        if idioma not in ASR:  # sin elegir (o uno sin modelo): el de la app
            idioma = preferido()
        r, _ = self._cargado()
        with self._turno:
            t = time.monotonic()
            palabras = r.oir(pcm, idioma, self._terminos)
            if len(pcm) >= 16000:
                self._medir(len(pcm) / 16000, time.monotonic() - t)
        texto = " ".join(w["texto"] for w in palabras)
        return SimpleNamespace(text=texto, palabras=palabras)

    def _oir_idioma(
        self, pcm: Any, idioma: str | None, final: bool = False
    ) -> tuple[list[dict[str, Any]], str | None, bool, dict[str, Any]]:
        return self._oir(pcm, idioma).palabras, idioma, True, {}
