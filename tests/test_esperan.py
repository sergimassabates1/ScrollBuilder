"""Lo que espera algo de la persona sale en el Feed: sin esto, sus tareas solo se ven en «En
directo» y no se entera de que Claude está parado por ellas."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import automaticas, bandeja, esperan
from bandeja.config import Config
from bandeja.store import Store

AHORA = datetime(2026, 12, 20, 12, tzinfo=UTC)
VIEJA = "2026-12-01T00:00:00Z"


def _mundo(tmp_path: Path) -> tuple[Store, Config]:
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path),
            "proyectos": {
                "web": {"repo": str(tmp_path), "name": "Web"},
                "blog": {"repo": str(tmp_path), "name": "Blog"},
            },
        }
    )
    for pid in ("web", "blog"):
        store.set("scopes", pid, {"name": pid, "type": "company"}, None)
    store.set("config", "main", {"focus": ["web"]}, None)
    return store, cfg


def _tarea(store: Store, tid: str, scope: str = "web", **datos: Any) -> None:
    base = {"scope": scope, "title": f"Tarea {tid}", "owner": "yo", "status": "frontier"}
    store.set("tasks", tid, {**base, "createdAt": VIEJA, **datos}, None)


def test_salen_sueltas_las_que_frenan_y_el_resto_juntas(tmp_path: Path) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "T-1", desc="Elige el nombre.\n\nSin él no sale la web.")
    _tarea(store, "IA-1", owner="web-cto", status="pending", blockedBy=["T-1"])
    _tarea(store, "T-2", due="2026-12-21")
    for n in (3, 4, 5):
        _tarea(store, f"T-{n}")
    cartas = esperan.tarjetas(store, cfg, None, AHORA)
    assert [c["id"] for c in cartas] == ["T-1", "T-2", "web"]
    primera, _, juntas = cartas
    assert primera["texto"] == "Elige el nombre." and "no sale la web" in primera["detalle"]
    assert primera["bloquea"] == 1 and primera["claude"] is True
    assert [t["id"] for t in juntas["tareas"]] == ["T-3", "T-4", "T-5"]


def test_lo_que_no_espera_nada_de_la_persona_no_sale(tmp_path: Path) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "IA", owner="web-cto")
    _tarea(store, "HECHA", status="done")
    contestada = {"to": "yo", "text": "¿Sí?", "answer": "Sí"}
    _tarea(store, "CONTESTADA", owner="", status="running", question=contestada)
    _tarea(store, "DESPUES", status="pending")
    _tarea(store, "ESPERA", blockedBy=["IA"])
    _tarea(store, "LUEGO", later=True)
    _tarea(store, "POSPUESTA", snoozeUntil="2026-12-22T00:00:00Z")
    lane = {"by": "web-cto", "beatAt": VIEJA}
    _tarea(store, "CON-AGENTE", status="running", lane=lane)
    pregunta = {"to": "yo", "text": "¿Cuál?"}
    _tarea(store, "PREGUNTA", status="blocked-question", question=pregunta)  # tiene su carta
    _tarea(store, "REC", kind="recordatorio")  # y esta la suya
    assert esperan.tarjetas(store, cfg, None, AHORA) == []


def test_un_proyecto_fuera_del_foco_cuenta_si_claude_trabaja_en_el(tmp_path: Path) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "B-1", "blog")
    assert esperan.tarjetas(store, cfg, None, AHORA) == []
    automaticas.guardar(
        store,
        proyectos=["blog"],
        a_la_vez=1,
        limite=70,
        if_version=0,
        conocidos=cfg.scopes,
    )
    assert [c["id"] for c in esperan.tarjetas(store, cfg, None, AHORA)] == ["B-1"]


@pytest.mark.parametrize(
    "datos",
    [
        {"prompt": "Haz además esto otro."},
        {"desc": "palabra " * 300},
        {"desc": "Mira [la guía](https://ejemplo.example/guia)."},
        {"desc": "Abre https://ejemplo.example/pagina#paso-2 y sigue."},
    ],
)
def test_no_se_ofrece_a_claude_lo_que_la_carta_no_ensena_entero(
    tmp_path: Path, datos: dict[str, str]
) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "T-1", **datos)
    [carta] = esperan.tarjetas(store, cfg, None, AHORA)
    assert carta["claude"] is False


def test_apartada_no_vuelve_hasta_su_hora(tmp_path: Path) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "T-1")
    [carta] = esperan.tarjetas(store, cfg, None, AHORA)
    hasta = datetime(2026, 12, 21, 12, tzinfo=UTC)
    bandeja.posponer_mazo(store, carta["key"], hasta=hasta, ahora=AHORA)
    assert esperan.tarjetas(store, cfg, None, AHORA) == []
    assert len(esperan.tarjetas(store, cfg, None, datetime(2026, 12, 22, tzinfo=UTC))) == 1
