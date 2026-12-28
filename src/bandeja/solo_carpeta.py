"""«Solo la carpeta del proyecto»: Claude sin terminal y encerrado en la carpeta del chat.

Las reglas `deny` y el bloqueo de Claude Code no cierran las órdenes de terminal (un `cat` o un
`python3 -c` leen fuera), y su aislamiento no arranca en todos los equipos (medido en Ubuntu 26.04).
Así que aquí no hay terminal: la sesión nace sin nada y se le dan solo las herramientas de ficheros
y de web. Como `argv_ligera`, se construye desde cero; nada de lo que la bandeja añada al run normal
(plugins, permisos concedidos, reglas de extensiones) llega aquí sin pasar por esta lista.

El interruptor es un fichero junto a `auth.json`, fuera de lo que una sesión puede escribir.
"""

from __future__ import annotations

import json
from pathlib import Path

from bandeja.config import Config

HERRAMIENTAS = (
    "Read",
    "Glob",
    "Grep",
    "Edit",
    "Write",
    "NotebookEdit",
    "TodoWrite",
    "WebSearch",
    "WebFetch",
)
# Del servidor MCP de la bandeja, solo lo que no ejecuta nada ni lee fuera
HERRAMIENTAS_BANDEJA = ("preguntar", "mostrar", "bloqueo_pc")

REGLA = (
    "En esta instalación solo puedes trabajar dentro de la carpeta del proyecto: puedes leer, "
    "crear y editar ficheros en ella y buscar en la web. No tienes terminal ni puedes ejecutar "
    "programas, y no puedes leer ni escribir fuera. Si algo lo necesita, dilo en una frase y no "
    "intentes rodearlo: lo decide el usuario en Ajustes. Si la carpeta tiene un CLAUDE.md, léelo "
    "antes de empezar."
)

SIN_AUTOMATICAS = (
    "Con «Solo la carpeta del proyecto» encendido, las tareas automáticas no corren: necesitan la "
    "terminal. Apágalo en Ajustes o pide la tarea en un chat."
)
SOLO_CLAUDE = (
    "Con «Solo la carpeta del proyecto» encendido solo contesta Claude: Codex y OpenCode no quedan "
    "encerrados en la carpeta. Cambia el modelo del chat."
)
CARPETA_AMPLIA = (
    "La carpeta de este proyecto contiene tu carpeta personal o los ajustes de Scroll Builder, así "
    "que limitar a ella no protege nada. Elige una carpeta más concreta para el proyecto."
)


def _marca(cfg: Config) -> Path:
    return cfg.auth_path.parent / "solo-carpeta"


def activo(cfg: Config) -> bool:
    # `lexists` y no el contenido: ante la duda (un enlace roto, sin permiso), cerrado
    try:
        _marca(cfg).lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def poner(cfg: Config, encendido: bool) -> None:
    marca = _marca(cfg)
    if encendido:
        marca.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        marca.touch(mode=0o600)
    else:
        marca.unlink(missing_ok=True)


def carpeta_amplia(cfg: Config, repo: Path) -> bool:
    """Si «la carpeta» se traga el home o lo que la bandeja guarda aparte."""
    real = repo.resolve()
    protegidas = (Path.home(), cfg.auth_path.parent, cfg.claves_path.parent)
    return any(p.resolve().is_relative_to(real) for p in protegidas)


def raices_visuales(cfg: Config, repo: Path) -> list[str]:
    return [str(repo), str(cfg.adjuntos)]


def ajustes(repo: Path, servidor: str, deny: list[str]) -> dict[str, object]:
    """El `--settings`. `.git` no se escribe: la bandeja ejecuta `git` en esa carpeta, y un
    `fsmonitor` o un hook plantados correrían fuera del encierro."""
    return {
        "permissions": {
            # Aquí y no en `--allowedTools`, que parte por espacios las rutas
            "allow": [
                "Read",
                "Glob",
                "Grep",
                "TodoWrite",
                "WebSearch",
                "WebFetch",
                f"Edit(/{repo}/**)",
                *(f"mcp__{servidor}__{h}" for h in HERRAMIENTAS_BANDEJA),
            ],
            "blockReadsOutsideWorkingDirectories": True,
            "blockWritesOutsideWorkingDirectories": True,
            "deny": [
                *deny,
                f"Edit(/{repo}/.git/**)",
                f"Edit(/{repo}/**/.git/**)",
            ],
        },
        "disableAllHooks": True,
        "disableSkillShellExecution": True,
    }


def argv(
    *,
    cfg: Config,
    repo: Path,
    session_id: str,
    resume: bool,
    model: str,
    mcp: str,
    servidor: str,
    deny: list[str],
    sistema: str,
    esfuerzo: str = "",
) -> list[str]:
    """argv de `claude -p` encerrado en `repo`. `mcp` es el `--mcp-config` de la bandeja."""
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
        *(["--resume", session_id] if resume else ["--session-id", session_id]),
        "--add-dir",
        str(cfg.adjuntos),
        *(["--max-turns", str(cfg.max_turns)] if cfg.max_turns else []),
        "--permission-mode",
        "dontAsk",  # lo que no está en `--allowedTools` se deniega, sin clasificador
        "--setting-sources",
        "",  # ni los ajustes del usuario ni los del repo: podrían abrir carpetas o lanzar órdenes
        "--strict-mcp-config",
        "--mcp-config",
        mcp,
        "--tools",
        ",".join(HERRAMIENTAS),
        "--settings",
        json.dumps(ajustes(repo, servidor, deny), ensure_ascii=False),
        "--append-system-prompt",
        sistema,
    ]
