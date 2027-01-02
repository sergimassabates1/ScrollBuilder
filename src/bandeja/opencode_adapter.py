"""Proceso que el runner lanza en lugar de `claude -p` si el tipo del run usa OpenCode o Codex.

Habla el mismo stream-json que `claude` (por stdout) para que el runner, el directo, la
readopción y las paradas funcionen sin cambios: lee UN mensaje de stdin, ejecuta `opencode run
--format json` con el primer modelo disponible de la cadena y, si un modelo se agota o falla, sigue
con el siguiente en la misma sesión de OpenCode. Al acabar emite un `result` y sale.

    python -m bandeja.opencode_adapter --session-id SID --cadena a,b --estado DIR --dir CWD
        [--ocultar a,b] [--negar RUTA]... [--temporal DIR] [--carpeta DIR]...
        [--reglas MOTOR=TEXTO]...

Un modelo `codex/…` de la cadena lo corre `codex_adapter`. La conversación prefiere el motor que le
contestó (`<estado>/sesiones/<sid>.motor`); si no le queda ninguno libre, sigue con otro, al que se
le cuenta lo ya hecho (`<sid>.contexto`). Si un modelo cae a mitad de un trabajo y el siguiente no
comparte su historial, no se le relanza el mensaje: se ofrece «Seguir con…».

La clave sale de `BANDEJA_OPENCODE_CLAVES` (el JSON de claves de la bandeja) y se escribe en el
`auth.json` de `opencode`, con su estado en una carpeta propia: nada toca el `opencode` personal.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import IO, Any

from bandeja import codex, codex_adapter, errores, i18n, opencode
from bandeja.visuales import Visuales

# Nombres de herramienta de OpenCode → los de Claude Code, que el directo ya sabe resumir.
HERRAMIENTAS = {
    "bash": "Bash",
    "read": "Read",
    "write": "Write",
    "edit": "Edit",
    "glob": "Glob",
    "grep": "Grep",
    "webfetch": "WebFetch",
    "websearch": "WebSearch",
    "task": "Task",
    "todowrite": "TodoWrite",
}
CLAVES = {
    "filePath": "file_path",
    "oldString": "old_string",
    "newString": "new_string",
    "replaceAll": "replace_all",
}
SALIDA_MAX = 20_000
CONTINUAR = (
    "El modelo anterior se detuvo ({motivo}). Sigue con la tarea de arriba desde donde se quedó, "
    "sin repetir lo que ya está hecho."
)


def _d(v: Any) -> dict[str, Any]:
    """`v` si es un objeto JSON; si no, uno vacío."""
    return v if isinstance(v, dict) else {}


def emitir(ev: dict[str, Any], out: IO[str] | None = None) -> None:
    salida = out or sys.stdout
    salida.write(json.dumps(ev, ensure_ascii=False) + "\n")
    salida.flush()


def entrada_claude(entrada: Any) -> dict[str, Any]:
    """Los campos de una herramienta de OpenCode con el nombre de los de Claude Code."""
    if not isinstance(entrada, dict):
        return {}
    return {CLAVES.get(str(k), str(k)): v for k, v in entrada.items()}


def traducir(ev: dict[str, Any], ref: str) -> list[dict[str, Any]]:
    """Un evento de `opencode run --format json` → eventos stream-json de `claude`."""
    tipo = ev.get("type")
    part = _d(ev.get("part"))
    if tipo == "text" and part.get("text"):
        texto = str(part["text"])
        return [
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": texto},
                },
            },
            {
                "type": "assistant",
                "message": {
                    "id": str(part.get("messageID") or uuid.uuid4().hex),
                    "role": "assistant",
                    "model": ref,
                    "content": [{"type": "text", "text": texto}],
                },
            },
        ]
    if tipo == "tool_use" and part.get("type") == "tool":
        estado = _d(part.get("state"))
        ident = str(part.get("callID") or part.get("id") or uuid.uuid4().hex)
        nombre = HERRAMIENTAS.get(str(part.get("tool")), str(part.get("tool") or "?"))
        salida = str(estado.get("output") or estado.get("error") or "")[:SALIDA_MAX]
        return [
            {
                "type": "assistant",
                "message": {
                    "id": str(part.get("messageID") or ident),
                    "role": "assistant",
                    "model": ref,
                    "content": [
                        {
                            "type": "tool_use",
                            "id": ident,
                            "name": nombre,
                            "input": entrada_claude(estado.get("input")),
                        }
                    ],
                },
            },
            {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": ident,
                            "content": salida,
                            "is_error": estado.get("status") == "error",
                        }
                    ],
                },
            },
        ]
    return []


class Cuenta:
    """Tokens y coste de lo que ha gastado cada modelo en este run."""

    def __init__(self) -> None:
        self.por_modelo: dict[str, dict[str, float]] = {}
        self.turnos = 0

    def sumar(self, ref: str, part: dict[str, Any]) -> None:
        t = _d(part.get("tokens"))
        cache = _d(t.get("cache"))
        m = self.por_modelo.setdefault(
            ref,
            {"inputTokens": 0, "outputTokens": 0, "cacheReadInputTokens": 0,
             "cacheCreationInputTokens": 0, "costUSD": 0.0},
        )  # fmt: skip
        m["inputTokens"] += int(t.get("input") or 0)
        m["outputTokens"] += int(t.get("output") or 0) + int(t.get("reasoning") or 0)
        m["cacheReadInputTokens"] += int(cache.get("read") or 0)
        m["cacheCreationInputTokens"] += int(cache.get("write") or 0)
        m["costUSD"] += float(part.get("cost") or 0)
        self.turnos += 1

    def coste(self) -> float:
        return round(sum(m["costUSD"] for m in self.por_modelo.values()), 6)


def eventos(salida: IO[str]) -> Iterator[dict[str, Any]]:
    for linea in salida:
        with contextlib.suppress(ValueError):
            ev = json.loads(linea)
            if isinstance(ev, dict):
                yield ev


# Ni el `opencode` personal ni lo propio de la bandeja (claves, datos): el runner añade con
# `--ocultar` las carpetas de su config y de sus datos, que cambian de una instalación a otra.
PROPIAS = ("opencode", "bandeja")
PROMPT_VIEJO_S = 24 * 3600  # un run no dura tanto: lo más viejo es de un adaptador muerto
PROMPT_MAX = 60_000  # más largo no cabe cómodo en argv (E2BIG): va en un fichero adjunto
LEER_FICHERO = (
    "Las instrucciones de la tarea están en el fichero adjunto, {ruta}: léelas y hazlas. Si solo "
    "te llega una parte, lee el resto de ese fichero hasta el final antes de empezar."
)
# `read` de OpenCode corta cada línea a partir de 2.000 caracteres (1.19.6): las largas se parten
# al escribir el fichero y se le dice al modelo cómo volver a unirlas.
LINEA_MAX = 900  # en puntos de código: un emoji cuenta como dos para OpenCode
LINEAS_PARTIDAS = (
    " Las líneas largas van partidas: si una acaba en «{marca}», sigue en la siguiente; únelas y "
    "quita esa marca, que no es parte del texto."
)


def _partir(mensaje: str) -> tuple[str, str]:
    """El mensaje con las líneas largas partidas, y la marca de los cortes («» si no hizo falta).
    La marca no está en el mensaje: unir por ella lo devuelve tal cual."""
    lineas = mensaje.split("\n")
    if all(len(x) <= LINEA_MAX for x in lineas):
        return mensaje, ""
    marca = "⤶"
    while marca in mensaje:
        marca += "⤶"
    partidas = (
        f"{marca}\n".join(x[i : i + LINEA_MAX] for i in range(0, max(len(x), 1), LINEA_MAX))
        for x in lineas
    )
    return "\n".join(partidas), marca


def argv_opencode(
    binario: str,
    ref: str,
    cwd: str,
    sesion: str | None,
    mensaje: str,
    adjunto: Path | None = None,
    esfuerzo: str = "",
) -> list[str]:
    """`opencode run` en JSON, en `cwd`, sin `--auto`: fuera de ella solo valen las
    carpetas de `config_permisos`; lo demás se rechaza."""
    if adjunto:
        marca = _partir(mensaje)[1]
        mensaje = i18n.t(LEER_FICHERO).format(ruta=adjunto)
        if marca:
            mensaje += i18n.t(LINEAS_PARTIDAS).format(marca=marca)
    return [
        binario,
        "run",
        "--format",
        "json",
        "--dir",
        cwd,
        "-m",
        ref,
        *(["--variant", esfuerzo] if esfuerzo else []),
        *(["--session", sesion] if sesion else []),
        *(["--file", str(adjunto)] if adjunto else []),
        "--",
        mensaje,
    ]


def adjuntar_si_largo(mensaje: str, estado: Path) -> Path | None:
    """Un prompt enorme se escribe en un fichero privado (0600) para no reventar argv.

    Cada uno en su carpeta: OpenCode adjunta solo el principio y el modelo lee el resto, así que
    el run abre esa carpeta y ninguna otra."""
    if len(mensaje.encode()) <= PROMPT_MAX:
        return None
    carpeta = estado / "prompts" / uuid.uuid4().hex
    carpeta.mkdir(parents=True, mode=0o700)
    ruta = carpeta / "mensaje.md"
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(_partir(mensaje)[0])
    return ruta


def _enlazar(real: Path, aislada: Path, salvo: Collection[str]) -> None:
    """Deja en `aislada` un enlace a cada cosa de `real` menos las de `salvo`: así `gh`, `git`,
    `uv`… del modelo ven su configuración de siempre aunque `opencode` use otro estado."""
    aislada.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        existentes = {h.name for h in real.iterdir()} if real.is_dir() else set()
    except OSError:
        existentes = set()
    for nombre in existentes - set(salvo):
        enlace = aislada / nombre
        if enlace.is_symlink() and Path(os.readlink(enlace)) == real / nombre:
            continue
        with contextlib.suppress(OSError):
            if enlace.is_symlink() or enlace.is_file():
                enlace.unlink()
            if not enlace.exists():
                enlace.symlink_to(real / nombre)
    for viejo in aislada.iterdir():
        if viejo.is_symlink() and (viejo.name not in existentes or viejo.name in salvo):
            viejo.unlink()


def config_locales(cadena: Sequence[str]) -> dict[str, Any]:
    """El `opencode.json` que enseña a OpenCode los proveedores locales: lo que sirven ahora (y lo
    que pide la cadena), para que dos runs a la vez escriban lo mismo."""
    proveedores: dict[str, Any] = {}
    for pid in opencode.LOCALES:
        ids = [opencode.partir(r)[1] for r in cadena if opencode.es_local(r)
               and opencode.partir(r)[0] == pid]  # fmt: skip
        with contextlib.suppress(OSError):
            ids += [m["id"] for m in opencode.modelos_locales(pid)]
        if ids:
            proveedores[pid] = {
                "npm": "@ai-sdk/openai-compatible",
                "name": opencode.nombre_proveedor(pid),
                "options": {"baseURL": opencode.url_local(pid)},
                "models": {i: {"name": i} for i in dict.fromkeys(ids)},
            }
    return {"$schema": "https://opencode.ai/config.json", "provider": proveedores}


def config_run(
    carpetas: Sequence[str],
    estado: Path,
    negadas: Sequence[str] = (),
    reglas: Path | None = None,
) -> dict[str, Any]:
    """La config de un run: sus permisos y, en `instructions`, el fichero con las reglas de la
    bandeja. OpenCode lo suma al `CLAUDE.md` del proyecto en cada turno, también en sus subagentes;
    en el mensaje se perderían al compactar la conversación."""
    config = config_permisos(carpetas, estado, negadas)
    return {**config, "instructions": [str(reglas)]} if reglas else config


def config_permisos(
    carpetas: Sequence[str], estado: Path, negadas: Sequence[str] = ()
) -> dict[str, Any]:
    """Las carpetas de trabajo de fuera del proyecto (worktrees, temporales, adjuntos…), para el
    agente y sus subagentes; el resto se niega.

    Se niega con `deny` porque lo que OpenCode deja en `ask` lo rechaza `opencode run` (no hay quien
    conteste) y eso corta al agente; un `deny` le llega al modelo como un error y sigue. No vale
    `continue_loop_on_deny`: apaga también el freno de las llamadas repetidas (`doom_loop`).

    `negadas` son órdenes de shell que no corren (git y gh, según los permisos del proyecto).
    OpenCode solo compara su texto: no ve lo que lance un script o un alias."""
    # Las que OpenCode abre de serie y el `*` cerraría. Falta a propósito la de skills de Claude:
    # el paquete no toca la carpeta de su sesión (`test_sin_credenciales`).
    propias = (
        estado / "data" / "opencode" / "tool-output",
        estado / "config" / "opencode" / "skills",
        Path.home() / ".agents" / "skills",
        Path(tempfile.gettempdir()) / "opencode",
    )
    rutas = dict.fromkeys(
        str(r) for c in (*propias, *map(Path, carpetas)) for r in (c, c.resolve())
    )
    return {
        "permission": {
            "external_directory": {"*": "deny", **{f"{r}/*": "allow" for r in rutas}},
            "read": {"*.env": "deny", "*.env.*": "deny", "*.env.example": "allow"},
            **({"bash": dict.fromkeys(negadas, "deny")} if negadas else {}),
        }
    }


def _escribir(carpeta: Path, nombre: str, texto: str) -> None:
    """Fichero privado (0600) y atómico: otro run puede estar leyéndolo."""
    carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=carpeta, prefix=f".{nombre}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texto)
    os.replace(tmp, carpeta / nombre)


def entorno(
    claves: dict[str, str],
    estado: Path,
    ocultar: Collection[str] = (),
    cadena: Sequence[str] = (),
    carpetas: Sequence[str] = (),
    negadas: Sequence[str] = (),
    reglas: Path | None = None,
) -> dict[str, str]:
    """El entorno de `opencode` (y de los comandos que lance el modelo).

    La clave va en el `auth.json` (0600) de su carpeta de estado, no en una variable: un `printenv`
    del modelo no la ve. Tampoco lleva `BANDEJA_OPENCODE_CLAVES` (el fichero con las claves). Las
    carpetas XDG de `opencode` son propias pero con enlaces a todo lo demás del usuario."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("OPENCODE_") and k != opencode.ENV_CLAVES
    }
    real_datos = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    real_config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    datos, config = estado / "data", estado / "config"
    estado.mkdir(parents=True, exist_ok=True, mode=0o700)
    propias = (*PROPIAS, *ocultar)
    _enlazar(real_datos, datos, propias)
    _enlazar(real_config, config, propias)
    _escribir(datos / "opencode", "auth.json", opencode.auth_json(claves))
    if any(opencode.es_local(r) for r in cadena):
        nueva = config_locales(cadena)
        previo: dict[str, Any] = {}
        with contextlib.suppress(OSError, ValueError):
            previo = _d(json.loads((config / "opencode" / "opencode.json").read_text("utf-8")))
        for pid, datos_pid in _d(previo.get("provider")).items():  # otro run lo puede estar usando
            suyo = nueva["provider"].setdefault(pid, datos_pid)
            suyo["models"] = {**_d(datos_pid.get("models")), **suyo["models"]}
        _escribir(config / "opencode", "opencode.json", json.dumps(nueva))
    env.update(
        XDG_DATA_HOME=str(datos),
        XDG_CONFIG_HOME=str(config),
        OPENCODE_DISABLE_AUTOUPDATE="1",
        # Por run, no en el `opencode.json` común: cada uno lleva las suyas.
        OPENCODE_CONFIG_CONTENT=json.dumps(config_run(carpetas, estado, negadas, reglas)),
    )
    if any(opencode.es_local(r) for r in cadena):  # lo de este equipo, nunca por un proxy
        previo_np = env.get("NO_PROXY") or env.get("no_proxy") or ""
        sin_proxy = ",".join(filter(None, [previo_np, "127.0.0.1,localhost,::1"]))
        env.update(NO_PROXY=sin_proxy, no_proxy=sin_proxy)
    return env


