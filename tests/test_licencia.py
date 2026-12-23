"""La licencia MIT viaja dentro del paquete."""

import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def test_licencia_mit_declarada_y_en_el_paquete() -> None:
    proyecto = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert proyecto["license"] == "MIT"
    assert proyecto["license-files"] == ["LICENSE"]
    texto = (RAIZ / "LICENSE").read_text(encoding="utf-8")
    assert texto.startswith("MIT License")
    assert "Copyright (c) 2026 Los autores de bandeja" in texto
