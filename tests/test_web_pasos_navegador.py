"""Varias preguntas seguidas de una misma consulta, como carrusel de pasos, en un navegador real.

Una pregunta a la vista, contador «1/3» con un punto por pregunta, «Siguiente» hasta la última y una sola
respuesta con todo. Con una sola pregunta, la tarjeta es la de siempre. Playwright para Node
(`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def _q(header: str) -> dict[str, Any]:
    return {
        "question": f"¿Qué hacemos con {header}?",
        "header": header,
        "multiSelect": False,
        "options": [
            {"label": f"{header} sí (Recomendada)", "description": "Lo normal."},
            {"label": f"{header} no", "description": "Lo contrario."},
        ],
    }


def _datos(tmp_path: Path) -> Store:
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC)
    for i, (caso, preg) in enumerate(
        {"una": [_q("Solo")], "tres": [_q("Kit"), _q("Plazo"), _q("Dinero")]}.items()
    ):
        sid = f"s-{caso}"
        at = (ahora - timedelta(hours=2 + i)).isoformat(timespec="seconds").replace("+00:00", "Z")
        store.set(
            "sessions", sid, {"scope": "demo", "title": f"Charla ({caso})", "createdAt": at}, None
        )
        paso = {
            "type": "tool",
            "id": f"t-{caso}",
            "name": "mcp__bandeja__preguntar",
            "input": {},
            "output": "ok",
            "pregunta": preg,
        }
        store.set(
            "runs",
            f"run-{sid}",
            {"session": sid, "status": "done", "createdAt": at, "steps": [paso]},
            None,
        )
        doc = store.get("sessions", sid)
        assert doc is not None
        pend = {"run": f"run-{sid}", "tool": f"t-{caso}", "at": at}
        store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])
    return store


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp_path = tmp_path_factory.mktemp("pasos")
    store = _datos(tmp_path)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        return guion("pasos_navegador.js", url, carpeta_capturas(tmp_path), timeout=180)


@pytest.mark.parametrize("vista", ["pc", "movil"])
def test_tres_preguntas_son_un_carrusel_con_contador_y_una_sola_respuesta(
    res: dict[str, Any], vista: str
) -> None:
    x = res[vista]
    assert x["unaSinPasos"] is True  # con una sola pregunta, nada cambia
    assert x["cuenta"] == ["1/3", "3/3"]
    assert x["visibles"][0] == [True, False, False]  # una sola a la vista
    # Un cambio de ancho que repinta la Bandeja (y de vuelta) no devuelve la tarjeta a la 1/3 ni la desalinea.
    assert x["trasRepintar"] == "2/3" and x["inertFuera"] == [True, False, True]
    assert x["trasRestaurar"] == ["2/3", [False, True, False]]
    assert x["trasOcultar"] == [
        "2/3",
        [False, True, False],
        False,
    ]  # tras ocultarla y volver a mostrarla
    assert x["botones"] == ["Siguiente", "Enviar"] and x["anteriorOculto"] is True
    assert x["faltaAviso"] == "Elige una opción en «Kit»." and x["faltaCuenta"] == "1/3"
    assert x["visibles"][1:] == [[True, False, False], [False, True, False], [False, False, True]]
    assert x["anteriorVisible"] is True
    assert x["respuestas"] == ["Kit", "Plazo", "Dinero"]  # un solo envío con las tres
    assert x["texto"].count("\n- ") == 3
    assert x["desborde"] is False and x["errores"] == []
