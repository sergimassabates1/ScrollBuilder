"""Qué encargo cuenta como «no llegó a empezar», y que lanzarlo dos veces no crea dos agentes."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso

from bandeja.llamada import sin_arrancar
from bandeja.store import Store

AHORA = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
SUELTA = {
    "scope": "demo",
    "title": "Informe de precios",
    "status": "frontier",
    "labels": ["Voz"],
    "timeline": [{"status": "frontier", "by": "reinicio"}],
    "lastAction": {"by": "reinicio"},
}


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    s.set("tasks", "VOZ-1", SUELTA, None)
    return s


@pytest.mark.parametrize(
    "cambio",
    [
        {"status": "cancelled"},
        {"lastAction": {"by": "yo"}},
        {"labels": []},
        {"lane": {"by": "cto"}},
        {"later": True},
        {"snoozeUntil": "2099-01-01T00:00:00Z"},
        {"lastAction": "a medias"},
    ],
)
def test_lo_que_alguien_ya_ha_movido_no_se_avisa(store: Store, cambio: dict[str, Any]) -> None:
    store.update("tasks", "VOZ-1", cambio, 1)
    assert sin_arrancar.pendientes(store) == []


def test_con_un_run_ya_tiene_agente_y_sin_el_no(store: Store) -> None:
    store.set("sessions", "s", {"task": "VOZ-1"}, None)
    assert sin_arrancar.para_web(store) == [{"id": "VOZ-1", "titulo": "Informe de precios"}]
    store.set("runs", "r", {"session": "s", "status": "queued"}, None)
    assert sin_arrancar.pendientes(store) == []


def _lanzar(store: Store, runner: Any) -> Any:
    return sin_arrancar.lanzar(store, runner, "VOZ-1", owner_de=lambda s: s, nota="", ahora=AHORA)


def test_dos_toques_a_la_vez_lanzan_un_solo_agente(store: Store) -> None:
    runner = RunnerFalso(store)

    async def dos() -> list[Any]:
        return await asyncio.gather(_lanzar(store, runner), _lanzar(store, runner))

    assert sorted(asyncio.run(dos()), key=str) == [None, "r1"]
    assert len(runner.prompts) == 1
    assert store.get("tasks", "VOZ-1")["data"]["status"] == "running"  # type: ignore[index]
    assert sin_arrancar.pendientes(store) == []


def test_si_no_arranca_el_aviso_sigue_y_se_puede_reintentar(store: Store) -> None:
    class Falla(RunnerFalso):
        async def start(self, *a: Any, **k: Any) -> str:
            raise RuntimeError("sin agente")

    with pytest.raises(RuntimeError):
        asyncio.run(_lanzar(store, Falla(store)))
    assert [d["id"] for d in sin_arrancar.pendientes(store)] == ["VOZ-1"]
    assert asyncio.run(_lanzar(store, RunnerFalso(store))) == "r1"


def test_sin_dictado_guardado_se_lanza_con_la_frase_de_siempre(store: Store) -> None:
    runner = RunnerFalso(store)
    asyncio.run(_lanzar(store, runner))
    assert "«Haz este encargo.»" in runner.prompts[0]


def test_descartar_quita_el_aviso_y_deja_la_tarea_libre(store: Store) -> None:
    sin_arrancar.descartar(store, "VOZ-1", AHORA)
    assert sin_arrancar.pendientes(store) == []
    assert store.get("tasks", "VOZ-1")["data"]["status"] == "frontier"  # type: ignore[index]
