"""El carrusel de imágenes, en un navegador real.

Cubre las opciones con imagen de una pregunta (en la Bandeja y en el chat), las imágenes de
`imaginar` y los visuales de una tarea con pregunta: de izquierda a derecha, con las opciones A, B,
C, D debajo. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import (
    carpeta_capturas,
    guion,
    png,
    requiere_playwright,
    servidor,
)

from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = requiere_playwright
N_PREGUNTA = 6
N_IMAGINAR = 5
N_TAREA = 4


def _datos(tmp_path: Path) -> Store:
    fuentes = tmp_path / "fuentes"
    fuentes.mkdir()
    vis = Visuales(tmp_path / "v", [fuentes])
    ids = []
    for k in range(N_PREGUNTA):
        png(fuentes / f"c{k}.png", k)
        ids.append(
            vis.guardar(
                {"ruta": str(fuentes / f"c{k}.png"), "titulo": f"Concepto {k}", "origen": "dibujo"}
            )["id"]
        )
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC)
    at = (ahora - timedelta(hours=1)).isoformat(timespec="seconds").replace("+00:00", "Z")
    fin = (ahora - timedelta(minutes=50)).isoformat(timespec="seconds").replace("+00:00", "Z")
    store.set(
        "tasks",
        "PRJ-200",
        {
            "scope": "demo",
            "status": "blocked-question",
            "title": "Elegir el logo",
            "question": {
                "to": "yo",
                "text": "¿Con cuál seguimos?",
                "options": ["A · el primero", "B · el segundo"],
                "visuales": ids[:N_TAREA],
                "at": at,
            },
        },
        None,
    )
    letras = "ABCDEFGH"
    preg = [
        {
            "question": "¿Qué concepto de logo seguimos?",
            "header": "Logo",
            "multiSelect": False,
            "options": [
                {
                    "label": f"Concepto {letras[k]}" + (" (Recomendada)" if k == 2 else ""),
                    "description": f"Trazo {k}",
                    "imagen": ids[k],
                }
                for k in range(N_PREGUNTA)
            ],
        }
    ]
    pasos = {
        "preg": {
            "type": "tool",
            "id": "t-preg",
            "name": "mcp__bandeja__preguntar",
            "input": {},
            "output": "ok",
            "pregunta": preg,
        },
        "imag": {
            "type": "tool",
            "id": "t-imag",
            "name": "mcp__bandeja__imaginar",
            "input": {},
            "output": "ok",
            "visuales": [
                {"id": ids[k], "clase": "imagen", "titulo": f"Concepto {k}", "origen": "generada"}
                for k in range(N_IMAGINAR)
            ],
        },
    }
    for caso, titulo in (("preg", "Charla preg"), ("imag", "Charla imag")):
        sid = f"s-{caso}"
        store.set("sessions", sid, {"scope": "demo", "title": titulo, "createdAt": at}, None)
        store.set(
            "runs",
            f"run-{sid}",
            {
                "session": sid,
                "status": "done",
                "createdAt": at,
                "endedAt": fin,
                "steps": [pasos[caso]],
            },
            None,
        )
        if caso == "preg":
            doc = store.get("sessions", sid)
            assert doc is not None
            store.update(
                "sessions",
                sid,
                {"preguntaPendiente": {"run": f"run-{sid}", "tool": "t-preg", "at": at}},
                doc["version"],
            )
    return store


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp_path = tmp_path_factory.mktemp("carrusel")
    store = _datos(tmp_path)
    with servidor(tmp_path, store) as url:
        return guion("carrusel_navegador.js", url, carpeta_capturas(tmp_path))


@pytest.mark.parametrize("pantalla", ["pc", "movil"])
def test_la_pregunta_con_imagenes_es_un_carrusel_con_las_opciones_debajo(
    res: dict[str, Any], pantalla: str
) -> None:
    for donde in ("bandeja", "chat_pregunta"):
        x = res[pantalla][donde]
        assert x["n"] == N_PREGUNTA and x["visibles"] == 1, donde  # una a la vista, no una rejilla
        assert x["letras"] == list("ABCDEF") and x["actual"] == "A", donde
        assert x["filasOpcion"] == list("ABCDEF"), donde  # las opciones, debajo, con su letra
        assert x["pie"] == "A · Concepto A" and x["elegir"] == "Elegir la A", donde
        assert x["desborde"] is False, donde


@pytest.mark.parametrize("pantalla", ["pc", "movil"])
def test_flecha_letra_y_opcion_mueven_el_carrusel(res: dict[str, Any], pantalla: str) -> None:
    r = res[pantalla]
    assert (
        r["tras_flecha"]["actual"] == "B"
        and r["tras_flecha"]["scrollLeft"] == r["tras_flecha"]["ancho"]
    )
    assert r["marcadas_tras_flecha"] == 0  # mirar no es elegir
    assert r["tras_letra"]["actual"] == "D" and r["tras_letra"]["visibles"] == 1
    assert r["tras_elegir"] == {"marcada": 3, "boton": "✓ Elegida: la D", "letraElegida": 3}
    assert (
        r["marcada_tras_opcion"] == 1 and r["tras_opcion"]["actual"] == "B"
    )  # marcar la B lleva a la B
    assert r["visorAbierto"] is True  # tocar la imagen la abre en grande


@pytest.mark.parametrize("pantalla", ["pc", "movil"])
def test_las_imagenes_de_imaginar_van_en_carrusel_no_en_rejilla(
    res: dict[str, Any], pantalla: str
) -> None:
    r = res[pantalla]
    x = r["chat_imaginar"]
    assert x["n"] == N_IMAGINAR and x["visibles"] == 1 and x["letras"] == list("ABCDE")
    assert r["imaginar_sin_grid"] is True and x["desborde"] is False
    assert r["imaginar_tras_deslizar"]["actual"] == "B"
    # El visor grande pasa de una a otra (flecha y dedo) y «atrás» sale de las imágenes dejando el chat.
    assert [r["visor_cuenta_0"], r["visor_cuenta_1"], r["visor_cuenta_2"]] == [
        f"2 de {N_IMAGINAR}",
        f"3 de {N_IMAGINAR}",
        f"4 de {N_IMAGINAR}",
    ]
    assert r["visor_historial"] == 1
    assert r["visor_cerrado_con_atras"] is True and r["visor_chat_sigue"] is True


@pytest.mark.parametrize("pantalla", ["pc", "movil"])
def test_los_visuales_de_una_tarea_de_la_bandeja_van_en_carrusel(
    res: dict[str, Any], pantalla: str
) -> None:
    x = res[pantalla]["tarea"]
    assert x["n"] == N_TAREA and x["visibles"] == 1 and x["letras"] == list("ABCD")
    assert x["desborde"] is False
