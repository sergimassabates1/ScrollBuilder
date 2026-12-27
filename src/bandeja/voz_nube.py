"""Transcripción en la nube con un servicio compatible con OpenAI (`/audio/transcriptions`).

Groq, OpenRouter, OpenAI o «otro» con su URL base: todos hablan lo mismo (multipart con `file` y
`model`, respuesta `{"text": …}`). Con la biblioteca estándar (`urllib`): la nube no obliga a
instalar nada. No hay texto en vivo (cada pasada costaría dinero y subiría el audio entero otra
vez): la web graba, y al parar se transcribe una vez.
"""

from __future__ import annotations

import io
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from typing import Any

from bandeja import i18n, voz_vocabulario
from bandeja.voz import MUESTREO, decodificar

log = logging.getLogger("bandeja.voz")

TIMEOUT_S = 90  # Cloudflare corta a los 100 s sin respuesta
RESPUESTA_MAX = 1024 * 1024

# Cabecera del contenedor → extensión que el servicio usa para saber qué es.
_FIRMAS: tuple[tuple[bytes, int, str], ...] = (
    (b"\x1aE\xdf\xa3", 0, "webm"),
    (b"OggS", 0, "ogg"),
    (b"RIFF", 0, "wav"),
    (b"fLaC", 0, "flac"),
    (b"ftyp", 4, "m4a"),
    (b"ID3", 0, "mp3"),
)


def extension_de(audio: bytes) -> str:
    for firma, pos, ext in _FIRMAS:
        if audio[pos : pos + len(firma)] == firma:
            return ext
    return "webm"


def valida_url_base(url: str) -> str:
    """https (o http solo hacia este equipo), sin credenciales ni parámetros, sin barra final."""
    p = urllib.parse.urlsplit(url.strip())
    local = p.hostname in ("localhost", "127.0.0.1", "::1")
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError(i18n.t("la URL base debe empezar por https://"))
    if p.scheme == "http" and not local:
        raise ValueError(i18n.t("la URL base debe ser https (http solo hacia este equipo)"))
    if p.username or p.password or p.query or p.fragment:
        raise ValueError(i18n.t("la URL base no puede llevar usuario, parámetros ni #"))
    return url.strip().rstrip("/")


def _wav(pcm: Any) -> bytes:
    import numpy as np

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(MUESTREO)
        w.writeframes((np.clip(pcm, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def _multipart(campos: dict[str, str], nombre: str, audio: bytes) -> tuple[bytes, str]:
    corte = uuid.uuid4().hex
    partes: list[bytes] = []
    for k, v in campos.items():
        partes.append(
            f'--{corte}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        )
    partes.append(
        f'--{corte}\r\nContent-Disposition: form-data; name="file"; filename="{nombre}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n".encode()
    )
    partes.append(audio)
    partes.append(f"\r\n--{corte}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={corte}"


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    """Un servicio que redirige no recibe la clave en otro sitio: se trata como un fallo."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_ABRIR = urllib.request.build_opener(_SinRedireccion)


class TranscriptorNube:
    en_vivo = False

    def __init__(self, url_base: str, clave: str, modelo: str, *, nombre: str = "la nube") -> None:
        self.url_base = valida_url_base(url_base)
        self.clave = clave
        self.modelo = modelo
        self.nombre = nombre
        self.idioma: str | None = None  # el predeterminado de quien dicta; None = detectar
        self.vocabulario: list[dict[str, Any]] = []

    def poner_vocabulario(
        self,
        propios: list[dict[str, Any]],
        nombres: tuple[str, ...] = (),
        conversacion: tuple[str, ...] = (),
    ) -> None:
        """Solo se usa «sale como…», aquí: los términos no se mandan al servicio."""
        self.vocabulario = propios

    def preparar(self) -> None:  # nada que cargar
        return None

    def soltar(self) -> None:
        return None

    def _enviar(self, audio: bytes) -> str:
        campos = {"model": self.modelo, "response_format": "json"}
        if self.idioma:
            campos["language"] = self.idioma
        cuerpo, tipo = _multipart(
            campos,
            f"audio.{extension_de(audio)}",
            audio,
        )
        req = urllib.request.Request(
            f"{self.url_base}/audio/transcriptions",
            data=cuerpo,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.clave}",
                "Content-Type": tipo,
                "Accept": "application/json",
                "User-Agent": "bandeja",
            },
        )
        try:
            with _ABRIR.open(req, timeout=TIMEOUT_S) as r:
                datos = json.loads(r.read(RESPUESTA_MAX))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise RuntimeError(
                    i18n.t("{0} no acepta esta clave ({1}). Revisa que esté entera.").format(
                        i18n.t(self.nombre), exc.code
                    )
                ) from exc
            if exc.code == 429:
                raise RuntimeError(
                    i18n.t("{0} pide esperar un poco: inténtalo de nuevo.").format(
                        i18n.t(self.nombre)
                    )
                ) from exc
            if exc.code in (400, 404, 422):
                raise RuntimeError(
                    i18n.t(
                        "{0} no reconoce el modelo «{1}» o el audio (error {2}). Cámbialo "
                        "en Ajustes → Voz."
                    ).format(i18n.t(self.nombre), self.modelo, exc.code)
                ) from exc
            raise RuntimeError(
                i18n.t("{0} falló (error {1}).").format(i18n.t(self.nombre), exc.code)
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(
                i18n.t("No llego a {0}: ¿hay conexión?").format(i18n.t(self.nombre))
            ) from exc
        except ValueError as exc:
            raise RuntimeError(
                i18n.t("{0} contestó algo que no entiendo.").format(i18n.t(self.nombre))
            ) from exc
        texto = datos.get("text") if isinstance(datos, dict) else None
        if not isinstance(texto, str):
            raise RuntimeError(
                i18n.t("{0} contestó algo que no entiendo.").format(i18n.t(self.nombre))
            )
        return texto.strip()

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        segundos = 0.0
        if desde > 0:  # solo ocurre si el texto en vivo falló a medias: se corta por el PC
            pcm = decodificar(audio)
            pcm = pcm[int(min(desde, len(pcm) / MUESTREO) * MUESTREO) :]
            segundos = len(pcm) / MUESTREO
            if segundos < 0.3:
                return {
                    "texto": "",
                    "idioma": None,
                    "segundos": round(segundos, 1),
                    "modelo": self.modelo,
                }
            audio = _wav(pcm)
        texto = self._enviar(audio)
        log.info(i18n.t("dictado en %s (%s)"), self.nombre, self.modelo)
        return {
            "texto": voz_vocabulario.corregir(texto, self.vocabulario),
            "idioma": self.idioma,
            "segundos": round(segundos, 1),
            "modelo": self.modelo,
        }

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        raise RuntimeError(i18n.t("Este proveedor no da texto en vivo."))
