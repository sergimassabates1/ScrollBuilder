"""Sesiones base: cada conversación nueva nace copiando una ya preparada.

Lo que `claude -p` carga al arrancar (CLAUDE.md, skills, agentes, hooks) se escribe en la caché en
cada sesión nueva. Si la sesión es una copia (`--resume <base> --fork-session`) de otra que ya lo
escribió, casi todo se lee. La caché dura una hora, así que solo compensa cuando los lanzamientos
iguales se repiten: la base se crea, en segundo plano, a partir del segundo en menos de una hora
(el que llega no espera).

«Iguales» es el mismo `argv` salvo el id de sesión, la misma carpeta y el mismo proyecto. Lo que no
va en el argv (CLAUDE.md, memoria) puede ir hasta `VIDA_S` atrasado.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from bandeja import i18n

log = logging.getLogger("bandeja.bases")

VIDA_S = 55 * 60  # la caché de la conversación principal dura 1 h: se renueva un poco antes
REPETIDO_S = 60 * 60
PLAZO_S = 120.0
ENV_COPIA = "BANDEJA_COPIA"  # `base` o `copia`: lo leen los hooks de inicio de un plugin
ENCARGO = (
    "Sesión de preparación: no hagas nada ni uses herramientas. Responde solo «listo». "
    "El encargo de verdad llega en el siguiente mensaje."
)


@dataclass(frozen=True)
class Base:
    sesion: str
    creada: float
    tokens: dict[str, Any]  # el `modelUsage` con que acabó: la copia lo hereda y hay que restarlo


def _con_sesion(argv: list[str], vieja: str, nueva: str) -> list[str]:
    return [a.replace(vieja, nueva) for a in argv]


class Bases:
    def __init__(self, reloj: Callable[[], float] = time.monotonic) -> None:
        self._reloj = reloj
        self._listas: dict[str, Base] = {}
        self._vistas: dict[str, float] = {}
        self._creando: dict[str, asyncio.Task[None]] = {}

    @staticmethod
    def clave(argv: list[str], sesion: str, cwd: str, scope: str) -> str:
        partes = [*_con_sesion(argv, sesion, "<sesion>"), cwd, scope]
        return hashlib.sha256("\0".join(partes).encode()).hexdigest()

    def preparar(
        self, argv: list[str], sesion: str, cwd: str, env: dict[str, str]
    ) -> tuple[list[str], dict[str, str], Base | None]:
        """El `argv` y el entorno con los que lanzar una sesión nueva: copia de una base si hay una
        fresca; si no, los mismos, y se deja haciendo una si este lanzamiento se repite."""
        clave = self.clave(argv, sesion, cwd, env.get("BANDEJA_SCOPE", ""))
        ahora = self._reloj()
        anterior = self._vistas.get(clave)
        self._vistas[clave] = ahora
        base = self._listas.get(clave)
        if base is not None and ahora - base.creada < VIDA_S:
            i = argv.index("--session-id")
            copia = [
                *argv[:i],
                "--resume",
                base.sesion,
                "--fork-session",
                "--session-id",
                sesion,
                *argv[i + 2 :],
            ]
            return copia, {**env, ENV_COPIA: "copia"}, base
        repetido = anterior is not None and ahora - anterior < REPETIDO_S
        if repetido and clave not in self._creando:
            tarea = asyncio.ensure_future(self._crear(clave, argv, sesion, cwd, env))
            self._creando[clave] = tarea
            tarea.add_done_callback(lambda _: self._creando.pop(clave, None))
        return argv, env, None

    def olvidar(self, sesion: str) -> None:
        """Una copia de esta base falló: no se vuelve a usar."""
        self._listas = {k: b for k, b in self._listas.items() if b.sesion != sesion}

    async def esperar(self) -> None:
        """Hasta que acaben las bases que se están creando (para los tests)."""
        while self._creando:
            await asyncio.gather(*self._creando.values(), return_exceptions=True)
            await asyncio.sleep(0)

    async def _crear(
        self, clave: str, argv: list[str], sesion: str, cwd: str, env: dict[str, str]
    ) -> None:
        nueva = str(uuid.uuid4())
        orden = _con_sesion(argv, sesion, nueva)
        if "--max-turns" in orden:
            del orden[orden.index("--max-turns") : orden.index("--max-turns") + 2]
        orden += ["--max-turns", "1"]
        linea = {
            "type": "user",
            "uuid": str(uuid.uuid4()),
            "session_id": "",
            "parent_tool_use_id": None,
            "message": {"role": "user", "content": i18n.t(ENCARGO)},
        }
        creada = self._reloj()
        try:
            proc = await asyncio.create_subprocess_exec(
                *orden,
                cwd=cwd,
                env={**env, "BANDEJA_SESSION": nueva, ENV_COPIA: "base"},
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
            try:
                salida, _ = await asyncio.wait_for(
                    proc.communicate((json.dumps(linea) + "\n").encode()), PLAZO_S
                )
            finally:
                if proc.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
        except (OSError, TimeoutError) as exc:
            log.warning(i18n.t("no se pudo crear la sesión base: %s"), exc or type(exc).__name__)
            return
        for texto in reversed(salida.decode(errors="replace").splitlines()):
            try:
                ev = json.loads(texto)
            except ValueError:
                continue
            if isinstance(ev, dict) and ev.get("type") == "result" and ev.get("modelUsage"):
                if not ev.get("is_error"):
                    self._listas[clave] = Base(nueva, creada, ev["modelUsage"])
                    log.info(i18n.t("sesión base %s lista: %s"), nueva, ev["modelUsage"])
                    return
                break
        log.warning(i18n.t("la sesión base %s no acabó bien: no se usa"), nueva)
