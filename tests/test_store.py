from pathlib import Path

import pytest

from bandeja.store import Store, VersionConflict


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def test_set_crea_version_1(store: Store) -> None:
    doc = store.set("tasks", "A", {"x": 1}, None)
    assert doc["version"] == 1
    assert store.get("tasks", "A") == {"id": "A", "version": 1, "data": {"x": 1}}


def test_set_existente_sin_if_version_falla(store: Store) -> None:
    store.set("tasks", "A", {"x": 1}, None)
    with pytest.raises(VersionConflict):
        store.set("tasks", "A", {"x": 2}, None)


def test_update_con_version_vieja_falla(store: Store) -> None:
    store.set("tasks", "A", {"x": 1}, None)
    store.update("tasks", "A", {"y": 1}, 1)
    store.update("tasks", "A", {"y": 2}, 2)
    with pytest.raises(VersionConflict) as exc:
        store.update("tasks", "A", {"y": 3}, 1)
    assert exc.value.current == 3


def test_update_inexistente_falla(store: Store) -> None:
    with pytest.raises(VersionConflict) as exc:
        store.update("tasks", "Z", {"y": 1}, 1)
    assert exc.value.current is None


def test_update_delete_marker(store: Store) -> None:
    store.set("tasks", "A", {"a": 1, "b": 2}, None)
    doc = store.update("tasks", "A", {"a": {"__delete__": True}, "c": 3}, 1)
    assert doc["data"] == {"b": 2, "c": 3}
    assert doc["version"] == 2


def test_delete(store: Store) -> None:
    store.set("tasks", "A", {"a": 1}, None)
    with pytest.raises(VersionConflict):
        store.delete("tasks", "A", 7)
    store.delete("tasks", "A", 1)
    assert store.get("tasks", "A") is None


def test_batch_atomico(store: Store) -> None:
    store.set("tasks", "A", {"a": 1}, None)
    with pytest.raises(VersionConflict):
        store.batch(
            [
                {"op": "set", "collection": "tasks", "doc_id": "B", "data": {"b": 1}},
                {
                    "op": "update",
                    "collection": "tasks",
                    "doc_id": "A",
                    "data": {"a": 2},
                    "if_version": 9,
                },
            ]
        )
    assert store.get("tasks", "B") is None
    assert store.get("tasks", "A")["data"] == {"a": 1}  # type: ignore[index]


def test_batch_ok(store: Store) -> None:
    docs = store.batch(
        [
            {"op": "set", "collection": "tasks", "doc_id": "B", "data": {"b": 1}},
            {"op": "set", "collection": "config", "doc_id": "main", "data": {"v": 5}},
        ]
    )
    assert [d["id"] for d in docs] == ["B", "main"]


def test_changes_since(store: Store) -> None:
    store.set("tasks", "A", {"a": 1}, None)
    store.update("tasks", "A", {"a": 2}, 1)
    store.set("tasks", "B", {"b": 1}, None)
    seq, cambios = store.changes_since(0)
    assert seq == 3
    assert cambios == [("tasks", "A"), ("tasks", "A"), ("tasks", "B")]
    seq2, cambios2 = store.changes_since(seq)
    assert (seq2, cambios2) == (3, [])


def test_list_ordenado_y_query(store: Store) -> None:
    store.set("tasks", "B", {"owner": "yo", "status": "frontier"}, None)
    store.set("tasks", "A", {"owner": "cto", "status": "done"}, None)
    store.set("tasks", "C", {"owner": "yo", "status": "done"}, None)
    assert [d["id"] for d in store.list("tasks")] == ["A", "B", "C"]
    assert [d["id"] for d in store.query("tasks", [("owner", "==", "yo")])] == ["B", "C"]
    got = store.query("tasks", [("status", "in", ["frontier"]), ("owner", "!=", "cto")])
    assert [d["id"] for d in got] == ["B"]


def test_persiste_entre_instancias(tmp_path: Path) -> None:
    Store(tmp_path / "t.db").set("tasks", "A", {"a": "ñ"}, None)
    assert Store(tmp_path / "t.db").get("tasks", "A")["data"] == {"a": "ñ"}  # type: ignore[index]


def test_ids_con_ruta_rechazados(store: Store) -> None:
    for coll, doc_id in (("tasks", "../x"), ("tasks", ".."), ("../etc", "a"), ("tasks", "a/b")):
        with pytest.raises(ValueError):
            store.set(coll, doc_id, {}, None)


def test_if_version_bool_rechazado(store: Store) -> None:
    store.set("tasks", "A", {}, None)
    with pytest.raises(ValueError):
        store.update("tasks", "A", {}, True)  # type: ignore[arg-type]


