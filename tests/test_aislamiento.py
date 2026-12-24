"""PLU-25: los tests no heredan las rutas a los datos reales de quien los lanza."""

import os
import tempfile
from pathlib import Path


def test_el_entorno_no_apunta_a_datos_reales() -> None:
    assert "BANDEJA_DB" not in os.environ and "SB_TABLERO_DB" not in os.environ
    temporal = Path(tempfile.gettempdir()).resolve()
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "SB_DATA_DIR"):
        assert Path(os.environ[var]).resolve().is_relative_to(temporal), var
