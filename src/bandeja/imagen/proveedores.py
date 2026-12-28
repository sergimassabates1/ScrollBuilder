"""Proveedores de imagen intercambiables: OpenRouter (el de por defecto), fal,
OpenAI y uno falso para tests.

Cada adaptador traduce una `Peticion` (prompt, referencias, n, calidad y tamaño) a la API de su
proveedor y devuelve los PNG. El HTTP va por un transporte inyectable (`enviar`): en producción,
`urllib` de la stdlib (sin dependencias nuevas); en los tests, uno falso que no sale a la red.

Fuentes (consultadas el 2026-11-24):
- OpenRouter, Image API: https://openrouter.ai/docs/api/api-reference/images/generate-an-image.md
  (`POST /api/v1/images`, el mismo para generar y editar: `input_references` con
  `{type: image_url, image_url: {url}}`, data URI admitido; salida `data[].b64_json` y el coste
  real en `usage.cost`). Ids y parámetros de cada modelo: https://openrouter.ai/api/v1/images/models
  (`openai/gpt-image-2.5-flare`, `openai/gpt-image-2.5-sunburst`, `google/gemini-nano-banana-2.1`,
  este último con `n` = 1). Probar la clave: https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key.md
- fal, texto a imagen y edición de GPT Image 2.5: https://fal.ai/models/openai/gpt-image-2.5/flare/text-to-image/llms.txt
  y https://fal.ai/models/openai/gpt-image-2.5/flare/edit/llms.txt (`image_size`, `quality`,
  `num_images`, `image_urls`, `sync_mode`; salida `images[].url`).
- fal, Nano Banana 2.1: https://fal.ai/models/google/nano-banana-2.1/llms.txt y
  https://fal.ai/models/google/nano-banana-2.1/edit/llms.txt (`aspect_ratio`, `resolution`).
- fal, precios (sirve para probar la clave sin generar): https://fal.ai/docs/platform-apis/v1/models/pricing
- OpenAI Images API: https://developers.openai.com/api/docs/guides/image-generation
  (`/v1/images/generations` en JSON, `/v1/images/edits` en multipart con `image[]`; salida
  `data[].b64_json`; modelos `gpt-image-2.5-flare` y `gpt-image-2.5-sunburst`).

Las referencias van a fal como data URI (base64). fal dice que «algunos modelos» los aceptan y que
la URL de su CDN vale siempre (https://fal.ai/docs/documentation/model-apis/fal-cdn): sin clave
real no se ha podido comprobar con estos dos modelos. Si fallara, el siguiente paso es subirlas
antes a su CDN.

Los costes son estimaciones por arriba (el tope mensual se juzga con ellas, antes de llamar): fal
y OpenAI cobran por tokens y no publican un precio fijo por imagen para estos modelos.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import math
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Any, Literal, Protocol

from bandeja import i18n

log = logging.getLogger(__name__)

PNG_MAGIA = b"\x89PNG\r\n\x1a\n"
TIMEOUT_S = 300.0  # una imagen en calidad alta puede tardar más de un minuto
RESPUESTA_MAX = 200 * 1024 * 1024  # 4 PNG grandes en base64 caben de sobra
ERROR_MAX = 300
CALIDADES = ("media", "alta")
Calidad = Literal["media", "alta"]
# Tipos de las referencias (lo que aceptan los dos proveedores como imagen de entrada).
TIPOS_REFERENCIA = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}
MEGAPIXEL = 1024 * 1024


class ErrorProveedor(RuntimeError):
    """El proveedor no generó: clave mala, red caída, contenido rechazado… El texto es legible y
    nunca lleva la clave.

    `cobrado`: el fallo pudo llegar después de generar (y cobrar): un timeout, una respuesta rota
    o la 2.ª tanda de Nano Banana. `coste_usd`: lo ya cobrado, si se sabe; si no, el generador
    anota la estimación. Un 4xx o una conexión rechazada no cobran. `estado`: el código HTTP, si
    el proveedor llegó a responder."""

    def __init__(
        self,
        mensaje: str,
        *,
        cobrado: bool = False,
        coste_usd: float | None = None,
        estado: int | None = None,
    ) -> None:
        super().__init__(mensaje)
        self.cobrado = cobrado
        self.coste_usd = coste_usd
        self.estado = estado


def _tras_cobrar(exc: ErrorProveedor, coste_usd: float | None = None) -> ErrorProveedor:
    return ErrorProveedor(str(exc), cobrado=True, coste_usd=coste_usd)


@dataclass(frozen=True)
class Peticion:
    prompt: str
    referencias: tuple[Path, ...] = ()
    n: int = 1
    calidad: Calidad = "media"
    ancho: int = 1024
    alto: int = 1024


@dataclass(frozen=True)
class Solicitud:
    metodo: str
    url: str
    cabeceras: dict[str, str] = field(default_factory=dict)
    cuerpo: bytes | None = None
    timeout: float = TIMEOUT_S


@dataclass(frozen=True)
class Respuesta:
    estado: int
    cuerpo: bytes


Enviar = Callable[[Solicitud], Respuesta]
# Lo que «Probar» sabe del crédito de la clave, en dólares: `limiteUsd` es None si la
# clave no tiene límite; `restanteUsd`, lo que le queda de él.
Credito = dict[str, float | None]


class Proveedor(Protocol):
    nombre: str
    modelo: str
    # El coste real de la última llamada, si el proveedor lo da (OpenRouter); si no, None.
    ultimo_coste_usd: float | None

    def estimar_usd(self, pet: Peticion) -> float: ...

    def modelo_para(self, pet: Peticion) -> str: ...

    def generar(self, pet: Peticion) -> list[bytes]: ...

    # Valida la clave sin gastar. Si el proveedor lo da (OpenRouter), el crédito de la clave.
    def probar(self) -> Credito | None: ...


@dataclass(frozen=True)
class Modelo:
    nombre: str  # el que ve el usuario en Integraciones
    familia: Literal["gpt", "banana", "flux", "muse"]
    usd: dict[str, float]  # por imagen de ~1 MP, según la calidad
    usd_referencia: float  # por imagen de entrada (tokens de imagen de entrada)
    # Un perfil en vez de un modelo: la calidad elige el modelo real (borrador o final).
    por_calidad: dict[str, str] | None = None
    # Otro modelo del mismo proveedor al que se cae, una vez, si este falla sin cobrar.
    respaldo: str | None = None


# Proveedor → modelo → ficha. El primero de cada proveedor es el modelo por defecto.
MODELOS: dict[str, dict[str, Modelo]] = {
    "openrouter": {
        # El de por defecto: precio fijo (0,01 USD, sin escalar por megapíxeles ni calidad) y rápido
        # (6-14 s). Si falla sin cobrar, cae a GPT 2.5.
        "meta/muse-image-2": Modelo(
            "Muse Image 2 (Meta, precio fijo)",
            "muse",
            {"media": 0.01, "alta": 0.01},
            0.0,
            respaldo="openai/gpt-image-2.5",
        ),
        # Precios por imagen: borrador Flare en quality low ~0,005 USD y final Sunburst ~0,042
        # (a 1536x1024; la estimación de abajo va por arriba para el tope). Flare en quality medium:
        # 0,0105-0,015 sin referencias y ~0,031 con ellas.
        "openai/gpt-image-2.5": Modelo(
            "GPT Image 2.5 (borrador Flare, final Sunburst)",
            "gpt",
            {"media": 0.007, "alta": 0.053},
            0.018,
            {"media": "openai/gpt-image-2.5-flare", "alta": "openai/gpt-image-2.5-sunburst"},
            # Respaldo de calidad y precio: 0,0075 USD frente a 0,006.
            respaldo="black-forest-labs/flux-3-1-image",
        ),
        # Alternativa en Integraciones: su borrador cuesta 4 veces el del 2.5 (0,020 USD, 1,5 MP).
        "openai/gpt-image-2.6": Modelo(
            "GPT Image 2.6 (borrador Flare, final Sunburst)",
            "gpt",
            {"media": 0.016, "alta": 0.032},  # reales a 1,5 MP: 0,020 y 0,042 (+15 %)
            0.013,
            {"media": "openai/gpt-image-2.6-flare", "alta": "openai/gpt-image-2.6-sunburst"},
        ),
        # Alternativa para personajes y figuras (~0,034 USD por imagen).
        "google/gemini-nano-banana-2.1": Modelo(
            "Nano Banana 2.1 (personajes y figuras)",
            "banana",
            {"media": 0.034, "alta": 0.06},
            0.003,
        ),
        # Precio fijo por imagen (BFL vía OpenRouter, 1K): low 0,0075 y high 0,015 USD; las
        # referencias de entrada van incluidas. Es el respaldo del GPT de arriba.
        "black-forest-labs/flux-3-1-image": Modelo(
            "FLUX 3.1 Image (respaldo)", "flux", {"media": 0.0075, "alta": 0.015}, 0.0
        ),
    },
    "fal": {
        # fal da 0,0142 USD (low) y 0,0610 USD (high) por una edición de 1024² con una referencia.
        "openai/gpt-image-2.5/flare": Modelo(
            "GPT Image 2.5 Flare", "gpt", {"media": 0.04, "alta": 0.07}, 0.012
        ),
        "openai/gpt-image-2.5/sunburst": Modelo(
            "GPT Image 2.5 Sunburst", "gpt", {"media": 0.06, "alta": 0.11}, 0.012
        ),
        # 35,294 USD por millón de tokens de imagen de salida, más el razonamiento.
        "google/nano-banana-2.1": Modelo(
            "Nano Banana 2.1", "banana", {"media": 0.07, "alta": 0.12}, 0.003
        ),
    },
    "openai": {
        # 30 USD por millón de tokens de imagen de salida (guía de OpenAI).
        "gpt-image-2.5-flare": Modelo(
            "GPT Image 2.5 Flare", "gpt", {"media": 0.04, "alta": 0.07}, 0.012
        ),
        "gpt-image-2.5-sunburst": Modelo(
            "GPT Image 2.5 Sunburst", "gpt", {"media": 0.06, "alta": 0.11}, 0.012
        ),
    },
}
NOMBRES = {"openrouter": "OpenRouter", "fal": "fal.ai", "openai": "OpenAI"}


def modelo_por_defecto(proveedor: str) -> str:
    return next(iter(MODELOS[proveedor]))


# --- HTTP --------------------------------------------------------------------------------------


# Las cabeceras que llevan la clave (o una sesión): nunca salen del origen de la petición.
_CABECERAS_CLAVE = frozenset(
    {"authorization", "proxy-authorization", "x-api-key", "api-key", "x-key", "cookie"}
)


def _origen(url: str) -> tuple[str, str | None, int | None]:
    p = urllib.parse.urlsplit(url)
    esquema = p.scheme.lower()
    return esquema, p.hostname, p.port or {"http": 80, "https": 443}.get(esquema)


class _RedireccionSinClave(urllib.request.HTTPRedirectHandler):
    """`urllib` reenvía `Authorization` al seguir una redirección, también a otro dominio. Hoy
    los dominios son fijos y de confianza; aun así, fuera del origen de la petición se quita."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        nueva = super().redirect_request(req, fp, code, msg, headers, newurl)
        if nueva is not None and _origen(newurl) != _origen(req.full_url):
            for k in [k for k in nueva.headers if k.lower() in _CABECERAS_CLAVE]:
                del nueva.headers[k]
        return nueva


