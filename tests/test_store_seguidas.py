"""`Store.seguidas`: varias escrituras seguidas vuelcan el WAL una sola vez."""

from pathlib import Path

from bandeja.store import Store


def test_con_seguidas_el_wal_no_se_vuelca_en_cada_escritura(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    wal = tmp_path / "t.db-wal"
    store.set("x", "a", {"n": 1}, None)
    assert not wal.exists()  # cerrar la única conexión vuelca y borra el WAL
    with store.seguidas():
        store.set("x", "b", {"n": 2}, None)
        store.set("x", "c", {"n": 3}, None)
        assert wal.stat().st_size > 0
    assert not wal.exists()
    assert [d["id"] for d in store.list("x")] == ["a", "b", "c"]
