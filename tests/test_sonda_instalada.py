"""Sonda temporal de SB-602: lee un fichero junto al paquete que no viaja en él. Se revierte."""

from pathlib import Path

import bandeja


def test_sonda_lee_junto_al_paquete() -> None:
    assert (Path(bandeja.__file__).resolve().parents[2] / "docs" / "privacy.md").is_file()
