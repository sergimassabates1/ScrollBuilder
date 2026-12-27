"""Devolver al sistema la memoria ya liberada."""

import asyncio
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bandeja import planificador
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.store import Store

# En un proceso aparte: la memoria de otros tests no cuenta. Seis hilos reservan bloques medianos
# (cada uno en su zona), se sueltan casi todos y queda uno de cada cien, que impide que glibc la
# devuelva por sí solo.
_RETENER = """
import gc, threading
from bandeja import planificador
vivos = []
juntos = threading.Barrier(6)  # los seis a la vez: si no, uno reutiliza la zona del anterior
def reservar():
    bloques = [bytes([1]) * 16384 for _ in range(4000)]
    juntos.wait()
    vivos.append(bloques[::100])
hilos = [threading.Thread(target=reservar) for _ in range(6)]
for h in hilos: h.start()
for h in hilos: h.join()
gc.collect()
print(*planificador.devolver_memoria())
"""


@pytest.mark.skipif(
    planificador._trim() is None or planificador.residente_mb() is None, reason="sin glibc"
)
def test_devuelve_lo_que_glibc_retiene() -> None:
    r = subprocess.run([sys.executable, "-c", _RETENER], capture_output=True, text=True, check=True)
    antes, despues = (int(x) for x in r.stdout.split())
    assert antes - despues > 200  # ~390 MB reservados, ~4 MB vivos


def test_sin_malloc_trim_no_hace_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(planificador, "_trim", lambda: None)
    assert planificador.devolver_memoria() is None


def test_el_planificador_la_devuelve_en_cada_vuelta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    veces: list[Any] = []
    monkeypatch.setattr(planificador, "devolver_memoria", lambda: veces.append(1))

    async def rota(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("ronda rota")

    async def dormir(_s: float) -> None:
        return None

    monkeypatch.setattr(planificador, "ronda", rota)
    cfg = Config(data_dir=tmp_path)
    store = Store(tmp_path / "t.db")
    nucleo = Nucleo(store=store, cfg=cfg, runner=None, registro=Registro())  # type: ignore[arg-type]
    asyncio.run(planificador.bucle(nucleo, sleep=dormir, iteraciones=2))
    assert len(veces) == 2  # también si la ronda falla
