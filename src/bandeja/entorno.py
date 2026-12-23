"""Entorno de los procesos hijos (`claude -p`): sin claves de API, así nunca se paga por token."""

import os

API_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")


def scrubbed_env(extra: dict[str, str]) -> dict[str, str]:
    """El entorno del núcleo sin las claves de API, con `extra` encima."""
    env = {k: v for k, v in os.environ.items() if k not in API_VARS}
    env.update(extra)
    return env