_ABRIR = urllib.request.build_opener(_RedireccionSinClave).open


def enviar_urllib(s: Solicitud) -> Respuesta:
    """El transporte de verdad. Un 4xx/5xx es una respuesta (el adaptador lee su mensaje); la red
    caída es un `ErrorProveedor`. Una redirección a otro origen va sin la clave."""
    req = urllib.request.Request(s.url, data=s.cuerpo, headers=s.cabeceras, method=s.metodo)
    try:
        with _ABRIR(req, timeout=s.timeout) as r:
            return Respuesta(r.status, r.read(RESPUESTA_MAX + 1)[:RESPUESTA_MAX])
    except urllib.error.HTTPError as e:
        return Respuesta(e.code, e.read(64 * 1024))
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        motivo = getattr(e, "reason", None) or e
        # Un timeout pudo llegar con la imagen ya generada (y cobrada); una conexión rechazada, no.
        cobrado = isinstance(e, TimeoutError) or isinstance(motivo, TimeoutError)
        sin_red = i18n.t("sin conexión con {0} ({1})").format(s.url.split("/")[2], motivo)
        raise ErrorProveedor(sin_red, cobrado=cobrado) from None


def _sin_clave(texto: str, clave: str) -> str:
    texto = texto.replace(clave, "…") if clave else texto
    return texto[:ERROR_MAX]


