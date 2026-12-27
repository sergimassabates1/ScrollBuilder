"""Guarda `PreToolUse` (Bash): quitar worktrees y ramas a la fuerza sin perder trabajo.

Una regla de texto no distingue limpiar de perder trabajo. Esta guarda deja pasar
`git worktree remove --force` y `git branch -D` cuando COMPRUEBA que no se pierde nada, y si no,
los deniega diciendo cómo resolverlo:

- worktree: enlazado, sin bloquear, sin cambios ni ficheros nuevos, y sus commits en alguna rama;
- rama: nunca `main`/`master`; su último commit tiene que estar en el remoto o en la principal;
- si no puede comprobarlo (variables, `xargs`, carpeta incierta, git que falla), deniega.

Solo deniega o calla: el permiso lo siguen dando las reglas `allow`. Protege contra accidentes,
no ve git dentro de scripts, `make` o alias de shell. Solo usa la biblioteca estándar.
"""

import os
import re
import subprocess
import sys
import time
from typing import Any

from bandeja.guardas.git_push import (
    AJUSTES,
    ENVOLTORIOS,
    INCIERTO,
    MAX_PROFUNDIDAD,
    OBJETIVOS,
    SHELLS,
    _cabeza,
    _entorno_git,
    _prepara,
    _ruta,
    _segmentos_pre,
    _subcomando_git,
    _tokens,
    denegar,
    dos_lecturas,
    entrada,
    tr,
)

PROTEGIDAS = {"main", "master"}
TIMEOUT_GIT = 10  # por llamada a git
# Plazo total de la guarda: con muchas ramas o git colgado, las llamadas sumarían más que el
# `timeout` del hook (hooks.json) y Claude Code dejaría pasar el comando. Al agotarlo, un comando
# de limpieza se deniega («no pude comprobar»).
PRESUPUESTO = 20.0
_PLAZO = [0.0]  # instante (`time.monotonic`) en que se acaba el plazo de la comprobación en curso
MAX_FICHEROS = 5
SIN_VARIABLES = "$`*?[{\\\0"  # una ruta o rama con esto no se sabe qué es hasta que corre
# Opciones de `git branch` que se comen el token siguiente como valor (comprobado con git 2.53: el
# valor no es una rama y un `-D` detrás se lee como valor). Las de valor opcional solo lo admiten
# pegado (`--column=…`, `--color=…`, `--abbrev=…`, `--track=…`) y NO van aquí: no se comen nada.
BRANCH_CON_VALOR = {
    "--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--sort", "--format",
    "-u", "--set-upstream-to",
}  # fmt: skip


def msg_no_pude(detalle: object) -> str:
    return tr(
        f"no pude comprobar si se pierde trabajo ({detalle}). Repítelo como una orden simple, con "
        "la ruta o la rama escritas enteras",
        f"could not check whether work would be lost ({detalle}). Run it again as a plain "
        "command, with the full path or branch name",
    )


class NoPude(Exception):
    """No se puede decidir (git falló, timeout, ruta incierta): el hook falla cerrado."""


class SinRepo(Exception):
    """El directorio no es un repo git: el comando de git falla solo y no hay nada que perder."""


