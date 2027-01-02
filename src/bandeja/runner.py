"""Runner del núcleo: lanza `claude -p` por mensaje, retomando la sesión.

No hay sesiones abiertas: cada mensaje abre `claude -p` con
`--session-id` (la primera vez) o `--resume` (después), en la carpeta del proyecto, y se cierra al
acabar. Una sesión ejecuta un mensaje a la vez; los demás esperan en su cola. Cada run guarda
tokens por modelo, segundos y resultado (principio 5). Entra como entre el usuario en Claude Code
(sesión o clave de API; `quitar_claves_api` las quita) y nunca usa `bypassPermissions`.

El run sobrevive a un reinicio del núcleo. `claude` escribe su stream-json en un fichero
propio (`runs_dir/<run>.jsonl`) y el Runner lo sigue; con systemd, cada run va en su propio
scope (`bandeja-run-<run>.scope`), fuera del cgroup del servicio. Al arrancar, `recover()`
readopta los vivos.

El prompt entra por stdin en stream-json y stdin sigue abierto mientras dura el run. Lo que
el usuario escribe mientras Claude trabaja entra en ese mismo proceso y en el momento, como «enviar
ya» (Ctrl+Enter) en Claude Code: el comando o subagente que corría pasa a segundo plano y sigue; si
solo estaba escribiendo, deja de escribir y lee el mensaje (`mensaje_stdin`, `ya`).
Cuando `claude` lo repite (`--replay-user-messages`),
el run en curso se cierra y sigue el del mensaje nuevo, con el mismo proceso y el mismo log
(`logDesde` marca dónde empieza). stdin se cierra tras el último `result` sin mensajes pendientes.
Va por una FIFO (`runs_dir/<run>.in`, `entrada_viva`): tras un reinicio se le sigue escribiendo.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import fcntl
import glob
import itertools
import json
import logging
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Callable, Collection, Coroutine, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from bandeja import (
    areas,
    brevedad,
    codex,
    concurrencia,
    entrada_viva,
    errores,
    git_proyectos,
    guardas,
    i18n,
    modelos,
    opencode,
    opencode_adapter,
    plataforma_mcp,
    proyecto_nuevo,
    proyectos,
    renovacion,
    solo_carpeta,
    telemetria,
    titulos,
    versiones,
)
from bandeja.acumulado import contiene, restaurado
from bandeja.acumulado import restar as _restar
from bandeja.acumulado import sumar as _sumar
from bandeja.adjuntos import Adjuntos, bloque
from bandeja.bases import Bases
from bandeja.bloqueo_pc import NOMBRE_COMPLETO as BLOQUEO_PC
from bandeja.config import (
    Config,
    carpetas_reales,
    guardar_efectiva,
    modelo_para,
    nombre_efectiva,
)
from bandeja.contexto import Contexto
from bandeja.entorno import quitar_claves_api, scrubbed_env
from bandeja.esperas import (
    ORIGENES_SOLA,
    PENDIENTES_MAX,
    ids_pendientes,
    no_cierra,
    origen_de,
    pendiente_de,
    pendiente_sin,
)
from bandeja.extensiones import (
    GASTOS_SUELTOS,
    LIMITE_PROYECTO,
    Escucha,
    PaqueteClaude,
    Registro,
)
from bandeja.hilo import EN_MARCHA, Pasos
from bandeja.imaginar import NOMBRE_COMPLETO as IMAGINAR
from bandeja.mcp_bandeja import ENV_CONFIG, ENV_DB, ENV_SESION, ENV_SOLO
from bandeja.pedir_permiso import NOMBRE_COMPLETO as PEDIR_PERMISO
from bandeja.permisos import (
    carpetas_escribibles,
    ordenes_git_denegadas,
    reglas_nucleo,
    secretos_deny,
    secretos_rutas,
)
from bandeja.preguntas import NOMBRE_COMPLETO as PREGUNTAR
from bandeja.preguntas import SERVIDOR as SERVIDOR_MCP
from bandeja.proyecto_nuevo import desde_chat, quitar_chat
from bandeja.reparto import Reparto
from bandeja.store import Doc, Store, VersionConflict
from bandeja.uso import registrar as registrar_uso
from bandeja.visuales import ENV_RAICES as ENV_RAICES_VISUALES
from bandeja.visuales import NOMBRE_COMPLETO as MOSTRAR
from bandeja.visuales import entorno as entorno_visuales

log = logging.getLogger(__name__)
SIN_CONFIG_EFECTIVA = "error del núcleo: no se pudo escribir la config efectiva de Scroll Builder"
NO_INSTALADO = "Claude Code no está instalado o no tiene sesión iniciada en el PC"
REINICIO = "reinicio del núcleo"  # el run que un reinicio dejó sin acabar
RESULTADO_MAX = 2000
POLL_S = 0.2  # cada cuánto se mira si el log del run ha crecido
PROFUNDIDAD = 2  # sesión → persona → ayudante
ESPERA_MUERTE_S = 10
# Al retomar una sesión que dejó subagentes en segundo plano, `claude` avisa de que se cortaron y
# cierra un `result` vacío sin turnos; el turno de verdad empieza después con otro `init`. Si en
# este rato no empieza, el vacío era la respuesta.
ESPERA_ESCRIBIR_S = 2.0  # tope para meter un mensaje en la entrada de `claude`
ESPERA_TURNO_S = 30
# Cada cuánto despierta la lectura del log aunque no llegue nada: mira si la sesión lleva demasiado
# sin escribir y si un comando de fondo sigue sacando salida.
LATIDO_S = 15.0
_LATIDO = (-1, b"")  # lo que da `_con_latido` cuando no llegó ninguna línea
# Lo que recibe una sesión que un reinicio del PC cortó a mitad: como escribir «continue» en Claude
# Code. `origen` lo distingue de un mensaje del usuario.
CONTINUAR = "continue"
AVISO_CONTINUAR = "continue (automático: el PC se reinició a mitad de la respuesta)"
# El mensaje del botón «Reanudar» de las tareas de fondo que se cortaron.
REANUDAR = (
    "Se cortaron tareas en segundo plano antes de terminar: {lista}. Vuelve a lanzar lo que "
    "siga haciendo falta y espera a que termine antes de responder."
)
# El botón «Reanudar» de un comando de fondo (finito) que se cortó por tardar demasiado.
REANUDAR_COMANDO = (
    "Se cortó un comando en segundo plano: {lista}. Si aún hace falta su resultado, vuelve a "
    "lanzarlo en segundo plano y consulta su salida de vez en cuando; no lo esperes en primer "
    "plano."
)
# El botón «Reanudar» de una sesión que se cortó sola (error, sin actividad, sin resultado).
SIN_ACTIVIDAD = (
    "Sin actividad desde {hora}: la sesión no avanzaba y se cortó. Pulsa «Reanudar» para seguir."
)
REANUDAR_SESION = (
    "La sesión se cortó antes de terminar ({motivo}). Continúa donde lo dejaste: mira lo que ya "
    "está hecho y sigue con lo que falte."
)
# Reanudación automática: errores en los que reintentar solo gasta intentos (el login caducó; lo
# resuelve la persona, no un «continue»). Los límites de uso los reconoce `_es_limite`.
_NO_AUTO_REANUDAR = (
    "authenticate",
    "login",
    "invalid api key",
    "not logged in",
)
# Sesiones que otro proceso del núcleo recupera abriendo una nueva (lanzador, revisión, juez) y las
# que la persona ocultó: la reanudación automática no las toca.
_NO_AUTO_CAMPOS = ("launcher", "review", "juez", "juezRetro", "hiddenAt")
ESPERA_AUTO_MAX_S = (
    300.0  # tope de la espera entre intentos: siempre por debajo de cualquier gracia
)
RECIENTE_REANUDAR_H = 2  # al arrancar, solo se reanudan los cortes de las últimas horas
AVISO_AUTO_REANUDAR = "Reanudada sola (intento {n} de {max}): la sesión se había cortado."
# Mientras Claude escribe, la conversación sube en la lista del chat, pero la sesión se
# escribe como mucho una vez por minuto: cada escritura es un cambio que repinta la web.
LATIDO_LISTA_S = 60
ESPERA_PARAR_S = 3  # tras SIGTERM, lo que tiene `claude` para cerrar antes del SIGKILL
EN_CURSO_MAX = 2000  # eventos del run en curso que se repiten a quien entra tarde
_CUENTAN = frozenset({"tool", "tool_result", "agent"})  # eventos que cambian los subagentes
AVISO_DIRECTO = "\n… (directo recortado: al acabar, el historial guardado está completo)"
# Texto fijo del servidor (nunca del usuario) que va en cada run: varias conversaciones trabajan a
# la vez sobre los mismos repos (cada conversación, su propio worktree).
REGLA_RAMA = (
    "Trabaja en tu propia rama y worktree: antes de editar, `git worktree add "
    "../_worktrees/<rama> -b <rama> origin/main` desde la raíz del repo y trabaja dentro. No "
    "cambies de rama ni dejes cambios en la carpeta principal, que comparten todas las sesiones. "
    "Los plugins de Scroll Builder aparte: `bandeja plugin nuevo`, sin git."
)
# Sin remoto no hay `origin/main` del que partir; y sin git, ni ramas.
REGLA_SIN_REMOTO = (
    "Este proyecto no tiene remoto: antes de editar, `git worktree add ../_worktrees/<rama> "
    "-b <rama> HEAD` desde la raíz del repo y trabaja dentro; al acabar, di que el cambio está "
    "en esa rama. No intentes `fetch`, subir ni abrir un PR. No cambies de rama ni dejes cambios "
    "en la carpeta principal, que comparten todas las sesiones."
)
REGLA_SIN_GIT = (
    "Esta carpeta no usa git y quien la usa quizá no programa: trabaja directamente en ella, sin "
    "`git init`, ramas ni worktrees. La app guarda sola una versión antes y después de cada turno; "
    "si piden volver atrás, `bandeja versiones volver ayer` (o `hoy`; `bandeja versiones lista`)."
)
# En su lugar, en la carpeta de los plugins propios (`proyectos.carpeta_plugins`): no es un repo
# y quien la usa quizá no programa.
REGLA_CARPETA_PLUGINS = (
    "Esta carpeta guarda los plugins de Scroll Builder de la persona, que quizá no sabe programar. "
    "Crea cada uno con `bandeja plugin nuevo <id>` (queda en `~/scrollbuilder-plugins/<id>`), "
    "sin git, ramas ni worktrees. Al terminar di solo qué hace y dónde abrirlo, sin rutas ni "
    "jerga técnica."
)
# Con cualquier motor: sin esto, un modelo que no fuera Claude editaba, pasaba los tests y paraba.
REGLA_ENTREGA = (
    "Un cambio de código no está terminado porque funcione en tu carpeta. Sigue, sin que te lo "
    "pidan, el proceso de entrega que digan las instrucciones del proyecto (`CLAUDE.md`, "
    "`AGENTS.md`, `CONTRIBUTING.md`) hasta su último paso, también revisión, fusión y despliegue "
    "si los pide y tus permisos lo dejan, salvo que el usuario diga otra cosa. Si el proyecto no "
    "dice cómo se entrega, déjalo en un commit de tu rama. Si te quedas antes del final, la "
    "primera línea de tu respuesta dice que aún no está en producción y qué falta."
)
# La sandbox de Codex no deja escribir en `.git` ni salir a la red (`codex_adapter`).
REGLA_CODEX_SIN_GIT = (
    "Aquí no puedes escribir en git ni usar la red: deja los cambios en la carpeta, sin commit. Si "
    "has cambiado código, la primera línea de tu respuesta dice que aún no está en producción y "
    "que falta subirlo (rama, PR, revisión, fusión y despliegue, lo que pida el proyecto)."
)
# En `claude -p` nadie contesta `AskUserQuestion`; la bandeja ofrece su propia herramienta.
REGLA_PREGUNTAS = (
    "Pregunta al usuario solo lo que es suyo (legal, irreversible, estrategia o un gusto que "
    f"pidió decidir), una vez y con {PREGUNTAR} (le salen botones; no uses AskUserQuestion), "
    "con la opción recomendada primera y marcada « (Recomendada)». Nunca para aprobar planes o "
    "diseños. Antes haz todo lo reversible que no dependa de la respuesta; después, termina el "
    "turno solo si lo que queda depende de ella."
)
# Una acción bloqueada por permisos no la puede aprobar nadie en `claude -p`.
REGLA_PERMISOS = (
    "Si los permisos bloquean una acción que necesitas y no hay una vía razonable sin ella, pídela "
    f"UNA vez con {PEDIR_PERMISO}, con la regla más estrecha posible, y termina el turno: si el "
    "usuario la concede, se te reanuda con ella activa. Nunca para algo que ya has rodeado ni para "
    "levantar una denegación explícita (esas no se conceden)."
)
# Un PR o una tarea que se quedaba parada por algo que solo el usuario puede hacer en su PC acababa
# en una línea del informe final que nadie leía: ahora es un aviso propio de la bandeja.
REGLA_BLOQUEO_PC = (
    "Si algo no se puede terminar porque falta lo que solo el usuario puede hacer en su PC (un "
    "`sudo`, iniciar sesión, una clave que solo está ahí, enchufar o reiniciar algo), avísale UNA "
    f"vez con {BLOQUEO_PC} (le sale como «Acción en tu PC») y los pasos exactos, con todo lo "
    "demás ya hecho. Un comando o un paso suyo escrito solo en tu respuesta no le sale en el Feed: "
    "úsala también si es opcional, y otra vez si cambia o hay que pedirlo de nuevo. Un permiso de "
    f"Claude Code no es esto: va con {PEDIR_PERMISO}."
)
# El usuario juzga lo visual desde la bandeja (móvil y PC): se le enseña, no se le da la
# ruta.
REGLA_VISUALES = (
    "Lo que el usuario deba ver (demo, captura, imagen, HTML, PDF o vídeo) enséñaselo con "
    f"{MOSTRAR}, no con la ruta: de una web o una demo, una captura; un HTML autocontenido, tal "
    "cual. Un subagente también puede usarla; si no la tiene, pone la ruta en su informe."
) + " Un proceso de varias pantallas se entrega como `recorrido`, con sus capturas."
# Solo si hay un proveedor de imágenes (`Extension.proveedores`, capacidad `imagen`).
REGLA_IMAGINAR = (
    "Antes de construir algo visual, nunca después, enseña una imagen concepto con "
    f"{IMAGINAR} y, si hay que elegir, ponlas como `image` en las opciones de "
    "la pregunta."
)
# Un «sigo trabajando» con trabajo de fondo se quedaba en nada: el runner
# cortaba al primer `result`. Espera a las tareas de fondo, con tope
# (`espera_fondo_s`).
REGLA_SEGUNDO_PLANO = (
    "Cuando acaba una tarea en segundo plano (subagente o comando) se te vuelve a llamar con su "
    "resultado. La espera tiene tope ({minutos} min para subagentes, {comandos} min sin salida si "
    "solo quedan comandos) y lo que siga vivo se corta: si tu respuesta depende de ello, espéralo "
    "en primer plano. No dejes un servidor de fondo para que lo vea el usuario."
)
# Desde esta versión, un mensaje «ya» no mata lo que corre: lo pasa a segundo plano
# (code.claude.com/docs/en/agent-sdk/typescript, `SDKUserMessage.priority`; 2.1.287 añade la web).
VERSION_YA = (2, 1, 287)
# Lo que el usuario escribe a mitad del trabajo le llega a Claude en el momento.
REGLA_EN_VIVO = (
    "El usuario puede escribirte mientras trabajas: contéstale en corto y sigue con lo que hacías, "
    "salvo que te pida parar o cambiar de plan. Lo que corría sigue de fondo, no lo "
    "relances; si afecta a un subagente, SendMessage."
)
# Una vez para todas las herramientas de arriba, en lugar de repetirlo en cada una.
REGLA_SUBAGENTE = (
    f"Un subagente no llama a {PREGUNTAR}, {PEDIR_PERMISO} ni {BLOQUEO_PC}: lo pone en su informe."
)
# Conversación sin proyecto (`scope` vacío): todo su prompt de sistema y sus herramientas.
PROMPT_LIGERA = (
    "Eres Claude, en un chat sin proyecto. Responde en el idioma del usuario, claro y breve. "
    "Puedes buscar en la web y leer los ficheros que adjunte; no tienes acceso a sus proyectos ni "
    "puedes ejecutar nada en su equipo. Si lo que pide lo necesita, dile que abra una conversación "
    "en ese proyecto. Para crear un plugin de Scroll Builder, dile que pulse «Crear uno» en la "
    "vista Plugins."
)
HERRAMIENTAS_LIGERA = ("WebSearch", "WebFetch", "Read")
# Con la app en inglés (ADR-045): las instrucciones, las herramientas y los mensajes automáticos
# siguen en español, y sin esto Claude contesta en español. En español no se añade nada.
REGLA_INGLES = (
    "LANGUAGE: this installation is in English. These instructions, the tool descriptions, the "
    "skills and the messages the app sends on its own are written in Spanish; that is not the "
    "user's language and must not change yours. Write everything the user reads in English: "
    "replies, progress notes, questions, option labels and descriptions, headers, titles, task "
    f"texts and notices. In {PREGUNTAR}, end the recommended option's label with « (Recommended)», "
    "not « (Recomendada)». If the user writes to you in another language, or asks for one, use "
    "that one instead."
)
# Para los otros motores: con la de arriba, DeepSeek contestaba en inglés a quien escribe español.
REGLA_IDIOMA_DEL_USUARIO = (
    "LANGUAGE: write everything the user reads, above all your final answer, in the language of "
    "the user's own message, whatever the language of these instructions, the code or the "
    "documents."
)


def regla_idioma() -> str:
    """La regla de idioma del system prompt; vacía con la app en español. Se lee en cada run: el
    idioma se cambia en Ajustes sin reiniciar."""
    return REGLA_INGLES if i18n.idioma() == "en" else ""


def reglas_codigo(repo: Path) -> tuple[str, ...]:
    """Cómo se trabaja y se entrega el código en esa carpeta, con cualquier motor que use git."""
    if proyectos.es_carpeta_plugins(repo):
        return (REGLA_CARPETA_PLUGINS,)
    # Sin git o sin remoto, su regla ya dice cómo se acaba: no hay nada que subir ni desplegar
    sin = {"sin-git": REGLA_SIN_GIT, "sin-remoto": REGLA_SIN_REMOTO}
    regla = sin.get(versiones.sin_remoto(repo) or "")
    return (regla,) if regla else (REGLA_RAMA, REGLA_ENTREGA)


def reglas_otros_motores(repo: Path | None, comunes: Sequence[str]) -> dict[str, str]:
    """Las reglas de un run que no es de Claude, por motor. `repo` es None sin proyecto.

    `comunes` son las de la persona y sus extensiones. Las líneas que nombran una herramienta MCP de
    la bandeja no van: estos motores no la tienen."""
    lineas = (
        "\n".join(x for x in r.splitlines() if "mcp__" not in x).strip() for r in comunes if r
    )
    suyas = [r for r in lineas if r]
    codigo: dict[str, tuple[str, ...]] = {"opencode": (), "codex": ()}
    if repo is not None:
        plugins = proyectos.es_carpeta_plugins(repo)
        codigo = {
            "opencode": reglas_codigo(repo),
            "codex": (REGLA_CARPETA_PLUGINS,) if plugins else (REGLA_CODEX_SIN_GIT,),
        }
    textos = {motor: [*de, *suyas] for motor, de in codigo.items()}
    return {m: "\n\n".join([*x, REGLA_IDIOMA_DEL_USUARIO]) for m, x in textos.items() if x}


_SIN_LOGIN = ("not logged in", "please run /login", "invalid api key", "please run claude login")
# Sin proyecto, la configuración de Claude Code no se carga (`--setting-sources ""`):
# una clave de API puesta allí no les llega. No se lee: se dice qué hacer.
AYUDA_SIN_PROYECTO = (
    "Si entras con una clave de API puesta en la configuración de Claude Code, las conversaciones "
    "sin proyecto no la cargan: define ANTHROPIC_API_KEY en el entorno de Scroll Builder y "
    "reinícialo, o usa una conversación con proyecto."
)
log = logging.getLogger("bandeja.runner")
SKILLS_PLUGIN = Path(__file__).resolve().parent / "skills_plugin"


def ahora_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@cache
def skills_propias() -> PaqueteClaude:
    """Las que trae Scroll Builder (`skills_plugin`), con lo que dice de ellas su cabecera."""
    nombre = nombre_plugin(SKILLS_PLUGIN) or "bandeja"
    skills = []
    for ruta in sorted((SKILLS_PLUGIN / "skills").glob("*/SKILL.md")):
        m = re.search(r"^description: (.+)$", ruta.read_text("utf-8"), re.M)
        skills.append((f"{nombre}:{ruta.parent.name}", m[1].strip() if m else ""))
    return PaqueteClaude(SKILLS_PLUGIN, skills, "Scroll Builder", logo="/static/icon.svg")


def pide_propia(prompt: str) -> bool:
    """¿El mensaje empieza por una skill de Scroll Builder («/bandeja:area-tech» o «/area-tech»)?"""
    m = re.match(r"\s*/([\w:-]+)(?=\s|$)", prompt)
    if m is None:
        return False
    return any(m[1] in (o, o.partition(":")[2]) for o in skills_propias().ordenes)


def nombre_plugin(plugin_dir: Path) -> str | None:
    """El `name` de `.claude-plugin/plugin.json`, o None si no hay manifiesto legible."""
    try:
        datos = json.loads((plugin_dir / ".claude-plugin" / "plugin.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    nombre = datos.get("name") if isinstance(datos, dict) else None
    return str(nombre) if nombre else None


def agente_para(cfg: Config, owner: str, area: str = "") -> str | None:
    """El agente del plugin para el rol (`web-cto` → `<plugin>:cto`), si el plugin lo tiene. El
    `area` explícita de la tarea manda sobre el sufijo del responsable.
    Sin `plugin_dir`, ninguno: la sesión va con el agente por defecto de Claude Code."""
    if cfg.plugin_dir is None:
        return None
    rol = owner.rsplit("-", 1)[-1]
    if area and areas.area_de_rol(owner) != area:
        rol = areas.rol_de(area)
    nombre = nombre_plugin(cfg.plugin_dir)
    if nombre and (cfg.plugin_dir / "agents" / f"{rol}.md").is_file():
        return f"{nombre}:{rol}"
    return None


def agente_vigente(cfg: Config, agente: str | None) -> str | None:
    """El agente guardado en una conversación, solo si el `plugin_dir` de hoy lo sigue teniendo:
    `claude` no arranca con un `--agent` que no encuentra, y una conversación abierta con un plugin
    que luego se quita o se cambia se quedaría sin poder seguir. Sin él va con el de serie."""
    if not agente or cfg.plugin_dir is None:
        return None
    nombre, _, rol = agente.partition(":")
    if nombre != nombre_plugin(cfg.plugin_dir):
        return None
    return agente if (cfg.plugin_dir / "agents" / f"{rol}.md").is_file() else None


def mcp_config(env: dict[str, str] | None = None) -> str:
    """`--mcp-config` de cada run: el servidor de la bandeja, con el Python del propio
    núcleo (su venv ya tiene `bandeja`) y el código en el PYTHONPATH por si no está instalado.
    `env`: lo que necesita además (dónde guardar los visuales)."""
    src = Path(__file__).resolve().parents[1]  # la carpeta que contiene el paquete `bandeja`
    servidor = {
        "command": sys.executable,
        "args": ["-P", "-m", "bandeja.mcp_bandeja"],  # -P: sin el cwd del run en sys.path
        "env": {"PYTHONPATH": str(src), **(env or {})},
    }
    return json.dumps({"mcpServers": {SERVIDOR_MCP: servidor}}, ensure_ascii=False)


# Lo único que se toma de `claude_settings`: quitar cosas del contexto. Ni hooks, ni entorno, ni
# nada que cambie lo que una sesión puede hacer.
AJUSTES_DE_CONTEXTO = ("skillOverrides", "disableClaudeAiConnectors", "enabledPlugins")


def ajustes_claude(ruta: Path | None, permisos: dict[str, Any]) -> dict[str, Any]:
    """El `--settings` de un run: los `permisos` de la bandeja y, si la config señala un
    `settings.json` (`claude_settings`), sus `AJUSTES_DE_CONTEXTO` y sus reglas `deny`: un
    fichero de recortes nunca amplía lo que una sesión puede hacer. Ilegible, se ignora."""
    if ruta is None or not ruta.is_file():
        return {"permissions": permisos}
    try:
        extra = json.loads(ruta.read_text(encoding="utf-8"))
        propias = extra.get("permissions") or {}
        deny = [str(r) for r in propias.get("deny") or []]
    except (OSError, ValueError, AttributeError, TypeError):
        log.warning("no se pudo leer %s: la sesión va sin esos ajustes", ruta)
        return {"permissions": permisos}
    junto = {**permisos, "deny": list(dict.fromkeys([*(permisos.get("deny") or []), *deny]))}
    return {**{k: extra[k] for k in AJUSTES_DE_CONTEXTO if k in extra}, "permissions": junto}


def argv_claude(
    *,
    session_id: str,
    resume: bool,
    model: str,
    agent: str | None,
    cfg: Config,
    data: Path,
    repo: Path,
    plugin_dir: Path | None = None,
    regla_modelos: str | None = None,
    scope: str | None = None,
    reglas_extra: tuple[str, ...] | list[str] = (),
    regla_brevedad: str = "",
    store: Store | None = None,
    config_efectiva: Path | None = None,
    permisos_extra: tuple[list[str], list[str]] = ([], []),
    skills: Sequence[PaqueteClaude] = (),
    esfuerzo: str = "",
) -> list[str]:
    """argv de `claude -p`. El prompt NO va aquí: entra por stdin, porque un mensaje que empiece
    por «-» sería una opción de `claude` (p. ej. un flag que desactive los permisos)."""
    ajustes = ajustes_claude(
        cfg.claude_settings,
        reglas_nucleo(cfg, data, repo, scope, store, *permisos_extra, sesion=session_id),
    )
    ajustes["hooks"] = guardas.hooks(git_proyectos.efectivo(cfg, store, scope), i18n.idioma())
    argv = [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--input-format",  # Stdin abierto para lo que se escriba a mitad del run
        "stream-json",
        "--replay-user-messages",  # cada mensaje se repite al entrar: ahí empieza su run
        "--verbose",
        "--include-partial-messages",
        "--model",
        model,
        *(["--effort", esfuerzo] if esfuerzo else []),
        *(["--resume", session_id] if resume else ["--session-id", session_id]),
        *(["--agent", agent] if agent else []),
        # Con los `model` de los agentes de Ajustes. Sin plugin, Claude Code va con lo
        # que tenga el usuario.
        *(
            ["--plugin-dir", str(plugin_dir or cfg.plugin_dir)]
            if plugin_dir or cfg.plugin_dir
            else []
        ),
        "--plugin-dir",  # las skills que trae la bandeja (`bandeja:crear-plugin`)
        str(SKILLS_PLUGIN),
        *(a for p in skills for a in ("--plugin-dir", str(p.carpeta))),
        "--add-dir",
        str(data),
        "--add-dir",  # los adjuntos del chat
        str(cfg.adjuntos),
        *(a for d in cfg.add_dirs for a in ("--add-dir", str(d))),
        *(["--max-turns", str(cfg.max_turns)] if cfg.max_turns else []),
        "--permission-mode",
        cfg.permission_mode,
        "--append-system-prompt",
        "\n\n".join(
            x
            for x in (
                *reglas_codigo(repo),
                REGLA_PREGUNTAS,
                REGLA_PERMISOS,
                REGLA_BLOQUEO_PC,
                REGLA_SUBAGENTE,
                REGLA_VISUALES,
                REGLA_SEGUNDO_PLANO.format(
                    minutos=max(cfg.espera_fondo_s // 60, 1),
                    comandos=max(cfg.espera_comandos_s // 60, 1),
                ),
                REGLA_EN_VIVO,
                desde_chat.REGLA,
                quitar_chat.REGLA,
                plataforma_mcp.REGLA,
                regla_modelos,
                regla_brevedad,  # respuestas más cortas (interruptor en Ajustes)
                *reglas_extra,  # las de las extensiones (`Extension.reglas`)
                regla_idioma(),  # la última: manda sobre el español de las de arriba
            )
            if x
        ),
        "--mcp-config",  # Preguntas, visuales e imágenes concepto
        mcp_config(
            {
                **entorno_visuales(cfg, data, repo),
                **_entorno_mcp(store, session_id, config_efectiva),
            }
        ),
        "--disallowedTools",
        "AskUserQuestion",
        # Las reglas van en JSON: `--allowedTools` parte cada elemento por espacios y rompía las
        # rutas con espacios.
        "--settings",
        json.dumps(ajustes, ensure_ascii=False),
    ]
    return argv


def argv_ligera(
    *,
    session_id: str | None,
    resume: bool,
    model: str,
    cfg: Config,
    herramientas: tuple[str, ...] = HERRAMIENTAS_LIGERA,
    sistema: str = PROMPT_LIGERA,
    regla_brevedad: str = "",
    escuchas: Sequence[Escucha] = (),
    entorno_mcp: dict[str, str] | None = None,
    skills: Sequence[PaqueteClaude] = (),
    reglas_sesion: Sequence[str] = (),
    esfuerzo: str = "",
    crea_proyectos: bool = False,
) -> list[str]:
    """argv de una conversación sin proyecto: Claude sin nada de la bandeja ni del usuario (reglas,
    plugin, CLAUDE.md, memoria, skills, hooks, MCP). Medido: 2.700 tokens de
    arranque frente a 34.800. Solo busca en la web y lee la carpeta de adjuntos (la de todos
    los chats); `dontAsk` deniega cualquier otro fichero. La memoria automática se apaga en el
    entorno del run (`_ejecutar`).

    Sin `session_id`, no guarda la sesión; sin `herramientas`, no puede hacer nada más que
    contestar (`Runner.resumir`). Con `crea_proyectos`, además puede crear un proyecto si el
    usuario se lo pide (`proyecto_nuevo.desde_chat`), y quitarlo o recuperarlo
    (`proyecto_nuevo.quitar_chat`); lo hace la bandeja, no él.

    Con `escuchas` (un plugin instalado quiere oír algo de lo que diga el usuario), el servidor de
    la bandeja va con las herramientas que piden y ninguna otra. Con `skills` (las de sus plugins),
    se cargan esas y no se permite usar ninguna otra."""
    if session_id is None:
        sesion = ["--no-session-persistence"]
    else:
        sesion = ["--resume" if resume else "--session-id", session_id]
    web = [h for h in herramientas if h.startswith("Web")]
    oidas = list(dict.fromkeys(h for e in escuchas for h in e.herramientas))
    if crea_proyectos:
        oidas[:0] = [desde_chat.HERRAMIENTA, quitar_chat.HERRAMIENTA, *plataforma_mcp.HERRAMIENTAS]
    libres = [*web, *(f"mcp__{SERVIDOR_MCP}__{h}" for h in oidas)]
    libres += [f"Skill({orden})" for p in skills for orden in p.ordenes]
    if skills:
        herramientas = (*herramientas, "Skill")
    return [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--input-format",
        "stream-json",
        "--replay-user-messages",
        "--verbose",
        "--include-partial-messages",
        "--model",
        model,
        *(["--effort", esfuerzo] if esfuerzo else []),
        *sesion,
        "--add-dir",
        str(cfg.adjuntos),
        *(["--max-turns", str(cfg.max_turns)] if cfg.max_turns else []),
        "--permission-mode",
        "dontAsk",
        "--setting-sources",
        "",
        "--strict-mcp-config",
        *(a for p in skills for a in ("--plugin-dir", str(p.carpeta))),
        *(
            ["--mcp-config", mcp_config({**(entorno_mcp or {}), ENV_SOLO: ",".join(oidas)})]
            if oidas
            else []
        ),
        "--tools",
        ",".join(herramientas),
        *(["--allowedTools", ",".join(libres)] if libres else []),
        *(
            [
                "--settings",
                json.dumps({"hooks": plataforma_mcp.guarda_web(cfg.data_dir, session_id)}),
            ]
            if crea_proyectos and session_id and web
            else []
        ),
        "--system-prompt",
        "\n\n".join(
            x
            for x in (
                sistema,
                *(
                    (desde_chat.REGLA, quitar_chat.REGLA, plataforma_mcp.REGLA)
                    if crea_proyectos
                    else ()
                ),
                *(e.regla for e in escuchas),
                *reglas_sesion,
                regla_brevedad,
                regla_idioma(),
            )
            if x
        ),
    ]


def argv_solo_carpeta(
    *,
    session_id: str,
    resume: bool,
    model: str,
    cfg: Config,
    repo: Path,
    store: Store | None = None,
    config_efectiva: Path | None = None,
    deny: Sequence[str] = (),
    regla_unido: str = "",
    regla_brevedad: str = "",
    esfuerzo: str = "",
) -> list[str]:
    """argv de un run con «Solo la carpeta del proyecto» (`solo_carpeta`)."""
    entorno = {
        **entorno_visuales(cfg, repo, repo),
        **_entorno_mcp(store, session_id, config_efectiva),
        ENV_RAICES_VISUALES: json.dumps(solo_carpeta.raices_visuales(cfg, repo)),
        ENV_SOLO: ",".join(solo_carpeta.HERRAMIENTAS_BANDEJA),
    }
    sistema = (
        solo_carpeta.REGLA,
        REGLA_PREGUNTAS,
        regla_unido,
        regla_brevedad,
        regla_idioma(),
    )
    return solo_carpeta.argv(
        cfg=cfg,
        repo=repo,
        session_id=session_id,
        resume=resume,
        model=model,
        mcp=mcp_config(entorno),
        servidor=SERVIDOR_MCP,
        # La carpeta del proyecto podría ser la que contiene lo secreto: las mismas `deny`
        deny=[*deny, *secretos_deny(cfg), f"Read(/{cfg.claves_path})"],
        sistema="\n\n".join(x for x in sistema if x),
        esfuerzo=esfuerzo,
    )


def _entorno_mcp(store: Store | None, session_id: str, config: Path | None) -> dict[str, str]:
    """Lo que el servidor MCP de un run necesita de la bandeja: quién llama, el
    store y la config con las extensiones, para los ganchos de `preguntar`, `mostrar` e
    `imaginar`."""
    env = {ENV_SESION: session_id}
    if store is not None:
        env[ENV_DB] = str(store.path)
    if config is not None:
        env[ENV_CONFIG] = str(config)
    return env


def admite_ya(version: Any) -> bool:
    """Si esa versión de Claude Code (`claude_code_version` del init) atiende un mensaje «ya» sin
    matar el comando o el subagente en marcha."""
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", str(version or ""))
    return m is not None and tuple(int(x) for x in m.groups()) >= VERSION_YA


def mensaje_stdin(rid: str, texto: str, ya: bool = False) -> bytes:
    """Una línea de stream-json para el stdin de `claude`. El uuid es el del run: `claude` lo
    devuelve al repetir el mensaje, y así se sabe en qué momento entró. Con `ya`, Claude lo lee en
    el momento; sin él, cuando acabe la herramienta en marcha."""
    linea: dict[str, Any] = {
        "type": "user",
        "uuid": rid,
        "session_id": "",
        "parent_tool_use_id": None,
        "message": {"role": "user", "content": texto},
        # Hacen falta los dos: sin `origin`, «now» mata lo que corre en vez de pasarlo al fondo.
        **({"priority": "now", "origin": {"kind": "human"}} if ya else {}),
    }
    return (json.dumps(linea, ensure_ascii=False) + "\n").encode()


def _tokens(model_usage: dict[str, Any]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for modelo, u in (model_usage or {}).items():
        out[modelo] = {
            "input": int(u.get("inputTokens", 0)),
            "output": int(u.get("outputTokens", 0)),
            "cacheRead": int(u.get("cacheReadInputTokens", 0)),
            "cacheWrite": int(u.get("cacheCreationInputTokens", 0)),
        }
    return out


def _bloques(ev: dict[str, Any]) -> list[dict[str, Any]]:
    contenido = (ev.get("message") or {}).get("content")
    return [b for b in contenido if isinstance(b, dict)] if isinstance(contenido, list) else []


def _entero(valor: Any) -> int:
    """Un uso raro del directo no debe tumbar el cierre del run (lo dejaría en `running`)."""
    try:
        return int(valor or 0)
    except (TypeError, ValueError):
        return 0


def _preparar_scratch(ruta: Path) -> None:
    """Crea la carpeta de trabajo de los runs (`Config.scratch`) privada y propia: si ya existía
    como enlace simbólico o de otro usuario, no se usa ni se le cambian los permisos (el `mode`
    de `mkdir` solo vale si la crea ahora)."""
    with contextlib.suppress(OSError):
        ruta.mkdir(parents=True, exist_ok=True, mode=0o700)
        info = ruta.lstat()
        if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid():
            os.chmod(ruta, 0o700)
        else:
            log.warning("%s no es una carpeta propia (enlace o de otro usuario): no se usa", ruta)


class Uso:
    """Tokens que se ven en el directo, por mensaje del modelo.

    Solo sirven si el run se para antes del `result` (que trae el total bueno): el mensaje que
    se corta no ha emitido aún su salida final, así que la cifra se queda corta.
    """

    def __init__(self) -> None:
        self._por_mensaje: dict[str, tuple[str, dict[str, Any]]] = {}
        self._ultimo = ""
        self._ctx_inicio: int | None = None  # contexto del primer mensaje del proceso (telemetría)
        self.copia = False  # nace de una sesión base
        self._abiertos: set[str] = set()  # empezados sin su `message_delta`: cortados a medias
        # La `base` del proceso cuando se empezó a mirar (turnos anteriores de la conversación, o
        # lo repartido antes de un reinicio): nunca pasó por aquí y no hay que restarlo.
        self.de_partida: dict[str, dict[str, int]] = {}

    def abre(self, mensaje: dict[str, Any] | None) -> None:
        """`message_start`: el mensaje no está completo hasta su `message_delta`."""
        self.ver(mensaje)
        if mid := str((mensaje or {}).get("id") or ""):
            self._abiertos.add(mid)

    def ver(self, mensaje: dict[str, Any] | None, usage: dict[str, Any] | None = None) -> None:
        mensaje = mensaje or {}
        mid, modelo = str(mensaje.get("id") or ""), str(mensaje.get("model") or "")
        usage = usage or mensaje.get("usage")
        if not mid or not isinstance(usage, dict):
            return
        previo = self._por_mensaje.get(mid)
        modelo = modelo or (previo[0] if previo else "?")
        self._por_mensaje[mid] = (modelo, {**(previo[1] if previo else {}), **usage})
        self._ultimo = mid
        if self._ctx_inicio is None:
            self._ctx_inicio = (
                _entero(usage.get("input_tokens"))
                + _entero(usage.get("cache_read_input_tokens"))
                + _entero(usage.get("cache_creation_input_tokens"))
            )

    def es_reanudado(self) -> None:
        self._ctx_inicio = 0  # el peso de arranque solo se mide en el primer run de la sesión

    def ctx_inicio(self) -> int | None:
        """El tamaño del contexto con que arrancó el proceso, una sola vez."""
        valor, self._ctx_inicio = self._ctx_inicio, 0  # 0: ya entregado, no se cuenta dos veces
        return valor or None

    def delta(self, usage: dict[str, Any] | None) -> None:
        """`message_delta`: actualiza el último mensaje del stream (lleva la salida acumulada)."""
        if self._ultimo and isinstance(usage, dict):
            self.ver({"id": self._ultimo}, usage)
            self._abiertos.discard(self._ultimo)

    def tokens(self, completos: bool = False) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for mid, (modelo, u) in self._por_mensaje.items():
            if completos and mid in self._abiertos:
                continue
            t = out.setdefault(modelo, {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0})
            t["input"] += _entero(u.get("input_tokens"))
            t["output"] += _entero(u.get("output_tokens"))
            t["cacheRead"] += _entero(u.get("cache_read_input_tokens"))
            t["cacheWrite"] += _entero(u.get("cache_creation_input_tokens"))
        return out


async def preguntar_contando(
    argv: list[str],
    entrada: bytes,
    env: dict[str, str],
    espera_s: float | None,
    apuntar: Callable[[dict[str, dict[str, int]]], None],
    medida: dict[str, Any] | None = None,
) -> str | None:
    """`titulos.preguntar` que apunta los tokens de todo intento, acabe o no.

    Con `result`, los suyos. Si se corta antes (tarda demasiado, se cancela o el proceso muere),
    los vistos en el directo: la entrada es la buena y la salida se queda corta. Si se corta
    antes de que el modelo empiece a contestar, no hay nada que apuntar."""
    uso = Uso()
    total: dict[str, dict[str, int]] = {}

    def ver(ev: dict[str, Any]) -> None:
        tipo = ev.get("type")
        if tipo == "result":
            total.update(_tokens(ev.get("modelUsage") or {}))
        elif tipo == "assistant":
            uso.ver(ev.get("message"))
        elif tipo == "stream_event":
            se = ev.get("event") or {}
            if se.get("type") == "message_start":
                uso.abre(se.get("message"))
            elif se.get("type") == "message_delta":
                uso.delta(se.get("usage"))

    if "--include-partial-messages" not in argv:  # sin esto, un corte no deja ni la entrada
        argv = [*argv[:2], "--include-partial-messages", *argv[2:]]  # tras `claude -p`
    try:
        return await titulos.preguntar(argv, entrada, env, espera_s, medida=medida, al_evento=ver)
    finally:
        # Un error propio de Claude (el límite) trae un modelo `<synthetic>` a cero: no es un gasto.
        if tokens := {m: t for m, t in (total or uso.tokens()).items() if any(t.values())}:
            apuntar(tokens)


def _tareas_fondo(tareas: Any) -> list[dict[str, str]]:
    """Las tareas de fondo vivas de un `background_tasks_changed`: id, tipo y qué hacen."""
    if not isinstance(tareas, list):
        return []
    return [
        {
            "id": str(t.get("task_id") or ""),
            "tipo": "subagente" if t.get("task_type") == "local_agent" else "comando",
            "descripcion": str(t.get("description") or "")[:200],
        }
        for t in tareas
        if isinstance(t, dict)
    ]


# Qué es un servidor (un proceso que no termina) y qué un comando finito. El evento
# `background_tasks_changed` solo trae el texto del comando (`description`), así que el criterio es
# verificable en dos pasos: 1) el texto del comando (un patrón de servidor, vigilante o `tail -f`);
# 2) un aviso de «ya escucho» en el final de su salida (`Listening on…`, `Local: http://…`). Lo que
# no cumple ninguno (tests, builds, `until …; do sleep`) es finito: se espera hasta
# `espera_comandos_s` mientras escriba salida y, si se corta, se ofrece «Reanudar». Un servidor se
# corta a `espera_servidores_s` y no se ofrece (no «acaba»; ya no hace falta).
_SERVIDOR_COMANDO = re.compile(
    r"\b(npm|pnpm|yarn|bun)\s+(run\s+)?(dev|start|serve|preview|watch)\b"
    r"|\b(uvicorn|gunicorn|hypercorn|daphne|flask\s+run|fastapi\s+(dev|run)|streamlit\s+run"
    r"|jupyter|llama-server|ollama\s+serve|vite|next\s+dev|webpack\s+serve|nodemon|http-server"
    r"|live-server|runserver|php\s+-S|tailscale\s+serve)\b"
    r"|http\.server|\btail\s+(-\w*f\b|--follow)|\bsleep\s+(infinity|\d{4,})\b|--watch\b"
    r"|\bwatch\s|\b(bandeja|sb)\s+serve\b|\bdocker(\s+compose)?\s+up\b(?!.*\s-d\b)",
    re.IGNORECASE,
)
_SERVIDOR_SALIDA = re.compile(
    r"listening on|running on https?://|local:\s+https?://|serving http|uvicorn running"
    r"|started server|server (is )?(running|started|ready)|ready in \d+",
    re.IGNORECASE,
)


def es_servidor(comando: str, salida: str = "") -> bool:
    """¿Es un servidor (no termina) por su texto o por lo que ya ha escrito?"""
    return bool(_SERVIDOR_COMANDO.search(comando) or _SERVIDOR_SALIDA.search(salida))


def _tarea_servidor(t: dict[str, str], servidores: Collection[str]) -> bool:
    return t["tipo"] == "comando" and (t["id"] in servidores or es_servidor(t["descripcion"]))


def _tope_fondo(
    cfg: Config, fondo: list[dict[str, str]], servidores: Collection[str] = ()
) -> float:
    """Cuánto se espera a lo que sigue vivo tras el `result`. Un subagente acaba
    (hasta `espera_fondo_s`); un comando finito, hasta `espera_comandos_s` (y más mientras escriba
    salida); si solo quedan servidores, que no acaban nunca y retendrían el hueco del lanzador, el
    tope corto `espera_servidores_s`."""
    largo = max(cfg.espera_fondo_s, 0)
    if any(t["tipo"] == "subagente" for t in fondo):
        return largo
    if all(_tarea_servidor(t, servidores) for t in fondo):
        return min(max(cfg.espera_servidores_s, 0), largo)
    return min(max(cfg.espera_comandos_s, 0), largo)


def _cortes_fondo(vivo: _Vivo) -> list[dict[str, Any]]:
    """Las tareas de fondo que seguían vivas al cerrar el run, con su nombre y el tiempo
    que llevaban vivas desde que se las vio (`segundos`; None si no se vio cuándo empezaron)."""
    ahora = time.monotonic()
    out: list[dict[str, Any]] = []
    for t in vivo.fondo:
        visto = vivo.fondo_desde.get(t["id"])
        out.append(
            {
                "id": t["id"],
                "tipo": t["tipo"],
                "descripcion": t["descripcion"],
                "desde": visto[0] if visto else None,
                "segundos": round(ahora - visto[1], 1) if visto else None,
            }
        )
    return out


def _cortadas(vivo: _Vivo) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """Lo que se ofrece «Reanudar» (subagentes y comandos finitos; un servidor, no) y todos los
    cortes con su nombre y su tiempo, que quedan también en la línea de tiempo del run."""
    cortadas = [t for t in vivo.fondo if t["tipo"] == "subagente"]
    cortes = _cortes_fondo(vivo)
    for c in cortes:
        vivo.marcas.add("corte", **{k: v for k, v in c.items() if k != "desde"})
        if c["tipo"] == "comando" and not _tarea_servidor(c, vivo.servidores):
            cortadas.append(
                {"id": c["id"], "tipo": "comando", "descripcion": _aviso_comando_cortado(c)}
            )
    return cortadas, cortes


def _aviso_comando_cortado(corte: dict[str, Any]) -> str:
    """«el comando X tardó más de 15 min y se cortó» (el nombre es lo que Claude le puso)."""
    nombre = corte["descripcion"] or corte["id"]
    seg = corte.get("segundos")
    if not isinstance(seg, int | float) or seg < 1:
        return i18n.t("el comando «{0}» seguía en marcha y se cortó").format(nombre)
    cuanto = f"{int(seg // 60)} min" if seg >= 60 else f"{int(seg)} s"
    return i18n.t("el comando «{0}» tardó más de {1} y se cortó").format(nombre, cuanto)


def _reanudable(error: str) -> bool:
    """Si tiene sentido ofrecer «Reanudar» tras este fallo: no si falta Claude Code o su sesión, ni
    si el fallo es del propio núcleo (ahí no hay sesión que retomar)."""
    return not error.startswith(
        tuple(
            p for x in (NO_INSTALADO, "error del núcleo", LIMITE_PROYECTO) for p in i18n.prefijos(x)
        )
    )


def _reintentar_no_sirve(error: str) -> bool:
    """Si el fallo es del login o de un límite de uso: otro «continue» daría el mismo error."""
    texto = error.lower()
    return any(m in texto for m in _NO_AUTO_REANUDAR) or (
        errores.motivo_sin_respuesta(texto) == "limite"
    )


# Lo que `fallo_de_instalacion` distingue.
SIN_SESION = "sin_sesion"
INSTALACION = "instalacion"


def fallo_de_instalacion(run: Mapping[str, Any]) -> str | None:
    """Si el run falló por la instalación y no por lo que se le pidió: `SIN_SESION` (falta Claude
    Code o su sesión) o `INSTALACION` (límite de uso, error del núcleo o un reinicio). None en
    cualquier otro caso. Quien cuenta intentos no cuenta estos."""
    if run.get("status") != "failed":
        return None
    error = str(run.get("error") or "")
    original = str(run.get("errorOriginal") or error).lower()
    # Con Codex conectado, `NO_INSTALADO` lleva detrás la oferta de usarlo.
    # El error se guardó en el idioma de la app de entonces
    sin_claude = (NO_INSTALADO, i18n.t(NO_INSTALADO))
    if error.startswith(sin_claude) or any(m in original for m in _SIN_LOGIN):
        return SIN_SESION
    if error == REINICIO or not _reanudable(error) or _reintentar_no_sirve(original):
        return INSTALACION
    return None


def llego_a_trabajar(run: Mapping[str, Any]) -> bool:
    """Si el run gastó tokens o dejó pasos. Uno que no falló cuenta que sí."""
    if run.get("status") != "failed":
        return True
    gastos = (run.get("tokens"), run.get("tokensSinResultado"))
    return bool(run.get("steps")) or any(
        any(modelo.values()) for gasto in gastos if gasto for modelo in gasto.values()
    )


def _motivo_corto(error: str) -> str:
    una = " ".join(error.split())
    return una if len(una) <= 160 else una[:157] + "…"


def _previo_al_turno(ev: dict[str, Any]) -> bool:
    """El `result` vacío y sin turnos que `claude --resume` cierra antes del turno de verdad."""
    return ev.get("num_turns") == 0 and not ev.get("is_error") and not str(ev.get("result") or "")


def _evento_start(rid: str, run: dict[str, Any]) -> dict[str, Any]:
    """`start` con el mensaje del usuario (lo que ve, como `hilo.mensajes`): puede llegar a la web
    antes que la respuesta del POST que lo envió, y el turno se pinta con lo que trae."""
    texto = run["display"] if run.get("display") is not None else run.get("prompt") or ""
    ev: dict[str, Any] = {
        "type": "start",
        "run": rid,
        "texto": texto,
        "adjuntos": run.get("adjuntos") or [],
        "createdAt": run.get("createdAt"),
    }
    if run.get("skillsPlugins"):
        ev["skillsPlugins"] = run["skillsPlugins"]
    if no_cierra(run):  # no cierra las tarjetas sin contestar
        ev["sola"] = True
    if run.get("respondeA"):  # contesta a una pregunta con botones
        ev.update({"respondeA": run["respondeA"], "respuestas": run.get("respuestas")})
        if run.get("tambienRespondeA"):  # un grupo de preguntas
            ev["tambienRespondeA"] = run["tambienRespondeA"]
    return ev


class _Parado(Exception):
    """El run se paró antes de recibir el prompt."""


class _SinActividad(Exception):
    """El log del run lleva demasiado sin crecer y no hay nada de fondo vivo (sesión colgada)."""

    def __init__(self, desde: datetime) -> None:
        self.desde = desde
        super().__init__(f"sin actividad desde {desde.astimezone():%H:%M}")


def prefijo_systemd(run_id: str) -> list[str]:
    """Cada run en su propio scope de systemd: reiniciar `bandeja` ya no lo mata."""
    return [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        f"--unit=bandeja-run-{run_id}",
        "--",
    ]


DE_LA_SANDBOX = (".git", ".codex", ".agents")


def lecturas_denegadas(reglas: Sequence[str], cwd: Path) -> list[Path]:
    """Las rutas de las reglas `Read(...)` (`//abs`, `~/…` o relativas a la carpeta del run; con
    `*`, las que hoy existan), para la sandbox de Codex."""
    rutas: list[Path] = []
    for regla in reglas:
        if not (regla.startswith("Read(") and regla.endswith(")")):
            continue
        patron = regla[5:-1].removesuffix("/**")
        if patron.startswith("//"):
            patron = patron[1:]
        elif patron.startswith("~/"):
            patron = str(Path.home() / patron[2:])
        else:
            patron = str(cwd / patron.lstrip("/").removeprefix("./"))
        if "*" not in patron:
            rutas.append(Path(patron))
            continue
        if patron.startswith("/**"):  # «en cualquier sitio»: se busca en la carpeta del run
            patron = f"{cwd}{patron}"
        rutas += [Path(p) for p in glob.glob(patron, recursive=True, include_hidden=True)]
    return rutas


def pid_vivo(pid: int) -> bool:
    """Vivo y no zombi (un hijo que acabó y aún no se ha recogido cuenta como muerto)."""
    try:
        estado = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError, IndexError, PermissionError):
        return False
    return estado != "Z"


def arranque(pid: int) -> int | None:
    """Hora de arranque del proceso (campo 22 de /proc/<pid>/stat, en ticks desde el boot).

    Junto al pid identifica el proceso: un pid se reutiliza, la pareja pid + arranque no.
    """
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
    except (FileNotFoundError, ProcessLookupError, PermissionError, IndexError, ValueError):
        return None


def es_el_claude(pid: int, session_id: str, inicio: int | None = None) -> bool:
    """El pid guardado sigue siendo el `claude` de esa sesión: lleva su session id y, si se
    guardó, arrancó a la misma hora (sin `pidStart`, de antes de este cambio, solo el cmdline)."""
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return False
    return session_id.encode() in argv and (inicio is None or arranque(pid) == inicio)


def pid_por_log(log: Path) -> int | None:
    """El proceso cuyo stdout es este log: si el pid no llegó a guardarse al lanzar, así se
    encuentra (dentro de su scope `bandeja-run-<run>` o sin él). Si varios lo heredan, el del
    grupo."""
    destino = str(log)
    candidatos = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        with contextlib.suppress(OSError):
            if os.readlink(d / "fd" / "1") == destino:
                candidatos.append(int(d.name))
    for pid in candidatos:
        with contextlib.suppress(OSError):
            if os.getpgid(pid) == pid:
                return pid
    return candidatos[0] if candidatos else None


def _segundos_desde(iso: str | None) -> float:
    if not iso:
        return 0.0
    try:
        inicio = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return max(0.0, (datetime.now(UTC) - inicio).total_seconds())


def _padres() -> dict[int, int]:
    """`{pid: pid del padre}` de todos los procesos: `/proc` en Linux, `ps` donde no lo hay."""
    padres: dict[int, int] = {}
    proc = Path("/proc")
    if proc.is_dir():
        for d in proc.iterdir():
            if d.name.isdigit():
                with contextlib.suppress(OSError, ValueError, IndexError):
                    campos = (d / "stat").read_text().rsplit(")", 1)[1].split()
                    padres[int(d.name)] = int(campos[1])
        return padres
    with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError):
        orden = ["ps", "-A", "-o", "pid=,ppid="]
        for linea in subprocess.run(orden, capture_output=True, text=True, timeout=5).stdout.split(
            "\n"
        ):
            if linea.strip():
                pid, padre = linea.split()
                padres[int(pid)] = int(padre)
    return padres


def matar_descendientes(raiz: int) -> None:
    """SIGKILL a todo lo que desciende de `raiz`, esté en la sesión que esté. Primero se congelan
    (y se vuelve a mirar) para que ninguno lance otro mientras tanto."""
    vistos: set[int] = set()
    for _ in range(5):
        padres = _padres()
        rama = {raiz}
        while True:
            mas = {p for p, padre in padres.items() if padre in rama} - rama
            if not mas:
                break
            rama |= mas
        nuevos = rama - vistos - {raiz}
        if not nuevos:
            break
        for pid in nuevos:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGSTOP)
        vistos |= nuevos
    for pid in vistos:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)


def ruta_entrada(log: Path) -> Path:
    return log.with_suffix(".in")


def agrandar_tuberia(fd: int) -> int:
    """Hace sitio para un prompt largo que aún no lee nadie; devuelve los bytes que caben seguro.
    macOS no tiene estas llamadas."""
    if not hasattr(fcntl, "F_SETPIPE_SZ") or not hasattr(fcntl, "F_GETPIPE_SZ"):
        return select.PIPE_BUF
    with contextlib.suppress(OSError):
        fcntl.fcntl(fd, fcntl.F_SETPIPE_SZ, 1 << 20)
    return fcntl.fcntl(fd, fcntl.F_GETPIPE_SZ)


def reabrir_entrada(log: Path) -> int | None:
    """La FIFO de un `claude` readoptado, o None si ya no la lee nadie (o no la tiene)."""
    try:
        return os.open(ruta_entrada(log), os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno not in (errno.ENOENT, errno.ENXIO):
            logging.getLogger(__name__).warning(
                "no se pudo reabrir la entrada de %s: %s", log.stem, exc
            )
        return None


def version_del_log(log: Path) -> Any:
    """La versión de Claude Code que dice el primer `init` del log (sale en las primeras líneas)."""
    with contextlib.suppress(OSError), open(log, "rb") as f:
        for linea in itertools.islice(f, 200):
            if b'"init"' in linea:
                with contextlib.suppress(ValueError):
                    ev = json.loads(linea)
                    if isinstance(ev, dict) and ev.get("subtype") == "init":
                        return ev.get("claude_code_version")
    return None


def fondo_del_log(log: Path, hasta: int) -> list[dict[str, str]]:
    """Las tareas de fondo que seguían vivas en el byte `hasta` del log. Un run partido por un
    mensaje del usuario se relee desde `logDesde`, y lo que ya estaba en marcha se dijo antes."""
    fondo: list[dict[str, str]] = []
    leido = 0
    with contextlib.suppress(OSError), open(log, "rb") as f:
        for linea in f:
            leido += len(linea)
            if leido > hasta:
                break
            if b'"background_tasks_changed"' not in linea:
                continue
            with contextlib.suppress(ValueError):
                ev = json.loads(linea)
                if isinstance(ev, dict) and ev.get("subtype") == "background_tasks_changed":
                    fondo = _tareas_fondo(ev.get("tasks"))
    return fondo


class Proceso:
    """El `claude` de un run: un hijo propio o, tras un reinicio, uno readoptado (solo su pid).

    Tiene `pid`, `pgid` y `wait()`: parar y el tope de tiempo sirven igual en los dos.
    """

    def __init__(
        self,
        pid: int,
        pgid: int,
        proc: asyncio.subprocess.Process | None = None,
        inicio: int | None = None,
        entrada: int | None = None,
    ) -> None:
        self.pid = pid
        self.pgid = pgid
        self._proc = proc
        self.inicio = inicio  # hora de arranque: identifica al readoptado antes de cada señal
        self._entrada = entrada  # la FIFO de su stdin; None: no se le puede escribir
        self.con_prompt = False  # su primer mensaje ya se escribió al lanzarlo
        # Codex y OpenCode lanzan comandos en otra sesión, donde la señal al grupo no llega: al
        # pararlos se mata también su árbol de procesos.
        self.arbol = False

    @property
    def abierta(self) -> bool:
        return self._entrada is not None

    def escribir(self, datos: bytes) -> bool:
        """Todo o nada: si no cabe (el paso a `claude` no lee), se cierra y va a la cola."""
        if self._entrada is None:
            return False
        limite = time.monotonic() + ESPERA_ESCRIBIR_S
        resto = memoryview(datos)
        while resto:
            try:
                resto = resto[os.write(self._entrada, resto) :]
            except BlockingIOError:
                if time.monotonic() > limite:
                    self.soltar()
                    return False
                time.sleep(0.005)
            except OSError:
                self.soltar()
                return False
        return True

    def cerrar_stdin(self) -> None:
        """Sin stdin, `claude` acaba el turno que tenga y sale."""
        if self._entrada is not None:
            with contextlib.suppress(OSError):
                os.write(self._entrada, entrada_viva.FIN)
            self.soltar()

    def soltar(self) -> None:
        """Deja de escribir sin cerrarle el stdin: el núcleo que venga después puede seguir."""
        if self._entrada is not None:
            with contextlib.suppress(OSError):
                os.close(self._entrada)
            self._entrada = None

    @property
    def returncode(self) -> int | None:
        if self._proc is not None:
            return self._proc.returncode
        return None if pid_vivo(self.pid) else -1

    def vivo(self) -> bool:
        return self.returncode is None

    async def wait(self) -> int:
        if self._proc is not None:
            return await self._proc.wait()
        while pid_vivo(self.pid):
            await asyncio.sleep(POLL_S)
        return -1

    def senal(self, sig: int) -> None:
        if self._proc is None and self.inicio is not None and arranque(self.pid) != self.inicio:
            return  # el readoptado ya no es ese proceso: no se toca a nadie más
        if self.pgid <= 0:
            return  # sin grupo (un run muerto sin pgid guardado): killpg(0) sería el del núcleo
        # La raíz, quieta mientras se le matan los hijos: ni lanza más ni prueba otro modelo.
        parar = self.arbol and self.vivo() and self.pid > 0
        if parar:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(self.pid, signal.SIGSTOP)
            matar_descendientes(self.pid)
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self.pgid, sig)
        if parar:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(self.pid, signal.SIGCONT)


# Tope de marcas de un mismo tipo por run (un run con cientos de cambios de tareas de
# fondo no engorda el documento); lo que no cabe se cuenta en `marcasOmitidas`.
MARCAS_MAX = 100


class _Marcas:
    """La marca de tiempo (UTC, milisegundos) de cada `init`, `result` y cambio de tareas
    de fondo del run, y de cada tarea cortada al cerrar. Con ellas la espera tras cada resultado
    sale exacta aunque el run tenga varios turnos (sin ellas solo había una cota superior).

    `parcial` marca el run que cruzó un reinicio del núcleo (las marcas anteriores se
    perdieron con la memoria) y `omitidas` el que pasó de `MARCAS_MAX`: en ambos casos la línea
    de tiempo está incompleta y quien mide la espera debe tratarla como una cota."""

    def __init__(self, parcial: bool = False) -> None:
        self.lista: list[dict[str, Any]] = []
        self.omitidas = 0
        self.parcial = parcial
        self._n: dict[str, int] = {}

    def add(self, ev: str, **datos: Any) -> None:
        if self._n.get(ev, 0) >= MARCAS_MAX:
            self.omitidas += 1
            return
        self._n[ev] = self._n.get(ev, 0) + 1
        self.lista.append({"at": ahora_iso(), "ev": ev, **datos})

    def tomar(self) -> dict[str, Any]:
        """Lo registrado hasta ahora, listo para el run que se cierra; vacía el acumulador."""
        out: dict[str, Any] = {"marcas": self.lista} if self.lista else {}
        if self.omitidas:
            out["marcasOmitidas"] = self.omitidas
        if self.parcial:
            out["marcasParciales"] = True
        self.lista, self.omitidas, self.parcial, self._n = [], 0, False, {}
        return out


class _Vivo:
    """El proceso de `claude` de una sesión mientras dura: el run al que van sus eventos
    ahora y los mensajes del usuario que ya se le escribieron y aún no ha repetido."""

    def __init__(self, proc: Proceso, log: Path, rid: str, segundos: Callable[[], float]) -> None:
        self.proc = proc
        self.log = log
        self.rid = rid
        self.segundos = segundos
        self.pendientes: dict[str, str] = {}  # run → lo que se le escribió por stdin
        self.base: dict[str, dict[str, int]] = {}  # tokens ya contados en runs anteriores
        self.cerrado = False  # stdin cerrado: lo que llegue va a la cola
        self.limite = float("inf")  # tope de tiempo del run en curso (monotónico); cada run el suyo
        # Las tareas de fondo vivas según el último `background_tasks_changed`.
        self.fondo: list[dict[str, str]] = []
        # Cuándo se vio cada tarea de fondo por primera vez (id → (ISO, monotónico)) y las
        # marcas de tiempo del run en curso.
        self.fondo_desde: dict[str, tuple[str, float]] = {}
        self.servidores: set[str] = set()  # comandos de fondo que se vio que son servidores
        self.marcas = _Marcas()
        self.uso: Uso | None = None  # Lo que lleva gastado el proceso, en vivo
        self.admite_ya = False  # lo dice su versión, en el `init`
        self.compactando = False  # cortar una compactación a medias la tiraría entera

    def admite(self) -> bool:
        return not self.cerrado and self.proc.abierta and self.proc.vivo()

    def recordar_fondo(self, tareas: list[dict[str, str]]) -> None:
        """Lo que ya estaba en marcha al readoptar el proceso (el `desde` real se perdió)."""
        self.fondo = tareas
        self.fondo_desde = {t["id"]: (ahora_iso(), time.monotonic()) for t in tareas}

    def cerrar(self) -> None:
        self.cerrado = True
        self.proc.cerrar_stdin()


async def _lineas(
    log: Path, proc: Proceso | None, desde: int = 0
) -> AsyncIterator[tuple[int, bytes]]:
    """Las líneas del log según crecen (tail), hasta que el proceso muere y no queda nada, con
    el byte del log en que acaba cada una. Sin proceso (ya muerto), lee el fichero y para.
    `desde`: byte en que empieza el run, si comparte log con otros.
    """
    with log.open("rb") as f:
        f.seek(desde)
        resto = b""
        fin = desde
        while True:
            trozo = f.read(1 << 16)
            if trozo:
                *completas, resto = (resto + trozo).split(b"\n")
                for linea in completas:
                    fin += len(linea) + 1
                    yield fin, linea
                await asyncio.sleep(0)  # un log grande no bloquea el bucle (el SSE, la API)
                continue
            if proc is not None and proc.vivo():
                await asyncio.sleep(POLL_S)
                continue
            trozo = f.read()  # lo último que escribió antes de morir
            if trozo:
                resto += trozo
                continue
            if resto:
                yield fin + len(resto), resto
            return


async def _con_latido(
    lineas: AsyncIterator[tuple[int, bytes]], cada: float | None = None
) -> AsyncIterator[tuple[int, bytes]]:
    """Las mismas líneas, más un `_LATIDO` cada `LATIDO_S` (o `cada`) sin que llegue ninguna: quien
    lee puede mirar la hora y el estado sin cortar la lectura (cancelar un `anext` mataría el
    generador). Si cancelan al lector, se cancela también la lectura pendiente."""
    it = aiter(lineas)

    async def uno() -> tuple[int, bytes] | None:
        try:
            return await anext(it)
        except StopAsyncIteration:
            return None

    pendiente: asyncio.Future[tuple[int, bytes] | None] | None = None
    try:
        while True:
            pendiente = asyncio.ensure_future(uno())
            while True:
                hecho, _ = await asyncio.wait({pendiente}, timeout=cada or LATIDO_S)
                if hecho:
                    break
                yield _LATIDO
            linea, pendiente = pendiente.result(), None
            if linea is None:
                return
            yield linea
    finally:
        if pendiente is not None:
            pendiente.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pendiente


class _Plazas:
    """Las plazas de runs a la vez, con un tope que puede cambiar en caliente.

    Un `asyncio.Semaphore` fija su número al crearlo; aquí el tope se pregunta cada vez (una
    extensión lo mueve, p. ej. un ajuste del usuario). Los que esperan van por orden y, mientras
    esperan, se vuelve a mirar el tope cada `REVISION_S` por si lo subieron."""

    REVISION_S = 5.0

    def __init__(self, tope: Callable[[], int]) -> None:
        self._tope = tope
        self._usadas = 0
        self._esperan: deque[asyncio.Future[bool]] = deque()

    def locked(self) -> bool:
        return self._usadas >= self._tope()

    async def acquire(self) -> bool:
        if not self._esperan and not self.locked():
            self._usadas += 1
            return True
        turno: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._esperan.append(turno)
        try:
            while not turno.done():
                await asyncio.wait({turno}, timeout=self.REVISION_S)
                self._despertar()  # el tope pudo subir sin que nadie soltara una plaza
            return turno.result()
        except BaseException:
            if turno.done() and not turno.cancelled():
                self.release()  # ya tenía plaza al cancelarlo: no se pierde
            else:
                turno.cancel()
            with contextlib.suppress(ValueError):
                self._esperan.remove(turno)
            raise

    def release(self) -> None:
        self._usadas -= 1
        self._despertar()

    def _despertar(self) -> None:
        while self._esperan and self._usadas < self._tope():
            turno = self._esperan.popleft()
            if not turno.done():
                self._usadas += 1
                turno.set_result(True)


class _SinModeloLocal(Exception):
    """El run era de un modelo de este equipo y no puede correr: se cierra con el motivo."""


class Runner:
    def __init__(
        self,
        store: Store,
        cfg: Config,
        data: Path | None = None,
        claude_bin: str = "claude",
        systemd: bool = False,
        registro: Registro | None = None,
    ) -> None:
        quitar_claves_api(cfg.quitar_claves_api)
        self.store = store
        self.cfg = cfg
        self.data = data or cfg.data_dir
        self.claude_bin = claude_bin
        self.systemd = systemd  # cada run en su scope de systemd (lo decide `bandeja serve`)
        self.registro = registro or Registro()
        self.bases = Bases() if cfg.sesion_base else None
        self._consumo_asesor: Reparto | None = None
        self.runs_dir = cfg.runs.expanduser().resolve()
        repos = [*(sc.repo for sc in cfg.scopes.values())]
        repos += [r for r in (cfg.plugin_dir, cfg.respaldo_repo) if r is not None]
        for repo in repos:
            if self.runs_dir.is_relative_to(Path(repo).expanduser().resolve()):
                raise ValueError(
                    f"los logs de los runs ({self.runs_dir}) no pueden ir dentro de {repo}: los "
                    "repos de los proyectos, del plugin y del respaldo se suben a GitHub"
                )
        # Tope de runs de `claude` a la vez en toda la bandeja; el resto espera `queued`.
        self._plazas = _Plazas(self.tope_runs)
        self._plazas_en_uso = 0  # plazas ocupadas ahora (los readoptados no cuentan)
        # Run que espera plaza → aviso para despertarlo si lo paran (Esc) antes de que haya una.
        self._despertar: dict[str, asyncio.Event] = {}
        self._readopcion: set[str] = set()  # runs vivos de antes del reinicio, por readoptar
        self._colas: dict[str, asyncio.Queue[tuple[str, str]]] = {}
        self._workers: dict[str, asyncio.Task[None]] = {}
        self._latido_lista: dict[str, float] = {}  # sesión → última subida en la lista (monotónico)
        self._fin: dict[str, asyncio.Event] = {}
        self.esperando_plaza: set[str] = set()  # sesiones con un run en cola por el tope
        self._subs: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}
        # Eventos del run en curso por sesión, para quien se suscribe a mitad (abre el chat tarde).
        self._en_curso: dict[str, list[dict[str, Any]]] = {}
        # Botón de parar: el proceso del run en marcha y los runs que el usuario paró.
        self._huecos: dict[str, tuple[set[str], int]] = {}  # ver `_preparar_limpieza`
        self._procs: dict[str, tuple[str, Proceso]] = {}  # también los readoptados
        self._parados: set[str] = set()
        self._resueltos: set[str] = set()  # ya trajeron su `result`: parar no les cambia nada
        self._subagentes: dict[str, int] = {}  # sesión → subagentes en marcha guardados
        self._vivos: dict[str, _Vivo] = {}  # sesión → su `claude` en marcha
        self._auto: set[asyncio.Task[None]] = set()  # reanudaciones automáticas a la espera
        self.al_renovar = renovacion.AlRenovar(self)  # «Enviar cuando se renueve»
        # Log de un run readoptado → mensajes que se le escribieron antes del reinicio.
        self._pendientes_readopcion: dict[str, dict[str, str]] = {}
        self._config_ruta: Path | None = None  # `_config_efectiva`
        self._config_intentada = False

    @staticmethod
    def _persona_de(sesion: dict[str, Any]) -> str:
        """Quién trabaja la sesión (su `owner` o su agente): de ahí sale el autor de lo que
        enseña."""
        return str(sesion.get("owner") or sesion.get("agent") or "")

    def tope_runs(self) -> int:
        """Cuántos runs a la vez valen ahora: el de la config o, si una extensión lo mueve en
        caliente (`Extension.tope_runs`), el suyo. Si la persona pidió más tareas automáticas a la
        vez de las de serie, caben."""
        base = self.cfg.max_runs_simultaneos
        if not self.registro.lanza_tareas():
            base = max(base, concurrencia.tope_de_runs(self.store))
        return self.registro.tope_runs(self.store, base)

    def _config_efectiva(self) -> Path | None:
        """La config con la que corre esta bandeja, en un fichero para el servidor MCP de cada
        run. Se escribe la primera vez; None si no se puede (el servidor va sin extensiones)."""
        if self._config_ruta is None and not (self._config_intentada and not self.cfg.extensiones):
            self._config_intentada = True
            ruta = self.runs_dir.parent / nombre_efectiva(self.cfg.data_dir)
            try:
                self._config_ruta = guardar_efectiva(self.cfg, ruta)
            except OSError:
                log.exception("no se pudo escribir la config efectiva en %s", ruta)
        return self._config_ruta

    def config_cambiada(self) -> None:
        """La config cambió en caliente (un proyecto nuevo): se reescribe la que leen los
        servidores MCP y `bandeja tablero` de los runs."""
        if self._config_ruta is not None:
            self._config_ruta, self._config_intentada = None, False
            self._config_efectiva()

    # --- sesiones --------------------------------------------------------------

    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str:
        """Sin `model`, el de su tipo en Ajustes y lo sigue en cada run (`modelAuto`);
        con `model` (el usuario lo eligió en el chat, o una escalada con motivo), ese se queda.
        `scope` vacío: conversación sin proyecto (`argv_ligera`), en una carpeta propia y vacía."""
        sid = str(uuid.uuid4())
        tipo = modelos.tipo_de_sesion(self.store, task_id)
        tarea = self.store.get("tasks", task_id) if task_id else None
        area = areas.area_de_sesion(tarea["data"], owner) if tarea else ""
        self.store.set(
            "sessions",
            sid,
            {
                "scope": scope,
                "title": title,
                "task": task_id,
                "owner": owner,
                "cwd": str(self.cfg.scope(scope).repo if scope else self.cfg.dir_sin_proyecto),
                "model": model or self._modelo_de_tipo(tipo, scope, owner),
                "tipo": tipo,
                "modelAuto": model is None,
                **(
                    {"esfuerzo": dict(modelos.ESFUERZO_CONVERSACION)}
                    if tipo == "conversacion"
                    else {}
                ),
                "agent": agente_para(self.cfg, owner, area) if scope else None,
                **({"area": area} if area else {}),
                "createdAt": ahora_iso(),
                "started": False,
                "auto": False,  # La marcan como automática quien la lanza sin el usuario
            },
            None,
        )
        return sid

    def _pista_area(self, sesion: dict[str, Any]) -> list[str]:
        """La skill del área con la que se abrió la sesión, si no tiene agente de rol."""
        area = sesion.get("area")
        con_agente = agente_vigente(self.cfg, sesion.get("agent"))
        return [areas.pista_skill(area)] if area in areas.AREAS and not con_agente else []

    def _modelo_de_tipo(self, tipo: str, scope: str, owner: str = "") -> str:
        """Modelo de Ajustes para el tipo; sin config válida, el del rol (`models` del núcleo)."""
        try:
            return modelos.modelo_de_tipo(self.store, tipo, scope)
        except Exception:
            log.exception("modelo de %s: se usa el del rol", tipo)
            return modelo_para(self.cfg, owner)

    def _ultimo(self, session_id: str, run: dict[str, Any], respuesta: bool = False) -> None:
        """El estado del último run va en la sesión: la lista del chat avisa de las que terminaron
        sin tener que cargar los runs (que traen sus pasos). Con `respuesta`, la de Claude cuenta
        como último mensaje (la lista se ordena por él)."""
        # Un run que empieza o acaba no tiene subagentes en marcha.
        cambios: dict[str, Any] = {"lastRun": run, "subagentes": 0}
        self._subagentes[session_id] = 0
        if respuesta and run.get("endedAt"):
            cambios["lastMessageAt"] = run["endedAt"]
        try:  # es un aviso: si falla, el run y la cola siguen
            if self.store.get("sessions", session_id) is not None:
                self._actualizar("sessions", session_id, cambios)
        except Exception:
            log.exception("no se pudo guardar lastRun en la sesión %s", session_id)

    def _ensenado(self, session_id: str, pasos: Pasos) -> None:
        """Lo que el turno en marcha ya enseñó va a su run en cuanto se enseña, para que salga en
        el Feed sin esperar a que acabe (puede tardar horas). `_cerrar` lo cambia por `steps`."""
        vivo = self._vivos.get(session_id)
        if vivo is None:
            return
        # Solo la tarjeta: la ruta del equipo y el prompt del paso no hacen falta aquí.
        lista = [
            {c: p[c] for c in ("id", "isError", "visual", "visuales") if c in p}
            for p in pasos.lista()
            if "visual" in p or "visuales" in p
        ]
        try:  # es un aviso: si falla, el run sigue y al acabar sale igual
            run = self.store.get("runs", vivo.rid)
            previo = ((run["data"] if run else {}).get("ensenado") or {}).get("pasos") or []
            if lista == previo[: len(lista)]:
                return  # al releer el log tras un reinicio: ya estaba, con su hora
            self._actualizar("runs", vivo.rid, {"ensenado": {"at": ahora_iso(), "pasos": lista}})
        except Exception:
            log.exception("no se pudo guardar lo enseñado en el run %s", vivo.rid)

    def _ultimo_mensaje(self, session_id: str, at: str) -> None:
        try:  # como `_ultimo`: el orden de la lista no tumba el envío
            self._actualizar("sessions", session_id, {"lastMessageAt": at})
        except Exception:
            log.exception("no se pudo guardar lastMessageAt en la sesión %s", session_id)

    def _pregunta_contestada(
        self, session_id: str, contestadas: Collection[str] | None = None
    ) -> None:
        """Un mensaje del usuario, sea la respuesta a la pregunta con botones o cualquier otro, la
        cierra para la Bandeja. `_pregunta_pendiente` la deja puesta al acabar el run.

        Una conversación puede tener varias sin contestar (cartas sueltas). Una respuesta a unas
        (`contestadas`) deja el resto pendientes; cualquier otro mensaje las cierra todas."""
        try:
            doc = self.store.get("sessions", session_id)
            if doc is None or "preguntaPendiente" not in doc["data"]:
                return
            pend = doc["data"]["preguntaPendiente"]
            if contestadas and not set(contestadas) & set(ids_pendientes(pend)):
                return  # contesta a una que ya no esperaba: las demás siguen
            nueva = pendiente_sin(pend, contestadas or ())
            if nueva is not None:
                self._actualizar("sessions", session_id, {"preguntaPendiente": nueva})
            else:
                self._actualizar(
                    "sessions", session_id, {"preguntaPendiente": {"__delete__": True}}
                )
        except Exception:
            log.exception("no se pudo cerrar la pregunta pendiente de la sesión %s", session_id)

    def _mensaje_de_claude(self, session_id: str) -> None:
        """Un mensaje de Claude a mitad del run también es el último mensaje."""
        ahora = time.monotonic()
        previo = self._latido_lista.get(session_id)
        if previo is not None and ahora - previo < LATIDO_LISTA_S:
            return
        self._latido_lista[session_id] = ahora
        self._ultimo_mensaje(session_id, ahora_iso())

    def _pregunta_pendiente(self, session_id: str, doc: Doc, pasos: Pasos) -> None:
        """Si el run acabó con una pregunta con botones, la sesión la señala para que la
        Bandeja la muestre sin leer los pasos de todos los runs. Un mensaje posterior del usuario
        (encolado o ya en marcha) la deja sin responder, salvo que conteste a otra pregunta o sea
        la sesión que sigue sola: lo mismo que `cierraPreguntas` en el chat."""
        tool = pasos.ultima_pregunta()
        if tool is None:
            return
        anteriores = [i for i in pasos.preguntas() if i != tool][-PENDIENTES_MAX:]
        creado = str(doc["data"].get("createdAt") or "")
        try:  # es un aviso: si falla, el run y la cola siguen
            posteriores = [
                d["data"]
                for d in self.store.query("runs", [("session", "==", session_id)], sin=("steps",))
                if str(d["data"].get("createdAt") or "") > creado and not no_cierra(d["data"])
            ]
            sesion = self.store.get("sessions", session_id)
            if sesion is None or any(not d.get("respondeA") for d in posteriores):
                return
            # Las de este run que ya se contestaron mientras acababa no vuelven a esperar
            contestadas = {
                str(i)
                for d in posteriores
                for i in (d["respondeA"], *(d.get("tambienRespondeA") or ()))
            }
            # Las que seguían sin contestar de runs anteriores (se contestó otra) se quedan delante
            previa = sesion["data"].get("preguntaPendiente")
            nuevas = [i for i in (*anteriores, tool) if i not in contestadas]
            if not nuevas:
                return
            origenes = {i: origen_de(previa, i) for i in ids_pendientes(previa) if i not in nuevas}
            hora = str(doc["data"].get("endedAt") or ahora_iso())
            ids = [*origenes, *nuevas]
            origenes.update({i: (doc["id"], hora) for i in nuevas})
            self._actualizar(
                "sessions", session_id, {"preguntaPendiente": pendiente_de(ids, origenes)}
            )
        except Exception:
            log.exception("no se pudo guardar la pregunta pendiente de la sesión %s", session_id)

    def rellenar_actividad(self) -> int:
        """Una vez, al arrancar: las sesiones de antes toman su último mensaje de sus
        runs (o, sin runs, la hora de creación). Devuelve cuántas se rellenaron."""
        faltan = [d for d in self.store.list("sessions") if not d["data"].get("lastMessageAt")]
        if not faltan:
            return 0
        ultimo: dict[str, str] = {}
        for run in self.store.list("runs", sin=("steps",)):
            r = run["data"]
            at = max(str(r.get("endedAt") or ""), str(r.get("createdAt") or ""))
            sid = str(r.get("session") or "")
            if at > ultimo.get(sid, ""):
                ultimo[sid] = at
        for d in faltan:
            at = ultimo.get(d["id"]) or str(d["data"].get("createdAt") or "")
            if at:
                self._actualizar("sessions", d["id"], {"lastMessageAt": at})
        return len(faltan)

    def _actualizar(self, coll: str, doc_id: str, cambios: dict[str, Any]) -> Doc:
        for _ in range(5):
            doc = self.store.get(coll, doc_id)
            if doc is None:
                raise KeyError(f"{coll}/{doc_id} no existe")
            try:
                return self.store.update(coll, doc_id, cambios, doc["version"])
            except VersionConflict:
                continue
        raise RuntimeError(f"{coll}/{doc_id}: demasiados conflictos de versión")

    # --- runs ------------------------------------------------------------------

    def _ultimo_turno(self, session_id: str, sesion: dict[str, Any]) -> str:
        """El turno detrás del que va uno nuevo: el último que espera o está en marcha y, si no hay
        ninguno, `lastRun`. Este no cambia hasta que un run arranca: dos mensajes encolados antes
        se saltarían el primero."""
        pendientes = self.store.query(
            "runs",
            [("session", "==", session_id), ("status", "in", ["queued", "running"])],
            sin=("steps",),
        )
        if pendientes:
            return max(pendientes, key=lambda d: str(d["data"].get("createdAt") or ""))["id"]
        return str((sesion.get("lastRun") or {}).get("id") or "")

    async def start(
        self,
        session_id: str,
        prompt: str,
        display: str | None = None,
        adjuntos: list[dict[str, Any]] | None = None,
        responde_a: str | None = None,
        respuestas: list[dict[str, Any]] | None = None,
        origen: str | None = None,
        tambien_responde_a: list[str] | None = None,
        deja_pendientes: bool = False,
    ) -> str:
        """Encola `prompt`; `display` es lo que verá el usuario en el chat (si no, el prompt).

        `responde_a` es el `tool_use_id` de la pregunta con botones que contesta este mensaje, y
        `respuestas` lo que eligió (para marcar la tarjeta como respondida).
        `tambien_responde_a`: las demás preguntas de un grupo que este mensaje cierra.
        `deja_pendientes`: este mensaje no contesta a ninguna ni las cierra.

        `adjuntos` (de `Adjuntos.resolver`) van al final del prompt con su ruta, solo en lo que
        recibe `claude`: el run guarda el prompt y los adjuntos sin las rutas del PC.
        """
        sesion_doc = self.store.get("sessions", session_id)
        if sesion_doc is None:
            raise KeyError(i18n.t("sesión desconocida: {0}").format(session_id))
        if self.cfg.quitado(sesion_doc["data"].get("scope")):
            # Sin su config iría con los permisos de git de todos, y puede que los suyos sean menos.
            raise ValueError(i18n.t(proyectos.QUITADO))
        tipo = modelos.tipo_de_run(sesion_doc["data"], prompt)  # Se mide por tipo
        # El enlace ejecución → tarea es un dato, no algo que haya que deducir del texto
        tarea = sesion_doc["data"].get("task") or sesion_doc["data"].get("review")
        # el `tamano` de una sesión de revisión es el de la revisión, no el de la tarea
        tamano = None if sesion_doc["data"].get("review") else sesion_doc["data"].get("tamano")
        creado = ahora_iso()
        rid = str(uuid.uuid4())
        entrada = prompt + self._pistas(sesion_doc["data"], prompt) + bloque(adjuntos or [])
        vivo = self._en_vivo(session_id, prompt, origen)
        # Contestar una carta no deja atrás lo que enseñó el turno anterior: sigue por juzgar
        sigue = responde_a or deja_pendientes or origen in ORIGENES_SOLA
        tras = self._ultimo_turno(session_id, sesion_doc["data"]) if sigue else ""
        self.store.set(
            "runs",
            rid,
            {
                "session": session_id,
                "status": "queued",
                "prompt": prompt,
                **({"display": display} if display is not None else {}),
                **({"adjuntos": [Adjuntos.publico(a) for a in adjuntos]} if adjuntos else {}),
                **({"respondeA": responde_a} if responde_a else {}),
                **(
                    {"tambienRespondeA": list(tambien_responde_a)}
                    if responde_a and tambien_responde_a
                    else {}
                ),
                **({"respuestas": respuestas} if responde_a and respuestas else {}),
                **({"origen": origen} if origen else {}),
                **({"dejaPendientes": True} if deja_pendientes else {}),
                **({"tras": tras} if tras else {}),
                "tipo": tipo,
                **({"tarea": str(tarea)} if tarea else {}),
                **({"tamano": tamano} if tarea and tamano in ("S", "M", "L") else {}),
                # Va al `claude` en marcha; `proceso` es su log, por si hay un reinicio.
                **({"inyectado": True, "proceso": vivo.log.stem} if vivo else {}),
                # Un run inyectado no pasa por `_ejecutar`: el modelo es el del `claude` en marcha.
                **(
                    {
                        "modelo": sesion_doc["data"].get("contesta")
                        or sesion_doc["data"].get("model")
                    }
                    if vivo
                    else {}
                ),
                "createdAt": creado,
            },
            None,
        )
        self._ultimo_mensaje(session_id, creado)
        if responde_a:
            self._pregunta_contestada(session_id, {responde_a, *(tambien_responde_a or [])})
        elif origen not in ORIGENES_SOLA and not deja_pendientes:  # seguir sola no contesta a nada
            self._pregunta_contestada(session_id)
        if vivo is not None and vivo.proc.escribir(
            mensaje_stdin(rid, entrada, ya=vivo.admite_ya and not vivo.compactando)
        ):
            vivo.pendientes[rid] = entrada
            self._fin.setdefault(rid, asyncio.Event())
        else:
            if vivo is not None:  # el proceso acaba de cerrarse: a la cola, como antes
                self._fuera_del_proceso(rid)
            self._encolar(session_id, rid, entrada)
        return rid

    def _pistas(self, s: Mapping[str, Any], prompt: str) -> str:
        """Las notas de quien escucha para este mensaje; nada en lo que nadie ha escrito a mano."""
        if s.get("auto") and not s.get("usuarioAt"):
            return ""
        escuchas = self.registro.escuchas(sin_proyecto=s.get("scope") is None)
        return "".join(e.pista(prompt) for e in escuchas if e.pista)

    def _fuera_del_proceso(self, rid: str) -> None:
        """Un mensaje que iba al `claude` en marcha y no llegó a entrar vuelve a ser de la cola."""
        self._actualizar(
            "runs", rid, {"inyectado": {"__delete__": True}, "proceso": {"__delete__": True}}
        )

    def _en_vivo(self, session_id: str, prompt: str, origen: str | None) -> _Vivo | None:
        """El `claude` en marcha de la sesión, si este mensaje puede entrar en él. Solo
        los del usuario: no las órdenes («/compact») ni los automáticos, y nunca adelantando a lo
        que ya espera en la cola."""
        vivo = self._vivos.get(session_id)
        cola = self._colas.get(session_id)
        if vivo is None or not vivo.admite() or origen or prompt.lstrip().startswith("/"):
            return None
        if (cola is not None and not cola.empty()) or vivo.rid in self._parados:
            return None
        sesion = self.store.get("sessions", session_id)
        if sesion is not None and self.registro.frena_run(self.store, sesion["data"]):
            return None  # a la cola: `_ejecutar` lo cierra con el motivo
        return vivo

    def _encolar(self, session_id: str, rid: str, entrada: str, primero: bool = False) -> None:
        # setdefault: quien ya espera este run (un mensaje que volvió a la cola) sigue esperando.
        self._fin.setdefault(rid, asyncio.Event())
        if primero:  # vuelve a la cola por delante de lo que llegó después
            cola = self._colas.setdefault(session_id, asyncio.Queue())
            resto = [cola.get_nowait() for _ in range(cola.qsize())]
            for item in [(rid, entrada), *resto]:
                cola.put_nowait(item)
            worker = self._workers.get(session_id)
            if worker is None or worker.done():
                self._workers[session_id] = asyncio.create_task(self._worker(session_id))
            return
        self._colas.setdefault(session_id, asyncio.Queue()).put_nowait((rid, entrada))
        worker = self._workers.get(session_id)
        if worker is None or worker.done():
            self._workers[session_id] = asyncio.create_task(self._worker(session_id))

    async def wait(self, run_id: str) -> Doc:
        evento = self._fin.get(run_id)
        if evento is not None:
            await evento.wait()
        doc = self.store.get("runs", run_id)
        if doc is None:
            raise KeyError(run_id)
        return doc

    def busy(self, session_id: str) -> bool:
        worker = self._workers.get(session_id)
        return worker is not None and not worker.done()

    async def stop(self, session_id: str) -> int:
        """Para la sesión como Esc en Claude Code: corta el run en marcha y descarta la cola.

        El run en marcha queda `stopped` con los pasos que ya hizo, y la sesión sigue: el
        siguiente mensaje la retoma con `--resume`. Devuelve cuántos runs se pararon.
        """
        vivos = {
            d["id"]
            for d in self.store.query("runs", [("session", "==", session_id)], sin=("steps",))
            if d["data"].get("status") in ("queued", "running") and d["id"] in self._fin
        }
        vivos -= self._parados | self._resueltos
        self._parados |= vivos
        for rid in vivos:  # el que espera plaza no se queda dormido hasta que salga otro run
            aviso = self._despertar.get(rid)
            if aviso is not None:
                aviso.set()
        en_marcha = self._procs.get(session_id)
        if en_marcha is not None and en_marcha[0] in vivos:
            await self._cortar(en_marcha[1])
        return len(vivos)

    @staticmethod
    async def _cortar(proc: Proceso) -> None:
        """SIGTERM al grupo para que `claude` cierre su sesión; si no sale a tiempo, SIGKILL.

        Va por el pgid guardado: sirve también con un run readoptado tras un reinicio.
        """
        proc.senal(signal.SIGTERM)
        try:
            await asyncio.wait_for(proc.wait(), ESPERA_PARAR_S)
        except TimeoutError:
            proc.senal(signal.SIGKILL)

    async def _esperar_plaza(self, session_id: str, rid: str) -> bool:
        """Pide una de las plazas globales. Devuelve si la tiene (hay que soltarla al
        acabar) o `False` si lo pararon (Esc) mientras esperaba: no se queda dormido hasta que
        salga otro run."""
        if rid in self._parados:
            return False
        if not self._plazas.locked():
            await self._plazas.acquire()  # hay plaza: no espera
            self._plazas_en_uso += 1
            return True
        espera = {"enMarcha": self._plazas_en_uso, "tope": self.tope_runs()}
        self.esperando_plaza.add(session_id)  # antes de escribir el run: la web relee al cambiar
        try:
            self._actualizar("runs", rid, {"esperaPlaza": espera})
            self._publicar(session_id, {"type": "cola", "run": rid, **espera})  # Dice por qué
        except BaseException:  # sin esto, se quedaría «En cola» para siempre
            self.esperando_plaza.discard(session_id)
            raise
        aviso = self._despertar.setdefault(rid, asyncio.Event())
        plaza = asyncio.ensure_future(self._plazas.acquire())
        parada = asyncio.ensure_future(aviso.wait())
        try:
            await asyncio.wait({plaza, parada}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            self._despertar.pop(rid, None)
            self.esperando_plaza.discard(session_id)
            parada.cancel()
            plaza.cancel()
            resultado = (await asyncio.gather(plaza, return_exceptions=True))[0]
            if resultado is True and sys.exc_info()[0] is not None:
                self._plazas.release()  # cancelaron al worker justo al darle plaza: no se pierde
        if resultado is True:  # con plaza, aunque lo hayan parado a la vez: el worker lo descarta
            self._plazas_en_uso += 1
            return True
        return False

    async def _esperar_motor(self, session_id: str, rid: str) -> None:
        """Un mensaje que llega con el motor de su conversación apartado por un 429 pasajero espera
        en `queued` (y lo dice) a que vuelva: lanzarlo ya lo pasaría a Claude, sin el hilo. Parar
        (Esc) lo saca de la espera."""
        sesion = self.store.get("sessions", session_id)
        d = sesion["data"] if sesion else {}
        if not (d.get("motor") or codex.es_externo(d.get("model"))):
            return  # va por Claude: sin ningún `await`, para no alterar el orden de la cola
        try:
            await asyncio.to_thread(codex.estado)  # fuera del bucle; luego sale de su caché
            run = self.store.get("runs", rid)
            tipo = str(run["data"].get("tipo") or "") if run else ""
            while rid not in self._parados and (pausa := self._pausa_pasajera(session_id, tipo)):
                sesion = self.store.get("sessions", session_id)
                d = sesion["data"] if sesion else {}
                motor = d.get("motor") or codex.motor_de(str(d.get("model")))
                espera = {"motor": motor, "segundos": int(pausa) + 1}
                self._actualizar("runs", rid, {"esperaMotor": espera})
                self._publicar(session_id, {"type": "cola", "run": rid, **espera})
                aviso = self._despertar.setdefault(rid, asyncio.Event())
                try:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(aviso.wait(), pausa)
                finally:
                    self._despertar.pop(rid, None)
            if run and "esperaMotor" in self.store.get("runs", rid)["data"]:  # type: ignore[index]
                # Si no, al esperar plaza después seguiría diciendo que Codex pide una pausa.
                self._actualizar("runs", rid, {"esperaMotor": {"__delete__": True}})
        except Exception:
            log.exception("run %s: no se pudo esperar a su motor; sale ya", rid)

    async def resumir(
        self,
        texto: str,
        sistema: str,
        scope: str | None = None,
        *,
        modelo: str = "haiku",
        esfuerzo: str | None = None,
        espera_s: float | None = None,
        medida: dict[str, Any] | None = None,
    ) -> str | None:
        """Una pregunta suelta a Claude (Haiku si no se dice) por el camino ligero, sin ninguna
        herramienta ni sesión guardada. Cuenta como un run: espera su plaza. None si falla o tarda
        más de `espera_s`.

        Con `scope`, sus tokens cuentan en el consumo de ese proyecto. El límite lo mira antes
        quien llama."""
        await self._plazas.acquire()
        self._plazas_en_uso += 1
        try:
            argv = argv_ligera(
                session_id=None,
                resume=False,
                model=modelo,
                cfg=self.cfg,
                herramientas=(),
                sistema=sistema,
            )
            argv[0] = self.claude_bin
            if esfuerzo:
                argv += ["--effort", esfuerzo]
            env = scrubbed_env({"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"})
            env.pop("BANDEJA_SCOPE", None)
            self.cfg.adjuntos.mkdir(parents=True, exist_ok=True, mode=0o700)

            def apuntar(tokens: dict[str, dict[str, int]]) -> None:
                if scope:
                    gasto = {"scope": scope, "createdAt": ahora_iso(), "tokens": tokens}
                    self.store.set(GASTOS_SUELTOS, str(uuid.uuid4()), gasto, None)

            entrada = mensaje_stdin(str(uuid.uuid4()), texto)
            return await preguntar_contando(argv, entrada, env, espera_s, apuntar, medida)
        finally:
            self._plazas_en_uso -= 1
            self._plazas.release()

    async def _worker(self, session_id: str) -> None:
        cola = self._colas[session_id]
        while not cola.empty():
            rid, prompt = cola.get_nowait()
            try:
                try:
                    await self._turno(session_id, rid, prompt)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    # Una excepción suelta mataba la tarea del worker: el run se quedaba en
                    # `queued` o `running` y la cola de la sesión no volvía a andar.
                    log.exception("run %s: fallo del núcleo antes o después de lanzar claude", rid)
                    self._fallo_del_run(session_id, rid, exc)
            finally:
                self._fin[rid].set()

    async def _turno(self, session_id: str, rid: str, prompt: str) -> None:
        # Un run readoptado ya está vivo (lo lanzó antes del reinicio): no espera plaza.
        if rid in self._readopcion:
            await self._ejecutar(session_id, rid, prompt)
            await self._foto(session_id, "turno")
            return
        await self._esperar_motor(session_id, rid)  # antes de la plaza: quien espera no la ocupa
        # Sin plaza libre, el run sigue en `queued` (y lo dice) hasta que salga
        tiene_plaza = await self._esperar_plaza(session_id, rid)
        try:
            if rid in self._parados:  # parado mientras esperaba: no se lanza
                self._parados.discard(rid)
                doc = self._actualizar("runs", rid, {"status": "stopped", "endedAt": ahora_iso()})
                self._publicar(session_id, {"type": "done", "run": doc})
            else:
                # Antes, para tener a dónde volver; después, lo que haya cambiado el turno.
                await self._foto(session_id, "antes")
                await self._ejecutar(session_id, rid, prompt)
                await self._foto(session_id, "turno")
        finally:
            if tiene_plaza:
                self._plazas_en_uso -= 1
                self._plazas.release()

    async def _foto(self, session_id: str, tipo: str) -> None:
        """La versión automática del proyecto de la conversación (`versiones`)."""
        sesion = self.store.get("sessions", session_id)
        scope = str(sesion["data"].get("scope") or "") if sesion else ""
        if scope:
            await asyncio.to_thread(versiones.foto_de_turno, self.cfg, scope, tipo)

    def _fallo_del_run(self, session_id: str, rid: str, exc: Exception) -> None:
        """El run falló por un error del núcleo: pasa a `failed` con el motivo visible en el chat,
        y el worker sigue con la cola. Nunca lanza (cerrarlo es lo último que se intenta)."""
        self._parados.discard(rid)
        motivo = i18n.t("error del núcleo: {0}").format(exc or type(exc).__name__)
        try:
            run = self.store.get("runs", rid)
            if run is not None and run["data"].get("status") in ("done", "failed", "stopped"):
                return  # ya estaba cerrado (falló algo después de cerrarlo)
            sesion = self.store.get("sessions", session_id)
            s = sesion["data"] if sesion else {}
            self._cerrar(
                session_id,
                rid,
                None,
                motivo,
                Pasos(s.get("cwd") or "", self._persona_de(s), self.registro.etiqueta_persona),
                0.0,
            )
            return
        except Exception:
            log.exception("run %s: no se pudo cerrar con _cerrar", rid)
        try:  # el último recurso: que al menos no quede en `queued` ni `running`
            doc = self._actualizar(
                "runs", rid, {"status": "failed", "error": motivo, "endedAt": ahora_iso()}
            )
            self._publicar(session_id, {"type": "done", "run": doc})
        except Exception:
            log.exception("run %s: tampoco se pudo marcar como fallido", rid)

    def _publicar(self, session_id: str, evento: dict[str, Any]) -> None:
        if evento["type"] == "start":
            self._en_curso[session_id] = []
        if evento["type"] == "done":
            self._en_curso.pop(session_id, None)
        else:
            self._guardar_en_curso(self._en_curso.setdefault(session_id, []), evento)
        for q in self._subs.get(session_id, []):
            q.put_nowait(evento)

    @staticmethod
    def _guardar_en_curso(lista: list[dict[str, Any]], evento: dict[str, Any]) -> None:
        """Acotado: el texto seguido se junta en un evento y, pasado el tope, se deja de guardar."""
        if lista and lista[-1].get("cerrado"):
            return
        if evento["type"] == "text" and lista and lista[-1]["type"] == "text":
            # Un dict nuevo: el anterior puede estar aún en la cola de algún suscriptor.
            lista[-1] = {"type": "text", "delta": lista[-1]["delta"] + evento["delta"]}
            return
        if len(lista) >= EN_CURSO_MAX:
            lista.append({"type": "text", "delta": i18n.t(AVISO_DIRECTO), "cerrado": True})
            return
        lista.append(evento)

    async def subscribe(self, session_id: str) -> AsyncIterator[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        for ev in self._en_curso.get(session_id, []):
            q.put_nowait(ev)
        self._subs.setdefault(session_id, []).append(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._subs[session_id].remove(q)

    def _con_carpeta(self, session_id: str, s: dict[str, Any]) -> dict[str, Any]:
        """Un chat sigue aunque se haya movido su carpeta: pasa a la de su proyecto, o a la de sin
        proyecto si no tiene (`claude --resume` lo encuentra también desde otra). Si su proyecto
        está quitado o falta su carpeta (disco sin montar), no se toca: al volver sigue."""
        cwd = str(s.get("cwd") or "")
        if not cwd or Path(cwd).is_dir() or self.cfg.quitado(s.get("scope")):
            return s
        ficha = self.cfg.scopes.get(str(s.get("scope") or ""))
        if ficha is not None:
            if not ficha.repo.is_dir():
                return s
            nueva = ficha.repo
        else:
            nueva = self.cfg.dir_sin_proyecto
            nueva.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._actualizar("sessions", session_id, {"cwd": str(nueva)})
        return {**s, "cwd": str(nueva)}

    async def _ejecutar(self, session_id: str, rid: str, prompt: str) -> None:
        if rid in self._readopcion:  # vivo desde antes del reinicio: se sigue, no se relanza
            self._readopcion.discard(rid)
            await self._readoptar(session_id, rid)
            return
        sesion = self.store.get("sessions", session_id)
        assert sesion is not None
        s = self._con_carpeta(session_id, sesion["data"])
        if self.cfg.extensiones and self._config_efectiva() is None:
            # Sin la config efectiva, `bandeja tablero` y el servidor MCP del run no sabrían qué
            # cierran las extensiones (datos personales, ajustes del usuario): no se lanza.
            logging.getLogger("bandeja.runner").error(
                "run %s: sin config efectiva, no se lanza", rid
            )
            self._cerrar(
                session_id,
                rid,
                None,
                i18n.t(SIN_CONFIG_EFECTIVA),
                Pasos(s["cwd"], self._persona_de(s), self.registro.etiqueta_persona),
                0.0,
            )
            return
        if motivo := self.registro.frena_run(self.store, s):
            pasos = Pasos(s["cwd"], self._persona_de(s), self.registro.etiqueta_persona)
            self._cerrar(session_id, rid, None, motivo, pasos, 0.0)
            return
        # Se quitó con el mensaje ya aceptado, o se reinició con él en la cola.
        if self.cfg.quitado(s.get("scope")):
            pasos = Pasos(s["cwd"], self._persona_de(s), self.registro.etiqueta_persona)
            self._cerrar(session_id, rid, None, i18n.t(proyectos.QUITADO), pasos, 0.0)
            return
        modelo = self._modelo_del_run(session_id, rid, s)
        # El esfuerzo va por modelo: si contesta otro (se agotó, cambió Ajustes), va con el suyo.
        niveles = s.get("esfuerzo") if isinstance(s.get("esfuerzo"), dict) else {}
        esfuerzo = str((niveles or {}).get(modelo) or "")
        scope = str(s.get("scope") or "") or None
        plugin: Path | None = None
        if scope is not None and self.cfg.plugin_dir is not None:
            modelos.podar_plugins(self.store, self.runs_dir.parent / "plugin")
            plugin = modelos.plugin_de_ejecucion(
                self.cfg.plugin_dir,
                self.store,
                modelos.carpeta_plugin(self.store, self.runs_dir.parent / "plugin", scope),
                scope,
            )
            if plugin == self.cfg.plugin_dir:  # no se pudo generar: sigue con los del plugin
                with contextlib.suppress(Exception):
                    self._actualizar("runs", rid, {"pluginFallback": True})
        await asyncio.to_thread(codex.estado)  # fuera del bucle; luego sale de su caché
        variante, regla_brevedad = brevedad.para_sesion(self.store, session_id, s)
        if variante and s.get(brevedad.CAMPO_SESION) != variante:  # queda anotada para medir
            with contextlib.suppress(Exception):
                self._actualizar("sessions", session_id, {brevedad.CAMPO_SESION: variante})
        sin_local = ""  # un modelo local que no puede correr: el run se cierra, no va a la nube
        # El asesor va siempre con Claude: el estado actual viaja en su prompt de sistema.
        from bandeja import asesor  # aquí dentro: `automaticas`, que él usa, importa este módulo

        es_asesor = scope is None and asesor.es_suya(s) and asesor.disponible(self.registro)
        es_asesor = es_asesor and asesor.leer(self.store)["encendido"]
        try:
            cadena = [] if es_asesor else self._cadena_opencode(session_id, rid, s)
        except _SinModeloLocal as exc:
            cadena, sin_local = [], str(exc)
        if es_asesor and codex.es_externo(modelo):
            modelo = asesor.leer(self.store)["modelo"]
        # Elegido uno de otro motor y contesta Claude: la web tiene que nombrar a quien contesta.
        suyo = codex.es_externo(s.get("model")) and not s.get("modelAuto")
        contesta = modelo if suyo and not cadena and not sin_local else None
        if contesta != s.get("contesta"):
            marca = contesta or {"__delete__": True}
            self._actualizar("sessions", session_id, {"contesta": marca})
        if not cadena and not s.get("started"):
            # Venía de Codex u OpenCode y no quedaba ninguno: Claude recibe lo ya hecho.
            anterior = opencode_adapter.contexto_de(self.estado_opencode(), session_id)
            if anterior:
                prompt = opencode_adapter.PREVIO.format(contexto=anterior, mensaje=prompt)
        # Lo que nadie ha escrito a mano (un tick, un triaje) no es algo que el usuario cuente.
        sin_usuario = bool(s.get("auto") and not s.get("usuarioAt"))
        escuchas = [] if sin_usuario else self.registro.escuchas(sin_proyecto=scope is None)
        skills = self._skills_del_run(s, prompt, sin_usuario)
        reglas_sesion = [] if sin_usuario else self.registro.reglas_sesion(s)
        reglas_siempre = self.registro.reglas_siempre(self.store, s)  # también en lo automático
        reglas_sesion += reglas_siempre
        if scope is None:
            self.cfg.dir_sin_proyecto.mkdir(parents=True, exist_ok=True, mode=0o700)
        cerrado = scope is not None and solo_carpeta.activo(self.cfg)
        motivo = ""
        if cerrado and sin_usuario:
            motivo = solo_carpeta.SIN_AUTOMATICAS
        elif cerrado and solo_carpeta.carpeta_amplia(self.cfg, Path(s["cwd"])):
            motivo = solo_carpeta.CARPETA_AMPLIA
        if solo_carpeta.activo(self.cfg) and cadena:
            motivo = solo_carpeta.SOLO_CLAUDE
        if motivo:
            pasos = Pasos(s["cwd"], self._persona_de(s), self.registro.etiqueta_persona)
            self._cerrar(session_id, rid, None, i18n.t(motivo), pasos, 0.0)
            return
        if cadena:  # El tipo corre con Codex u OpenCode; el adaptador habla como `claude`
            limpiar = self._preparar_limpieza(rid, s["cwd"])
            argv = self._argv_opencode(
                session_id, cadena, s["cwd"], limpiar["temporal"], solo_lectura=scope is None,
                esfuerzo={r: str(n) for r, n in (niveles or {}).items() if n and r in cadena},
                scope=scope,
                reglas=reglas_otros_motores(
                    Path(s["cwd"]) if scope is not None else None,
                    [
                        regla_brevedad,
                        *(self.registro.reglas() if scope is not None else []),
                        *reglas_siempre,  # las de los plugins no: se aceptaron para Claude
                    ],
                ),
            )  # fmt: skip
        elif es_asesor:
            if self._consumo_asesor is None:
                self._consumo_asesor = asesor.consumo_de(self.store, self.cfg)
            estado_actual = await asyncio.to_thread(
                asesor.foto,
                self.store,
                self.cfg,
                self.registro,
                datetime.now(UTC),
                self._consumo_asesor,
            )
            argv = argv_ligera(
                session_id=session_id,
                resume=bool(s.get("started")),
                model=modelo,
                cfg=self.cfg,
                herramientas=("Read",),  # los adjuntos: ni web ni nada que cambie algo
                sistema=asesor.SISTEMA,
                regla_brevedad=regla_brevedad,
                reglas_sesion=[*reglas_sesion, estado_actual],
                esfuerzo=esfuerzo,
                entorno_mcp=_entorno_mcp(self.store, session_id, self._config_efectiva()),
                crea_proyectos=True,
            )
            argv[0] = self.claude_bin
        elif scope is None:
            argv = argv_ligera(
                session_id=session_id,
                resume=bool(s.get("started")),
                model=modelo,
                cfg=self.cfg,
                regla_brevedad=regla_brevedad,
                escuchas=escuchas,
                entorno_mcp=_entorno_mcp(self.store, session_id, self._config_efectiva()),
                # Las de Scroll Builder, solo si el mensaje pide una: sus descripciones no se
                # pagan en cada chat sin proyecto.
                skills=[*skills, *([skills_propias()] if pide_propia(prompt) else [])],
                reglas_sesion=reglas_sesion,
                esfuerzo=esfuerzo,
                crea_proyectos=not sin_usuario,
            )
            argv[0] = self.claude_bin
        elif cerrado:
            argv = argv_solo_carpeta(
                session_id=session_id,
                resume=bool(s.get("started")),
                model=modelo,
                cfg=self.cfg,
                repo=Path(s["cwd"]),
                store=self.store,
                config_efectiva=self._config_efectiva(),
                deny=self.registro.permisos()[1],
                regla_unido=proyecto_nuevo.regla_unido(self.store, self.cfg, scope),
                regla_brevedad=regla_brevedad,
                esfuerzo=esfuerzo,
            )
            argv[0] = self.claude_bin
        else:
            argv = argv_claude(
                session_id=session_id,
                resume=bool(s.get("started")),
                model=modelo,
                agent=agente_vigente(self.cfg, s.get("agent")),
                cfg=self.cfg,
                data=self.data,
                repo=Path(s["cwd"]),
                plugin_dir=plugin,
                regla_modelos=modelos.regla_modelos(self.store, scope),
                regla_brevedad=regla_brevedad,
                scope=scope,
                reglas_extra=[
                    *([REGLA_IMAGINAR] if self.registro.proveedores("imagen") else []),
                    *self.registro.reglas(),
                    *(e.regla for e in escuchas),
                    *self._pista_area(s),
                    proyecto_nuevo.regla_unido(self.store, self.cfg, scope),
                    *reglas_sesion,
                ],
                store=self.store,
                config_efectiva=self._config_efectiva(),
                permisos_extra=self.registro.permisos(),
                skills=skills,
                esfuerzo=esfuerzo,
            )
            argv[0] = self.claude_bin
        env = scrubbed_env(
            {
                "BANDEJA_DATA_DIR": str(self.data),
                "BANDEJA_DB": str(self.store.path),
                # Quién es esta sesión: quien reclama algo desde dentro (un subagente, un comando)
                # puede dejar escrito de quién es, y el núcleo sabrá si sigue viva.
                "BANDEJA_SESSION": session_id,
                # `bandeja tablero` dentro del run lee de aquí las colecciones privadas y los
                # documentos protegidos de las extensiones.
                **({ENV_CONFIG: str(ruta)} if (ruta := self._config_efectiva()) else {}),
                "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH": str(PROFUNDIDAD),
                **({"BANDEJA_SCOPE": str(s["scope"])} if s.get("scope") else {}),
                **({opencode.ENV_CLAVES: str(self.cfg.claves_opencode)} if cadena else {}),
            }
        )
        if not s.get("scope"):
            env.pop("BANDEJA_SCOPE", None)  # el del entorno del núcleo no vale para este run
            # `--setting-sources ""` no apaga la memoria automática (la de la raíz git del cwd).
            env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
        env.update(self.registro.entorno_run(s))  # lo que pidan las extensiones (`entorno_run`)
        if cerrado:
            env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"  # vive fuera de la carpeta
        # `--add-dir` la necesita: sin la carpeta, `claude` no arranca.
        self.cfg.adjuntos.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Una conversación nueva de `claude` con proyecto puede nacer copiando una ya preparada, y
        # una retomada arrastra sus turnos anteriores: en los dos casos el `result` trae tokens que
        # no son de este run. Nunca las dos cosas a la vez.
        base, previo = None, None
        con_claude = not cadena and not sin_local
        if s.get("started") and con_claude:
            previo = self._acumulado(session_id)
        elif self.bases is not None and scope is not None and con_claude and not cerrado:
            argv, env, base = self.bases.preparar(argv, session_id, s["cwd"], env)
            previo = _tokens(base.tokens) if base else None
        run = self._actualizar(
            "runs",
            rid,
            {
                "status": "running",
                "startedAt": ahora_iso(),
                # Para que se vea en el hilo que una automática llevó instrucciones de un plugin.
                **(
                    {"skillsPlugins": [p.de for p in skills]}
                    if sin_usuario and skills and con_claude
                    else {}
                ),
                **({"copiaDe": base.sesion} if base else {}),
                **({"tokensBase": previo} if previo else {}),
            },
        )["data"]
        self._ultimo(session_id, {"id": rid, "status": "running"})
        self._publicar(session_id, _evento_start(rid, run))
        t0 = time.monotonic()
        pasos = Pasos(s["cwd"], self._persona_de(s), self.registro.etiqueta_persona)
        uso = Uso()
        uso.copia = base is not None
        if s.get("started"):  # con `--resume` el contexto trae todo el historial: no es un arranque
            uso.es_reanudado()
        if sin_local:
            self._cerrar(session_id, rid, None, sin_local, pasos, 0.0)
            return
        try:
            proc, log = await self._lanzar(rid, argv, s["cwd"], env, mensaje_stdin(rid, prompt))
        except (FileNotFoundError, PermissionError) as exc:
            self._limpiar(rid)
            # Un `FileNotFoundError` con `claude` en su sitio es de la carpeta, no del motor.
            falta = shutil.which(argv[0], path=env.get("PATH")) is None
            motivo = "sin_instalar" if falta else None
            if isinstance(exc, PermissionError):
                motivo = "no_arranca"
            self._cerrar(
                session_id,
                rid,
                None,
                i18n.t(NO_INSTALADO),
                pasos,
                time.monotonic() - t0,
                sin_respuesta=(self._motor_del_run(rid), motivo) if motivo else None,
            )
            return
        except Exception as exc:  # nada deja un run en `running` ni la cola parada
            self._limpiar(rid)
            self._cerrar(
                session_id,
                rid,
                None,
                i18n.t("error del núcleo: {0}").format(exc),
                pasos,
                0.0,
            )
            return
        proc.arbol = bool(cadena)
        # Lo que hace falta para readoptarlo si el núcleo se reinicia a mitad (el log ya se
        # guardó antes de lanzar: si se pierde el pid, se encuentra por su log).
        self._actualizar("runs", rid, {"pid": proc.pid, "pgid": proc.pgid, "pidStart": proc.inicio})
        await self._seguir(
            session_id,
            rid,
            proc,
            log,
            bool(s.get("started")),
            pasos,
            uso,
            self.cfg.run_timeout_s,
            lambda: time.monotonic() - t0,
            entrada=prompt,
            una_vez=bool(cadena),
            base=previo,
        )
        # Si la cadena saltó de motor dentro del run, la conversación se queda con el que contestó.
        if cadena and (
            motor := opencode_adapter.motor_de_sesion(self.estado_opencode(), session_id)
        ):
            self._actualizar("sessions", session_id, {"motor": motor})

    def _skills_del_run(
        self, s: Mapping[str, Any], prompt: str, sin_usuario: bool
    ) -> list[PaqueteClaude]:
        """En una conversación, las de todos los plugins. En una automática, solo las de los que la
        persona encendió; quien revisa o juzga no lleva ninguna: no debe trabajar con las mismas
        instrucciones que lo revisado, ni con las de un tercero."""
        # Antes que `sin_usuario`: que la persona escriba en una revisión no la vuelve una charla.
        if any(s.get(c) for c in ("review", "juez", "juezRetro")):
            return []
        if s.get("auto") and modelos.tipo_de_run(s, prompt) == "supervision":
            return []
        if not sin_usuario:
            return self.registro.skills()
        return [p for p in self.registro.skills() if p.automaticas]

    def _acumulado(self, session_id: str) -> dict[str, dict[str, int]] | None:
        """Los tokens que `claude` ya lleva sumados en esta conversación, según sus runs."""
        previos = self._acumulados(session_id)
        return previos[-1] if previos else None

    def _acumulados(self, session_id: str) -> list[dict[str, dict[str, int]]]:
        """El total acumulado tras cada run acabado, del más antiguo al último."""
        runs = [
            d["data"]
            for d in self.store.query("runs", [("session", "==", session_id)], sin=("steps",))
            if d["data"].get("motor") not in ("codex", "opencode") and d["data"].get("endedAt")
        ]
        out = []
        for run in sorted(runs, key=lambda r: str(r["endedAt"])):
            if "tokensAcumulados" in run:
                out.append(dict(run["tokensAcumulados"]))
            # Runs de antes de guardarlo: su `result` completo es la base más lo suyo.
            elif run.get("tokens") and not run.get("tokensParciales"):
                out.append(_sumar(run.get("tokensBase") or {}, run["tokens"]))
        return out

    def _cadena_opencode(self, session_id: str, rid: str, s: dict[str, Any]) -> list[str]:
        """Los modelos de Codex u OpenCode con los que corre este run, o `[]` si corre con Claude.

        Una sesión que ya corre con uno de esos motores (`motor`) lleva la cadena de su tipo: el
        adaptador prefiere los de su motor y, si no queda ninguno libre, sigue con los demás. Si no
        queda ningún modelo utilizable, o su tipo ya no tiene de ese motor, pasa a Claude (con lo
        ya hecho). Una sesión nueva sale de Claude si hay cadena para su tipo, tiene `modelAuto`
        (un modelo elegido a mano es el que se usa) y queda algún modelo de la cadena utilizable
        (programa instalado, con sesión o clave y sin agotar).

        Un modelo de este equipo nunca se cambia solo por uno de Claude: si la conversación empezó
        en él se queda, y si no puede correr, el run se cierra con el motivo.

        Sin proyecto solo vale Codex (en solo lectura), elegido a mano o primero en la cadena:
        sin eso, va con Claude. OpenCode trae sus herramientas y aquí no entra."""
        elegido = str(s.get("model") or "")
        a_mano = not s.get("modelAuto") and codex.es_externo(elegido)
        suelta = s.get("scope") == ""
        guardada = [str(r) for r in s.get("cadena") or []]
        cadena: list[str] = []

        def en_equipo() -> str:
            """El modelo local que manda en este run (o ""): con él no se cae nunca en Claude."""
            candidatos = [elegido] if a_mano else [*guardada[:1], *cadena[:1]]
            return next((r for r in candidatos if opencode.es_local(r)), "")

        try:
            run = self.store.get("runs", rid)
            tipo = str((run["data"].get("tipo") if run else None) or s.get("tipo") or "")
            cadena = modelos.cadena_de_tipo(self.store, tipo)
            primero_codex = codex.es_codex(next(iter(cadena), None))
            if suelta:
                cadena = [x for x in cadena if codex.es_codex(x)]
            motor = str(s.get("motor") or "") or None
            if motor:  # el que de verdad contestó manda sobre el apuntado al lanzar
                real = opencode_adapter.motor_de_sesion(self.estado_opencode(), session_id)
                motor = real or motor
            manual = (
                a_mano
                and (not suelta or codex.es_codex(elegido))
                and (not codex.es_codex(elegido) or tipo in modelos.TIPOS_CODEX)
            )
            if manual and opencode.es_local(elegido):
                # Uno local nunca pasa a la nube sin decirlo: si algo falta, lo dice el adaptador.
                if s.get("started") and motor != "opencode":
                    raise _SinModeloLocal(
                        i18n.t(
                            "Esta conversación empezó con Claude: abre una nueva para usar "
                            "{0}. No se ha enviado nada."
                        ).format(elegido)
                    )
                return self._con_motor(session_id, rid, [elegido])
            if motor == "opencode" and guardada and opencode.es_local(guardada[0]):
                # Empezó en este equipo: sigue ahí aunque en Ajustes la lista haya cambiado.
                return self._con_motor(session_id, rid, guardada, motor)
            if motor and s.get("respaldo") and guardada:
                # Empezó con la secundaria porque Claude estaba agotado: su historial es de ahí.
                if motor == "opencode":
                    return self._con_motor(session_id, rid, guardada, motor)
                cadena = guardada
            if motor is None:
                if s.get("started"):
                    return []  # empezó con Claude: su historial no se lee desde otro motor
                de_tipo = s.get("modelAuto") and (primero_codex or not suelta)
                pedida = [elegido] if manual else cadena if de_tipo else []
                de_respaldo = False
                # Un `/skill` no pasa a la secundaria: fuera de Claude no hay skills.
                es_skill = str((run["data"].get("prompt") if run else "") or "").lstrip()[:1] == "/"
                if not pedida and not cadena and s.get("modelAuto") and not es_skill:
                    ref = modelos.respaldo_de_tipo(self.store, tipo, str(s.get("scope") or ""))
                    if ref and (not suelta or codex.es_codex(ref)):
                        pedida, de_respaldo = [ref], True
                if not pedida:
                    return []
                if not opencode.es_local(pedida[0]) and not self._opencode_listo(pedida):
                    return []  # sin modelos que usar, el run sigue con Claude
                self._actualizar("sessions", session_id, {"respaldo": de_respaldo})
                return self._con_motor(session_id, rid, pedida)
            suya = manual or any(codex.motor_de(r) == motor for r in cadena)
            if manual:
                cadena = list(dict.fromkeys([elegido, *cadena]))
            if suya and self._opencode_listo(cadena):
                return self._con_motor(session_id, rid, cadena, motor)
            # A Claude: la sesión empieza de cero (`claude --resume` de una que no creó, falla).
            reinicio = {"motor": None, "cadena": None, "started": False}
            s.update(reinicio)  # antes de escribir: `_ejecutar` sigue con este dict, sin `--resume`
            self._actualizar("sessions", session_id, reinicio)
            opencode_adapter.olvidar(self.estado_opencode(), session_id)
            return []
        except _SinModeloLocal:
            raise
        except Exception:
            if local := en_equipo():
                log.exception("no se pudo preparar el modelo local de la sesión %s", session_id)
                raise _SinModeloLocal(
                    i18n.t(
                        "No se pudo preparar {0}. No se ha enviado nada: vuelve a intentarlo."
                    ).format(local)
                ) from None
            log.exception("sin Codex ni OpenCode para la sesión %s: se usa Claude", session_id)
            return []

    def _con_motor(
        self, session_id: str, rid: str, cadena: list[str], motor: str | None = None
    ) -> list[str]:
        """Apunta en la sesión y en el run con qué motor y modelo sale."""
        motor = motor or codex.motor_de(cadena[0])
        self._actualizar("sessions", session_id, {"motor": motor, "cadena": cadena})
        self._actualizar("runs", rid, {"modelo": cadena[0], "motor": motor})
        return cadena

    def _opencode_listo(self, cadena: list[str]) -> bool:
        """¿Queda algún modelo de la cadena utilizable: programa instalado, sin agotar y con sesión
        (Codex) o clave (OpenCode; los gratis no la piden)?"""
        usables = [r for r in cadena if codex.es_codex(r) or opencode.binario()]
        claves = opencode_adapter.claves_de(str(self.cfg.claves_opencode))
        con_clave = [p for p, c in claves.items() if c]
        if any(codex.es_codex(r) for r in usables) and codex.conectado():
            con_clave.append(codex.PROVEEDOR)
        agotados = opencode.Agotados(self.estado_opencode() / "agotados.json")
        codex.liberar_tras_login(agotados)
        apartados = agotados.activos()
        return bool(opencode.disponibles(usables, apartados, con_clave=con_clave))

    def _preparar_limpieza(self, rid: str, cwd: str) -> dict[str, Any]:
        """El temporal del run y las carpetas que la sandbox de Codex puede dejar vacías en la del
        proyecto (`.git`, `.codex`, `.agents`): solo las que no existían antes."""
        huecos = [str(p) for n in DE_LA_SANDBOX if not os.path.lexists(p := Path(cwd) / n)]
        otros = self._huecos.get(cwd)
        if otros:  # otro run en la misma carpeta: lo que él no vio antes tampoco existía
            huecos = sorted({*huecos, *otros[0]})
        self._huecos[cwd] = (set(huecos), (otros[1] if otros else 0) + 1)
        limpiar = {
            "temporal": tempfile.mkdtemp(prefix="bandeja-codex-"),
            "cwd": cwd,
            "huecos": huecos,
        }
        self._actualizar("runs", rid, {"limpiar": limpiar})
        return limpiar

    def _limpiar(self, rid: str) -> None:
        """Tras morir el run: fuera su temporal y las carpetas vacías que dejó la sandbox. Con otro
        run en la misma carpeta, se hace al acabar el último (están montadas)."""
        doc = self.store.get("runs", rid)
        limpiar = doc["data"].get("limpiar") if doc else None
        if not isinstance(limpiar, dict):
            return
        temporal = Path(str(limpiar.get("temporal")))
        # La ruta sale del store: solo se borra un temporal de los que hace `_preparar_limpieza`.
        if temporal.name.startswith("bandeja-codex-") and temporal.parent == Path(
            tempfile.gettempdir()
        ):
            shutil.rmtree(temporal, ignore_errors=True)
        cwd = str(limpiar.get("cwd"))
        huecos, quedan = self._huecos.pop(cwd, (set(), 1))
        huecos |= set(limpiar.get("huecos") or [])
        if quedan > 1:
            self._huecos[cwd] = (huecos, quedan - 1)
            return
        for ruta in huecos:
            if Path(ruta).name in DE_LA_SANDBOX and not os.path.islink(ruta):
                with contextlib.suppress(OSError):  # con algo dentro, `rmdir` no la toca
                    os.rmdir(ruta)

    def estado_opencode(self) -> Path:
        return self.runs_dir.parent / "opencode"

    def _ocultar_opencode(self) -> list[str]:
        """Las carpetas (de datos y de config del usuario) que contienen lo de la bandeja: el
        adaptador no las enlaza en el entorno de `opencode`, para que el modelo no lea de ahí las
        claves ni el store."""
        cfg = self.cfg
        bases = (
            Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"),
            Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"),
        )
        nombres: set[str] = set()
        propias = (
            cfg.data_dir, cfg.auth_path, cfg.claves_opencode, cfg.push, cfg.store_path,
            cfg.adjuntos, cfg.visuales, *carpetas_reales(),
        )  # fmt: skip
        for ruta in propias:
            for base in bases:
                if ruta.is_relative_to(base) and ruta != base:
                    nombres.add(ruta.relative_to(base).parts[0])
        return sorted(nombres)

    def _argv_opencode(
        self,
        session_id: str,
        cadena: list[str],
        cwd: str,
        temporal: str = "",
        solo_lectura: bool = False,
        esfuerzo: Mapping[str, str] | None = None,
        scope: str | None = None,
        reglas: Mapping[str, str] | None = None,
    ) -> list[str]:
        git = git_proyectos.efectivo(self.cfg, self.store, scope)
        return [
            sys.executable,
            "-P",  # sin la carpeta del run en sys.path: un `json.py` suyo no sustituye al estándar
            "-m",
            "bandeja.opencode_adapter",
            "--session-id",
            session_id,
            "--cadena",
            ",".join(cadena),
            "--estado",
            str(self.estado_opencode()),
            "--dir",
            cwd,
            "--ocultar",
            ",".join(self._ocultar_opencode()),
            "--visuales",
            str(self.cfg.visuales),
            *(["--temporal", temporal] if temporal else []),
            *(["--solo-lectura", "--leer", str(self.cfg.adjuntos)] if solo_lectura else []),
            *(x for ruta in self._negado_a_codex(cwd) for x in ("--negar", ruta)),
            *(x for r, n in (esfuerzo or {}).items() for x in ("--esfuerzo", f"{r}={n}")),
            *(x for c in self._carpetas_opencode() for x in ("--carpeta", c) if not solo_lectura),
            *(x for o in ordenes_git_denegadas(git) for x in ("--negar-orden", o)),
            *(
                x
                for motor, texto in (reglas or {}).items()
                for x in ("--reglas", f"{motor}={texto}")
            ),
        ]

    def _carpetas_opencode(self) -> list[str]:
        """Las carpetas de trabajo de un run de Claude (`add_dirs`, proyectos, temporales) y los
        adjuntos, sin las que lleven dentro los datos o los secretos de la bandeja."""
        cfg = self.cfg
        privadas = [
            r.resolve()
            for r in (
                self.data,
                cfg.data_dir,
                cfg.store_path,
                cfg.claves_path,
                self.estado_opencode(),  # su `auth.json` lleva las claves
                *secretos_rutas(cfg),
            )
        ]
        carpetas = [
            c
            for c in carpetas_escribibles(cfg, self.data, None)
            if not any(
                p.is_relative_to(c.resolve()) or c.resolve().is_relative_to(p) for p in privadas
            )
        ]
        return [str(c) for c in (*carpetas, cfg.adjuntos)]

    def _negado_a_codex(self, cwd: str) -> list[str]:
        """Lo que la sandbox de Codex no deja leer: las credenciales y los secretos de la bandeja,
        y su store (se lee con `bandeja tablero`, no abriendo el SQLite)."""
        cfg = self.cfg
        rutas = [*secretos_rutas(cfg), *codex.secretos()]
        rutas += [cfg.claves_path, cfg.store_path]
        rutas += [cfg.store_path.with_name(cfg.store_path.name + x) for x in ("-wal", "-shm")]
        rutas.append(self.estado_opencode() / "data" / "opencode" / "auth.json")
        # Las `deny` de las extensiones y de `claude_settings`, juntas como en un run de Claude.
        ajustes = ajustes_claude(cfg.claude_settings, {"deny": self.registro.permisos()[1]})
        rutas += lecturas_denegadas(ajustes["permissions"]["deny"], Path(cwd))
        return list(dict.fromkeys(str(r) for r in rutas))

    def _modelo_del_run(self, session_id: str, rid: str, s: dict[str, Any]) -> str:
        """Con `modelAuto`, el modelo del tipo del run en Ajustes (un cambio vale desde el
        siguiente run, también en una sesión larga); si no, el que se eligió para la sesión.
        Queda apuntado en el run y en la sesión."""
        modelo = s.get("model") or "sonnet"
        auto = bool(s.get("modelAuto"))
        # Un modelo de Codex u OpenCode elegido a mano en el chat lo corre su motor
        # (`_cadena_opencode`). Si no se puede (sin programa, agotado, empezada con Claude),
        # `claude` no entiende ese nombre: va con el de su tipo, sin tocar lo que eligió el usuario.
        if auto or codex.es_externo(modelo):
            run = self.store.get("runs", rid)
            tipo = (run["data"].get("tipo") if run else None) or s.get("tipo") or "conversacion"
            modelo = self._modelo_de_tipo(
                str(tipo), str(s.get("scope") or ""), str(s.get("owner") or "")
            )
            if auto and modelo != s.get("model"):
                try:
                    self._actualizar("sessions", session_id, {"model": modelo})
                except Exception:
                    log.exception("no se pudo guardar el modelo en la sesión %s", session_id)
        try:
            self._actualizar("runs", rid, {"modelo": modelo})
        except Exception:
            log.exception("no se pudo apuntar el modelo en el run %s", rid)
        return modelo

    async def _lanzar(
        self, rid: str, argv: list[str], cwd: str, env: dict[str, str], mensaje: bytes
    ) -> tuple[Proceso, Path]:
        """Lanza `claude` con la salida a su log y stdin en una tubería (el prompt nunca va por
        argv), en su propio grupo de procesos y, con systemd, en su propio scope.

        stdin es una FIFO (`entrada_viva`): si el núcleo muere sigue abierta, y el que vuelve lo
        readopta y le puede seguir escribiendo."""
        if shutil.which(argv[0], path=env.get("PATH")) is None:
            raise FileNotFoundError(argv[0])  # el paso intermedio sí existe: no lo diría él
        self.runs_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.runs_dir, 0o700)  # también si ya existía con otros permisos
        # El scratch va en `additionalDirectories` y `claude` lo espera: tras un reinicio no existe
        if self.cfg.scratch is not None:
            _preparar_scratch(self.cfg.scratch)
        log = self.runs_dir / f"{rid}.jsonl"

        def privado(ruta: str, flags: int) -> int:
            return os.open(ruta, flags | os.O_NOFOLLOW, 0o600)

        # El log se guarda antes de lanzar: si se corta aquí, se encuentra el proceso por su log.
        self._actualizar("runs", rid, {"log": str(log)})
        ruta = ruta_entrada(log)
        ruta.unlink(missing_ok=True)
        os.mkfifo(ruta, 0o600)
        # También para leer: se abre sin esperar a que el otro lado arranque.
        entrada = os.open(ruta, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            hueco = agrandar_tuberia(entrada)
            # Antes de lanzar: si el núcleo muere justo después, `claude` ya tiene su prompt y no se
            # queda esperándolo. Si no cabe entero, lo escribe `_seguir` cuando haya quien lea.
            escrito = rid not in self._parados and len(mensaje) <= hueco
            if escrito:
                os.write(entrada, mensaje)
            with (
                open(log, "wb", opener=privado) as fout,
                open(log.with_suffix(".err"), "wb", opener=privado) as ferr,
            ):
                proc = await asyncio.create_subprocess_exec(
                    *(prefijo_systemd(rid) if self.systemd else []),
                    *(sys.executable, "-I", "-S", str(entrada_viva.__file__), str(ruta)),
                    *argv,
                    cwd=cwd,
                    env=env,
                    # La misma FIFO: si el núcleo muere antes de que `entrada_viva` la abra, no se
                    # pierde el prompt ya escrito (el kernel lo tira si nadie la tiene abierta).
                    stdin=entrada,
                    stdout=fout,  # un fichero, no un pipe: si el núcleo muere, `claude` sigue
                    stderr=ferr,
                    start_new_session=True,  # su propio grupo: se mata entero, hijos incluidos
                )
        except BaseException:
            os.close(entrada)
            ruta.unlink(missing_ok=True)
            raise
        lanzado = Proceso(proc.pid, proc.pid, proc, arranque(proc.pid), entrada)
        lanzado.con_prompt = escrito
        return lanzado, log

    async def _seguir(
        self,
        session_id: str,
        rid: str,
        proc: Proceso,
        log: Path,
        started: bool,
        pasos: Pasos,
        uso: Uso,
        plazo_s: float,
        segundos: Callable[[], float],
        uso_desde: int = 0,
        entrada: str | None = None,
        desde: int = 0,
        base: dict[str, dict[str, int]] | None = None,
        una_vez: bool = False,
    ) -> None:
        """Sigue el log hasta el `result`, la muerte del proceso, el tope de tiempo o parar, y
        cierra el run. Igual para un run recién lanzado que para uno readoptado.

        `entrada` es el prompt que se escribe por stdin (un readoptado ya lo recibió). Con los
        mensajes que el usuario mande a mitad, el run del final puede ser otro (`vivo.rid`).
        `base`: tokens del proceso ya repartidos en runs anteriores (`tokensBase` del run).
        """
        resultado: dict[str, Any] | None = None
        error: str | None = None
        apagando = False
        vivo = _Vivo(proc, log, rid, segundos)
        vivo.pendientes = self._pendientes_readopcion.pop(log.stem, {})
        vivo.base = dict(base or {})
        vivo.uso = uso
        if uso is not None:
            uso.de_partida = dict(vivo.base)
        vivo.limite = time.monotonic() + max(plazo_s, 0)
        if entrada is None:
            vivo.cerrado = not proc.abierta  # readoptado: sigue si su entrada sigue abierta
            vivo.admite_ya = admite_ya(version_del_log(log))
            vivo.marcas = _Marcas(parcial=True)  # Las marcas previas al reinicio se perdieron
            # Sin esto, un subagente lanzado antes del corte no se ve y el `result` lo mataba.
            vivo.recordar_fondo(fondo_del_log(log, desde))
        try:
            self._procs[session_id] = (rid, proc)
            self._vivos[session_id] = vivo
            if rid in self._parados:  # lo pararon mientras arrancaba
                await self._cortar(proc)
                raise _Parado
            falta = entrada is not None and not proc.con_prompt
            if falta and not proc.escribir(mensaje_stdin(rid, entrada or "")):
                raise RuntimeError(i18n.t("no se pudo escribir el prompt a claude"))
            if una_vez:
                vivo.cerrar()  # el adaptador solo lee un mensaje: lo demás, a la cola
            try:
                resultado = await self._con_tope(
                    vivo,
                    self._leer(
                        _lineas(log, proc, desde), session_id, started, pasos, uso, uso_desde
                    ),
                )
            except TimeoutError:
                error = i18n.t("tiempo agotado")
            except _SinActividad as exc:
                error = i18n.t(SIN_ACTIVIDAD).format(hora=f"{exc.desde.astimezone():%H:%M}")
            else:
                if resultado is not None:
                    self._resueltos.add(vivo.rid)
                vivo.cerrar()  # sin nada pendiente (o sin respuesta a lo pendiente): que salga
                # Con el resultado ya emitido, una salida lenta no lo convierte en fallo:
                # se espera un poco y, si no sale, el finally mata el grupo.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(proc.wait(), ESPERA_MUERTE_S)
        except _Parado:
            pass
        except asyncio.CancelledError:
            apagando = True  # el núcleo se apaga: `claude` sigue y el siguiente lo readopta
            raise
        except Exception as exc:  # nada deja un run en `running` ni la cola parada
            error = i18n.t("error del núcleo: {0}").format(exc)
        finally:
            vivo.cerrado = True
            if self._vivos.get(session_id) is vivo:
                del self._vivos[session_id]
            self._procs.pop(session_id, None)
            self._resueltos.discard(vivo.rid)
            if apagando:
                proc.soltar()  # su stdin sigue abierto: el núcleo que vuelve le puede escribir
            else:
                vivo.cerrar()
                if proc.vivo():
                    await self._matar(proc)
                ruta_entrada(log).unlink(missing_ok=True)
                self._limpiar(log.stem)
        rid = vivo.rid
        # Lo que `claude` deja guardado si acaba sin `result`: lo de antes y, si ha salido por su
        # pie (SIGTERM incluido), los mensajes completos; con SIGKILL no guarda nada de este turno.
        # Una copia aún no tiene nada guardado con su id: con SIGKILL tampoco queda lo heredado.
        acumulado = None
        if uso is not None:
            if (proc.returncode or 0) >= 0:
                acumulado = _sumar(uso.de_partida, uso.tokens(completos=True))
            else:
                acumulado = {} if uso.copia else dict(uso.de_partida)
        # Si lo paró el usuario, no es un fallo, aunque `claude` cierre con un result de error.
        # También si lo paró mientras se esperaba a las tareas de fondo.
        parado = rid in self._parados and (
            resultado is None
            or bool(resultado.get("is_error"))
            or _previo_al_turno(resultado)
            or bool(vivo.fondo)
        )
        self._parados.discard(rid)
        if parado:
            error = None
        elif resultado is None and error is None:
            err = log.with_suffix(".err")
            cola = (
                err.read_bytes()[-2000:].decode(errors="replace").strip() if err.is_file() else ""
            )
            error = cola[-500:] or i18n.t("claude terminó sin resultado")
        # Lo que seguía en segundo plano al cerrar (tope, fallo o fin de `claude`) se
        # cortó con el proceso; si lo paró el usuario, no.
        cortadas, cortes = ([], []) if parado else _cortadas(vivo)
        # Con un comando de la persona aún en marcha, el silencio es suyo y no del motor.
        sin_respuesta = (
            None if parado or vivo.fondo else self._sin_respuesta(rid, resultado, error, log)
        )
        self._cerrar(
            session_id,
            rid,
            resultado,
            error,
            pasos,
            vivo.segundos(),
            parado,
            uso,
            sin_respuesta=sin_respuesta,
            base=vivo.base,
            acumulado=None if una_vez else acumulado,
            cortadas=cortadas,
            cortes=[c for c in cortes if c["tipo"] == "comando"],
            marcas=vivo.marcas.tomar(),
        )
        self._devolver_a_la_cola(session_id, vivo)

    def _motor_del_run(self, rid: str) -> str:
        run = self.store.get("runs", rid)
        motor = str((run["data"].get("motor") if run else None) or "claude")
        return motor if motor in errores.MOTORES else "otro"

    def _sin_respuesta(
        self, rid: str, resultado: dict[str, Any] | None, error: str | None, log: Path
    ) -> tuple[str, str] | None:
        """Motor y motivo de un turno que el motor no contestó; None si contestó o si el fallo no
        es suyo (un error del núcleo, un tope de turnos, la red del equipo)."""
        motor = self._motor_del_run(rid)
        if error is None:
            if resultado is None or not resultado.get("is_error"):
                return None
            if motor != "claude" or "fallo" in resultado:  # el adaptador ya lo clasificó
                fallo = resultado.get("fallo")
                return (fallo[0], fallo[1]) if fallo else None
            if str(resultado.get("subtype")) in ("error_max_turns", "error_max_budget_usd"):
                return None
        elif error in i18n.variantes("tiempo agotado") or error.startswith(
            i18n.prefijos(SIN_ACTIVIDAD)
        ):
            return motor, "sin_respuesta"
        elif error.startswith(i18n.prefijos("error del núcleo: {0}")):
            return None
        dicho = error or str((resultado or {}).get("result") or (resultado or {}).get("subtype"))
        sin_salida = resultado is None and not (log.is_file() and log.stat().st_size)
        motivo = errores.motivo_sin_respuesta(
            dicho, contesto=resultado is not None, sin_salida=sin_salida
        )
        return (motor, motivo) if motivo else None

    @staticmethod
    async def _con_tope(
        vivo: _Vivo, lectura: Coroutine[Any, Any, dict[str, Any] | None]
    ) -> dict[str, Any] | None:
        """Como `wait_for`, pero el tope es el del run en curso: un mensaje que entra a mitad
        (`_tramo`) empieza con su tope entero, como si tuviera su propio proceso."""
        tarea = asyncio.ensure_future(lectura)
        try:
            while True:
                restante = vivo.limite - time.monotonic()
                if restante <= 0:
                    tarea.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await tarea
                    raise TimeoutError
                hecho, _ = await asyncio.wait({tarea}, timeout=restante)
                if hecho:
                    return tarea.result()
        except asyncio.CancelledError:
            tarea.cancel()
            # Se espera a que la lectura acabe de cancelarse: así no queda una tarea suelta
            # tocando el store ni el log mientras el `finally` del run cierra el proceso.
            with contextlib.suppress(asyncio.CancelledError):
                await tarea
            raise

    def _devolver_a_la_cola(self, session_id: str, vivo: _Vivo) -> None:
        """Lo que se escribió a `claude` y no llegó a leer vuelve a la cola, por delante de lo que
        llegó después: se lanza en el siguiente proceso (o se marca parado, si el usuario paró)."""
        for rid, entrada in reversed(list(vivo.pendientes.items())):
            try:
                self._fuera_del_proceso(rid)
            except KeyError:
                continue
            self._encolar(session_id, rid, entrada, primero=True)
        vivo.pendientes.clear()

    def _tramo(self, session_id: str, rid: str, fin: int, pasos: Pasos, resultado: Any) -> None:
        """`claude` repitió el mensaje `rid` que el usuario mandó a mitad: el run en curso se cierra
        con lo hecho hasta aquí y el proceso sigue en el run del mensaje nuevo."""
        vivo = self._vivos[session_id]
        del vivo.pendientes[rid]  # ya lo tiene `claude`; el run guarda su prompt sin rutas
        anterior = vivo.rid
        vivo.rid = rid  # antes de cerrar: lo que se pare desde aquí es el run nuevo
        self._procs[session_id] = (rid, vivo.proc)
        parado = anterior in self._parados  # el usuario paró justo cuando entraba el mensaje
        self._cerrar(
            session_id,
            anterior,
            resultado if isinstance(resultado, dict) else None,
            None,
            pasos.cortar(),
            vivo.segundos(),
            parado,
            base=vivo.base,
            continua=rid,
            marcas=vivo.marcas.tomar(),
        )
        self._parados.discard(anterior)
        t0 = time.monotonic()
        vivo.segundos = lambda: time.monotonic() - t0
        vivo.limite = t0 + self.cfg.run_timeout_s
        run = self._actualizar(
            "runs",
            rid,
            {
                "status": "running",
                "startedAt": ahora_iso(),
                # Para readoptarlo tras un reinicio: el mismo proceso y su parte del log.
                "pid": vivo.proc.pid,
                "pgid": vivo.proc.pgid,
                "pidStart": vivo.proc.inicio,
                "log": str(vivo.log),
                "logDesde": fin,
                # Lo que el `result` acumulado ya repartió: tras un reinicio no se cuenta otra vez.
                **({"tokensBase": dict(vivo.base)} if vivo.base else {}),
            },
        )["data"]
        self._ultimo(session_id, {"id": rid, "status": "running"})
        self._publicar(session_id, _evento_start(rid, run))

    def _cerrar(
        self,
        session_id: str,
        rid: str,
        resultado: dict[str, Any] | None,
        error: str | None,
        pasos: Pasos,
        segundos: float,
        parado: bool = False,
        uso: Uso | None = None,
        base: dict[str, dict[str, int]] | None = None,
        continua: str | None = None,
        cortadas: list[dict[str, str]] | None = None,
        cortes: list[dict[str, Any]] | None = None,
        marcas: dict[str, Any] | None = None,
        acumulado: dict[str, dict[str, int]] | None = None,
        sin_respuesta: tuple[str, str] | None = None,
    ) -> None:
        """`sin_respuesta`: motor y motivo, si el motor no contestó (`_sin_respuesta`).
        `base`: tokens del proceso ya contados en runs anteriores (se descuentan y se suben).
        `continua`: el run que sigue en el mismo proceso; este acaba bien aunque no traiga
        `result`, porque `claude` aún no ha terminado. `cortadas`: tareas de fondo que
        seguían vivas al cerrar el proceso; la bandeja ofrece reanudarlas. `cortes`: los
        comandos de fondo cortados, con su nombre y su tiempo (no se reanudan). `marcas`:
        la línea de tiempo del run (`marcas`, `marcasOmitidas` y `marcasParciales`). `acumulado`:
        lo que `claude` recuperará al retomar la conversación si no hay `result`."""
        # `base` se rellena más abajo con los totales de este run. Una copia ya trae la de su
        # sesión base desde el arranque, pero en su primer run sigue siendo el primero del proceso.
        primer_run_del_proceso = not base or (uso is not None and uso.copia and continua is None)
        # A lo visto en el directo solo se le resta lo ya repartido desde que se empezó a mirar.
        visto_antes = _restar(base, uso.de_partida) if base and uso is not None else None
        ok = error is None and (
            (resultado is not None and not resultado.get("is_error")) or continua is not None
        )
        sesion = self.store.get("sessions", session_id)
        con_proyecto = bool(sesion and sesion["data"].get("scope"))
        if ok and not parado and continua is None and con_proyecto:
            # Una pregunta escrita en texto plano también va al mazo: el usuario no entra a la
            # conversación a buscarla. Un chat sin proyecto no: es una charla que ya está leyendo.
            # Lo mismo con un paso que tiene que hacer en su equipo («Pega esto en tu terminal»).
            pasos.pregunta_en_texto(rid)
            pasos.accion_en_texto(rid)
        cambios: dict[str, Any] = {
            "status": "stopped" if parado else "done" if ok else "failed",
            "endedAt": ahora_iso(),
            "seconds": round(segundos, 3),
            "steps": pasos.lista(),
            "ensenado": {"__delete__": True},  # ya va en `steps`
            "autor": pasos.autor_turno(),  # De quién es, para valorarla
        }
        if continua is not None:
            cambios["continuaEn"] = continua
        if cortadas:
            cambios["cortadas"] = cortadas
            lista = "; ".join(
                t["descripcion"]
                if t["tipo"] == "comando"
                else f"{t['tipo']} «{t['descripcion'] or t['id']}»"
                for t in cortadas
            )
            solo_comandos = all(t["tipo"] == "comando" for t in cortadas)
            cambios["reanudar"] = (REANUDAR_COMANDO if solo_comandos else REANUDAR).format(
                lista=lista
            )
        if cortes:
            cambios["comandosCortados"] = cortes
        if marcas:
            cambios.update(marcas)
        if resultado is not None:
            if resultado.get("seguir") and not parado:
                cambios["seguir"] = resultado["seguir"]
            cambios["result"] = str(resultado.get("result") or "")[:RESULTADO_MAX]
            total = _tokens(resultado.get("modelUsage") or {})
            antes = base or None
            if base and not contiene(total, base):  # retomó desde un turno anterior, o de cero
                antes = restaurado(total, [*self._acumulados(session_id), base])
            cambios["tokens"] = _restar(total, antes) if antes else total
            if total:  # un `result` sin uso no borra lo que ya se llevaba
                cambios["tokensAcumulados"] = total
                if base is not None:
                    base.clear()
                    base.update(total)
            cambios["permissionDenials"] = resultado.get("permission_denials") or []
            lim = resultado.get("limiteCupo")
            if lim and not parado and self._motor_del_run(rid) == "claude":
                if self._no_auto(session_id) or self._de_automatica(session_id):
                    lim = {**lim, "sePuedeEsperar": False}  # solo las conversaciones de la persona
                cambios["limite"] = lim
            # Cortar el turno para leer el mensaje siguiente no es un fallo, aunque `claude` lo dé
            # como `error_during_execution` si aún no había escrito nada.
            relevado = continua is not None and str(
                resultado.get("terminal_reason") or ""
            ).startswith("aborted")
            if resultado.get("is_error") and error is None and not parado and not relevado:
                error = cambios["result"] or str(resultado.get("subtype"))
        elif parado and uso is not None and uso.tokens():
            cambios["tokens"] = _restar(uso.tokens(), visto_antes) if visto_antes else uso.tokens()
            cambios["tokensParciales"] = True  # sin `result`: falta la salida del mensaje cortado
        elif continua is None and uso is not None and uso.tokens():
            # Acabó sin `result` (tiempo, sin actividad…). En un campo aparte, que solo lee el
            # límite por proyecto: ni las cifras de `tokens` ni la telemetría cambian.
            visto = _restar(uso.tokens(), visto_antes) if visto_antes else uso.tokens()
            cambios["tokensSinResultado"] = visto
        if resultado is None and acumulado is not None:
            cambios["tokensAcumulados"] = acumulado
        if error is not None:
            if any(m in error.lower() for m in _SIN_LOGIN):
                cambios["errorOriginal"] = error[:RESULTADO_MAX]
                error = i18n.t(NO_INSTALADO)
            if error == i18n.t(NO_INSTALADO) and not parado:
                error, ofrecer = self._ofrecer_codex(session_id, rid)
                if ofrecer:
                    cambios["seguir"] = ofrecer
                sin_sesion = "not logged in" in str(cambios.get("errorOriginal", "")).lower()
                if sin_sesion and not con_proyecto and self._motor_del_run(rid) == "claude":
                    error = f"{error.rstrip('.')}. {i18n.t(AYUDA_SIN_PROYECTO)}"
            cambios["error"] = error
            if (
                cambios["status"] == "failed"
                and not cortadas
                and "seguir" not in cambios  # repetiría en otro modelo: lo decide el usuario
                and _reanudable(error)
                # Solo si hay sesión que retomar: un fallo con resultado de error, el tope de tiempo
                # o la vigilancia; no el «claude terminó sin resultado» (sesión inexistente...).
                and (
                    resultado is not None
                    or error in i18n.variantes("tiempo agotado")
                    or error.startswith(i18n.variantes("Sin actividad"))
                )
            ):
                # Un fallo de la sesión (error de la API, sin resultado, sin actividad, tiempo): con
                # un toque en «Reanudar» sigue donde se quedó, sin repetir el mensaje entero.
                cambios["cortadas"] = [
                    {
                        "id": "sesion",
                        "tipo": "sesion",
                        "descripcion": i18n.t("la sesión se interrumpió"),
                    }
                ]
                cambios["reanudar"] = REANUDAR_SESION.format(motivo=_motivo_corto(error))
        doc = self._actualizar("runs", rid, cambios)
        self._ultimo(
            session_id,
            {"id": rid, "status": cambios["status"], "endedAt": cambios["endedAt"]},
            respuesta=True,
        )
        if cambios["status"] == "failed" and sin_respuesta is not None:  # dos listas cerradas
            telemetria.apuntar(self.cfg.data_dir, "sin_respuesta", *sin_respuesta)
        if cambios["status"] == "done":  # Solo cuenta que hubo uno; nada de su contenido
            telemetria.apuntar(self.cfg.data_dir, "primer_chat")
        if cambios["status"] in ("done", "failed") and "tokens" in cambios:
            # Solo contadores (nombres de herramientas, skills y tokens): `telemetria` los pasa por
            # sus listas cerradas y no hace nada si la persona no la activó.
            herramientas, skills = pasos.conteo()
            telemetria.apuntar(
                self.cfg.data_dir,
                "uso_run",
                cambios["tokens"],
                herramientas,
                skills,
                uso.ctx_inicio() if uso is not None and primer_run_del_proceso else None,
            )
        if self.bases is not None and cambios["status"] == "failed" and doc["data"].get("copiaDe"):
            self.bases.olvidar(doc["data"]["copiaDe"])
        self._pregunta_pendiente(session_id, doc, pasos)
        self._publicar(session_id, {"type": "done", "run": doc})
        if (fin := self._fin.get(rid)) is not None:  # un run que no sacó el worker
            fin.set()
        self.limpiar_logs()
        self.al_renovar.al_cerrar(session_id, cambios["status"])
        self._reanudar_sola(session_id, rid, cambios, continua)

    def _ofrecer_codex(self, session_id: str, rid: str) -> tuple[str, dict[str, Any] | None]:
        """Claude no puede correr: con Codex conectado, el error lo dice y, si la conversación aún
        no tiene ninguna respuesta que perder, ofrece pasarla a Codex (`seguir.elegir`)."""
        sesion, run = self.store.get("sessions", session_id), self.store.get("runs", rid)
        if sesion is None or run is None:
            return i18n.t(NO_INSTALADO), None
        tipo = str(run["data"].get("tipo") or sesion["data"].get("tipo") or "conversacion")
        if tipo not in modelos.TIPOS_CODEX:
            return i18n.t(NO_INSTALADO), None
        if not codex.conectado():
            # Quien eligió Codex (o lo tiene a medio instalar) tiene que saber qué le falta.
            pedidos = [sesion["data"].get("model"), *modelos.cadena_de_tipo(self.store, tipo)]
            if codex.binario() or any(codex.es_codex(r) for r in pedidos):
                motivo = codex.SIN_SESION if codex.binario() else codex.NO_INSTALADO
                return f"{i18n.t(NO_INSTALADO)}. {i18n.t(motivo)}", None
        if not self._opencode_listo([codex.POR_DEFECTO]):
            apartados = opencode.Agotados(self.estado_opencode() / "agotados.json").activos()
            if apartado := apartados.get(codex.POR_DEFECTO):  # «tipo: motivo»
                motivo = str(apartado["motivo"]).partition(": ")[2]
                return f"{i18n.t(NO_INSTALADO)}. {motivo}", None
            return i18n.t(NO_INSTALADO), None
        runs = self.store.query("runs", [("session", "==", session_id)], sin=("steps",))
        if any(r["data"].get("status") == "done" for r in runs):
            return i18n.t("{0}. Tienes Codex: empieza otra conversación y elígelo.").format(
                i18n.t(NO_INSTALADO)
            ), None
        # `claude` la dio por empezada al arrancar, aunque no contestó: Codex puede cogerla.
        self._actualizar("sessions", session_id, {"started": False})
        ofrecer = {"modelo": codex.POR_DEFECTO, "nombre": "Codex", "elegir": True}
        return i18n.t("{0}. Tienes Codex: puedes seguir con él.").format(
            i18n.t(NO_INSTALADO)
        ), ofrecer

    # --- reanudación automática ---------------------------------------------------

    def _reanudar_sola(
        self, session_id: str, rid: str, cambios: dict[str, Any], continua: str | None
    ) -> None:
        """Un run que acaba cortado (`reanudar`) se reanuda solo, como si la persona pulsara el
        botón. Un run limpio (sin `reanudar`) pone a cero los intentos seguidos. Nunca lanza."""
        try:
            if continua is not None or cambios["status"] == "stopped":
                return  # sigue en el mismo proceso, o lo paró la persona: no se toca nada
            if not cambios.get("reanudar"):
                if cambios["status"] == "done":
                    self._intentos_auto(session_id, 0)
                return
            error = str(cambios.get("errorOriginal") or cambios.get("error") or "")
            if cambios.get("limite") or self.cfg.auto_reanudar_max <= 0:
                return
            if _reintentar_no_sirve(error):
                return
            if self._no_auto(session_id):
                return
            n = self._intentos(session_id)
            if n >= self.cfg.auto_reanudar_max:
                log.warning("sesión %s: %s reanudaciones seguidas, se deja el botón", session_id, n)
                return
            self._programar_auto(session_id, rid, str(cambios["reanudar"]), n)
        except Exception:
            log.exception("sesión %s: no se pudo preparar la reanudación automática", session_id)

    def _no_auto(self, session_id: str) -> bool:
        """Sesiones que no se reanudan solas: las que un lanzador, una revisión o un juez abren y
        vuelven a abrir si la anterior no está viva (reanudar la vieja las duplicaría) y las
        ocultas."""
        doc = self.store.get("sessions", session_id)
        d = doc["data"] if doc else {}
        return doc is None or any(d.get(c) for c in _NO_AUTO_CAMPOS)

    def _de_automatica(self, session_id: str) -> bool:
        """Una sesión automática en la que la persona no ha escrito."""
        doc = self.store.get("sessions", session_id)
        d = doc["data"] if doc else {}
        return bool(d.get("auto")) and not d.get("usuarioAt")

    def _intentos(self, session_id: str) -> int:
        doc = self.store.get("sessions", session_id)
        n = (doc["data"] if doc else {}).get("autoReanudaciones")
        return n if isinstance(n, int) else 0

    def _intentos_auto(self, session_id: str, n: int) -> None:
        if self._intentos(session_id) == n:
            return
        self._actualizar("sessions", session_id, {"autoReanudaciones": n})

    def _programar_auto(self, session_id: str, rid: str, texto: str, n: int) -> None:
        nombre = f"auto-{rid}"
        if any(t.get_name() == nombre for t in self._auto):
            return  # al arrancar se cierra el run y luego se repasan los recientes: una sola vez
        espera = min(self.cfg.auto_reanudar_espera_s * (2**n), ESPERA_AUTO_MAX_S)
        tarea = asyncio.get_running_loop().create_task(
            self._reanudar_tras(session_id, rid, texto, n, espera), name=nombre
        )
        self._auto.add(tarea)
        tarea.add_done_callback(self._auto.discard)

    async def _reanudar_tras(
        self, session_id: str, rid: str, texto: str, n: int, espera: float
    ) -> None:
        """Espera un poco (que el run acabe de cerrarse y que la persona pueda adelantarse) y
        manda el mensaje de reanudar si nadie lo ha hecho ya."""
        try:
            await asyncio.sleep(espera)
            while pausa := self._pausa_pasajera(session_id):
                await asyncio.sleep(pausa)
            # Con el equipo cargado, el turno cortado puede seguir cerrándose: no es que alguien
            # se haya adelantado. Se espera a que acabe antes de mirarlo.
            if (worker := self._workers.get(session_id)) and self._colas[session_id].empty():
                await asyncio.wait({worker})
            doc = self.store.get("sessions", session_id)
            d = doc["data"] if doc else {}
            ultimo = d.get("lastRun")
            if (
                doc is None
                or not isinstance(ultimo, dict)
                or ultimo.get("id") != rid  # la persona (u otro mensaje) ya siguió
                or self.busy(session_id)
                or self._no_auto(session_id)
                or self._frena_la_espera(d)
            ):
                return
            self._intentos_auto(session_id, n + 1)
            await self.start(
                session_id,
                texto,
                display=i18n.t(AVISO_AUTO_REANUDAR).format(n=n + 1, max=self.cfg.auto_reanudar_max),
                origen="reanudar-auto",
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("sesión %s: falló la reanudación automática", session_id)

    def _frena_la_espera(self, d: dict[str, Any]) -> bool:
        """La conversación espera una respuesta y no debe seguir sola. Solo sigue si consta que
        su último run, posterior al que preguntó, contestó a una de varias preguntas o siguió
        solo: cualquier otro mensaje las habría borrado."""
        pend = d.get("preguntaPendiente")
        if not isinstance(pend, dict):
            return "preguntaPendiente" in d
        rid = str((d.get("lastRun") or {}).get("id") or "")
        if not rid or not pend.get("run") or pend["run"] == rid:
            return True
        ultimo = self.store.get("runs", rid)
        datos = ultimo["data"] if ultimo else {}
        return not (datos.get("respondeA") or no_cierra(datos))

    def _pausa_pasajera(self, session_id: str, tipo: str = "") -> float:
        """Segundos hasta que vuelve el motor de la sesión si está apartado por un fallo pasajero
        (un 429 suelto) y no queda otro en su cadena; 0 si ya se puede reintentar. Antes de eso el
        reintento no le llega: el run se iría a Claude. Sin motor todavía, cuenta el modelo
        elegido a mano: la caja y el selector ya lo nombran."""
        doc = self.store.get("sessions", session_id)
        d = doc["data"] if doc else {}
        elegido = str(d.get("model") or "")
        tipo = tipo or str(d.get("tipo") or "conversacion")
        a_mano = (
            not d.get("modelAuto")
            and codex.es_externo(elegido)
            and not opencode.es_local(elegido)
            and (not codex.es_codex(elegido) or tipo in modelos.TIPOS_CODEX)
        )
        suelta = d.get("scope") == ""  # sin proyecto solo vale Codex
        # La misma cadena que montará `_cadena_opencode`: lo elegido ahora, no lo del run anterior.
        if not d.get("motor"):
            cadena = [elegido] if a_mano and not d.get("started") else []
        elif a_mano:
            de_tipo = modelos.cadena_de_tipo(self.store, tipo)
            cadena = [elegido, *(x for x in de_tipo if not suelta or codex.es_codex(x))]
        else:
            cadena = [str(r) for r in d.get("cadena") or []]
        if not cadena or self._opencode_listo(cadena):
            return 0.0
        apartados = opencode.Agotados(self.estado_opencode() / "agotados.json").activos()
        vueltas = [
            datetime.fromisoformat(a["hasta"])
            for r, a in apartados.items()
            if r in cadena and str(a.get("motivo")).startswith("pasajero:")
        ]
        if not vueltas:
            return 0.0
        return max((min(vueltas) - datetime.now(UTC)).total_seconds(), 0.0) + 0.5

    @staticmethod
    async def _matar(proc: Proceso) -> None:
        proc.senal(signal.SIGKILL)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(proc.wait(), ESPERA_MUERTE_S)

    async def _leer(
        self,
        lineas: AsyncIterator[tuple[int, bytes]],
        session_id: str,
        started: bool,
        pasos: Pasos,
        uso: Uso | None = None,
        uso_desde: int = 0,
    ) -> dict[str, Any] | None:
        """`uso_desde`: byte del log hasta el que ya se registró el uso (al releer, no se vuelve a
        escribir con la hora de ahora un aviso de uso antiguo)."""
        uso = uso or Uso()
        # El contexto de la conversación; se guarda al salir, también si se corta.
        sesion = self.store.get("sessions", session_id)
        ctx = Contexto(sesion["data"].get("contexto") if sesion else None)
        try:
            return await self._leer_eventos(lineas, session_id, started, pasos, uso, ctx, uso_desde)
        finally:
            if ctx.cambiado:
                try:
                    self._actualizar("sessions", session_id, {"contexto": ctx.doc()})
                except Exception:
                    log.exception("no se pudo guardar el contexto de la sesión")

    async def _leer_eventos(
        self,
        lineas: AsyncIterator[tuple[int, bytes]],
        session_id: str,
        started: bool,
        pasos: Pasos,
        uso: Uso,
        ctx: Contexto,
        uso_desde: int = 0,
    ) -> dict[str, Any] | None:
        resultado: dict[str, Any] | None = None  # `result` vacío de antes del turno (ver arriba)
        # El último `result` del run en curso si aún queda un mensaje del usuario por leer.
        ultimo: dict[str, Any] | None = None
        compactando = False  # el turno puede empezar compactando, minutos casi sin escribir
        rechazo: dict[str, Any] | None = None  # el límite que rechazó el turno (`renovacion`)
        # Tras un `result` con tareas de fondo vivas, hasta cuándo se las espera
        # (monotónico). `claude` retoma el turno solo al acabar cada una.
        esperando: float | None = None
        vivo = self._vivos.get(session_id)
        siguiente = aiter(_con_latido(lineas))
        turno_hasta: float | None = None  # plazo (monotónico) de la espera corta tras un `result`
        espera_desde = 0.0  # cuándo se empezó a esperar al fondo (para el tope duro de la espera)
        ultima = time.monotonic()  # la última línea real del log (vigilancia de inactividad)
        ultima_hora = datetime.now(UTC)
        inactividad_s = max(self.cfg.sin_actividad_min, 0) * 60
        while True:
            try:
                if esperando is not None and not compactando:
                    restante = max(esperando - time.monotonic(), 0)
                    fin, linea = await asyncio.wait_for(anext(siguiente), restante)
                elif resultado is None or compactando:
                    fin, linea = await anext(siguiente)
                else:
                    # Plazo absoluto: un latido sin línea no lo reinicia (si no, nunca vencería).
                    if turno_hasta is None:
                        turno_hasta = time.monotonic() + ESPERA_TURNO_S
                    restante = turno_hasta - time.monotonic()
                    if restante <= 0:
                        break
                    fin, linea = await asyncio.wait_for(anext(siguiente), restante)
            except (StopAsyncIteration, TimeoutError):
                break
            if (fin, linea) == _LATIDO:
                ahora = time.monotonic()
                fondo = vivo.fondo if vivo is not None else []
                if (
                    vivo is not None
                    and esperando is not None
                    and fondo
                    and not self._hay_subagentes(fondo)
                ):
                    esperando = self._renovar_espera(session_id, vivo, esperando, espera_desde)
                if inactividad_s:
                    if fondo or pasos.activos():
                        # Con subagentes o comandos vivos la sesión no está colgada (un comando no
                        # escribe en el log): el tope es el de la espera al fondo, no el de 20 min.
                        limite = max(inactividad_s, float(self.cfg.espera_fondo_s))
                    else:
                        limite = inactividad_s
                    if ahora - ultima >= limite:
                        raise _SinActividad(ultima_hora)
                continue
            ultima, ultima_hora = time.monotonic(), datetime.now(UTC)
            turno_hasta = None  # una línea de verdad: la espera corta empieza de nuevo
            try:
                ev = json.loads(linea)
            except (json.JSONDecodeError, UnicodeDecodeError):
                # Una línea cortada o con bytes nulos (murió el PC escribiendo) no es JSON: se
                # salta. `UnicodeDecodeError` no es un `JSONDecodeError` y, sin esto, tumbaba
                # `recover()` y con él el arranque del núcleo.
                continue
            if not isinstance(ev, dict):
                continue
            tipo = ev.get("type")
            padre = ev.get("parent_tool_use_id") or None
            pasos.hora(ev)
            eventos: list[dict[str, Any]] = []
            if tipo == "system" and ev.get("subtype") == "init":
                resultado, compactando = None, False  # empieza el turno de verdad
                esperando = None  # también el que retoma al acabar una tarea de fondo
                if vivo is not None:
                    vivo.admite_ya = admite_ya(ev.get("claude_code_version"))
                    vivo.compactando = False
                    if fin > uso_desde:  # Al releer no se remarca
                        vivo.marcas.add("init")
                ctx.init(ev)
                if not started:
                    self._actualizar("sessions", session_id, {"started": True})
                    started = True
            elif tipo == "system" and ev.get("subtype") == "status":
                compactando = ev.get("status") == "compacting"
                if vivo is not None:
                    vivo.compactando = compactando
            elif tipo == "system" and ev.get("subtype") == "compact_boundary":
                ev_ctx, nota = ctx.compactar(ev.get("compact_metadata"))
                eventos = [ev_ctx, *pasos.texto(nota, None)]
            elif tipo == "system" and ev.get("subtype") == "background_tasks_changed":
                if vivo is not None:
                    vivo.fondo = _tareas_fondo(ev.get("tasks"))
                    # La marca de cada cambio y desde cuándo vive cada tarea.
                    ids = {t["id"] for t in vivo.fondo}
                    for t in vivo.fondo:
                        vivo.fondo_desde.setdefault(t["id"], (ahora_iso(), time.monotonic()))
                    for viejo in set(vivo.fondo_desde) - ids:
                        del vivo.fondo_desde[viejo]
                    if fin > uso_desde:
                        vivo.marcas.add(
                            "fondo",
                            subagentes=sum(t["tipo"] == "subagente" for t in vivo.fondo),
                            comandos=sum(t["tipo"] == "comando" for t in vivo.fondo),
                        )
                    if esperando is not None:
                        # Si el subagente acaba y solo quedan comandos, el tope pasa a ser corto
                        # nunca se alarga uno ya corrido.
                        esperando = min(
                            esperando,
                            time.monotonic() + _tope_fondo(self.cfg, vivo.fondo, vivo.servidores),
                        )
                continue
            elif tipo == "system" and str(ev.get("subtype") or "").startswith("task_"):
                eventos = pasos.tarea(ev)  # en qué está cada subagente
            elif tipo == "stream_event":
                se = ev.get("event") or {}
                cambio = None
                if se.get("type") == "message_start":
                    uso.abre(se.get("message"))
                    cambio = ctx.mensaje(se.get("message"), padre)
                elif se.get("type") == "message_delta":
                    uso.delta(se.get("usage"))
                    cambio = ctx.delta(se.get("usage"), padre)
                if cambio is not None:
                    eventos.append(cambio)
                delta = se.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    eventos = pasos.texto(str(delta["text"]), padre)
            elif tipo == "user" and ev.get("isReplay"):
                # Un mensaje de stdin que entra en la conversación. Si es uno que el usuario mandó a
                # mitad, desde aquí todo es de su run; el primero es el del propio run.
                vivo = self._vivos.get(session_id)
                rid = str(ev.get("uuid") or "")
                if vivo is not None and rid in vivo.pendientes:
                    self._tramo(session_id, rid, fin, pasos, ultimo)
                    ultimo, esperando = None, None
                continue
            elif tipo in ("assistant", "user"):
                if tipo == "assistant":
                    uso.ver(ev.get("message"))
                    if fin > uso_desde:  # al releer el log tras un reinicio, lo viejo no sube
                        self._mensaje_de_claude(session_id)
                    if (cambio := ctx.mensaje(ev.get("message"), padre)) is not None:
                        eventos.append(cambio)
                # assistant trae las herramientas que pide; user, sus resultados (tool_result).
                for bloque_ev in _bloques(ev):
                    if tipo == "assistant" and bloque_ev.get("type") == "tool_use":
                        eventos += pasos.herramienta(bloque_ev, padre)
                    elif tipo == "user" and bloque_ev.get("type") == "tool_result":
                        eventos += pasos.resultado(bloque_ev, ev.get("tool_use_result"))
            elif tipo == "rate_limit_event":
                info = ev.get("rate_limit_info")
                rechazado = isinstance(info, dict) and info.get("status") == "rejected"
                rechazo = info if rechazado else None
                if fin > uso_desde:
                    try:  # Un fallo del dato de uso no tumba el run
                        registrar_uso(self.store, ev.get("rate_limit_info"), "run")
                    except Exception:
                        log.exception("no se pudo guardar el uso de la suscripción")
            elif tipo == "result":
                if _previo_al_turno(ev):
                    resultado = ev
                    continue
                if lim := renovacion.limite(rechazo, ev):
                    ev["limiteCupo"] = lim
                if vivo is not None and fin > uso_desde:  # La marca de cada resultado
                    vivo.marcas.add(
                        "result",
                        durationMs=ev.get("duration_ms"),
                        fondo=len(vivo.fondo),
                    )
                if (cambio := ctx.resultado(ev)) is not None:
                    self._publicar(session_id, cambio)
                if (
                    vivo is not None
                    and vivo.fondo
                    and vivo.rid not in self._parados
                    # Un error no se retoma solo, pero un subagente que iba bien sí acaba y
                    # `claude` retoma el turno: con subagentes vivos se les deja terminar. Solo se
                    # corta ya cuando lo que queda son comandos.
                    and (not ev.get("is_error") or self._hay_subagentes(vivo.fondo))
                ):
                    # Quedan subagentes o comandos de fondo. Cortar aquí los mataba (el
                    # `claude` sale y el finally mata el grupo): se sigue leyendo, con stdin
                    # abierto para lo que escriba el usuario, hasta el `result` sin nada vivo.
                    resultado = ultimo = ev
                    esperando = espera_desde = time.monotonic()
                    esperando += _tope_fondo(self.cfg, vivo.fondo, vivo.servidores)
                    continue
                if vivo is not None and vivo.pendientes:
                    # Queda un mensaje del usuario que `claude` aún no ha leído: lo atiende en otro
                    # turno. Si en ESPERA_TURNO_S no empieza, se da por acabado con este.
                    resultado = ultimo = ev
                    continue
                if vivo is not None:
                    vivo.cerrar()  # lo que llegue desde ahora va a la cola
                # El resultado es lo último que importa: no se espera al cierre de la salida
                # (un `claude` que se queda colgado después lo mata el finally).
                return ev
            for evento in eventos:
                self._publicar(session_id, evento)
            if any(
                e["type"] == "tool_result" and ("visual" in e or "visuales" in e) for e in eventos
            ):
                self._ensenado(session_id, pasos)
            if any(e["type"] in _CUENTAN for e in eventos):
                self._contar_subagentes(session_id, pasos)
        return resultado

    @staticmethod
    def _hay_subagentes(fondo: list[dict[str, str]]) -> bool:
        return any(t["tipo"] == "subagente" for t in fondo)

    def _renovar_espera(
        self, session_id: str, vivo: _Vivo, esperando: float, espera_desde: float
    ) -> float:
        """Con solo comandos de fondo vivos: un comando finito que sigue escribiendo salida renueva
        la espera (hasta `espera_fondo_s` desde que empezó); uno que enseña ser un servidor (por su
        salida) pasa al tope corto de servidores."""
        ahora = time.monotonic()
        salidas = self._salida_de_comandos(session_id, vivo.fondo)
        for t in vivo.fondo:
            if t["id"] in salidas and es_servidor("", salidas[t["id"]][1]):
                vivo.servidores.add(t["id"])
        finitos = [
            salidas[t["id"]][0]
            for t in vivo.fondo
            if t["id"] in salidas and not _tarea_servidor(t, vivo.servidores)
        ]
        if finitos:
            tope_duro = espera_desde + max(self.cfg.espera_fondo_s, 0)
            return max(esperando, min(max(finitos) + max(self.cfg.espera_comandos_s, 0), tope_duro))
        if all(_tarea_servidor(t, vivo.servidores) for t in vivo.fondo):
            return min(esperando, ahora + _tope_fondo(self.cfg, vivo.fondo, vivo.servidores))
        return esperando

    def _salida_de_comandos(
        self, session_id: str, fondo: list[dict[str, str]]
    ) -> dict[str, tuple[float, str]]:
        """De cada comando de fondo con fichero de salida: cuándo (reloj monotónico) escribió por
        última vez y el final de lo escrito. Mira donde Claude Code deja la salida de cada tarea de
        fondo (`/tmp/claude-<uid>/*/<sesión>/tasks/<tarea>.output`); es un detalle suyo: si cambia,
        no se ve salida y el comando se espera solo el tope fijo."""
        base = Path(tempfile.gettempdir()) / f"claude-{os.getuid()}"
        out: dict[str, tuple[float, str]] = {}
        for t in fondo:
            if t["tipo"] != "comando" or not t["id"] or "/" in t["id"] or "/" in session_id:
                continue
            for ruta in base.glob(f"*/{session_id}/tasks/{t['id']}.output"):
                with contextlib.suppress(OSError):
                    visto = ruta.stat().st_mtime
                    with ruta.open("rb") as f:
                        f.seek(max(ruta.stat().st_size - 2000, 0))
                        cola = f.read().decode(errors="replace")
                    mono = time.monotonic() - max(time.time() - visto, 0.0)
                    previo = out.get(t["id"])
                    if previo is None or mono > previo[0]:
                        out[t["id"]] = (mono, cola)
        return out

    def actividad(self, session_id: str) -> dict[str, Any] | None:
        """Lo que hace ahora el run en curso de la sesión, o None si no hay uno: la última
        herramienta que lanzó y cuántas lleva. Solo nombres de herramienta, nunca su entrada ni su
        texto: lo usa la voz para contar «está buscando en la web» sin leer el contenido.
        Solo lo que este núcleo tiene en memoria."""
        eventos = self._en_curso.get(session_id)
        if eventos is None:
            return None
        herramientas = [e for e in eventos if e.get("type") == "tool" and not e.get("parent")]
        ultima = str(herramientas[-1].get("name") or "") if herramientas else ""
        return {"herramienta": ultima, "pasos": len(herramientas)}

    def herramientas_en_curso(self, session_id: str) -> set[str]:
        """Los nombres de las herramientas que ha usado el run en curso de la sesión."""
        eventos = self._en_curso.get(session_id, [])
        return {str(e.get("name")) for e in eventos if e.get("type") == "tool"}

    def preguntas_en_curso(self, session_id: str) -> list[dict[str, Any]]:
        """Las tarjetas que ha sacado el run en curso de la sesión: sus pasos no se guardan hasta
        que acaba, y el usuario puede contestar antes."""
        return [e for e in self._en_curso.get(session_id, []) if e.get("pregunta")]

    def hay_en_marcha(self) -> bool:
        return bool(self._vivos)

    def subagentes_vivos(self, session_id: str) -> list[dict[str, Any]]:
        """Los subagentes en marcha del run en curso de la sesión, como los dejó su último evento
        tipo, encargo, modelo, qué hacen ahora y desde cuándo. Solo lo que este núcleo
        tiene en memoria; tras un reinicio, la sesión guarda únicamente cuántos hay."""
        ultimos: dict[str, dict[str, Any]] = {}
        for ev in self._en_curso.get(session_id, []):
            if ev.get("type") == "agent" and isinstance(ev.get("agent"), dict):
                ultimos[str(ev.get("id"))] = ev["agent"]
        return [
            {
                "tipo": str(a.get("type") or "subagente"),
                "descripcion": str(a.get("description") or ""),
                "modelo": a.get("model"),
                "actividad": str(a.get("activity") or ""),
                "desde": a.get("startedAt"),
            }
            for a in ultimos.values()
            if a.get("status") in EN_MARCHA
        ]

    def _contar_subagentes(self, session_id: str, pasos: Pasos) -> None:
        """Los subagentes en marcha van en la sesión: la lista del chat los enseña sin cargar los
        runs. Solo se escribe cuando cambia el número."""
        n = pasos.activos()
        if self._subagentes.get(session_id, 0) == n:
            return
        self._subagentes[session_id] = n
        try:  # es un aviso, como `_ultimo`: si falla, el run sigue
            if self.store.get("sessions", session_id) is not None:
                self._actualizar("sessions", session_id, {"subagentes": n})
        except Exception:
            log.exception("no se pudo guardar los subagentes de la sesión %s", session_id)

    # --- reinicio del núcleo ---------------------------------------------

    async def recover(self) -> dict[str, int]:
        """Al arrancar: readopta los runs vivos, cierra los que acabaron mientras tanto, marca
        `failed` los demás y vuelve a encolar los que esperaban."""
        n = {"readoptados": 0, "cerrados": 0, "fallidos": 0, "encolados": 0, "continuados": 0}
        cortadas: list[str] = []  # sesiones a mitad de respuesta cuando se apagó el PC
        self.limpiar_logs()

        def orden(d: Doc) -> str:
            return str(d["data"].get("createdAt") or "")

        esperando = sorted(
            self.store.query("runs", [("status", "==", "queued")], sin=("steps",)), key=orden
        )
        # Lo que ya se escribió a un `claude` vivo lo leerá ese mismo proceso; se deja
        # preparado antes de readoptarlo (su worker empieza en cuanto aquí se espera algo).
        inyectados = {d["id"] for d in esperando if d["data"].get("inyectado")}
        adjuntados: set[str] = set()
        for doc in esperando:
            if doc["id"] in inyectados and (entrada := self._entrada(doc)) is not None:
                proceso = str(doc["data"].get("proceso") or "")
                self._pendientes_readopcion.setdefault(proceso, {})[doc["id"]] = entrada
                self._fin.setdefault(doc["id"], asyncio.Event())
                adjuntados.add(doc["id"])
        readoptados: set[str] = set()
        for doc in sorted(
            self.store.query("runs", [("status", "==", "running")], sin=("steps",)), key=orden
        ):
            estado = await self._recuperar(doc)
            if estado == "cortados":  # murió sin acabar: `failed`, y luego sigue sola
                estado = "fallidos"
                cortadas.append(str(doc["data"]["session"]))
            if estado == "readoptados":
                readoptados.add(Path(str(doc["data"].get("log") or "")).stem)
            n[estado] += 1
        for proceso in [p for p in self._pendientes_readopcion if p not in readoptados]:
            # Su proceso ya no está: vuelven a la cola como cualquier otro mensaje.
            for rid in self._pendientes_readopcion.pop(proceso):
                self._fuera_del_proceso(rid)
                inyectados.discard(rid)
                adjuntados.discard(rid)
        for doc in esperando:
            if doc["id"] in inyectados:
                if doc["id"] not in adjuntados:
                    self._fallido(doc["id"])  # sin entrada (adjunto perdido): como en la cola
                    n["fallidos"] += 1
                continue
            entrada = self._entrada(doc)
            if entrada is None:
                self._fallido(doc["id"])
                n["fallidos"] += 1
                continue
            self._encolar(str(doc["data"]["session"]), doc["id"], entrada)
            n["encolados"] += 1
        # Una sesión cortada sigue sola, como al escribir «continue» en Claude Code. No si ya tenía
        # un mensaje del usuario en cola (sigue con ese), si espera su respuesta a una pregunta con
        # botones (el «continue» la borraría) o si no llegó a empezar (sería una conversación
        # nueva sin su mensaje: queda el botón Reintentar).
        for sid in dict.fromkeys(cortadas):
            sesion = self.store.get("sessions", sid)
            d = sesion["data"] if sesion else {}
            if d.get("started") and not self._frena_la_espera(d) and not self.busy(sid):
                await self.start(sid, CONTINUAR, display=i18n.t(AVISO_CONTINUAR), origen="reinicio")
                n["continuados"] += 1
        n["reanudados"] = self._reanudar_cortes_recientes()
        n["alRenovar"] = self.al_renovar.recuperar()
        # Aquí y no arriba: `encargo` lleva a `bandeja` y `automaticas`, que importan este módulo.
        from bandeja.llamada.encargo import soltar_sin_agente

        try:
            if sueltas := soltar_sin_agente(self.store, datetime.now(UTC)):
                log.warning("encargos por voz cortados antes de lanzarse, ya libres: %s", sueltas)
        except Exception:  # recoger encargos cortados nunca vale más que arrancar
            log.exception("no se pudieron recoger los encargos cortados")
        return n

    def _reanudar_cortes_recientes(self) -> int:
        """Un reinicio del núcleo se llevó la espera de una reanudación automática: los runs
        cortados de las últimas horas (y que nadie ha seguido) vuelven a programarla. Los viejos
        se quedan con su botón."""
        desde = (
            (datetime.now(UTC) - timedelta(hours=RECIENTE_REANUDAR_H))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        for doc in self.store.query(
            "runs",
            [("status", "in", ["done", "failed"])],
            sin=("steps",),
        ):
            d = doc["data"]
            if str(d.get("endedAt") or "") < desde:
                continue
            sesion = self.store.get("sessions", str(d.get("session") or ""))
            ultimo = (sesion["data"] if sesion else {}).get("lastRun")
            if (
                not d.get("reanudar")
                or not isinstance(ultimo, dict)
                or ultimo.get("id") != doc["id"]
            ):
                continue
            self._reanudar_sola(str(d["session"]), doc["id"], d, None)
        return len(self._auto)  # con las que ya programó `_recuperar` al cerrar un run cortado

    def _entrada(self, doc: Doc) -> str | None:
        """Lo que recibía `claude` de un run que esperaba en la cola: el prompt y sus adjuntos."""
        d = doc["data"]
        if self.store.get("sessions", str(d.get("session") or "")) is None or not d.get("prompt"):
            return None
        ids = [a.get("id") for a in d.get("adjuntos") or [] if isinstance(a, dict)]
        try:
            adjuntos = Adjuntos(self.cfg.adjuntos).resolver(ids) if ids else []
        except (KeyError, ValueError):
            return None  # el adjunto ya no está: mejor no lanzarlo a medias
        return str(d["prompt"]) + bloque(adjuntos)

    def _fallido(self, rid: str) -> None:
        fin = ahora_iso()
        doc = self._actualizar("runs", rid, {"status": "failed", "error": REINICIO, "endedAt": fin})
        sid = str(doc["data"].get("session") or "")
        self._ultimo(sid, {"id": rid, "status": "failed", "endedAt": fin})

    async def _recuperar(self, doc: Doc) -> str:
        d = doc["data"]
        rid, sid = doc["id"], str(d.get("session") or "")
        sesion = self.store.get("sessions", sid)
        log = Path(str(d.get("log") or ""))
        hay_log = bool(d.get("log")) and log.is_file()
        pid, inicio, pgid = d.get("pid"), d.get("pidStart"), d.get("pgid")
        if not isinstance(pid, int) and hay_log:  # se cortó al lanzar: se busca por su log
            pid = pid_por_log(log)
            if pid is not None:
                inicio = arranque(pid)
                with contextlib.suppress(OSError):
                    pgid = os.getpgid(pid)
                self._actualizar("runs", rid, {"pid": pid, "pgid": pgid, "pidStart": inicio})
        nuestro = (
            isinstance(pid, int)
            and pid_vivo(pid)
            and es_el_claude(pid, sid, inicio if isinstance(inicio, int) else None)
        )
        if sesion is None or not hay_log:
            if nuestro:  # sin sesión o sin log no se puede seguir: no se deja suelto sin tope
                assert isinstance(pid, int)
                suelto = Proceso(pid, int(pgid or pid), inicio=arranque(pid))
                suelto.arbol = d.get("motor") in ("codex", "opencode")
                suelto.senal(signal.SIGKILL)
            self._fallido(rid)  # de antes, o sin lo necesario para seguirlo
            return "fallidos"
        if nuestro:
            self._readopcion.add(rid)
            self._encolar(sid, rid, str(d.get("prompt") or ""))  # primero en su cola
            return "readoptados"
        # Sin `/proc` (macOS) no se reconoce a uno vivo: se le cierra la entrada para que salga,
        # como cuando su tubería moría con el núcleo. Si no lo lee nadie, no hace nada.
        Proceso(0, 0, entrada=reabrir_entrada(log)).cerrar_stdin()
        ruta_entrada(log).unlink(missing_ok=True)
        # Murió mientras el núcleo estaba caído: lo que diga su log (sin registrar su uso viejo).
        # Si leyó mensajes que el usuario le mandó a mitad, el hilo se parte igual.
        pasos = Pasos(
            str(sesion["data"].get("cwd") or ""),
            self._persona_de(sesion["data"]),
            self.registro.etiqueta_persona,
        )
        muerto = Proceso(pid if isinstance(pid, int) else 0, int(pgid or pid or 0))
        vivo = _Vivo(muerto, log, rid, lambda: _segundos_desde(d.get("startedAt")))
        vivo.cerrado = True
        vivo.pendientes = self._pendientes_readopcion.pop(log.stem, {})
        vivo.base = dict(d.get("tokensBase") or {})
        vivo.recordar_fondo(fondo_del_log(log, _entero(d.get("logDesde"))))
        self._vivos[sid] = vivo
        visto = Uso()
        visto.de_partida = dict(vivo.base)
        try:
            resultado = await self._leer(
                _lineas(log, None, _entero(d.get("logDesde"))),
                sid,
                True,
                pasos,
                visto,
                uso_desde=log.stat().st_size,
            )
        finally:
            if self._vivos.get(sid) is vivo:
                del self._vivos[sid]
            self._procs.pop(sid, None)
        error = None if resultado is not None else REINICIO
        # Contestó, pero lo que seguía de fondo murió con el PC: se reanuda como cualquier corte.
        # Sin `result` ya sigue sola con «continue».
        vivo.marcas = _Marcas(parcial=True)
        cortadas, cortes = _cortadas(vivo) if resultado is not None else ([], [])
        # Las marcas de este run se estamparon al releer el log, no cuando ocurrieron, y
        # las anteriores se perdieron con el reinicio: no se guardan, solo que el run es parcial.
        self._cerrar(
            sid,
            vivo.rid,
            resultado,
            error,
            pasos,
            vivo.segundos(),
            uso=visto if resultado is None else None,
            sin_respuesta=self._sin_respuesta(rid, resultado, None, log) if resultado else None,
            base=vivo.base,
            cortadas=cortadas,
            cortes=[c for c in cortes if c["tipo"] == "comando"],
            marcas=vivo.marcas.tomar(),
        )
        self._devolver_a_la_cola(sid, vivo)
        return "cerrados" if resultado is not None else "cortados"

    async def _readoptar(self, session_id: str, rid: str) -> None:
        doc = self.store.get("runs", rid)
        sesion = self.store.get("sessions", session_id)
        assert doc is not None and sesion is not None
        d = doc["data"]
        inicio = d.get("pidStart")
        log = Path(str(d["log"]))
        proc = Proceso(
            int(d["pid"]),
            int(d.get("pgid") or d["pid"]),
            inicio=inicio if isinstance(inicio, int) else None,
            entrada=reabrir_entrada(log),
        )
        proc.arbol = d.get("motor") in ("codex", "opencode")
        ya_leido = log.stat().st_size  # su uso hasta aquí ya se registró antes del reinicio
        self._publicar(session_id, _evento_start(rid, d))  # Con el mensaje del usuario
        await self._seguir(
            session_id,
            rid,
            proc,
            log,
            bool(sesion["data"].get("started")),
            Pasos(
                str(sesion["data"].get("cwd") or ""),
                self._persona_de(sesion["data"]),
                self.registro.etiqueta_persona,
            ),
            Uso(),
            self.cfg.run_timeout_s - _segundos_desde(d.get("startedAt")),
            lambda: _segundos_desde(d.get("startedAt")),
            uso_desde=ya_leido,
            desde=_entero(d.get("logDesde")),
            base=d.get("tokensBase") if isinstance(d.get("tokensBase"), dict) else None,
            una_vez=d.get("motor") in ("codex", "opencode"),
        )

    def limpiar_logs(self) -> int:
        """Borra los logs de runs de hace más de `runs_keep_days` (nunca los de runs vivos)."""
        if not self.runs_dir.is_dir():
            return 0
        vivos = {
            Path(str(d["data"]["log"])).stem
            for d in self.store.query(
                "runs", [("status", "in", ["running", "queued"])], sin=("steps",)
            )
            if d["data"].get("log")
        }
        limite = time.time() - self.cfg.runs_keep_days * 86400
        n = 0
        for f in self.runs_dir.iterdir():
            with contextlib.suppress(FileNotFoundError):
                if (
                    (f.is_file() or f.is_fifo())
                    and f.stem not in vivos
                    and f.stat().st_mtime < limite
                ):
                    f.unlink()
                    n += 1
        return n
