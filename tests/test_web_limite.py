"""Lo que dice la caja del límite de uso (`web/limite.js`, la parte sin DOM)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).parents[1] / "src" / "bandeja" / "web" / "limite.js"
AHORA = "2026-03-10T10:00:00"


@pytest.mark.parametrize(
    ("limite", "al", "estado", "botones"),
    [
        ({"tipo": "five_hour", "h": 5, "sePuedeEsperar": True}, None, "hora", ["enviar"]),
        ({"tipo": "seven_day_opus", "h": 100, "sePuedeEsperar": True}, None, "modelo",
         ["enviar", "otro"]),
        ({"tipo": "five_hour", "h": 5, "sePuedeEsperar": True}, {"h": 5}, "programado",
         ["anular"]),
        ({"tipo": "overage", "gasto": True, "sePuedeEsperar": False}, None, "gasto", []),
        ({"tipo": "overage", "gasto": True, "h": -1, "sePuedeEsperar": False}, None, "gasto", []),
        ({"tipo": "", "sePuedeEsperar": False}, None, "sinhora", ["reintentar"]),
        ({"tipo": "five_hour", "h": -1, "sePuedeEsperar": True}, None, "pasada", ["enviar"]),
        ({"tipo": "five_hour", "h": -1, "sePuedeEsperar": False}, None, "sinboton", []),
    ],
)  # fmt: skip
def test_cada_limite_dice_lo_suyo(
    limite: dict[str, object], al: dict[str, int] | None, estado: str, botones: list[str]
) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("sin node")
    guion = f"""
    const L = require({json.dumps(str(JS))});
    const ahora = new Date({json.dumps(AHORA)});
    const poner = (o) => o && o.h !== undefined
      ? {{ ...o, hasta: new Date(ahora.getTime() + o.h * 3600e3).toISOString() }} : o;
    const v = L.caja(poner({json.dumps(limite)}), poner({json.dumps(al)}), ahora);
    console.log(JSON.stringify(v));
    """
    r = subprocess.run([node, "-e", guion], capture_output=True, text=True, check=True)
    v = json.loads(r.stdout)
    assert (v["estado"], [b["id"] for b in v["botones"]]) == (estado, botones)
