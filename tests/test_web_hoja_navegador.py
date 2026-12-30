"""Lo que hoja.py añade a un HTML, en un navegador real y en modo oscuro: se lee, y la tarjeta del chat
se queda quieta con la firma dentro. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = requiere_playwright
# Avisa de su alto al cargar y al cambiar de tamaño, como la tarjeta del Rumbo.
ALTURA = """<!doctype html><style>body{margin:0}main{height:200px}</style><main>Hola</main><script>
const m=document.querySelector("main");
function a(){parent.postMessage({sbAltura:Math.ceil(m.getBoundingClientRect().bottom+scrollY)},"*")}
addEventListener("load",a);addEventListener("resize",a)</script>"""
DOCS = {
    "normal": "<h1 id=x>Hola</h1>",
    "fondo": '<body style="background:#ffffff"><p id=x>Hola</p>',
    "caja": '<div style="background:#f5f5f5"><p id=x>Hola</p></div>',
    "svg": '<svg><text id=x y="20">Hola</text></svg>',
    "oscuro": '<body style="background:#0f172a;color:#e2e8f0"><pre id=x>Hola</pre>',
    "script": "<p id=x>Hola</p><canvas></canvas><script>1</script>",
}


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("hoja")
    alm = Visuales(tmp / "v", (tmp,))

    def guardar(nombre: str, html: str) -> str:
        ruta: Path = tmp / f"{nombre}.html"
        ruta.write_text(html, encoding="utf-8")
        return str(alm.guardar({"ruta": str(ruta), "titulo": nombre})["id"])

    grupo = '<svg><g fill="#ffffff"><text id=x y="20">Hola</text></g></svg>'
    ids = [guardar("alto", ALTURA)]
    ids += [f"{n}={guardar(n, h)}" for n, h in {**DOCS, "grupo": grupo}.items()]
    store = Store(tmp / "t.db")
    with servidor(tmp, store, RunnerFalso(store)) as url:
        return guion("hoja_navegador.js", url, carpeta_capturas(tmp), extra=ids)


@pytest.mark.parametrize("doc", DOCS)
def test_se_lee_en_oscuro(res: dict[str, Any], doc: str) -> None:
    c = res["colores"][doc]
    assert abs(c["letra"] - c["fondo"]) > 125, c


def test_un_grafico_conserva_el_color_de_su_grupo(res: dict[str, Any]) -> None:
    assert res["colores"]["grupo"]["letra"] == 255


def test_la_tarjeta_cuenta_la_firma_y_se_queda_quieta(res: dict[str, Any]) -> None:
    assert len(set(res["altos"])) == 1, res["altos"]
    assert abs(res["altos"][0] - res["contenido"]) <= 2
