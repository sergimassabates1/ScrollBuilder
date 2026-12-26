"""La extensión «Autonomía»: cuánto trabaja Claude sin preguntarte.

- `GET /api/autonomia?dias=14`: por día, el % de ejecuciones con alguna acción bloqueada y las
  preguntas que te han llegado; las acciones que más se bloquean; y si va a mejor o a peor que la
  semana anterior.

Todo sale de la base de esta app (ejecuciones, conversaciones y tareas), con los días en la hora
de este equipo. No lee los transcripts de Claude Code ni nada de fuera, no gasta suscripción y no
manda nada a ningún sitio. Lo que pasa en una terminal, fuera de la app, no se ve aquí.

Se carga con `extensiones = ["bandeja.autonomia_ext:extension"]`. En la config, `[ext.autonomia]
grupo = "principal"` la saca de «Más» y `despues = "<vista>"` la coloca tras
otra."""

from __future__ import annotations

import asyncio
import posixpath
import re
import shlex
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import codex
from bandeja.extensiones import Extension, Nucleo, Vista
from bandeja.store import Store

if TYPE_CHECKING:
    from bandeja.config import Config

WEB = Path(__file__).resolve().parent / "autonomia_web"
NOMBRE = "autonomia"
ICONO = (
    '<circle cx="7" cy="7.5" r="5" fill="none" stroke="currentColor" stroke-width="1.4"/>'
    '<path d="M7 7.5l2.4-2.6" fill="none" stroke="currentColor" stroke-width="1.4"/>'
)
DIAS_DEFECTO = 14
DIAS_MAX = 60
SEMANA = 7
MIN_EJECUCIONES = 20  # en cada una de las dos semanas que se comparan: con menos, no hay veredicto
MARGEN_PUNTOS = 5.0  # una diferencia menor entre las dos semanas es «igual»
TOP_ACCIONES = 10
# Las preguntas a la persona: la de la app y, por si una ejecución la usa, la de Claude Code.
TOOLS_PREGUNTA = ("AskUserQuestion", "mcp__bandeja__preguntar")


# --- normalizar las acciones bloqueadas ---------------------------------------------------------
# Solo se enseña el programa (y su subcomando) o la carpeta: ni argumentos ni contenido.

_ASIGNACION = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# Un subcomando es una palabra corta en minúsculas y sin dígitos: así un secreto que caiga donde
# iría el subcomando (`--flag valor`) nunca llega a la acción normalizada.
_PALABRA = re.compile(r"[a-z][a-z-]{0,19}")
_PROGRAMA = re.compile(r"[A-Za-z][\w.+-]{0,30}")
_TOKEN = re.compile(r"[A-Za-z0-9+/=_-]{20,}")  # forma de token: base64, hex, claves de API
_CONTROL = frozenset({"for", "while", "until", "if", "case", "select"})
_PREFIJOS_CONTROL = frozenset({"do", "then", "else", "elif", "{", "!"})
_CIERRES = frozenset({"done", "fi", "esac", "}"})
_SIN_EFECTO = frozenset(
    {"cd", "pushd", "popd", "export", "set", "unset", "true", ":", "source", "."}
)
_ENVOLTORIOS = frozenset({"time", "nohup", "command", "sudo", "exec", "builtin"})
# Programas con subcomandos: «git status», «gh pr». Sus flags con valor se saltan.
_CON_SUBCOMANDO = frozenset(
    {
        "git",
        "gh",
        "bandeja",
        "npm",
        "pnpm",
        "systemctl",
        "docker",
        "kubectl",
        "cargo",
        "pip",
        "brew",
    }
)
# Flags cuyo valor es un secreto: se saltan con su valor y nunca se nombran.
_FLAGS_SECRETOS = frozenset(
    {"--token", "--password", "--passwd", "-p", "--key", "--api-key", "--secret", "--access-token"}
)
_FLAGS_CON_VALOR = (
    frozenset({"-C", "-c", "--git-dir", "--work-tree", "-R", "--repo", "--project", "--context"})
    | _FLAGS_SECRETOS
)
_UV_FLAGS_CON_VALOR = frozenset(
    {"--project", "--with", "--directory", "--python", "-p", "--extra", "--group", "--env-file"}
)


