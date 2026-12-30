"""El visor de un HTML: su cabecera, día y noche (con documentos de cualquier diseño) y descargar.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, png, requiere_playwright, servidor

from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = requiere_playwright
CIFRAS = """<div class="cifras"><div><b>37</b>reservas</div><div><b>12</b>clientes nuevos</div>
<div><b>4,8</b>nota media</div></div>"""
TABLA = """<h2>Por día</h2><table><tr><th>Día</th><th>Reservas</th></tr><tr><td>Lunes</td><td>9</td>
</tr><tr><td>Martes</td><td>12</td></tr><tr><td>Miércoles</td><td>16</td></tr></table>"""
DOCS = {
    "hoja": f"<h1>Informe semanal</h1><p>Más reservas que nunca.</p>{CIFRAS}{TABLA}"
    '<p>Objetivo del mes</p><progress value="62" max="100"></progress>',
    "claro": "<style>body{background:#fff;color:#222;font-family:sans-serif}</style>"
    f"<h1>Solo claro</h1>{CIFRAS}{TABLA}",
    "liso": f"<style>h1{{color:#5e6ad2}}</style><h1>Sin fondo</h1>{TABLA}",
    "oscuro": "<style>body{margin:0}.p{min-height:100vh;background:#0f172a;color:#e2e8f0}</style>"
    f'<div class="p"><h1>Solo oscuro</h1>{TABLA}</div>',
    "esquema": f"<style>:root{{color-scheme:light dark}}</style><h1>Los dos</h1>{TABLA}",
    "meta": '<meta name="color-scheme" content="light dark"><style>h1{margin:0}</style>'
    f"<h1>Los dos</h1>{TABLA}",
    "codigo": "<style>pre{height:60vh;background:#0f172a;color:#fff}</style><pre>x</pre>" + TABLA,
    "bloque": "<style>html,body{margin:0;background:#fff}.p{min-height:100vh;background:#0f172a;"
    f'color:#fff}}</style><div class="p"><h1>Bloque</h1>{TABLA}</div>',
    "degradado": "<style>html{min-height:100%;background:linear-gradient(#0f172a,#111)}"
    f"body{{color:#fff}}</style><h1>Degradado</h1>{TABLA}",
    "portada": "<style>body{margin:0;background:#fff}.h{height:75vh;background:#0f172a;color:#fff}"
    f'</style><div class="h"><h1>Portada</h1></div>{TABLA}',
}


@pytest.fixture(scope="module", params=["light", "dark"])
def res(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("tema")
    store = Store(tmp / "t.db")
    with servidor(tmp, store, RunnerFalso(store)) as url:
        alm = Visuales(tmp / "v", (tmp,))
        ids = []
        for nombre, html in DOCS.items():
            ruta: Path = tmp / f"{nombre}.html"
            ruta.write_text(html, encoding="utf-8")
            ids.append(f"{nombre}={alm.guardar({'ruta': str(ruta), 'titulo': nombre})['id']}")
        ruta = tmp / "mudo.html"
        csp = "<meta http-equiv=Content-Security-Policy content=\"script-src 'none'\">"
        ruta.write_text(f"<head>{csp}</head><p>Hola</p>", encoding="utf-8")
        ids.append(f"mudo={alm.guardar({'ruta': str(ruta), 'titulo': 'mudo'})['id']}")
        foto = tmp / "foto.png"
        png(foto, 2, 390, 844)
        ids.append(f"foto={alm.guardar({'ruta': str(foto), 'titulo': 'Foto'})['id']}")
        return guion(
            "tema_html_navegador.js", url, carpeta_capturas(tmp), extra=[request.param, *ids]
        )


@pytest.mark.parametrize("doc", DOCS)
def test_cualquier_html_se_ve_de_dia_y_de_noche(res: dict[str, Any], doc: str) -> None:
    luz = res["luz"][doc]  # lo que se ve de verdad en la esquina del documento, de 0 a 255
    assert luz["claro"] > 200 and luz["oscuro"] < 60, luz
    assert luz["cabecera"] == ["claro", "oscuro"]


def test_la_eleccion_se_recuerda_y_automatico_la_quita(res: dict[str, Any]) -> None:
    assert res["errores"] == []
    assert res["alReabrir"] == "oscuro"
    assert res["automatico"] == {"tema": res["equipo"], "guardado": None, "marcado": "Automático"}


def test_un_html_sin_scripts_no_ofrece_cambiar(res: dict[str, Any]) -> None:
    assert res["mudo"] == {"luz": False, "tema": None}


def test_descargar_baja_el_fichero_con_su_nombre(res: dict[str, Any]) -> None:
    assert res["bajados"] == ["hoja.html", "foto.png"]
