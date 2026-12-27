"""La estrella se pide una sola vez, y solo después de que la app haya servido."""

from pathlib import Path

from bandeja.pedir_estrella import TRAS_RESPUESTAS, apuntar
from bandeja.store import Store


def test_pide_una_sola_vez_tras_varias_respuestas(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    pedidas = [apuntar(store) for _ in range(TRAS_RESPUESTAS * 3)]
    assert pedidas.index(True) == TRAS_RESPUESTAS - 1
    assert pedidas.count(True) == 1
    # otra pestaña u otro dispositivo, con la misma base: no vuelve a salir
    assert apuntar(Store(tmp_path / "t.db")) is False
