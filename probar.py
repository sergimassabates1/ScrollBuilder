#!/usr/bin/env python3
"""Pasa ruff, format, mypy y solo las pruebas que tocan tu cambio respecto a origin/main.

    uv run python probar.py                  lo cambiado, con y sin commitear
    uv run python probar.py --lista          solo dice qué elegiría
    uv run python probar.py --sin-navegador  deja fuera las pruebas de navegador

Es un filtro rápido antes de pedir: no sustituye a la cola ni a `ci-local.sh`, y no publica nada.
Salida: 0 si todo pasa, 1 si algo falla, 2 si no pudo empezar.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parent

# Vigilan a todos: caen por ficheros que no nombran (un módulo nuevo, un texto, un color…).
SIEMPRE = (
    "tests/test_errores.py",  # la lista de módulos
    "tests/test_i18n.py",  # traducciones
    "tests/test_i18n_reglas.py",
    "tests/test_web.py",
    "tests/test_estandar_css.py",
    "tests/test_sin_credenciales.py",
    "tests/test_sin_datos_personales.py",
    "tests/test_paquete.py",  # nombres propios en el código
)
# Si las usan casi todas, no se sigue por ellas: cambiar `store.py` no es cambiar cada prueba.
COMUNES = {"tests/conftest.py", "tests/casa.py", "tests/navegador.py"}
PROCESOS = max(1, min(4, (os.cpu_count() or 2) // 2))


def git(raiz: Path, *args: str) -> list[str]:
    r = subprocess.run(["git", "-C", str(raiz), *args], capture_output=True, text=True, check=True)
    return [x for x in r.stdout.split("\0") if x]


def cambiados(raiz: Path, base: str) -> list[str]:
    """Desde donde tu rama se separó de `base`, con lo que aún no has commiteado o añadido."""
    comun = subprocess.run(
        ["git", "-C", str(raiz), "merge-base", base, "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    seguidos = git(raiz, "diff", "--name-only", "--no-renames", "-z", comun)
    nuevos = git(raiz, "ls-files", "--others", "--exclude-standard", "-z")
    return sorted(set(seguidos) | set(nuevos))


def _leer(ruta: Path) -> str:
    try:
        return ruta.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _importados(texto: str) -> set[str]:
    try:
        arbol = ast.parse(texto)
    except SyntaxError:
        return set()
    nombres: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres |= {a.name for a in nodo.names}
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            nombres.add(nodo.module)
            nombres |= {f"{nodo.module}.{a.name}" for a in nodo.names}
    return nombres


def _suelto(nombre: str) -> str:
    """El nombre entero: `app.js` no es `mi-app.js`."""
    return rf"(?<![\w-]){re.escape(nombre)}(?![\w-])"


def es_navegador(ruta: str, texto: str) -> bool:
    return ruta.endswith("_navegador.py") or "requiere_playwright" in texto


def elegir(raiz: Path, ficheros: list[str]) -> dict[str, str]:
    """Las pruebas que tocan `ficheros`, cada una con el primer motivo por el que entra."""
    textos = {
        p.relative_to(raiz).as_posix(): _leer(p)
        for p in sorted((raiz / "tests").rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }
    pruebas = [r for r in textos if re.fullmatch(r"tests/test_[^/]*\.py", r)]
    imports = {r: _importados(t) for r, t in textos.items() if r.endswith(".py")}
    repetidos = Counter(p.name for p in (raiz / "src").rglob("*") if p.is_file())
    elegidas = {r: "vigila a todos" for r in SIEMPRE if r in textos}
    # Lo que `navegador.py` importa lo usan todas las de navegador solo para montar el servidor.
    montaje = imports.get("tests/navegador.py", set())

    pendientes = list(ficheros)
    vistos = set(pendientes)
    while pendientes:
        fichero = pendientes.pop(0)
        camino = Path(fichero)
        codigo = camino.suffix != ".md" and camino.parts[0] != "docs"
        modulo = ""
        patrones: list[str] = []
        url = ""
        llamada = ""
        if codigo and fichero.startswith("src/"):
            # La prueba que se llama como él: `ajustes-x.js` → `test_web_ajustes_x_navegador.py`.
            propio = re.escape(camino.stem.replace("-", "_"))
            llamada = rf"tests/test_(web_)?{propio}(_navegador)?\.py"
        if fichero in pruebas:
            elegidas.setdefault(fichero, "la has cambiado")
        if camino.parts[0] == "tests":
            # Una ayuda o un guion: quien lo importa o lo nombra (con o sin extensión).
            if camino.suffix == ".py":
                modulo = camino.stem
            patrones.append(_suelto(camino.name))
            if "_" in camino.stem and fichero not in pruebas:
                patrones.append(_suelto(camino.stem))
        elif fichero.startswith("src/bandeja/") and camino.suffix == ".py":
            partes = list(camino.with_suffix("").parts[1:])
            if partes[-1] == "__init__":
                partes.pop()
            modulo = ".".join(partes)
            patrones += [_suelto(f"bandeja.{modulo}"), _suelto("/".join(partes[1:]) + ".py")]
            # Quien llama a su ruta de la API o le pone su nombre a una prueba.
            nombre = re.escape(partes[-1])
            url = rf"""/{nombre}(?=["'/?])|def test_{nombre}_"""
        elif repetidos[camino.name] > 1 and fichero.startswith("src/"):
            # `vista.js` hay muchos: tiene que nombrar también su carpeta.
            carpeta = _suelto(camino.parent.name)
            patrones.append(rf"(?s)\A(?=.*{carpeta}).*{_suelto(camino.name)}")
        else:
            patrones.append(_suelto(camino.name))

        patron = re.compile("|".join(f"(?:{p})" for p in patrones)) if patrones else None
        for ruta, texto in textos.items():
            importa = bool(modulo) and any(
                i == modulo or i.startswith(modulo + ".") for i in imports.get(ruta, ())
            )
            nombra = patron is not None and patron.search(texto) is not None
            navegador = es_navegador(ruta, texto)
            if navegador and modulo in montaje:
                importa = False
            if llamada and re.fullmatch(llamada, ruta):
                nombra = True
            if ruta in pruebas:
                por_url = bool(url) and not navegador and re.search(url, texto) is not None
                if (importa or nombra or por_url) and (codigo or not navegador):
                    elegidas.setdefault(ruta, f"toca {fichero}")
            elif (importa or nombra) and codigo and ruta not in vistos | COMUNES:
                # Un guion o una ayuda que lo usa: ahora se buscan las pruebas que la usan a ella.
                vistos.add(ruta)
                pendientes.append(ruta)
    return dict(sorted(elegidas.items()))


def _playwright() -> str:
    datos = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    ruta = os.environ.get("PLAYWRIGHT_NODE") or f"{datos}/playwright-node/node_modules/playwright"
    return ruta if shutil.which("node") and Path(ruta).is_dir() else ""


def _paso(nombre: str, orden: list[str], entorno: dict[str, str]) -> bool:
    print(f"\n=== {nombre} ===", flush=True)
    t0 = time.monotonic()
    bien = subprocess.run(orden, cwd=RAIZ, env=entorno, check=False).returncode == 0
    print(f"{nombre}: {'pasa' if bien else 'FALLA'} ({time.monotonic() - t0:.0f}s)", flush=True)
    return bien


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--base", default="origin/main", help="con qué comparar (origin/main)")
    ap.add_argument("--lista", action="store_true", help="solo dice qué elegiría")
    ap.add_argument("--sin-navegador", action="store_true")
    args = ap.parse_args()
    try:
        ficheros = cambiados(RAIZ, args.base)
    except subprocess.CalledProcessError as e:
        print(f"no pude comparar con {args.base}: {e.stderr.strip()}", file=sys.stderr)
        return 2
    elegidas = elegir(RAIZ, ficheros)
    navegador = [r for r in elegidas if es_navegador(r, _leer(RAIZ / r))]
    # Las `_navegador.py` son solo de navegador; las demás tienen pruebas que corren sin él.
    fuera = [r for r in navegador if args.sin_navegador and r.endswith("_navegador.py")]
    pasar = [r for r in elegidas if r not in fuera]
    total = len(list((RAIZ / "tests").glob("test_*.py")))

    print(f"{len(ficheros)} ficheros cambiados respecto a {args.base}:")
    for fichero in ficheros:
        print(f"  {fichero}")
    print(f"{len(pasar)} de {total} ficheros de pruebas:")
    for ruta in pasar:
        print(f"  {ruta}  ({elegidas[ruta]})")
    playwright = "" if args.sin_navegador else _playwright()
    if navegador:
        print(f"AVISO: {len(navegador)} de los elegidos usan navegador", end="")
        print(": van lentos." if playwright else " y NO se pasa en navegador.")
    if args.lista:
        return 0

    entorno = dict(os.environ)
    entorno.pop("SB_EXIGIR_NAVEGADOR", None)
    if playwright:
        entorno["PLAYWRIGHT_NODE"] = playwright
    else:
        entorno.pop("PLAYWRIGHT_NODE", None)
    pytest = ["uv", "run", "--with", "pytest-xdist==3.8.0", "pytest", "-n", str(PROCESOS)]
    pasos = {
        "ruff check": ["uv", "run", "ruff", "check", "."],
        "ruff format": ["uv", "run", "ruff", "format", "--check", "."],
        "mypy": ["uv", "run", "mypy"],
        "pytest": [*pytest, *pasar],
    }
    t0 = time.monotonic()
    fallan = [n for n, orden in pasos.items() if not _paso(n, orden, entorno)]

    print(f"\n{'FALLA ' + ', '.join(fallan) if fallan else 'TODO PASA'}", end="")
    print(f" en {time.monotonic() - t0:.0f}s")
    print(
        f"Fuera: {total - len(elegidas)} ficheros de pruebas que tu cambio no nombra ni importa",
        end="",
    )
    print(f", {len(fuera)} de navegador relacionados" if fuera else "", end="")
    if navegador and not playwright and len(navegador) > len(fuera):
        print(f", la parte de navegador de {len(navegador) - len(fuera)}", end="")
    print(" e instalar el paquete.\nNo sustituye a la cola ni publica ningún estado.")
    return 1 if fallan else 0


if __name__ == "__main__":
    sys.exit(main())