def _fin_de_palabra(s: str, i: int) -> int:
    """Índice donde acaba la palabra que empieza en `i`: respeta comillas y $(…) / `…`."""
    comilla, profundidad = "", 0
    while i < len(s):
        c = s[i]
        if comilla:
            if c == "\\" and comilla == '"':
                i += 1
            elif c == comilla:
                comilla = ""
        elif c in "\"'`":
            comilla = c
        elif c == "$" and s[i + 1 : i + 2] == "(":
            profundidad += 1
            i += 1
        elif c == ")" and profundidad:
            profundidad -= 1
        elif c.isspace() and not profundidad:
            return i
        i += 1
    return i


def _sentencias(comando: str) -> Iterator[str]:
    """Trozos del comando separados por `&&`, `||`, `;` y saltos de línea fuera de comillas."""
    s = comando.replace("\\\n", " ")
    comilla, profundidad, ini, i = "", 0, 0, 0
    while i < len(s):
        c = s[i]
        corte = 0
        if comilla:
            if c == "\\" and comilla == '"':
                i += 1
            elif c == comilla:
                comilla = ""
        elif c in "\"'`":
            comilla = c
        elif c == "(":
            profundidad += 1
        elif c == ")" and profundidad:
            profundidad -= 1
        elif not profundidad:
            if c in ";\n":
                corte = 1
            elif s[i : i + 2] in ("&&", "||"):
                corte = 2
        if corte:
            if s[ini:i].strip():
                yield s[ini:i].strip()
            ini = i + corte
            i += corte - 1
        i += 1
    if s[ini:].strip():
        yield s[ini:].strip()


def _sin_asignaciones(sentencia: str) -> str:
    s = sentencia
    while (m := _ASIGNACION.match(s)) is not None:
        s = s[_fin_de_palabra(s, m.end()) :].lstrip()
    return s


def _palabras(sentencia: str) -> list[str]:
    try:
        return shlex.split(sentencia, posix=True)
    except ValueError:  # comillas sin cerrar (un heredoc, un comando cortado)
        return sentencia.split()


def _sin_envoltorios(palabras: list[str]) -> list[str]:
    while palabras:
        p = palabras[0]
        if p in _ENVOLTORIOS:
            palabras = palabras[1:]
        elif p == "timeout":  # timeout [-flags] DURACIÓN comando…
            palabras = [w for w in palabras[1:] if not w.startswith("-")][1:]
        elif p == "env":
            palabras = [w for w in palabras[1:] if "=" not in w or w.startswith("-")]
        else:
            break
    return palabras


# Opciones corrientes que no llevan valor: detrás viene el subcomando.
_FLAGS_SIN_VALOR = frozenset(
    {
        "-v",
        "-q",
        "-s",
        "-y",
        "--verbose",
        "--quiet",
        "--silent",
        "--yes",
        "--force",
        "--locked",
        "--frozen",
        "--debug",
        "--json",
    }
)


def _nombre_comando(palabras: list[str]) -> str:
    palabras = _sin_envoltorios(palabras)
    if not palabras:
        return ""
    prog = posixpath.basename(palabras[0]) or palabras[0]
    # Un secreto o algo que no es un programa.
    if _TOKEN.fullmatch(prog) or not _PROGRAMA.fullmatch(prog):
        return "?"
    resto = palabras[1:]
    if prog == "uv" and resto[:1] == ["run"]:
        resto = resto[1:]
        while resto and resto[0].startswith("-"):
            saltar = 2 if resto[0] in _UV_FLAGS_CON_VALOR | _FLAGS_SECRETOS else 1
            resto = resto[saltar:]
        return f"uv run {_nombre_comando(resto)}".strip()
    if prog in _CON_SUBCOMANDO:
        i = 0
        while i < len(resto):
            w = resto[i]
            if w.startswith("-"):
                if w in _FLAGS_CON_VALOR:
                    i += 2
                elif (
                    "=" in w
                    or w.startswith("--no-")
                    or w in _FLAGS_SIN_VALOR
                    or (prog == "systemctl" and w in ("--user", "--now"))  # en kubectl llevan valor
                ):
                    i += 1
                else:  # no se sabe si lo que sigue es su valor, que podría ser un secreto
                    return prog
                continue
            return f"{prog} {w}" if _PALABRA.fullmatch(w) else prog
    return prog