def _mensaje(cuerpo: bytes) -> str:
    """El motivo que da la API: `error.message` (OpenAI), `detail` (fal) o el texto tal cual."""
    try:
        datos = json.loads(cuerpo)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return cuerpo[:ERROR_MAX].decode("utf-8", "replace").strip()
    if isinstance(datos, dict):
        err = datos.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if isinstance(err, str):
            return err
        det = datos.get("detail")
        if isinstance(det, str):
            return det
        if isinstance(det, list) and det and isinstance(det[0], dict):
            return str(det[0].get("msg") or det[0])
    return json.dumps(datos, ensure_ascii=False)[:ERROR_MAX]


def _png(datos: bytes, quien: str) -> bytes:
    if not datos.startswith(PNG_MAGIA):
        raise ErrorProveedor(i18n.t("{0} devolvió algo que no es un PNG").format(quien))
    return datos


def _referencia(ruta: Path) -> tuple[str, bytes]:
    tipo = TIPOS_REFERENCIA.get(ruta.suffix.lower().lstrip("."))
    if tipo is None:
        mal = i18n.t("la referencia no es una imagen png, jpg o webp: {0}")
        raise ValueError(mal.format(ruta.name))
    return tipo, ruta.read_bytes()


def _b64_pngs(datos: Any, quien: str) -> list[bytes]:
    """Los PNG de `data[].b64_json` (OpenAI y OpenRouter)."""
    lista = datos.get("data") if isinstance(datos, dict) else None
    if not isinstance(lista, list) or not lista:
        raise ErrorProveedor(i18n.t("{0} no devolvió ninguna imagen").format(quien))
    out = []
    for d in lista:
        b64 = d.get("b64_json") if isinstance(d, dict) else None
        if not isinstance(b64, str):
            raise ErrorProveedor(i18n.t("{0} devolvió una imagen sin b64_json").format(quien))
        try:
            out.append(_png(base64.b64decode(b64, validate=True), quien))
        except binascii.Error:
            roto = i18n.t("{0} devolvió un base64 roto")
            raise ErrorProveedor(roto.format(quien)) from None
    return out


