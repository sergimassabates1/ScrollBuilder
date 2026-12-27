"""«Cifras» de «Lanza tu Marca»: la frase del tema ganador no contradice las barras."""

import json
from pathlib import Path

from navegador import carpeta_capturas, guion, requiere_playwright

from bandeja.plugins import INCLUIDOS, TEMAS

pytestmark = requiere_playwright


def _datos() -> dict[str, object]:
    # «Navidad» tiene la barra más larga con una sola publicación: aún no cuenta.
    temas = {"Producto": [900, 1000, 1100], "Trucos": [500, 600, 700], "Navidad": [4000]}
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


def test_la_frase_no_contradice_las_barras(tmp_path: Path) -> None:
    puente = (
        "<script>window.bandeja={leer:async()=>(DATOS),entregas:async()=>[],medios:async()=>[],"
        "guardar:async()=>{},contexto:async()=>({}),alCambiar(){}}</script>"
    ).replace("DATOS", json.dumps(_datos()))
    html = (INCLUIDOS / "lanza-tu-marca" / "index.html").read_text(encoding="utf-8")
    colores = "".join(f"--{k}:{v};" for k, v in TEMAS["claro"].items())
    puente += f"<style>:root{{{colores}--font:system-ui;--mono:monospace}}</style>"
    pagina = tmp_path / "cifras.html"
    pagina.write_text(html.replace("<script>", puente + "<script>", 1), encoding="utf-8")
    r = guion("lanza_cifras_navegador.js", pagina.as_uri(), carpeta_capturas(tmp_path))
    assert r["errores"] == [] and r["barras"][0] == "Navidad", r
    assert r["frase"].startswith("Entre los temas con 3 publicaciones o más, «Producto»"), r
    assert "«Navidad» tiene la barra más larga, pero con 1 publicación" in r["frase"], r