def _git(repo: str, *args: str, optional_locks: bool = True) -> subprocess.CompletedProcess[str]:
    entorno = {
        k: v
        for k, v in os.environ.items()
        if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")
    }
    if not optional_locks:
        entorno["GIT_OPTIONAL_LOCKS"] = "0"  # `status` no toca el índice de nadie
    restante = _PLAZO[0] - time.monotonic()
    if restante <= 0:
        raise NoPude(tr("se agotó el plazo total de la comprobación", "the check ran out of time"))
    try:
        return subprocess.run(
            ["git", "-C", repo, *args],
            capture_output=True,
            text=True,
            timeout=min(TIMEOUT_GIT, restante),
            check=False,
            env=entorno,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise NoPude(f"`git {' '.join(args[:2])}`: {type(e).__name__}") from e


def _resuelve_worktree(repo: str, arg: str) -> str:
    """El worktree que git elegirá para `arg`: git prueba primero el final del nombre, tal cual
    (sin quitar una `/` final: con ella no coincide con nada), si es único entre los worktrees, y
    luego la ruta."""
    r = _git(repo, "worktree", "list", "--porcelain")
    if r.returncode == 128 and "not a git repository" in r.stderr:
        raise SinRepo  # git fallará solo: no hay worktree que quitar
    if r.returncode != 0:
        raise NoPude(tr("`git worktree list` falló", "`git worktree list` failed"))
    rutas = [ln[len("worktree ") :] for ln in r.stdout.splitlines() if ln.startswith("worktree ")]
    coinciden = [p for p in rutas if arg and (p == arg or p.endswith("/" + arg))]
    if len(coinciden) == 1:
        return os.path.realpath(coinciden[0])
    return os.path.realpath(os.path.join(repo, os.path.expanduser(arg)))


def _bloqueado(repo: str, destino: str) -> bool:
    r = _git(repo, "worktree", "list", "--porcelain")
    if r.returncode != 0:
        raise NoPude("git worktree list")
    for bloque in r.stdout.split("\n\n"):
        lineas = bloque.splitlines()
        if lineas and os.path.realpath(lineas[0].removeprefix("worktree ")) == destino:
            return any(ln == "locked" or ln.startswith("locked ") for ln in lineas)
    return False


def _quita_worktree(args: list[str], trabajo: str, con_xargs: bool) -> str | None:
    """`args`: lo que sigue a `git worktree remove`. Motivo del rechazo o None."""
    fuerza = False
    pos: list[str] = []
    fin = False
    for a in args:
        if fin or a == "-" or not a.startswith("-"):
            pos.append(a)
        elif a == "--":
            fin = True
        elif a.startswith("--"):
            nombre = a.split("=", 1)[0]
            fuerza = fuerza or (len(nombre) >= 3 and "--force".startswith(nombre))
        else:
            fuerza = fuerza or "f" in a[1:]
    if not fuerza:
        return None  # sin --force git ya protege un worktree con cambios
    if con_xargs:
        raise NoPude(tr("la ruta llega por `xargs`", "the path comes through `xargs`"))
    if len(pos) != 1:
        return None  # sin ruta o con varias, git falla solo
    arg = pos[0]
    if any(c in arg for c in SIN_VARIABLES):
        raise NoPude(
            tr(
                f"la ruta «{arg}» lleva variables o comodines",
                f"the path «{arg}» has variables or wildcards",
            )
        )
    if trabajo == INCIERTO:
        raise NoPude(
            tr(
                "el directorio donde corre es incierto (`cd -`, `$VAR`, subshell…)",
                "the folder it runs in is uncertain (`cd -`, `$VAR`, subshell…)",
            )
        )
    try:
        destino = _resuelve_worktree(trabajo, arg)
    except SinRepo:
        return None
    if not os.path.isfile(os.path.join(destino, ".git")):
        return tr(
            f"«{destino}» no es un worktree enlazado: compruébalo con `git worktree list`",
            f"«{destino}» is not a linked worktree: check with `git worktree list`",
        )
    if _bloqueado(trabajo, destino):
        return tr(
            f"«{destino}» está bloqueado (`git worktree lock`): alguien lo está usando",
            f"«{destino}» is locked (`git worktree lock`): someone is using it",
        )
    suelta = _git(destino, "symbolic-ref", "-q", "HEAD")
    if suelta.returncode not in (0, 1):
        raise NoPude(tr(f"no pude leer HEAD de {destino}", f"could not read HEAD of {destino}"))
    if suelta.returncode == 1:  # HEAD suelta: sus commits solo viven en este worktree
        sha = _git(destino, "rev-parse", "HEAD")
        if sha.returncode != 0 or not sha.stdout.strip():
            raise NoPude(
                tr(
                    f"no pude leer el commit de {destino}",
                    f"could not read the commit of {destino}",
                )
            )
        c = _git(
            destino, "for-each-ref", "--count=1", "--format=%(refname)",
            "--contains", sha.stdout.strip(), "refs/heads", "refs/remotes",
        )  # fmt: skip
        if c.returncode != 0:
            raise NoPude(
                tr(
                    f"no pude ver qué ramas contienen {sha.stdout.strip()[:10]}",
                    f"could not see which branches contain {sha.stdout.strip()[:10]}",
                )
            )
        if not c.stdout.strip():
            return tr(
                f"«{destino}» está en HEAD suelta y su commit no está en ninguna rama. Guárdalo "
                "antes: `git switch -c <rama>` y súbela",
                f"«{destino}» has a detached HEAD whose commit is in no branch. Save it first: "
                "`git switch -c <branch>` and push it",
            )
    s = _git(destino, "status", "--porcelain", "--untracked-files=all", optional_locks=False)
    if s.returncode != 0:
        raise NoPude(f"git status, {destino}")
    lineas = [ln for ln in s.stdout.splitlines() if ln.strip()]
    if lineas:
        lista = ", ".join(ln[3:] for ln in lineas[:MAX_FICHEROS])
        mas = " …" if len(lineas) > MAX_FICHEROS else ""
        return tr(
            f"«{destino}» tiene cambios sin guardar ({lista}{mas}): haz commit y súbelo antes",
            f"«{destino}» has unsaved changes ({lista}{mas}): commit and push them first",
        )
    return None


def _borra_ramas(args: list[str], trabajo: str, con_xargs: bool) -> str | None:
    """`args`: lo que sigue a `git branch`. Motivo del rechazo o None."""
    borra = fuerza = remotas = False
    pos: list[str] = []
    fin = saltar = False
    for a in args:
        if saltar:
            saltar = False
        elif fin or a == "-" or not a.startswith("-"):
            pos.append(a)
        elif a == "--":
            fin = True
        elif a.startswith("--"):
            nombre = a.split("=", 1)[0]
            saltar = "=" not in a and nombre in BRANCH_CON_VALOR
            borra = borra or (len(nombre) >= 3 and "--delete".startswith(nombre))
            fuerza = fuerza or (len(nombre) >= 6 and "--force".startswith(nombre))
            remotas = remotas or (len(nombre) >= 5 and "--remotes".startswith(nombre))
        else:
            letras = a[1:]
            saltar = a in BRANCH_CON_VALOR or letras.endswith("u")  # `-u <rama>`, `-vu <rama>`
            borra = borra or "d" in letras or "D" in letras
            fuerza = fuerza or "f" in letras or "D" in letras
            remotas = remotas or "r" in letras
    if not (borra and fuerza) or remotas:
        return None  # `-d` sin force: git ya protege; `-r` borra referencias remotas locales
    if con_xargs:
        raise NoPude(tr("las ramas llegan por `xargs`", "the branches come through `xargs`"))
    if not pos:
        return None  # sin ramas, git falla solo
    if trabajo == INCIERTO:
        raise NoPude(
            tr(
                "el repo donde corre es incierto (`cd -`, `$VAR`, `GIT_DIR`, subshell…)",
                "the repo it runs in is uncertain (`cd -`, `$VAR`, `GIT_DIR`, subshell…)",
            )
        )
    for rama in pos:
        if any(c in rama for c in SIN_VARIABLES):
            raise NoPude(
                tr(
                    f"la rama «{rama}» lleva variables o comodines",
                    f"the branch «{rama}» has variables or wildcards",
                )
            )
        if rama in PROTEGIDAS:
            return tr(f"`{rama}` es la rama principal: no se borra", f"`{rama}` is the main branch")
        r = _git(trabajo, "rev-parse", "--verify", "-q", f"refs/heads/{rama}^{{commit}}")
        if r.returncode == 128 and "not a git repository" in r.stderr:
            return None  # git fallará solo: no hay nada que borrar
        if r.returncode == 1:
            continue  # la rama no existe: git dará el error
        if r.returncode != 0 or not r.stdout.strip():
            raise NoPude(tr(f"no pude leer la rama {rama}", f"could not read the branch {rama}"))
        sha = r.stdout.strip()
        # En el remoto o en la principal: sitios que esta misma orden no puede borrar
        c = _git(
            trabajo, "for-each-ref", "--count=1", "--format=%(refname)",
            "--contains", sha, "refs/remotes", "refs/heads/main", "refs/heads/master",
        )  # fmt: skip
        if c.returncode != 0:
            raise NoPude(f"git for-each-ref, {sha[:10]}")
        if not c.stdout.strip():
            return tr(
                f"la rama «{rama}» tiene commits que no están en el remoto ni en la principal: "
                "súbela (`git push <remoto> <rama>`) o déjala",
                f"branch «{rama}» has commits that are neither on the remote nor in the main "
                "branch: push it (`git push <remote> <branch>`) or keep it",
            )
    return None


def _limpieza(limpio: list[str], cwd: str, entorno: dict[str, str], con_xargs: bool) -> str | None:
    """Si `limpio` es un `git worktree remove` o un `git branch` de borrado forzado, lo analiza."""
    sub = _subcomando_git(limpio)
    if sub not in ("worktree", "branch"):
        return None
    i, trabajo, _ = _cabeza(limpio, cwd, entorno)
    args = limpio[i + 1 :]
    try:
        if sub == "worktree":
            return _quita_worktree(args[1:], trabajo, con_xargs) if args[:1] == ["remove"] else None
        return _borra_ramas(args, trabajo, con_xargs)
    except NoPude as e:
        return msg_no_pude(e)
    except Exception as e:  # cualquier otro fallo en un caso de limpieza: falla cerrado
        return msg_no_pude(type(e).__name__)


def _huele_a_limpieza(comando: str) -> bool:
    """Lectura basta del texto, solo para decidir si un fallo inesperado debe denegar."""
    if re.search(r"\bworktree\b[\s\S]*\bremove\b", comando):
        return True
    return bool(
        re.search(r"\bbranch\b", comando) and re.search(r"(?:^|\s)-[A-Za-z]*[dD]|--de", comando)
    )


def _evalua(
    comando: str,
    cwd: str,
    nivel: int,
    con_xargs: bool = False,
    entorno: dict[str, str] | None = None,
    salida: dict[str, Any] | None = None,
) -> str | None:
    """`salida`, si se pasa, recibe el `cwd` con que acaba el comando (`eval` corre en la shell
    actual y su `cd` sigue valiendo; `sh -c` es un proceso hijo)."""
    if nivel > MAX_PROFUNDIDAD:
        if _huele_a_limpieza(comando):
            return msg_no_pude(tr("shells demasiado anidados", "shells nested too deep"))
        return None
    exportado = dict(entorno or {})
    pila: list[str] = []  # directorios al abrir cada `( … )`: el `cd` de dentro no sale del grupo
    cd_condicional: int | None = None  # época de un `cd` que puede no haberse ejecutado
    epoca = 0
    for pre, seg, post in _segmentos_pre(_tokens(comando)):
        ante = ""
        for t in pre:
            for ch in t:
                if ch == "(":
                    pila.append(cwd)
                elif ch == ")" and pila:
                    cwd = pila.pop()
                    cd_condicional = None
            sin = t.replace("(", "").replace(")", "")
            if sin not in ("", "&&"):
                epoca += 1
            if sin:
                ante = sin
        if cd_condicional is not None and cd_condicional != epoca:
            cwd, cd_condicional = INCIERTO, None
        if _entorno_git(exportado, seg):
            continue
        limpio, entorno_seg, envoltorios, cwd_seg = _prepara(seg, cwd, exportado)
        base = os.path.basename(limpio[0]) if limpio else ""
        if base in ("cd", "pushd", "popd", "chdir"):
            if base == "popd":
                nuevo = INCIERTO
            else:
                rutas = [a for a in limpio[1:] if not (a.startswith("-") and a != "-")]
                nuevo = _ruta(cwd, rutas[0]) if rutas else INCIERTO
            if ante in ("|", "|&", "&") or post in ("|", "|&", "&"):
                nuevo = INCIERTO  # en una tubería o en segundo plano corre en otro shell
            cd_condicional = epoca if ante in ("&&", "||") else None
            cwd = nuevo
            if salida is not None:
                salida["cwd"] = cwd
            continue
        xargs = con_xargs or "xargs" in envoltorios
        motivo = _limpieza(limpio, cwd_seg, entorno_seg, xargs)
        if motivo:
            return motivo
        heredado = {**exportado, **{k: v for k, v in entorno_seg.items() if k.startswith("GIT_")}}
        if limpio and base in ENVOLTORIOS:  # `flock l -c "git …"`, `watch 'git …'`
            for tok in limpio[1:]:
                palabra = os.path.basename(tok.split(None, 1)[0]) if tok.split() else ""
                if " " in tok and (palabra in OBJETIVOS or palabra in SHELLS):
                    motivo = _evalua(tok, cwd_seg, nivel + 1, xargs, heredado)
                    if motivo:
                        return motivo
        if limpio and limpio[0] == "eval":  # `eval "git worktree remove --force x"`
            dentro: dict[str, Any] = {}
            motivo = _evalua(" ".join(limpio[1:]), cwd_seg, nivel + 1, xargs, heredado, dentro)
            if motivo:
                return motivo
            if "cwd" in dentro:
                cwd = dentro["cwd"]
                if salida is not None:
                    salida["cwd"] = cwd
        if limpio and base in SHELLS:  # `sh -c '...'`, `bash -lc "..."`
            for k, tok in enumerate(limpio[1:], 1):
                if tok.startswith("-") and not tok.startswith("--") and "c" in tok:
                    if k + 1 < len(limpio):
                        motivo = _evalua(limpio[k + 1], cwd_seg, nivel + 1, xargs, heredado)
                        if motivo:
                            return motivo
                    break
    return None


def evaluar(comando: str, cwd: str) -> str | None:
    """Motivo por el que el comando se deniega, o None si este hook no tiene nada que decir."""
    _PLAZO[0] = time.monotonic() + PRESUPUESTO
    try:
        return dos_lecturas(lambda: _evalua(comando, cwd or os.getcwd(), 0))
    except Exception as e:  # un fallo inesperado solo deniega si el comando es de limpieza
        if _huele_a_limpieza(comando):
            return msg_no_pude(type(e).__name__)
        return None


def main(args: list[str] | None = None) -> None:
    args = sys.argv[1:] if args is None else args
    AJUSTES["lang"] = "en" if "en" in args else "es"
    # Sin `try`: si algo falla, sale con error y decide la envoltura (`bandeja.guardas.comando`)
    leido = entrada()
    motivo = evaluar(*leido) if leido else None
    if motivo:
        cabeza = tr(
            "Lo para la guarda de limpieza de Scroll Builder: ", "Stopped by the cleanup guard: "
        )
        denegar(f"{cabeza}{motivo.rstrip('.')}.")


if __name__ == "__main__":
    main()
