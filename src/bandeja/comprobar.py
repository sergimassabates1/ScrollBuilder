"""Las comprobaciones de un proyecto (estilo, tipos, pruebas, construir) en este equipo, sin GitHub.

`pasos_de` mira qué tiene el proyecto (Python con uv, Node) y dice qué correr. `Comprobador` lo
corre sobre una copia limpia de lo guardado (el commit de la carpeta o, sin git, sus ficheros), de
proyecto en proyecto, con poca prioridad y sin las claves del proceso. La carpeta del proyecto no se
toca. No es un aislamiento: los pasos son código del proyecto y corren con el usuario de siempre.
Lo que un paso deje suelto se para al acabar; en macOS, solo si sigue en su grupo de procesos.

El resultado y la salida quedan en `<datos>/comprobaciones/<proyecto>/`, en este equipo. Se corre
cuando la persona lo pide o, si lo enciende en ese proyecto, al cambiar el commit de su carpeta
(`pasada`, desde el planificador).
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import tomllib
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import i18n
from bandeja.config import Config

log = logging.getLogger(__name__)

PLAZO_S = 45 * 60.0  # todos los pasos de una comprobación
SALIDA_MAX = 20 * 1024 * 1024  # un paso que escribe más se corta: no llena el disco
DETALLE_LINEAS = 40
DETALLE_MAX = 6000
COPIA_MAX = 500 * 1024 * 1024  # un proyecto sin git se copia entero: con tope
# Lo que un proyecto sin git no lleva a la copia: dependencias (se instalan ahí) y claves.
FUERA = ("node_modules", ".venv", "venv", "__pycache__", ".next", ".wrangler", ".env", ".env.*")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_NOMBRE = re.compile(r"^[A-Za-z0-9_.-]+")
_SIN_PRUEBAS = "test specified"  # lo que `npm init` deja en `scripts.test`

MARCA = "BANDEJA_COMPROBACION"  # la heredan los procesos de una comprobación
TMP = "sbc-"
ACTIVOS = ("en_cola", "en_marcha")


@dataclass(frozen=True)
class Paso:
    id: str  # preparar, estilo, tipos, pruebas o construir
    orden: tuple[str, ...]


class NoSePuede(Exception):
    """No se puede comprobar; el mensaje se enseña tal cual."""


def nombre_paso(pid: str) -> str:
    return {
        "preparar": i18n.t("Preparar"),
        "estilo": i18n.t("Estilo del código"),
        "tipos": i18n.t("Tipos de datos"),
        "pruebas": i18n.t("Pruebas"),
        "construir": i18n.t("Construir"),
    }.get(pid, pid)


# --- qué se comprueba -----------------------------------------------------------------------------


def _tabla(datos: dict[str, Any], clave: str) -> dict[str, Any]:
    valor = datos.get(clave)
    return valor if isinstance(valor, dict) else {}


def _python(carpeta: Path) -> list[Paso]:
    try:
        datos = tomllib.loads((carpeta / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    grupos = _tabla(datos, "dependency-groups")
    herramientas = _tabla(datos, "tool")
    # Solo lo que `uv sync` instala sin pedirle nada más.
    listas = [
        _tabla(datos, "project").get("dependencies"),
        grupos.get("dev"),
        _tabla(herramientas, "uv").get("dev-dependencies"),
    ]
    tiene = {
        m.group(0).lower()
        for lista in listas
        if isinstance(lista, list)
        for dep in lista
        if isinstance(dep, str) and (m := _NOMBRE.match(dep))
    }
    congelado = ("--frozen",) if (carpeta / "uv.lock").is_file() else ()
    # Un repo con varios paquetes: `uv sync` a secas solo instala el de la raíz
    todos = ("--all-packages",) if "workspace" in _tabla(herramientas, "uv") else ()
    pasos = [Paso("preparar", ("uv", "sync", *congelado, *todos))]
    if "ruff" in tiene:
        pasos.append(Paso("estilo", ("uv", "run", "--no-sync", "ruff", "check", ".")))
    if "mypy" in tiene:
        mypy = _tabla(herramientas, "mypy")
        con_ficheros = any(k in mypy for k in ("files", "packages", "modules"))
        donde = () if con_ficheros else (".",)
        pasos.append(Paso("tipos", ("uv", "run", "--no-sync", "mypy", *donde)))
    if "pytest" in tiene:
        pasos.append(Paso("pruebas", ("uv", "run", "--no-sync", "pytest", "-q")))
    return pasos if len(pasos) > 1 else []


def _node(carpeta: Path) -> list[Paso]:
    try:
        datos = json.loads((carpeta / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    scripts = datos.get("scripts") if isinstance(datos, dict) else None
    if not isinstance(scripts, dict):
        return []

    def hay(fichero: str) -> bool:
        return (carpeta / fichero).is_file()

    gestor: str
    instalar: tuple[str, ...]
    if hay("pnpm-lock.yaml"):
        gestor, instalar = "pnpm", ("install", "--frozen-lockfile")
    elif hay("yarn.lock"):
        gestor, instalar = "yarn", ("install",)
    elif hay("bun.lock") or hay("bun.lockb"):
        gestor, instalar = "bun", ("install",)
    else:
        gestor = "npm"
        instalar = ("ci",) if hay("package-lock.json") else ("install", "--no-audit", "--no-fund")
    pasos = [Paso("preparar", (gestor, *instalar))]
    for pid, nombres in (
        ("estilo", ("lint",)),
        ("tipos", ("typecheck", "type-check")),
        ("pruebas", ("test",)),
        ("construir", ("build",)),
    ):
        for n in nombres:
            if isinstance(scripts.get(n), str) and _SIN_PRUEBAS not in scripts[n]:
                pasos.append(Paso(pid, (gestor, "run", n)))
                break
    return pasos if len(pasos) > 1 else []


def pasos_de(carpeta: Path) -> list[Paso]:
    """Lo que hay que correr en esa carpeta; vacío si no se reconoce nada que comprobar."""
    return [*_python(carpeta), *_node(carpeta)]


# --- la copia -------------------------------------------------------------------------------------


def _git(carpeta: Path, *args: str, plazo: float = 20) -> str | None:
    try:
        r = subprocess.run(
            # Nada de lo que configure el proyecto se ejecuta por mirar su git
            [
                *("git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"),
                *("-C", str(carpeta), *args),
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=plazo,
            check=False,
            env={**_entorno(), "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def commit_de(carpeta: Path) -> str | None:
    """El commit de la carpeta; None si no usa git o aún no tiene ninguno."""
    return _git(carpeta, "rev-parse", "--verify", "HEAD^{commit}")


def huella_de(repo: Path) -> str:
    """La de los ficheros de un proyecto sin git (nombre, tamaño y fecha)."""
    h = hashlib.sha256()
    for raiz, carpetas, ficheros in os.walk(repo):
        carpetas[:] = sorted(c for c in carpetas if not _fuera(c))
        for f in sorted(ficheros):
            with contextlib.suppress(OSError):
                s = os.lstat(ruta := os.path.join(raiz, f))
                h.update(f"{ruta}\0{s.st_size}\0{s.st_mtime_ns}\n".encode("utf-8", "replace"))
    return h.hexdigest()


def _fuera(nombre: str) -> bool:
    return nombre == ".git" or any(fnmatch.fnmatch(nombre, p) for p in FUERA)


def _borrar(carpeta: Path) -> None:
    """También lo que un paso dejó sin permiso de escritura."""
    for raiz, _, _ in os.walk(carpeta):
        with contextlib.suppress(OSError):
            os.chmod(raiz, 0o700)
    shutil.rmtree(carpeta, ignore_errors=True)


def _copiar(repo: Path, destino: Path) -> tuple[Path, str | None]:
    """Copia limpia de lo guardado: `(carpeta del proyecto en la copia, commit)`."""
    commit = commit_de(repo)
    if commit is None:
        total = 0
        for raiz, carpetas, ficheros in os.walk(repo):
            carpetas[:] = [c for c in carpetas if not _fuera(c)]
            for f in ficheros:
                with contextlib.suppress(OSError):
                    total += os.lstat(os.path.join(raiz, f)).st_size
            if total > COPIA_MAX:
                raise NoSePuede(i18n.t("La carpeta del proyecto pesa demasiado para copiarla."))
        try:
            shutil.copytree(
                repo, destino, symlinks=True, ignore=shutil.ignore_patterns(".git", *FUERA)
            )
        except (OSError, shutil.Error) as exc:
            log.warning("comprobar %s: %s", repo, exc)
            raise NoSePuede(i18n.t("No se pudo copiar el proyecto.")) from None
        return destino, None
    raiz_git = _git(repo, "rev-parse", "--show-toplevel")
    dentro = _git(repo, "rev-parse", "--show-prefix")
    hecho = (
        raiz_git is not None
        and dentro is not None
        # `--no-hardlinks`: con enlaces, un paso que cambie su copia cambiaría el git del proyecto
        and _git(
            *(repo, "clone", "-q", "--no-hardlinks", "--no-checkout"),
            *("--origin", "origin", raiz_git, str(destino)),
            plazo=300,
        )
        is not None
        # Un commit que no está en ninguna rama no viene en el clon
        and (
            _git(destino, "cat-file", "-e", commit) is not None
            or _git(destino, "fetch", "-q", raiz_git, commit, plazo=300) is not None
        )
        and _git(destino, "checkout", "-q", "--detach", commit, plazo=300) is not None
        # Sin `origin`: un paso que publique (`git push`) no llega al proyecto
        and _git(destino, "remote", "remove", "origin") is not None
    )
    if not hecho:
        raise NoSePuede(i18n.t("No se pudo copiar el proyecto."))
    carpeta = destino / (dentro or "")
    if not carpeta.is_dir():  # el repo de fuera no la guarda
        raise NoSePuede(i18n.t("El proyecto no tiene nada guardado todavía."))
    return carpeta, commit


# --- correr ---------------------------------------------------------------------------------------


def _entorno() -> dict[str, str]:
    """Solo lo básico: los pasos no heredan las claves que tenga el proceso de la bandeja."""
    quedan = ("HOME", "USER", "LOGNAME", "PATH", "LANG", "LC_ALL", "SHELL", "TZ")
    env = {k: os.environ[k] for k in quedan if os.environ.get(k)}
    env["PATH"] = f"{env.get('PATH', '/usr/bin:/bin')}:{Path.home() / '.local/bin'}"
    return env


def _matar(pgid: int, marca: str) -> None:
    with contextlib.suppress(OSError):
        os.killpg(pgid, signal.SIGKILL)
    _matar_marca(marca)


def _matar_marca(marca: str) -> None:
    if not marca:
        return
    # Lo que se fue a otro grupo (`setsid`) lleva la marca en su entorno
    buscada = f"{MARCA}={marca}".encode()
    for _ in range(3):
        quedan = False
        for p in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError):
                if buscada in (p / "environ").read_bytes().split(b"\0"):
                    os.kill(int(p.name), signal.SIGKILL)
                    quedan = True
        if not quedan:
            return


def correr(
    orden: Sequence[str],
    carpeta: Path,
    env: dict[str, str],
    salida: Path,
    limite: float,
    parar: threading.Event,
) -> str:
    """Corre un paso en su propio grupo y devuelve `pasa`, `falla`, `tiempo`, `salida` o `parada`.
    Al acabar no queda nada suyo vivo (un servidor que dejó una prueba)."""
    if parar.is_set():
        return "parada"
    nice = shutil.which("nice")
    argv = [nice, "-n", "10", *orden] if nice else list(orden)
    with salida.open("ab") as f:
        try:
            p = subprocess.Popen(
                argv,
                cwd=carpeta,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=f,
                stderr=f,
                start_new_session=True,
            )
        except OSError as exc:
            f.write(f"{exc}\n".encode())
            return "falla"
        try:
            while True:
                try:
                    return "pasa" if p.wait(timeout=0.2) == 0 else "falla"
                except subprocess.TimeoutExpired:
                    pass
                if parar.is_set():
                    return "parada"
                if time.monotonic() > limite:
                    return "tiempo"
                if os.fstat(f.fileno()).st_size > SALIDA_MAX:
                    return "salida"
        finally:
            _matar(p.pid, env.get(MARCA, ""))
            p.wait()


def _detalle(salida: Path) -> str:
    """El final de la salida de un paso, para enseñarlo."""
    try:
        with salida.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(f.tell() - 4 * DETALLE_MAX, 0))
            texto = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    lineas = _ANSI.sub("", texto).replace("\r", "\n").rstrip().splitlines()[-DETALLE_LINEAS:]
    return "\n".join(lineas)[-DETALLE_MAX:]


def _iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _escribir(ruta: Path, datos: Any) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ruta)


def _leer(ruta: Path) -> dict[str, Any]:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


class Comprobador:
    """Una comprobación a la vez en todo el equipo; las demás esperan su turno."""

    def __init__(self, cfg: Config, plazo: float = PLAZO_S) -> None:
        self.cfg = cfg
        self.plazo = plazo
        self.base = cfg.data_dir / "comprobaciones"
        self._cerrojo = threading.RLock()
        self._cola: deque[tuple[str, bool]] = deque()
        self._hilo: threading.Thread | None = None
        self._parar: dict[str, threading.Event] = {}
        self._estado: dict[str, dict[str, Any]] = {}
        self._visto: dict[str, str] = {}  # el commit que cada proyecto ya puso solo en la cola
        self._reintento: set[str] = set()  # lo que se repite tras un reinicio
        self._fallos: list[str] = []  # proyectos que fallaron sin que nadie mirara
        # Lo que dejara a medias un proceso anterior
        for resto in self.base.glob("*/copia-*"):
            with contextlib.suppress(OSError, ValueError):
                tmp = Path((resto / "tmp").read_text(encoding="utf-8"))
                # Un paso pudo escribir ahí: solo vale una carpeta como las que se crean aquí
                if tmp.parent == Path(tempfile.gettempdir()) and tmp.name.startswith(TMP):
                    _matar_marca(tmp.name)
                    _borrar(tmp)
            _borrar(resto)

    # --- lo guardado

    def _ruta(self, sid: str) -> Path:
        return self.base / sid / "resultado.json"

    def _ajustes(self) -> dict[str, Any]:
        return _leer(self.base / "ajustes.json")

    def solo(self, sid: str) -> bool:
        return self._ajustes().get(sid) is True

    def poner_solo(self, sid: str, encendido: bool) -> None:
        with self._cerrojo:
            _escribir(self.base / "ajustes.json", {**self._ajustes(), sid: encendido})

    def resultado(self, sid: str) -> dict[str, Any]:
        with self._cerrojo:
            if sid not in self._estado:
                d = _leer(self._ruta(sid))
                if d.get("estado") in ACTIVOS:  # el proceso que lo corría ya no está
                    d["estado"] = "interrumpida"
                    for p in d.get("pasos") or []:
                        if p["estado"] in ("en_marcha", "pendiente"):
                            p["estado"] = "saltado"
                self._estado[sid] = d
            return json.loads(json.dumps(self._estado[sid]))  # type: ignore[no-any-return]

    def _poner(self, sid: str, datos: dict[str, Any]) -> None:
        with self._cerrojo:
            datos["reintento"] = sid in self._reintento
            self._estado[sid] = datos
            try:
                _escribir(self._ruta(sid), datos)
            except OSError:
                log.exception("comprobar: escritura fallida")

    # --- la cola

    def pedir(self, sid: str, sola: bool = False, reintento: bool = False) -> bool:
        """Pone el proyecto en la cola; False si ya estaba o se está comprobando."""
        with self._cerrojo:
            if sid in self._parar:
                return False
            self._parar[sid] = threading.Event()
            self._reintento = {*self._reintento, sid} if reintento else self._reintento - {sid}
            sc = self.cfg.scopes.get(sid)
            commit = commit_de(sc.repo) if sc else None
            self._poner(sid, {"estado": "en_cola", "at": _iso(), "pasos": [], "commit": commit})
            self._cola.append((sid, sola))
            if self._hilo is None:
                self._hilo = threading.Thread(target=self._trabajar, name="comprobar", daemon=True)
                self._hilo.start()
            return True

    def parar(self, sid: str) -> bool:
        with self._cerrojo:
            aviso = self._parar.get(sid)
            if aviso is None:
                return False
            aviso.set()
            en_cola = next((x for x in self._cola if x[0] == sid), None)
            if en_cola:  # aún no había empezado
                self._cola.remove(en_cola)
                self._parar.pop(sid)
                self._poner(sid, {**self._estado[sid], "estado": "parada", "at": _iso()})
            return True

    def _trabajar(self) -> None:
        while True:
            with self._cerrojo:
                if not self._cola:
                    self._hilo = None
                    return
                sid, sola = self._cola.popleft()
                parar = self._parar[sid]
            # Con su commit: sin él, cada reinicio lo daría por nuevo
            commit = self.resultado(sid).get("commit")
            datos: dict[str, Any] = {"estado": "error", "at": _iso(), "pasos": [], "commit": commit}
            try:
                datos = self._comprobar(sid, parar)
            except NoSePuede as exc:
                datos["falta"] = str(exc)
            except Exception:
                log.exception("comprobar: %s", sid)
                datos["falta"] = i18n.t("No se pudo comprobar el proyecto.")
            with self._cerrojo:
                self._poner(sid, datos)
                self._parar.pop(sid, None)
                if sola and datos["estado"] in ("mal", "error"):
                    self._fallos.append(sid)

    def _comprobar(self, sid: str, parar: threading.Event) -> dict[str, Any]:
        sc = self.cfg.scopes.get(sid)
        if sc is None or not sc.repo.is_dir():
            raise NoSePuede(i18n.t("La carpeta del proyecto no está."))
        t0 = time.monotonic()
        limite = t0 + self.plazo
        commit = commit_de(sc.repo)
        datos: dict[str, Any] = {
            "estado": "en_marcha",
            "at": _iso(),
            "pasos": [],
            "commit": commit,
        }
        self._poner(sid, datos)
        casa = self.base / sid
        casa.mkdir(parents=True, exist_ok=True, mode=0o700)
        trabajo = Path(tempfile.mkdtemp(prefix="copia-", dir=casa))
        # Corto: los sockets de las pruebas no admiten rutas de más de 107 letras
        tmp = Path(tempfile.mkdtemp(prefix=TMP))
        (trabajo / "tmp").write_text(str(tmp), encoding="utf-8")  # para limpiarla tras un corte
        try:
            huella = None if commit else huella_de(sc.repo)  # antes de copiar
            carpeta, commit = _copiar(sc.repo, trabajo / "p")
            datos |= {"commit": commit, "huella": huella}
            pasos = pasos_de(carpeta)
            datos["pasos"] = [{"id": p.id, "estado": "pendiente"} for p in pasos]
            if not pasos:
                return {**datos, "estado": "nada", "segundos": 0}
            faltan = sorted(
                {p.orden[0] for p in pasos if not shutil.which(p.orden[0], path=_entorno()["PATH"])}
            )
            if faltan:
                raise NoSePuede(
                    i18n.t("Falta un programa en este ordenador: {0}.").format(", ".join(faltan))
                )
            env = {**_entorno(), "CI": "1", "NO_COLOR": "1", "TMPDIR": str(tmp), MARCA: tmp.name}
            final = "bien"
            sin_preparar = False
            for paso, d in zip(pasos, datos["pasos"], strict=True):
                if paso.id == "preparar":
                    sin_preparar = False  # Python y Node se preparan por separado
                if sin_preparar or final in ("parada", "tiempo"):
                    d["estado"] = "saltado"
                    continue
                d["estado"] = "en_marcha"
                self._poner(sid, datos)
                salida = trabajo / "salida"
                salida.write_bytes(b"")
                t = time.monotonic()
                r = correr(paso.orden, carpeta, env, salida, limite, parar)
                d["segundos"] = round(time.monotonic() - t)
                d["estado"] = r if r in ("pasa", "parada") else "falla"
                if r == "pasa":
                    continue
                if r in ("parada", "tiempo"):
                    final = r
                else:
                    final = "mal"
                    sin_preparar = paso.id == "preparar"
                if r != "parada":
                    d["detalle"] = _detalle(salida)
            # Otro diccionario: `datos` ya se está enseñando, y aún falta borrar la copia
            return {
                **datos,
                **({"falta": i18n.t("Tardó demasiado y se cortó.")} if final == "tiempo" else {}),
                "estado": "mal" if final == "tiempo" else final,
                "at": _iso(),
                "segundos": round(time.monotonic() - t0),
            }
        finally:
            _borrar(trabajo)
            _borrar(tmp)

    # --- sola, y lo que se enseña

    def pasada(self) -> list[str]:
        """Pone en la cola los proyectos encendidos cuyo commit cambió. Devuelve los que fallaron
        solos desde la última vez."""
        for sid in [s for s in list(self._parar) if s not in self.cfg.scopes]:
            self.parar(sid)  # el proyecto se quitó mientras se comprobaba
        for sid, encendido in self._ajustes().items():
            sc = self.cfg.scopes.get(sid)
            if encendido is not True or sc is None or not sc.repo.is_dir():
                continue
            commit = commit_de(sc.repo)
            previo = self.resultado(sid)
            if commit is None or previo.get("estado") in ACTIVOS:
                continue
            # Lo que cortó un reinicio se repite una vez: si es la comprobación lo que tumba el
            # equipo, no vuelve a hacerlo en cada arranque.
            cortada = previo.get("estado") == "interrumpida" and not previo.get("reintento")
            toca = (previo.get("commit") != commit or cortada) and self._visto.get(sid) != commit
            if toca and self.pedir(sid, sola=True, reintento=cortada):
                self._visto[sid] = commit
        with self._cerrojo:
            fallos, self._fallos = self._fallos, []
        return fallos

    def vista(self, sid: str) -> dict[str, Any]:
        d = self.resultado(sid)
        sc = self.cfg.scopes[sid]
        hay = sc.repo.is_dir()
        commit = commit_de(sc.repo) if hay else None
        for p in d.get("pasos") or []:
            p["nombre"] = nombre_paso(p["id"])
        if d.get("commit") and commit:
            cambio = d["commit"] != commit
        elif d.get("huella") and d["estado"] not in ACTIVOS:  # sin git cuando se comprobó
            cambio = commit is not None or (hay and d["huella"] != huella_de(sc.repo))
        else:
            cambio = False
        return {
            "resultado": d or None,
            "solo": self.solo(sid),
            "puede_solo": commit is not None,
            # Lo comprobado ya no es lo que hay
            "cambio": cambio,
            "sin_guardar": commit is not None
            and bool(_git(sc.repo, "status", "--porcelain", "--", ".")),
        }


_vivos: dict[Path, Comprobador] = {}
_crear = threading.Lock()


def de(cfg: Config) -> Comprobador:
    """El de esta instalación: la web y el planificador comparten la cola."""
    clave = cfg.data_dir.resolve()
    with _crear:
        if clave not in _vivos:
            _vivos[clave] = Comprobador(cfg)
        return _vivos[clave]


def avisos(cfg: Config, fallos: Sequence[str]) -> list[dict[str, Any]]:
    """El aviso al móvil de cada proyecto que falló sin que nadie mirara."""
    return [
        {
            "title": i18n.t("{0}: revisa las comprobaciones").format(cfg.scopes[sid].name),
            "body": i18n.t("Míralo en Ajustes, en Comprobaciones."),
            "tag": f"sb-comprobar-{sid}",
        }
        for sid in fallos
        if sid in cfg.scopes
    ]
