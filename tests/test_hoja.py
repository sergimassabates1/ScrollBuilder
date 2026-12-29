"""Los HTML que se enseñan: su firma siempre, y el diseño de la app solo si no traen CSS propio."""

from pathlib import Path

import pytest

from bandeja import hoja
from bandeja.visuales import Visuales

HOJA = b".cifras"
PROPIO = b"<!doctype html><style>p{color:red}</style><p>Hola</p></html>"


@pytest.mark.parametrize(
    ("html", "con_hoja"),
    [
        (b"<h1>Informe</h1>", True),
        (b'<p style="color:red">Informe</p>', True),
        (PROPIO, False),
        (b'<LINK rel="stylesheet" href="data:text/css,p{}"><p>x</p>', False),
    ],
)
def test_firma_siempre_y_hoja_solo_sin_css_propio(html: bytes, con_hoja: bool) -> None:
    vestido = hoja.vestir(html)

    assert vestido.startswith(html)  # lo escrito no se toca: se añade al final
    assert vestido.count(b"<sb-firma>") == 1 and b"by <b>Scroll Builder</b>" in vestido
    assert (HOJA in vestido) is con_hoja
    assert hoja.vestir(vestido) == vestido  # enseñarlo otra vez no lo firma dos veces


def test_un_utf16_se_queda_como_esta() -> None:
    html = "<p>ñ</p>".encode("utf-16")
    assert hoja.vestir(html) == html


def test_se_firma_la_copia_y_no_el_fichero_de_quien_lo_ensena(tmp_path: Path) -> None:
    ruta = tmp_path / "informe.html"
    ruta.write_bytes(PROPIO)
    alm = Visuales(tmp_path / "v", (tmp_path,))

    meta = alm.meta(alm.guardar({"ruta": str(ruta), "titulo": "Informe"})["id"])

    copia = Path(meta["ruta"])
    assert copia.read_bytes() == hoja.vestir(PROPIO)
    assert meta["tamano"] == copia.stat().st_size and copia.stat().st_mode & 0o777 == 0o600
    assert ruta.read_bytes() == PROPIO