class _Http:
    nombre = ""
    modelo = ""
    ultimo_coste_usd: float | None = None
    ultimo_modelo: str | None = None  # el que generó la última llamada, si no fue el pedido

    def __init__(self, clave: str, modelo: str | None, enviar: Enviar | None) -> None:
        if not clave or not clave.strip():
            raise ValueError(i18n.t("falta la clave de {0}").format(NOMBRES[self.nombre]))
        modelo = modelo or modelo_por_defecto(self.nombre)
        if modelo not in MODELOS[self.nombre]:
            desconocido = i18n.t("modelo desconocido para {0}: {1}")
            raise ValueError(desconocido.format(self.nombre, modelo))
        self.clave = clave.strip()
        self.modelo = modelo
        self.ficha = MODELOS[self.nombre][modelo]
        self._enviar = enviar or enviar_urllib

    def estimar_usd(self, pet: Peticion) -> float:
        escala = max(1.0, pet.ancho * pet.alto / MEGAPIXEL) if self.ficha.familia == "gpt" else 1.0
        por_imagen = self.ficha.usd[pet.calidad] * escala
        return round(pet.n * por_imagen + len(pet.referencias) * self.ficha.usd_referencia, 4)

    def modelo_para(self, pet: Peticion) -> str:
        """El modelo que de verdad se llama: con un perfil, el de la calidad pedida."""
        return self.ficha.por_calidad[pet.calidad] if self.ficha.por_calidad else self.modelo

    def generar(self, pet: Peticion) -> list[bytes]:
        raise NotImplementedError

    def probar(self) -> Credito | None:
        raise NotImplementedError

    def _llamar(self, s: Solicitud) -> Any:
        r = self._enviar(s)
        if r.estado >= 400:
            motivo = i18n.t("{0} respondió {1}: {2}").format(
                self.nombre, r.estado, _mensaje(r.cuerpo)
            )
            raise ErrorProveedor(
                _sin_clave(motivo, self.clave),
                estado=r.estado,
            )
        try:
            return json.loads(r.cuerpo)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raro = i18n.t("{0} devolvió una respuesta que no es JSON").format(self.nombre)
            raise ErrorProveedor(raro, cobrado=True) from None


