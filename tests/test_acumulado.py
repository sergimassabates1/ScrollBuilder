"""Corrección del consumo guardado de conversaciones retomadas."""

import json
from pathlib import Path

from bandeja import acumulado
from bandeja.store import Store


def _t(n: int) -> dict[str, dict[str, int]]:
    return {"claude-sonnet-5-5": {"input": n, "output": 2 * n}}


def test_los_runs_antiguos_pasan_a_tener_solo_lo_suyo_una_vez(tmp_path: Path) -> None:
    """Si la corrección resta mal, pierde el valor de antes o se repite, el consumo que ve la
    persona por proyecto queda falseado sin vuelta atrás."""
    store = Store(tmp_path / "t.db")
    runs = {
        # Totales acumulados 10, 30, 45 y, retomando desde el primero, 17.
        "a": {"tokens": _t(10)},
        "b": {"tokens": _t(30)},
        "c": {"tokens": _t(45)},
        "d": {"tokens": _t(17)},
        "otra": {"tokens": _t(30), "session": "s2"},
        # Mal formado: no puede tumbar la corrección del resto (ni, con ella, el arranque).
        "roto": {"tokens": {"claude-sonnet-5-5": None}, "session": "s3"},
        "roto2": {"tokens": _t(5), "session": "s3"},
    }
    for i, (rid, run) in enumerate(runs.items()):
        store.set("runs", rid, {"session": "s1", "endedAt": f"2026-12-20T1{i}:00:00Z"} | run, None)

    assert acumulado.migrar(store, tmp_path) == 3

    guardado = {d["id"]: d["data"] for d in store.list("runs")}
    assert {k: v["tokens"] for k, v in guardado.items()} == {
        "a": _t(10),
        "b": _t(20),
        "c": _t(15),
        "d": _t(7),
        "otra": _t(30),
        "roto": {"claude-sonnet-5-5": None},
        "roto2": _t(5),
    }
    assert guardado["c"]["tokensOriginal"] == _t(45)
    copia = json.loads((tmp_path / acumulado.COPIA).read_text())
    assert copia == {"b": _t(30), "c": _t(45), "d": _t(17)}
    assert acumulado.migrar(store, tmp_path) == 0
    assert store.get("runs", "b")["data"]["tokens"] == _t(20)  # type: ignore[index]
