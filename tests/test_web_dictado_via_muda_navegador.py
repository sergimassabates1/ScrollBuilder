"""El navegador puede dejar sin audio el camino rápido del dictado (un error de su salida de sonido):
el texto tiene que salir igual, con lo que graba el MediaRecorder. En un navegador real.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_web_dictado_repaso_navegador import OidoConRepaso

from bandeja.store import Store

pytestmark = requiere_playwright


def test_sin_audio_en_el_camino_rapido_el_dictado_sigue(tmp_path: Path) -> None:
    """Si no, se graba pero el cuadro se queda vacío, y al parar se pierde lo dicho."""
    store = Store(tmp_path / "t.db")
    sesion = {"scope": "demo", "title": "Conversación A", "task": None, "owner": "ana"}
    store.set("sessions", "sa", {**sesion, "started": True}, None)
    with servidor(tmp_path, store, RunnerFalso(store), transcriptor=OidoConRepaso()) as url:
        r = guion("dictado_via_muda_navegador.js", url, carpeta_capturas(tmp_path), timeout=180)
    assert r["errores"] == []
    assert r["mudoEnVivo"] and "seguimos" in r["mudoAlParar"], r
    assert "ola equipo" in r["corto"], r
    assert r["aMitad"] and "seguimos" in r["aMitadAlParar"], r
