"""Con dos pestañas, la segunda no ofrece transcribir ni descartar la grabación de una que sigue viva
(SB-920), en un navegador real: IndexedDB y Web Locks de verdad y micro de mentira de Chromium.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from collections.abc import Iterator
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_web_sin_perdida_navegador import OidoFalso

from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("audio-dos-pestanas")
    store = Store(tmp_path / "t.db")
    sesion = {"scope": "demo", "title": "Conversación A", "task": None, "owner": "ana"}
    store.set("sessions", "sa", {**sesion, "started": True}, None)
    with servidor(tmp_path, store, RunnerFalso(store), transcriptor=OidoFalso()) as url:
        res = guion("audio_dos_pestanas_navegador.js", url, carpeta_capturas(tmp_path), timeout=180)
    yield res


@pytest.mark.parametrize("estado", ["grabando", "esperando", "fallido"])
def test_la_segunda_pestana_no_toca_el_audio_de_una_viva_y_lo_hereda_al_cerrarla(
    corrida: dict[str, Any], estado: str
) -> None:
    """Antes, su tira ofrecía «Descartar» sobre una grabación en uso: un toque la borraba."""
    caso = corrida[estado]
    if estado != "grabando":  # la primera sí lo tenía pendiente
        assert "Dictado de" in caso["enLaPrimera"]
    assert caso["conLaPrimeraViva"] == ""
    assert "Dictado de" in caso["alCerrarla"]
    assert "Dictado recuperado" in caso["trasTranscribir"]
    assert corrida["errores"] == []
