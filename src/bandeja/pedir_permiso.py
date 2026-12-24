"""Peticiones de permiso de una sesión al usuario, como tarjeta de la bandeja.

Una acción que las reglas `allow` no cubren no la puede aprobar nadie en `claude -p`: la sesión se
rinde o la rodea. `mcp__bandeja__pedir_permiso` (servidor `mcp_bandeja.py`) deja que la sesión pida
UNA regla estrecha; sale como una pregunta con botones (la misma ruta que `preguntar`: `hilo.py` la
guarda en el paso, la sesión la señala en `preguntaPendiente` y la Bandeja y el mazo la pintan sin
cambios) y, si el usuario la concede, la regla entra en el `allow` de los runs siguientes.

- «Sí, esta vez»: vale para esta conversación (`sessions/<id>.permisosConcedidos`, alcance
  `sesion`). El `claude` en marcha no cambia sus reglas: por eso el mensaje con la respuesta
  arranca un run nuevo, que lee las reglas de nuevo.
- «Sí, siempre»: además queda en `config/permisos` (`siempre`) para todas las conversaciones, hasta
  que el usuario la quita (`permisos_web.py`).
- «No», «Otra…» o cualquier otra cosa: no se concede nada.

Lo que NO se puede conceder, ni pidiéndolo ni desde el store (se comprueba al pedir, al conceder y
al lanzar cada run): reglas sin acotar (`Bash`, `Bash(*)`, `Edit(//**)`…), cualquier regla que una
`deny` de la configuración cubra, shells y ejecutores universales, rutas del sistema o del home
entero y los ficheros de arranque, de claves y de configuración de Claude Code. Y en Claude Code
una `deny` gana siempre a una `allow`: esto es una segunda red, no la primera.
"""

from __future__ import annotations

import copy
import fnmatch
import posixpath
import re
import unicodedata
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja.preguntas import URGENCIA
from bandeja.store import Store, VersionConflict

SERVIDOR = "bandeja"
HERRAMIENTA = "pedir_permiso"
NOMBRE_COMPLETO = f"mcp__{SERVIDOR}__{HERRAMIENTA}"

COLECCION = "config"  # `config/permisos`: las reglas «siempre» (como `config/git`)
DOC_ID = "permisos"
CAMPO_SESION = "permisosConcedidos"  # en el documento de la sesión
SIEMPRE_MAX = 200
SESION_MAX = 50

HEADER = "Permiso"
TIPO_POR_QUE = (
    "permiso"  # el sello de la tarjeta; `preguntas.js` pinta el texto tal cual si no lo conoce
)
ESTA_VEZ = "Sí, esta vez"
SIEMPRE = "Sí, siempre"
NO = "No"

# Claude Code aplica las reglas `Edit(...)` a todas las herramientas que editan ficheros: `Write`
# se normaliza a `Edit` (una regla `Write(...)` no casa, como dice `permisos.reglas_nucleo`).
HERRAMIENTAS_PERMITIDAS = ("Bash", "Edit", "Write", "Read", "WebFetch")
_EQUIVALENTE = {"Write": "Edit"}
ACCION_MAX = 140
POR_QUE_MAX = 200
SI_NO_MAX = 140
REGLA_MAX = 300