# --- fal ---------------------------------------------------------------------------------------

_PROPORCIONES = ("21:9", "16:9", "3:2", "4:3", "5:4", "1:1", "4:5", "3:4", "2:3", "9:16")


def _proporcion(ancho: int, alto: int) -> str:
    """La proporción de Nano Banana más cercana al tamaño pedido."""

    def valor(p: str) -> float:
        a, b = p.split(":")
        return int(a) / int(b)

    return min(_PROPORCIONES, key=lambda p: abs(valor(p) - ancho / alto))


class Fal(_Http):
    nombre = "fal"
    BASE = "https://fal.run"

    def _cuerpo(self, pet: Peticion) -> dict[str, Any]:
        cuerpo: dict[str, Any] = {
            "prompt": pet.prompt,
            "num_images": pet.n,
            "output_format": "png",
            "sync_mode": True,  # la imagen vuelve en la respuesta (data URI), sin otra descarga
        }
        if self.ficha.familia == "gpt":
            cuerpo["image_size"] = {"width": pet.ancho, "height": pet.alto}
            cuerpo["quality"] = "high" if pet.calidad == "alta" else "medium"
        else:
            cuerpo["aspect_ratio"] = _proporcion(pet.ancho, pet.alto)
            cuerpo["resolution"] = "2K" if pet.calidad == "alta" else "1K"
        if pet.referencias:
            uris = []
            for ruta in pet.referencias:
                tipo, datos = _referencia(ruta)
                uris.append(f"data:{tipo};base64,{base64.b64encode(datos).decode()}")
            cuerpo["image_urls"] = uris
        return cuerpo

    def _url(self, pet: Peticion) -> str:
        if self.ficha.familia == "gpt":
            return f"{self.BASE}/{self.modelo}/{'edit' if pet.referencias else 'text-to-image'}"
        return f"{self.BASE}/{self.modelo}{'/edit' if pet.referencias else ''}"

    def generar(self, pet: Peticion) -> list[bytes]:
        datos = self._llamar(
            Solicitud(
                "POST",
                self._url(pet),
                {"Authorization": f"Key {self.clave}", "Content-Type": "application/json"},
                json.dumps(self._cuerpo(pet)).encode(),
            )
        )
        try:  # ya respondió 200: lo que falle desde aquí pudo cobrarse
            imagenes = datos.get("images") if isinstance(datos, dict) else None
            if not isinstance(imagenes, list) or not imagenes:
                raise ErrorProveedor(i18n.t("fal no devolvió ninguna imagen"))
            return [self._bajar(i.get("url") if isinstance(i, dict) else None) for i in imagenes]
        except ErrorProveedor as exc:
            raise _tras_cobrar(exc) from None

    def _bajar(self, url: Any) -> bytes:
        if not isinstance(url, str):
            raise ErrorProveedor(i18n.t("fal devolvió una imagen sin url"))
        if url.startswith("data:"):
            try:
                return _png(base64.b64decode(url.split(",", 1)[1], validate=True), "fal")
            except (IndexError, binascii.Error):
                raise ErrorProveedor(i18n.t("fal devolvió un data URI roto")) from None
        if not url.startswith("https://"):
            raise ErrorProveedor(i18n.t("fal devolvió una url que no es https"))
        r = self._enviar(Solicitud("GET", url))  # su CDN: sin la clave, que es solo para fal.run
        if r.estado >= 400:
            mal = i18n.t("no se pudo descargar la imagen de fal ({0})")
            raise ErrorProveedor(mal.format(r.estado))
        return _png(r.cuerpo, "fal")

    def probar(self) -> Credito | None:
        """Pide el precio del modelo: valida la clave sin generar ni gastar."""
        endpoint = f"{self.modelo}/text-to-image" if self.ficha.familia == "gpt" else self.modelo
        self._llamar(
            Solicitud(
                "GET",
                f"https://api.fal.ai/v1/models/pricing?endpoint_id={endpoint}",
                {"Authorization": f"Key {self.clave}"},
                timeout=20,
            )
        )
        return None


