"""La parte pura de la estación de «En directo» (`web/directo-vias.js`), con Node."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

import bandeja

JS = Path(bandeja.__file__).resolve().parent / "web" / "directo-vias.js"

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="sin node")


def _estacion(datos: dict[str, Any]) -> dict[str, Any]:
    guion = (
        f"const m = require({json.dumps(str(JS))});"
        f"const e = m.estacion({json.dumps(datos)}, new Date('2030-05-10T12:00:00'));"
        "process.stdout.write(JSON.stringify(e));"
    )
    r = subprocess.run(["node", "-e", guion], capture_output=True, text=True, check=True)
    salida: dict[str, Any] = json.loads(r.stdout)
    return salida


def test_la_fila_acaba_en_lo_que_antes_sale_y_solo_cuenta_lo_publicado_hoy() -> None:
    """Si falla, el turno sale al revés, lo apartado cuenta como fila o «hoy» arrastra otros días."""
    cambios = [
        {"titulo": t, "estacion": e, "at": at}
        for t, e, at in [
            ("probando", "probando", "2030-05-10T09:00:00"),
            ("lista vieja", "lista", "2030-05-10T09:00:00"),
            ("lista nueva", "lista", "2030-05-10T10:00:00"),
            ("sin revisar", "revision", "2030-05-10T09:00:00"),
            ("roto", "apartado", "2030-05-10T09:00:00"),
            ("hoy", "vivo", "2030-05-10T08:00:00"),
            ("antes", "vivo", "2030-05-08T08:00:00"),
        ]
    ]
    e = _estacion({"cola": True, "cambios": cambios})
    assert [c["titulo"] for c in e["fila"]] == [
        "sin revisar",
        "lista nueva",
        "lista vieja",
        "probando",
    ]
    assert [c["titulo"] for c in e["vivo"]] == ["hoy"] and len(e["apartados"]) == 1
