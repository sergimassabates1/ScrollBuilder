"""«Cifras» de «Lanza tu Marca»: la frase del tema ganador no contradice las barras."""

import json
import re
from pathlib import Path

import pytest
from navegador import carpeta_capturas, guion, requiere_playwright

from bandeja.plugins import INCLUIDOS

pytestmark = requiere_playwright


def _datos(temas: dict[str, list[int]]) -> dict[str, object]:
    piezas = [{"id": t, "tema": t, "titulo": t} for t in temas]
    publicaciones = [
        {
            "id": f"{t}{i}",
            "pieza": t,
            "red": "x",
            "estado": "publicado",
            "fecha": "2026-12-20",
            "cifras": {"visitas": v},
        }
        for t, visitas in temas.items()
        for i, v in enumerate(visitas)
    ]
    marca = {"id": "a", "marca": {"nombre": "Ejemplo"}, "piezas": piezas}
    return {"actual": "a", "marcas": [marca | {"publicaciones": publicaciones, "focos": []}]}


PRODUCTO, TRUCOS = [900, 1000, 1100], [500, 600, 700]
ENTRE = "Entre los temas con 3 publicaciones o más, «Producto» es el que más visitas trae"
FUERA = "«Navidad» no entra en la comparación: con 1 publicación aún no cuenta."


@pytest.mark.parametrize(
    ("temas", "final"),
    [
        # La barra más larga es la de un tema con una sola publicación.
        (
            {"Producto": PRODUCTO, "Trucos": TRUCOS, "Navidad": [4000]},
            "«Navidad» tiene la barra más larga, pero con 1 publicación: aún no cuenta.",
        ),
        # Queda en medio: «el siguiente» no es la siguiente barra.
        ({"Producto": PRODUCTO, "Navidad": [800], "Trucos": TRUCOS}, FUERA),
        # Sale primera, empatada con el que gana.
        ({"Navidad": [1000], "Producto": PRODUCTO, "Trucos": TRUCOS}, FUERA),
    ],
    ids=["mas-larga", "en-medio", "empatada-arriba"],
)
def test_la_frase_no_contradice_las_barras(
    tmp_path: Path, temas: dict[str, list[int]], final: str
) -> None:
    puente = (
        "<script>window.bandeja={leer:async()=>(DATOS),entregas:async()=>[],medios:async()=>[],"
        "guardar:async()=>{},contexto:async()=>({}),alCambiar(){}}</script>"
    ).replace("DATOS", json.dumps(_datos(temas)))
    html = (INCLUIDOS / "lanza-tu-marca" / "index.html").read_text(encoding="utf-8")
    # Los colores y letras de la app, para que la captura enseñe las barras.
    css = (INCLUIDOS.parent / "web" / "styles.css").read_text(encoding="utf-8")
    raiz = re.search(r":root[^{]*\{[^}]*\}", css)
    assert raiz
    puente += f"<style>{raiz[0]}</style>"
    pagina = tmp_path / "cifras.html"
    pagina.write_text(html.replace("<script>", puente + "<script>", 1), encoding="utf-8")
    r = guion("lanza_cifras_navegador.js", pagina.as_uri(), carpeta_capturas(tmp_path))
    assert r["errores"] == [], r
    assert r["frase"].startswith(ENTRE) and r["frase"].endswith(final), r
