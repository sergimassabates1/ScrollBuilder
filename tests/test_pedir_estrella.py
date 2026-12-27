"""La estrella se pide una sola vez, y solo después de que la app haya servido."""

from pathlib import Path

from bandeja.pedir_estrella import TRAS_RESPUESTAS, apuntar, mostrada, toca
from bandeja.store import Store


def test_toca_desde_la_quinta_y_se_apaga_al_ensenarla(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    antes = [apuntar(store) for _ in range(TRAS_RESPUESTAS)]
    assert antes == [False] * (TRAS_RESPUESTAS - 1) + [True]
    # mientras no se vea, sigue pendiente
    assert toca(store) and apuntar(store)
    mostrada(store)
    # otra pestaña u otro dispositivo, con la misma base: no vuelve a salir
    otro = Store(tmp_path / "t.db")
    assert not toca(otro) and not apuntar(otro)
