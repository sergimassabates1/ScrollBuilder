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

TTL_S = 60.0
ESPERA_S = 10.0

_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def _claude(programa: str) -> dict[str, Any]:
    ruta = shutil.which(programa)
    sesion: bool | None = None
    if ruta:
        with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError, AttributeError):
            r = instalar.ejecutar([ruta, "auth", "status"], timeout=ESPERA_S)
            dicho = json.loads(r.stdout).get("loggedIn")
            sesion = dicho if isinstance(dicho, bool) else None
    return {"instalado": ruta is not None, "sesion": sesion}


def _codex(refrescar: bool = False) -> dict[str, Any]:
    dicho = codex.estado(refrescar=refrescar)
    return {"instalado": dicho["instalado"], "sesion": dicho["instalado"] and dicho["sesion"]}


def _antigravity() -> bool:
    """`agy` es su programa de terminal (lo deja en `~/.local/bin`); `antigravity`, el editor."""
    propio = Path.home() / ".local" / "bin" / "agy"
    return bool(shutil.which("agy") or shutil.which("antigravity") or os.access(propio, os.X_OK))


def detectar(claude_bin: str = "claude", refrescar: bool = False) -> list[dict[str, Any]]:
    """`[{id, nombre, instalado, sesion}]`, guardado un rato: preguntar lanza programas."""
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
