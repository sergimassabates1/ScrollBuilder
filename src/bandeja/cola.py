"""La cola de publicación: junta lo revisado, lo prueba en este equipo, aparta lo que falla y es la
que escribe en `main`. **Apagada de serie**, por proyecto; la enciende la persona en la app.

Una pasada corta por proyecto (`bandeja cola pasada <id>`, desde un temporizador de systemd, sin
ninguna conversación abierta). El estado, en SQLite: cada fase se apunta antes de hacerla y
repetirla no hace daño, así que si el proceso muere la pasada siguiente la retoma.

    probar -> instalar -> guardar (main)

No usa el store: `bandeja tablero` no puede encender la cola ni aprobar un cambio. No es un
aislamiento (Claude corre con el mismo usuario), y la app lo dice.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from bandeja import actualizacion, ci, directivas, i18n
from bandeja.config import Config
from bandeja.git_proyectos import efectivo
from bandeja.linea import entrada
from bandeja.store import Store
from bandeja.tareas import KIND_RECORDATORIO, es_ia, espera_al_usuario

log = logging.getLogger("bandeja.cola")

MAX_TANDA = 8  # una sola pasada de las pruebas para todos; con rojo se busca por mitades
MAX_ARREGLOS = 3  # arreglos de un mismo cambio antes de avisar a la persona
PLAZO_PRUEBAS_S = 3600
# Una pasada no empieza otra tanda pasado esto: la siguiente sigue un minuto después, con la versión
# que haya puesta, y systemd no la mata a media batería (`TimeoutStartSec`, 6 h).
PASADA_S = 3600
# Lo que falla en la batería y pasa suelto `VECES_SUELTA` veces sobre el mismo commit falla a ratos:
# no para la tanda. No vale si fallan más de `A_RATOS_MAX` a la vez, ni para la que ya se dejó pasar
# en las `SEGUIDAS_MAX` baterías anteriores: esa falla siempre con las demás.
VECES_SUELTA = 3
A_RATOS_MAX = 5
SEGUIDAS_MAX = 2
CI_LOCAL = "./ci-local.sh"
PYTEST = "uv sync --all-packages && uv run pytest -q"
# Una prueba suelta. `-r` nombra lo que pasa y lo que se salta aunque el proyecto ya ponga `-q`.
SUELTA = "uv run pytest -q -rfEsp -m ''"
# Lo previsto, para avisar de lo que tarda. Publicar: tres pasadas de las pruebas, y no menos de
# `PREVISTO_S`. Aprobado sin que nadie lo recoja: la pasada va cada minuto.
PREVISTO_S = 45 * 60
SIN_RECOGER_S = 15 * 60
HUECO_S = 5 * 60  # sin mirar más de esto (equipo apagado), la cuenta empieza de nuevo
# Lo devuelto por la revisión suele volver a pedirse enseguida: se avisa solo si se queda así.
SIN_ARREGLAR_S = 60 * 60
VISTA = "tus-cambios"  # la pantalla a la que lleva un aviso de la cola
_CODIGO = re.compile(r"^[A-Z]{1,6}-\d+[\w-]*\s*:\s*")
# Lo que, si cambia, hace que el cambio vaya solo: la propia cola, la instalación y las pruebas.
SOLOS = re.compile(
    r"(^|/)(cola\w*\.py|actualiza\w+\.py|instalar\.py|install\.sh|ci-local\.sh|pyproject\.toml|"
    r"uv\.lock)$"
)
_SHA = re.compile(r"[0-9a-f]{40}")
# El nombre entero de la prueba roja: su parámetro puede llevar espacios o signos. Fuera quedan el
# mensaje (« - …») y el `@grupo` que pone `--dist loadgroup`.
_FALLIDA = re.compile(r"^FAILED ([\w./-]+(?:::[\w./-]+)*(?:\[.*?\])?)(?=(?:@\S*)?(?: - |$))", re.M)
_PASO_ROJO = re.compile(r"^(\S.*?) +FALLA \(\d+s\)$", re.M)  # de `ci-local.sh`
_RESUMEN = re.compile(r"^=*\s*(\d+) failed\b(.*) in [\d.]+s", re.M)  # de pytest
POR_PR = "APROBADO"  # quién revisa lo que entra por un PR
ESPERANDO, PUBLICANDO, DENTRO, PARADO = "esperando", "publicando", "en producción", "parado"
DEVUELTO = "devuelto"
_CERRADA = ("done", "cancelled")
SIN_INSTALAR = "en main, sin instalar"  # solo se enseña: guardado, y la app puesta aún no lo tiene
# El veredicto de una revisión en un PR, con la misma forma que acepta `revision.yml`.
_APRUEBA = re.compile(r"APROBADO(?:\s\([^()]*commit\s([0-9a-f]{40})\)|\s([0-9a-f]{40}))\.?")
_RECHAZA = re.compile(r"[\W_]*(?:no\s+aprobado|rechazado|cambios|changes\s+requested)\b", re.I)
_CON_PERMISO = ("OWNER", "MEMBER", "COLLABORATOR")
PRS_MAX = 30  # los PR abiertos que se miran en cada pasada
_CAMPOS_PR = (
    "number,title,headRefOid,state,isDraft,isCrossRepository,baseRefName,statusCheckRollup,"
    "comments,reviewDecision"
)

_TABLAS = """
CREATE TABLE IF NOT EXISTS proyectos(pid TEXT PRIMARY KEY, encendida INT DEFAULT 0,
  revision INT DEFAULT 1, avisos INT DEFAULT 1, pruebas TEXT DEFAULT '',
  aviso TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS cambios(id INTEGER PRIMARY KEY, pid TEXT, sha TEXT, autor TEXT,
  titulo TEXT, tarea TEXT, pr INT, revisor TEXT, estado TEXT, motivo TEXT DEFAULT '',
  solo INT DEFAULT 0, veto INT DEFAULT 0, at TEXT, UNIQUE(pid, sha));
CREATE TABLE IF NOT EXISTS tandas(id INTEGER PRIMARY KEY, pid TEXT, fase TEXT, miembros TEXT,
  base TEXT, sha TEXT);
CREATE TABLE IF NOT EXISTS pruebas(pid TEXT, arbol TEXT, orden TEXT, ok INT, fallos TEXT,
  segundos REAL, PRIMARY KEY(pid, arbol, orden));
CREATE TABLE IF NOT EXISTS vigilados(cambio INTEGER PRIMARY KEY, que TEXT, desde TEXT,
  visto TEXT, avisado INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS solo_pruebas(pid TEXT, arbol TEXT, orden TEXT,
  PRIMARY KEY(pid, arbol, orden));
CREATE TABLE IF NOT EXISTS a_ratos(pid TEXT, prueba TEXT, seguidas INT, PRIMARY KEY(pid, prueba));
"""


@dataclass(frozen=True)
class Turno:
    """En qué está el commit de una tarea: lo que miran el lanzador y la entrega sola."""

    sha: str
    at: str  # cuándo entró en la cola
    revisado: bool = False
    publicado: bool = False  # en producción
    union: str = ""  # el commit de `main` con el que entró en la propia app
    motivo: str = ""  # la cola lo paró o lo devolvió, y por qué


def turnos(cfg: Config, store: Store) -> dict[str, Turno]:
    """Tarea sin cerrar → su commit en una cola encendida. Sin cola, nada."""
    if not (carpeta_cola(cfg) / "cola.db").is_file():
        return {}
    try:
        return Cola(cfg, store).turnos()
    except (ErrorCola, OSError, sqlite3.Error, subprocess.SubprocessError):
        log.exception("cola: no pude mirar qué tareas esperan")
        return {}


@dataclass(frozen=True)
class SinRevisar:
    """Un commit que espera a que otra conversación lo revise."""

    pid: str
    sha: str
    titulo: str
    tarea: str  # "" si no se sabe de cuál es
    at: str
    entrada: str  # el repositorio de la cola, donde está el commit
    autor: str  # la conversación que lo pidió


class ErrorCola(Exception):
    """Lo que no se puede hacer, dicho para que se entienda."""


class Aplazada(Exception):
    """Ahora no (red, algo abierto): la tanda se queda en su fase y se reintenta."""


def _t(texto: str, *huecos: object) -> str:
    return i18n.t(texto).format(*huecos)


def carpeta_cola(cfg: Config) -> Path:
    return cfg.data_dir / "cola"


def motivo_pr(pr: dict[str, Any], base: str) -> str | None:
    """La regla de fusión de un proyecto: por qué un PR no entra, o None si entra. Solo el commit
    exacto con `APROBADO` de quien puede escribir. Las pruebas las pasa la cola en este equipo, así
    que no pide el CI de GitHub ni mira cómo se llama; uno en rojo sí lo para."""
    if pr.get("state") != "OPEN" or pr.get("isDraft"):
        return _t("no está abierto para fusionar")
    if pr.get("isCrossRepository"):
        return _t("viene de un repositorio de fuera")
    if pr.get("baseRefName") != base:
        return _t("no va contra {0}", base)
    veredicto, sha = None, None
    for c in pr.get("comments") or []:  # en orden: el último veredicto manda
        lineas = str(c.get("body") or "").strip().splitlines()
        if not lineas or c.get("authorAssociation") not in _CON_PERMISO:
            continue
        if m := _APRUEBA.fullmatch(lineas[0].strip()):
            veredicto, sha = "si", m[1] or m[2]
        elif _RECHAZA.match(lineas[0]):
            veredicto = "no"
    if veredicto != "si" or pr.get("reviewDecision") == "CHANGES_REQUESTED":
        return _t("no tiene una revisión APROBADO")
    if sha != pr.get("headRefOid"):
        return _t("hay un commit posterior a la revisión")
    for x in pr.get("statusCheckRollup") or []:
        estado = str(x.get("conclusion") or x.get("state") or "").upper()
        if x.get("context") != "revision" and estado in ("FAILURE", "ERROR"):
            return _t("tiene una comprobación en rojo")
    return None


def _git_env() -> dict[str, str]:
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}


def git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
    r = subprocess.run(
        ["git", "-C", str(cwd), "-c", "core.hooksPath=/dev/null", *args],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=600,
        env={**_git_env(), **(env or {})},
        check=False,
    )
    if r.returncode != 0:
        raise ErrorCola(f"git {args[0]}: {r.stderr.strip()[-300:]}")
    return r.stdout.strip()


def _sin_numero(titulo: str) -> str:
    """El título sin el número de PR: en el Feed no se ve nada de GitHub."""
    return re.sub(r"\s*\(#\d+\)$", "", titulo) or titulo


def titulo_llano(titulo: str) -> str:
    """El del cambio, sin el código de la tarea ni el número de PR."""
    return _CODIGO.sub("", _sin_numero(titulo)) or titulo


def devuelto_por(motivo: str) -> str:
    """Los devueltos que no son «la revisión pide cambios»: `posterior` (falta revisar lo último)
    o `cerrado` (ya no se va a publicar). Vacío: pide cambios."""
    if motivo in i18n.variantes("hay un commit posterior a la revisión"):
        return "posterior"
    return "cerrado" if motivo in i18n.variantes("no está abierto para fusionar") else ""


def git_ok(cwd: Path, *args: str) -> bool:
    try:
        git(cwd, *args)
    except ErrorCola:
        return False
    return True


def entorno_pruebas(registros: Path) -> dict[str, str]:
    """El entorno de las pruebas: sin nada de la bandeja ni de la sesión que la arrancó."""
    fuera = ("BANDEJA_", "CLAUDE", "ANTHROPIC_", "VIRTUAL_ENV", "PYTHONPATH")
    env = {k: v for k, v in os.environ.items() if not k.startswith(fuera)}
    if "PLAYWRIGHT_NODE" not in env:  # donde lo busca `ci-local.sh`: sin él, se saltarían
        datos = Path(env.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        pw = datos / "playwright-node" / "node_modules" / "playwright"
        if pw.is_dir():
            env["PLAYWRIGHT_NODE"] = str(pw)
    return {**env, "CI_LOCAL_LOG_DIR": str(registros)}


def ejecutar_pruebas(orden: str, cwd: Path, registros: Path) -> tuple[bool, str]:
    """`(pasa, salida)`. En su propio grupo de procesos: al cortar, no queda ningún hijo."""
    shutil.rmtree(registros, ignore_errors=True)
    registros.mkdir(parents=True)
    with tempfile.TemporaryFile(mode="w+", errors="replace") as salida:
        proc = subprocess.Popen(
            ["bash", "-c", orden],
            cwd=cwd,
            env=entorno_pruebas(registros),
            stdin=subprocess.DEVNULL,
            stdout=salida,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            proc.wait(PLAZO_PRUEBAS_S)
        except subprocess.TimeoutExpired:
            pass
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        salida.seek(0)
        texto = salida.read()[-200_000:]
    for f in sorted(registros.glob("*.log")):
        texto += "\n" + f.read_text("utf-8", errors="replace")[-200_000:]
    return proc.returncode == 0, texto


def solo_esas(orden: str, salida: str, fallos: Sequence[str]) -> bool:
    """¿Lo único rojo de la batería son esas pruebas de pytest? Ante la duda, no."""
    resumen = _RESUMEN.findall(salida)
    if (
        not 0 < len(fallos) <= A_RATOS_MAX
        or not all(f.split("::")[0].endswith(".py") for f in fallos)
        or len(resumen) != 1
        or int(resumen[0][0]) != len(fallos)
        or "error" in resumen[0][1]
    ):
        return False
    if orden == CI_LOCAL:
        pasos = _PASO_ROJO.findall(salida)
        return len(pasos) == 1 and pasos[0].startswith("pytest")
    return orden == PYTEST  # de otra orden no se sabe qué más corre


def orden_de_serie(clon: Path) -> str:
    """Cómo se prueba un proyecto si la persona no ha dicho otra cosa; "" si no se sabe."""
    if (clon / "ci-local.sh").is_file():
        return CI_LOCAL
    if (clon / "pyproject.toml").is_file():
        return PYTEST
    if (clon / "package.json").is_file():
        return "npm ci && npm test"
    return ""


# Instalar antes de guardar en `main`: `(clon, sha, config)` → `(resultado, motivo)` con resultado
# `instalada`, `sin_instalar` o `fallo`; lanza `Aplazada` si ahora no se puede.
Instalar = Callable[[Path, str, Config], tuple[str, str]]


def instalar_app(clon: Path, sha: str, cfg: Config) -> tuple[str, str]:
    """Con el actualizador (SB-643), solo para el proyecto que es la propia app."""
    from bandeja import actualizador

    return actualizador.instalar_probada(clon, sha, cfg)


class Cola:
    def __init__(
        self,
        cfg: Config,
        store: Store,
        *,
        carpeta: Path | None = None,
        gh: Callable[[list[str]], str] = ci.gh,
        instalar: Instalar = instalar_app,
    ) -> None:
        self.cfg, self.store, self.gh, self.instalar = cfg, store, gh, instalar
        self.carpeta = carpeta or carpeta_cola(cfg)
        self.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self._bd() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(_TABLAS)
            # `en_app`: el commit de `main` con el que entró, si el proyecto es la propia app.
            with contextlib.suppress(sqlite3.OperationalError):  # ya la tiene
                c.execute("ALTER TABLE cambios ADD COLUMN en_app TEXT DEFAULT ''")
            with contextlib.suppress(sqlite3.OperationalError):  # ya la tiene
                c.execute("ALTER TABLE cambios ADD COLUMN dentro_at TEXT DEFAULT ''")
            with contextlib.suppress(sqlite3.OperationalError):  # ya la tiene
                c.execute("ALTER TABLE cambios ADD COLUMN llano TEXT DEFAULT ''")
            with contextlib.suppress(sqlite3.OperationalError):  # ya la tiene
                c.execute("ALTER TABLE proyectos ADD COLUMN avisos INTEGER DEFAULT 1")
            # `avisado`: el «ya falla» que la persona ya tiene en el Feed
            with contextlib.suppress(sqlite3.OperationalError):  # ya la tiene
                c.execute("ALTER TABLE proyectos ADD COLUMN avisado TEXT DEFAULT ''")

    # --- la base ---------------------------------------------------------------------------------

    @contextlib.contextmanager
    def _bd(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.carpeta / "cola.db", timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA synchronous=FULL")
        try:
            with con:
                yield con
        finally:
            con.close()

    def _uno(self, sql: str, *args: Any) -> sqlite3.Row | None:
        with self._bd() as c:
            fila: sqlite3.Row | None = c.execute(sql, args).fetchone()
        return fila

    def _todos(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        with self._bd() as c:
            return c.execute(sql, args).fetchall()

    def _hacer(self, sql: str, *args: Any) -> None:
        with self._bd() as c:
            c.execute(sql, args)

    # --- el proyecto -----------------------------------------------------------------------------

    def _repo(self, pid: str) -> Path:
        if pid not in self.cfg.scopes:
            raise KeyError(_t("no existe el proyecto {0}", pid))
        repo = self.cfg.scopes[pid].repo
        if not git_ok(repo, "rev-parse", "--git-dir"):
            raise ErrorCola(_t("el proyecto {0} no es un repositorio de git", pid))
        return repo

    def ajustes(self, pid: str) -> dict[str, Any]:
        f = self._uno("SELECT * FROM proyectos WHERE pid=?", pid)
        return {
            "encendida": bool(f and f["encendida"]),
            "revision": bool(f["revision"]) if f else True,
            "avisos": bool(f["avisos"]) if f else True,
            "pruebas": f["pruebas"] if f else "",
            "aviso": f["aviso"] if f else "",
        }

    def poner(self, pid: str, **cambios: Any) -> dict[str, Any]:
        """Solo la llama la web con la sesión de la persona (y la propia cola para el aviso)."""
        if pid not in self.cfg.scopes:
            raise KeyError(_t("no existe el proyecto {0}", pid))
        for k, v in cambios.items():
            tipo = bool if k in ("encendida", "revision", "avisos") else str
            if k not in ("encendida", "revision", "avisos", "pruebas", "aviso") or not isinstance(
                v, tipo
            ):
                raise ValueError(_t("cambio desconocido: {0} (valen {1})", k, "encendida…"))
        self._hacer("INSERT OR IGNORE INTO proyectos(pid) VALUES(?)", pid)
        for k, v in cambios.items():
            self._hacer(f"UPDATE proyectos SET {k}=? WHERE pid=?", v, pid)
        if cambios.get("aviso") == "":  # pasó: la próxima vez que falle se vuelve a decir
            self._hacer("UPDATE proyectos SET avisado='' WHERE pid=?", pid)
        if cambios.get("encendida") is False:
            # Apagada a media tanda, el actualizador no se queda esperando.
            for t in self._todos("SELECT sha FROM tandas WHERE pid=?", pid):
                self._soltar_version(t["sha"])
        return self.ajustes(pid)

    def encendidos(self) -> list[str]:
        return [
            f["pid"]
            for f in self._todos("SELECT pid FROM proyectos WHERE encendida=1 ORDER BY pid")
            if f["pid"] in self.cfg.scopes
        ]

    def estado(self, pid: str) -> dict[str, Any]:
        if pid not in self.cfg.scopes:
            raise KeyError(_t("no existe el proyecto {0}", pid))
        filas = self._todos("SELECT * FROM cambios WHERE pid=? ORDER BY id DESC LIMIT 20", pid)
        campos = ("sha", "titulo", "tarea", "pr", "estado", "motivo", "at")
        cambios = [{**{k: f[k] for k in campos}, "revisado": bool(f["revisor"])} for f in filas]
        faltan: dict[str, bool] = {}
        for c, f in zip(cambios, filas, strict=True):
            union = f["en_app"]
            if f["estado"] != DENTRO or not union:
                continue
            if union not in faltan:
                faltan[union] = not self._puesta_contiene(pid, union)
            if faltan[union]:
                c["estado"], c["motivo"] = SIN_INSTALAR, self._por_que_no_esta()
        return {**self.ajustes(pid), "cambios": cambios}

    def _tarea_de(self, f: sqlite3.Row) -> str:
        """La del cambio o, sin ella, la de la conversación que lo pidió."""
        if tid := str(f["tarea"] or ""):
            return tid
        sesion = self.store.get("sessions", f["autor"])
        return str(sesion["data"].get("task") or "") if sesion else ""

    def _cerrada(self, tid: str) -> bool:
        doc = self.store.get("tasks", tid) if tid else None
        return bool(doc and doc["data"].get("status") in _CERRADA)

    def _espera(self, ajustes: dict[str, Any], f: sqlite3.Row) -> bool:
        return f["estado"] == PUBLICANDO or (
            f["estado"] == ESPERANDO and self._aprobado(ajustes, f)
        )

    def _manda(self, ajustes: dict[str, Any], filas: list[sqlite3.Row]) -> sqlite3.Row:
        """De los commits de una tarea, el último que aún espera o, sin ninguno, el último que
        pidió. Uno sin revisar con otro posterior está sustituido: no espera a nadie."""
        esperan = [
            f
            for f in filas
            if self._espera(ajustes, f) or (f is filas[-1] and f["estado"] == ESPERANDO)
        ]
        return (esperan or filas)[-1]

    def vias(self, pid: str) -> list[dict[str, Any]]:
        """Los cambios de un proyecto por estación, para «En directo»: `revision`, `lista`,
        `probando`, `sin_instalar`, `apartado` y `vivo`, en el orden en que entraron. Los commits
        de una tarea (o de un mismo título, si no la tienen) hasta que uno entra son un solo
        cambio, y sale el que manda: `desde` es cuándo se pidió el primero, `rehecho` cuántos hubo
        antes de ese y `fallo` por qué se cayó el anterior. De una tarea cerrada no sale nada
        por revisar ni apartado: ya no espera a nadie. Tampoco sale un PR ya cerrado o fusionado.
        `turno`, en lo que está en fila, es el orden en que lo cogerá `_formar` (1, el primero)."""
        ajustes = self.ajustes(pid)
        debajo = i18n.variantes("lleva debajo un cambio devuelto: que otra conversación lo revise")
        fila: list[tuple[tuple[bool, int, int], dict[str, Any]]] = []
        cadenas: dict[tuple[str, str], list[sqlite3.Row]] = {}
        entraron: list[list[sqlite3.Row]] = []
        for f in self._todos(
            "SELECT * FROM (SELECT * FROM cambios WHERE pid=? ORDER BY id DESC LIMIT 200)"
            " ORDER BY id",
            pid,
        ):
            tid = self._tarea_de(f)
            clave = ("tarea", tid) if tid else ("titulo", str(f["titulo"]))
            cadenas.setdefault(clave, []).append(f)
            if f["estado"] == DENTRO:
                entraron.append(cadenas.pop(clave))
                # Lo aprobado que seguía esperando no entra con él: se sigue viendo.
                if siguen := [x for x in entraron[-1] if self._espera(ajustes, x)]:
                    cadenas[clave] = siguen
        faltan: dict[str, bool] = {}
        salen: list[tuple[int, dict[str, Any]]] = []
        abiertas = [(c, self._manda(ajustes, c)) for c in cadenas.values()]
        for cadena, f in [*((c, c[-1]) for c in entraron), *abiertas]:
            antes = cadena[: cadena.index(f)]
            estado, at = f["estado"], f["at"]
            if estado == DENTRO:
                estacion, at = "vivo", f["dentro_at"] or at
                if union := f["en_app"]:
                    if union not in faltan:
                        faltan[union] = not self._puesta_contiene(pid, union)
                    if faltan[union]:
                        estacion = "sin_instalar"
            elif estado == PUBLICANDO:
                estacion = "probando"
            elif estado == ESPERANDO:
                lista = self._aprobado(ajustes, f) and f["motivo"] not in debajo
                estacion = "lista" if lista else "revision"
            elif estado == DEVUELTO and (por := devuelto_por(f["motivo"])):
                if por == "cerrado":
                    continue
                estacion = "revision"  # hay un commit sin revisar: no está atascado
            else:
                estacion = "apartado"
            if estacion in ("revision", "apartado") and self._cerrada(self._tarea_de(f)):
                continue
            x = {
                "id": f["id"],
                "titulo": f["titulo"],
                "tarea": self._tarea_de(f),
                "autor": f["autor"],
                "estado": estado,
                "llano": f["llano"],
                "estacion": estacion,
                "motivo": f["motivo"],
                "desde": cadena[0]["at"],
                "at": at,
                "rehecho": len(antes),
                "fallo": next((x["motivo"] for x in antes[::-1] if x["motivo"]), ""),
                "turno": 0,
            }
            salen.append((f["id"], x))
            if estacion == "lista":
                delante = bool(ajustes["aviso"]) and self._arregla_la_rama(f)
                fila.append(((not delante, f["solo"], f["id"]), x))
        for turno, (_, x) in enumerate(sorted(fila, key=lambda par: par[0]), 1):
            x["turno"] = turno
        return [x for _, x in sorted(salen, key=lambda par: par[0])]

    def cadenas(self, pid: str) -> list[list[sqlite3.Row]]:
        """Los commits de un proyecto, juntos por cambio: los de la misma tarea o con el mismo
        título (sin código ni número) son intentos de lo mismo."""
        grupos: dict[int, list[sqlite3.Row]] = {}
        de_clave: dict[tuple[str, str], int] = {}
        for f in self._todos(
            "SELECT * FROM (SELECT * FROM cambios WHERE pid=? ORDER BY id DESC LIMIT 200)"
            " ORDER BY id",
            pid,
        ):
            claves = [("titulo", titulo_llano(str(f["titulo"])).casefold())]
            if tid := self._tarea_de(f):
                claves.append(("tarea", tid))
            suyos = sorted({de_clave[c] for c in claves if c in de_clave})
            g = suyos[0] if suyos else f["id"]
            fila = grupos.setdefault(g, [])
            for otro in suyos[1:]:
                fila += grupos.pop(otro)
                de_clave = {c: g if v == otro else v for c, v in de_clave.items()}
            fila.append(f)
            fila.sort(key=lambda x: x["id"])
            de_clave.update(dict.fromkeys(claves, g))
        return list(grupos.values())

    def mandan(self, pid: str) -> list[sqlite3.Row]:
        """De cada cambio, el intento que cuenta hoy."""
        a = self.ajustes(pid)
        return [self._manda(a, filas) for filas in self.cadenas(pid)]

    def turnos(self) -> dict[str, Turno]:
        """De cada tarea sin cerrar, el commit que manda: el último que aún espera o, sin
        ninguno, el último que pidió. Uno sin revisar con otro posterior está sustituido: no
        espera a nadie."""
        suyas: dict[str, list[sqlite3.Row]] = {}
        for pid in self.encendidos():
            for f in self._todos("SELECT * FROM cambios WHERE pid=? ORDER BY id", pid):
                tid = self._tarea_de(f)
                doc = self.store.get("tasks", tid) if tid else None
                if doc is None or doc["data"].get("scope") != pid:
                    continue
                if doc["data"].get("status") not in _CERRADA:
                    suyas.setdefault(tid, []).append(f)
        out: dict[str, Turno] = {}
        for tid, filas in suyas.items():
            f = self._manda(self.ajustes(filas[0]["pid"]), filas)
            sha, at = str(f["sha"]), str(f["at"])
            if f["estado"] in (PARADO, DEVUELTO):
                out[tid] = Turno(sha, at, motivo=str(f["motivo"] or f["estado"]))
            elif f["estado"] == DENTRO:
                union = str(f["en_app"] or "")
                # Sin la actualización sola nadie la va a instalar: no hay nada que esperar
                puesta = (
                    not union
                    or actualizacion.leer_estado().get("consentimiento") != "si"
                    or self._puesta_contiene(str(f["pid"]), union)
                )
                out[tid] = Turno(sha, at, revisado=True, publicado=puesta, union=union)
            else:
                revisado = f["estado"] == PUBLICANDO or self._aprobado(self.ajustes(f["pid"]), f)
                out[tid] = Turno(sha, at, revisado=revisado)
        return out

    def sin_revisar(self) -> list[SinRevisar]:
        """Lo que espera revisión en las colas encendidas, sin lo que otro posterior sustituye."""
        out = []
        for pid in self.encendidos():
            ajustes = self.ajustes(pid)
            filas = self._todos("SELECT * FROM cambios WHERE pid=? ORDER BY id", pid)
            for i, f in enumerate(filas):
                if f["estado"] != ESPERANDO or self._aprobado(ajustes, f):
                    continue
                tid, sha, entrada = self._tarea_de(f), str(f["sha"]), self._entrada(pid)
                if any(
                    (tid and self._tarea_de(o) == tid)
                    or git_ok(entrada, "merge-base", "--is-ancestor", sha, str(o["sha"]))
                    for o in filas[i + 1 :]
                ):
                    continue
                titulo, at = str(f["titulo"]), str(f["at"])
                out.append(SinRevisar(pid, sha, titulo, tid, at, str(entrada), str(f["autor"])))
        return out

    def contestado(self, pid: str, sha: str) -> bool:
        """Ya se aprobó, se devolvió o pasó de esperar: no le falta la revisión."""
        try:
            f = self._cambio(pid, sha)
        except ErrorCola:
            return False
        return bool(f["revisor"] or f["estado"] != ESPERANDO)

    def _puesta_contiene(self, pid: str, sha: str) -> bool:
        """La app instalada ya lleva ese commit. Se mira cada vez: puede haber vuelto atrás."""
        try:
            marca = actualizacion.dir_versiones() / "actual" / actualizacion.MARCA_COMMIT
            puesta = marca.read_text(encoding="utf-8").strip()
        except OSError:
            puesta = actualizacion.commit_instalado()
        if not puesta or puesta == sha:
            return puesta == sha
        entrada = self._entrada(pid)
        if not all(git_ok(entrada, "cat-file", "-e", f"{x}^{{commit}}") for x in (sha, puesta)):
            git_ok(entrada, "fetch", "-q", self._origen(pid, self._repo(pid)), "HEAD")
        return git_ok(entrada, "merge-base", "--is-ancestor", sha, puesta)

    def _por_que_no_esta(self) -> str:
        if actualizacion.leer_estado().get("consentimiento") != "si":
            return _t("la actualización sola está apagada")
        if actualizacion.leer_estado().get("canal", actualizacion.CANALES[0]) == "publicadas":
            return _t("llega con la próxima versión publicada")
        return _t("la pone la actualización sola en cuanto no haya nada abierto")

    def _dentro(self, pid: str, repo: Path, ids: Sequence[int], sha: str) -> None:
        from bandeja import actualizador

        if actualizador.es_la_app(self._origen(pid, repo)):
            for i in ids:
                self._hacer("UPDATE cambios SET en_app=? WHERE id=?", sha, i)
        self._pon(ids, DENTRO)

    def _origen(self, pid: str, repo: Path) -> str:
        """La URL del remoto, o "" si el proyecto es solo local."""
        remoto = efectivo(self.cfg, self.store, pid).remote
        try:
            return git(repo, "remote", "get-url", remoto)
        except ErrorCola:
            return ""

    def _rama(self, pid: str, repo: Path) -> str:
        if url := self._origen(pid, repo):
            cabeza = git(repo, "ls-remote", "--symref", url, "HEAD")
            if m := re.search(r"^ref: refs/heads/(\S+)\s+HEAD$", cabeza, re.M):
                return m[1]
        return "main" if git_ok(repo, "rev-parse", "--verify", "refs/heads/main") else "master"

    def _entrada(self, pid: str) -> Path:
        ruta = self.carpeta / pid / "entrada.git"
        if not (ruta / "HEAD").is_file():
            ruta.mkdir(parents=True, exist_ok=True, mode=0o700)
            git(ruta, "init", "-q", "--bare")
        return ruta

    # --- entrar y revisar ------------------------------------------------------------------------

    def pedir(
        self, pid: str, carpeta: Path, autor: str, titulo: str = "", tarea: str = ""
    ) -> dict[str, Any]:
        """Deja en la cola el commit de `carpeta` (HEAD). Se copia ya: la carpeta puede borrarse."""
        repo = self._repo(pid)
        if not self.ajustes(pid)["encendida"]:
            raise ErrorCola(_t("La cola está apagada en este proyecto: publica como hasta ahora."))
        if not autor:
            raise ErrorCola(_t("sin conversación no se sabe quién es el autor"))
        comun = ["rev-parse", "--path-format=absolute", "--git-common-dir"]
        url = self._origen(pid, repo)
        mismo = git_ok(carpeta, *comun) and git(carpeta, *comun) == git(repo, *comun)
        if not mismo and not (url and self._origen(pid, carpeta) == url):
            raise ErrorCola(_t("esa carpeta no es del repositorio de {0}", pid))
        sha = git(carpeta, "rev-parse", "HEAD")
        titulo = " ".join(titulo.split()) or git(carpeta, "log", "-1", "--format=%s", sha)
        titulo = titulo.strip() or sha[:9]
        self._meter(pid, carpeta, sha, autor, titulo, tarea)
        return self._cambio(pid, sha)

    def _meter(
        self,
        pid: str,
        fuente: Path | str,
        sha: str,
        autor: str,
        titulo: str,
        tarea: str = "",
        pr: int | None = None,
        revisor: str = "",
    ) -> None:
        git(self._entrada(pid), "fetch", "-q", str(fuente), f"+{sha}:refs/cola/{sha}")
        ya = self._uno("SELECT estado FROM cambios WHERE pid=? AND sha=?", pid, sha)
        if ya and ya["estado"] in (PARADO, DEVUELTO):  # volver a pedirlo es volver a intentarlo
            self._hacer(
                "UPDATE cambios SET estado=?, motivo='', revisor=?, solo=0 WHERE pid=? AND sha=?",
                *(ESPERANDO, revisor, pid, sha),
            )
        self._hacer(
            "INSERT OR IGNORE INTO cambios(pid, sha, autor, titulo, tarea, pr, revisor, estado, at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            *(pid, sha, autor, titulo[:200], tarea, pr, revisor, ESPERANDO),
            datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    def _cambio(self, pid: str, sha: str) -> dict[str, Any]:
        f = self._uno("SELECT * FROM cambios WHERE pid=? AND sha=?", pid, sha)
        if f is None:
            raise ErrorCola(_t("ese commit no está en la cola: {0}", sha[:9]))
        return dict(f)

    def revisar(self, pid: str, sha: str, revisor: str, aprueba: bool, nota: str = "") -> str:
        """La revisión, atada al commit exacto. Nadie aprueba lo suyo."""
        if not _SHA.fullmatch(sha):
            raise ErrorCola(_t("la revisión va con el sha completo del commit"))
        c = self._cambio(pid, sha)
        if not revisor or revisor == c["autor"]:
            raise ErrorCola(_t("nadie aprueba lo suyo: lo revisa otra conversación"))
        # Un «no» llega a tiempo mientras no esté en `main`.
        if c["estado"] not in (ESPERANDO, DEVUELTO) and (aprueba or c["estado"] != PUBLICANDO):
            raise ErrorCola(_t("ese cambio ya no espera revisión: {0}", c["estado"]))
        entrada = self._entrada(pid)
        otros = self._todos("SELECT * FROM cambios WHERE pid=? AND sha!=?", pid, sha)

        def debajo(abajo: str, arriba: str) -> bool:
            return git_ok(entrada, "merge-base", "--is-ancestor", abajo, arriba)

        if aprueba and any(
            o["veto"] and o["autor"] == revisor and debajo(o["sha"], sha) for o in otros
        ):
            raise ErrorCola(
                _t("lleva debajo algo tuyo que se devolvió: lo revisa otra conversación")
            )
        if not aprueba:  # el «sí» que se dio a lo de encima no contaba con este «no»
            for o in otros:
                if o["estado"] != DENTRO and debajo(sha, o["sha"]):
                    self._hacer("UPDATE cambios SET revisor='' WHERE id=?", o["id"])
        self._hacer(
            "UPDATE cambios SET revisor=?, estado=?, motivo=?, veto=? WHERE id=?",
            revisor if aprueba else "",
            ESPERANDO if aprueba else DEVUELTO,
            "" if aprueba else (nota.strip()[:600] or _t("la revisión pide cambios")),
            not aprueba,
            c["id"],
        )
        return _t("aprobado") if aprueba else _t("devuelto")

    def reintentar(self, pid: str) -> None:
        """Olvida los rojos guardados y devuelve a la cola lo apartado que ya estaba revisado."""
        with self._turno(pid) as libre:
            if libre:  # sin pasada en marcha, una tanda atascada vuelve a la cola
                for t in self._todos("SELECT sha FROM tandas WHERE pid=?", pid):
                    self._soltar_version(t["sha"])
                self._hacer("DELETE FROM tandas WHERE pid=?", pid)
                self._hacer(
                    "UPDATE cambios SET estado=? WHERE pid=? AND estado=?",
                    *(ESPERANDO, pid, PUBLICANDO),
                )
        self._hacer("DELETE FROM pruebas WHERE pid=? AND ok=0", pid)
        self._hacer(
            "UPDATE cambios SET estado=?, motivo='', solo=0 WHERE pid=? AND estado=?",
            *(ESPERANDO, pid, PARADO),
        )
        self.poner(pid, aviso="")

    def _recoger_prs(self, pid: str, repo: Path, rama: str) -> None:
        """Los PR abiertos con `APROBADO` sobre su commit actual entran en la cola."""
        git_ = efectivo(self.cfg, self.store, pid)
        gh_repo = ci.repo_de(repo, git_.remote)
        if not gh_repo or not git_.merge:  # sin permiso de fusionar, ningún PR entra solo
            return
        try:
            orden = ["pr", "list", "--repo", gh_repo, "--limit", str(PRS_MAX)]
            lista = json.loads(self.gh([*orden, "--json", _CAMPOS_PR]))
        except (ci.ErrorGh, ValueError) as e:
            log.warning("%s: %s", pid, e)
            return
        if len(lista) < PRS_MAX:  # están todos: el que falta se fusionó o se cerró por fuera
            abiertos = {pr["number"] for pr in lista}
            cerrado = _t("no está abierto para fusionar")
            for f in self._todos("SELECT * FROM cambios WHERE pid=?", pid):
                if (
                    f["pr"]
                    and f["pr"] not in abiertos
                    and f["estado"] in (PARADO, DEVUELTO)
                    and devuelto_por(f["motivo"]) != "cerrado"
                ):
                    self._pon([f["id"]], DEVUELTO, cerrado)
        url = self._origen(pid, repo)
        for pr in lista:
            sha = str(pr.get("headRefOid") or "")
            if motivo_pr(pr, rama) or not _SHA.fullmatch(sha):
                continue
            ya = self._uno("SELECT estado, veto FROM cambios WHERE pid=? AND sha=?", pid, sha)
            # Un «no» de `revisar` no lo levanta un comentario en el PR.
            if ya and (
                ya["estado"] != DEVUELTO or ya["veto"]
            ):  # el devuelto y vuelto a aprobar entra otra vez
                continue
            titulo = f"{pr.get('title') or ''} (#{int(pr['number'])})"
            try:
                self._meter(
                    pid,
                    url,
                    sha,
                    "pr",
                    titulo,
                    pr=int(pr["number"]),
                    revisor=POR_PR,
                )
            except ErrorCola as e:
                log.warning("%s #%s: %s", pid, pr["number"], e)

    # --- avisos ----------------------------------------------------------------------------------

    def _avisar(self, pid: str, titulo: str, detalle: str) -> None:
        """Lo que no entra sale en el Feed: nada se queda sin subir en silencio."""
        # Aquí y no arriba: el lanzador importa la cola, y esto lo importa a él
        from bandeja import recordatorios

        try:
            manana = datetime.now(UTC) - timedelta(minutes=1)
            tid, doc = recordatorios.nuevo(
                self.store,
                titulo=titulo[:120],
                cuando=manana.astimezone().strftime("%Y-%m-%dT%H:%M"),
                detalle=detalle,
                scope=pid,
            )
            self.store.set("tasks", tid, {**doc, "vista": VISTA}, None)
        except Exception:  # el aviso nunca para la cola
            log.exception("aviso de la cola")

    # --- lo que no entra lo arregla Claude -------------------------------------------------------

    def _automaticas(self, pid: str) -> bool:
        # Aquí y no arriba: las automáticas importan la cola
        from bandeja import automaticas

        return pid in automaticas.leer(self.store).proyectos

    def _la_dejan(self, task: dict[str, Any]) -> bool:
        """¿Foco, pausas y vetos la dejan arrancar? Si no, nadie la arreglaría: se avisa."""
        from bandeja import automaticas

        return automaticas.la_dejan(self.store, self.cfg, task, datetime.now(UTC))

    def _la_retoma(self, tid: str, task: dict[str, Any]) -> bool:
        """¿La vuelven a coger las automáticas? No lo de la persona ni lo que ella apartó."""
        from bandeja import automaticas, pausas

        lane, etiquetas = task.get("lane"), task.get("labels")
        return not (
            not es_ia(task)
            or (isinstance(lane, dict) and lane.get("by") == "yo")
            or task.get("later") is True
            or task.get("kind") in ("epic", "plan-epic", KIND_RECORDATORIO)
            or (isinstance(etiquetas, list) and "servicio" in etiquetas)
            or espera_al_usuario(task)
            or self.store.get(pausas.COLECCION, tid)
        ) and (
            automaticas.la_cogera(self.store, {**task, "id": tid}, datetime.now(UTC))
            and self._la_dejan({**task, "id": tid})
        )

    def _arregla_solo(self, c: sqlite3.Row) -> bool:
        """Con las tareas automáticas encendidas, lo apartado lo repara Claude y la persona no
        recibe aviso. Con su tarea abierta no se crea otra: ya la relanzan con el motivo. False si
        no hay quien lo haga o tras `MAX_ARREGLOS` arreglos."""
        pid = c["pid"]
        try:
            if not self._automaticas(pid):
                return False
            tid = self._tarea_de(c)
            doc = self.store.get("tasks", tid) if tid else None
            task = doc["data"] if doc and doc["data"].get("scope") == pid else {}
            if task.get("status") == "cancelled":
                return False
            if task and task.get("status") != "done":
                if not self._la_retoma(tid, task):
                    return False
                filas = self._todos("SELECT * FROM cambios WHERE pid=? AND estado=?", pid, PARADO)
                rojos = sum(self._tarea_de(f) == tid for f in filas)
                return rojos + ("arregla" in task) <= MAX_ARREGLOS
            if task and not self._la_dejan({**task, "id": tid}):
                return False
            titulo = _t("Arreglar y publicar: {0}", titulo_llano(c["titulo"]))
            clave = str(task.get("arregla") or tid or c["titulo"])
            detalle = f"{c['motivo']}\n{c['sha']}"
            return self._tarea_de_arreglo(
                pid, titulo, clave, detalle, madre=(tid, task) if task else None
            )
        except Exception:  # si no se puede, sale el aviso de siempre
            log.exception("arreglo de la cola")
            return False

    def _tarea_de_arreglo(
        self,
        pid: str,
        titulo: str,
        clave: str,
        detalle: str,
        desde: str = "",
        madre: tuple[str, dict[str, Any]] | None = None,
        encargo: str = "",
    ) -> bool:
        """Crea la tarea que arregla `clave`, salvo que ya haya una abierta. Hereda de `madre` su
        objetivo; sin madre, toma uno del foco. False si ya se crearon `MAX_ARREGLOS` después de
        `desde`, o si las órdenes de la persona no la dejan arrancar."""
        previas = [
            d
            for d in self.store.list("tasks")
            if d["data"].get("arregla") == clave and d["data"].get("scope") == pid
        ]
        cerrada = (*_CERRADA, "failed")
        if abiertas := [d for d in previas if d["data"].get("status") not in cerrada]:
            return any(self._la_retoma(d["id"], d["data"]) for d in abiertas)
        recientes = [d["data"] for d in previas if str(d["data"].get("createdAt")) > desde]
        # Uno cancelado no se vuelve a crear: puede haberlo cancelado la persona
        if len(recientes) >= MAX_ARREGLOS or any(t.get("status") == "cancelled" for t in recientes):
            return False
        at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        owner = self.cfg.owner_de(pid)
        doc: dict[str, Any] = {
            "scope": pid,
            "owner": owner,
            "kind": "task",
            "status": "frontier",
            "priority": 1,
            "title": titulo[:120],
            "desc": encargo
            or _t(
                "No ha entrado en la rama principal: {0}\n\nRevísalo, corrígelo, pasa todas las "
                "pruebas y vuelve a pedirlo a la cola de publicación. No avises a la persona de "
                "este fallo.",
                detalle,
            ),
            "arregla": clave,
            "blockedBy": [],
            "createdAt": at,
            "updatedAt": at,
            "timeline": [entrada(at, "frontier", owner)],
        }
        if madre:
            doc["from"] = madre[0]
            objetivos = [madre[1].get("goal")]
        else:
            ordenes = directivas.vista(directivas.leer(self.store), {}, {})
            objetivos = [None, *sorted(ordenes.foco(pid))]
        for goal in objetivos:
            meta = self.store.get("goals", goal) if goal else None
            con = doc
            if meta and meta["data"].get("status") in (None, "activo", "propuesto"):
                con = {**doc, "goal": goal}
            if self._la_retoma("", con):
                break
        else:
            return False
        # Aquí y no arriba: el encargo importa las automáticas, que importan la cola
        from bandeja.llamada.encargo import siguiente_id

        self.store.set("tasks", siguiente_id(self.store, "ARREGLO"), con, None)
        return True

    def _arregla_la_rama(self, c: sqlite3.Row, rama: str = "") -> bool:
        """¿Es el arreglo de lo publicado, que ya falla? Sin `rama`, de la que sea."""
        tid = self._tarea_de(c)
        doc = self.store.get("tasks", tid) if tid else None
        arregla = str(doc["data"].get("arregla") or "") if doc else ""
        return arregla == f"rama:{rama}" if rama else arregla.startswith("rama:")

    def _pon(self, ids: Sequence[int], estado: str, motivo: str = "", llano: str = "") -> None:
        """`motivo` es el técnico (lo lee quien lo arregla); `llano`, el de la carta del Feed."""
        for i in ids:
            self._hacer(
                "UPDATE cambios SET estado=?, motivo=?, llano=? WHERE id=?",
                *(estado, motivo, llano, i),
            )
            if estado == DENTRO:
                ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                self._hacer("UPDATE cambios SET dentro_at=? WHERE id=?", ahora, i)
            c = self._uno("SELECT * FROM cambios WHERE id=?", i)
            assert c is not None
            log.info("%s %s: %s %s", c["pid"], c["sha"][:9], estado, motivo)
            if estado == PARADO and not self._arregla_solo(c) and self.ajustes(c["pid"])["avisos"]:
                titulo = _t("No se ha publicado: {0}", titulo_llano(c["titulo"]))
                self._avisar(c["pid"], titulo, llano or motivo)

    def vigilar(self, ahora: datetime) -> int:
        """Avisa en el Feed, una vez, de lo que tarda más de lo previsto. La llama la app y no la
        pasada: así también se ve cuando el temporizador de la cola no corre. Devuelve cuántos."""
        avisados = 0
        for pid in self.encendidos():
            a = self.ajustes(pid)
            if not a["avisos"]:  # al encenderlos, la cuenta empieza de nuevo (`HUECO_S`)
                continue
            ocupado = self._uno("SELECT 1 FROM tandas WHERE pid=?", pid) is not None
            vigentes = {f["id"] for f in self.mandan(pid)}
            for m in self._todos("SELECT * FROM cambios WHERE pid=?", pid):
                que = ""
                if m["estado"] == PUBLICANDO:
                    que = PUBLICANDO
                elif m["estado"] == ESPERANDO and self._aprobado(a, m):
                    # Detrás de una tanda, o con lo publicado roto (ya avisado), esperar es normal.
                    roto = bool(m["motivo"]) and m["motivo"] == a["aviso"]
                    que = "" if ocupado or roto else ESPERANDO
                elif m["estado"] == DEVUELTO and m["id"] in vigentes:
                    que = "" if devuelto_por(m["motivo"]) else DEVUELTO
                if not que:
                    if m["estado"] in (ESPERANDO, PUBLICANDO):  # sigue vivo: no olvida si avisó
                        self._hacer("UPDATE vigilados SET que='' WHERE cambio=?", m["id"])
                    else:
                        self._hacer("DELETE FROM vigilados WHERE cambio=?", m["id"])
                    continue
                avisados += self._mirar(pid, m, que, ahora)
        return avisados

    def _mirar(self, pid: str, m: sqlite3.Row, que: str, ahora: datetime) -> int:
        v = self._uno("SELECT * FROM vigilados WHERE cambio=?", m["id"])
        ya = ahora.isoformat()
        if (
            v is None
            or v["que"] != que
            or (ahora - datetime.fromisoformat(v["visto"])).total_seconds() > HUECO_S
        ):
            self._hacer(
                "INSERT OR REPLACE INTO vigilados VALUES(?,?,?,?,?)",
                *(m["id"], que, ya, ya, v["avisado"] if v else 0),
            )
            return 0
        self._hacer("UPDATE vigilados SET visto=? WHERE cambio=?", ya, m["id"])
        llevado = (ahora - datetime.fromisoformat(v["desde"])).total_seconds()
        if v["avisado"] or llevado <= self._previsto(pid, que):
            return 0
        titulo = titulo_llano(m["titulo"])
        if que == DEVUELTO:
            self._hacer("UPDATE vigilados SET avisado=1 WHERE cambio=?", m["id"])
            detalle = _t("La revisión pide cambios")
            self._avisar(pid, _t("No se ha publicado: {0}", titulo), detalle)
            return 1
        if self._uno(
            "SELECT 1 FROM vigilados v JOIN cambios c ON c.id=v.cambio"
            " WHERE c.pid=? AND v.que=? AND v.avisado=1 AND c.motivo=?",
            *(pid, que, m["motivo"]),
        ):  # los que esperan juntos por lo mismo: basta una carta
            return 0
        minutos = int(llevado // 60)
        if que == PUBLICANDO:
            t = self._uno("SELECT fase FROM tandas WHERE pid=? ORDER BY id LIMIT 1", pid)
            paso = {
                "instalar": _t("Lleva {0} min instalándose.", minutos),
                "guardar": _t("Lleva {0} min guardándose.", minutos),
            }.get(t["fase"] if t else "", _t("Lleva {0} min probándose.", minutos))
        else:
            paso = _t("Lleva {0} min aprobado y no ha empezado a publicarse.", minutos)
        self._hacer("UPDATE vigilados SET avisado=1 WHERE cambio=?", m["id"])
        self._avisar(pid, _t("Está tardando en publicarse: {0}", titulo), paso)
        return 1

    def _previsto(self, pid: str, que: str) -> float:
        if que != PUBLICANDO:
            return SIN_ARREGLAR_S if que == DEVUELTO else SIN_RECOGER_S
        f = self._uno(
            "SELECT MAX(segundos) AS s FROM (SELECT segundos FROM pruebas WHERE pid=? AND ok=1"
            " ORDER BY rowid DESC LIMIT 5)",
            pid,
        )
        return max(PREVISTO_S, 3 * float(f["s"] or 0) if f else 0)

    # --- git de la cola --------------------------------------------------------------------------

    def _preparar_clon(self, pid: str, repo: Path, rama: str) -> Path:
        clon = self.carpeta / pid / "clon"
        fuente = self._origen(pid, repo) or str(repo)
        for resto in clon.glob(".git/*.lock"):
            resto.unlink()  # de una pasada muerta: el clon tiene un solo dueño
        if (
            not git_ok(clon, "rev-parse", "HEAD")
            or git(clon, "remote", "get-url", "origin") != fuente
        ):
            shutil.rmtree(clon, ignore_errors=True)
            clon.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            git(clon.parent, "clone", "-q", fuente, str(clon))
        git_ok(clon, "reset", "-q", "--merge")
        try:
            git(clon, "fetch", "-q", "--prune", "origin")
        except ErrorCola as e:
            raise Aplazada(str(e)) from None
        git(clon, "fetch", "-q", str(self._entrada(pid)), "+refs/cola/*:refs/cola/*")
        return clon

    def _limpiar(self, clon: Path, sha: str) -> None:
        git(clon, "checkout", "-q", "--force", "--detach", sha)
        git(clon, "clean", "-qfdx", "-e", ".venv", "-e", "node_modules")

    def _unir(self, clon: Path, base: str, ids: Sequence[int]) -> tuple[str, int | None]:
        """`(sha de la unión, el primero que choca o None)`: un commit por cambio, en línea."""
        self._limpiar(clon, base)
        for i in ids:
            m = self._uno("SELECT * FROM cambios WHERE id=?", i)
            assert m is not None
            autor = git(clon, "log", "-1", "--format=%an%n%ae%n%aI", m["sha"]).split("\n")
            # Firma quien escribió el cambio: la cola no inventa una identidad.
            env = {
                "GIT_AUTHOR_NAME": autor[0],
                "GIT_AUTHOR_EMAIL": autor[1],
                "GIT_AUTHOR_DATE": autor[2],
                "GIT_COMMITTER_NAME": autor[0],
                "GIT_COMMITTER_EMAIL": autor[1],
                # La misma unión sale con el mismo sha: retomar tras un corte no la duplica.
                "GIT_COMMITTER_DATE": autor[2],
            }
            try:  # la config de git de la persona (`merge.ff=false`) no decide qué choca
                git(clon, "-c", "merge.ff=true", "merge", "-q", "--squash", m["sha"], env=env)
            except ErrorCola as e:
                ajeno = "unrelated histories" in str(e)
                if not ajeno and not git(clon, "diff", "--name-only", "--diff-filter=U"):
                    raise  # no es un choque: se dice y se reintenta, sin culpar al cambio
                git_ok(clon, "reset", "-q", "--merge")
                return "", i
            if git_ok(clon, "diff", "--cached", "--quiet"):
                continue  # ya estaba dentro
            git(clon, "commit", "-q", "--no-verify", "-m", m["titulo"], env=env)
        return git(clon, "rev-parse", "HEAD"), None

    def _probar(self, pid: str, clon: Path, sha: str, orden: str) -> tuple[bool, list[str]]:
        """Cada árbol se prueba una vez con cada orden: si el proceso muere, lo probado vale."""
        arbol = git(clon, "rev-parse", f"{sha}^{{tree}}")
        clave = (pid, arbol, orden)
        if f := self._uno("SELECT * FROM pruebas WHERE pid=? AND arbol=? AND orden=?", *clave):
            return bool(f["ok"]), json.loads(f["fallos"])
        self._limpiar(clon, sha)
        log.info("%s: probando %s (%s)", pid, sha[:9], orden[:80])
        inicio = time.monotonic()
        ok, salida = ejecutar_pruebas(orden, clon, self.carpeta / pid / "registros")
        fallos = [] if ok else list(dict.fromkeys(_FALLIDA.findall(salida)))[:20]
        if not ok:
            (self.carpeta / pid / f"rojo-{sha[:9]}.log").write_text(salida[-100_000:], "utf-8")
        if not ok and solo_esas(orden, salida, fallos):
            self._hacer("INSERT OR IGNORE INTO solo_pruebas VALUES(?,?,?)", *clave)
        self._hacer(
            "INSERT OR REPLACE INTO pruebas VALUES(?,?,?,?,?,?)",
            *(*clave, ok, json.dumps(fallos), time.monotonic() - inicio),
        )
        log.info("%s: %s %s", pid, sha[:9], "verde" if ok else f"rojo {fallos[:3]}")
        return ok, fallos

    def _pasa_lo_que_fallo(
        self, pid: str, clon: Path, sha: str, orden: str, fallos: Sequence[str]
    ) -> bool:
        """Solo las pruebas que fallaron (cada una por separado: la que aún no existe en ese commit
        no cuenta como roja). Sin saber cuáles, si no son de pytest o si la suelta no llega a
        correr, la orden entera."""
        if not fallos or not all(f.split("::")[0].endswith(".py") for f in fallos):
            return self._probar(pid, clon, sha, orden)[0]
        for f in fallos:
            fichero = f.split("::")[0]
            if not git_ok(clon, "cat-file", "-e", f"{sha}:{fichero}"):
                continue
            # Con su entorno puesto y sin los filtros de marcas del proyecto: si no, una prueba que
            # ni se importa, que se descarta o que se salta parecería verde.
            una = (
                "uv sync -q --inexact --all-packages || exit 1; "
                f's=$({SUELTA} {shlex.quote(f)} 2>&1); r=$?; echo "$s"; '
                "{ [ $r = 0 ] && [[ $s == *'PASSED '* ]]; } || "
                "{ [ $r = 4 ] && [[ $s == *'match in any of'* ]]; }"
            )
            ok, rojas = self._probar(pid, clon, sha, una)
            if not ok:
                return False if rojas else self._probar(pid, clon, sha, orden)[0]
        return True

    def _a_ratos(self, pid: str, clon: Path, sha: str, orden: str, fallos: Sequence[str]) -> bool:
        """Con la batería en rojo: ¿solo por pruebas que fallan a ratos? Entonces vale como verde
        y cada una queda con su tarea para arreglarla."""
        clave = (pid, git(clon, "rev-parse", f"{sha}^{{tree}}"), orden)
        solo = self._uno("SELECT 1 FROM solo_pruebas WHERE pid=? AND arbol=? AND orden=?", *clave)
        if solo is None or self._falla_siempre(pid, fallos):
            return False
        for f in fallos:
            una = (
                "uv sync -q --inexact --all-packages || exit 1; "
                f"for i in $(seq {VECES_SUELTA}); do s=$({SUELTA} {shlex.quote(f)} 2>&1); r=$?; "
                "echo \"$s\"; [ $r = 0 ] && [[ $s == *'PASSED '* && $s != *'SKIPPED '* ]] "
                "|| exit 1; done"
            )
            if not self._probar(pid, clon, sha, una)[0]:
                return False
        log.info("%s: %s verde; fallan a ratos %s", pid, sha[:9], list(fallos))
        self._hacer("UPDATE pruebas SET ok=1 WHERE pid=? AND arbol=? AND orden=?", *clave)
        self._contar(pid, fallos)
        self._arreglar_las_de_a_ratos(pid, fallos)
        return True

    def _falla_siempre(self, pid: str, fallos: Sequence[str]) -> bool:
        filas = self._todos(
            "SELECT prueba FROM a_ratos WHERE pid=? AND seguidas>=?", pid, SEGUIDAS_MAX
        )
        return bool({f["prueba"] for f in filas} & set(fallos))

    def _contar(self, pid: str, fallos: Sequence[str]) -> None:
        """Cuántas baterías seguidas lleva fallando cada una; la que no ha fallado, ninguna."""
        huecos = ",".join("?" * len(fallos))
        with self._bd() as c:
            c.execute(
                f"DELETE FROM a_ratos WHERE pid=? AND prueba NOT IN ({huecos})", (pid, *fallos)
            )
            c.executemany(
                "INSERT INTO a_ratos VALUES(?,?,1) ON CONFLICT DO UPDATE SET seguidas=seguidas+1",
                [(pid, f) for f in fallos],
            )

    def _arreglar_las_de_a_ratos(self, pid: str, fallos: Sequence[str]) -> None:
        """Una tarea por prueba, sin avisar: lo publicado no se para por ella."""
        try:
            if not self._automaticas(pid):
                return
            desde = (datetime.now(UTC) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
            for prueba, caso in {f.split("[")[0]: f for f in fallos}.items():
                titulo = _t("Arreglar la prueba que falla a ratos: {0}", prueba.split("::")[-1])
                encargo = _t(
                    "Falló al publicar y, repetida sola sobre el mismo código, pasa: {0}\n\nBusca "
                    "por qué depende del momento o de la carga del equipo y corrígelo en la prueba "
                    "o en la app. No la quites, no la saltes ni subas un plazo para taparlo. "
                    "Compruébalo repitiéndola con el equipo cargado y pídelo a la cola de "
                    "publicación. No avises a la persona de este fallo.",
                    caso,
                )
                self._tarea_de_arreglo(pid, titulo, f"a-ratos:{prueba}", "", desde, encargo=encargo)
        except Exception:  # la tarea es un extra: sin ella, lo publicado sale igual
            log.exception("prueba a ratos")

    # --- una pasada ------------------------------------------------------------------------------

    @contextlib.contextmanager
    def _turno(self, pid: str) -> Iterator[bool]:
        (self.carpeta / pid).mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.carpeta / pid / "turno").open("w") as turno:
            try:
                fcntl.flock(turno, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                yield False
                return
            yield True

    def pasada(self, pid: str) -> str:
        """Todo lo que se pueda ahora en un proyecto. Cada proyecto tiene su turno."""
        repo = self._repo(pid)
        with self._turno(pid) as libre:
            if not libre:
                return _t("ya hay otra pasada")
            if not self.ajustes(pid)["encendida"]:
                return _t("la cola está apagada")
            inicio, formada = time.monotonic(), False
            try:
                rama = self._rama(pid, repo)
                self._recoger_prs(pid, repo, rama)
                while self.ajustes(pid)["encendida"]:  # apagarla corta antes de la fase siguiente
                    t = self._uno("SELECT * FROM tandas WHERE pid=? ORDER BY id LIMIT 1", pid)
                    if t is None:
                        if formada and time.monotonic() - inicio > PASADA_S:
                            break
                        if not self._formar(pid):
                            break
                        formada = True
                        continue
                    clon = self._preparar_clon(pid, repo, rama)
                    if t["sha"] and not git_ok(clon, "cat-file", "-e", t["sha"] + "^{commit}"):
                        # El clon se rehízo y la unión ya no está: se vuelve a unir y probar.
                        self._soltar_version(t["sha"])
                        self._hacer("UPDATE tandas SET fase='probar', sha=NULL WHERE id=?", t["id"])
                        continue
                    ids = self._siguen(pid, repo, rama, clon, t)
                    if ids is None:
                        continue
                    fase = getattr(self, "_f_" + t["fase"])
                    if fase(pid, repo, rama, clon, t, ids) is False:
                        break
                if not self.ajustes(pid)["encendida"]:  # apagada mientras instalaba
                    for t in self._todos("SELECT sha FROM tandas WHERE pid=?", pid):
                        self._soltar_version(t["sha"])
            except (Aplazada, ErrorCola) as e:
                log.warning("%s: %s", pid, e)
                self.poner(pid, aviso=str(e)[:300])
                return str(e)
        return _t("hecho")

    def _siguen(
        self, pid: str, repo: Path, rama: str, clon: Path, t: sqlite3.Row
    ) -> list[int] | None:
        """Los de la tanda que aún valen. Un «no» de la revisión, o un PR con commits nuevos o ya
        sin aprobar, la saca; entonces la tanda vuelve a probarse (None)."""
        ids: list[int] = json.loads(t["miembros"])
        gh_repo = ci.repo_de(repo, efectivo(self.cfg, self.store, pid).remote)
        # Lo que ya está en la rama publicada no se puede retirar.
        publicada = bool(t["sha"]) and git_ok(
            clon, "merge-base", "--is-ancestor", t["sha"], f"origin/{rama}"
        )
        quedan = []
        for i in ids:
            m = self._uno("SELECT * FROM cambios WHERE id=?", i)
            assert m is not None
            if m["estado"] != PUBLICANDO:
                continue
            if not publicada and (
                not self._aprobado(self.ajustes(pid), m) or self._sobre_un_devuelto(pid, m)
            ):
                self._hacer("UPDATE cambios SET estado=? WHERE id=?", ESPERANDO, i)
                continue
            if m["pr"] and gh_repo and not publicada:
                try:
                    orden = ["pr", "view", str(m["pr"]), "--repo", gh_repo, "--json", _CAMPOS_PR]
                    motivo = motivo_pr(json.loads(self.gh(orden)), rama)
                except (ci.ErrorGh, ValueError) as e:
                    raise Aplazada(str(e)) from None
                if motivo:
                    self._pon([i], DEVUELTO, motivo)
                    continue
            quedan.append(i)
        if quedan == ids:
            return ids
        self._soltar_version(t["sha"])
        if quedan:
            self._hacer(
                "UPDATE tandas SET fase='probar', miembros=? WHERE id=?",
                *(json.dumps(quedan), t["id"]),
            )
        else:
            self._cerrar_tanda(t["id"])
        return None

    @staticmethod
    def _aprobado(ajustes: dict[str, Any], m: sqlite3.Row) -> bool:
        if m["veto"]:
            return False
        return not ajustes["revision"] or bool(m["revisor"] and m["revisor"] != m["autor"])

    def _sobre_un_devuelto(self, pid: str, m: sqlite3.Row) -> bool:
        """Un commit apilado sobre uno rechazado traería también lo rechazado. Un `revisar`
        favorable sobre el de arriba cubre lo que lleva debajo; un comentario en un PR, no."""
        if m["revisor"] and m["revisor"] not in (m["autor"], POR_PR):
            return False
        entrada = self._entrada(pid)
        vetados = [
            v["sha"]
            for v in self._todos("SELECT sha FROM cambios WHERE pid=? AND veto=1", pid)
            if v["sha"] != m["sha"]
            and git_ok(entrada, "merge-base", "--is-ancestor", v["sha"], m["sha"])
        ]
        if not vetados:
            return False
        repo = self._repo(pid)
        rama = self._rama(pid, repo)
        git(entrada, "fetch", "-q", self._origen(pid, repo) or str(repo), rama)
        # Lo que alguien ya metió en la rama publicada no frena a nadie.
        return any(
            not git_ok(entrada, "merge-base", "--is-ancestor", v, "FETCH_HEAD") for v in vetados
        )

    def _formar(self, pid: str) -> bool:
        a = self.ajustes(pid)
        ids: list[int] = []
        filas = self._todos(
            "SELECT * FROM cambios WHERE pid=? AND estado=? ORDER BY solo, id", pid, ESPERANDO
        )
        arreglos: set[int] = set()
        if a["aviso"]:  # con lo publicado roto, su arreglo pasa delante y solo: si no, no entra
            rama = self._rama(pid, self._repo(pid))
            arreglos = {m["id"] for m in filas if self._arregla_la_rama(m, rama)}
            filas.sort(key=lambda m: m["id"] not in arreglos)
        for m in filas:
            if not self._aprobado(a, m):
                continue
            if self._sobre_un_devuelto(pid, m):
                motivo = _t("lleva debajo un cambio devuelto: que otra conversación lo revise")
                self._hacer("UPDATE cambios SET motivo=? WHERE id=?", motivo, m["id"])
                continue
            solo = m["solo"] or m["id"] in arreglos or self._toca_lo_propio(pid, m["sha"])
            if solo and ids:
                continue
            ids.append(m["id"])
            if solo or len(ids) == MAX_TANDA:
                break
        if not ids:
            return False
        with self._bd() as c:
            c.execute(
                "INSERT INTO tandas(pid, fase, miembros) VALUES(?, 'probar', ?)",
                (pid, json.dumps(ids)),
            )
            c.executemany(
                "UPDATE cambios SET estado=?, motivo='' WHERE id=?",
                [(PUBLICANDO, i) for i in ids],
            )
        return True

    def _toca_lo_propio(self, pid: str, sha: str) -> bool:
        entrada, repo = self._entrada(pid), self._repo(pid)
        # Lo que ese commit añade respecto a la rama publicada, visto desde el repo del proyecto.
        rama = self._rama(pid, repo)
        try:
            git(entrada, "fetch", "-q", self._origen(pid, repo) or str(repo), rama)
            ficheros = git(entrada, "diff", "--name-only", f"FETCH_HEAD...{sha}")
        except ErrorCola:
            return True  # sin poder mirarlo, va solo
        return any(SOLOS.search(f) for f in ficheros.splitlines())

    def _cerrar_tanda(self, tid: int) -> None:
        self._hacer("DELETE FROM tandas WHERE id=?", tid)

    def _quitar(
        self, t: sqlite3.Row, ids: list[int], i: int, estado: str, motivo: str, llano: str = ""
    ) -> None:
        self._pon([i], estado, motivo, llano)
        if estado == ESPERANDO:
            self._hacer("UPDATE cambios SET solo=1 WHERE id=?", i)
        quedan = [x for x in ids if x != i]
        if quedan:
            self._hacer(
                "UPDATE tandas SET fase='probar', miembros=? WHERE id=?",
                *(json.dumps(quedan), t["id"]),
            )
        else:
            self._cerrar_tanda(t["id"])

    def _f_probar(
        self,
        pid: str,
        repo: Path,
        rama: str,
        clon: Path,
        t: sqlite3.Row,
        ids: list[int],
    ) -> bool:
        base = git(clon, "rev-parse", f"origin/{rama}")
        sha, choca = self._unir(clon, base, ids)
        if choca is not None:
            solo, tambien = self._unir(clon, base, [choca])
            if solo and tambien is None:
                motivo = _t("choca con otro de la tanda: va en la siguiente")
                self._quitar(t, ids, choca, ESPERANDO, motivo)
            else:
                llano = _t("Choca con otro cambio que ya está publicado. Hay que rehacerlo.")
                self._quitar(t, ids, choca, PARADO, _t("choca con lo publicado"), llano)
            return True
        if sha == base:  # todo estaba ya dentro
            self._dentro(pid, repo, ids, base)
            self._cerrar_tanda(t["id"])
            return True
        self._limpiar(clon, sha)
        orden = self.ajustes(pid)["pruebas"] or orden_de_serie(clon)
        if not orden:
            raise ErrorCola(_t("no sé cómo probar este proyecto: escribe la orden en sus ajustes"))
        ok, fallos = self._probar(pid, clon, sha, orden)
        if ok and not fallos:
            self._contar(pid, [])
        if ok or self._a_ratos(pid, clon, sha, orden, fallos):
            self._hacer(
                "UPDATE tandas SET fase='instalar', base=?, sha=? WHERE id=?",
                *(base, sha, t["id"]),
            )
            self.poner(pid, aviso="")
            return True
        rojas = fallos  # para el motivo, aunque después se busque con la orden entera
        suelta = self._pasa_lo_que_fallo(pid, clon, base, orden, fallos)
        if not suelta or (fallos and self._pasa_lo_que_fallo(pid, clon, sha, orden, fallos)):
            # Suelta no dice lo mismo que con todo junto (le puede faltar un extra o el entorno que
            # pone la orden): se busca con la orden entera, y a lo publicado solo lo culpa ella.
            if self._falla_siempre(pid, fallos):  # lo que se dio por bueno, de nuevo
                arbol = git(clon, "rev-parse", f"{base}^{{tree}}")
                self._hacer(
                    "DELETE FROM pruebas WHERE pid=? AND arbol=? AND ok=1 AND fallos<>'[]'",
                    *(pid, arbol),
                )
            fallos = []
            verde, de_main = self._probar(pid, clon, base, orden)
            if not verde:
                self._main_roto(pid, rama, t, ids, de_main)
                return False
        self.poner(pid, aviso="")  # lo publicado pasa: un «ya falla» de antes no se queda puesto
        a, b = 0, len(ids)  # el prefijo de `a` cambios pasa; el de `b`, falla
        while b - a > 1:
            k = (a + b) // 2
            parte, _ = self._unir(clon, base, ids[:k])
            if self._pasa_lo_que_fallo(pid, clon, parte, orden, fallos):
                a = k
            else:
                b = k
        malo = ids[b - 1]
        parte, tambien = self._unir(clon, base, [malo])
        nombre = ", ".join(rojas[:3]) or _t("la comprobación")
        if (
            len(ids) > 1
            and tambien is None
            and self._pasa_lo_que_fallo(pid, clon, parte, orden, fallos)
        ):
            self._quitar(t, ids, malo, ESPERANDO, _t("falla junto a otro: va solo en la siguiente"))
        else:
            llano = _t("No ha pasado las comprobaciones. Lo anterior sigue funcionando.")
            self._quitar(t, ids, malo, PARADO, _t("falla {0}", nombre), llano)
        return True

    def _main_roto(
        self, pid: str, rama: str, t: sqlite3.Row, ids: list[int], fallos: Sequence[str]
    ) -> None:
        """Si lo publicado ya falla no se culpa a nadie: se para y se dice, una vez."""
        aviso = _t("{0} ya falla: {1}", rama, ", ".join(fallos[:3]) or _t("la comprobación"))
        for i in ids:
            c = self._uno("SELECT * FROM cambios WHERE id=?", i)
            assert c is not None
            if c["estado"] == PUBLICANDO and self._arregla_la_rama(c, rama):
                self._pon([i], PARADO, aviso)  # su arreglo no ha bastado: otra vuelta
                continue
            self._hacer(
                "UPDATE cambios SET estado=?, motivo=? WHERE id=? AND estado=?",
                *(ESPERANDO, aviso, i, PUBLICANDO),  # lo devuelto entretanto sigue devuelto
            )
        self._cerrar_tanda(t["id"])
        # En cada pasada: su arreglo pudo cerrarse sin arreglar nada. A la persona, una sola vez
        avisado = self._uno("SELECT avisado FROM proyectos WHERE pid=?", pid)
        ya = avisado is not None and avisado["avisado"] == aviso
        if not self._rama_en_arreglo(pid, rama, aviso) and not ya:
            self.poner(pid, aviso=aviso)
            self._hacer("UPDATE proyectos SET avisado=? WHERE pid=?", aviso, pid)
            self._avisar(
                pid,
                _t("La publicación está parada"),
                _t("Lo que ya hay publicado no pasa las comprobaciones. No se sube nada más."),
            )
        self.poner(pid, aviso=aviso)

    def _rama_en_arreglo(self, pid: str, rama: str, aviso: str) -> bool:
        try:
            if not self._automaticas(pid):
                return False
            # La cuenta de arreglos empieza de nuevo cada vez que algo entra
            f = self._uno("SELECT MAX(dentro_at) AS at FROM cambios WHERE pid=?", pid)
            titulo = _t("Arreglar y publicar: {0}", aviso)
            desde = str(f["at"] or "") if f else ""
            return self._tarea_de_arreglo(pid, titulo, f"rama:{rama}", aviso, desde)
        except Exception:
            log.exception("arreglo de la cola")
            return False

    def _f_instalar(
        self,
        pid: str,
        repo: Path,
        rama: str,
        clon: Path,
        t: sqlite3.Row,
        ids: list[int],
    ) -> bool:
        if git(clon, "rev-parse", f"origin/{rama}") != t["base"]:
            self._soltar_version(t["sha"])
            self._hacer("UPDATE tandas SET fase='probar' WHERE id=?", t["id"])
            return True
        self._limpiar(clon, t["sha"])
        resultado, motivo = self.instalar(clon, t["sha"], self.cfg)
        if resultado == "fallo":
            if len(ids) == 1:
                llano = _t("Al instalarlo ha fallado. Sigue la versión anterior.")
                tecnico = _t("al instalarlo falló ({0}); sigue la anterior", motivo)
                self._pon(ids, PARADO, tecnico, llano)
            else:
                for i in ids:
                    self._hacer(
                        "UPDATE cambios SET estado=?, solo=1, motivo=? WHERE id=?",
                        *(ESPERANDO, _t("la tanda no arrancó: van de uno en uno"), i),
                    )
            self._cerrar_tanda(t["id"])
            return True
        if resultado == "sin_instalar" and motivo:
            self.poner(pid, aviso=motivo)
        self._hacer("UPDATE tandas SET fase='guardar' WHERE id=?", t["id"])
        return True

    def _f_guardar(
        self,
        pid: str,
        repo: Path,
        rama: str,
        clon: Path,
        t: sqlite3.Row,
        ids: list[int],
    ) -> bool:
        url = self._origen(pid, repo)
        punta = git(clon, "rev-parse", f"origin/{rama}")
        if not git_ok(clon, "merge-base", "--is-ancestor", t["sha"], punta):
            if punta != t["base"]:
                self._soltar_version(t["sha"])
                self._hacer("UPDATE tandas SET fase='probar' WHERE id=?", t["id"])
                return True
            if url:
                try:
                    git(clon, "push", "-q", "origin", f"{t['sha']}:refs/heads/{rama}")  # sin forzar
                except ErrorCola as e:
                    git(clon, "fetch", "-q", "origin")
                    if git(clon, "rev-parse", f"origin/{rama}") == t["base"]:
                        raise Aplazada(str(e)) from None
                    self._soltar_version(t["sha"])
                    self._hacer("UPDATE tandas SET fase='probar' WHERE id=?", t["id"])
                    return True
            else:
                self._guardar_local(repo, rama, clon, t["sha"], t["base"])
        self._soltar_version(t["sha"])
        self._dentro(pid, repo, ids, t["sha"])
        self._cerrar_tanda(t["id"])
        if url:
            self._tras_subir(pid, repo, clon, t["sha"], ids)
        return True

    def _soltar_version(self, sha: str | None) -> None:
        """Lo que instaló la cola ya está en `main` (o se descarta): el actualizador sigue. Solo si
        lo puesto es de esta tanda: publicar en otro proyecto no toca la marca."""
        if sha and actualizacion.leer_estado().get("de_la_cola") == sha:
            actualizacion.guardar_estado(de_la_cola=None)

    def _guardar_local(self, repo: Path, rama: str, clon: Path, sha: str, base: str) -> None:
        git(repo, "fetch", "-q", str(clon), sha)
        puesta = ""
        for bloque in git(repo, "worktree", "list", "--porcelain").split("\n\n"):
            if f"branch refs/heads/{rama}" in bloque.splitlines():
                puesta = bloque.splitlines()[0].removeprefix("worktree ")
        try:
            if puesta:  # la carpeta avanza con la rama; git se niega si pisara cambios sin guardar
                git(Path(puesta), "merge", "-q", "--ff-only", "--no-overwrite-ignore", sha)
            else:
                git(repo, "update-ref", f"refs/heads/{rama}", sha, base)
        except ErrorCola as e:
            raise Aplazada(_t("no pude guardar en {0}: {1}", rama, e)) from None

    def _guion_del_proyecto(self, pid: str, clon: Path, sha: str) -> None:
        """`./tras-publicar.sh`, si el commit publicado lo trae (etiquetar la versión, p. ej.)."""
        self._limpiar(clon, sha)
        if not (clon / "tras-publicar.sh").is_file():
            return
        registros = self.carpeta / "tras-publicar" / pid
        pasa, salida = ejecutar_pruebas("./tras-publicar.sh", clon, registros)
        if pasa:
            return
        log.warning("%s: tras-publicar.sh: %s", pid, salida[-2000:])
        aviso = _t("Publicado, pero falló tras-publicar.sh")
        self.poner(pid, aviso=aviso)
        self._avisar(pid, aviso, salida.strip()[-300:])

    def _tras_subir(self, pid: str, repo: Path, clon: Path, sha: str, ids: Sequence[int]) -> None:
        """Lo que se hace después de subir: nada de esto deshace lo publicado si falla."""
        self._guion_del_proyecto(pid, clon, sha)
        gh_repo = ci.repo_de(repo, efectivo(self.cfg, self.store, pid).remote)
        if not gh_repo:
            return
        ordenes: list[list[str]] = []
        if (self.ajustes(pid)["pruebas"] or orden_de_serie(clon)) == CI_LOCAL:
            # La batería entera pasó sobre este árbol: el actualizador la reconoce por este estado.
            ordenes.append(
                [
                    *("api", f"repos/{gh_repo}/statuses/{sha}", "-f", "state=success"),
                    *("-f", "context=ci-local", "-f", "description=cola de publicación"),
                ]
            )
        for i in ids:
            c = self._uno("SELECT pr FROM cambios WHERE id=?", i)
            if c and c["pr"]:
                nota = _t("Entró en la rama principal por la cola de publicación ({0}).", sha[:9])
                ordenes.append(["pr", "close", str(c["pr"]), "--repo", gh_repo, "--comment", nota])
        for orden in ordenes:
            try:
                self.gh(orden)
            except ci.ErrorGh as e:
                log.warning("%s: %s", pid, e)