def _comando_real(comando: str) -> str:
    """El primer comando de verdad: sin `cd … &&`, `export …`, `VAR=…;` ni envoltorios."""
    primero_vacio = ""
    for sentencia in _sentencias(comando):
        s = _sin_asignaciones(sentencia)
        if not s:
            continue
        palabras = _palabras(s)
        while palabras and palabras[0] in _PREFIJOS_CONTROL:  # «do cmd», «then cmd»
            palabras = palabras[1:]
        if not palabras or palabras[0] in _CIERRES:
            continue
        if palabras[0] in _CONTROL:  # la cabecera del bucle no es el comando: va el de dentro
            primero_vacio = primero_vacio or palabras[0]
            continue
        nombre = _nombre_comando(palabras)
        if palabras[0] in _SIN_EFECTO:
            primero_vacio = primero_vacio or nombre
            continue
        if nombre:
            return nombre
    return primero_vacio or "?"


MAX_NOMBRE = 40  # letras de una carpeta que se enseñan


def _carpeta(ruta: str, home: str, proyectos: Mapping[str, str]) -> str:
    """Dónde cae una ruta: el nombre del proyecto si está en el suyo; si no, su carpeta (dos
    niveles bajo `~`) o la primera desde la raíz."""
    if re.match(r"[A-Za-z]:[\\/]", ruta):  # Windows: la unidad basta
        return ruta[:2].upper()
    if ruta.startswith("\\\\"):  # ruta de red: basta el equipo
        return "\\\\" + re.split(r"[\\/]", ruta[2:])[0][:MAX_NOMBRE]
    home = home.rstrip("/")
    p = posixpath.normpath(ruta.replace("~", home, 1) if ruta.startswith("~") else ruta)
    for repo, nombre in sorted(proyectos.items(), key=lambda x: -len(x[0])):
        if p == repo or p.startswith(repo.rstrip("/") + "/"):
            return nombre
    if p == home or p.startswith(home + "/"):
        partes = [x for x in p[len(home) :].split("/") if x][:-1][:2]
        return "/".join(["~", *(x[:MAX_NOMBRE] for x in partes)])
    primero = [x for x in p.split("/") if x][:1]
    return "/" + primero[0][:MAX_NOMBRE] if primero else "/"


def normalizar_accion(
    tool_name: str, tool_input: Any, *, home: str, proyectos: Mapping[str, str]
) -> str:
    """`Bash git push`, `Write /tmp`, `WebFetch host`: con lo que se agrupan las acciones."""
    entrada = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == "Bash":
        return f"Bash {_comando_real(str(entrada.get('command') or ''))}"
    for clave in ("file_path", "notebook_path", "path"):
        if isinstance(entrada.get(clave), str) and entrada[clave]:
            return f"{tool_name} {_carpeta(entrada[clave], home, proyectos)}"
    if isinstance(entrada.get("url"), str) and entrada["url"]:
        try:
            host = urlparse(entrada["url"]).hostname
        except ValueError:  # una dirección mal escrita («https://[tu-proyecto].example.com»)
            host = None
        if host:
            return f"{tool_name} {host[-MAX_NOMBRE:]}"  # el final es el dominio
    return tool_name


# --- el cálculo ---------------------------------------------------------------------------------


def _dia(valor: Any) -> str | None:
    """El día en la hora de este equipo de un instante ISO."""
    if not isinstance(valor, str):
        return None
    try:
        dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone().date().isoformat()


