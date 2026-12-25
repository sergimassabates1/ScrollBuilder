"""Qué falta en este equipo para usar GitHub desde Scroll Builder.

Solo mira: nunca instala, inicia sesión ni cambia la configuración de git (eso lo hace la persona
en su terminal, con la orden que se le enseña). La credencial que git devuelve al comprobar que
puede subir no se guarda, ni se registra, ni sale de esta función.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from bandeja import i18n

PLAZO_S = 20


def _entorno() -> dict[str, str]:
    """Ninguna comprobación abre ventanas ni pregunta nada."""
    # En WSL el gestor de credenciales suele ser el de Windows: solo ve lo que diga `WSLENV`.
    wslenv = [x for x in os.environ.get("WSLENV", "").split(":") if x]
    if "GCM_INTERACTIVE" not in wslenv:
        wslenv.append("GCM_INTERACTIVE")
    return {
        **os.environ,
        "GH_PROMPT_DISABLED": "1",
        "GH_NO_UPDATE_NOTIFIER": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
        "SSH_ASKPASS": "",
        "GCM_INTERACTIVE": "never",
        "WSLENV": ":".join(wslenv),
    }


def ejecutar(argv: Sequence[str], entrada: str = "", plazo: float | None = None) -> tuple[int, str]:
    """`(código, salida)`, o `(código, error)` si falla; 127 sin el programa y 124 sin respuesta."""
    try:
        # En su propio grupo: al agotar el plazo también muere lo que haya lanzado (git → helper).
        p = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            env=_entorno(),
            cwd=Path.home(),  # la configuración de git de la persona, no la de un repo
            start_new_session=True,
        )
    except FileNotFoundError:
        return 127, ""
    except OSError:
        return 124, ""
    try:
        salida, error = p.communicate(entrada, timeout=plazo or PLAZO_S)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)
        # Algo que se haya ido a otro grupo y siga con la salida abierta no cuelga la petición.
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.communicate(timeout=1)
        return 124, ""
    return p.returncode, (salida if p.returncode == 0 else error).strip()


def _paso(id_: str, titulo: str, ok: bool, *ordenes: str) -> dict[str, Any]:
    return {"id": id_, "titulo": i18n.t(titulo), "ok": ok, "ordenes": [] if ok else list(ordenes)}


def _hay_git() -> bool:
    # En un Mac sin las herramientas de Apple, `/usr/bin/git` abre una ventana para instalarlas.
    if sys.platform == "darwin" and shutil.which("git") == "/usr/bin/git":
        if ejecutar(["xcode-select", "-p"])[0] != 0:
            return False
    return ejecutar(["git", "--version"])[0] == 0


def _sesion() -> dict[str, Any]:
    codigo, salida = ejecutar(["gh", "api", "user", "--jq", ".login"])
    if codigo == 0 and salida:
        return _paso("sesion", i18n.t("Sesión iniciada: {0}").format(salida), True)
    # 4 es «no has iniciado sesión»; un 401, que caducó. Lo demás (sin red, GitHub caído) no
    # dice nada de la sesión: no se manda a nadie a iniciarla otra vez.
    if codigo in (4, 127) or "HTTP 401" in salida:
        orden = "gh auth login --hostname github.com --git-protocol https --web"
        return _paso("sesion", "Sesión de GitHub iniciada", False, orden)
    return _paso("sesion", "No pude comprobar tu sesión: ¿hay Internet?", False)


def _git_puede_subir() -> bool:
    codigo, protocolo = ejecutar(["gh", "config", "get", "git_protocol", "-h", "github.com"])
    if codigo == 0 and protocolo == "ssh":
        return True  # con SSH no hay credencial que mirar
    codigo, salida = ejecutar(
        ["git", "-c", "core.askPass=", "credential", "fill"],
        "protocol=https\nhost=github.com\n\n",
    )
    return codigo == 0 and any(x.startswith("password=") for x in salida.splitlines())


def comprobar() -> dict[str, Any]:
    git = _hay_git()
    instalado = ejecutar(["gh", "--version"])[0] == 0
    sesion = _sesion()
    firma = git and all(
        ejecutar(["git", "config", clave])[0] == 0 for clave in ("user.name", "user.email")
    )
    pasos = [
        _paso("git", "git instalado", git),
        _paso("gh", "GitHub CLI (`gh`) instalado", instalado),
        sesion,
        _paso(
            "subir",
            "git tiene acceso configurado para GitHub",
            git and _git_puede_subir(),
            "gh auth setup-git",
        ),
        _paso(
            "firma",
            "Nombre y correo para tus commits",
            firma,
            i18n.t('git config --global user.name "Tu nombre"'),
            i18n.t('git config --global user.email "tu@correo"'),
        ),
    ]
    return {"listo": all(p["ok"] for p in pasos), "pasos": pasos}