# Programas que ejecutan lo que se les diga: una regla con ellos equivale a no tener reglas.
_UNIVERSALES = frozenset(
    {"sh", "bash", "zsh", "dash", "fish", "ksh", "csh", "tcsh", "sudo", "su", "doas", "eval"}
    | {"ssh", "xargs", "claude"}  # `claude` lanza otra sesión con otros permisos: nunca
)
# Envoltorios que ejecutan lo que va detrás con otro nombre: la regla casaría con el envoltorio y
# no con el comando, así que se rechazan sin más (se pide el comando a secas).
_ENVOLTORIOS = frozenset(
    {"env", "nice", "nohup", "command", "builtin", "exec", "time", "timeout", "stdbuf", "ionice"}
    | {"busybox", "setsid", "chrt", "taskset", "unbuffer", "watch", "flock", "script", "strace"}
)
# Lanzadores que ejecutan lo que va detrás de su subcomando (`uv run bash`, `npm exec -- sh`): la
# regla se juzga por el comando de detrás, no por el lanzador. `programa → subcomandos`; el vacío
# (`uvx`, `npx`) lanza directamente.
_LANZADORES: dict[str, frozenset[str]] = {
    "uv": frozenset({"run", "tool"}),
    "uvx": frozenset(),
    "npx": frozenset(),
    "pnpx": frozenset(),
    "bunx": frozenset(),
    "npm": frozenset({"exec", "x"}),
    "pnpm": frozenset({"exec", "dlx"}),
    "yarn": frozenset({"exec", "dlx"}),
    "bun": frozenset({"x"}),
    "poetry": frozenset({"run"}),
    "pipx": frozenset({"run"}),
    "pdm": frozenset({"run"}),
    "hatch": frozenset({"run"}),
    "rye": frozenset({"run"}),
    "bundle": frozenset({"exec"}),
    "conda": frozenset({"run"}),
    "mise": frozenset({"exec", "x"}),
    "direnv": frozenset({"exec"}),
}
# Lanzadores de Node: `npm exec --call=sh` (o `-c`, `--cal`) ejecuta el texto como orden de shell.
_FAMILIA_NPM = frozenset({"npm", "npx", "pnpm", "pnpx", "yarn", "bun", "bunx"})
_SHELL_EN_LINEA = re.compile(r"^(-c|--cal(l)?(=.*)?|--shell-mode)$")
# `pnpm bash` y `yarn bash` ejecutan el programa si no hay un script con ese nombre: sin subcomando,
# la regla se juzga igual que tras `exec`.
_SIN_SUBCOMANDO = frozenset({"pnpm", "yarn"})
# npm (y pnpm y yarn) aceptan el subcomando abreviado: `npm exe sh` es `npm exec sh`.
_ABREVIABLES = frozenset({"npm", "pnpm", "yarn"})
# `git -c clave=valor` (un `alias.x=!sh`, `core.pager`, `core.sshCommand`…) ejecuta lo que diga la
# clave, y `--exec-path` cambia dónde busca los `git-*`: antes del subcomando no se conceden.
_GIT_OPCIONES_PELIGROSAS = re.compile(r"^(-c.*|--config-env(=.*)?|--exec-path(=.*)?)$")
_GIT_OPCIONES_CON_VALOR = frozenset(
    {"-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "-c", "--config-env"}
)
# `find` ejecuta lo que le sigue tras `-exec`, `-ok`…
_FIND_EJECUTA = frozenset({"-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls"})
# Intérpretes: con código en línea (`-c`, `-e`, `--eval`) o con un comodín al final ejecutan lo que
# se les diga. `uv run python …` se mira palabra a palabra.
_INTERPRETE = re.compile(
    r"^(python[0-9.]*|pypy[0-9.]*|node(js)?|perl|ruby|php|deno|bun|lua|awk|gawk|npx|uvx|pnpx|bunx)$"
)
_CODIGO_EN_LINEA = re.compile(r"^(eval|--eval|--exec|--print|-[A-Za-z]*[ceEprR][A-Za-z]*)$")
_VAR_PREFIJO = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Órdenes que escriben, borran o cambian ficheros. El `*` de una regla Bash de Claude Code casa
# cualquier texto, ESPACIOS incluidos (documentado y comprobado con una sesión real):
# `Bash(rm /tmp/x/viejo-*)` casa `rm /tmp/x/viejo-a /home/yo/notas` y `rm /tmp/x/*` casa además
# `rm /tmp/x/../../etc/hosts`. Un sufijo fijo (`viejo-*.log`) tampoco ayuda: el texto
# casado puede ser `a.log /home/yo/b.log`. Por eso en estas órdenes no se concede ningún `*`: se
# piden los ficheros uno a uno. Con `sed`, cualquier `*` (abajo); `find` solo con `-delete`.
# La lista se amplía (no se invierte: una lista de «órdenes sin escritura» dejaría fuera
# `uv run pytest *`, `gh run rerun *`, `git add *`…, que son las reglas que sí se piden) con las
# que escriben sin parecerlo (`split`, `trash`, `wget`) y los casos por opción o subcomando.
_ESCRIBEN = frozenset(
    {"rm", "rmdir", "unlink", "shred", "mv", "cp", "ln", "install", "chmod", "chown", "chgrp"}
    | {"touch", "truncate", "mkdir", "tee", "rsync", "sed", "tar", "unzip", "zip", "gzip", "gunzip"}
    | {"bzip2", "bunzip2", "xz", "unxz", "7z", "7za", "patch", "dd", "scp", "rename", "mkfifo"}
    | {"mknod", "chattr", "setfacl", "cpio"}
    | {"split", "csplit", "sponge", "trash", "trash-put", "trash-empty", "trash-restore", "rmtrash"}
    | {"wget"}  # guarda en el directorio actual aunque no se le pida `-O`
)
# `sort -o f` (y `shuf -o f`) escribe en `f`, aunque sea el mismo fichero que lee.
_SALIDA_A_FICHERO = re.compile(r"^(--output(=.*)?|-[A-Za-z0-9]*o.*)$")
# `curl` solo escribe con estas opciones, pero un `*` en la regla deja colar cualquiera de ellas
# (`curl https://x/*` casa `curl https://x/ -o ~/.bashrc`): con `*` cuenta como escritor.
_CURL_ESCRIBE = re.compile(
    r"^(--(output(-dir)?|remote-name(-all)?|remote-header-name|dump-header|cookie-jar|create-dirs"
    r"|trace(-ascii)?|stderr|config)(=.*)?|-[A-Za-z]*[oOJDcK].*)$"
)
# Subcomandos de git que borran, sobrescriben o mueven ficheros del árbol de trabajo (también con
# cambios sin commit): `git rm docs/viejo-*` casa `git rm docs/viejo-a -rf .`. `add`, `commit`,
# `push` o `status` no están: no destruyen trabajo sin commit.
_GIT_ESCRIBE = frozenset(
    {"rm", "clean", "checkout", "restore", "mv", "reset", "switch", "stash", "apply", "am"}
    | {"rebase", "merge", "pull", "cherry-pick", "revert", "worktree", "branch", "tag", "gc"}
    | {
        "filter-branch",
        "prune",
        "reflog",
        "update-ref",
        "symbolic-ref",
        "submodule",
        "sparse-checkout",
    }
    # Escriben donde se les diga (`git log *` casa `git log --output=f`; Claude
    # Code ya deja pasar `git log/diff/show` de lectura sin regla) o cambian la config del repo.
    | {"log", "diff", "show", "format-patch", "archive", "bundle", "grep", "config", "remote"}
    | {"init", "clone"}
)
# Subcomandos de `gio` que escriben o borran (`gio trash`, `gio move`…).
_GIO_ESCRIBE = frozenset(
    {"trash", "move", "copy", "remove", "save", "rename", "mkdir", "set", "mount", "create"}
)


def _indice_subcomando(resto: list[str]) -> int | None:
    """Posición del subcomando de `git` en `resto`, saltando sus opciones globales (`-C dir`)."""
    i = 0
    while i < len(resto) and resto[i].startswith("-"):
        i += 2 if resto[i] in _GIT_OPCIONES_CON_VALOR else 1
    return i if i < len(resto) else None


def _subcomando_incierto(resto: list[str], i: int | None) -> bool:
    """Si, con `*` en la regla, no se sabe qué subcomando se está pidiendo: falta, o hay un `*`
    en él o antes de él (`git -C /tmp/x/y *`, `git checkout*`, `git -C /tmp/x/* status`). El `*`
    casa espacios y el subcomando real sería otro (`git -C … rm -rf .`)."""
    if i is None:
        return any("*" in w for w in resto)
    return any("*" in w for w in resto[: i + 1])


def _escribe(palabras: list[str]) -> str | None:
    """El nombre de la orden que escribe, borra o cambia ficheros en `palabras` (`rm`, `tar`,
    `find -delete`, `git rm`…), o None. También detrás de un lanzador (`uv run rm …`, `npx rm …`):
    cualquier palabra posterior que sea un escritor cuenta."""
    if not palabras:
        return None
    exe = palabras[0].rsplit("/", 1)[-1]
    resto = palabras[1:]
    if exe == "sed":
        # Con `*` cuenta como escritor, lleve `-i` o no: `sed -n 1p /tmp/x/*` casa un `-i`
        # posterior, y `-i.bak`, `-Ei.bak` o la orden `w` también escriben.
        return exe if any("*" in w for w in resto) else None
    if exe == "find":
        return "find -delete" if "-delete" in resto else None
    if exe in ("sort", "shuf"):
        # Con `*` cuenta como escritor, igual que `curl`: `sort /tmp/x/*` casa
        # `sort /tmp/x/a -o ~/.bashrc` (y `--compress-program=…` ejecuta un programa).
        if any(_SALIDA_A_FICHERO.match(w) for w in resto) or any("*" in w for w in resto):
            return f"{exe} -o"
        return None
    if exe == "curl":
        if any(_CURL_ESCRIBE.match(w) for w in resto) or any("*" in w for w in resto):
            return "curl"
        return None
    if exe == "git":
        i = _indice_subcomando(resto)
        if _subcomando_incierto(resto, i):
            return "git (subcomando sin fijar)"
        return f"git {resto[i]}" if i is not None and resto[i] in _GIT_ESCRIBE else None
    if exe == "gio":
        if _subcomando_incierto(resto, 0 if resto else None):
            return "gio (subcomando sin fijar)"
        return f"gio {resto[0]}" if resto and resto[0] in _GIO_ESCRIBE else None
    if exe in _ESCRIBEN:
        return exe
    if exe in _LANZADORES:
        for i in range(1, len(palabras)):
            if (interno := _escribe(palabras[i:])) is not None:
                return interno
    return None


# Un compuesto se evalúa por partes y el shell expande `?`, `[` y `{` (un nombre que el texto de
# las deny no ve): no se piden.
_PROHIBIDO_BASH = re.compile(r"[;|&`$<>\n\r\\?\[{]")
_REGLA = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)\((.*)\)$", re.S)
_DOMINIO = re.compile(r"^domain:[a-z0-9][a-z0-9.-]*\.[a-z]{2,}$")
# Carpetas del sistema y ficheros del home que ninguna sesión pide editar o leer en bloque.
_SISTEMA = ("etc", "usr", "bin", "sbin", "lib", "lib32", "lib64", "boot", "dev", "proc", "sys")
_HOME_PROTEGIDO = (
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    ".bashrc",
    ".bash_profile",
    ".bash_login",
    ".profile",
    ".zshrc",
    ".zprofile",
    ".claude",
    ".gitconfig",
    ".netrc",
    ".git-credentials",
    ".config/git",  # `core.fsmonitor` o `core.hooksPath` ejecutan comandos
    ".config/gh",
    ".config/systemd",
    ".config/autostart",
    ".local/bin",  # está en el PATH
    ".local/share/systemd",
)
# Tramos de una ruta que nunca se conceden vengan de donde vengan: la configuración de Claude Code
# (y su `CLAUDE.md`), los hooks y la config de git de un repo, y la copia desplegada.
_TRAMOS_PROTEGIDOS = (".claude", "CLAUDE.md", ".git", "_deploy")
# El plugin de los runs (`~/.local/state/<app>/plugin` y `plugin-<proyecto>`) son enlaces a la
# copia desplegada (`_deploy/…`): escribir por ellos la deja con cambios y el despliegue se para
# Ninguna regla pedida puede tocarlo; `permisos.py` lo deniega además por su ruta exacta.
_PLUGIN_GENERADO = re.compile(r"/\.local/state/[^/]+/plugin(-[^/]*)?(/|$)")
# Niveles mínimos de una regla de ruta: fuera del home, tres; dentro, tres por debajo del home
# (`~/Documentos/proyectos/<algo>`): ni todos los repos a la vez ni una carpeta de proyectos entera.
_NIVELES_FUERA, _NIVELES_EN_HOME = 3, 3

