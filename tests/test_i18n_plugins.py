"""Los plugins que trae Scroll Builder valen en los dos idiomas: una traducción que rompa una
skill deja la lista de recomendados vacía."""

from pathlib import Path

import pytest

from bandeja import i18n, plugins


@pytest.mark.parametrize("idioma", ["en", "es"])
def test_los_incluidos_valen_y_cambian_de_idioma(tmp_path: Path, idioma: str) -> None:
    i18n.fijar(idioma)
    try:
        recomendados = plugins.Plugins(tmp_path).recomendados()["plugins"]
    finally:
        i18n.fijar("es")
    nombres = {p["id"]: p["nombre"] for p in recomendados}
    assert (
        nombres["planifica-tu-semana"]
        == {
            "en": "Plan your week",
            "es": "Planifica tu semana",
        }[idioma]
    )
    assert len(recomendados) == 4
