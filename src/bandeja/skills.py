"""Las skills que se pueden escribir con «/» en el chat de un proyecto.

`GET /api/skills?scope=<proyecto>` o `?sesion=<id>` devuelve las que Claude Code ofrecería en esa
carpeta. No se leen del disco: se le preguntan al propio `claude` con el saludo `initialize` de
stream-json, que contesta con sus comandos (nombre, descripción, alias) **sin turno de modelo**, y
con el mismo plugin y los mismos ajustes que llevan los runs. De esa respuesta, que trae también
datos de la cuenta, solo se queda `commands`: lo demás ni se guarda ni se apunta en el log.

Con `&ya=1` contesta en el acto con lo que ya se sabe (las de los plugins y la lista guardada) y, si
falta la del proyecto, `motivo` es `cargando`: el menú no espera a que arranque `claude`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja.config import Config
from bandeja.entorno import scrubbed_env
from bandeja.extensiones import PaqueteClaude
from bandeja.runner import SKILLS_PLUGIN, ajustes_claude
from bandeja.store import Store

log = logging.getLogger("bandeja.skills")

Handler = Callable[[Request], Awaitable[Response]]

FRESCO_S = 10 * 60  # con una lista más vieja se devuelve esa y se pide otra por detrás
REINTENTO_S = 30  # tras un fallo, no se lanza otro `claude` en cada tecla
TIMEOUT_S = 30.0
LIMITE_LINEA = 32 * 1024 * 1024  # un hook o plugin puede escribir una línea larga
DESCRIPCION_MAX = 240
_ID = "skills"


def argv_skills(claude_bin: str, cfg: Config) -> list[str]:
    """`claude -p` que solo saluda: sin hooks, sin MCP y sin guardar sesión."""
    ajustes = {**ajustes_claude(cfg.claude_settings, {}), "disableAllHooks": True}
    return [
        claude_bin,
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        "haiku",
        *(["--plugin-dir", str(cfg.plugin_dir)] if cfg.plugin_dir else []),
        "--plugin-dir",
        str(SKILLS_PLUGIN),
        "--strict-mcp-config",
        "--no-session-persistence",
        "--settings",
        json.dumps(ajustes, ensure_ascii=False),
    ]


def _texto(valor: Any) -> str:
    return " ".join(valor.split()) if isinstance(valor, str) else ""


def de_comandos(comandos: Any) -> list[dict[str, str]]:
    """Las skills de `commands`, primero las del usuario y sus plugins y al final las de serie.

    Los mandos de la terminal (`/model`, `/clear`…) son `builtin` sin `menuDescription` y se quedan
    fuera: en el chat no hacen nada útil. El nombre va sin el prefijo del plugin si Claude Code
    admite ese alias (`plugin:mi-skill` → `mi-skill`).
    """
    propias: list[dict[str, str]] = []
    de_serie: list[dict[str, str]] = []
    vistos: set[str] = set()
    for c in comandos if isinstance(comandos, list) else []:
        if not isinstance(c, dict) or not _texto(c.get("name")):
            continue
        serie = bool(c.get("builtin"))
        if serie and not c.get("menuDescription"):
            continue
        nombre = _texto(c["name"])
        plugin, _, corto = nombre.rpartition(":")
        descripcion = _texto(c.get("menuDescription") or c.get("description"))
        if plugin:
            descripcion = descripcion.removeprefix(f"({plugin})").strip()
            if corto in (c.get("aliases") or []):
                nombre = corto
        if nombre in vistos:
            continue
        vistos.add(nombre)
        (de_serie if serie else propias).append(
            {
                "nombre": nombre,
                "descripcion": descripcion[:DESCRIPCION_MAX],
                "args": _texto(c.get("argumentHint")),
            }
        )
    return [*propias, *de_serie]


class Skills:
    """Lista por carpeta, en memoria: una sola consulta a la vez por carpeta."""

    def __init__(self, cfg: Config, claude_bin: str = "claude") -> None:
        self.cfg = cfg
        self.claude_bin = claude_bin
        self._listas: dict[Path, tuple[float, list[dict[str, str]]]] = {}
        self._fallos: dict[Path, float] = {}
        self._tareas: dict[Path, asyncio.Task[list[dict[str, str]] | None]] = {}

    def guardada(self, carpeta: Path) -> list[dict[str, str]] | None:
        """La última lista de `carpeta`, sin preguntar a nadie."""
        guardada = self._listas.get(carpeta)
        return guardada[1] if guardada else None

    async def de(self, carpeta: Path) -> list[dict[str, str]] | None:
        """Las skills de `carpeta`; None si Claude Code no contestó y no hay lista anterior."""
        ahora = time.monotonic()
        guardada = self._listas.get(carpeta)
        if guardada is not None and ahora - guardada[0] < FRESCO_S:
            return guardada[1]
        tarea = self._tareas.get(carpeta)
        if tarea is None:
            if ahora - self._fallos.get(carpeta, -REINTENTO_S) < REINTENTO_S:
                return guardada[1] if guardada else None
            tarea = asyncio.create_task(self._refrescar(carpeta))
            self._tareas[carpeta] = tarea
        # `shield`: si quien pregunta se va, la consulta acaba y sirve para el siguiente.
        return guardada[1] if guardada else await asyncio.shield(tarea)

    async def _refrescar(self, carpeta: Path) -> list[dict[str, str]] | None:
        try:
            comandos = await self._preguntar(carpeta)
        except Exception as exc:  # sin el texto: la respuesta trae datos de la cuenta
            log.warning("no se pudieron leer las skills (%s)", type(exc).__name__)
            comandos = None
        finally:
            self._tareas.pop(carpeta, None)
        if comandos is None:
            self._fallos[carpeta] = time.monotonic()
            return None
        lista = de_comandos(comandos)
        self._listas[carpeta] = (time.monotonic(), lista)
        return lista

    async def _preguntar(self, carpeta: Path) -> list[Any] | None:
        proc = await asyncio.create_subprocess_exec(
            *argv_skills(self.claude_bin, self.cfg),
            cwd=carpeta,
            env=scrubbed_env({}),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=LIMITE_LINEA,
            start_new_session=True,
        )
        try:
            assert proc.stdin is not None
            saludo = {
                "type": "control_request",
                "request_id": _ID,
                "request": {"subtype": "initialize"},
            }
            proc.stdin.write((json.dumps(saludo) + "\n").encode())
            await proc.stdin.drain()
            return await asyncio.wait_for(_leer(proc), TIMEOUT_S)
        finally:
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(proc.wait(), 10)


async def _leer(proc: asyncio.subprocess.Process) -> list[Any] | None:
    assert proc.stdout is not None
    async for linea in proc.stdout:
        try:
            ev = json.loads(linea)
        except ValueError:
            continue
        if not isinstance(ev, dict) or ev.get("type") != "control_response":
            continue
        resp = ev.get("response") or {}
        if resp.get("request_id") != _ID:
            continue
        comandos = (resp.get("response") or {}).get("commands")
        return comandos if isinstance(comandos, list) else None
    return None


def rutas(
    store: Store,
    cfg: Config,
    skills: Skills,
    *,
    protegido: Callable[..., Callable[[Handler], Handler]],
    de_plugins: Callable[[], Sequence[PaqueteClaude]] = tuple,
) -> list[Route]:
    """`de_plugins`: las que los plugins instalados llevan a todos los chats (`Extension.skills`).
    Se preguntan cada vez: instalar uno se nota sin esperar a la lista guardada."""

    @protegido(escribe=False)
    async def listar(request: Request) -> Response:
        sid = request.query_params.get("sesion")
        scope = request.query_params.get("scope") or ""
        if sid:
            doc = store.get("sessions", sid)
            if doc is None:
                raise KeyError(sid)
            scope = str(doc["data"].get("scope") or "")
            if doc["data"].get("motor") in ("opencode", "codex"):
                return JSONResponse({"skills": [], "motivo": "motor"})
        propias = [
            {"nombre": orden, "descripcion": descripcion, "args": "", "de": p.de}
            for p in await asyncio.to_thread(de_plugins)
            for orden, descripcion in p.skills
        ]
        if not scope:  # sin proyecto, Claude solo lleva las de los plugins (`argv_ligera`)
            return JSONResponse({"skills": propias, "motivo": "sin_proyecto"})
        carpeta, ya = cfg.scope(scope).repo, request.query_params.get("ya") == "1"
        lista = skills.guardada(carpeta) if ya else await skills.de(carpeta)
        if lista is None:
            return JSONResponse({"skills": propias, "motivo": "cargando" if ya else "error"})
        return JSONResponse({"skills": [*propias, *lista], "motivo": None})

    return [Route("/api/skills", listar)]