RESPUESTA_AL_MODELO = (
    "Permiso pedido al usuario en la bandeja. Termina tu turno ahora, sin más herramientas: si lo "
    "concede, se te reanuda con el permiso ya activo; si no, se te dirá para que busques otra vía. "
    "Si eres un subagente, el usuario no lo ve: pon la petición en tu informe a quien te lanzó."
)

DESCRIPCION = (
    "Pide al usuario, con botones en la bandeja, el permiso para una acción que las reglas de "
    "permisos te bloquean. Solo si no hay una vía razonable sin ella y solo UNA vez por acción "
    "(nunca para algo que ya has rodeado, ni para levantar una denegación explícita: esas se "
    "rechazan). `regla` es la regla de permiso de Claude Code más estrecha posible: `Bash(<comando "
    "exacto o con prefijo>)`, `Edit(//ruta/absoluta/**)` (también vale para escribir), "
    "`Read(//ruta/absoluta/**)` o `WebFetch(domain:ejemplo.com)`; nada de `Bash`, `Bash(*)` ni "
    "`Edit(//**)`, ni shells, `sudo` o `xargs`; en órdenes que escriben o borran (`rm`, `mv`, "
    "`cp`, `tar`…) sin `*`: una regla por fichero. `accion` es, en lenguaje llano y sin jerga, qué "
    f"quieres hacer (máximo {ACCION_MAX} caracteres); `por_que` por qué lo necesitas (máximo "
    f"{POR_QUE_MAX}); `si_no` qué pasa si dice que no (un hecho; máximo {SI_NO_MAX}). Después de "
    "llamarla, termina el turno, salvo que te devuelva un error: entonces haz lo que diga."
)


def ya_permitida(ancha: str) -> str:
    """Lo que se le dice a la sesión que pide algo que `ancha` ya permite. Casi siempre se bloqueó
    por ir en un comando compuesto, que el modo auto juzga entero."""
    return (
        f"No hace falta pedirlo: ya lo permite la regla `{ancha}`. Si se bloqueó, lo más probable "
        "es que fuera en la misma llamada que otras órdenes, que se juzgan juntas. Lanza esa orden "
        "sola, escrita como en la regla, y lo demás en llamadas aparte; para cambiar un fichero, "
        "usa Edit o Write en vez de Bash. Si ya iba sola, o el motivo del bloqueo era esa orden y "
        "no las que la acompañaban, no la repitas: vuelve a pedir el permiso con la misma "
        "regla y le llegará al usuario."
    )


ESQUEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "herramienta": {
            "type": "string",
            "enum": list(HERRAMIENTAS_PERMITIDAS),
            "description": "La herramienta de Claude Code que necesita el permiso.",
        },
        "regla": {
            "type": "string",
            "maxLength": REGLA_MAX,
            "description": (
                "La regla `allow` que pides, p. ej. `Bash(rm /tmp/mi-carpeta/viejo-1.log)` o "
                "`Edit(//ruta/absoluta/de/mi/carpeta/**)`."
            ),
        },
        "accion": {
            "type": "string",
            "maxLength": ACCION_MAX,
            "description": "Qué quieres hacer, en lenguaje llano.",
        },
        "por_que": {
            "type": "string",
            "maxLength": POR_QUE_MAX,
            "description": "Por qué lo necesitas.",
        },
        "si_no": {
            "type": "string",
            "maxLength": SI_NO_MAX,
            "description": "Qué pasa si no lo concede: un hecho, no una amenaza.",
        },
    },
    "required": ["herramienta", "regla", "accion", "por_que", "si_no"],
}


