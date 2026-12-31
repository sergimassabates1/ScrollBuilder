"""La regla de la hoja del micrófono (SB-617), con secuencias al azar y semilla fija: cada cuadro nace
con su proyecto y cada dictado con su cuadro, y nada cambia de dueño por sí solo."""

import re
from pathlib import Path

import pytest
from navegador import requiere_playwright
from test_plugins_acoplado_navegador import OidoFalso
from test_web_barra_simple_navegador import _correr

pytestmark = requiere_playwright

MARCA = re.compile(r"(?:voz|tec)\d+en(?:demo|taller|olivar|ninguno)", re.IGNORECASE)


@pytest.mark.parametrize(
    ("semilla", "modo"),
    [(s, "") for s in (11, 23, 37, 41, 53, 67, 79, 97)]  # 104 secuencias, a trozos
    + [(s, "vivo") for s in (11, 41, 79)]  # y con el texto llegando mientras se habla
    + [(s, "tarde") for s in (23, 41)],  # y dictando antes de que lleguen los proyectos
)
def test_ningun_texto_cambia_de_proyecto_ni_se_repite_ni_se_pierde(
    tmp_path: Path, semilla: int, modo: str
) -> None:
    """Si un mensaje lleva texto escrito para otro proyecto, sale dos veces o desaparece."""
    r = _correr(
        tmp_path,
        "es",
        "micro_azar_navegador.js",
        oido=OidoFalso(),
        mas=[str(semilla), "13", *([modo] if modo else [])],
        quitable=True,
    )
    pasos = "\n".join(r["pasos"])
    enviadas: list[str] = []
    for scope, texto in r["mensajes"]:
        suyas = [m.lower() for m in MARCA.findall(texto)]
        ajenas = [m for m in suyas if not m.endswith(f"en{scope or 'ninguno'}")]
        assert not ajenas, f"a {scope} le llega {texto!r}\n{pasos}"
        enviadas += suyas
    assert len(enviadas) == len(set(enviadas)), f"repetidas: {enviadas}\n{pasos}"
    guardadas = " ".join([r["borrador"], *r["aparte"]]).lower()
    perdidas = [m for m in r["marcas"] if m not in enviadas and m not in guardadas]
    assert not perdidas, f"perdidas: {perdidas} pendiente={r['pendiente']}\n{pasos}"
    siguen = [m for m in enviadas if m in guardadas]
    assert not siguen, f"ya enviadas y aún guardadas: {siguen}\n{pasos}"
    assert r["errores"] == [], r["errores"]
    # Que la semilla siga recorriendo algo: si no dicta ni envía, lo de arriba no prueba nada.
    assert len(r["marcas"]) > 20 and r["mensajes"] and r["aparte"], pasos
