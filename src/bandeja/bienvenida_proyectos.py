"""Los proyectos de la persona: los repos git del equipo y las carpetas donde se ha trabajado con
Claude Code o Codex.

Del historial de esos programas solo salen dos cosas: la carpeta de trabajo y la fecha. Cada
fichero se lee hasta dar con la carpeta, lo demás se descarta sin guardarlo ni devolverlo, y nada
sale del equipo. Solo se llama desde la bienvenida, al abrirse (`POST /api/bienvenida/proyectos`).

Para saber si un repo es de la persona se mira con git su nombre, su correo, el remoto y si hay
commits con esa autoría. Se compara aquí dentro: ni se devuelve ni se registra. Los repos pueden ser
de cualquiera, así que git corre sin red y sin lo que su config local podría ejecutar.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import codex, proyectos
from bandeja.config import Config

log = logging.getLogger(__name__)

# Solo acota la respuesta: la pantalla pagina y busca, y los de la persona van delante.
PROYECTOS_MAX = 500
TIEMPO_GIT_S = 2.0
# Para todos los git que miran de quién es cada repo, y para cada uno de ellos.
TIEMPO_AUTORIA_S = 3.0
TIEMPO_ORDEN_S = 1.5
HILOS_GIT = 8
TIEMPO_HISTORIAL_S = 4.0
# Cuánto se lee de un fichero del historial buscando la carpeta.
LINEAS_MAX = 40
LINEA_MAX = 1024 * 1024
FICHEROS_POR_CARPETA = 3
_TEMPORALES = ("/tmp", "/var/tmp", "/private/tmp", "/private/var/folders")
# Lo que la config de un repo ajeno podría ejecutar o pedir a la red, apagado por línea de órdenes.
_GIT_SEGURO = (
    "core.fsmonitor=false",
    "core.hooksPath=/dev/null",
    "log.showSignature=false",
    "protocol.allow=never",
)
_FECHA_CODEX = re.compile(r"\d{4}-\d{2}-\d{2}")
_DE_RUNNER = ("_actions", "_temp", "_PipelineMapping")


def casa_claude() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()


def _carpeta_de(fichero: Path) -> str | None:
    """El campo `cwd` de una sesión (Claude Code: en la línea; Codex: en `payload`)."""
    try:
        with fichero.open("rb") as f:
            for _ in range(LINEAS_MAX):
                linea = f.readline(LINEA_MAX)
                if not linea:
                    break
                if b'"cwd"' not in linea:
                    continue
                try:
                    dato = json.loads(linea)
                    cwd = dato.get("cwd") or (dato.get("payload") or {}).get("cwd")
                except (ValueError, AttributeError, RecursionError):
                    continue
                if isinstance(cwd, str) and cwd:
                    return cwd
    except OSError:
        return None
    return None


def _sesiones(carpeta: str) -> list[tuple[float, str]]:
    out: list[tuple[float, str]] = []
    try:
        with os.scandir(carpeta) as entradas:
            for e in entradas:
                if e.name.endswith(".jsonl") and e.is_file(follow_symlinks=False):
                    out.append((e.stat(follow_symlinks=False).st_mtime, e.path))
    except OSError:
        pass
    return sorted(out, reverse=True)


def historial_claude(limite: float) -> tuple[list[tuple[float, str]], bool]:
    """`(fecha, carpeta de trabajo)` por cada carpeta de historial, la más reciente primero."""
    por_carpeta: list[list[tuple[float, str]]] = []
    incompleto = False
    try:
        with os.scandir(casa_claude() / "projects") as entradas:
            for e in entradas:
                if time.monotonic() > limite:
                    incompleto = True
                    break
                if e.is_dir(follow_symlinks=False) and (sesiones := _sesiones(e.path)):
                    por_carpeta.append(sesiones)
    except OSError:
        return [], False
    out: list[tuple[float, str]] = []
    for sesiones in sorted(por_carpeta, key=lambda s: s[0], reverse=True):
        if time.monotonic() > limite:
            return out, True
        for _, fichero in sesiones[:FICHEROS_POR_CARPETA]:
            if cwd := _carpeta_de(Path(fichero)):
                out.append((sesiones[0][0], cwd))
                break
    return out, incompleto


def _rollouts(raiz: Path) -> Iterator[Path]:
    """Las sesiones de Codex (`AAAA/MM/DD/rollout-*.jsonl`), de la más nueva a la más vieja."""
    try:
        hijas = sorted(raiz.iterdir(), key=lambda p: p.name, reverse=True)
    except OSError:
        return
    for p in hijas:
        if p.is_symlink():
            continue
        if p.is_dir():
            yield from _rollouts(p)
        elif p.suffix == ".jsonl":
            yield p


def historial_codex(limite: float) -> tuple[list[tuple[float, str]], bool]:
    vistas: dict[str, float] = {}
    for fichero in _rollouts(codex.casa() / "sessions"):
        if time.monotonic() > limite:
            return [(f, c) for c, f in vistas.items()], True
        try:
            fecha = fichero.stat().st_mtime
        except OSError:
            continue
        if cwd := _carpeta_de(fichero):
            vistas[cwd] = max(fecha, vistas.get(cwd, 0.0))
    return [(f, c) for c, f in vistas.items()], False


def _raiz(cwd: Path, casa: Path) -> Path | None:
    """La carpeta del proyecto: la del repo que contiene `cwd` (un worktree cuenta como su repo), o
    `cwd` si no está en ninguno. None si ya no existe."""
    try:
        real = cwd.resolve(strict=True)
        if not real.is_dir():
            return None
        for p in (real, *real.parents):
            if p == casa or p == Path(p.anchor):
                break
            git = p / ".git"
            if git.is_dir():
                return p
            if git.is_file():
                texto = git.read_text(encoding="utf-8", errors="replace")[:4096].strip()
                destino = Path(p, texto.removeprefix("gitdir:").strip()).resolve()
                # `<repo>/.git/worktrees/<nombre>`; un submódulo (`.git/modules`) va por su cuenta.
                if destino.parent.name == "worktrees" and destino.parents[1].name == ".git":
                    repo = destino.parents[2]
                    return repo if (repo / ".git").is_dir() else None
                return p
        return real
    except (OSError, RuntimeError, ValueError):
        return None


def _temporal(ruta: Path, casa: Path) -> bool:
    if ruta.is_relative_to(casa):
        return False
    temporales = (*_TEMPORALES, tempfile.gettempdir())
    return any(ruta.is_relative_to(Path(t).resolve()) for t in temporales)


def _de_runner(ruta: Path) -> bool:
    """Dentro de la carpeta `_work` de un runner de GitHub Actions."""
    return any(
        p.name == "_work"
        and ((p.parent / ".runner").is_file() or any((p / d).is_dir() for d in _DE_RUNNER))
        for p in (ruta, *ruta.parents)
    )


def _suelta_de_codex(ruta: Path, casa: Path) -> bool:
    """Las carpetas sin git que Codex crea por fecha en `~/Documents/Codex`."""
    base = casa / "Documents" / "Codex"
    if not ruta.is_relative_to(base) or (ruta / ".git").exists():
        return False
    partes = ruta.relative_to(base).parts
    return bool(partes) and _FECHA_CODEX.fullmatch(partes[0]) is not None


def _git(repo: Path, limite: float, *orden: str) -> str | None:
    """La salida de un git de solo lectura sobre `repo`; None si falla o no da tiempo."""
    queda = min(TIEMPO_ORDEN_S, limite - time.monotonic())
    if queda <= 0:
        return None
    fuera = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_CONFIG_PARAMETERS")
    entorno = {k: v for k, v in os.environ.items() if k not in fuera}
    # Sin protocolos ni descargas a medida: un clon parcial no puede salir a la red.
    entorno |= {"GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0"}
    seguro = [x for ajuste in _GIT_SEGURO for x in ("-c", ajuste)]
    try:
        r = subprocess.run(
            ["git", "--no-pager", f"--git-dir={repo / '.git'}", *seguro, *orden],
            capture_output=True,
            text=True,
            errors="replace",
            env=entorno,
            stdin=subprocess.DEVNULL,
            timeout=queda,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    # `config --get-regexp` sale con 1 cuando no hay nada que enseñar.
    return r.stdout if r.returncode == 0 or (r.returncode == 1 and orden[0] == "config") else None


def _mismo_remoto(url: str, repo: Path) -> str:
    """La forma de comparar dos remotos: `equipo/camino`, sin protocolo, usuario ni `.git`."""
    url = url.strip().rstrip("/").removesuffix(".git")
    if m := re.match(r"[a-z+]+://(?:[^/@]*@)?([^/]*)(/.*)?$", url, re.IGNORECASE):
        equipo, camino = m[1], m[2] or ""
    elif m := re.match(r"(?:[^/@:]+@)?([^/:]{2,}):(.*)$", url):
        equipo, camino = m[1], f"/{m[2]}"
    else:
        return os.path.normpath(repo / Path(url).expanduser())
    return f"{equipo.lower()}{camino}" if equipo else os.path.normpath(camino)


@dataclass
class _Repo:
    remoto: str | None = None
    # Los patrones de `git log --author`; None si no se pudo leer la config.
    autor: list[str] | None = None


def _config(repo: Path, limite: float) -> _Repo:
    patron = r"^(user\.(name|email)|remote\..*\.url)$"
    salida = _git(repo, limite, "config", "-z", "--get-regexp", patron)
    if salida is None:
        return _Repo()
    remotos: dict[str, str] = {}
    autor: list[str] = []
    for entrada in salida.split("\0"):
        clave, _, valor = entrada.partition("\n")
        if not valor.strip():
            continue
        if clave.startswith("remote."):
            remotos[clave[len("remote.") : -len(".url")]] = valor
            continue
        literal = re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", valor.strip())
        autor.append(f"<{literal}>" if clave == "user.email" else f"^{literal} <")
    url = remotos.get("origin") or (next(iter(remotos.values())) if len(remotos) == 1 else None)
    try:
        remoto = _mismo_remoto(url, repo) if url else None
    except (OSError, RuntimeError, ValueError):  # p. ej. `~alguien-que-no-existe/x.git`
        remoto = None
    return _Repo(remoto, autor)


def _es_suyo(repo: Path, datos: _Repo, limite: float) -> bool | None:
    """Sí, si hay algún commit con su nombre o su correo, o si aún no hay ninguno (un `git init`
    recién hecho). None si no se sabe."""
    orden = ("log", "--all", "-n1", "--format=%H", "--no-show-signature", "--no-mailmap")
    alguno = _git(repo, limite, *orden)
    if alguno is None or datos.autor is None:
        return None
    if not alguno.strip():
        return True
    if not datos.autor:
        return False
    autores = [f"--author={a}" for a in datos.autor]
    salida = _git(repo, limite, *orden, "-E", "-i", *autores)
    return None if salida is None else bool(salida.strip())


def _iso(fecha: float) -> str:
    return datetime.fromtimestamp(fecha, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class _Hallado:
    ruta: Path
    fecha: float
    fuentes: set[str]
    scope: str | None = None
    tuyo: bool | None = None


def _sin_romper[T](mirar: Callable[[], T], si_falla: T) -> T:
    """Lo raro de un repo no puede llevarse por delante la lista."""
    try:
        return mirar()
    except Exception as e:
        # Solo el tipo: el mensaje puede llevar rutas o direcciones.
        log.warning("no se pudo mirar un repo: %s", type(e).__name__)
        return si_falla


def _mirar_autoria(hallados: list[_Hallado]) -> list[_Hallado]:
    """Pone `tuyo` y quita los clones ajenos que repiten remoto."""
    limite = time.monotonic() + TIEMPO_AUTORIA_S
    for h in hallados:
        if h.fuentes & {"claude", "codex"}:
            h.tuyo = True
    repos = []
    for h in hallados:
        if (h.ruta / ".git").exists():
            repos.append(h)
        elif h.tuyo is None:
            h.tuyo = False
    with ThreadPoolExecutor(max_workers=HILOS_GIT) as hilos:
        datos = dict(
            zip(
                (h.ruta for h in repos),
                hilos.map(lambda h: _sin_romper(lambda: _config(h.ruta, limite), _Repo()), repos),
                strict=True,
            )
        )
        dudosos = [h for h in repos if h.tuyo is None]
        con = hilos.map(
            lambda h: _sin_romper(lambda: _es_suyo(h.ruta, datos[h.ruta], limite), None), dudosos
        )
        for h, tuyo in zip(dudosos, con, strict=True):
            h.tuyo = tuyo

    clones: dict[str, list[_Hallado]] = {}
    for h in hallados:
        if (d := datos.get(h.ruta)) and d.remoto:
            clones.setdefault(d.remoto, []).append(h)
    sobran: set[Path] = set()
    for grupo in clones.values():
        # Solo se oculta el que se sabe que no es suyo y no está en la app. Si ninguno queda, el más
        # reciente (vienen en ese orden).
        quedan = [h for h in grupo if h.scope or h.tuyo is not False] or grupo[:1]
        sobran.update(h.ruta for h in grupo if h not in quedan)
    return [h for h in hallados if h.ruta not in sobran]


def buscar(cfg: Config, config_ruta: Path | None = None) -> tuple[list[dict[str, Any]], bool]:
    """Los proyectos que se pueden elegir: primero los de la persona y, dentro de cada grupo, el más
    reciente. Los ya añadidos salen con su `scope`. El segundo valor dice si se acabó el tiempo
    antes de mirarlo todo; a los que no dio tiempo a mirar de quién son les falta `tuyo`."""
    casa = Path.home().resolve()
    git, incompleto = proyectos.repos_git(casa, TIEMPO_GIT_S)
    claude, a_medias = historial_claude(time.monotonic() + TIEMPO_HISTORIAL_S / 2)
    otro, a_medias_codex = historial_codex(time.monotonic() + TIEMPO_HISTORIAL_S / 2)
    incompleto = incompleto or a_medias or a_medias_codex

    hallados: dict[Path, tuple[float, set[str]]] = {}
    raices: dict[str, Path | None] = {}

    def sumar(ruta: Path, fecha: float, fuente: str) -> None:
        antes, fuentes = hallados.get(ruta, (0.0, set()))
        hallados[ruta] = (max(antes, fecha), fuentes | {fuente})

    for fecha, repo in git:
        sumar(repo, fecha, "git")
    for fuente, lista in (("claude", claude), ("codex", otro)):
        for fecha, cwd in lista:
            if cwd not in raices:
                raices[cwd] = _raiz(Path(cwd), casa) if Path(cwd).is_absolute() else None
            if (raiz := raices[cwd]) is not None:
                sumar(raiz, fecha, fuente)

    # Una carpeta sin git que contiene otros proyectos es la carpeta donde se guardan, no uno.
    madres = {m for ruta in hallados for m in ruta.parents}
    anadidos = {Path(s.repo).expanduser().resolve(): sid for sid, s in cfg.scopes.items()}
    validos: list[_Hallado] = []
    for ruta, (fecha, fuentes) in sorted(hallados.items(), key=lambda x: (-x[1][0], str(x[0]))):
        if _temporal(ruta, casa) or (ruta in madres and not (ruta / ".git").exists()):
            continue
        scope = anadidos.get(ruta)
        if scope is None:
            if _de_runner(ruta) or _suelta_de_codex(ruta, casa):
                continue
            try:
                proyectos.validar_ruta(cfg, str(ruta), config_ruta)
            except ValueError:
                continue
        validos.append(_Hallado(ruta, fecha, fuentes, scope))

    validos = _mirar_autoria(validos)
    validos.sort(key=lambda h: (not h.tuyo, -h.fecha, str(h.ruta)))
    out: list[dict[str, Any]] = []
    for h in validos[:PROYECTOS_MAX]:
        ficha: dict[str, Any] = {
            "ruta": str(h.ruta),
            "nombre": cfg.scopes[h.scope].name if h.scope else h.ruta.name,
            "corta": proyectos.corta(h.ruta, casa),
            "fuentes": [f for f in ("claude", "codex", "git") if f in h.fuentes],
            "ultimo": _iso(h.fecha),
        }
        if h.tuyo is not None:
            ficha["tuyo"] = h.tuyo
        if h.scope:
            ficha["scope"] = h.scope
        out.append(ficha)
    return out, incompleto
