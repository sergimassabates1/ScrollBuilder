"""Sin proveedor de imágenes (lo normal al crear el primer plugin), el aviso sale en el idioma de
la app, tanto en la herramienta `imaginar` como en el generador."""

from pathlib import Path

import pytest

from bandeja import i18n, mcp_bandeja
from bandeja.imagen import generador


@pytest.mark.parametrize(
    ("idioma", "esperado"),
    [("en", "no active image provider"), ("es", "no hay ningún proveedor de imágenes activo")],
)
def test_imaginar_sin_proveedor(
    monkeypatch: pytest.MonkeyPatch, idioma: str, esperado: str
) -> None:
    monkeypatch.setattr(mcp_bandeja, "_proveedor_imagen", lambda: None)
    i18n.fijar(idioma)
    try:
        salida = mcp_bandeja._imaginar({"prompt": "a", "titulo": "b"})
    finally:
        i18n.fijar("es")
    assert salida["isError"]
    assert esperado in salida["content"][0]["text"].lower()


def test_el_generador_sin_proveedor_en_ingles(tmp_path: Path) -> None:
    class SinNinguno:
        def imagen_activa(self) -> None:
            return None

    i18n.fijar("en")
    try:
        with pytest.raises(generador.SinProveedor) as error:
            generador.generar("a", integraciones=SinNinguno(), salida=tmp_path)  # type: ignore[arg-type]
    finally:
        i18n.fijar("es")
    assert str(error.value).startswith("There is no active image provider")
