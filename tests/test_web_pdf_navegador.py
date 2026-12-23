"""Un PDF que Claude enseña, en un navegador real: se ve entero en el visor (como una imagen, con sus
páginas en columna) y «Abrir aparte» lo lleva al visor del navegador con un enlace firmado, porque ese lo
vuelve a pedir sin la cookie de sesión (`SameSite=Strict`) y daba «sin sesión».

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta. Servidor real con uvicorn y datos ficticios."""

import json
import shutil
from typing import Any

import pytest
from navegador import carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = [
    requiere_playwright,
    pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="sin pdftoppm"),
]
PAGINAS = 12  # largo: con pocas páginas no se ve si se piden las que no tocan


def _pdf() -> bytes:
    objs = [
        "<</Type/Catalog/Pages 2 0 R>>",
        f"<</Type/Pages/Kids[{' '.join(f'{4 + 2 * i} 0 R' for i in range(PAGINAS))}]/Count {PAGINAS}>>",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    for i in range(PAGINAS):
        texto = f"BT /F 60 Tf 60 700 Td (Pagina {i + 1}) Tj ET"
        objs += [
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents {5 + 2 * i} 0 R"
            "/Resources<</Font<</F 3 0 R>>>>>>",
            f"<</Length {len(texto)}>>stream\n{texto}\nendstream ",
        ]
    cuerpo = "".join(f"{i + 1} 0 obj{o}endobj\n" for i, o in enumerate(objs))
    return f"%PDF-1.4\n{cuerpo}trailer<</Root 1 0 R>>\n%%EOF\n".encode()


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("pdf")
    fuentes = tmp / "fuentes"
    fuentes.mkdir()
    (fuentes / "a.pdf").write_bytes(_pdf())
    vis = Visuales(tmp / "v", [fuentes]).guardar(
        {"ruta": str(fuentes / "a.pdf"), "titulo": "Informe"}
    )
    with servidor(tmp, Store(tmp / "t.db"), None) as url:
        return guion(
            "pdf_navegador.js", url, carpeta_capturas(tmp), extra=[json.dumps(vis)], timeout=120
        )


def test_abrir_aparte_va_con_enlace_firmado(res: dict[str, Any]) -> None:
    estados = [(p["ruta"], p["estado"]) for p in res["pedidas"]]
    assert ("/api/visuales/<id>/enlace", 200) in estados  # pide el enlace firmado
    assert ("/api/visuales/<id>?t=<firma>", 200) in estados  # y el PDF va con él
    assert res["sinCookie"] == 401  # sin la cookie ni el enlace, nada


def test_la_portada_dice_que_es_un_pdf(res: dict[str, Any]) -> None:
    larga = "PDF · Toca para verlo entero"
    assert res["senal"] == {
        "tarjeta": larga,
        "mini": "PDF",
        "feed": larga,
        "sinVista": [None, None, None],  # la placa ya lo dice, y taparía el nombre
        "imagen": None,
    }


def test_se_ve_entero_y_se_recorre(res: dict[str, Any]) -> None:
    assert res["errores"] == []
    assert res["abre"]["pagina"] == f"1 / {PAGINAS}"
    for paso in ("abre", "baja", "ampliadoPdf", "atrasPdf", "final", "ruedaLlega"):
        assert res[paso]["enBlanco"] == 0, paso  # todo lo que se ve está pintado
    assert res["baja"]["abierto"] and res["baja"]["y"] < res["abre"]["y"]
    assert res["final"]["pagina"] == f"{PAGINAS} / {PAGINAS}"  # llegar al final no lo cierra
    assert res["final"]["final"] is True


def test_en_el_final_tirar_hacia_arriba_cierra(res: dict[str, Any]) -> None:
    assert res["cierraDedo"]["abierto"] is False
    assert res["ruedaLlega"]["pagina"] == f"{PAGINAS} / {PAGINAS}"
    assert res["cierraRueda"]["abierto"] is False


def test_atras_quita_el_zoom_y_despues_cierra(res: dict[str, Any]) -> None:
    for clase in ("Pdf", "Imagen"):
        assert res[f"ampliado{clase}"]["zoom"] == 2.5, clase
        assert res[f"atras{clase}"]["abierto"] and res[f"atras{clase}"]["zoom"] == 1, clase
        assert res[f"atrasOtra{clase}"]["abierto"] is False, clase
        # Cerrar con la ✕ estando ampliado no deja entradas de más en el historial.
        assert res[f"historial{clase}"] is None, clase
    assert res["ampliadoPdf"]["pagina"] == res["atrasPdf"]["pagina"]