def intento(
    argv: list[str],
    env: dict[str, str],
    ref: str,
    cuenta: Cuenta,
    texto: list[str],
    apuntar: Callable[[dict[str, Any]], None],
) -> tuple[dict[str, Any] | None, str | None]:
    """Un `opencode run` con un modelo. Devuelve (error de OpenCode o None, id de su sesión)."""
    sesion: str | None = None
    error: dict[str, Any] | None = None
    proc = subprocess.Popen(
        argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        stdin=subprocess.DEVNULL,
    )  # fmt: skip
    assert proc.stdout is not None
    try:
        for ev in eventos(proc.stdout):
            sesion = str(ev.get("sessionID") or sesion or "") or None
            if ev.get("type") == "error":
                error = ev.get("error") if isinstance(ev.get("error"), dict) else {"name": "error"}
                continue
            part = _d(ev.get("part"))
            if ev.get("type") == "step_finish":
                cuenta.sumar(ref, part)
            elif ev.get("type") == "text" and part.get("text"):
                texto.append(str(part["text"]))
            for salida in traducir(ev, ref):
                apuntar(salida)
                emitir(salida)
    finally:
        with contextlib.suppress(Exception):
            proc.terminate()
        proc.wait(timeout=10)
    if error is None and proc.returncode not in (0, None):
        error = {
            "name": "UnknownError",
            "data": {"message": i18n.t("opencode salió con {0}").format(proc.returncode)},
        }
    return error, sesion


