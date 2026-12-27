"""«En este equipo»: un servidor de imágenes propio, compatible con la API de imágenes de OpenAI.

El recomendado es `sd-server` de stable-diffusion.cpp (MIT). Su API, leída en su código
(`examples/server/routes_openai.cpp` y `api.md`, commit 96eeca1, 2026-12-22):
https://github.com/leejet/stable-diffusion.cpp/tree/master/examples/server
- `GET /v1/models`: `data` vacío mientras no haya un modelo configurado.
- `POST /v1/images/generations` (JSON `prompt`, `n`, `size`, `output_format`) y
  `POST /v1/images/edits` (multipart con `image[]` y los mismos campos); salida `data[].b64_json`.
  No lee `model`: genera con el modelo cargado. La respuesta llega al terminar la imagen.
- Sin modelo, 503 `model_not_loaded`. Con `--api-key`, pide `Authorization: Bearer`.
- Rechaza con 403 un `Host` que no sea `localhost` o una IP (protección contra DNS rebinding).

Solo se habla con direcciones de este equipo o de la red privada: el prompt y las imágenes de
referencia no salen de casa. Sin proxy y sin seguir redirecciones, por lo mismo. Coste 0.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import json
import socket
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPMessage
from typing import IO, Any

from bandeja import i18n
from bandeja.imagen.proveedores import (
    RESPUESTA_MAX,
    Credito,
    Enviar,
    ErrorProveedor,
    Peticion,
    Respuesta,
    Solicitud,
    _b64_pngs,
    _mensaje,
    _multipart,
    _sin_clave,
)

NOMBRE = "local"
URL_DEFECTO = "http://127.0.0.1:1234"  # el puerto de serie de `sd-server`
# Una GPU modesta, o el procesador, tarda minutos por imagen; y las tandas hacen cola.
TIMEOUT_GENERAR_S = 900.0
TIMEOUT_PROBAR_S = 10.0
MODELO_MAX = 100
# Este equipo, las redes privadas (RFC 1918 y fc00::/7) y la de las VPN tipo Tailscale (100.64/10).
# Fuera a propósito 169.254/16, donde las nubes publican los datos de la máquina.
_REDES = tuple(
    ipaddress.ip_network(red)
    for red in (
        "127.0.0.0/8",
        (0x0A000000, 8),  # 10/8
        (0xAC100000, 12),  # 172.16/12
        (0xC0A80000, 16),  # 192.168/16
        (0x64400000, 10),  # 100.64/10
        "::1/128",
        "fc00::/7",
    )
)


def _direcciones(host: str) -> list[str]:
    try:
        return [str(ipaddress.ip_address(host))]
    except ValueError:
        pass
    try:
        return [str(a[4][0]) for a in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        raise ValueError(
            i18n.t("no encuentro el equipo «{0}»: revisa la dirección").format(host)
        ) from None


def _validadas(host: str) -> list[str]:
    """Las IP de `host`, si todas son de este equipo o de la red privada; si no, ValueError."""
    ips = _direcciones(host)
    for ip in ips:
        dir_ = ipaddress.ip_address(ip.split("%")[0])
        if not any(dir_ in red for red in _REDES):
            raise ValueError(
                i18n.t(
                    "solo vale un servidor de este equipo o de tu red privada (p. ej. 127.0.0.1 o "
                    "192.168.1.20)"
                )
            )
    return ips


def url_local(texto: Any) -> str:
    """La URL base normalizada (sin `/v1` ni barra final). ValueError si no es `http(s)` o apunta
    fuera de este equipo y de la red privada."""
    if not isinstance(texto, str) or not texto.strip() or len(texto) > 300:
        raise ValueError(i18n.t("pon la dirección del servidor, p. ej. {0}").format(URL_DEFECTO))
    partes = urllib.parse.urlsplit(texto.strip())
    try:
        puerto = partes.port
    except ValueError:
        raise ValueError(i18n.t("el puerto de la dirección no vale")) from None
    if partes.scheme not in ("http", "https") or not partes.hostname:
        raise ValueError(
            i18n.t("la dirección debe empezar por http://, p. ej. {0}").format(URL_DEFECTO)
        )
    if partes.username or partes.password or partes.query or partes.fragment:
        raise ValueError(i18n.t("la dirección no puede llevar usuario, «?» ni «#»"))
    _validadas(partes.hostname)
    host = f"[{partes.hostname}]" if ":" in partes.hostname else partes.hostname
    ruta = partes.path.rstrip("/").removesuffix("/v1")
    return f"{partes.scheme}://{host}{f':{puerto}' if puerto else ''}{ruta}"


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> None:
        return None  # el 3xx llega como respuesta: no se va a ningún otro sitio


class _Conexion:
    """Conecta solo a una IP recién validada (el nombre no se vuelve a resolver: no puede cambiar
    entre la comprobación y la conexión) y corta todo pasado el plazo total, aunque el servidor
    siga goteando bytes. `Host` y el certificado siguen siendo los del nombre."""

    def __init__(self, plazo_s: float) -> None:
        self.vencido = False
        self._sock: socket.socket | None = None
        self._reloj = threading.Timer(plazo_s, self._cortar)
        self._reloj.daemon = True

    def _cortar(self) -> None:
        self.vencido = True
        if self._sock is not None:
            with contextlib.suppress(OSError):
                self._sock.shutdown(socket.SHUT_RDWR)

    def _abrir(self, host: str, puerto: int, plazo_s: float) -> socket.socket:
        fallo: OSError | None = None
        try:
            ips = _validadas(host)
        except ValueError as e:  # el nombre ya no resuelve, o apunta fuera de tu red
            raise ErrorProveedor(f"{host}: {e}") from None
        for ip in ips:
            try:
                self._sock = socket.create_connection((ip, puerto), plazo_s)
                return self._sock
            except OSError as e:
                fallo = e
        raise fallo or OSError(i18n.t("sin dirección"))

    def abridor(self) -> urllib.request.OpenerDirector:
        conexion = self

        class Http(http.client.HTTPConnection):
            def connect(self) -> None:
                self.sock = conexion._abrir(self.host, self.port, self.timeout or 0)

        class Https(http.client.HTTPSConnection):
            def connect(self) -> None:
                crudo = conexion._abrir(self.host, self.port, self.timeout or 0)
                contexto = ssl.create_default_context()
                # El socket TLS sustituye al crudo: es el que hay que cortar, también
                # durante el saludo.
                tls = contexto.wrap_socket(
                    crudo, server_hostname=self.host, do_handshake_on_connect=False
                )
                self.sock = conexion._sock = tls
                if conexion.vencido:
                    conexion._cortar()
                tls.do_handshake()

        class AHttp(urllib.request.HTTPHandler):
            def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
                return self.do_open(Http, req)

        class AHttps(urllib.request.HTTPSHandler):
            def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
                return self.do_open(Https, req)

        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _SinRedireccion, AHttp, AHttps
        )

    def __enter__(self) -> _Conexion:
        self._reloj.start()
        return self

    def __exit__(self, *a: object) -> None:
        self._reloj.cancel()


def enviar_local(s: Solicitud) -> Respuesta:
    """El transporte: un 4xx/5xx es una respuesta; no poder hablar es un error en llano."""
    base = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(s.url))
    req = urllib.request.Request(s.url, data=s.cuerpo, headers=s.cabeceras, method=s.metodo)
    tarde = (
        i18n.t(
            "El servidor de imágenes de {0} no contestó en {1} min. Mira su "
            "ventana: puede que siga generando o que el modelo no quepa en tu "
            "GPU."
        ).format(base, format(s.timeout / 60, ".0f"))
        if s.timeout >= 60
        else i18n.t("El servidor de imágenes de {0} no contesta.").format(base)
    )
    with _Conexion(s.timeout) as conexion:
        try:
            try:
                r = conexion.abridor().open(req, timeout=s.timeout)
            except urllib.error.HTTPError as e:
                r = e
            with r:
                respuesta = Respuesta(r.status or 0, r.read(RESPUESTA_MAX + 1)[:RESPUESTA_MAX])
        except (http.client.HTTPException, OSError) as e:
            motivo = getattr(e, "reason", None) or e
            if conexion.vencido or isinstance(motivo, TimeoutError):
                raise ErrorProveedor(tarde) from None
            if isinstance(e, http.client.HTTPException) and not isinstance(e, OSError):
                raise ErrorProveedor(
                    i18n.t("En {0} contesta algo que no es un servidor de imágenes.").format(base)
                ) from None
            raise ErrorProveedor(
                i18n.t(
                    "No hay ningún servidor de imágenes escuchando en {0}. Arráncalo "
                    "(p. ej. sd-server) o corrige la dirección en Integraciones. "
                    "Detalle: {1}"
                ).format(base, motivo)
            ) from None
        if conexion.vencido:  # al cortar, la lectura puede acabar «bien» y a medias
            raise ErrorProveedor(tarde)
        return respuesta


class Local:
    """El adaptador. `modelo` y `clave` son opcionales: `sd-server` no pide ninguno de serie."""

    nombre = NOMBRE
    ultimo_coste_usd: float | None = 0.0

    def __init__(
        self,
        url_base: str | None = None,
        clave: str | None = None,
        modelo: str | None = None,
        enviar: Enviar | None = None,
    ) -> None:
        self.url_base = url_local(url_base or URL_DEFECTO)
        self.clave = (clave or "").strip()
        self.pedido = (modelo or "").strip()
        self.modelo = self.pedido or i18n.t("el modelo de tu servidor")
        self._enviar = enviar or enviar_local

    def modelo_para(self, pet: Peticion) -> str:
        return self.modelo

    def estimar_usd(self, pet: Peticion) -> float:
        return 0.0

    def _cabeceras(self, tipo: str | None = None) -> dict[str, str]:
        out = {"Content-Type": tipo} if tipo else {}
        if self.clave:
            out["Authorization"] = f"Bearer {self.clave}"
        return out

    def _error(self, r: Respuesta) -> ErrorProveedor:
        if r.estado == 401:
            texto = i18n.t("El servidor de imágenes pide una clave: pégala en Integraciones.")
        elif r.estado == 503 and b"model_not_loaded" in r.cuerpo:
            texto = i18n.t(
                "El servidor de imágenes no tiene ningún modelo cargado: elige uno en él."
            )
        elif r.estado == 403:
            texto = i18n.t(
                "El servidor de imágenes rechaza la dirección: usa su IP o localhost, no un nombre."
            )
        else:
            texto = i18n.t("El servidor de imágenes respondió {0}: {1}").format(
                r.estado, _mensaje(r.cuerpo)
            )
        return ErrorProveedor(_sin_clave(texto, self.clave), estado=r.estado)

    def generar(self, pet: Peticion) -> list[bytes]:
        campos: dict[str, Any] = {
            "prompt": pet.prompt,
            "n": pet.n,
            "size": f"{pet.ancho}x{pet.alto}",
            "output_format": "png",
        }
        if self.pedido:
            campos["model"] = self.pedido
        if pet.referencias:
            tipo, cuerpo = _multipart([(k, str(v)) for k, v in campos.items()], pet.referencias)
            url = f"{self.url_base}/v1/images/edits"
        else:
            tipo = "application/json"
            cuerpo = json.dumps({**campos, "response_format": "b64_json"}).encode()
            url = f"{self.url_base}/v1/images/generations"
        r = self._enviar(
            Solicitud("POST", url, self._cabeceras(tipo), cuerpo, timeout=TIMEOUT_GENERAR_S)
        )
        if r.estado == 404 and pet.referencias:
            raise ErrorProveedor(
                i18n.t(
                    "Tu servidor de imágenes no admite imágenes de referencia (no tiene "
                    "/v1/images/edits)."
                ),
                estado=404,
            )
        if r.estado >= 300:
            raise self._error(r)
        try:
            datos = json.loads(r.cuerpo)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ErrorProveedor(i18n.t("El servidor de imágenes no devolvió JSON")) from None
        return _b64_pngs(datos, i18n.t("tu servidor de imágenes"))

    def probar(self) -> Credito | None:
        """`GET /v1/models`, sin generar. Un servidor sin esa ruta (404) vale: responde."""
        r = self._enviar(
            Solicitud(
                "GET",
                f"{self.url_base}/v1/models",
                self._cabeceras(),
                timeout=TIMEOUT_PROBAR_S,
            )
        )
        if r.estado == 404:
            return None
        if r.estado >= 300:
            raise self._error(r)
        try:
            datos = json.loads(r.cuerpo)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ErrorProveedor(
                i18n.t("En {0} contesta algo que no es un servidor de imágenes.").format(
                    self.url_base
                )
            ) from None
        if isinstance(datos, dict) and datos.get("data") == []:
            raise ErrorProveedor(
                i18n.t(
                    "El servidor responde, pero no tiene ningún modelo cargado: elige uno en él."
                )
            )
        return None
