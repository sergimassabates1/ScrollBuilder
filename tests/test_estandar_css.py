"""El estándar de diseño (DESIGN.md §1.1): seis tamaños de letra y tres radios, siempre por su variable.

Vale para todas las hojas de la app: una nueva entra sola."""

import re
from pathlib import Path

import pytest

PAQUETE = Path(__file__).resolve().parents[1] / "src" / "bandeja"
AJENA = "xterm.css"  # la trae la terminal
HOJAS = sorted(p for p in PAQUETE.rglob("*.css") if p.name != AJENA)
LETRAS = {"1": "12px", "2": "14px", "3": "16px", "4": "20px", "5": "28px", "6": "48px"}
RADIOS = {"control": "8px", "tarjeta": "16px", "pildora": "999px"}
LETRA = re.compile(r"(?<![-\w])(?:font-size|font):\s*([^;}]+)")
RADIO = re.compile(r"(?<![-\w])border(?:-\w+)*-radius:\s*([^;}]+)")
RELATIVO = re.compile(r"(?<![-\w])(?:(?:xx?-|xxx-)?(?:small|large)|medium|smaller|larger)(?![-\w])")
CUENTA = re.compile(r"calc\(.*--letra-")  # un tamaño nuevo sacado de otro
MEDIDA = re.compile(r"(?<![-\w.])(?!0(?![.\d]))[\d.]+(?:%|[a-z]+)")


def _sueltos(css: str) -> list[str]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    malos = [m[0] for m in RADIO.finditer(css) if set(MEDIDA.findall(m[1])) - {"50%", "100%"}]
    for m in LETRA.finditer(css):
        tamano = m[1].split("/")[0]  # detrás de la barra va el interlineado
        if MEDIDA.search(re.sub(r"var\(--px\)", "", tamano)):
            malos.append(m[0])
    # y ninguna otra variable: solo las del estándar (y --px, la del iframe)
    for m in RADIO.finditer(css):
        if re.search(r"var\((?!--radio-)", m[1]):
            malos.append(m[0])
    for m in LETRA.finditer(css):
        tamano = m[1].split("/")[0]
        # en el atajo `font` también va la familia
        propias = "letra-|px" + (r"|font\)|mono\)" if m[0].startswith("font:") else "")
        if (
            re.search(rf"var\((?!--(?:{propias}))", tamano)
            or RELATIVO.search(tamano)
            or CUENTA.search(tamano)
        ):
            malos.append(m[0])
    # las variables son las del estándar: ni una más, ni con otro valor
    for clase, valores in (("letra", LETRAS), ("radio", RADIOS)):
        malos += [m[0] for m in re.finditer(rf"--{clase}-([\w-]+)", css) if m[1] not in valores]
        for m in re.finditer(rf"--{clase}-([\w-]+)\s*:\s*([^;}}]+)", css):
            if valores.get(m[1]) != m[2].strip():
                malos.append(m[0])
    return malos


@pytest.mark.parametrize("hoja", HOJAS, ids=lambda p: p.name)
def test_ni_un_tamano_ni_un_radio_suelto(hoja: Path) -> None:
    assert _sueltos(hoja.read_text()) == []


@pytest.mark.parametrize(
    "css",
    [
        "a{font-size:13px}",
        "a{font:600 1.1rem/2 x}",
        "a{font-size:130%}",
        "a{font-size:2vw}",
        "a{border-radius:0 8px 0 0}",
        ":root{--letra-7:18px}",
        ":root{--letra-2:15px}",
        "a{font-size:var(--letra-7)}",
        "a{border-radius:var(--radio-nuevo)}",
        ":root{--radio-control:6px}",
        "a{font-size:var(--otro)}",
        "a{font:600 var(--otro)/1 x}",
        "a{border-radius:var(--otro)}",
        "a{font-size:larger}",
        "a{font-size:calc(var(--letra-1)*1.2)}",
        "a{font-size:x-small}",
    ],
)
def test_la_prueba_caza_lo_que_se_sale(css: str) -> None:
    assert _sueltos(css)


def test_la_prueba_deja_pasar_lo_del_estandar() -> None:
    css = "a{font:600 var(--letra-1)/20px x;border-radius:50%}b{border-radius:0}"
    assert _sueltos(css + ":root{--letra-2:14px;--radio-control:8px}") == []
