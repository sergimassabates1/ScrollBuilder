"""Guarda `PreToolUse` (Bash) de las sesiones de Scroll Builder: el push que no se puede deshacer.

Las reglas `deny` de `bandeja.permisos` casan por texto y se esquivan con otra forma de la misma
orden (`sh -c`, `-uf`, `+HEAD:main`, un alias, una variable). Esta guarda lee la orden con `shlex`,
también las compuestas (`&&`, `;`, `|`, `sh -c`, `eval`, `$(…)`), y deniega:

- forzar o borrar en el remoto, vaya a la rama que vaya (`-f`, `+rama`, `:rama`, `--mirror`,
  `--delete`, `--prune`), y un push con variables, que no se puede leer antes de que corra;
- cualquier push en un proyecto que no permite subir;
- mover las referencias de `main`/`master` con `gh api`;
- escribir con `gh api` (`contents`, `merges`) en un proyecto que no permite subir.

Los permisos del proyecto llegan por argumentos (`--no-push`, `--lang en`). Solo
deniega o calla: nunca concede un permiso.

Protege contra ACCIDENTES de un agente, no contra quien construye la orden para engañarla: no ve
git dentro de `make`, scripts o funciones de shell.
Solo usa la biblioteca estándar.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote

AJUSTES = {"lang": "es", "push": True}


def tr(es: str, en: str) -> str:
    return en if AJUSTES["lang"] == "en" else es


# Los que Claude Code quita antes de casar una regla (`timeout 60 git push` casa `git push*`) y
# algún otro: el hook tiene que verlos igual, o lo que pasa por la regla `allow` se salta el guarda.
ENVOLTORIOS = {
    "env", "command", "builtin", "noglob", "exec", "nohup", "time", "sudo", "nice", "ionice",
    "stdbuf", "xargs", "timeout", "setsid", "uv", "uvx", "flock", "find", "watch", "unbuffer",
    "doas", "taskset", "chrt",
}  # fmt: skip
OBJETIVOS = {"git", "gh", "cd", "pushd", "popd", "eval"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}  # `find … -exec git push … \;`
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
# Opciones de `git` (antes del subcomando) y de `git push` que llevan su valor en el token siguiente
GIT_CON_VALOR = {
    "-C", "-c", "--config-env", "--git-dir", "--work-tree", "--namespace", "--exec-path",
}  # fmt: skip
PUSH_CON_VALOR = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
MAX_PROFUNDIDAD = 4
# Órdenes propias de git: cualquier otro subcomando puede ser un alias, que puede esconder un push
CONOCIDAS = {
    "add", "am", "apply", "archive", "blame", "branch", "bundle", "cat-file", "check-ignore",
    "check-ref-format", "checkout", "cherry", "cherry-pick", "clean", "clone", "commit",
    "commit-tree", "config", "count-objects", "credential", "describe", "diff", "diff-files",
    "diff-index", "diff-tree", "difftool", "fetch", "filter-branch", "for-each-ref",
    "format-patch", "fsck", "gc", "grep", "hash-object", "help", "init", "log", "ls-files",
    "ls-remote", "ls-tree", "maintenance", "merge", "merge-base", "mv", "name-rev", "notes",
    "prune", "pull", "push", "range-diff", "rebase", "reflog", "remote", "request-pull",
    "reset", "restore", "rev-list", "rev-parse", "revert", "rm", "shortlog", "show",
    "show-branch", "show-ref", "sparse-checkout", "stash", "status", "submodule", "switch",
    "symbolic-ref", "tag", "update-index", "update-ref", "var", "verify-commit", "verify-tag",
    "version", "whatchanged", "worktree", "write-tree",
}  # fmt: skip
ALIAS_NO = {"switch", "checkout", "push", "config"}  # órdenes de git que no son alias
# Palabras de shell que preceden a un comando (`then git push`, `{ git push; }`, `! git push`)
PALABRAS_SHELL = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}"}
# Un directorio que el hook no puede saber (`$PWD`, `cd -`, una ruta que aún no existe…)
INCIERTO = "\0?"


def consejo() -> str:
    """Cómo salir del paso: va en todo motivo que no es un «no» sino un «así no se puede leer»."""
    return tr(
        "Haz el cambio en una orden y el push en otra, escribiendo el remoto y la rama",
        "Make the change in one command and push in another, naming the remote and the branch",
    )


def msg_config() -> str:
    return (
        tr(
            "la orden cambia la configuración de git y luego sube sin destino explícito",
            "the command changes the git config and then pushes without an explicit destination",
        )
        + f". {consejo()}"
    )


# Segunda lectura: `shlex` trata como comentario cualquier `#` (también `a#b`) y se come el salto de
# línea, así que `ls # x` + salto + orden quedaba en una sola orden; y `\` + salto dejaba un salto
# suelto como argumento. Cada orden se lee como antes y otra vez limpia; basta con que una deniegue,
# así que la segunda lectura solo puede volver la guarda más estricta.
# Tercera, solo si un heredoc sin comillas trae `\\`: bash lo entrega como `\` y la shell que lo
# lee une esa línea con la siguiente.
_LIMPIA = [False]
_EXPANDE = [False]  # ¿es la tercera lectura?
_HAY_DOBLE = [False]  # la segunda ha visto un `\\` en un heredoc sin comillas
_ANTES_DE_COMENTARIO = set(" \t\n;&|()<>")
_HEREDOC = re.compile(r"<<(-?)[ \t]*(\\?)(['\"]?)([A-Za-z_][\w.-]*)\3")


def _linea_de_heredoc(linea: str) -> str:
    """Una línea del cuerpo, leída sola: un apóstrofo de un texto no puede tapar lo que sigue."""
    limpia = _sin_comentarios(linea)
    try:
        shlex.split(limpia)
    except ValueError:
        return limpia.replace('"', " ").replace("'", " ")
    return limpia


def _sin_comentarios(texto: str) -> str:
    """`texto` sin comentarios de shell (el salto de línea se queda) y con las líneas partidas con
    `\\` unidas. No toca un `#` entre comillas, escapado o dentro de una palabra."""
    texto = texto.replace("\r\n", "\n")
    out: list[str] = []
    comilla = ""  # "", "'", '"' o "$'"
    previo = "\n"  # el carácter que decide si un `#` empieza palabra
    finales: list[tuple[str, bool, bool]] = []  # abiertos en esta línea: (cierre, `<<-`, literal)
    i, n = 0, len(texto)
    while i < n:
        c = texto[i]
        if c == "\\" and comilla != "'":
            if texto[i + 1 : i + 2] != "\n":
                out.append(texto[i : i + 2])
                previo = "a"
            i += 2
            continue
        if comilla:
            if c == comilla[-1]:
                comilla = ""
            out.append(c)
            previo, i = "a", i + 1
            continue
        if c == "#" and previo in _ANTES_DE_COMENTARIO:
            fin = texto.find("\n", i)
            i = n if fin < 0 else fin
            continue
        if c in "'\"":
            comilla = "$'" if c == "'" and previo == "$" else c
        elif texto.startswith("<<", i) and previo != "<":
            abre = _HEREDOC.match(texto, i)
            if abre:
                literal = bool(abre.group(2) or abre.group(3))
                finales.append((abre.group(4), bool(abre.group(1)), literal))
        out.append(c)
        previo, i = c, i + 1
        if c == "\n" and finales:
            for final, sin_tabs, literal in finales:
                partida = ""  # lo que llevamos de una línea partida con `\`
                interna = ""  # lo mismo, tal como lo lee la shell que recibe el heredoc
                while i < n:
                    fin = texto.find("\n", i)
                    linea = texto[i:] if fin < 0 else texto[i:fin]
                    i = n if fin < 0 else fin + 1
                    if (partida or interna) and sin_tabs:
                        linea = linea.lstrip("\t")
                    # Con `<<EOF` bash une antes de buscar el cierre; con `<<'EOF'`, el cierre manda
                    entera = linea if literal else partida + linea
                    cierra = entera.strip() == final
                    if cierra:
                        if partida and literal:
                            out.append(_linea_de_heredoc(partida) + "\n")
                        if interna:
                            out.append(_linea_de_heredoc(interna) + "\n")
                        out.append(entera + "\n")
                        partida = ""
                        break
                    partida += linea
                    if _sigue_en_la_otra(partida) and i < n:
                        partida = partida[:-1]
                        continue
                    if not literal and "\\\\" in partida:
                        _HAY_DOBLE[0] = True
                    expande = _EXPANDE[0] and not literal
                    interna += partida.replace("\\\\", "\\") if expande else partida
                    if expande and _sigue_en_la_otra(interna) and i < n:
                        interna, partida = interna[:-1], ""
                        continue
                    out.append(_linea_de_heredoc(interna) + "\n")
                    partida = interna = ""
            finales = []
    return "".join(out)


def _sigue_en_la_otra(linea: str) -> bool:
    """La línea acaba en un `\\` que la une con la siguiente. Uno escapado (`\\\\`) o dentro de
    un comentario, no."""
    limpia = _sin_comentarios(linea)
    return (len(limpia) - len(limpia.rstrip("\\"))) % 2 == 1


def dos_lecturas(evaluar_una: Callable[[], str | None]) -> str | None:
    _HAY_DOBLE[0] = False
    try:
        for limpia, expande in ((False, False), (True, False), (True, True)):
            if expande and not _HAY_DOBLE[0]:
                break
            _LIMPIA[0], _EXPANDE[0] = limpia, expande
            motivo = evaluar_una()
            if motivo:
                return motivo
        return None
    finally:
        _LIMPIA[0] = _EXPANDE[0] = False


def _tokens(texto: str) -> list[str]:
    """Tokens con los separadores de comandos sueltos; si las comillas no cierran, a lo bruto."""
    if _LIMPIA[0]:
        texto = _sin_comentarios(texto)
    try:
        lex = shlex.shlex(texto, posix=True, punctuation_chars=";&|()\n")
        lex.whitespace = " \t\r"
        lex.whitespace_split = True
        if _LIMPIA[0]:
            lex.commenters = ""  # ya no quedan
        return list(lex)
    except ValueError:
        # En la segunda lectura, el salto de línea no se va con los espacios que lo preceden
        espacios = r"[^\S\n]+" if _LIMPIA[0] else r"\s+"
        return [t for t in re.split(r"(\n|&&|\|\||[;&|()])|" + espacios, texto) if t]


_ASIGNACION = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*")


def desenvolver(seg: list[str]) -> tuple[list[str], dict[str, str], list[str]]:
    """Quita del segmento las variables de entorno y los envoltorios (`timeout 60`, `nice -n 5`,
    `env -i X=1`, `stdbuf -oL`, `uv run --project X`…) con sus opciones y valores. Devuelve el
    comando de verdad, las variables vistas y los envoltorios quitados (para saber si hubo
    `xargs`, que añade argumentos que el hook no ve). Sin gramática de cada envoltorio: salta
    hasta el primer `git`, `gh`, `cd` o shell, así que ningún valor ni opción (`-s KILL`, `-n 5`)
    lo esconde."""
    env: dict[str, str] = {}
    i = 0
    while i < len(seg) and _ASIGNACION.fullmatch(seg[i]):
        k, v = seg[i].split("=", 1)
        env[k] = v
        i += 1
    if i < len(seg) and seg[i] in FIND_EXEC:  # `-exec git push …` tras partir `find … \;`
        resto, mas, otros = desenvolver(seg[i + 1 :])
        return resto, {**env, **mas}, ["find", *otros]
    if i < len(seg) and os.path.basename(seg[i]) in ENVOLTORIOS:
        vistos = [os.path.basename(seg[i])]
        inicio = i + 1
        if vistos[0] == "find":  # solo lo que va tras `-exec`; el resto son criterios de búsqueda
            execs = [j for j in range(i + 1, len(seg)) if seg[j] in FIND_EXEC]
            if not execs:
                return seg[i:], env, []
            inicio = execs[0] + 1
        for j in range(inicio, len(seg)):
            base = os.path.basename(seg[j])
            if base in OBJETIVOS or base in SHELLS:
                resto, mas, otros = desenvolver(seg[j:])
                return resto, {**env, **mas}, [*vistos, *otros]
            if base in ENVOLTORIOS:
                vistos.append(base)
            if _ASIGNACION.fullmatch(seg[j]):  # `env FOO=1 …`, `timeout 5 env FOO=1 …`
                env[seg[j].split("=", 1)[0]] = seg[j].split("=", 1)[1]
    return seg[i:], env, []


_SEP_CHARS = set(";&|()\n")
_REDIRECCION = re.compile(r"(\d*|&)(>>?|<<?<?|>&|<&|>\|)(.*)", re.S)


def _sin_redirecciones(seg: list[str]) -> list[str]:
    """Quita `>/dev/null`, `2>&1`, `&> f`, `< f`… (con su fichero) para que no cuenten como
    argumentos del comando (`git checkout -q main >/dev/null`)."""
    out: list[str] = []
    saltar = False
    for t in seg:
        if saltar:
            saltar = False
            continue
        m = _REDIRECCION.fullmatch(t)
        if m:
            saltar = not m.group(3)  # `>` y `/dev/null` van en tokens separados
            continue
        out.append(t)
    return out


def _segmentos_pre(tokens: list[str]) -> list[tuple[list[str], list[str], str]]:
    """Segmentos (sin palabras de shell delante) con los separadores que los preceden desde el
    segmento anterior (para saber de qué grupo `( … )` o cadena `&&` vienen) y el que los sigue."""
    out: list[tuple[list[str], list[str], str]] = []
    pre: list[str] = []
    seg: list[str] = []

    def cerrar(post: str) -> None:
        nonlocal seg, pre
        seg = _sin_redirecciones(seg)
        while seg and seg[0] in PALABRAS_SHELL:
            seg = seg[1:]
        if seg:
            out.append((pre, seg, post))
            pre = []
        seg = []

    for t in tokens:
        if t and set(t) <= _SEP_CHARS:  # `&&`, `||`, `;`, `\n`... en cualquier combinación
            cerrar(t)
            pre = [*pre, t]
        else:
            seg.append(t)
    cerrar("")
    return out


def _segmentos(tokens: list[str]) -> list[list[str]]:
    return [seg for _, seg, _ in _segmentos_pre(tokens)]


def _sustituciones(texto: str) -> list[str]:
    """Cuerpos de las sustituciones de comandos que la shell ejecuta: comillas invertidas y `$(…)`,
    también dentro de comillas dobles (no dentro de simples). Sin ellas, un push entre comillas
    invertidas o en un `x="$(…)"` esconde el comando. Lo de dentro se analiza aparte."""
    cuerpos: list[str] = []
    n = len(texto)
    comilla = None
    i = 0
    while i < n:
        c = texto[i]
        if c == "\\" and comilla != "'":
            i += 2
            continue
        if comilla == "'":
            comilla = None if c == "'" else comilla
            i += 1
            continue
        if c == "'" and comilla is None:
            comilla = "'"
        elif c == '"':
            comilla = None if comilla == '"' else '"'
        elif c == "`":
            j = i + 1
            while j < n and texto[j] != "`":
                j += 2 if texto[j] == "\\" else 1
            cuerpos.append(texto[i + 1 : j].replace("\\`", "`"))
            i = j
        elif texto.startswith("$(", i) and not texto.startswith("$((", i):
            hondo, j = 1, i + 2
            while j < n and hondo:
                hondo += (texto[j] == "(") - (texto[j] == ")")
                j += 1
            cuerpos.append(texto[i + 2 : j - 1 if hondo == 0 else j])
            i = j - 1
        i += 1
    return cuerpos


def _preparar(comando: str) -> tuple[str, list[str]]:
    """El comando tal cual y, aparte, lo que ejecuta por debajo (comillas invertidas y `$(…)`),
    para analizarlo igual que el resto.

    El cuerpo de un heredoc NO se quita: se analiza como un
    script, igual que en `main`. Quitarlo dejaba pasar lo que un heredoc escribe en una carpeta
    del `PATH` (`cat > ~/.local/bin/git <<'EOF'` + `chmod +x … && git status`) y una orden «de
    texto» luego ejecuta. A cambio, un `git push origin main` escrito dentro de una nota se
    deniega (límite 6, documentado)."""
    if _LIMPIA[0]:
        comando = _sin_comentarios(comando)
    return comando, _sustituciones(comando)


class GitFallo(Exception):
    """git no arrancó, tardó o dio un error donde hacía falta su respuesta."""


def _git_o_fallo(cwd: str, *args: str, timeout: int = 5) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-C", cwd, *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
            env={**os.environ, "LC_ALL": "C"},  # el aviso «not a git repository», sin traducir
        )
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise GitFallo(f"git {args[0]}: {type(e).__name__}") from e


def _rama(cwd: str, *args: str) -> str | None:
    """Lo que contesta git, o None si no hay dato. Si no llega a contestar, `GitFallo`."""
    if cwd == INCIERTO:
        return None
    r = _git_o_fallo(cwd, *args)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def _ruta(base: str, nueva: str) -> str:
    """`nueva` vista desde `base`. INCIERTO si no se puede saber con certeza: variables, comillas
    invertidas, comodines, `-` (el directorio anterior), o una ruta que no existe (puede crearla
    otra orden del mismo comando)."""
    if not nueva or nueva == "-" or any(c in nueva for c in "$`*?[{\\\0"):
        return INCIERTO
    ruta = os.path.expanduser(nueva)
    if base == INCIERTO and not os.path.isabs(ruta):
        return INCIERTO
    ruta = os.path.normpath(os.path.join(base if base != INCIERTO else "/", ruta))
    return ruta if os.path.isdir(ruta) else INCIERTO


# La «época» cuenta los separadores que no son `&&`: tras `a && b` si `b` corre es que `a` fue bien,
# pero tras `a ; b` o `a || b` no se sabe si un `cd` anterior hizo lo que decía.
_EPOCA = [0]
# Cambios hechos por el propio comando que invalidan lo que el hook lee de la configuración
_CAMBIOS = {"config": False, "alias": False}


def _prepara(
    seg: list[str], cwd: str, previo: dict[str, str] | None = None
) -> tuple[list[str], dict[str, str], list[str], str]:
    """`desenvolver` + el directorio donde corre de verdad (`env -C dir git …` lo cambia) y el
    entorno con lo exportado antes (`previo`)."""
    limpio, entorno, envoltorios = desenvolver(seg)
    entorno = {**(previo or {}), **entorno}
    quitado = seg[: len(seg) - len(limpio)]
    if "env" in {os.path.basename(t) for t in quitado} and any(
        t in ("-C", "--chdir") or t.startswith("--chdir=") for t in quitado
    ):
        cwd = INCIERTO
    return _expande_alias(limpio, entorno, cwd), entorno, envoltorios, cwd


def _alias(opciones: list[str], entorno: dict[str, str], cwd: str, nombre: str) -> str | None:
    """Lo que vale el alias `nombre` de git: puesto en línea (`-c alias.x=…`, `GIT_CONFIG_*`) o en
    la configuración del repo."""
    clave = f"alias.{nombre}"
    for k, op in enumerate(opciones):
        valor = op[2:] if op.startswith("-c") and len(op) > 2 else None
        if op == "-c" and k + 1 < len(opciones):
            valor = opciones[k + 1]
        if valor and valor.split("=", 1)[0].lower() == clave.lower() and "=" in valor:
            return valor.split("=", 1)[1]
    for k in range(10):
        if entorno.get(f"GIT_CONFIG_KEY_{k}", "").lower() == clave.lower():
            return entorno.get(f"GIT_CONFIG_VALUE_{k}")
    return _rama(cwd, "config", "--get", clave)


def _expande_alias(seg: list[str], entorno: dict[str, str], cwd: str) -> list[str]:
    """`git p -f origin main` con `alias.p=push` es `git push -f origin main`. Solo los alias
    normales: uno de shell (`!git push`) es un límite documentado."""
    for _ in range(3):
        if not seg or os.path.basename(seg[0]) != "git":
            return seg
        i, trabajo, _ = _cabeza(seg, cwd, entorno)
        if i >= len(seg) or seg[i] in ALIAS_NO or seg[i] in CONOCIDAS:
            return seg
        valor = _alias(seg[1:i], entorno, trabajo, seg[i])
        if not valor or valor.startswith("!"):
            return seg
        try:
            palabras = shlex.split(valor)
        except ValueError:
            return seg
        seg = seg[:i] + palabras + seg[i + 1 :]
    return seg


def _cabeza(seg: list[str], cwd: str, entorno: dict[str, str]) -> tuple[int, str, bool]:
    """De `git [opciones] <subcomando> …`: posición del subcomando, el directorio donde trabaja
    (`-C`, `--git-dir`, `--work-tree` y `GIT_DIR` lo cambian) y si lleva configuración en línea."""
    i = 1
    trabajo = cwd
    # `GIT_CONFIG_COUNT/KEY_0/VALUE_0` y `GIT_CONFIG_PARAMETERS` son un `-c` por otro camino
    config = any(k.startswith("GIT_CONFIG") for k in entorno)
    if "GIT_DIR" in entorno or "GIT_WORK_TREE" in entorno:
        trabajo = INCIERTO
    while i < len(seg) and seg[i].startswith("-"):
        op = seg[i]
        if op == "-C" and i + 1 < len(seg):
            trabajo = _ruta(trabajo, seg[i + 1])
            i += 2
        elif op in GIT_CON_VALOR:
            config = config or op in ("-c", "--config-env")
            if op in ("--git-dir", "--work-tree"):
                trabajo = INCIERTO
            i += 2
        else:
            # `-cclave=valor` y `--config-env=clave=VAR` llevan el valor pegado
            config = (
                config or (op.startswith("-c") and len(op) > 2) or op.startswith("--config-env")
            )
            if op.startswith(("--git-dir", "--work-tree")):
                trabajo = INCIERTO
            i += 1
    return i, trabajo, config


def _config_push(cwd: str) -> list[str]:
    """Los refspec de `remote.*.push`: mandan en un push sin destino. Se lee la configuración real
    (local, global y del sistema)."""
    if cwd == INCIERTO:
        return []
    lineas = (_rama(cwd, "config", "--get-regexp", r"^remote\..*\.push$") or "").splitlines()
    return [ln.split(None, 1)[1].strip() for ln in lineas if len(ln.split(None, 1)) == 2]


def _escribe_config(args: list[str]) -> bool:
    """¿`git config …` que escribe (clave y valor, `--add`, `--unset`, `--edit`…)?"""
    lectura = {
        "--get",
        "--get-all",
        "--get-regexp",
        "--list",
        "-l",
        "--get-urlmatch",
        "--show-origin",
    }
    if any(a in lectura for a in args):
        return False
    if (
        any(
            a.startswith("--")
            and a.split("=")[0]
            in {
                "--add",
                "--unset",
                "--unset-all",
                "--replace-all",
                "--edit",
                "--rename-section",
                "--remove-section",
            }
            for a in args
        )
        or "-e" in args
    ):
        return True
    return sum(1 for a in args if not a.startswith("-")) >= 2


def _subcomando_git(seg: list[str]) -> str | None:
    """Subcomando de un `git [opciones] <subcomando> …` (ya sin envoltorios), o None."""
    if not seg or os.path.basename(seg[0]) != "git":
        return None
    i = 1
    while i < len(seg) and seg[i].startswith("-"):
        i += 2 if seg[i] in GIT_CON_VALOR else 1
    return seg[i] if i < len(seg) else None


def _analiza_push(args: list[str], cwd: str) -> str | None:
    """`args`: lo que sigue a `git push`. Devuelve el motivo del rechazo o None."""
    fuerza = mirror = borra = False
    pos: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            pos += args[i + 1 :]
            break
        if a.startswith("--"):
            nombre = a.split("=", 1)[0]
            if nombre.startswith("--force") or _abrevia(nombre, "--force"):
                fuerza = True
            elif _abrevia(nombre, "--mirror"):
                mirror = True
            elif _abrevia(nombre, "--delete") or _abrevia(nombre, "--prune"):
                borra = True
            elif nombre in PUSH_CON_VALOR and "=" not in a:
                i += 1
        elif a.startswith("-") and len(a) > 1:
            for letra in a[1:]:
                if letra == "f":
                    fuerza = True
                elif letra == "d":
                    borra = True
                elif letra == "o":  # el resto del token (o el siguiente) es el valor
                    if a.endswith("o"):
                        i += 1
                    break
        else:
            pos.append(a)
        i += 1
    if mirror:
        return tr(
            "`git push --mirror` reescribe y borra ramas remotas",
            "`git push --mirror` rewrites and deletes remote branches",
        )
    if any("$" in a or "`" in a for a in args):
        return (
            tr(
                "el push lleva variables y no se puede saber qué sube",
                "the push uses variables, so it is unknown what it sends",
            )
            + f". {consejo()}"
        )
    refspecs = pos[1:] if pos else []
    if not refspecs:  # `remote.<r>.push` manda cuando la línea de órdenes no dice nada
        if _CAMBIOS["config"]:
            return msg_config()
        refspecs = _config_push(cwd)
    for ref in refspecs:
        # `+rama` fuerza y `:rama` borra la rama remota
        borra = borra or ref.startswith("+") or (ref.startswith(":") and len(ref) > 1)
    if fuerza or borra:
        return tr(
            "forzar o borrar una rama remota reescribe lo subido. Si tu rama se ha quedado atrás, "
            "une la principal en ella; si hay que rehacerla, sube una rama nueva",
            "forcing or deleting a remote branch rewrites what was pushed. If your branch is "
            "behind, merge the main branch into it; to redo it, push a new branch",
        )
    return None


_GH_ESCRIBE = re.compile(
    r"^(-X|--method)=?(PATCH|POST|PUT|DELETE)$|^-X(PATCH|POST|PUT|DELETE)$", re.I
)
_GH_CAMPOS = {"-f", "-F", "--field", "--raw-field", "--input"}
# La ruta o el campo `ref` que apunta a main/master (no `heads/feat/main`)
_GH_REF_MAIN = re.compile(r"(?:^|[/=\s'\"])(?:refs/)?heads/(?:main|master)(?![\w./-])", re.I)
_GH_GRAPHQL_REF = re.compile(
    r"\b(updateRef|deleteRef|createRef|createCommitOnBranch|mergeBranch)\b"
)


_GH_CONTENIDO = re.compile(r"(?:^|/)repos/[^/]+/[^/]+/(contents/|merges(?=$|[?/]))")


def _gh_api_contenido(args: list[str]) -> str | None:
    """`PUT|DELETE …/contents/<fichero>` y `POST …/merges` escriben en el remoto sin pasar por git:
    sin permiso de subir, tampoco."""
    hallado = next((m for a in args if (m := _GH_CONTENIDO.search(unquote(a)))), None)
    if AJUSTES["push"] or not hallado:
        return None
    metodo = ""
    for k, t in enumerate(args):
        if t in ("-X", "--method") and k + 1 < len(args):
            metodo = args[k + 1].upper()
        elif m := re.match(r"(?:-X=?|--method=)(\w+)$", t):
            metodo = m.group(1).upper()
    campos = any(t.split("=")[0] in _GH_CAMPOS or re.match(r"-[fF]\S", t) for t in args)
    if hallado.group(1) == "contents/":
        escribe = metodo in ("PUT", "DELETE")
    else:
        escribe = (metodo or "POST") == "POST" and campos
    if not escribe:
        return None
    return tr(
        "este proyecto no permite subir, tampoco con `gh api` (se cambia en Ajustes)",
        "this project does not allow pushing, not with `gh api` either (change it in Settings)",
    )


def _gh_api_refs(seg: list[str], cwd: str) -> str | None:
    """`gh api` que escribe en las referencias de main/master (`PATCH …/git/refs/heads/main`,
    con `force=true` o sin él, o una mutación `updateRef` de GraphQL): salta el hook de
    `git push`, así que se deniega igual."""
    seg, _, _ = desenvolver(seg)
    if len(seg) < 3 or os.path.basename(seg[0]) != "gh" or "api" not in seg[1:3]:
        return None
    args = seg[1:]
    if motivo := _gh_api_contenido(args):
        return motivo
    texto = unquote(" ".join(args))
    graphql = "graphql" in args and bool(_GH_GRAPHQL_REF.search(texto))
    en_main = bool(re.search(r"git/refs", texto, re.I) and _GH_REF_MAIN.search(texto))
    if not (graphql or en_main):
        return None
    # `-fsha=abc`, `-Ffield` y `--field=x` llevan el valor pegado a la bandera
    escribe = any(
        _GH_ESCRIBE.match(t) or t.split("=")[0] in _GH_CAMPOS or re.match(r"^-[fF]\S", t)
        for t in args
    )
    if not escribe:
        # `-X PATCH` con el método en un token aparte
        escribe = any(
            t in ("-X", "--method") and k + 1 < len(args) and args[k + 1].upper() != "GET"
            for k, t in enumerate(args)
        )
    if graphql or escribe:
        return tr(
            "`gh api` que mueve main/master se salta los hooks: sube con `git push`",
            "`gh api` moving main/master skips the hooks: use `git push`",
        )
    return None


def _alias_oculto(seg: list[str], i: int, entorno: dict[str, str]) -> bool:
    """¿Define el comando un alias que lanza `push` (`-c alias.p=push p -f origin main`, o de shell
    `-c alias.p='!git push …'`)? El subcomando ya no se llama `push` y el resto del hook no lo
    vería."""
    valores = [v for k, v in entorno.items() if k.startswith("GIT_CONFIG")]
    k = 1
    while k < i:
        op = seg[k]
        if op in ("-c", "--config-env") and k + 1 < len(seg):
            valores.append(seg[k + 1])
            k += 1
        elif op.startswith("-c") and len(op) > 2:
            valores.append(op[2:])
        elif op.startswith("--config-env="):
            valores.append(op.split("=", 1)[1])
        k += 1
    junto = " ".join(valores).lower()
    return "alias." in junto and ("push" in junto or "!" in junto)


def _alias_shell(seg: list[str], entorno: dict[str, str], cwd: str) -> tuple[str, str] | None:
    """Si `git <alias> …` es un alias de shell (`alias.pf = !git push -f origin main`), su orden con
    los argumentos que git le añade, y el directorio donde corre. Los que empiezan por `!` no los
    expande `_expande_alias`: sin esto el push de dentro pasaba."""
    sub = _subcomando_git(seg)
    if not sub or sub in ALIAS_NO or sub in CONOCIDAS:
        return None
    i, trabajo, _ = _cabeza(seg, cwd, entorno)
    valor = _alias(seg[1:i], entorno, trabajo, sub)
    if not valor or not valor.startswith("!"):
        return None
    args = " ".join(shlex.quote(a) for a in seg[i + 1 :])
    raiz = _rama(trabajo, "rev-parse", "--show-toplevel") or trabajo  # git los corre en la raíz
    return f"{valor[1:]} {args}".strip(), raiz


def _abrevia(escrita: str, opcion: str) -> bool:
    """git admite una opción larga a medias si no es ambigua (`--mi`, `--de`). Las ambiguas las
    rechaza él, así que denegarlas tampoco quita nada."""
    return len(escrita) >= 3 and opcion.startswith(escrita)


def _git_push(
    seg: list[str],
    cwd: str,
    con_xargs: bool = False,
    previo: dict[str, str] | None = None,
) -> str | None:
    """Si `seg` es un `git push`, lo analiza. `cwd` ya incluye los `cd` anteriores y `previo` las
    variables `GIT_*` exportadas en segmentos anteriores (`export GIT_DIR=… ; git push -f`)."""
    seg, entorno, envoltorios, cwd = _prepara(seg, cwd, previo)
    if not seg or os.path.basename(seg[0]) != "git":
        return None
    i, trabajo, config = _cabeza(seg, cwd, entorno)
    if _alias_oculto(seg, i, entorno):
        return tr(
            "un alias de git en la propia orden esconde un `push`: escríbelo entero",
            "an inline git alias hides a `push`: write it out",
        )
    if i >= len(seg) or seg[i] != "push":
        return None
    if not AJUSTES["push"]:
        return tr(
            "este proyecto no permite subir (se cambia en Ajustes)",
            "this project does not allow pushing (change it in Settings)",
        )
    if con_xargs or "xargs" in envoltorios:
        return (
            tr(
                "`git push` tras `xargs` recibe argumentos que no se pueden comprobar",
                "`git push` after `xargs` gets arguments that cannot be checked",
            )
            + f". {consejo()}"
        )
    if config:
        return tr(
            "`git -c …` antes de `push` puede cambiar a dónde y qué sube: quítalo",
            "`git -c …` before `push` can change where and what it pushes: remove it",
        )
    return _analiza_push(seg[i + 1 :], trabajo)


def _entorno_git(entorno: dict[str, str], seg: list[str]) -> bool:
    """Si `seg` fija o quita variables `GIT_*` para los comandos siguientes (`export GIT_DIR=x`,
    `declare -x`, una asignación suelta, `unset`), lo apunta en `entorno` y devuelve True. Una
    asignación suelta (`GIT_DIR=x ; git push -f`) no se exporta de verdad, pero se trata como si
    sí: es lo prudente."""
    if not seg:
        return False
    cabeza = os.path.basename(seg[0])
    if cabeza in ("export", "declare", "typeset", "readonly", "local"):
        asigna = seg[1:]
    elif cabeza == "unset":
        for nombre in seg[1:]:
            entorno.pop(nombre, None)
        return True
    elif all(_ASIGNACION.fullmatch(t) for t in seg):
        asigna = seg
    else:
        return False
    for t in asigna:
        if _ASIGNACION.fullmatch(t):
            k, v = t.split("=", 1)
            if k.startswith("GIT_"):
                entorno[k] = v
    return True


def _evalua(
    comando: str,
    cwd: str,
    nivel: int,
    con_xargs: bool = False,
    entorno: dict[str, str] | None = None,
    salida: dict[str, Any] | None = None,
) -> str | None:
    """`salida`, si se pasa, recibe el `cwd` y el `entorno` con que acaba el comando: `eval` corre
    en la shell actual y lo que exporta (o el `cd` que hace) sigue valiendo en los segmentos
    siguientes; `sh -c` es un proceso hijo y no lo necesita."""
    if nivel > MAX_PROFUNDIDAD:  # demasiado anidado para seguirlo: si lleva un push, no se prueba
        if not re.search(r"git\b.*\bpush\b", comando):
            return None
        return (
            tr(
                "shells anidados a demasiada profundidad con un `git push`",
                "shells nested too deep with a `git push`",
            )
            + f". {consejo()}"
        )
    entorno = dict(entorno or {})  # lo exportado hasta aquí; lo de cada comando va aparte
    try:
        # sustituciones de comandos (comillas invertidas, `$(…)` entre comillas dobles):
        texto, bajo = _preparar(comando)
        for cuerpo in bajo:
            motivo = _evalua(cuerpo, cwd, nivel + 1, con_xargs, entorno)
            if motivo:
                return motivo
        return _recorre(texto, cwd, nivel, con_xargs, entorno, salida)
    finally:
        if salida is not None:
            salida["entorno"] = entorno


def _recorre(
    comando: str,
    cwd: str,
    nivel: int,
    con_xargs: bool,
    exportado: dict[str, str],
    salida: dict[str, Any] | None,
) -> str | None:
    pila: list[str] = []  # directorios al abrir cada `( … )`: el `cd` de dentro no sale del grupo
    cd_condicional: int | None = None  # época de un `cd` que puede no haberse ejecutado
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
                _EPOCA[0] += 1
            if sin:
                ante = sin
        if cd_condicional is not None and cd_condicional != _EPOCA[0]:
            cwd, cd_condicional = INCIERTO, None
        if _entorno_git(exportado, seg):
            continue
        limpio, entorno, envoltorios, cwd_seg = _prepara(seg, cwd, exportado)
        base = os.path.basename(limpio[0]) if limpio else ""
        if base in ("cd", "pushd", "popd", "chdir"):
            if base == "popd":
                nuevo = INCIERTO
            else:
                rutas = [a for a in limpio[1:] if not (a.startswith("-") and a != "-")]
                nuevo = _ruta(cwd, rutas[0]) if rutas else INCIERTO
            if ante in ("|", "|&", "&") or post in ("|", "|&", "&"):
                nuevo = INCIERTO  # en una tubería o en segundo plano corre en otro shell
            cd_condicional = _EPOCA[0] if ante in ("&&", "||") else None
            cwd = nuevo
            if salida is not None:
                salida["cwd"] = cwd
            continue
        motivo = _git_push(seg, cwd, con_xargs, exportado)
        if motivo:
            return motivo
        motivo = _gh_api_refs(seg, cwd_seg)
        if motivo:
            return motivo
        # lo que heredan los comandos de dentro (`GIT_DIR=x eval …`, `GIT_DIR=x sh -c …`)
        heredado = {**exportado, **{k: v for k, v in entorno.items() if k.startswith("GIT_")}}
        sub = _subcomando_git(limpio)
        if sub:
            i, _, _ = _cabeza(limpio, cwd_seg, entorno)
            if sub == "config" and _escribe_config(limpio[i + 1 :]):
                _CAMBIOS["config"] = True
                _CAMBIOS["alias"] |= any(a.lower().startswith("alias.") for a in limpio[i + 1 :])
            elif sub not in CONOCIDAS:
                if _CAMBIOS["alias"]:
                    return (
                        tr(
                            "la orden crea un alias de git y lo usa: no se puede leer qué hará",
                            "the command creates a git alias and uses it: it cannot be read",
                        )
                        + f". {consejo()}"
                    )
                alias = _alias_shell(limpio, entorno, cwd_seg)
                if alias:  # un alias de shell: se mira lo que hace de verdad
                    cuerpo, raiz = alias
                    motivo = _evalua(cuerpo, raiz, nivel + 1, con_xargs, heredado)
                    if motivo:
                        return motivo
        if limpio and base in ENVOLTORIOS:  # `flock l -c "git push …"`, `watch 'git push …'`
            for tok in limpio[1:]:
                palabra = os.path.basename(tok.split(None, 1)[0]) if tok.split() else ""
                if " " in tok and (palabra in OBJETIVOS or palabra in SHELLS):
                    motivo = _evalua(tok, cwd_seg, nivel + 1, con_xargs, heredado)
                    if motivo:
                        return motivo
        if limpio and limpio[0] == "eval":  # `eval "git push --force origin main"`
            interior = " ".join(limpio[1:])
            dentro: dict[str, Any] = {}
            motivo = _evalua(
                interior,
                cwd_seg,
                nivel + 1,
                con_xargs or "xargs" in envoltorios,
                heredado,
                dentro,
            )
            if motivo:
                return motivo
            # lo que el `eval` exporta, cambia o quita, y su `cd`, siguen valiendo después; el
            # prefijo del `eval` (`GIT_DIR=x eval …`) no, salvo que lo toque dentro
            final = dentro.get("entorno", heredado)
            for k, v in final.items():
                if heredado.get(k) != v:
                    exportado[k] = v
            for k in heredado.keys() - final.keys():
                exportado.pop(k, None)
            if "cwd" in dentro:
                cwd = dentro["cwd"]
                if salida is not None:
                    salida["cwd"] = cwd
        if limpio and base in SHELLS:  # `sh -c '...'`, `bash -lc "..."`
            for k, tok in enumerate(limpio[1:], 1):
                if tok.startswith("-") and not tok.startswith("--") and "c" in tok:
                    if k + 1 < len(limpio):
                        motivo = _evalua(
                            limpio[k + 1],
                            cwd_seg,
                            nivel + 1,
                            con_xargs or "xargs" in envoltorios,
                            heredado,
                        )
                        if motivo:
                            return motivo
                    break
    return None


def evaluar(comando: str, cwd: str) -> str | None:
    """Motivo por el que el comando se deniega, o None si este hook no tiene nada que decir."""

    def una() -> str | None:
        _EPOCA[0] = 0
        _CAMBIOS.update(config=False, alias=False)
        return _evalua(comando, cwd or os.getcwd(), 0)

    # también con las líneas partidas unidas: entre comillas dobles, `\\` llega como `\`
    unido = _PARTIDA.sub("", comando)
    if any(_A_UNA_SHELL.search(t) and _FUERZA.search(t) for t in (comando, unido)):
        return tr(
            "una shell recibe por la entrada un push que fuerza o borra",
            "a shell reads from its input a push that forces or deletes",
        )
    try:
        return dos_lecturas(una)
    except GitFallo as e:
        return tr(
            f"git ha fallado o ha tardado al comprobar esta orden ({e}) y no se puede saber qué "
            "sube. Repítela; si sigue igual, mira `git status` y `git fetch`, o sube a una rama "
            "nueva nombrando el remoto y la rama",
            f"git failed or timed out while checking this command ({e}), so it is unknown what "
            "it sends. Run it again; if it persists, check `git status` and `git fetch`, or push "
            "a new branch naming the remote and the branch",
        )


_A_UNA_SHELL = re.compile(r"\b(?:ba|z|da|k)?sh\s+<<<|\|\s*(?:ba|z|da|k)?sh\s*(?:$|[;&\n])")
_PARTIDA = re.compile(r"\\{1,2}\r?\n")
_FUERZA = re.compile(
    r"git\b.*\bpush\b.*[\s'\"](?:--(?:force|mirror|delete|prune)|-[a-zA-Z]*[fd]\b|[+:]\w)"
)


def motivo_completo(motivo: str) -> str:
    cabeza = tr("Lo para la guarda de git de Scroll Builder: ", "Stopped by the git guard: ")
    cierre = tr(
        "Si de verdad hace falta, pídeselo a la persona; no reescribas la orden para saltarlo.",
        "If it is really needed, ask the person; do not rewrite the command to get around it.",
    )
    return f"{cabeza}{motivo.rstrip('.')}. " + ("" if consejo() in motivo else cierre)


def denegar(motivo: str) -> None:
    salida = {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": motivo.strip(),
    }
    print(json.dumps({"hookSpecificOutput": salida}, ensure_ascii=False))


def entrada() -> tuple[str, str] | None:
    """(orden, carpeta) de la llamada a Bash que llega por stdin; None si no es una."""
    datos = json.loads(sys.stdin.read() or "{}")
    if not isinstance(datos, dict) or datos.get("tool_name") not in ("Bash", "Monitor"):
        return None
    comando = str((datos.get("tool_input") or {}).get("command") or "")
    return comando, str(datos.get("cwd") or Path.cwd())


def main(args: list[str] | None = None) -> None:
    args = sys.argv[1:] if args is None else args
    AJUSTES.update(
        lang="en" if "en" in args else "es",
        push="--no-push" not in args,
    )
    # Sin `try`: si algo falla, sale con error y decide la envoltura (`bandeja.guardas.comando`)
    leido = entrada()
    motivo = evaluar(*leido) if leido else None
    if motivo:
        denegar(motivo_completo(motivo))


if __name__ == "__main__":
    main()