def claves_de(ruta: str | None) -> dict[str, str]:
    """Las claves de OpenCode del JSON de claves de la bandeja (`opencode.Claves`)."""
    return opencode.Claves(Path(ruta) if ruta else None).claves()


def resultado(
    texto: str, error: str | None, cuenta: Cuenta, sesion: str, segundos: float
) -> dict[str, Any]:
    return {
        "type": "result",
        "subtype": "error_during_execution" if error else "success",
        "is_error": bool(error),
        "result": error or texto,
        "session_id": sesion,
        "num_turns": cuenta.turnos,
        "duration_ms": int(segundos * 1000),
        "total_cost_usd": cuenta.coste(),
        "modelUsage": cuenta.por_modelo,
        "permission_denials": [],
    }


def motor_de_sesion(estado: Path, session_id: str) -> str | None:
    """El motor con el que se quedó la conversación (`opencode`, `codex`) o None."""
    with contextlib.suppress(OSError):
        motor = (estado / "sesiones" / f"{session_id}.motor").read_text(encoding="utf-8").strip()
        return motor or None
    return None


CONTEXTO_MAX = 20_000
PREVIO = (
    "Esta conversación venía de otro modelo. Esto es lo que ya se habló y se hizo (no lo repitas "
    "sin comprobar antes cómo está):\n\n{contexto}\n\nMensaje nuevo:\n{mensaje}"
)
PARADO_A_MEDIAS = (
    "{motivo}. Ya había hecho parte del trabajo, así que no lo relanzo en otro modelo para no "
    "repetirlo: pulsa «Seguir con {nombre}» o escribe otro mensaje."
)


