"""El apagado total y «más de 3 a la vez» en las tareas automáticas."""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, _mundo
from test_automaticas_web import _cliente

from bandeja import apagado, automaticas, concurrencia, recursos
from bandeja.recursos import Lectura
from bandeja.store import Store


class Parable:
    """El runner falso con `stop`: lo vivo de la sesión queda parado."""

    def __init__(self, m: Mundo) -> None:
        self.m = m

    async def __call__(self, sid: str) -> int:
        vivos = [
            d
            for d in self.m.store.query("runs", [("session", "==", sid)])
            if d["data"]["status"] == "running"
        ]
        for d in vivos:
            self.m.store.update("runs", d["id"], {"status": "stopped"}, d["version"])
        return len(vivos)


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    mundo = _mundo(tmp_path)
    mundo.encender("web", a_la_vez=3)
    mundo.runner.stop = Parable(mundo)  # type: ignore[attr-defined]
    return mundo


def _apagar(m: Mundo, modo: str) -> dict[str, Any]:
    return asyncio.run(automaticas.apagar(m.nucleo, modo, m.ahora))


def test_el_apagado_total_para_lo_que_corre_y_al_encender_sigue(m: Mundo) -> None:
    """Si «total» deja algo vivo, sigue gastando; si al encender abre otra conversación, se pierde
    lo hecho."""
    m.tarea("T-2")
    m.pasada()
    m.entregar("T-2")
    m.pasada()
    m.tarea("T-1")
    m.pasada()
    assert m.sesiones("review") == ["T-2"]
    hecho = _apagar(m, "total")
    assert hecho["pausadas"] == ["T-1"] and len(hecho["cortadas"]) == 1
    assert automaticas.resumen(m.nucleo, m.ahora)["apagado"] == "total"
    antes = len(m.runner.lanzados)
    m.pasada(minutos=30)
    assert len(m.runner.lanzados) == antes  # ni tareas ni revisiones
    assert _apagar(m, "encendido")["reanudadas"] == ["T-1"]
    assert m.sesiones("task") == ["T-2", "T-1"]  # la misma conversación
    m.pasada()
    assert m.sesiones("review") == ["T-2", "T-2"]


def _equipo(monkeypatch: pytest.MonkeyPatch, libre: float) -> None:
    lectura = Lectura(mem_disponible_gb=libre, swap_libre_gb=0, load1=0, ncpu=8, mem_total_gb=16)
    monkeypatch.setattr(recursos, "leer", lambda *_a: lectura)


def test_mas_de_3_a_la_vez_solo_lo_que_cabe(m: Mundo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin frenar por memoria, pedir muchas a la vez deja el equipo sin ella."""
    for i in range(8):
        m.tarea(f"T-{i}")
    _equipo(monkeypatch, libre=8.3)  # 8,3 libres menos 3,2 de reserva: caben 5
    automaticas.ajustar(m.store, {"max": 7}, m.ahora)
    m.pasada()
    assert len(m.sesiones("task")) == 5
    _equipo(monkeypatch, libre=3.0)
    m.pasada()
    assert automaticas.resumen(m.nucleo, m.ahora)["parado"] == "ram"
    automaticas.ajustar(m.store, {"aLaVez": 3}, m.ahora)
    assert concurrencia.propios(m.store).max is None and automaticas.a_la_vez(m.store) == 3
    assert concurrencia.tope_de_runs(m.store) == 0


def test_la_web_pone_los_topes_y_el_apagado(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path)
    ruta = "/api/automaticas/concurrencia"
    d = c.put(ruta, json={"max": 6, "techo": 0.8}, headers=csrf).json()
    assert d["concurrencia"]["max"] == 6 and d["concurrencia"]["techo"] == 80
    assert c.put(ruta, json={"max": 99}, headers=csrf).status_code == 400
    d = c.put("/api/automaticas/apagado", json={"modo": "total"}, headers=csrf).json()
    assert d["apagado"] == "total" and d["pausa"]["todo"]
    d = c.put("/api/automaticas/pausa", json={"todo": False}, headers=csrf).json()
    assert d["apagado"] == "encendido" and apagado.modo(Store(tmp_path / "t.db")) == "encendido"