class PermisoInvalido(ValueError):
    """La entrada de `pedir_permiso` no vale; el mensaje dice qué corregir."""


# --- la regla -----------------------------------------------------------------------------------


def _sin_control(valor: str, donde: str) -> str:
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in valor):
        raise PermisoInvalido(f"{donde} no puede llevar saltos de línea ni caracteres de control")
    return valor


def _texto(valor: Any, donde: str, maximo: int) -> str:
    if not isinstance(valor, str):
        raise PermisoInvalido(f"{donde} debe ser un texto")
    limpio = valor.strip()
    if not limpio:
        raise PermisoInvalido(f"{donde} no puede estar vacío")
    if len(limpio) > maximo:
        raise PermisoInvalido(f"{donde} supera {maximo} caracteres ({len(limpio)})")
    return _sin_control(limpio, donde)


def partir_regla(regla: str) -> tuple[str, str | None]:
    """`(herramienta, especificador)`; el especificador es None si la regla es la herramienta a
    secas (`Bash`) y la herramienta, el nombre tal cual (`Write` no se normaliza aquí)."""
    m = _REGLA.match(regla.strip())
    if m:
        return m.group(1), m.group(2)
    nombre = regla.strip()
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", nombre):
        return nombre, None
    raise PermisoInvalido("la regla debe ser `Herramienta` o `Herramienta(especificador)`")


def _ruta_absoluta(spec: str) -> str | None:
    """`//abs/x` y `~/x` como ruta absoluta; None si es relativa (de un `deny` tipo `**/x`)."""
    if spec.startswith("//"):
        return spec[1:]
    if spec == "~" or spec.startswith("~/"):
        return str(Path.home()) + spec[1:]
    return None


def _base(ruta: str) -> str:
    """La carpeta (o fichero) fijo de una ruta con comodines: lo que hay antes del primero."""
    corte = min((i for i in (ruta.find("*"), ruta.find("?")) if i >= 0), default=len(ruta))
    previa = ruta[:corte]
    return previa if corte == len(ruta) else previa.rsplit("/", 1)[0]


def _ruta_canonica(spec: str) -> str:
    """La ruta absoluta de `spec` o `PermisoInvalido` si no está escrita en su forma canónica:
    sin `//` de más (el primer `//` es solo la marca de «absoluta»), `/./` ni `..`. Una ruta
    retocada así (`//home/u//.claude`, `////home/u/.claude`) se saltaría las rutas protegidas y las
    `deny`, que se comparan como texto."""
    ruta = _ruta_absoluta(spec)
    if ruta is None:
        raise PermisoInvalido("la ruta debe ser absoluta (`//ruta/...` o `~/...`)")
    if "//" in ruta:
        raise PermisoInvalido("la ruta no puede llevar `//` de más")
    tramos = ruta.split("/")
    if "." in tramos or ".." in tramos:
        raise PermisoInvalido("la ruta no puede llevar `.` ni `..`")
    if posixpath.normpath(ruta) != ruta.rstrip("/"):
        raise PermisoInvalido("la ruta no está en su forma canónica")
    return ruta


def _alternativas(tramo: str) -> list[str]:
    """Un tramo con `{a,b}` como los tramos que expande (una sola llave; Claude Code admite
    llaves en sus globs)."""
    m = re.search(r"\{([^{}]*)\}", tramo)
    if not m:
        return [tramo]
    return [
        alt
        for opcion in m.group(1).split(",")
        for alt in _alternativas(tramo[: m.start()] + opcion + tramo[m.end() :])
    ]


def _tramo_protegido(tramo: str) -> str | None:
    """El nombre protegido (`.claude`, `CLAUDE.md`, `.git`, `_deploy`) que el tramo de una ruta
    nombra o PODRÍA nombrar con comodines (`.cl*`, `.c?aude`, `.[c]laude`, `{.claude,x}`), o None.
    Un tramo que es solo comodines (`*`, `**`: el final de siempre de una regla recursiva) no se
    cuenta: lo que tenga debajo lo cubren las `deny`."""
    for alt in _alternativas(tramo):
        if not alt.strip("*"):
            continue
        for nombre in _TRAMOS_PROTEGIDOS:
            if alt.startswith("*") and "." in nombre.lstrip(".") and not nombre.startswith("."):
                continue  # `*.md` es una extensión, no el nombre `CLAUDE.md` (lo cubren las `deny`)
            if alt == nombre or fnmatch.fnmatchcase(nombre, alt):
                return nombre
    return None


def _ruta_acotada(spec: str, herramienta: str) -> None:
    ruta = _ruta_canonica(spec)
    base = _base(ruta).rstrip("/")
    partes = [p for p in base.split("/") if p]
    casa = Path.home()
    en_casa = base == str(casa) or base.startswith(f"{casa}/")
    debajo = len(partes) - len(casa.parts) + 1 if en_casa else len(partes)
    minimo = _NIVELES_EN_HOME if en_casa else _NIVELES_FUERA
    if debajo < minimo or (partes and partes[0] in _SISTEMA) or Path(base) in casa.parents:
        raise PermisoInvalido(
            "la regla es demasiado amplia: acótala a la carpeta o el fichero concreto que "
            "necesitas (al menos tres niveles, y dentro de tu carpeta personal tres por debajo "
            "de ella; ni sistema, ni el home, ni una carpeta de proyectos entera)"
        )
    for tramo in ruta.split("/"):
        if (nombre := _tramo_protegido(tramo)) is not None:
            raise PermisoInvalido(f"la regla toca `{nombre}`, que no se concede nunca")
    if _PLUGIN_GENERADO.search(f"{base}/"):
        raise PermisoInvalido("la regla toca el plugin de las sesiones, que no se concede nunca")
    recursiva = "*" in ruta or "?" in ruta
    for p in _HOME_PROTEGIDO:
        protegido = f"{casa}/{p}"
        dentro = base == protegido or base.startswith(protegido + "/")
        if dentro or (recursiva and protegido.startswith(base + "/")):
            raise PermisoInvalido(f"la regla toca ~/{p}, que no se concede nunca")


def _tramos_de_orden(palabra: str) -> list[str]:
    return [t.strip("'\"") for t in palabra.split("/")]