def _sesiones(estado: Path, session_id: str, que: str) -> Path:
    return estado / "sesiones" / f"{session_id}.{que}"


def contexto_de(estado: Path, session_id: str) -> str:
    """Lo hablado y hecho en una conversación de Codex u OpenCode (lo último), o vacío."""
    with contextlib.suppress(OSError):
        ruta = _sesiones(estado, session_id, "contexto")
        return ruta.read_text(encoding="utf-8")[-CONTEXTO_MAX:].strip()
    return ""


def olvidar(estado: Path, session_id: str) -> None:
    """La conversación deja su motor: fuera los ids de sus sesiones y su marca."""
    for que in ("motor", "ultimo", "codex", "txt"):
        _sesiones(estado, session_id, que).unlink(missing_ok=True)


def _apuntar(estado: Path, session_id: str, linea: str) -> None:
    """Una línea al contexto, en cuanto pasa: si se para el run a mitad, ya está escrita."""
    ruta = _sesiones(estado, session_id, "contexto")
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(ruta, "a", encoding="utf-8") as f:
        f.write(linea + "\n")


def _hecho(salida: dict[str, Any]) -> str | None:
    """La línea de contexto de un evento traducido: una herramienta o un texto."""
    if salida.get("type") != "assistant":
        return None
    bloque = salida["message"]["content"][0]
    if bloque["type"] == "text":
        return f"Respuesta: {str(bloque['text'])[:2000]}"
    e = _d(bloque.get("input"))
    dato = e.get("command") or e.get("file_path") or json.dumps(e, ensure_ascii=False)
    return f"Hecho: {bloque['name']} {str(dato)[:300]}"


