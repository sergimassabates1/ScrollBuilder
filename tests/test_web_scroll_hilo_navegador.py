"""El hilo del chat no se mueve solo y una flecha baja al final, en un navegador real.

El tablero repinta la página en cada cambio de datos y sacaba el hilo del documento: el scroll volvía
arriba un instante y los HTML incrustados se recargaban. Playwright para Node; sin él, se salta."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_el_hilo_no_se_mueve_solo_y_la_flecha_baja_al_final(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("sessions", "sa", {"scope": "demo", "title": "Larga", "owner": "ana"}, None)
    for i in range(12):
        run = {
            "session": "sa",
            "status": "done",
            "prompt": f"Pregunta {i}",
            "steps": [{"type": "text", "text": f"Párrafo {i}.\n\n" * 12}],
            "createdAt": f"2026-01-01T10:{i:02d}:00.000Z",
        }
        store.set("runs", f"r{i:02d}", run, None)
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res: dict[str, Any] = guion(
            "scroll_hilo_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["alAbrir"] == {"fondo": True, "flecha": False}
    assert res["pegado"] == {"sigue": True, "quieto": True}
    assert res["arriba"]["flecha"]  # sin estar abajo del todo, sale la flecha
    assert res["saltos"] == []  # repintar no mueve el scroll en ningún fotograma
    assert res["cargas"] == {"chat": 1, "cartas": 1}  # ni recarga los marcos
    assert abs(res["trasRecargarHilo"]) <= 2  # rehacer el hilo deja a la vista lo mismo
    assert res["trasFeed"] == [
        700,
        700,
    ]  # recargado con otra vista delante, se vuelve al mismo sitio
    assert res["trasRepetir"] == 0  # ni la reconexión del directo sube a quien lee
    assert res["trasFlecha"] == {"fondo": True, "flecha": False}
    assert res["errores"] == []
