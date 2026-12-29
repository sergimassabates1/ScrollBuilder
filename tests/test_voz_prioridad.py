"""Mientras se dicta, el dictado va delante (`voz_prioridad.py`)."""

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from test_voz import _app, _login  # type: ignore[import-not-found]
from test_voz_ws import Palabras, _abrir, _res  # type: ignore[import-not-found]

from bandeja import voz_prioridad, voz_ws, webpush


def test_los_turnos_son_cortos_solo_mientras_se_dicta() -> None:
    normal = sys.getswitchinterval()
    voz_prioridad.dictando()
    voz_prioridad.dictando()  # el segundo aviso no toma el turno corto por el normal
    assert voz_prioridad.activa()
    assert sys.getswitchinterval() < normal / 5
    voz_prioridad.soltar()
    assert not voz_prioridad.activa()
    assert sys.getswitchinterval() == pytest.approx(normal)


def test_acaba_solo_y_cada_trozo_lo_alarga(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voz_prioridad, "DURA_S", 60.0)
    voz_prioridad.dictando()
    voz_prioridad._acabar()  # suena el reloj, pero acaba de llegar audio
    assert voz_prioridad.activa()
    voz_prioridad.soltar()
    monkeypatch.setattr(voz_prioridad, "DURA_S", 0.02)
    voz_prioridad.dictando()
    tope = time.monotonic() + 10
    while voz_prioridad.activa() and time.monotonic() < tope:
        time.sleep(0.01)
    assert not voz_prioridad.activa()


def test_llegar_audio_en_vivo_da_prioridad(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voz_ws, "_hay_libreria", lambda: True)
    monkeypatch.setattr(voz_prioridad, "DURA_S", 60.0)
    c = _app(tmp_path, Palabras())
    csrf = _login(c)
    assert not voz_prioridad.activa()
    with _abrir(c, csrf) as s:
        s.send_text(json.dumps({"t": "est", "desde": 0, "gen": 0, "idioma": "es"}))
        s.send_bytes(b"audio")
        _res(s)
    assert voz_prioridad.activa()


def test_el_sondeo_de_avisos_espera_al_dictado(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pero no para siempre: con un dictado largo, los avisos siguen llegando en menos de 30 s."""
    assert webpush.INTERVALO_S + webpush.DICTADO_MAX_S < 30
    hechos: list[float] = []

    class Push:
        def revisar(self, *_: Any) -> None:
            hechos.append(1)

    async def con(tope: float) -> int:
        hechos.clear()
        monkeypatch.setattr(webpush, "DICTADO_MAX_S", tope)
        tarea = asyncio.create_task(webpush.bucle(Push(), None, cada=60))  # type: ignore[arg-type]
        await asyncio.sleep(0.3)
        tarea.cancel()
        return len(hechos)

    monkeypatch.setattr(voz_prioridad, "DURA_S", 60.0)
    voz_prioridad.dictando()
    assert asyncio.run(con(60)) == 0
    assert asyncio.run(con(0)) == 1