def _estrella_alcanza(cand: str, casa: str) -> str | None:
    """Lo protegido (sistema o home) que una ruta absoluta con `*` podría nombrar, o None. El `*`
    de Claude Code casa cualquier texto, `/` incluido (`/h*/id_rsa` casa `/home/u/.ssh/id_rsa`, y
    `/e*passwd` casa `/etc/passwd`): no se compara tramo a tramo. El `*` puede absorber el resto de
    la ruta, así que basta con que lo fijo de antes del primer `*` no se aparte de lo protegido."""
    fijo = cand.split("*", 1)[0]
    objetivos = [(f"/{s}", f"/{s}") for s in _SISTEMA]
    objetivos += [(f"{casa}/{p}", f"~/{p}") for p in _HOME_PROTEGIDO]
    if fijo.startswith("~"):  # `~*`: el texto de la orden lleva la `~` sin expandir
        objetivos = [(f"~/{p}", f"~/{p}") for p in _HOME_PROTEGIDO]
    for ruta, nombre in objetivos:
        if (ruta + "/").startswith(fijo) or fijo.startswith(ruta + "/"):
            return nombre
    return None


def _ruta_protegida_en_orden(palabra: str) -> str | None:
    """Lo protegido que una palabra de una orden Bash nombra como ruta (`~/.ssh/id_rsa`,
    `.claude/settings.json`, `/etc/passwd`, `proyecto/.git/hooks/x`, `.cl*/x`), o None. También
    mira el valor de `--opcion=ruta`. Una orden que sube con `..` no se puede juzgar: se rechaza."""
    candidatas = [palabra]
    if palabra.startswith("-") and "=" in palabra:
        candidatas = [palabra.split("=", 1)[1]]
    elif palabra.startswith("-"):
        return None
    casa = str(Path.home())
    for cand in candidatas:
        cand = cand.strip("'\"")
        if (
            "/" not in cand
            and not (cand.startswith("~") and "*" in cand)
            and _tramo_protegido(cand) is None
            and cand not in _HOME_PROTEGIDO
        ):
            continue  # una palabra suelta que no es nada protegido (`status`, `-m`, `fichero.py`)
        if cand == "~" or cand.startswith("~/"):
            cand = casa + cand[1:]
        elif cand.startswith("~") and "*" in cand.split("/", 1)[0]:
            # `~*/id_rsa` o `~*`: el `*` casa el texto `~/.ssh/id_rsa` (el shell solo expande `~`
            # con una barra detrás, pero la regla se compara como texto), o `~root/…` (otro home).
            if cand.split("*", 1)[0] == "~" and (alcanzada := _estrella_alcanza(cand, casa)):
                return alcanzada
            return "~usuario"
        tramos = _tramos_de_orden(cand)
        if ".." in tramos:
            raise PermisoInvalido(
                "una orden Bash no puede llevar `..` en una ruta: escríbela absoluta y sin subir"
            )
        for t in tramos:
            if (nombre := _tramo_protegido(t)) is not None:
                return nombre
        absoluta = cand.startswith("/")
        if absoluta and "*" in cand and (alcanzada := _estrella_alcanza(cand, casa)):
            return alcanzada
        if absoluta and len(tramos) > 1:
            for sistema in _SISTEMA:
                if tramos[1] == sistema:
                    return "/" + sistema
        limpios = [t for t in tramos if t not in ("", ".")]
        for protegido in _HOME_PROTEGIDO:
            partes = protegido.split("/")
            if absoluta:
                dentro = cand == f"{casa}/{protegido}" or cand.startswith(f"{casa}/{protegido}/")
                if dentro:
                    return f"~/{protegido}"
            elif any(
                all(fnmatch.fnmatchcase(parte, limpios[i + j]) for j, parte in enumerate(partes))
                for i in range(len(limpios) - len(partes) + 1)
            ):
                return protegido
    return None


def _es_subcomando(exe: str, palabra: str, subcomandos: frozenset[str]) -> bool:
    """Si `palabra` es uno de los `subcomandos` de `exe`, también abreviado donde se admite (`npm
    exe` es `npm exec`; con dos letras como mínimo: `x` ya es un alias)."""
    if palabra in subcomandos:
        return True
    return (
        exe in _ABREVIABLES
        and len(palabra) >= 2
        and any(s.startswith(palabra) for s in subcomandos)
    )


def _ejecutor_anidado(palabras: list[str]) -> str | None:
    """Por qué la orden (`palabras`) lanza, por dentro, algo que no se concede, o None. Mira dentro
    de los lanzadores (`uv run bash`, `npm exec -- sh`, `uvx`…), de `git -c` y de `find -exec`.
    Recursivo: `uv run npx sh` también cae. Conservador: cualquier palabra de detrás del
    lanzador que sea un shell o un envoltorio la rechaza."""
    if not palabras:
        return None
    exe = palabras[0].rsplit("/", 1)[-1]
    resto = palabras[1:]
    if exe == "git":
        i = 0
        while i < len(resto) and resto[i].startswith("-"):
            if _GIT_OPCIONES_PELIGROSAS.match(resto[i]):
                return "`git -c` y `--exec-path` ejecutan lo que digan: pide el subcomando a secas"
            i += 2 if resto[i] in _GIT_OPCIONES_CON_VALOR else 1
        return None
    if exe == "find":
        if any(w in _FIND_EJECUTA for w in resto):
            return "`find` con `-exec` ejecuta cualquier cosa: no se concede"
        return None
    if exe not in _LANZADORES:
        return None
    subcomandos = _LANZADORES[exe]
    if subcomandos:  # solo es un lanzador con su subcomando (`uv sync` o `npm install` no lo son)
        # El subcomando es la primera palabra que lo es, aunque haya antes una opción con valor
        # (`uv --directory /x run bash`, `npm --prefix /x exec sh`): no se sabe cuáles lo llevan.
        idx = next((i for i, w in enumerate(resto) if _es_subcomando(exe, w, subcomandos)), None)
        if idx is None:
            if exe not in _SIN_SUBCOMANDO:
                return None
        else:
            # `npm --call=x exec` ejecuta `x` igual que `npm exec --call=x`: se mira lo de antes
            # del subcomando también.
            if exe in _FAMILIA_NPM and any(_SHELL_EN_LINEA.match(w) for w in resto[:idx]):
                return (
                    f"`{exe}` con `-c` o `--call` ejecuta el texto como una orden de shell: "
                    "no se concede"
                )
            sub = resto[idx]
            resto = resto[idx + 1 :]
            if sub == "tool":  # `uv tool run …`
                idx = next((i for i, w in enumerate(resto) if w == "run"), None)
                if idx is None:
                    return None
                resto = resto[idx + 1 :]
    if exe in _FAMILIA_NPM and any(_SHELL_EN_LINEA.match(w) for w in resto):
        return (
            f"`{exe}` con `-c` o `--call` ejecuta el texto como una orden de shell: no se concede"
        )
    for w in resto:
        nombre = w.rsplit("/", 1)[-1]
        if nombre in _UNIVERSALES or nombre in _ENVOLTORIOS:
            return f"`{exe}` lanzaría `{nombre}`, que ejecuta cualquier cosa: no se concede"
    # `uv run git -c x=y …`: el filtro de abajo quita las opciones y `git` ya no vería su `-c`.
    for k, w in enumerate(resto):
        if w.rsplit("/", 1)[-1] == "git" and (interno := _ejecutor_anidado(resto[k:])) is not None:
            return interno
    lanzado = [w for w in resto if not w.startswith("-")]
    return _ejecutor_anidado(lanzado)


