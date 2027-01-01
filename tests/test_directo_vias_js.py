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
        "e.grupos = m.porProyecto(e.apartado); e.filas = m.filas(e); e.sitios = [0, 7, 8, 15, 16].map(m.sitio);"
        "process.stdout.write(JSON.stringify(e));"
    )
    r = subprocess.run(["node", "-e", guion], capture_output=True, text=True, check=True)
    salida: dict[str, Any] = json.loads(r.stdout)
    return salida


def test_cada_cambio_cuenta_en_su_paso_y_solo_lo_publicado_hoy() -> None:
    """Si falla, una cifra del camino no es la de su paso o «Publicados» arrastra otros días."""
    cambios = [
        {"titulo": t, "estacion": e, "at": at}
        for t, e, at in [
            ("probando", "probando", "2030-05-10T09:00:00"),
            ("en fila", "lista", "2030-05-10T09:00:00"),
            ("sin revisar", "revision", "2030-05-10T09:00:00"),
            ("hoy", "vivo", "2030-05-10T08:00:00"),
            ("antes", "vivo", "2030-05-08T08:00:00"),
        ]
    ]
    e = _estacion({"cola": True, "cambios": cambios})
    assert [c["titulo"] for c in e["pruebas"]] == ["probando", "en fila"]
    assert [c["titulo"] for c in e["revision"]] == ["sin revisar"]
    assert [c["titulo"] for c in e["vivo"]] == ["hoy"] and e["apartado"] == []


def test_lo_que_nadie_arregla_sale_antes_que_lo_que_ya_se_arregla() -> None:
    """Si falla, lo parado del todo queda escondido bajo lo que ya va solo."""
    cambios = [
        {
            "s": s,
            "proyecto": s,
            "titulo": t,
            "estacion": "apartado",
            "desde": desde,
            "arreglo": {"arreglo": a, "desde": "2030-05-10T11:30:00"},
        }
        for s, t, desde, a in [
            ("uno", "va", "2030-05-08T09:00:00", "arreglando"),
            ("dos", "turno", "2030-05-10T09:00:00", "turno"),
            ("dos", "parado", "2030-05-10T10:00:00", "parado"),
            ("dos", "parado viejo", "2030-05-09T10:00:00", "parado"),
        ]
    ]
    e = _estacion({"cola": True, "cambios": cambios})
    assert [(g["proyecto"], [c["titulo"] for c in g["items"]]) for g in e["grupos"]] == [
        ("dos", ["parado viejo", "parado", "turno"]),
        ("uno", ["va"]),
    ]
    assert e["grupos"][1]["items"][0]["lleva"] == 30


def test_la_fila_va_en_el_orden_en_que_sale_y_cada_proyecto_la_suya() -> None:
    """Si falla, el número de una cuenta no es su turno o se mezclan las filas de dos proyectos."""
    cambios = [
        {"s": s, "proyecto": s, "titulo": t, "estacion": e, "turno": turno}
        for s, t, e, turno in [
            ("uno", "sin revisar", "revision", 0),
            ("uno", "segunda", "lista", 2),
            ("dos", "suya", "lista", 1),
            ("uno", "primera", "lista", 1),
            ("uno", "ahora", "probando", 0),
        ]
    ]
    e = _estacion({"cola": True, "cambios": cambios})
    filas = {g["proyecto"]: [c["titulo"] for c in g["items"]] for g in e["filas"]}
    assert filas == {"uno": ["ahora", "primera", "segunda", "sin revisar"], "dos": ["suya"]}
    # De ida y de vuelta: la que gira queda justo encima de la siguiente.
    assert [(x["fila"], x["columna"]) for x in e["sitios"]] == [
        *[(1, 1), (1, 8), (2, 8), (2, 1), (3, 1)]
    ]
