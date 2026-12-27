"""La estrella se pide una sola vez, y solo después de que la app haya servido."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bandeja.pedir_estrella import TRAS_RESPUESTAS, apuntar, reservar, toca
from bandeja.store import Store


def test_toca_desde_la_quinta_y_solo_la_apunta_uno(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    antes = [apuntar(store) for _ in range(TRAS_RESPUESTAS)]
    assert antes == [False] * (TRAS_RESPUESTAS - 1) + [True]
    # mientras nadie la apunte, sigue pendiente
    assert toca(store) and apuntar(store)
    assert reservar(store)
    assert not reservar(store)
    # otra pestaña u otro dispositivo, con la misma base: no vuelve a salir
    otro = Store(tmp_path / "t.db")
    assert not toca(otro) and not apuntar(otro)


def test_antes_de_la_quinta_no_se_puede_apuntar(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    assert not reservar(store)
    apuntar(store)
    assert not reservar(store)


def test_a_la_vez_solo_gana_uno(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for _ in range(TRAS_RESPUESTAS):
        apuntar(store)
    with ThreadPoolExecutor(8) as hilos:
        ganan = list(hilos.map(lambda _: reservar(Store(tmp_path / "t.db")), range(8)))
    assert ganan.count(True) == 1
