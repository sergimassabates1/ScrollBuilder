"""El paquete no lleva datos del equipo de nadie: ni carpetas personales ni claves.

Lo que es de cada usuario va en su configuración (`config.toml`, variables de entorno), no en el
código, los tests ni la documentación. Los ejemplos usan nombres neutros (`ana`, `proy-a`).
"""

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SUFIJOS = {".py", ".js", ".css", ".html", ".md", ".toml", ".yml", ".yaml", ".sh", ".json", ".txt"}
SALTAR = {".git", ".venv", "__pycache__", ".ruff_cache", ".mypy_cache", ".pytest_cache"}
USUARIOS_DE_EJEMPLO = {*"asxu", "yo", "ana", "marisol", "otra", "tester", "usuario", "tu"}
CARPETA = re.compile(r"(?<![A-Za-z0-9_])/(?:home|Users)/([A-Za-z0-9_][A-Za-z0-9_.-]*)")
CLAVE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|sk-ant-[A-Za-z0-9_-]{16,}|sk-(?:proj-)?[A-Za-z0-9]{24,}|AKIA[0-9A-Z]{16})"
)


def _hallazgos(texto: str) -> list[str]:
    ajenas = [u for u in CARPETA.findall(texto) if u not in USUARIOS_DE_EJEMPLO]
    return [f"carpeta personal de «{u}»" for u in ajenas] + [
        f"clave {m.group(0)[:8]}…" for m in CLAVE.finditer(texto)
    ]


def test_el_paquete_no_lleva_carpetas_personales_ni_claves() -> None:
    fallos = []
    for p in sorted(RAIZ.rglob("*")):
        rel = p.relative_to(RAIZ)
        if not p.is_file() or p.suffix not in SUFIJOS or set(rel.parts) & SALTAR:
            continue
        for n, linea in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            fallos += [f"{rel}:{n}: {h}" for h in _hallazgos(linea)]
    assert not fallos, "\n".join(fallos[:40])


@pytest.mark.parametrize(
    "texto",
    ["/home/" + "pepa/repo", "/Users/" + "pepa/repo", "ghp_" + "a" * 36, "sk-ant-" + "b" * 30],
)
def test_el_guardarrail_detecta_lo_que_vigila(texto: str) -> None:
    assert _hallazgos(texto)


@pytest.mark.parametrize("texto", ["/home/ana/proy-a", "~/.config/bandeja", "sk-" + "corta"])
def test_el_guardarrail_no_salta_con_lo_neutro(texto: str) -> None:
    assert not _hallazgos(texto)