def nombre_de(ref: str) -> str:
    proveedor, _, ident = ref.partition("/")
    if ref == codex.POR_DEFECTO:
        return "Codex"
    cortos = {"codex": "Codex", "opencode-go": "Go", "opencode": "Zen"}
    return f"{ident} ({cortos.get(proveedor) or opencode.nombre_proveedor(proveedor)})"


def _guardar(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    ruta.write_text(texto, encoding="utf-8")


def _fichero_reglas(estado: Path, session_id: str, texto: str) -> Path | None:
    """Las reglas del run en un fichero privado de su conversación, al día en cada mensaje."""
    if not texto:
        return None
    _escribir(estado / "reglas", f"{session_id}.md", texto)
    return estado / "reglas" / f"{session_id}.md"


def _hilo(estado: Path, session_id: str, motor: str) -> Path:
    """El fichero con el id de la sesión de ese motor."""
    return estado / "sesiones" / f"{session_id}.{'codex' if motor == 'codex' else 'txt'}"


def _fallo_opencode(
    error: dict[str, Any], ref: str, cadena: Sequence[str], claves: dict[str, str]
) -> tuple[opencode.Fallo, datetime, list[str]]:
    """Qué pasó, hasta cuándo apartar y qué modelos."""
    fallo = opencode.clasificar(error)
    ahora = opencode._ahora()
    if fallo.tipo == "limite" and opencode.partir(ref)[0] == "opencode-go":
        hasta = opencode.hasta_del_limite(_uso_go(claves.get("opencode-go")), ahora)
    else:
        hasta = ahora + timedelta(seconds=_pausa(fallo))
    suyos = [r for r in cadena if opencode.es_opencode(r)]
    return fallo, hasta, opencode.a_apartar(fallo, ref, suyos)


def _fallo_codex(
    error: str, ref: str, cadena: Sequence[str]
) -> tuple[opencode.Fallo, datetime, list[str]]:
    """Como el de OpenCode. El límite y la sesión son de la suscripción: caen todos sus modelos."""
    fallo = codex.clasificar(error)
    ahora = opencode._ahora()
    hasta = (
        codex.hasta_del_limite(error, ahora)
        if fallo.tipo == "limite"
        else ahora + timedelta(seconds=_pausa(fallo))
    )
    todos = fallo.tipo in ("limite", "clave")
    return fallo, hasta, [r for r in cadena if codex.es_codex(r)] if todos else [ref]


def _pausa(fallo: opencode.Fallo) -> int:
    return {
        "limite": opencode.PAUSA_LIMITE_S,
        "saldo": opencode.PAUSA_SALDO_S,
        "clave": opencode.PAUSA_CLAVE_S,
        "modelo": opencode.PAUSA_MODELO_S,
        "pasajero": opencode.PAUSA_PASAJERO_S,
    }.get(fallo.tipo, opencode.PAUSA_OTRO_S)


def correr(
    mensaje: str,
    *,
    session_id: str,
    cadena: Sequence[str],
    estado: Path,
    cwd: str,
    claves: dict[str, str],
    binario: str | None = None,
    ocultar: Collection[str] = (),
    negar: Sequence[str] = (),
    temporal: str | None = None,
    solo_lectura: bool = False,
    leer: Sequence[str] = (),
    esfuerzo: Mapping[str, str] | None = None,
    carpetas: Sequence[str] = (),
    negadas: Sequence[str] = (),
    reglas: Mapping[str, str] | None = None,
    visuales: str = "",
) -> dict[str, Any]:
    t0 = time.monotonic()
    agotados = opencode.Agotados(estado / "agotados.json")
    codex.liberar_tras_login(agotados)
    # Con uno local delante, la conversación vuelve a él: no se ofrece seguir con otro.
    vuelve_al_local = opencode.es_local(next(iter(cadena), ""))
    fijado = motor_de_sesion(estado, session_id)
    if fijado:  # primero los de su motor; los demás, por si no queda ninguno libre
        cadena = sorted(cadena, key=lambda r: codex.motor_de(r) != fijado)
    previo = contexto_de(estado, session_id)
    _apuntar(estado, session_id, f"Usuario: {mensaje[:4000]}")
    cuenta, texto = Cuenta(), list[str]()
    error_final: str | None = None
    usables = [r for r in cadena if codex.es_codex(r) or binario]
    con_clave = [p for p, c in claves.items() if c]
    con_codex = any(codex.es_codex(r) for r in cadena) and codex.estado()
    if con_codex and con_codex["sesion"]:
        con_clave.append(codex.PROVEEDOR)
    pendiente = list(opencode.disponibles(usables, agotados.activos(), con_clave=con_clave))
    sin_respuesta: tuple[str, str] | None = None  # motor y motivo, para contarlo
    if not pendiente:
        if con_codex and not con_codex["instalado"]:
            error_final = i18n.t(codex.NO_INSTALADO)
            sin_respuesta = ("codex", "sin_instalar")
        elif con_codex and not con_codex["sesion"]:
            error_final = i18n.t(codex.SIN_SESION)
            sin_respuesta = ("codex", "sin_sesion")
        elif not binario and any(opencode.es_opencode(r) for r in cadena):
            error_final = "OpenCode no está instalado en el PC (npm i -g opencode-ai)."
            sin_respuesta = ("otro", "sin_instalar")
        else:
            solo_oc = all(opencode.es_opencode(r) for r in cadena)
            error_final = (
                i18n.t(
                    "Todos los modelos de OpenCode de la cadena están agotados o sin clave. "
                    "Para seguir con Claude, abre una conversación nueva."
                )
                if solo_oc
                else i18n.t(
                    "Todos los modelos de la cadena están agotados o sin clave. "
                    "Para seguir con Claude, abre una conversación nueva."
                )
            )
            # Apartados por un fallo anterior: se cuenta por lo que fue, no siempre como límite.
            antes = {
                str(d["motivo"]).partition(":")[0]
                for ref, d in agotados.activos().items()
                if ref in usables
            }
            motivo_antes = next(
                (m for t, m in _MOTIVO_DE_FALLO.items() if t in antes),
                None if antes else "sin_sesion",  # ninguno apartado: falta la clave
            )
            if motivo_antes:
                sin_respuesta = ("otro" if solo_oc else "codex", motivo_antes)
    for viejo in (estado / "prompts").glob("*"):  # de un run muerto con SIGKILL
        with contextlib.suppress(OSError):  # solo los viejos: otro run en marcha usa los suyos
            if time.time() - viejo.stat().st_mtime > PROMPT_VIEJO_S:
                if viejo.is_dir():
                    shutil.rmtree(viejo)
                else:  # de una versión anterior
                    viejo.unlink()
    env: dict[str, str] = {}
    probados: set[str] = set()  # motores que en este run ya tienen el mensaje en su historial
    motivo = ""
    motor = ""  # el último que se probó
    seguir: dict[str, str] | None = None
    hechos: list[str] = []

    def apuntar(salida: dict[str, Any]) -> None:
        if linea := _hecho(salida):
            hechos.append(linea)
            _apuntar(estado, session_id, linea)

    def emitir_codex(salida: dict[str, Any]) -> None:
        apuntar(salida)
        emitir(salida)

    # El runner da el temporal y lo borra él (parado, este proceso no llega a hacerlo).
    with (
        contextlib.nullcontext(temporal)
        if temporal
        else tempfile.TemporaryDirectory(prefix="bandeja-codex-")
    ) as propio:
        while pendiente and error_final is None:
            ref = pendiente.pop(0)
            motor = codex.motor_de(ref)
            if apagado := _local_no_disponible(ref):
                if pendiente:
                    emitir_aviso(i18n.t("{0} Sigo con {1}.").format(apagado, pendiente[0]))
                else:
                    error_final = apagado
                continue
            fichero = _hilo(estado, session_id, motor)
            sesion = fichero.read_text(encoding="utf-8").strip() if fichero.is_file() else None
            marca = _sesiones(estado, session_id, "ultimo")
            ultimo = marca.read_text(encoding="utf-8") if marca.is_file() else None
            if motor in probados and sesion:
                prompt = i18n.t(CONTINUAR).format(motivo=motivo)
            elif previo and (ultimo != motor or not sesion):  # no ve lo anterior: se le cuenta
                prompt = i18n.t(PREVIO).format(contexto=previo, mensaje=mensaje)
            else:
                prompt = mensaje
            _guardar(marca, motor)
            texto.clear()
            hechos.clear()
            if motor == "codex":
                error_codex, nueva = codex_adapter.intento(
                    codex_adapter.argv_codex(
                        codex.binario() or codex.BIN, ref, sesion, negar, propio, solo_lectura,
                        (cwd, *leer), (esfuerzo or {}).get(ref, ""),
                        (reglas or {}).get("codex", ""),
                    ),
                    cwd, prompt, ref, emitir=emitir_codex, sumar=cuenta.sumar, texto=texto,
                    carpeta=estado / "sesiones", al_hilo=partial(_guardar, fichero),
                    almacen=Visuales(Path(visuales), ()) if visuales else None,
                )  # fmt: skip
                fallido = _fallo_codex(error_codex, ref, cadena) if error_codex else None
            else:
                assert binario is not None
                suyas = _fichero_reglas(estado, session_id, (reglas or {}).get("opencode", ""))
                env = env or entorno(claves, estado, ocultar, cadena, carpetas, negadas, suyas)
                adjunto = adjuntar_si_largo(prompt, estado)
                env_intento = env
                if adjunto:  # la carpeta de este mensaje, solo para este intento
                    config = config_run([*carpetas, str(adjunto.parent)], estado, negadas, suyas)
                    env_intento = {**env, "OPENCODE_CONFIG_CONTENT": json.dumps(config)}
                try:
                    argv = argv_opencode(binario, ref, cwd, sesion, prompt, adjunto,
                                         (esfuerzo or {}).get(ref, ""))  # fmt: skip
                    error, nueva = intento(argv, env_intento, ref, cuenta, texto, apuntar)
                finally:
                    if adjunto:
                        shutil.rmtree(adjunto.parent, ignore_errors=True)
                fallido = _fallo_opencode(error, ref, cadena, claves) if error is not None else None
            probados.add(motor)
            if nueva:
                _guardar(fichero, nueva)
            if fallido is None:
                _guardar(_sesiones(estado, session_id, "motor"), motor)
                break
            fallo, hasta, apartar = fallido
            motivo = fallo.tipo
            local = opencode.es_local(ref)  # nada que apartar: no hay cuota ni saldo que esperar
            razon = f"{_nombre_local(ref)} falló: {fallo.motivo}" if local else fallo.motivo
            clave = _motivo_contado(fallo)  # un modelo local es cosa del equipo
            quien = "codex" if motor == "codex" else "otro"
            sin_respuesta = (quien, clave) if clave and not local else None
            if not local:
                agotados.marcar(apartar, hasta, f"{fallo.tipo}: {fallo.motivo}")
            pendiente = [r for r in pendiente if r not in apartar]
            mismo = bool(pendiente) and codex.motor_de(pendiente[0]) == motor and bool(nueva)
            a_medias = bool(hechos) and not mismo
            if a_medias and not (local or vuelve_al_local):
                otro = pendiente[0] if pendiente else "claude"
                seguir = {
                    "modelo": otro,
                    "nombre": nombre_de(otro) if pendiente else "Claude",
                }
                error_final = i18n.t(PARADO_A_MEDIAS).format(
                    motivo=razon.rstrip("."), nombre=seguir["nombre"]
                )
            elif a_medias or (local and not pendiente):
                error_final = razon
            elif pendiente:
                if local:
                    emitir_aviso(i18n.t("{0}. Sigo con {1}.").format(razon, pendiente[0]))
                else:
                    emitir_aviso(
                        i18n.t("{0} no pudo seguir ({1}); sigo con {2}.").format(
                            ref, fallo.tipo, pendiente[0]
                        )
                    )
            elif motor == "codex":
                error_final = fallo.motivo
            elif fallo.tipo == "clave":
                error_final = i18n.t(
                    "La clave de OpenCode no vale: {0} Renuévala en Ajustes."
                ).format(fallo.motivo)
            else:
                error_final = i18n.t(
                    "Se acabaron los modelos de OpenCode de la cadena (último: {0}, {1})"
                ).format(ref, fallo.motivo)
    final = ("\n\n" if motor == "codex" else "").join(texto).strip()
    res = resultado(final, error_final, cuenta, session_id, time.monotonic() - t0)
    if error_final is not None:
        res["fallo"] = list(sin_respuesta) if sin_respuesta else None
    return {**res, "seguir": seguir} if seguir else res


_MOTIVO_DE_FALLO = {
    "limite": "limite",
    "saldo": "limite",
    "clave": "sin_sesion",
    "pasajero": "saturado",
}


def _motivo_contado(fallo: opencode.Fallo) -> str | None:
    """El motivo de la lista cerrada. `otro` es un cajón de sastre: solo es fallo nuestro si el
    proceso salió sin decir nada."""
    if fallo.tipo != "otro":
        return _MOTIVO_DE_FALLO.get(fallo.tipo)
    if fallo.estado is not None and fallo.estado >= 500:
        return "saturado"
    mudo = re.match(r"(codex|opencode) salió con ", fallo.motivo) is not None
    return errores.motivo_sin_respuesta(fallo.motivo, contesto=not mudo)


def _nombre_local(ref: str) -> str:
    pid, modelo = opencode.partir(ref)
    return f"{modelo} ({opencode.nombre_proveedor(pid)})"


def _local_no_disponible(ref: str) -> str | None:
    """Por qué un modelo local no se puede usar ahora; None si sí (o si no es local)."""
    if not opencode.es_local(ref):
        return None
    pid, _ = opencode.partir(ref)
    nombre = opencode.nombre_proveedor(pid)
    try:
        servidos = {m["ref"] for m in opencode.modelos_locales(pid)}
    except OSError as exc:
        return i18n.t("{0}. Ábrelo y vuelve a enviar.").format(exc)
    if ref not in servidos:
        return i18n.t("{0} ya no sirve {1}. Cárgalo o elige otro modelo.").format(
            nombre, opencode.partir(ref)[1]
        )
    return None


def emitir_aviso(texto: str) -> None:
    emitir(
        {
            "type": "stream_event",
            "event": {
                "type": "content_block_delta",
                "delta": {"type": "text_delta", "text": f"\n_{texto}_\n"},
            },
        }
    )


def _uso_go(clave: str | None) -> dict[str, Any] | None:
    if not clave:
        return None
    with contextlib.suppress(ValueError):
        return opencode.uso_go(clave)
    return None


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="opencode_adapter")
    p.add_argument("--session-id", required=True)
    p.add_argument("--cadena", required=True, help=i18n.t("modelos separados por comas"))
    p.add_argument("--estado", required=True, type=Path)
    p.add_argument("--dir", required=True)
    p.add_argument("--ocultar", default="", help="carpetas de datos y config que no se enlazan")
    p.add_argument("--negar", action="append", default=[], help="rutas que Codex no puede leer")
    p.add_argument("--temporal", help="el TMPDIR de los comandos de Codex")
    p.add_argument("--leer", action="append", default=[], help="lo que se lee sin proyecto")
    p.add_argument(
        "--carpeta",
        action="append",
        default=[],
        help=i18n.t("carpeta de trabajo extra de OpenCode"),
    )
    p.add_argument(
        "--negar-orden", action="append", default=[], help=i18n.t("órdenes que OpenCode niega")
    )
    p.add_argument("--visuales", default="", help=i18n.t("donde se guarda lo que se enseña"))
    p.add_argument("--solo-lectura", action="store_true", help="conversación sin proyecto")
    p.add_argument("--esfuerzo", action="append", default=[], help="modelo=nivel")
    p.add_argument("--reglas", action="append", default=[], help="motor=texto")
    a = p.parse_args(argv)
    cadena = [r for r in a.cadena.split(",") if r]
    linea = sys.stdin.readline()
    try:
        entrada = json.loads(linea)
        mensaje = entrada["message"]["content"]
        if isinstance(mensaje, list):
            mensaje = "\n".join(str(b.get("text", "")) for b in mensaje if isinstance(b, dict))
    except (ValueError, KeyError, TypeError):
        emitir(resultado("", i18n.t("mensaje de entrada no válido"), Cuenta(), a.session_id, 0))
        return 1
    emitir(
        {
            "type": "system",
            "subtype": "init",
            "session_id": a.session_id,
            "model": cadena[0] if cadena else "",
            "cwd": a.dir,
        }
    )
    res = correr(
        str(mensaje), session_id=a.session_id, cadena=cadena, estado=a.estado, cwd=a.dir,
        claves=claves_de(os.environ.get(opencode.ENV_CLAVES)), binario=opencode.binario(),
        ocultar=[n for n in a.ocultar.split(",") if n], negar=a.negar, temporal=a.temporal,
        solo_lectura=a.solo_lectura,
        leer=a.leer, esfuerzo=dict(x.rsplit("=", 1) for x in a.esfuerzo if "=" in x),
        carpetas=a.carpeta, negadas=a.negar_orden,
        reglas=dict(x.split("=", 1) for x in a.reglas if "=" in x),
        visuales=a.visuales,
    )  # fmt: skip
    emitir(res)
    return 1 if res["is_error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