def _bash_acotado(spec: str) -> str:
    """Valida una regla Bash y devuelve su especificador canónico (`git push:*` → `git push *`)."""
    if spec.endswith(":*"):  # la forma antigua de «y lo que siga»
        spec = f"{spec[:-2]} *"
    if _PROHIBIDO_BASH.search(spec):
        raise PermisoInvalido(
            "una regla Bash es un solo comando, sin `;`, `|`, `&`, `$`, `?`, `[`, `{`, "
            "redirecciones ni comillas invertidas: pide cada comando por separado"
        )
    crudas = spec.split()
    if not crudas or "*" in crudas[0]:
        raise PermisoInvalido("la regla Bash debe empezar por el nombre de un comando concreto")
    if "'" in crudas[0] or '"' in crudas[0] or _VAR_PREFIJO.match(crudas[0]):
        raise PermisoInvalido("la regla Bash empieza por el comando: sin comillas ni `VAR=`")
    # El shell quita las comillas antes de ejecutar (`'bash'` y `b''ash` son `bash`), pero el texto
    # de la regla no: se juzga cada palabra ya sin ellas.
    palabras = [w.replace("'", "").replace('"', "") for w in crudas]
    exe = palabras[0].rsplit("/", 1)[-1]  # `/bin/bash` es `bash`
    if exe in _UNIVERSALES:
        raise PermisoInvalido(f"`{exe}` ejecuta cualquier cosa: no se concede")
    if exe in _ENVOLTORIOS:
        raise PermisoInvalido(f"`{exe}` ejecuta otro comando: pide ese comando a secas")
    if (anidado := _ejecutor_anidado(palabras)) is not None:
        raise PermisoInvalido(anidado)
    for w in palabras[1:]:
        if (tocada := _ruta_protegida_en_orden(w)) is not None:
            raise PermisoInvalido(f"la orden toca `{tocada}`, que no se concede nunca")
    if exe == "rm" and any(
        w == "--recursive" or re.fullmatch(r"-[A-Za-z]*[rR][A-Za-z]*", w) for w in palabras[1:]
    ):
        raise PermisoInvalido("`rm` recursivo no se concede nunca: borra los ficheros uno a uno")
    if (escritor := _escribe(palabras)) is not None and "*" in spec:
        raise PermisoInvalido(
            f"`{escritor}` escribe, y el `*` de una regla Bash casa cualquier texto, espacios "
            "incluidos: dejaría pasar otros ficheros u opciones tras el primero. Pide cada fichero "
            "con su orden exacta, sin `*`"
        )
    interpretes = [w for w in palabras if _INTERPRETE.match(w.rsplit("/", 1)[-1])]
    if interpretes and (spec.endswith("*") or any(_CODIGO_EN_LINEA.match(w) for w in palabras[1:])):
        raise PermisoInvalido(
            "un intérprete con código en línea o con un comodín al final ejecuta cualquier cosa: "
            "pide el script concreto, sin `*`"
        )
    if "*" in spec:
        # Un solo comando con comodines (`rm *`, `git *`) es casi una puerta abierta: hace falta
        # el comando más al menos un argumento fijo antes del primer `*`.
        fijas = spec[: spec.index("*")].split()
        if len(fijas) < 2:
            raise PermisoInvalido(
                "la regla Bash es demasiado amplia: pon el comando más al menos un argumento "
                "concreto antes del primer `*` (p. ej. `Bash(gh run rerun *)`)"
            )
    return spec


def validar_regla(regla: Any, herramienta: str | None = None) -> str:
    """La regla normalizada (`Write(...)` pasa a `Edit(...)`) o `PermisoInvalido`: una sola
    herramienta permitida, con especificador, sin acotar de más. `herramienta`, si se da, debe
    ser la misma que la de la regla."""
    if not isinstance(regla, str):
        raise PermisoInvalido("regla debe ser un texto")
    limpia = _sin_control(regla.strip(), "regla")
    if len(limpia) > REGLA_MAX:
        raise PermisoInvalido(f"regla supera {REGLA_MAX} caracteres")
    nombre, spec = partir_regla(limpia)
    if nombre not in HERRAMIENTAS_PERMITIDAS:
        raise PermisoInvalido(
            f"no se piden permisos de {nombre}: valen {', '.join(HERRAMIENTAS_PERMITIDAS)}"
        )
    normal = _EQUIVALENTE.get(nombre, nombre)
    if herramienta is not None and _EQUIVALENTE.get(herramienta, herramienta) != normal:
        raise PermisoInvalido(f"`herramienta` ({herramienta}) no es la de la regla ({nombre})")
    if spec is None or not spec.strip() or not spec.strip("*/~ "):
        raise PermisoInvalido(
            f"`{nombre}` a secas o con comodín total es una regla sin acotar: pide la más estrecha"
        )
    if normal == "Bash":
        spec = _bash_acotado(spec)
    elif normal in ("Edit", "Read"):
        _ruta_acotada(spec, normal)
    elif not _DOMINIO.match(spec):
        raise PermisoInvalido(
            "WebFetch se pide por dominio concreto: `WebFetch(domain:ejemplo.com)`"
        )
    return f"{normal}({spec})"


def validar(entrada: Any) -> dict[str, str]:
    """La petición normalizada (`herramienta`, `regla`, `accion`, `por_que`, `si_no`) o
    `PermisoInvalido`."""
    if not isinstance(entrada, dict):
        raise PermisoInvalido("los argumentos deben ser un objeto")
    herr: str = entrada.get("herramienta") or ""
    if herr not in HERRAMIENTAS_PERMITIDAS:
        raise PermisoInvalido(f"herramienta debe ser una de {', '.join(HERRAMIENTAS_PERMITIDAS)}")
    regla = validar_regla(entrada.get("regla"), herr)
    si_no = _texto(entrada.get("si_no"), "si_no", SI_NO_MAX)
    if URGENCIA.search(si_no):
        raise PermisoInvalido("si_no debe ser un hecho, sin urgencia ni plazos que no existan")
    return {
        "herramienta": _EQUIVALENTE.get(herr, herr),
        "regla": regla,
        "accion": _texto(entrada.get("accion"), "accion", ACCION_MAX),
        "por_que": _texto(entrada.get("por_que"), "por_que", POR_QUE_MAX),
        "si_no": si_no,
    }