# --- OpenAI ------------------------------------------------------------------------------------


def _multipart(campos: Sequence[tuple[str, str]], ficheros: Sequence[Path]) -> tuple[str, bytes]:
    frontera = f"sb-{uuid.uuid4().hex}"
    partes: list[bytes] = []
    for nombre, valor in campos:
        cabecera = f'--{frontera}\r\nContent-Disposition: form-data; name="{nombre}"'
        partes.append(f"{cabecera}\r\n\r\n{valor}\r\n".encode())
    for ruta in ficheros:
        tipo, datos = _referencia(ruta)
        nombre_f = "".join(c for c in ruta.name if c.isprintable() and c not in '"\\') or "ref"
        partes.append(
            (
                f'--{frontera}\r\nContent-Disposition: form-data; name="image[]"; '
                f'filename="{nombre_f}"\r\nContent-Type: {tipo}\r\n\r\n'
            ).encode()
            + datos
            + b"\r\n"
        )
    partes.append(f"--{frontera}--\r\n".encode())
    return f"multipart/form-data; boundary={frontera}", b"".join(partes)


class OpenAI(_Http):
    nombre = "openai"
    BASE = "https://api.openai.com/v1"

    def generar(self, pet: Peticion) -> list[bytes]:
        campos = {
            "model": self.modelo,
            "prompt": pet.prompt,
            "n": pet.n,
            "size": f"{pet.ancho}x{pet.alto}",
            "quality": "high" if pet.calidad == "alta" else "medium",
            "output_format": "png",
        }
        auth = {"Authorization": f"Bearer {self.clave}"}
        if pet.referencias:
            tipo, cuerpo = _multipart([(k, str(v)) for k, v in campos.items()], pet.referencias)
            s = Solicitud(
                "POST", f"{self.BASE}/images/edits", {**auth, "Content-Type": tipo}, cuerpo
            )
        else:
            s = Solicitud(
                "POST",
                f"{self.BASE}/images/generations",
                {**auth, "Content-Type": "application/json"},
                json.dumps(campos).encode(),
            )
        datos = self._llamar(s)
        try:  # ya respondió 200: lo que falle desde aquí pudo cobrarse
            return _b64_pngs(datos, "openai")
        except ErrorProveedor as exc:
            raise _tras_cobrar(exc) from None

    def probar(self) -> Credito | None:
        """Lee la ficha del modelo: valida la clave (y que tiene acceso al modelo) sin gastar."""
        self._llamar(
            Solicitud(
                "GET",
                f"{self.BASE}/models/{self.modelo}",
                {"Authorization": f"Bearer {self.clave}"},
                timeout=20,
            )
        )
        return None


# --- OpenRouter --------------------------------------------------------------------------------


