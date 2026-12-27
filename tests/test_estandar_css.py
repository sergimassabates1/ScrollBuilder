"""El estándar de diseño (DESIGN.md §1.1): seis tamaños de letra y tres radios, siempre por su variable.

Vale para todas las hojas de la app: una nueva entra sola."""

import re
from pathlib import Path

import pytest

PAQUETE = Path(__file__).resolve().parents[1] / "src" / "bandeja"
AJENA = "xterm.css"  # la trae la terminal
HOJAS = sorted(p for p in PAQUETE.rglob("*.css") if p.name != AJENA)
LETRA = re.compile(r"(?<![-\w])(?:font-size|font):\s*([^;}]+)")
RADIO = re.compile(r"(?<![-\w])border(?:-\w+)*-radius:\s*([^;}]+)")


def _sueltos(css: str) -> list[str]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    malos = [m[0] for m in RADIO.finditer(css) if re.search(r"[1-9.]\w*(px|em)\b", m[1])]
    for m in LETRA.finditer(css):
        tamano = m[1].split("/")[0]  # detrás de la barra va el interlineado
        if re.search(r"\d(px|r?em|pt)\b", re.sub(r"var\(--px\)", "", tamano)):
            malos.append(m[0])
    return malos


@pytest.mark.parametrize("hoja", HOJAS, ids=lambda p: p.name)
def test_ni_un_tamano_ni_un_radio_suelto(hoja: Path) -> None:
    assert _sueltos(hoja.read_text()) == []


def test_la_prueba_ve_lo_que_tiene_que_ver() -> None:
    css = "a{font-size:13px}b{font:600 1.1rem/2 x}c{border-radius:0 8px 0 0}"
    assert len(_sueltos(css)) == 3
    assert _sueltos("a{font:600 var(--letra-1)/20px x;border-radius:50%}b{border-radius:0}") == []