# --- contra las reglas deny ---------------------------------------------------------------------


def _como_regex(patron: str) -> re.Pattern[str]:
    return re.compile(".*".join(re.escape(t) for t in patron.split("*")), re.S)


def _normal(nombre: str, spec: str) -> str:
    """Las rutas de `Edit` y `Read` en absoluto (`//x` y `~/x` no se comparan como texto)."""
    if nombre in ("Edit", "Read") and (ruta := _ruta_absoluta(spec)) is not None:
        return posixpath.normpath(ruta) if "//" in ruta or "/." in ruta else ruta
    return spec


def _ejemplos(patron: str) -> list[str]:
    """Cadenas que el patrón acepta: cada `*` por nada, por una letra o por una palabra aparte."""
    return [patron.replace("*", relleno) for relleno in ("", "x", " x ")]


def _solapan(pedida: str, deny: str) -> bool:
    """Heurística conservadora, no la intersección exacta de los dos patrones (esa daría que
    `cat /tmp/x/viejo-*` choca con un `Bash(*store.sqlite*)` solo porque su `*` final podría
    escribir ese nombre, y rechazaría toda regla con comodín). Se solapan si el `deny` casa con un
    ejemplo de la regla pedida (la regla permite justo lo que el deny prohíbe) o si la regla pedida
    casa con un ejemplo del `deny` (la regla es más ancha que lo prohibido). En ejecución, Claude
    Code aplica el `deny` igualmente: esto evita pedir y conceder lo que no va a servir."""
    de_deny, de_pedida = _como_regex(deny), _como_regex(pedida)
    return any(de_deny.fullmatch(e) for e in _ejemplos(pedida)) or any(
        de_pedida.fullmatch(e) for e in _ejemplos(deny)
    )


def cubierta_por_deny(regla: str, deny: Sequence[str]) -> str | None:
    """La primera regla `deny` que se solapa con `regla` (la pedida, ya validada), o None. Un
    `deny` de la herramienta a secas (`Edit`) la cubre entera."""
    nombre, spec = partir_regla(regla)
    nombre = _EQUIVALENTE.get(nombre, nombre)
    pedida = _normal(nombre, spec or "")
    for d in deny:
        try:
            dn, dspec = partir_regla(d)
        except PermisoInvalido:
            continue  # un deny que no es de herramienta (p. ej. de un MCP) no se mira
        if _EQUIVALENTE.get(dn, dn) != nombre:
            continue
        if dspec is None or _solapan(pedida, _normal(nombre, dspec)):
            return d
    return None


def cubierta_por_allow(regla: str, allow: Sequence[str]) -> str | None:
    """La primera regla `allow` que ya permite TODO lo que pide `regla` (ya validada), o None:
    `Bash(git add *)` cubre `Bash(git add a.py)`, y no al revés. Una `allow` de la herramienta a
    secas (`Read`) no cuenta: Claude Code puede bloquear igual una ruta de fuera."""
    nombre, spec = partir_regla(regla)
    nombre = _EQUIVALENTE.get(nombre, nombre)
    pedida = _normal(nombre, spec or "")
    for a in allow:
        try:
            an, aspec = partir_regla(a)
        except PermisoInvalido:
            continue  # la herramienta de un MCP
        if aspec is None or _EQUIVALENTE.get(an, an) != nombre:
            continue
        # El `*` de la pedida se compara como una letra más: solo lo casa un `*` de la `allow`
        if _como_regex(_normal(nombre, aspec)).fullmatch(pedida):
            return a
    return None


# --- la tarjeta ---------------------------------------------------------------------------------


def _ruta_legible(spec: str) -> str:
    """Una ruta de regla para leerla: `~/x` si está en el home, sin la marca `//`."""
    ruta = _ruta_absoluta(spec) or spec
    casa = str(Path.home())
    return "~" + ruta[len(casa) :] if ruta == casa or ruta.startswith(casa + "/") else ruta


def describir(regla: str) -> str:
    """Lo que concede la regla, en castellano llano y generado por el código (no por la sesión, que
    podría describir una cosa y pedir otra)."""
    nombre, spec = partir_regla(regla)
    spec = spec or ""
    if nombre in ("Edit", "Read"):
        verbo = "Crear, cambiar o borrar" if nombre == "Edit" else "Leer"
        ruta = _ruta_legible(spec)
        if ruta.endswith("/**") and not any(c in ruta[:-3] for c in "*?"):
            sustantivo = "archivos" if nombre == "Edit" else "cualquier archivo"
            return f"{verbo} {sustantivo} dentro de {ruta[:-3]} y sus subcarpetas"
        if "*" in ruta or "?" in ruta:
            return f"{verbo} los archivos que casen con {ruta}"
        return f"{verbo} el archivo {ruta}"
    if nombre == "WebFetch":
        return f"Abrir páginas de {spec.removeprefix('domain:')}"
    if "*" in spec:
        return f"Ejecutar la orden `{spec.replace('*', '…').rstrip()}`"
    return f"Ejecutar exactamente la orden `{spec}`"


def pregunta(validado: dict[str, str]) -> dict[str, Any]:
    """La tarjeta de una petición ya validada, con la forma de las preguntas de `preguntar` y el
    campo `permiso`, que es lo que la respuesta del usuario concede. Ninguna opción va marcada
    como recomendada: lo decide él."""
    return {
        "question": f"La sesión dice: «{validado['accion']}»",
        "header": HEADER,
        "multiSelect": False,
        "por_que": {"tipo": TIPO_POR_QUE, "texto": validado["por_que"]},
        # Lo genera el código desde la regla; la regla exacta va detrás, para quien quiera mirarla.
        "desbloquea": f"{describir(validado['regla'])}. Regla exacta: {validado['regla']}",
        "si_no": validado["si_no"],
        "options": [
            {"label": ESTA_VEZ, "description": "Vale mientras dure esta conversación."},
            {
                "label": SIEMPRE,
                "description": "Vale en todas las conversaciones hasta que lo quites.",
            },
            {
                "label": NO,
                "description": "No se hace; la sesión busca otra vía o lo deja apuntado.",
            },
        ],
        "permiso": {"herramienta": validado["herramienta"], "regla": validado["regla"]},
    }