class OpenRouter(_Http):
    nombre = "openrouter"
    URL = "https://openrouter.ai/api/v1/images"

    def _cuerpo(self, pet: Peticion, n: int) -> dict[str, Any]:
        cuerpo: dict[str, Any] = {"model": self.modelo_para(pet), "prompt": pet.prompt, "n": n}
        if self.ficha.familia == "gpt":
            # Borrador en low: la mitad de coste que medium.
            cuerpo["quality"] = "high" if pet.calidad == "alta" else "low"
            cuerpo["size"] = f"{pet.ancho}x{pet.alto}"
        elif self.ficha.familia == "muse":
            # Sin calidad ni resolución: un precio fijo por imagen y solo la proporción.
            cuerpo["aspect_ratio"] = _proporcion(pet.ancho, pet.alto)
        elif self.ficha.familia == "flux":
            cuerpo["aspect_ratio"] = _proporcion(pet.ancho, pet.alto)
            cuerpo["resolution"] = "1K"
            cuerpo["quality"] = "high" if pet.calidad == "alta" else "low"
        else:
            cuerpo["aspect_ratio"] = _proporcion(pet.ancho, pet.alto)
            cuerpo["resolution"] = "2K" if pet.calidad == "alta" else "1K"
        cuerpo |= {"output_format": "png", "response_format": "b64_json"}
        if pet.referencias:
            refs = []
            for ruta in pet.referencias:
                tipo, datos = _referencia(ruta)
                url = f"data:{tipo};base64,{base64.b64encode(datos).decode()}"
                refs.append({"type": "image_url", "image_url": {"url": url}})
            cuerpo["input_references"] = refs
        return cuerpo

    # Solo cae al respaldo si el modelo no está disponible (sin conexión, 404, 408, 429 o 5xx).
    # Un 400 (prompt rechazado) o un 401/402/403 (clave, crédito) no se reintentan en otro modelo.
    @staticmethod
    def _cae_al_respaldo(exc: ErrorProveedor) -> bool:
        return not exc.cobrado and (
            exc.estado is None or exc.estado in (404, 408, 429) or exc.estado >= 500
        )

    def generar(self, pet: Peticion) -> list[bytes]:
        """El modelo pedido y, si falla sin cobrar, su respaldo una vez (`ficha.respaldo`).
        `ultimo_modelo` dice cuál generó de verdad, para el registro."""
        self.ultimo_modelo = None
        try:
            return self._generar(pet)
        except ErrorProveedor as exc:
            if self.ficha.respaldo is None or not self._cae_al_respaldo(exc):
                raise
            otro = OpenRouter(self.clave, self.ficha.respaldo, self._enviar)
            try:
                imagenes = otro.generar(pet)
            except ErrorProveedor as exc2:
                if exc2.cobrado:  # el respaldo pudo cobrar: eso se anota, no el primer error
                    raise
                raise exc from None
            log.warning(
                i18n.t("openrouter: %s falló (%s); respaldo %s"), self.modelo, exc, otro.modelo
            )
            self.ultimo_coste_usd = otro.ultimo_coste_usd
            # La cadena de respaldos: el que generó de verdad, y con perfil, su modelo real.
            self.ultimo_modelo = otro.ultimo_modelo or otro.modelo_para(pet)
            return imagenes

    def _generar(self, pet: Peticion) -> list[bytes]:
        self.ultimo_coste_usd = None
        # Nano Banana y Flux solo admiten n = 1: una llamada por imagen.
        tandas = [pet.n] if self.ficha.familia in ("gpt", "muse") else [1] * pet.n
        out: list[bytes] = []
        costes: list[float | None] = []  # uno por tanda que respondió 200 (None: no lo dio)
        cabeceras = {"Authorization": f"Bearer {self.clave}", "Content-Type": "application/json"}
        try:
            for n in tandas:
                cuerpo = json.dumps(self._cuerpo(pet, n)).encode()
                datos = self._llamar(Solicitud("POST", self.URL, cabeceras, cuerpo))
                uso = datos.get("usage") if isinstance(datos, dict) else None
                coste = uso.get("cost") if isinstance(uso, dict) else None
                ok = isinstance(coste, (int, float)) and not isinstance(coste, bool) and coste >= 0
                costes.append(float(coste) if ok else None)  # type: ignore[arg-type]
                out += _b64_pngs(datos, "openrouter")
        except ErrorProveedor as exc:
            if not exc.cobrado and not costes:  # un 4xx en la primera tanda: no cobró nada
                raise
            # Lo cobrado se sabe si cada tanda con 200 dio su coste y el fallo no pudo cobrar.
            conocido = None if exc.cobrado or None in costes else sum(c or 0.0 for c in costes)
            raise _tras_cobrar(exc, conocido) from None
        if costes and all(c is not None for c in costes):
            self.ultimo_coste_usd = round(sum(c for c in costes if c is not None), 6)
        return out

    def probar(self) -> Credito | None:
        """Lee la ficha de la clave (`GET /api/v1/key`): valida sin generar y da su crédito
        (`data.limit`, `data.limit_remaining` y `data.usage`, en dólares)."""
        datos = self._llamar(
            Solicitud(
                "GET",
                "https://openrouter.ai/api/v1/key",
                {"Authorization": f"Bearer {self.clave}"},
                timeout=20,
            )
        )
        ficha = datos.get("data") if isinstance(datos, dict) else None
        if not isinstance(ficha, dict):
            return None

        def usd(campo: str) -> float | None:
            v = ficha.get(campo)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                return None
            return round(float(v), 4)

        return {
            "limiteUsd": usd("limit"),
            "restanteUsd": usd("limit_remaining"),
            "usadoUsd": usd("usage"),
        }