def _pct(parte: int, total: int) -> float | None:
    return round(100 * parte / total, 1) if total else None


def _de_otro_motor(run: Mapping[str, Any]) -> bool:
    """Codex y OpenCode no dicen qué se les bloqueó: contarlos daría «0 bloqueos» sin saberlo."""
    return run.get("motor") in ("codex", "opencode") or codex.es_externo(run.get("modelo"))


def _preguntas_de_la_tarea(tarea: Mapping[str, Any]) -> Counter[str]:
    """Por día, las preguntas a la persona (`to: "yo"`) que constan en una tarea: en `question` y
    `qlog` o en el historial. La misma pregunta vista en los dos sitios cuenta una vez."""
    escritas: dict[str, set[str]] = {}
    qlog = tarea.get("qlog")
    for q in [*(qlog if isinstance(qlog, list) else []), tarea.get("question")]:
        if isinstance(q, Mapping) and q.get("to") == "yo" and (dia := _dia(q.get("at"))):
            escritas.setdefault(dia, set()).add(str(q.get("at")))
    historial: Counter[str] = Counter()
    linea = tarea.get("timeline")
    for e in linea if isinstance(linea, list) else []:
        if (
            isinstance(e, Mapping)
            and e.get("status") == "blocked-question"
            and e.get("to") == "yo"
            and (dia := _dia(e.get("at")))
        ):
            historial[dia] += 1
    return Counter({d: len(v) for d, v in escritas.items()}) | historial


def _veredicto(pct: float | None, n: int, antes: float | None, n_antes: int) -> str:
    """Compara los últimos 7 días con los 7 anteriores; sin muestra en los dos, no se decide."""
    if pct is None or antes is None or min(n, n_antes) < MIN_EJECUCIONES:
        return "sin-datos"
    if abs(pct - antes) < MARGEN_PUNTOS:
        return "igual"
    return "mejor" if pct < antes else "peor"


