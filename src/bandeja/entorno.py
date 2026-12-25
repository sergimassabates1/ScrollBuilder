"""Entorno de los procesos hijos (`claude -p`): el del usuario, con su forma de entrar.

Scroll Builder no restringe la autenticación: quien tiene una clave de API en su entorno la usa,
como en su terminal. Con `quitar_claves_api = true` en la configuración (apagado de serie) las
claves se quitan, para quien quiere gastar solo de su suscripción y nunca pagar por token."""

import os

API_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")

_quitar = False


def quitar_claves_api(quitar: bool) -> None:
    """Lo que dice la configuración de este proceso (`quitar_claves_api`)."""
    global _quitar
    _quitar = quitar


def scrubbed_env(extra: dict[str, str]) -> dict[str, str]:
    """El entorno del núcleo con `extra` encima; sin las claves de API solo si se pidió."""
    env = {k: v for k, v in os.environ.items() if not (_quitar and k in API_VARS)}
    env.update(extra)
    return env
