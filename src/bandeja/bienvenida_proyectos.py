"""«Buscar mis proyectos»: los repos git del equipo y las carpetas donde se ha trabajado con
Claude Code o Codex.

Del historial de esos programas solo salen dos cosas: la carpeta de trabajo y la fecha. Cada
fichero se lee hasta dar con la carpeta, lo demás se descarta sin guardarlo ni devolverlo, y nada
sale del equipo. Solo se llama al pedirlo la persona (`POST /api/bienvenida/proyectos`).
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import codex, proyectos
from bandeja.config import Config

PROYECTOS_MAX = 50
TIEMPO_GIT_S = 2.0
TIEMPO_HISTORIAL_S = 4.0
# Cuánto se lee de un fichero del historial buscando la carpeta.
LINEAS_MAX = 40
LINEA_MAX = 1024 * 1024
FICHEROS_POR_CARPETA = 3
_TEMPORALES = ("/tmp", "/var/tmp", "/private/tmp", "/private/var/folders")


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


def _iso(fecha: float) -> str:
    return datetime.fromtimestamp(fecha, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def buscar(cfg: Config, config_ruta: Path | None = None) -> tuple[list[dict[str, Any]], bool]:
    """Los proyectos que se pueden elegir, el más reciente primero. Los ya añadidos salen con su
    `scope`. El segundo valor dice si se acabó el tiempo antes de mirarlo todo."""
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
    out: list[dict[str, Any]] = []
    for ruta, (fecha, fuentes) in sorted(hallados.items(), key=lambda x: (-x[1][0], str(x[0]))):
        if _temporal(ruta, casa) or (ruta in madres and not (ruta / ".git").exists()):
            continue
        scope = anadidos.get(ruta)
        if scope is None:
            try:
                proyectos.validar_ruta(cfg, str(ruta), config_ruta)
            except ValueError:
                continue
        ficha: dict[str, Any] = {
            "ruta": str(ruta),
            "nombre": cfg.scopes[scope].name if scope else ruta.name,
            "corta": proyectos.corta(ruta, casa),
            "fuentes": [f for f in ("claude", "codex", "git") if f in fuentes],
            "ultimo": _iso(fecha),
        }
        if scope:
            ficha["scope"] = scope
        out.append(ficha)
        if len(out) == PROYECTOS_MAX:
            break
    return out, incompleto