def calcular(
    store: Store,
    *,
    ahora: datetime,
    dias: int = DIAS_DEFECTO,
    proyectos: Mapping[str, str] | None = None,
    home: str | None = None,
) -> dict[str, Any]:
    """`proyectos`: carpeta → nombre, para agrupar los ficheros que se quisieron tocar."""
    dias = max(1, min(int(dias), DIAS_MAX))
    hoy = ahora.astimezone().date()
    n = max(dias, 2 * SEMANA)  # las dos semanas que se comparan no dependen de lo que se dibuje
    fechas = [(hoy - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]
    base: dict[str, dict[str, Any]] = {
        f: {
            "fecha": f,
            "ejecuciones": {"n": 0, "conBloqueo": 0, "pct": None, "bloqueos": 0, "sinMedir": 0},
            "preguntas": {"conversaciones": 0, "tareas": 0, "total": 0},
        }
        for f in fechas
    }
    dibujadas = set(fechas[-dias:])
    acciones: Counter[str] = Counter()
    en_ejecuciones: Counter[str] = Counter()
    casa = home or str(Path.home())
    sesiones = {d["id"]: d["data"] for d in store.list("sessions")}
    # Cabeceras sin `steps` (pesan cientos de MB): las preguntas de los pasos las cuenta SQLite.
    en_pasos = store.contar_pasos("runs", "tool", list(TOOLS_PREGUNTA))
    # (tarea, día) preguntado desde su conversación: la misma que luego consta en la tarea.
    desde_chat: Counter[tuple[str, str]] = Counter()
    for doc in store.list("runs", sin=("steps",)):
        r = doc["data"]
        dia = _dia(r.get("createdAt"))
        if dia not in base:
            continue
        e = base[dia]["ejecuciones"]
        bloqueos = r.get("permissionDenials")
        if isinstance(bloqueos, list) and not _de_otro_motor(r):
            e["n"] += 1
            e["bloqueos"] += len(bloqueos)
            e["conBloqueo"] += bool(bloqueos)
            if dia in dibujadas:
                suyas = [
                    normalizar_accion(
                        str(b.get("tool_name") or "?"),
                        b.get("tool_input"),
                        home=casa,
                        proyectos=proyectos or {},
                    )
                    for b in bloqueos
                    if isinstance(b, dict)
                ]
                acciones.update(suyas)
                en_ejecuciones.update(set(suyas))
        else:  # sin terminar, cortada antes del resultado o de otro motor
            e["sinMedir"] += 1
        if q := en_pasos.get(doc["id"], 0):
            base[dia]["preguntas"]["conversaciones"] += q
            if tarea := (sesiones.get(str(r.get("session"))) or {}).get("task"):
                desde_chat[(str(tarea), dia)] += q

    for doc in store.list("tasks"):
        for dia, q in _preguntas_de_la_tarea(doc["data"]).items():
            if dia in base:
                base[dia]["preguntas"]["tareas"] += q - min(q, desde_chat[(doc["id"], dia)])

    for d in base.values():
        e, p = d["ejecuciones"], d["preguntas"]
        e["pct"] = _pct(e["conBloqueo"], e["n"])
        p["total"] = p["conversaciones"] + p["tareas"]

    todos = [base[f] for f in fechas]
    ultimos, previos = todos[-SEMANA:], todos[-2 * SEMANA : -SEMANA]

    def suma(filas: list[dict[str, Any]], grupo: str, clave: str) -> int:
        return sum(d[grupo][clave] for d in filas)

    n7, con7 = suma(ultimos, "ejecuciones", "n"), suma(ultimos, "ejecuciones", "conBloqueo")
    n_antes = suma(previos, "ejecuciones", "n")
    pct7 = _pct(con7, n7)
    pct_antes = _pct(suma(previos, "ejecuciones", "conBloqueo"), n_antes)
    preguntas7 = suma(ultimos, "preguntas", "total")
    return {
        "generado": ahora.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "dias": dias,
        "serie": todos[-dias:],
        "acciones": [
            {"accion": a, "n": c, "ejecuciones": en_ejecuciones[a]}
            for a, c in sorted(acciones.items(), key=lambda x: (-x[1], x[0]))[:TOP_ACCIONES]
        ],
        "resumen": {
            "n7": n7,
            "conBloqueo7": con7,
            "pct7": pct7,
            "nAntes": n_antes,
            "pctAntes": pct_antes,
            "preguntas7": preguntas7,
            "preguntasPorDia7": round(preguntas7 / SEMANA, 1),
            "veredicto": _veredicto(pct7, n7, pct_antes, n_antes),
            "minEjecuciones": MIN_EJECUCIONES,
        },
    }


# --- la extensión -------------------------------------------------------------------------------


def rutas(n: Nucleo, reloj: Callable[[], datetime] | None = None) -> Sequence[BaseRoute]:
    assert n.protegido
    ahora = reloj or n.ahora
    assert ahora

    @n.protegido(False)
    async def ver(request: Request) -> Response:
        pedido = request.query_params.get("dias") or ""
        dias = int(pedido) if pedido.isdecimal() else DIAS_DEFECTO
        proyectos = {str(s.repo): s.name for s in n.cfg.scopes.values()}
        return JSONResponse(
            await asyncio.to_thread(
                calcular, n.store, ahora=ahora(), dias=dias, proyectos=proyectos
            )
        )

    return [Route("/api/autonomia", ver)]


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.autonomia_ext:extension"]`."""
    conf = cfg.ext.get(NOMBRE) or {}
    return Extension(
        nombre=NOMBRE,
        rutas=rutas,
        vistas=(
            Vista(
                "autonomia",
                "Autonomía",
                "autonomia.js",
                css=("autonomia.css",),
                icono=ICONO,
                grupo=str(conf.get("grupo") or "mas"),
                despues=conf.get("despues"),
                demanda="autonomia",
            ),
        ),
        estaticos=WEB,
    )
