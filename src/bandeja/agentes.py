"""Qué agentes de programar hay en el equipo y si tienen sesión.

Solo se mira si está el programa y lo que él mismo dice de su sesión (`claude auth status`,
`codex login status`): no se abre ningún fichero de credenciales. Donde el programa no lo dice
(OpenCode, Antigravity), la sesión es `None` («no se sabe»).
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from bandeja import codex, instalar, opencode
from bandeja.entorno import API_VARS, scrubbed_env

TTL_S = 60.0
ESPERA_S = 10.0

# Lo que dice `subscriptionType` → cómo se llama el plan. Uno que no esté aquí no se enseña.
PLANES = {
    "pro": "Pro",
    "max": "Max",
    "max_5x": "Max 5x",
    "max_20x": "Max 20x",
    "team": "Team",
    "enterprise": "Enterprise",
}

# Con una de estas, `claude -p` puede cobrar por uso aunque haya sesión con suscripción.
# Claude Code va por la nube (y cobra ella) solo si la variable está encendida: «0» la apaga.
NUBES = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")
APAGADA = ("", "0", "false", "no", "off")
PAGO_POR_USO = (*API_VARS, *NUBES)

_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def _claude(programa: str) -> dict[str, Any]:
    ruta = shutil.which(programa)
    sesion: bool | None = None
    plan: str | None = None
    if ruta:
        with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError, AttributeError):
            r = instalar.ejecutar([ruta, "auth", "status"], timeout=ESPERA_S)
            datos = json.loads(r.stdout)
            dicho = datos.get("loggedIn")
            sesion = dicho if isinstance(dicho, bool) else None
            tipo = datos.get("subscriptionType")
            plan = PLANES.get(tipo.lower()) if sesion and isinstance(tipo, str) else None
    entorno = scrubbed_env({})
    nube = any(entorno.get(v, "").strip().lower() not in APAGADA for v in NUBES)
    if nube or any(entorno.get(v) for v in API_VARS):
        plan = None
    visto: dict[str, Any] = {"instalado": ruta is not None, "sesion": sesion}
    # Una clave a otra dirección (un proxy) puede no cobrar: eso no se afirma.
    if nube or (entorno.get("ANTHROPIC_API_KEY") and not entorno.get("ANTHROPIC_BASE_URL")):
        visto["porUso"] = True
    return visto | ({"plan": plan} if plan else {})


def _codex(refrescar: bool = False) -> dict[str, Any]:
    dicho = codex.estado(refrescar=refrescar)
    return {"instalado": dicho["instalado"], "sesion": dicho["instalado"] and dicho["sesion"]}


def _antigravity() -> bool:
    """`agy` es su programa de terminal (lo deja en `~/.local/bin`); `antigravity`, el editor."""
    propio = Path.home() / ".local" / "bin" / "agy"
    return bool(shutil.which("agy") or shutil.which("antigravity") or os.access(propio, os.X_OK))


def detectar(claude_bin: str = "claude", refrescar: bool = False) -> list[dict[str, Any]]:
    """`[{id, nombre, instalado, sesion}]` (Claude, además `plan` si se sabe y `porUso` si cobra),
    guardado un rato: preguntar lanza programas."""
    visto = _cache.get(claude_bin)
    if visto and not refrescar and time.monotonic() - visto[0] < TTL_S:
        return visto[1]
    hay_opencode, hay_antigravity = opencode.binario() is not None, _antigravity()
    lista = [
        {"id": "claude", "nombre": "Claude Code", **_claude(claude_bin)},
        {"id": "codex", "nombre": "Codex", **_codex(refrescar)},
        {
            "id": "opencode",
            "nombre": "OpenCode",
            "instalado": hay_opencode,
            "sesion": None if hay_opencode else False,
        },
        {
            "id": "antigravity",
            "nombre": "Antigravity",
            "instalado": hay_antigravity,
            "sesion": None if hay_antigravity else False,
        },
    ]
    _cache[claude_bin] = (time.monotonic(), lista)
    return lista
