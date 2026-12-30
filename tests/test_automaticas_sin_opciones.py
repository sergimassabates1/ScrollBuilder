"""Las opciones quitadas de las tareas automáticas (SB-683): quien las tenía puestas se queda con
el estándar."""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from test_automaticas import Mundo, _mundo

from bandeja import automaticas, pausas


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    return _mundo(tmp_path)


def test_una_configuracion_antigua_no_frena_no_corta_ni_sube_a_opus(m: Mundo) -> None:
    """Si algo de lo guardado por las opciones quitadas sigue mandando, sus tareas no arrancan, se
    paran a medias o gastan Opus sin que haya dónde apagarlo."""
    antigua = {"proyectos": ["web"], "aLaVez": 1, "limite": 70, "repartir": True}
    antigua |= {"porHora": True, "cortar": True, "topeTarea": 1}
    m.store.set("config", "automaticas", antigua, None)
    m.store.set("config", "modelo-tarea", {"tareas": {}, "veces": 5}, None)
    m.semana = 0.69  # con reparto ya iba de más, y a 2 puntos del límite se cortaba
    m.tarea("T-1")
    m.pasada()
    (run,) = m.store.list("runs")
    gasto = {"opus": {"input": 5_000_000, "output": 0}}  # cinco veces el tope que tenía
    m.store.update("runs", run["id"], {"tokens": gasto}, run["version"])
    m.pasada()
    assert m.vivos() == m.sesiones_de("T-1")
    m.acabar("failed", error="error_max_turns")
    m.pasada(11)
    modelos = [m.store.get("sessions", s)["data"]["model"] for s in m.sesiones_de("T-1")]
    assert len(modelos) == 2 and "opus" not in modelos


def test_lo_que_dejaron_en_pausa_los_frenos_antiguos_sigue_solo(m: Mundo) -> None:
    """Si nadie las recoge, al actualizar se quedan en pausa para siempre."""
    m.tarea("T-1", priority=1)
    m.encender("web", a_la_vez=2)
    m.pasada()
    m.tarea("T-2", priority=2)
    limite, tope = automaticas.CORTES_ANTIGUOS
    for tid, motivo, marca in (("T-1", tope, {}), ("T-2", limite, {"sinEmpezar": True})):
        reglas = replace(automaticas._SOLA, apuntar=lambda *_, marca=marca: marca)
        asyncio.run(pausas.pausar(m.store, m.runner, tid, m.ahora, motivo=motivo, reglas=reglas))
    assert not m.vivos()
    m.pasada()
    m.pasada()
    assert len(m.sesiones_de("T-1")) == 1  # la misma conversación, no una nueva
    assert sorted(m.vivos()) == sorted(m.sesiones_de("T-1") + m.sesiones_de("T-2"))
    assert m.store.list(pausas.COLECCION) == []
