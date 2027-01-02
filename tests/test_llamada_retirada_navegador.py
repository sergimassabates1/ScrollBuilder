"""Retirar el sí o borrar la clave desde otra pestaña corta la llamada con los tres proveedores, y
un permiso ya emitido no conecta. Google y las nubes son de mentira: nada sale del equipo.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import integraciones_ext, llamada_ext, mazo_ext
from bandeja.extensiones import Registro
from bandeja.llamada import gemini, openrouter, qwen
from bandeja.store import Store

pytestmark = requiere_playwright


class Nube:
    """El otro lado del puente: acepta el setup y apunta cuándo le llega cada cosa."""

    def __init__(self) -> None:
        self.conexiones = 0
        self.llegadas: list[float] = []

    def abrir(self, *_: Any) -> "Nube":
        self.conexiones += 1
        return self

    async def __aenter__(self) -> "Nube":
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def send(self, _: str) -> None:
        self.llegadas.append(time.time() * 1000)

    async def __aiter__(self) -> AsyncIterator[str]:
        yield json.dumps({"type": "session.updated"})
        await asyncio.Event().wait()


def correr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, modelo: str, cuando: str, como: str
) -> tuple[dict[str, Any], Nube]:
    nube = Nube()
    monkeypatch.setattr(qwen, "abrir", nube.abrir)
    monkeypatch.setattr(openrouter, "abrir", nube.abrir)
    monkeypatch.setattr(openrouter, "modelos", lambda _: {})
    monkeypatch.setattr(gemini, "postear_real", lambda *_: {"name": "token-de-prueba"})
    cfg = config(tmp_path).model_copy(update={"opencode_claves": tmp_path / "cfg" / "claves.json"})
    registro = Registro(
        [mazo_ext.extension(cfg), integraciones_ext.extension(cfg), llamada_ext.extension(cfg)]
    )
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "llamada_retirada_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[modelo, cuando, como],
        )
    assert res["errores"] == []
    return res, nube


@pytest.mark.parametrize("como", ["si", "clave"])
@pytest.mark.parametrize("modelo", ["gemini", "qwen", "openrouter"])
def test_retirar_en_plena_llamada_la_corta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, modelo: str, como: str
) -> None:
    res, nube = correr(tmp_path, monkeypatch, modelo, "en-llamada", como)
    assert "la llamada se ha cortado" in res["aviso"]
    if modelo == "gemini":
        assert res["antes"] > 10  # estaba enviando audio
        ultimo = res["ultimoMs"]
    else:
        assert len(nube.llegadas) > 10
        ultimo = nube.llegadas[-1] - res["retirado"]
    print(f"CORTE {modelo} {como}: último envío {ultimo:.0f} ms, aviso {res['colgadaMs']} ms")
    assert ultimo < 2000


@pytest.mark.parametrize("como", ["si", "clave"])
@pytest.mark.parametrize("modelo", ["gemini", "qwen", "openrouter"])
def test_un_permiso_ya_emitido_no_conecta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, modelo: str, como: str
) -> None:
    res, nube = correr(tmp_path, monkeypatch, modelo, "micro-pendiente", como)
    assert res["conexiones"] == 0 and nube.conexiones == 0 and nube.llegadas == []
    assert res["aviso"]


def test_sin_saber_si_el_si_sigue_no_conecta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    res, _ = correr(tmp_path, monkeypatch, "gemini", "sin-respuesta", "si")
    assert res["conexiones"] == 0
    assert "no se conecta" in res["aviso"]


def test_al_volver_de_una_pausa_reintenta_sin_enviar_y_la_llamada_sigue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    res, _ = correr(tmp_path, monkeypatch, "gemini", "en-llamada", "pausa")
    assert res["aviso"] == ""  # no se cuelga
    assert res["preguntas"] >= 2 and res["sinEnviar"] == 0
    assert res["despues"] > 10  # con el sí confirmado, vuelve a enviar


@pytest.mark.parametrize("como", ["suspendido", "colgado"])
def test_si_el_navegador_para_el_audio_en_plena_llamada_vuelve_a_enviar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    res, _ = correr(tmp_path, monkeypatch, "gemini", "en-llamada", como)
    assert res["despues"] > 10


def test_en_llamada_sin_respuesta_del_pc_deja_de_enviar_y_cuelga(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    res, _ = correr(tmp_path, monkeypatch, "gemini", "en-llamada", "sin-respuesta")
    assert "No puedo comprobar" in res["aviso"]
    print(f"CORTE gemini sin-respuesta: {res['ultimoMs']} ms, aviso {res['colgadaMs']} ms")
    assert res["ultimoMs"] < 5000 and res["colgadaMs"] < 8000
