"""El motor de la llamada con Gemini Live (Google AI Studio): el token efímero y los precios.

El navegador habla directo con Gemini Live por WebSocket; el núcleo solo pide a Google un token
efímero (`auth_tokens`) con el setup ya bloqueado. Es el `MotorLlamada` `gemini` de la capacidad
`llamada` (`bandeja.llamada_ext`): sin puente (`puente = None`), con la clave de la persona.

Los datos que salen del equipo son la voz y el contexto del setup (instrucciones, nombres de
proyectos y vistas, y, si la llamada es sobre una conversación, su título y sus últimos mensajes).
Por eso `emitir` no se llama sin el sí explícito de la persona (`bandeja.llamada.consentimiento`).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja import i18n
from bandeja.llamada.motor import coste_con

ID = "gemini"
MODELO = "gemini-4-live"
VOZ = "Puck"  # masculina, más aguda que Charon
URL_TOKENS = "https://generativelanguage.googleapis.com/v1beta/auth_tokens"
TIMEOUT_S = 10
TOKEN_MIN = 30
NUEVA_SESION_MIN = 1
DETALLE_MAX = 300
# Precios de Gemini Live (`gemini-4-live`) en dólares por millón de tokens, de la página del modelo
# de Google AI Studio consultada el 2026-12-07. Son los del plan de pago: también hay plan gratuito
# (la revisión legal del 2026-12-24 lo recoge), pero el gasto se estima como si todo se pagara.
PRECIOS_USD_M_TOKENS = {
    "entrada_audio": 3.00,
    "entrada_texto": 0.75,
    "salida_audio": 12.00,
    "salida_texto": 4.50,
}

# `postear(url, cuerpo, cabeceras, timeout)` → la respuesta JSON de Google. Es un parámetro para que
# los tests (y quien quiera otro cliente HTTP) no necesiten red.
Postear = Callable[[str, dict[str, Any], dict[str, str], float], dict[str, Any]]


class ErrorGoogle(ValueError):
    """Google respondió con error (o no se pudo hablar con él): el texto ya es presentable."""


def rfc3339(momento: datetime) -> str:
    return momento.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def postear_real(
    url: str, cuerpo: dict[str, Any], cabeceras: dict[str, str], timeout: float
) -> dict[str, Any]:
    """La petición real a Google."""
    datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
    peticion = urllib.request.Request(url, data=datos, headers=cabeceras, method="POST")
    with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
        leido = json.loads(respuesta.read().decode("utf-8"))
    return leido if isinstance(leido, dict) else {}


def _mensaje(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        try:
            cuerpo = json.loads(exc.read().decode("utf-8", "replace"))
            mensaje = cuerpo.get("error", {}).get("message") or cuerpo.get("error")
            if mensaje:
                return str(mensaje)[:DETALLE_MAX]
        except (OSError, ValueError, AttributeError):
            pass
    return str(exc)[:DETALLE_MAX]


def pedir_token(
    clave: str, setup: Mapping[str, Any], momento: datetime, postear: Postear | None = None
) -> tuple[str, str]:
    """Pide a Google un token efímero con el setup bloqueado: `(nombre del token, expira)`."""
    expira = rfc3339(momento + timedelta(minutes=TOKEN_MIN))
    cuerpo: dict[str, Any] = {
        "uses": 1,
        "expireTime": expira,
        "newSessionExpireTime": rfc3339(momento + timedelta(minutes=NUEVA_SESION_MIN)),
        "bidiGenerateContentSetup": dict(setup),
    }
    cabeceras = {"x-goog-api-key": clave, "content-type": "application/json"}
    try:
        datos = (postear or postear_real)(URL_TOKENS, cuerpo, cabeceras, TIMEOUT_S)
    except ErrorGoogle:
        raise
    except Exception as exc:  # red, timeout, error HTTP de Google…
        mensaje = _mensaje(exc)
        if clave:
            mensaje = mensaje.replace(clave, "…")
        raise ErrorGoogle(mensaje[:DETALLE_MAX]) from exc
    nombre = datos.get("name") if isinstance(datos, dict) else None
    if not isinstance(nombre, str) or not nombre:
        raise ErrorGoogle(i18n.t("Google no devolvió un token"))
    return nombre, expira


class MotorGemini:
    """El motor `gemini`: el navegador habla directo con Google con el token que da `emitir`."""

    id = ID
    modelo = MODELO
    voz = VOZ
    puente = None

    def __init__(self, postear: Postear | None = None) -> None:
        self.postear = postear

    def emitir(self, clave: str, setup: Mapping[str, Any], ahora: datetime) -> dict[str, Any]:
        token, expira = pedir_token(clave, setup, ahora, self.postear)
        return {"token": token, "modelo": MODELO, "expira": expira}

    def precios(self) -> Mapping[str, float]:
        return PRECIOS_USD_M_TOKENS

    def coste_usd(self, uso: Mapping[str, int]) -> float:
        return coste_con(PRECIOS_USD_M_TOKENS, uso)