# --- el falso ----------------------------------------------------------------------------------


def png_bandas(ancho: int, alto: int, colores: Sequence[tuple[int, int, int]]) -> bytes:
    """Un PNG de bandas horizontales (estratos), con la stdlib: para tests y capturas."""
    filas = []
    for y in range(alto):
        r, g, b = colores[min(len(colores) - 1, y * len(colores) // alto)]
        filas.append(b"\x00" + bytes((r, g, b)) * ancho)

    def trozo(tipo: bytes, datos: bytes) -> bytes:
        return (
            struct.pack(">I", len(datos))
            + tipo
            + datos
            + struct.pack(">I", zlib.crc32(tipo + datos))
        )

    cabecera = struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0)
    return (
        PNG_MAGIA
        + trozo(b"IHDR", cabecera)
        + trozo(b"IDAT", zlib.compress(b"".join(filas), 6))
        + trozo(b"IEND", b"")
    )


class Falso:
    """No sale a la red ni cuesta: bandas de color que salen del prompt (distintas por imagen)."""

    nombre = "falso"
    modelo = "bandas"
    ultimo_coste_usd: float | None = None

    def __init__(self, retardo_s: float = 0.0) -> None:
        # Un retardo por llamada, para medir el paralelo de una tanda sin salir a la red.
        self.retardo_s = retardo_s

    def modelo_para(self, pet: Peticion) -> str:
        return self.modelo

    def estimar_usd(self, pet: Peticion) -> float:
        return 0.0

    def generar(self, pet: Peticion) -> list[bytes]:
        if getattr(self, "retardo_s", 0.0) > 0:  # las subclases de los tests no llaman al init
            time.sleep(self.retardo_s)
        out = []
        for i in range(pet.n):
            semilla = sha256(f"{pet.prompt}|{len(pet.referencias)}|{i}".encode()).digest()
            colores = [tuple(semilla[k : k + 3]) for k in range(0, 15, 3)]
            out.append(png_bandas(pet.ancho, pet.alto, colores))  # type: ignore[arg-type]
        return out

    def probar(self) -> Credito | None:
        return None


ADAPTADORES: dict[str, type[_Http]] = {"openrouter": OpenRouter, "fal": Fal, "openai": OpenAI}


def crear(
    nombre: str, clave: str, modelo: str | None, *, enviar: Enviar | None = None
) -> Proveedor:
    """El adaptador de `nombre` con su clave; KeyError si no existe, ValueError si falta la clave
    o el modelo no es suyo."""
    if nombre not in ADAPTADORES:
        raise KeyError(i18n.t("proveedor de imagen desconocido: {0}").format(nombre))
    return ADAPTADORES[nombre](clave, modelo, enviar)