def pregunta_web(entrada: Any) -> list[dict[str, Any]]:
    """Lo que `hilo.py` guarda en el paso (`pregunta`: una lista, como las de `preguntar`)."""
    return [pregunta(validar(entrada))]


# --- lo concedido -------------------------------------------------------------------------------


def _ahora() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def siempre(store: Store) -> list[dict[str, Any]]:
    """Las reglas «siempre» guardadas (`regla`, `herramienta`, `at`, `sesion`, `titulo`)."""
    doc = store.get(COLECCION, DOC_ID)
    lista = doc["data"].get("siempre") if doc else None
    return (
        [x for x in lista if isinstance(x, dict) and isinstance(x.get("regla"), str)]
        if isinstance(lista, list)
        else []
    )


def _reglas_validas(reglas: Sequence[Any]) -> list[str]:
    """Solo las que siguen valiendo (un valor roto o retocado a mano en el store no abre nada)."""
    out: list[str] = []
    for r in reglas:
        regla = r.get("regla") if isinstance(r, dict) else None
        try:
            valida = validar_regla(regla)
        except PermisoInvalido:
            continue
        if valida not in out:
            out.append(valida)
    return out


def concedidas(store: Store, sesion: str | None) -> list[str]:
    """Las reglas que se suman al `allow` de los runs de `sesion`: las «siempre» y las suyas."""
    doc = store.get("sessions", sesion) if sesion else None
    propias = doc["data"].get(CAMPO_SESION) if doc else None
    return _reglas_validas([*siempre(store), *(propias if isinstance(propias, list) else [])])


def _escribir(store: Store, coleccion: str, doc_id: str, cambiar: Any) -> None:
    for _ in range(5):
        doc = store.get(coleccion, doc_id)
        datos = copy.deepcopy(doc["data"]) if doc else {}
        nuevo = cambiar(datos)
        try:
            if doc is None:
                store.set(coleccion, doc_id, nuevo, None)
            else:
                store.set(coleccion, doc_id, nuevo, doc["version"])
            return
        except VersionConflict:
            continue
    raise RuntimeError(f"{coleccion}/{doc_id}: demasiados conflictos de versión")


def conceder(
    store: Store,
    sesion: str,
    regla: str,
    *,
    siempre_: bool,
    titulo: str = "",
    deny: Sequence[str] = (),
    ahora: str | None = None,
) -> None:
    """Concede `regla` a la sesión y, con `siempre_`, a todas. La revalida y la cruza con `deny`
    (`PermisoInvalido` si ya no vale). Repetir la misma concesión no duplica."""
    regla = validar_regla(regla)
    cubierta = cubierta_por_deny(regla, deny)
    if cubierta is not None:
        raise PermisoInvalido(f"la regla la cubre una denegación de la configuración ({cubierta})")
    at = ahora or _ahora()
    herramienta = partir_regla(regla)[0]

    def en_sesion(datos: dict[str, Any]) -> dict[str, Any]:
        lista = [x for x in datos.get(CAMPO_SESION) or [] if x.get("regla") != regla]
        lista.append({"regla": regla, "at": at, "alcance": "sesion"})
        datos[CAMPO_SESION] = lista[-SESION_MAX:]
        return datos

    def en_global(datos: dict[str, Any]) -> dict[str, Any]:
        lista = [x for x in datos.get("siempre") or [] if x.get("regla") != regla]
        lista.append(
            {
                "regla": regla,
                "herramienta": herramienta,
                "at": at,
                "sesion": sesion,
                "titulo": titulo[:120],
            }
        )
        datos["siempre"] = lista[-SIEMPRE_MAX:]
        datos["lastAction"] = {"at": at, "by": "usuario", "summary": f"permiso siempre: {regla}"}
        return datos

    if store.get("sessions", sesion) is not None:
        _escribir(store, "sessions", sesion, en_sesion)
    if siempre_:
        _escribir(store, COLECCION, DOC_ID, en_global)


def quitar(store: Store, regla: str, ahora: str | None = None) -> bool:
    """Quita una regla «siempre»; True si estaba. No toca las ya concedidas a una sesión."""
    if not any(x["regla"] == regla for x in siempre(store)):
        return False
    at = ahora or _ahora()

    def sin_ella(datos: dict[str, Any]) -> dict[str, Any]:
        datos["siempre"] = [x for x in datos.get("siempre") or [] if x.get("regla") != regla]
        datos["lastAction"] = {"at": at, "by": "usuario", "summary": f"permiso quitado: {regla}"}
        return datos

    _escribir(store, COLECCION, DOC_ID, sin_ella)
    return True


# --- la respuesta -------------------------------------------------------------------------------


def permiso_de(store: Store, sesion: str, tool_id: str) -> dict[str, str] | None:
    """El `permiso` (`herramienta`, `regla`) de la pregunta `tool_id` de la sesión, leído de los
    pasos guardados del run (nunca de lo que mande el navegador); None si no es de permiso."""
    for run in store.query("runs", [("session", "==", sesion)]):
        for paso in run["data"].get("steps") or []:
            if not isinstance(paso, dict) or paso.get("id") != tool_id:
                continue
            for q in paso.get("pregunta") or []:
                p = q.get("permiso") if isinstance(q, dict) else None
                if isinstance(p, dict) and isinstance(p.get("regla"), str):
                    return {"herramienta": str(p.get("herramienta") or ""), "regla": p["regla"]}
    return None


def decision(respuestas: Sequence[dict[str, Any]]) -> str:
    """`esta_vez`, `siempre` o `no` según el botón elegido; todo lo demás (una respuesta libre,
    «Que decida el equipo», nada) es `no`."""
    for r in respuestas[:1]:
        elegidas = [str(e).strip().casefold() for e in r.get("elegidas") or []]
        if len(elegidas) == 1 and not str(r.get("otra") or "").strip():
            if elegidas[0] == ESTA_VEZ.casefold():
                return "esta_vez"
            if elegidas[0] == SIEMPRE.casefold():
                return "siempre"
    return "no"


def mensaje_al_modelo(regla: str, resultado: str, motivo: str = "") -> str:
    """Lo que recibe la sesión al reanudarla."""
    if resultado == "esta_vez":
        return f"Permiso concedido para {regla} (esta vez): sigue con lo que estabas haciendo."
    if resultado == "siempre":
        return f"Permiso concedido para {regla} (siempre): sigue con lo que estabas haciendo."
    extra = f" {motivo}" if motivo else ""
    return f"Permiso denegado para {regla}: busca otra vía o deja la tarea apuntada.{extra}"