def test_query_in_exige_lista(store: Store) -> None:
    store.set("tasks", "A", {"status": "frontier"}, None)
    store.set("tasks", "B", {}, None)
    assert [d["id"] for d in store.query("tasks", [("status", "in", ["frontier"])])] == ["A"]
    with pytest.raises(ValueError):
        store.query("tasks", [("status", "in", "front")])


def test_changes_since_no_pierde_cambios_concurrentes(tmp_path: Path) -> None:
    import threading

    path = tmp_path / "c.db"
    Store(path)
    total = 300

    def escribir() -> None:
        s = Store(path)
        for i in range(total):
            s.set("tasks", f"T{i}", {}, None)

    lector = Store(path)
    hilo = threading.Thread(target=escribir)
    hilo.start()
    vistos: list[tuple[str, str]] = []
    seq = 0
    while hilo.is_alive():
        seq, nuevos = lector.changes_since(seq)
        vistos += nuevos
    hilo.join()
    seq, nuevos = lector.changes_since(seq)
    vistos += nuevos
    assert len(vistos) == total


def test_ids_que_empiezan_por_punto_rechazados(store: Store) -> None:
    for coll, doc_id in ((".sb-volcado", "a"), (".git", "a"), ("tasks", ".oculto")):
        with pytest.raises(ValueError):
            store.set(coll, doc_id, {}, None)
    assert store.set("tasks", "a.b", {}, None)["version"] == 1


def test_list_in_filtra_por_un_campo_de_texto(store: Store) -> None:
    store.set("runs", "r1", {"status": "running", "steps": ["x" * 10]}, None)
    store.set("runs", "r2", {"status": "done"}, None)
    store.set("runs", "r3", {"status": "queued"}, None)
    store.set("otra", "r4", {"status": "running"}, None)
    assert [d["id"] for d in store.list_in("runs", "status", ["running", "queued"])] == ["r1", "r3"]
    assert store.list_in("runs", "status", []) == []
    muchos = [f"v{i}" for i in range(1200)]  # más del lote de SQLite
    assert [d["id"] for d in store.list_in("runs", "status", [*muchos, "done"])] == ["r2"]
    with pytest.raises(ValueError, match="campo no válido"):
        store.list_in("runs", "status') OR 1=1 --", ["x"])


def test_consulta_por_sesion_usa_el_indice_y_no_recorre_la_coleccion(store: Store) -> None:
    # Con `ORDER BY id` en SQL, SQLite recorría todos los runs por su clave y se saltaba el índice:
    # abrir una conversación leía y decodificaba cientos de MB.
    import sqlite3

    from bandeja.store import _a_sql

    store.set("runs", "r1", {"session": "s1", "steps": ["x"]}, None)
    filtro, params = _a_sql("session", "==", "s1")  # type: ignore[misc]
    con = sqlite3.connect(store.path)
    plan = " ".join(
        str(f[3])
        for f in con.execute(
            f"EXPLAIN QUERY PLAN SELECT id, version, data FROM docs WHERE coll = ? AND {filtro}",
            ("runs", *params),
        )
    )
    assert "docs_coll_session" in plan
    con.close()


def test_el_cid_de_un_mensaje_se_busca_por_indice(store: Store) -> None:
    """Si buscar el `cid` recorriera todos los runs (cada uno con sus `steps`), cada mensaje enviado
    desde la web decodificaría cientos de MB."""
    import sqlite3

    from bandeja.store import _a_sql

    store.set("runs", "r1", {"session": "s1", "cid": "abc-12345"}, None)
    filtro, params = _a_sql("cid", "==", "abc-12345")  # type: ignore[misc]
    con = sqlite3.connect(store.path)
    plan = " ".join(
        str(f[3])
        for f in con.execute(
            f"EXPLAIN QUERY PLAN SELECT id, version, data FROM docs WHERE coll = ? AND {filtro}",
            ("runs", *params),
        )
    )
    assert "docs_coll_cid" in plan
    con.close()


def test_query_sigue_devolviendo_los_docs_por_id(store: Store) -> None:
    for i in ("r3", "r1", "r2"):
        store.set("runs", i, {"session": "s1"}, None)
    store.set("runs", "r9", {"session": "otra"}, None)
    assert [d["id"] for d in store.query("runs", [("session", "==", "s1")])] == ["r1", "r2", "r3"]


def test_get_many_lee_solo_los_pedidos(store: Store) -> None:
    for i in ("a", "b", "c"):
        store.set("runs", i, {"n": i}, None)
    assert [d["id"] for d in store.get_many("runs", ["c", "a", "no-existe"])] == ["a", "c"]
    assert store.get_many("runs", []) == []
