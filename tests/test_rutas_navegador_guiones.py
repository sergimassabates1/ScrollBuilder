"""Los guiones de navegador quitan rutas con `quitar()` (tests/fixtures/rutas.js).

`unroute` a secas apaga la interceptación si era la última ruta, y la petición que salga en ese instante
se queda sin respuesta: la prueba falla a veces.
"""

import re
from pathlib import Path

PRUEBAS = Path(__file__).parent
# Única excepción: soltarlo todo justo antes de cerrar el contexto, cuando ya nadie espera una respuesta.
AL_CERRAR = re.compile(r"\.unrouteAll\([^)]*\);\s*(?=await \w+\.context\(\)\.close\(\))")
UNROUTE = re.compile(r"\bunroute(All)?\b")


def _sueltos(codigo: str) -> list[int]:
    return [
        n
        for n, linea in enumerate(codigo.splitlines(), 1)
        if UNROUTE.search(AL_CERRAR.sub("", linea))
    ]


def test_el_detector_ve_un_unroute_suelto() -> None:
    assert _sueltos('await p.unroute("**/x");') == [1]
    assert _sueltos("\nawait ctx.unrouteAll();") == [2]
    assert _sueltos('await p.unrouteAll({ behavior: "wait" }); await p.context().close();') == []


def test_ningun_guion_quita_rutas_por_su_cuenta() -> None:
    malos = [
        f"{guion.relative_to(PRUEBAS)}:{n}"
        for guion in sorted(PRUEBAS.rglob("*.*js"))
        if guion != PRUEBAS / "fixtures" / "rutas.js"
        for n in _sueltos(guion.read_text(encoding="utf-8"))
    ]
    assert not malos, f"usa quitar() de tests/fixtures/rutas.js: {malos}"
