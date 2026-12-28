"""Publicar en redes sociales (X y LinkedIn) con la cuenta de la persona.

- **La app es suya.** Cada red pide una app de desarrollador: su identificador y su secreto se
  guardan aquí, y las cuentas se conectan con OAuth 2.0 (con PKCE en X). Nada pasa por terceros.
- **Todo en la carpeta de secretos** de Integraciones, que las sesiones tienen denegada:
  `redes-cuentas.json` (0600, apps y tokens) y `redes-envios.json` (qué se ha publicado).
- **Un plugin solo propone.** Ve el nombre de las cuentas y sus publicaciones, nunca las claves. El
  envío lo confirma la persona en la Bandeja, con sesión, CSRF y la `huella` de lo que vio.
- **Una sola vez.** Cada envío se apunta antes de salir. Si la red no contesta justo al publicar no
  se sabe si salió: queda en `incierto` y nunca se repite solo.

Fuentes (23-12-2026): docs.x.com (authorization-code, media-upload-chunked, create-post, pricing) y
learn.microsoft.com/linkedin (authorization-code-flow, posts-api, videos-api, images-api,
little-text-format, organization-access-control-by-role).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlencode, urlsplit

from bandeja import i18n

if TYPE_CHECKING:
    from bandeja.extensiones import Nucleo

log = logging.getLogger("bandeja.redes")

VUELTA = "/api/redes/vuelta"  # a donde vuelve la red al conectar una cuenta
ESTADO_S = 600.0
ESTADOS_MAX = 50
TEXTO_MAX = 25_000
IMAGEN_MAX = 5 * 1024 * 1024
TROZO = 4 * 1024 * 1024
ESPERA_MEDIO_S = 600.0  # lo que se espera a que la red procese un vídeo
ENVIOS_MAX = 2000
CIFRAS_S = 600.0  # una lectura se reutiliza: cada una puede costar dinero
CIFRAS_MAX = 100  # las publicaciones que X devuelve en una página
AVISO_CADUCA_S = 7 * 86400
LINKEDIN_VERSION = "202611"
# Precio de X por publicación (docs.x.com/x-api/getting-started/pricing, 23-12-2026).
X_USD, X_USD_ENLACE = 0.015, 0.20
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
# Con topes (63 por etiqueta, como en DNS): sin ellos, un texto hostil tarda segundos.
_ENLACE = re.compile(
    r"https?://\S+|(?<![\w@.])(?:[^\W_](?:[\w-]{0,61}[^\W_])?\.){1,30}[^\W\d_]{2,63}(?:/\S*)?(?![\w@])",
    re.IGNORECASE,
)


class ErrorRed(Exception):
    """Algo que la persona puede leer. Nunca lleva claves ni tokens."""

    def __init__(self, status: int, error: str, detalle: str, **extra: Any) -> None:
        super().__init__(detalle)
        self.status, self.error, self.detalle, self.extra = status, error, detalle, extra

    def cuerpo(self) -> dict[str, Any]:
        return {"error": self.error, "detalle": self.detalle, **self.extra}


class Incierto(Exception):
    """La red no contestó, o falló ella, al publicar: no se sabe si salió."""


# --- la red -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Respuesta:
    status: int
    cabeceras: Mapping[str, str]  # en minúsculas
    cuerpo: bytes = b""

    def json(self) -> dict[str, Any]:
        try:
            d = json.loads(self.cuerpo or b"{}")
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}


# (método, url, cabeceras, cuerpo) → Respuesta. Sin conexión: `OSError`.
Pedir = Callable[[str, str, Mapping[str, str], bytes | None], Respuesta]


class _SinSaltos(urllib.request.HTTPRedirectHandler):
    """Una redirección se llevaría el token a otro sitio."""

    def redirect_request(self, *a: Any, **k: Any) -> None:
        return None


_ABRE = urllib.request.build_opener(_SinSaltos)


def pedir_http(
    metodo: str, url: str, cabeceras: Mapping[str, str], cuerpo: bytes | None
) -> Respuesta:
    req = urllib.request.Request(
        url, data=cuerpo, method=metodo, headers={"User-Agent": "scroll-builder", **cabeceras}
    )
    try:
        with _ABRE.open(req, timeout=60) as r:
            return Respuesta(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
    except urllib.error.HTTPError as e:
        with e:
            return Respuesta(e.code, {k.lower(): v for k, v in e.headers.items()}, e.read(100_000))
    except http.client.HTTPException as e:  # una respuesta que no es HTTP: como un corte
        raise ConnectionError(type(e).__name__) from e


def _motivo(r: Respuesta) -> str:
    """Lo que dice la red de por qué no, en una línea corta."""
    d = r.json()
    errores = d.get("errors")
    primero = errores[0] if isinstance(errores, list) and errores else {}
    if not isinstance(primero, dict):
        primero = {}
    for v in (
        d.get("detail"),
        d.get("error_description"),
        d.get("message"),
        primero.get("detail"),
        primero.get("message"),
        d.get("title"),
    ):
        if isinstance(v, str) and v.strip():
            return " ".join(v.split())[:200]
    return f"HTTP {r.status}"


def _bien(r: Respuesta, nombre: str) -> Respuesta:
    if 200 <= r.status < 300:
        return r
    motivo = _motivo(r)
    if r.status == 401:
        raise ErrorRed(
            409,
            "reconectar",
            i18n.t("{0} ya no acepta esta cuenta: conéctala otra vez.").format(nombre),
        )
    if r.status == 402 or b"creditsdepleted" in r.cuerpo[:2000].lower():
        raise ErrorRed(
            402,
            "sin_credito",
            i18n.t("Tu app de {0} no tiene crédito: añádelo en su consola.").format(nombre),
        )
    if r.status == 429:
        raise ErrorRed(
            429, "limite", i18n.t("{0} pide esperar: has llegado a su límite.").format(nombre)
        )
    raise ErrorRed(502, "red", i18n.t("{0} no lo acepta: {1}").format(nombre, motivo))


# --- cada red -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Medio:
    nombre: str
    tipo: str
    crudo: bytes = field(repr=False)

    @property
    def video(self) -> bool:
        return self.tipo.startswith("video/")


def _multipart(campos: Mapping[str, str], fichero: bytes) -> tuple[bytes, str]:
    marca = uuid.uuid4().hex
    partes = [
        f'--{marca}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, v in campos.items()
    ]
    partes.append(
        f'--{marca}\r\nContent-Disposition: form-data; name="media"; filename="media"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n".encode()
    )
    return b"".join([*partes, fichero, f"\r\n--{marca}--\r\n".encode()]), (
        f"multipart/form-data; boundary={marca}"
    )


@dataclass(frozen=True)
class Red:
    """Lo común de una red. `alta`: los pasos para crear su app, con su enlace."""

    id: str
    nombre: str
    logo: str
    color: str | None
    descripcion: str
    autorizar: str
    token: str
    permisos: tuple[str, ...]
    alta: tuple[tuple[str, str | None], ...]
    letras: int
    imagenes: tuple[str, ...]
    pkce: bool = False
    revocar: str = ""  # dónde se quita el permiso, si la Bandeja no puede anularlo

    def _api(
        self,
        pedir: Pedir,
        token: str,
        metodo: str,
        url: str,
        cuerpo: Any = None,
        cabeceras: Mapping[str, str] | None = None,
    ) -> Respuesta:
        crudo = cuerpo if isinstance(cuerpo, bytes) or cuerpo is None else _json(cuerpo)
        h = {"Authorization": f"Bearer {token}", **(cabeceras or {})}
        if crudo is not None:
            h.setdefault("Content-Type", "application/json")
        return pedir(metodo, url, h, crudo)

    def cuentas(self, pedir: Pedir, token: str) -> list[dict[str, str]]:
        raise NotImplementedError

    def subir(
        self, pedir: Pedir, token: str, cuenta: Mapping[str, Any], m: Medio, dormir: Any
    ) -> str:
        raise NotImplementedError

    def publicar(
        self, pedir: Pedir, token: str, cuenta: Mapping[str, Any], texto: str, medio: str
    ) -> str:
        """La dirección de lo publicado."""
        raise NotImplementedError

    def coste(self, texto: str) -> float:
        return 0.0

    def cuenta_letras(self, texto: str) -> int:
        return len(texto)


def _json(x: Any) -> bytes:
    return json.dumps(x, ensure_ascii=False).encode()


def _enviar(r: Callable[[], Respuesta], nombre: str) -> Respuesta:
    """El paso que publica. Un corte, o un fallo de la red, no dice si llegó a salir."""
    try:
        resp = r()
    except OSError as exc:
        raise Incierto from exc
    if resp.status >= 500 or resp.status == 408 or 300 <= resp.status < 400:
        raise Incierto
    return _bien(resp, nombre)


class RedX(Red):
    API = "https://api.x.com/2"

    def cuentas(self, pedir: Pedir, token: str) -> list[dict[str, str]]:
        d = _bien(self._api(pedir, token, "GET", f"{self.API}/users/me"), self.nombre).json()
        d = d.get("data") or {}
        return [
            {
                "id": str(d["id"]),
                "usuario": f"@{d.get('username') or ''}",
                "nombre": str(d.get("name") or ""),
            }
        ]

    def cifras(self, pedir: Pedir, token: str, usuario: str) -> dict[str, dict[str, int]]:
        """Las de las últimas publicaciones de la cuenta, por su id. Lo que X no dice, no sale."""
        pide = f"max_results={CIFRAS_MAX}&tweet.fields=public_metrics"
        url = f"{self.API}/users/{usuario}/tweets?{pide}"
        d = _bien(self._api(pedir, token, "GET", url), self.nombre).json()
        nombres = {
            "visitas": ("impression_count",),
            "reacciones": ("like_count",),
            "comentarios": ("reply_count",),
            "compartidos": ("retweet_count", "quote_count"),
        }
        salen: dict[str, dict[str, int]] = {}
        for t in d.get("data") or []:
            m = t.get("public_metrics") or {}
            if "repost_count" in m:  # la referencia de la ruta lo llama así; la guía, «retweet»
                m = {"retweet_count": m["repost_count"], **m}
            salen[str(t.get("id"))] = {
                k: sum(m[c] for c in claves)
                for k, claves in nombres.items()
                if all(type(m.get(c)) is int for c in claves)
            }
        return salen

    def coste(self, texto: str) -> float:
        return X_USD_ENLACE if _ENLACE.search(texto) else X_USD

    def cuenta_letras(self, texto: str) -> int:
        """Como cuenta X: un enlace son 23, y casi todo lo que no es latino (o un emoji), 2."""
        enlaces = _ENLACE.findall(texto)
        resto = _ENLACE.sub("", texto)
        return 23 * len(enlaces) + sum(
            1
            if (n := ord(c)) <= 4351 or 8192 <= n <= 8205 or 8208 <= n <= 8223 or 8242 <= n <= 8247
            else 0
            if n in (0xFE0F, 0x20E3) or 0x1F3FB <= n <= 0x1F3FF
            else 2
            for c in resto
        )

    def subir(
        self, pedir: Pedir, token: str, cuenta: Mapping[str, Any], m: Medio, dormir: Any
    ) -> str:
        base = f"{self.API}/media/upload"
        if not m.video:
            cuerpo, tipo = _multipart(
                {"media_category": "tweet_image", "media_type": m.tipo}, m.crudo
            )
            r = self._api(pedir, token, "POST", base, cuerpo, {"Content-Type": tipo})
            return str(_bien(r, self.nombre).json()["data"]["id"])
        inicio = {
            "media_type": m.tipo,
            "total_bytes": len(m.crudo),
            "media_category": "tweet_video",
        }
        r = _bien(self._api(pedir, token, "POST", f"{base}/initialize", inicio), self.nombre)
        id_ = str(r.json()["data"]["id"])
        if not re.fullmatch(r"[0-9]{1,30}", id_):
            raise ErrorRed(502, "red", i18n.t("{0} ha contestado algo raro.").format(self.nombre))
        for n, i in enumerate(range(0, len(m.crudo), TROZO)):
            cuerpo, tipo = _multipart({"segment_index": str(n)}, m.crudo[i : i + TROZO])
            r = self._api(
                pedir, token, "POST", f"{base}/{id_}/append", cuerpo, {"Content-Type": tipo}
            )
            _bien(r, self.nombre)
        r = _bien(self._api(pedir, token, "POST", f"{base}/{id_}/finalize"), self.nombre)
        hasta = time.monotonic() + ESPERA_MEDIO_S
        while info := (r.json().get("data") or {}).get("processing_info"):
            if info.get("state") == "succeeded":
                break
            if info.get("state") == "failed":
                raise ErrorRed(
                    422, "video", i18n.t("{0} no ha podido leer el vídeo.").format(self.nombre)
                )
            if time.monotonic() > hasta:
                raise _tarda(self.nombre)
            dormir(min(max(float(info.get("check_after_secs") or 2), 1), 15))
            consulta = urlencode({"command": "STATUS", "media_id": id_})
            r = _bien(self._api(pedir, token, "GET", f"{base}?{consulta}"), self.nombre)
        return id_

    def publicar(
        self, pedir: Pedir, token: str, cuenta: Mapping[str, Any], texto: str, medio: str
    ) -> str:
        cuerpo: dict[str, Any] = {"text": texto}
        if medio:
            cuerpo["media"] = {"media_ids": [medio]}
        r = _enviar(
            lambda: self._api(pedir, token, "POST", f"{self.API}/tweets", cuerpo), self.nombre
        )
        id_ = str((r.json().get("data") or {}).get("id") or "")
        if not re.fullmatch(r"[0-9]{1,30}", id_):
            raise Incierto
        usuario = re.sub(r"\W", "", str(cuenta["usuario"]))
        return f"https://x.com/{usuario or 'i'}/status/{id_}"


def _tarda(nombre: str) -> ErrorRed:
    return ErrorRed(
        504, "tarda", i18n.t("{0} tarda demasiado en preparar el vídeo.").format(nombre)
    )


# Los reservados del «little text format» de LinkedIn van con barra; una almohadilla que abre una
# palabra se deja: es un hashtag.
_RESERVADOS = re.compile(r"[\\|{}@\[\]()<>*_~]|#(?!\w)")


class RedLinkedIn(Red):
    API = "https://api.linkedin.com"

    def _li(
        self, pedir: Pedir, token: str, metodo: str, ruta: str, cuerpo: Any = None
    ) -> Respuesta:
        h = {"Linkedin-Version": LINKEDIN_VERSION, "X-Restli-Protocol-Version": "2.0.0"}
        return self._api(pedir, token, metodo, f"{self.API}{ruta}", cuerpo, h)

    @property
    def de_pagina(self) -> bool:
        return self.id == "linkedin-pagina"

    def cuentas(self, pedir: Pedir, token: str) -> list[dict[str, str]]:
        if not self.de_pagina:
            r = _bien(self._api(pedir, token, "GET", f"{self.API}/v2/userinfo"), self.nombre)
            d = r.json()
            nombre = str(d.get("name") or i18n.t("Tu perfil"))
            return [{"id": f"urn:li:person:{d['sub']}", "usuario": nombre, "nombre": nombre}]
        consulta = "q=roleAssignee&role=ADMINISTRATOR&state=APPROVED"
        r = _bien(self._li(pedir, token, "GET", f"/rest/organizationAcls?{consulta}"), self.nombre)
        out = []
        for x in (r.json().get("elements") or [])[:20]:
            urn = str(x.get("organization") or x.get("organizationTarget") or "")
            if not re.fullmatch(r"urn:li:organization:\d+", urn):
                continue
            o = self._li(pedir, token, "GET", f"/rest/organizations/{urn.rsplit(':', 1)[1]}")
            nombre = str(o.json().get("localizedName") or urn) if o.status == 200 else urn
            out.append({"id": urn, "usuario": nombre, "nombre": nombre})
        if not out:
            raise ErrorRed(
                422, "sin_pagina", i18n.t("Tu usuario de LinkedIn no administra ninguna página.")
            )
        return out

    def subir(
        self, pedir: Pedir, token: str, cuenta: Mapping[str, Any], m: Medio, dormir: Any
    ) -> str:
        que = "videos" if m.video else "images"
        inicio: dict[str, Any] = {"owner": cuenta["id"]}
        if m.video:
            inicio |= {
                "fileSizeBytes": len(m.crudo),
                "uploadCaptions": False,
                "uploadThumbnail": False,
            }
        r = self._li(
            pedir,
            token,
            "POST",
            f"/rest/{que}?action=initializeUpload",
            {"initializeUploadRequest": inicio},
        )
        v = _bien(r, self.nombre).json()["value"]
        if not m.video:
            self._poner(pedir, v["uploadUrl"], m.crudo, {"Authorization": f"Bearer {token}"})
            return str(v["image"])
        partes = []
        for p in v["uploadInstructions"]:
            trozo = m.crudo[int(p["firstByte"]) : int(p["lastByte"]) + 1]
            partes.append(self._poner(pedir, p["uploadUrl"], trozo, {}).cabeceras.get("etag", ""))
        fin = {
            "video": v["video"],
            "uploadToken": v.get("uploadToken") or "",
            "uploadedPartIds": partes,
        }
        r = self._li(
            pedir,
            token,
            "POST",
            "/rest/videos?action=finalizeUpload",
            {"finalizeUploadRequest": fin},
        )
        _bien(r, self.nombre)
        hasta = time.monotonic() + ESPERA_MEDIO_S
        while True:
            r = self._li(pedir, token, "GET", f"/rest/videos/{quote(v['video'], safe='')}")
            estado = r.json().get("status")
            # Sin permiso para mirarlo se publica igual: LinkedIn lo acaba de procesar después.
            if estado == "AVAILABLE" or r.status in (403, 404):
                return str(v["video"])
            if estado == "PROCESSING_FAILED":
                raise ErrorRed(
                    422, "video", i18n.t("{0} no ha podido leer el vídeo.").format(self.nombre)
                )
            _bien(r, self.nombre)
            if time.monotonic() > hasta:
                raise _tarda(self.nombre)
            dormir(4)

    def _poner(
        self, pedir: Pedir, url: str, crudo: bytes, cabeceras: Mapping[str, str]
    ) -> Respuesta:
        u = urlsplit(url)
        casa = u.hostname or ""
        if u.scheme != "https" or not (casa == "linkedin.com" or casa.endswith(".linkedin.com")):
            raise ErrorRed(502, "red", i18n.t("{0} ha contestado algo raro.").format(self.nombre))
        r = pedir("PUT", url, {"Content-Type": "application/octet-stream", **cabeceras}, crudo)
        return _bien(r, self.nombre)

    def publicar(
        self, pedir: Pedir, token: str, cuenta: Mapping[str, Any], texto: str, medio: str
    ) -> str:
        cuerpo: dict[str, Any] = {
            "author": cuenta["id"],
            "commentary": _RESERVADOS.sub(lambda x: "\\" + x[0], texto),
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if medio:
            cuerpo["content"] = {"media": {"id": medio}}
        r = _enviar(lambda: self._li(pedir, token, "POST", "/rest/posts", cuerpo), self.nombre)
        id_ = r.cabeceras.get("x-restli-id") or r.cabeceras.get("x-linkedin-id") or ""
        if not re.fullmatch(r"urn:li:\w+:\d+", id_):
            raise Incierto
        return f"https://www.linkedin.com/feed/update/{id_}/"


_LI = {
    "autorizar": "https://www.linkedin.com/oauth/v2/authorization",
    "token": "https://www.linkedin.com/oauth/v2/accessToken",
    "logo": "linkedin.svg",
    "color": "#0A66C2",
    "letras": 3000,
    # Aquí no se anula el permiso: se quita en su web (linkedin.com/help/linkedin/answer/1207).
    "revocar": "https://www.linkedin.com/psettings/permitted-services",
    "imagenes": ("image/png", "image/jpeg"),
}
REDES: dict[str, Red] = {
    r.id: r
    for r in (
        RedLinkedIn(
            id="linkedin",
            nombre="LinkedIn",
            descripcion="Publicar en tu perfil, cuando tú lo confirmas",
            permisos=("openid", "profile", "w_member_social"),
            alta=(
                (
                    "Crea una app en LinkedIn (gratis). Te pide una página de empresa y no se "
                    "puede cambiar después: si no tienes, créala ahí mismo.",
                    "https://www.linkedin.com/developers/apps/new",
                ),
                (
                    "En «Products», añade «Share on LinkedIn» y «Sign In with LinkedIn using "
                    "OpenID Connect». En «Auth», pon esta dirección de vuelta:",
                    None,
                ),
                ("Copia de «Auth» el Client ID y el Client Secret:", None),
            ),
            **_LI,  # type: ignore[arg-type]
        ),
        RedLinkedIn(
            id="linkedin-pagina",
            nombre="LinkedIn (página)",
            descripcion="Publicar en tu página de empresa, cuando tú lo confirmas",
            permisos=("w_organization_social", "rw_organization_admin"),
            alta=(
                (
                    "Crea otra app, solo para esto, y en «Products» solicita «Community Management "
                    "API». LinkedIn la revisa: pide una organización registrada y un correo de "
                    "empresa.",
                    "https://www.linkedin.com/developers/apps/new",
                ),
                ("Cuando la acepten, en «Auth» pon esta dirección de vuelta:", None),
                ("Copia de «Auth» el Client ID y el Client Secret:", None),
            ),
            **_LI,  # type: ignore[arg-type]
        ),
        RedX(
            id="x",
            nombre="X",
            logo="x.svg",
            color=None,
            descripcion="Publicar en tu cuenta, cuando tú lo confirmas",
            autorizar="https://x.com/i/oauth2/authorize",
            token="https://api.x.com/2/oauth2/token",
            permisos=("tweet.read", "tweet.write", "users.read", "media.write", "offline.access"),
            pkce=True,
            letras=280,
            imagenes=("image/png", "image/jpeg", "image/webp"),
            alta=(
                (
                    "Entra en la consola de X, acepta sus condiciones y crea una app. X cobra por "
                    "publicación: añade crédito ahí.",
                    "https://console.x.com",
                ),
                (
                    "En la app, activa OAuth 2.0 con permiso de leer y escribir, de tipo «Web "
                    "App», y pon esta dirección de vuelta:",
                    None,
                ),
                ("Copia de la app el Client ID y el Client Secret de OAuth 2.0:", None),
            ),
        ),
    )
}


# --- lo guardado --------------------------------------------------------------------------------


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _dato(valor: Any, que: str) -> str:
    limpio = valor.strip() if isinstance(valor, str) else ""
    if not re.fullmatch(r"[\x21-\x7e]{4,300}", limpio):
        raise ErrorRed(422, "invalido", i18n.t("Pega el {0} tal como sale en la app.").format(que))
    return limpio


def _suyo(e: Mapping[str, Any], plugin: str, de: tuple[str, ...]) -> bool:
    """Lo publicado es de un id y de un origen (`de`: el puesto y los que le dejaron lo suyo). Lo
    apuntado antes de guardar el origen sigue yendo por el id."""
    return e["plugin"] == plugin and (not de or e.get("de") in (None, *de))


class Redes:
    """Las apps, las cuentas y los envíos. Uno por servidor: los cerrojos son de este proceso."""

    def __init__(
        self,
        carpeta: Path,
        pedir: Pedir = pedir_http,
        reloj: Callable[[], float] = time.time,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self.ruta = carpeta / "redes-cuentas.json"
        self.ruta_envios = carpeta / "redes-envios.json"
        self.pedir, self.reloj, self.dormir = pedir, reloj, dormir
        self._cerrojo = threading.RLock()
        self._renueva = threading.Lock()
        self._estados: dict[str, dict[str, Any]] = {}
        self._cifras: dict[str, tuple[float, dict[str, dict[str, int]]]] = {}
        self._leyendo = threading.Lock()
        self._cortados()

    def _leer(self, ruta: Path) -> dict[str, Any]:
        try:
            d = json.loads(ruta.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:  # roto: no se escribe encima ni se olvida lo publicado
            raise ErrorRed(500, "roto", i18n.t("No se puede leer {0}.").format(ruta.name)) from exc
        es = d.get("envios", []) if isinstance(d, dict) else None
        claves = {"id", "plugin", "ref", "red", "cuenta", "estado", "cuando"}
        if (
            not isinstance(es, list)
            or not all(isinstance(e, dict) and claves <= set(e) for e in es)
            or (ruta == self.ruta and not all(isinstance(v, dict) for v in d.values()))
        ):
            raise ErrorRed(500, "roto", i18n.t("No se puede leer {0}.").format(ruta.name))
        return dict(d)

    def _escribir(self, ruta: Path, datos: dict[str, Any]) -> None:
        """Atómico y 0600 desde el primer byte."""
        ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = ruta.parent / f".{ruta.name}.{uuid.uuid4().hex}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, ruta)
        finally:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()

    @staticmethod
    def red(id_: object) -> Red:
        r = REDES.get(id_) if isinstance(id_, str) else None
        if r is None:
            raise ErrorRed(404, "red_desconocida", i18n.t("Esa red no se puede conectar."))
        return r

    def _de(self, id_: str) -> dict[str, Any]:
        d = self._leer(self.ruta).get(id_)
        return d if isinstance(d, dict) else {}

    # --- la app y sus cuentas --------------------------------------------------------------------

    def guardar_app(self, id_: str, cliente: object, secreto: object) -> None:
        """Con otro identificador, las cuentas conectadas con la app anterior ya no valen."""
        self.red(id_)
        cliente = _dato(cliente, "Client ID")
        with self._cerrojo:
            d = self._leer(self.ruta)
            antes = d.get(id_) or {}
            if secreto in (None, "") and antes.get("cliente") == cliente:
                return
            nuevo: dict[str, Any] = {"cliente": cliente, "secreto": _dato(secreto, "Client Secret")}
            if antes.get("cliente") == cliente:
                nuevo["cuentas"] = antes.get("cuentas") or {}
            d[id_] = nuevo
            self._escribir(self.ruta, d)

    def borrar(self, id_: str, cuenta: str | None = None) -> None:
        """Quita una cuenta, o la red entera. En X se anula además el permiso."""
        red = self.red(id_)
        with self._cerrojo:
            d = self._leer(self.ruta)
            conf = d.get(id_) or {}
            cuentas = conf.get("cuentas") or {}
            fuera = (
                [cuentas[cuenta]] if cuenta in cuentas else [] if cuenta else [*cuentas.values()]
            )
            if cuenta:
                cuentas.pop(cuenta, None)
            else:
                d.pop(id_, None)
            self._escribir(self.ruta, d)
        if not isinstance(red, RedX):
            return
        for c in fuera:
            token = c.get("refresco") or c.get("token")
            with contextlib.suppress(OSError):
                self._token(red, conf, {"token": token}, url=f"{RedX.API}/oauth2/revoke")

    def filas(self, declaradas: set[str] | frozenset[str]) -> list[dict[str, Any]]:
        """Para «Integraciones»: las que pide algún plugin instalado y las que ya están dadas de
        alta. Sin secretos."""
        todo = self._leer(self.ruta)
        return [self.fila(r.id, todo) for r in REDES.values() if r.id in declaradas or r.id in todo]

    def fila(self, id_: str, todo: dict[str, Any] | None = None) -> dict[str, Any]:
        r = self.red(id_)
        conf = (self._leer(self.ruta) if todo is None else todo).get(id_) or {}
        cuentas = self._publicas(conf)
        mal = [c for c in cuentas if c["reconectar"]]
        mes = _iso(self.reloj())[:7]
        envios = [
            e
            for e in self._envios()
            if e["red"] == id_ and e["estado"] == "publicado" and e["cuando"][:7] == mes
        ]
        return {
            "id": r.id,
            "nombre": i18n.t(r.nombre),
            "tipo": "red",
            "estado": "error" if mal else "conectado" if cuentas else "sin-clave",
            "error": i18n.t("Conéctala otra vez: el permiso ha caducado.") if mal else None,
            "cliente": conf.get("cliente"),
            "clave": "…" + conf["secreto"][-4:] if len(conf.get("secreto") or "") > 8 else None,
            "cuentas": cuentas,
            "publicadasMes": len(envios),
            "usdMes": round(sum(e.get("usd") or 0 for e in envios), 3),
            "categoria": i18n.t("Marketing"),
            "logo": r.logo,
            "logoUrl": f"/ext/integraciones/logos/{r.logo}",
            "color": r.color,
            "descripcion": i18n.t(r.descripcion),
            "alta": [{"texto": i18n.t(t), "enlace": e} for t, e in r.alta],
            "vuelta": VUELTA,
            "revocar": r.revocar,
        }

    def _publicas(self, conf: Mapping[str, Any]) -> list[dict[str, Any]]:
        ahora = self.reloj()
        out = []
        for id_, c in (conf.get("cuentas") or {}).items():
            caduca = None if c.get("refresco") else float(c.get("caduca") or 0)
            out.append(
                {
                    "id": id_,
                    "usuario": c.get("usuario"),
                    "nombre": c.get("nombre"),
                    # Solo si no se renueva sola (LinkedIn: 60 días).
                    "caduca": _iso(caduca) if caduca else None,
                    "pronto": caduca is not None and caduca - ahora < AVISO_CADUCA_S,
                    "reconectar": bool(c.get("rota")) or bool(caduca and caduca < ahora),
                }
            )
        return out

    def para_plugin(
        self, plugin: str, declaradas: tuple[str, ...], de: tuple[str, ...] = ()
    ) -> dict[str, Any]:
        """Lo que un plugin ve: sus redes, el nombre de las cuentas y lo suyo ya publicado."""
        todo = self._leer(self.ruta)
        return {
            "redes": [
                {
                    "id": r.id,
                    "nombre": i18n.t(r.nombre),
                    "letras": r.letras,
                    "cuentas": [
                        {k: c[k] for k in ("id", "usuario", "reconectar")}
                        for c in self._publicas(todo.get(r.id) or {})
                    ],
                }
                for r in REDES.values()
                if r.id in declaradas
            ],
            "publicadas": [
                {k: e.get(k) for k in ("ref", "red", "estado", "url", "cuando")}
                for e in self._envios()
                if _suyo(e, plugin, de)
            ],
        }

    # --- conectar una cuenta (OAuth 2.0) ---------------------------------------------------------

    def empezar(self, id_: str, base: str) -> str:
        """La dirección de la red en la que la persona da permiso. `base`: el origen de la Bandeja
        que tiene abierta, ya comprobado; ahí se vuelve."""
        red, conf = self.red(id_), self._de(id_)
        if not conf.get("secreto"):
            raise ErrorRed(422, "sin_app", i18n.t("Pega antes el Client ID y el Client Secret."))
        estado, verificador = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        ahora = self.reloj()
        with self._cerrojo:
            for k in [k for k, v in self._estados.items() if v["hasta"] < ahora]:
                del self._estados[k]
            while len(self._estados) >= ESTADOS_MAX:
                del self._estados[next(iter(self._estados))]
            self._estados[estado] = {
                "red": id_,
                "cliente": conf["cliente"],
                "verificador": verificador,
                "vuelta": base + VUELTA,
                "hasta": ahora + ESTADO_S,
            }
        q = {
            "response_type": "code",
            "client_id": conf["cliente"],
            "redirect_uri": base + VUELTA,
            "scope": " ".join(red.permisos),
            "state": estado,
        }
        if red.pkce:
            reto = hashlib.sha256(verificador.encode()).digest()
            q["code_challenge"] = base64.urlsafe_b64encode(reto).rstrip(b"=").decode()
            q["code_challenge_method"] = "S256"
        return f"{red.autorizar}?{urlencode(q, quote_via=quote)}"

    def volver(self, estado: str, codigo: str) -> tuple[Red, list[str]]:
        """La red ha devuelto a la persona. `estado` solo lo tiene quien empezó desde su sesión, y
        vale una vez: por eso esta vuelta no necesita la cookie (en el móvil vuelve a otro
        navegador)."""
        with self._cerrojo:
            e = self._estados.pop(estado, None)
        if e is None or e["hasta"] < self.reloj():
            raise ErrorRed(
                400, "caducado", i18n.t("Este permiso ha caducado. Vuelve a pulsar «Conectar».")
            )
        red, conf = self.red(e["red"]), self._de(e["red"])
        if not codigo or conf.get("cliente") != e["cliente"]:
            raise ErrorRed(
                400, "sin_permiso", i18n.t("No has dado permiso: no se ha conectado nada.")
            )
        campos = {
            "grant_type": "authorization_code",
            "code": codigo,
            "redirect_uri": e["vuelta"],
        }
        if red.pkce:
            campos["code_verifier"] = e["verificador"]
        try:
            r = self._token(red, conf, campos)
            if r.status == 401 or re.search(rb"(invalid|unauthorized)_client", r.cuerpo):
                raise ErrorRed(
                    400,
                    "app_mal",
                    i18n.t(
                        "{0} no reconoce tu app: revisa el Client ID y el Client Secret en "
                        "«Cambiar la app»."
                    ).format(red.nombre),
                )
            t = _bien(r, red.nombre).json()
            token = str(t["access_token"])
            cuentas = red.cuentas(self.pedir, token)
        except (KeyError, TypeError) as exc:
            raise ErrorRed(
                502, "red", i18n.t("{0} ha contestado algo raro.").format(red.nombre)
            ) from exc
        except OSError as exc:
            raise _sin_red(red.nombre) from exc
        with self._cerrojo:
            d = self._leer(self.ruta)
            if (d.get(red.id) or {}).get("cliente") != e["cliente"]:
                raise ErrorRed(400, "caducado", i18n.t("La app ha cambiado. Prueba otra vez."))
            guardadas = d[red.id].setdefault("cuentas", {})
            for c in cuentas:
                guardadas[c["id"]] = {**c, **self._de_token(t)}
            self._escribir(self.ruta, d)
        return red, [c["usuario"] for c in cuentas]

    def _de_token(self, t: Mapping[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {
            "token": str(t["access_token"]),
            "caduca": self.reloj() + float(t.get("expires_in") or 7200),
        }
        if t.get("refresh_token"):
            out["refresco"] = str(t["refresh_token"])
        return out

    def _token(
        self, red: Red, conf: Mapping[str, Any], campos: Mapping[str, Any], url: str = ""
    ) -> Respuesta:
        h = {"Content-Type": "application/x-www-form-urlencoded"}
        datos = dict(campos)
        if red.pkce:  # X: el secreto va en la cabecera
            par = f"{quote(conf['cliente'], safe='')}:{quote(conf['secreto'], safe='')}"
            h["Authorization"] = "Basic " + base64.b64encode(par.encode()).decode()
        else:
            datos |= {"client_id": conf["cliente"], "client_secret": conf["secreto"]}
        return self.pedir("POST", url or red.token, h, urlencode(datos).encode())

    def _vigente(self, red: Red, cuenta: str) -> tuple[str, dict[str, Any]]:
        """El token de una cuenta, renovado si le queda poco. De uno en uno: al renovar, el
        anterior puede dejar de valer."""
        with self._renueva:
            conf = self._de(red.id)
            c = (conf.get("cuentas") or {}).get(cuenta)
            if not c:
                raise ErrorRed(409, "sin_cuenta", i18n.t("Esa cuenta ya no está conectada."))
            if float(c["caduca"]) - self.reloj() > ESPERA_MEDIO_S + 300:
                return str(c["token"]), c
            if not c.get("refresco"):
                if float(c["caduca"]) > self.reloj():
                    return str(c["token"]), c
                raise _reconectar(red.nombre)
            r = self._token(
                red, conf, {"grant_type": "refresh_token", "refresh_token": c["refresco"]}
            )
            mal = r.status in (400, 401)
            nuevo = {"rota": True} if mal else self._de_token(_bien(r, red.nombre).json())
            with self._cerrojo:
                d = self._leer(self.ruta)
                viva = ((d.get(red.id) or {}).get("cuentas") or {}).get(cuenta)
                if viva is None:
                    raise ErrorRed(409, "sin_cuenta", i18n.t("Esa cuenta ya no está conectada."))
                if viva.get("refresco") != c["refresco"]:  # se ha conectado otra vez entretanto
                    return str(viva["token"]), viva
                viva.update(nuevo)
                self._escribir(self.ruta, d)
            if mal:
                raise _reconectar(red.nombre)
            return str(nuevo["token"]), viva

    # --- cifras ----------------------------------------------------------------------------------

    def cifras(self, red: object, cuenta: object, ids: object) -> dict[str, Any]:
        """Visitas e interacciones de publicaciones propias. Solo X las da a una app cualquiera."""
        r = self.red(red)
        if not isinstance(r, RedX):
            raise ErrorRed(
                422,
                "sin_cifras",
                i18n.t("{0} no deja leer las cifras a tu app: anótalas a mano.").format(r.nombre),
            )
        if (
            not isinstance(ids, list)
            or not 0 < len(ids) <= CIFRAS_MAX
            or not all(isinstance(i, str) and re.fullmatch(r"[0-9]{5,25}", i) for i in ids)
        ):
            raise ErrorRed(422, "invalido", i18n.t("Falta decir qué publicación es."))
        cuentas = {c["id"]: c for c in self._publicas(self._de(r.id))}
        if not isinstance(cuenta, str) or cuenta not in cuentas:
            raise ErrorRed(409, "sin_cuenta", i18n.t("Esa cuenta ya no está conectada."))
        if cuentas[cuenta]["reconectar"]:
            raise _reconectar(r.nombre)
        with self._leyendo:  # dos pantallas a la vez no pagan dos veces
            cuando, leidas = self._cifras.get(cuenta, (-CIFRAS_S, {}))
            # Si falta alguna (recién publicada), se vuelve a preguntar antes.
            dura = CIFRAS_S if all(i in leidas for i in ids) else CIFRAS_S / 10
            if self.reloj() - cuando >= dura:
                token = ""
                try:
                    token, _ = self._vigente(r, cuenta)
                    leidas = r.cifras(self.pedir, token, cuenta)
                except OSError as exc:
                    detalle = i18n.t("No se pudo conectar con {0}.").format(r.nombre)
                    raise ErrorRed(502, "sin_red", detalle) from exc
                except ErrorRed as exc:
                    if exc.error == "reconectar":
                        self._romper(r.id, cuenta, token)
                    raise
                cuando = self.reloj()
                self._cifras[cuenta] = (cuando, leidas)
        return {"cuando": _iso(cuando), "cifras": {i: leidas[i] for i in ids if i in leidas}}

    # --- publicar --------------------------------------------------------------------------------

    def _envios(self) -> list[dict[str, Any]]:
        envios: list[dict[str, Any]] = self._leer(self.ruta_envios).get("envios") or []
        return envios

    def _cortados(self) -> None:
        """Al arrancar: lo que se quedó a medias en el proceso anterior."""
        with contextlib.suppress(ErrorRed):
            es = self._envios()
            for e in es:
                if e["estado"] == "subiendo":  # no llegó a publicarse
                    e.update(estado="fallido", motivo=i18n.t("Se cortó antes de publicarse."))
                elif e["estado"] == "enviando":
                    e["estado"] = "incierto"
                else:
                    continue
                self._escribir(self.ruta_envios, {"envios": es})

    def _apuntar(self, id_: str, **cambios: Any) -> None:
        with self._cerrojo:
            es = self._envios()
            for e in es:
                if e["id"] == id_:
                    e.update(cambios)
            self._escribir(self.ruta_envios, {"envios": es})

    def preparar(
        self,
        plugin: str,
        red: object,
        cuenta: object,
        texto: object,
        medio: Medio | None,
        ref: Any,
        de: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """Lo que la persona va a ver antes de confirmar, con su `huella`."""
        r = self.red(red)
        if not isinstance(ref, str) or not _REF.fullmatch(ref):
            raise ErrorRed(422, "invalido", i18n.t("Falta decir qué publicación es."))
        if not isinstance(texto, str) or len(texto) > TEXTO_MAX or "\0" in texto:
            raise ErrorRed(422, "invalido", i18n.t("El texto no vale."))
        from bandeja.plugins import _oculto  # aquí: `plugins` importa este módulo

        texto = texto.replace("\r\n", "\n").strip()
        if _oculto(texto):
            raise ErrorRed(422, "oculto", i18n.t("El texto lleva letras que no se ven: quítalas."))
        if not texto and medio is None:
            raise ErrorRed(422, "vacio", i18n.t("Escribe el texto antes de publicar."))
        cuentas = {c["id"]: c for c in self._publicas(self._de(r.id))}
        if not isinstance(cuenta, str) or cuenta not in cuentas:
            raise ErrorRed(409, "sin_cuenta", i18n.t("Esa cuenta ya no está conectada."))
        if cuentas[cuenta]["reconectar"]:
            raise _reconectar(r.nombre)
        if medio is not None:
            _cabe(r, medio)
        letras, avisos = r.cuenta_letras(texto), []
        if letras > r.letras:
            if r.id != "x":
                detalle = i18n.t("Tiene {0} letras y en {1} caben {2}.")
                raise ErrorRed(422, "largo", detalle.format(letras, r.nombre, r.letras))
            avisos.append(
                i18n.t("Pasa de {0} letras: X solo lo admite con Premium.").format(r.letras)
            )
        previo = self._previo(plugin, r.id, cuenta, ref, de)
        visto = [plugin, r.id, cuenta, ref, texto, medio.nombre if medio else ""]
        sello = hashlib.sha256(_json(visto) + (medio.crudo if medio else b"")).hexdigest()
        return {
            "red": r.id,
            "nombre": i18n.t(r.nombre),
            "cuenta": cuenta,
            "usuario": cuentas[cuenta]["usuario"],
            "texto": texto,
            "medio": {"nombre": medio.nombre, "tipo": medio.tipo} if medio else None,
            "usd": r.coste(texto),
            "avisos": avisos,
            "previo": self._publico(previo) if previo else None,
            "huella": sello,
        }

    def _previo(
        self, plugin: str, red: str, cuenta: str, ref: str, de: tuple[str, ...]
    ) -> dict[str, Any] | None:
        clave = [red, cuenta, ref]
        campos = ("red", "cuenta", "ref")
        for e in self._envios()[::-1]:
            igual = [e[c] for c in campos] == clave and _suyo(e, plugin, de)
            if e["estado"] != "fallido" and igual:
                return e
        return None

    @staticmethod
    def _publico(e: Mapping[str, Any]) -> dict[str, Any]:
        claves = ("id", "ref", "red", "estado", "url", "cuando", "motivo", "error")
        return {k: e.get(k) for k in claves}

    def publicar(
        self,
        plugin: str,
        red: object,
        cuenta: object,
        texto: object,
        medio: Medio | None,
        ref: Any,
        huella: object,
        otra_vez: bool = False,
        de: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """El «Publicar» de la persona. Apunta el envío y lo hace en segundo plano."""
        with self._cerrojo:
            p = self.preparar(plugin, red, cuenta, texto, medio, ref, de)
            if not isinstance(huella, str) or not secrets.compare_digest(
                huella.encode(), p["huella"].encode()
            ):
                raise ErrorRed(
                    409, "cambiado", i18n.t("Ha cambiado desde que lo viste. Míralo otra vez.")
                )
            previo = p["previo"]
            if previo and not (previo["estado"] == "incierto" and otra_vez):
                raise ErrorRed(
                    409, "ya", i18n.t("Esta publicación ya se ha enviado."), previo=previo
                )
            envio = {
                "id": uuid.uuid4().hex[:16],
                "plugin": plugin,
                **({"de": de[0]} if de else {}),
                "ref": ref,
                "red": p["red"],
                "cuenta": p["cuenta"],
                "estado": "subiendo",
                "cuando": _iso(self.reloj()),
                "usd": p["usd"],
            }
            es = self._envios()
            if previo:  # la persona ha mirado que no salió
                for e in es:
                    if e["id"] == previo["id"]:
                        e["estado"] = "fallido"
            self._escribir(self.ruta_envios, {"envios": [*es, envio][-ENVIOS_MAX:]})
        threading.Thread(
            target=self._hacer,
            args=(str(envio["id"]), REDES[p["red"]], p["cuenta"], p["texto"], medio),
            name="publicar-en-red",
            daemon=True,
        ).start()
        return self._publico(envio)

    def _hacer(self, id_: str, red: Red, cuenta: str, texto: str, medio: Medio | None) -> None:
        enviando, url, token = False, "", ""
        try:
            token, c = self._vigente(red, cuenta)
            subido = red.subir(self.pedir, token, c, medio, self.dormir) if medio else ""
            self._apuntar(id_, estado="enviando")
            enviando = True
            url = red.publicar(self.pedir, token, c, texto, subido)
            self._apuntar(id_, estado="publicado", url=url, cuando=_iso(self.reloj()))
        except Exception as exc:  # sin su contenido en el registro
            if isinstance(exc, ErrorRed) and not url:  # ha dicho que no: seguro que no salió
                self._apuntar(id_, estado="fallido", motivo=exc.detalle, error=exc.error)
                if exc.error == "reconectar":
                    self._romper(red.id, cuenta, token)
                return
            if not isinstance(exc, Incierto | OSError):
                log.error(i18n.t("publicar en %s: %s"), red.id, type(exc).__name__)
            if enviando:  # desde que se manda, un fallo no dice si salió
                self._apuntar(id_, estado="incierto")
                return
            raro = i18n.t("{0} ha contestado algo raro.").format(red.nombre)
            motivo = _sin_red(red.nombre).detalle if isinstance(exc, OSError) else raro
            self._apuntar(id_, estado="fallido", motivo=motivo)

    def _romper(self, red: str, cuenta: str, token: str) -> None:
        """La red ya no admite ese permiso: «Integraciones» lo dice. Si mientras tanto se ha
        conectado otra vez, el nuevo no se toca."""
        with self._cerrojo:
            d = self._leer(self.ruta)
            c = ((d.get(red) or {}).get("cuentas") or {}).get(cuenta)
            if c and token and c["token"] == token:
                c["rota"] = True
                self._escribir(self.ruta, d)

    def envio(self, id_: str) -> dict[str, Any]:
        for e in self._envios():
            if e["id"] == id_:
                return self._publico(e)
        raise ErrorRed(404, "no_existe", i18n.t("Ese envío no existe."))


def _cabe(r: Red, m: Medio) -> None:
    if m.video:
        if m.tipo != "video/mp4":
            raise ErrorRed(422, "formato", i18n.t("{0} pide el vídeo en MP4.").format(r.nombre))
    elif m.tipo not in r.imagenes:
        raise ErrorRed(422, "formato", i18n.t("{0} pide la imagen en PNG o JPG.").format(r.nombre))
    elif len(m.crudo) > IMAGEN_MAX:
        raise ErrorRed(422, "pesa", i18n.t("La imagen pesa más de 5 MB."))


def _reconectar(nombre: str) -> ErrorRed:
    return ErrorRed(
        409,
        "reconectar",
        i18n.t("{0} ya no acepta esta cuenta: conéctala otra vez.").format(nombre),
    )


def _sin_red(nombre: str) -> ErrorRed:
    return ErrorRed(
        502, "sin_red", i18n.t("No se pudo conectar con {0}. No se ha publicado.").format(nombre)
    )


def servicio(n: Nucleo) -> Redes:
    """El de este servidor: uno por `Nucleo`, junto a las claves de Integraciones."""
    s = n.extra.get("redes")
    if not isinstance(s, Redes):
        from bandeja.integraciones import ruta_de

        s = n.extra["redes"] = Redes(ruta_de(n.cfg).parent, pedir_http)
    return s
