"""Las guardas de git que Scroll Builder pone en cada run de Claude (`hooks` del `--settings`).

`git_push` para lo que las reglas `deny` por texto no ven; `limpieza` hace lo mismo al quitar
worktrees y ramas a la fuerza. Van en todos los runs, también si un plugin trae hooks propios: que
un fichero esté en su carpeta no prueba que Claude Code lo tenga cargado.

Claude Code deja pasar la orden cuando un hook falla. Por eso cada guarda va envuelta en `sh`: si
no acaba bien (excepción, módulo que falta, Python que no arranca), la envoltura deniega lo que la
guarda tenía que mirar (`PELIGRO`: cualquier push, o quitar a la fuerza) y deja pasar lo demás.
`onFailure: block` cubre además el plazo agotado (Claude Code 2.1.295 o posterior). Las reglas
`deny` de `bandeja.permisos` siguen puestas: las guardas solo suman.
"""

from __future__ import annotations

import shlex
import sys
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # cada orden arranca la guarda: sin cargar la config ni pydantic
    from bandeja.config import GitPermisos

# guarda -> segundos de plazo
GUARDAS = {"git_push": 30, "limpieza": 45}


# Si la guarda no puede decidir: lo que casa (con `grep -E`) en la orden se deniega. De push, todos:
# sin guarda no se sabe si lleva código a la principal o si fuerza.
_SEP = r"""[[:space:]"'\\]"""  # lo que puede ir delante de una opción dentro del JSON
PELIGRO = {
    "git_push": r"git.*push|gh.*api.*(git/refs|/merges|(-X|--method).*/contents|"
    r"/contents.*(-X|--method))",
    "limpieza": rf"git.*(worktree.*remove.*{_SEP}(--forc|-[a-zA-Z]*f)|"
    rf"branch.*{_SEP}(-[a-zA-Z]*[Df]|--forc))",
}
# Solo se mira `tool_input.command`: la carpeta o la descripción no cuentan. Si no se encuentra, la
# llamada entera.
_ORDEN = r'"command"[[:space:]]*:[[:space:]]*"(\\.|[^"\\])*"'
_PARADO = {
    "git_push": {"es": "ningún push", "en": "any push"},
    "limpieza": {
        "es": "quitar worktrees ni ramas a la fuerza",
        "en": "any forced removal of worktrees or branches",
    },
}
_SIN_GUARDA = {
    "es": (
        "La guarda de git de Scroll Builder ha fallado y no puede comprobar esta orden: no se "
        "ejecuta. Mientras falle no se permite {0}; lo demás funciona. Díselo a la persona (suele "
        "arreglarse actualizando o reinstalando Scroll Builder) y no reescribas la orden para "
        "saltarlo."
    ),
    "en": (
        "The Scroll Builder git guard failed and cannot check this command: it will not run. "
        "While it fails, {0} is blocked; everything else works. Tell the person (updating or "
        "reinstalling Scroll Builder usually fixes it) and do not rewrite the command to get "
        "around it."
    ),
}


def comando(guarda: str, args: list[str]) -> str:
    """La orden de shell del hook; `args` empieza por el idioma."""
    python = shlex.join([sys.executable, "-I", "-m", f"bandeja.guardas.{guarda}", *args])
    idioma = "en" if args[0] == "en" else "es"
    aviso = _SIN_GUARDA[idioma].format(_PARADO[guarda][idioma])
    return (
        f'llamada=$(cat); printf %s "$llamada" | {python} && exit 0; '
        f"junta=$(printf %s \"$llamada\" | tr '\\n' ' '); "
        f'orden=$(printf %s "$junta" | grep -oE {shlex.quote(_ORDEN)}) || orden=$junta; '
        f'if printf %s "$orden" | grep -Eq {shlex.quote(PELIGRO[guarda])}; '
        f"then echo {shlex.quote(aviso)} >&2; exit 2; fi; exit 0"
    )


def hooks(git: GitPermisos, idioma: str) -> dict[str, Any]:
    """La clave `hooks` del `--settings`."""
    ordenes = []
    for guarda, plazo in GUARDAS.items():
        args = [idioma]
        if guarda == "git_push":
            args += [] if git.push else ["--no-push"]
            args += [] if git.pr else ["--directo"]  # sin PRs, se entrega subiendo a main
        ordenes.append(
            {
                "type": "command",
                "command": comando(guarda, args),
                "timeout": plazo,
                "onFailure": "block",
            }
        )
    return {"PreToolUse": [{"matcher": "Bash|Monitor", "hooks": ordenes}]}
