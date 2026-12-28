"""Lo contestado de una consulta con varias preguntas espera a las demás, guardado en el equipo."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja, parciales, vencimientos
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

AHORA = datetime(2026, 1, 10, tzinfo=UTC)
VERDE = {"header": "Color", "elegidas": ["Verde"], "otra": "", "nota": ""}


def _pregunta(header: str) -> dict[str, Any]:
    return {
        "question": f"¿Qué {header}?",
        "header": header,
        "reversible": True,
        "options": [{"label": "Azul (Recomendada)"}, {"label": "Verde"}],
        "por_que": {"tipo": "gusto", "texto": "Es cosa tuya."},
    }


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    s.set("sessions", "s1", {"scope": "web", "title": "Charla"}, None)
    paso = {"id": "t1", "pregunta": [_pregunta("Color"), _pregunta("Letra")]}
    s.set("runs", "r1", {"session": "s1", "status": "done", "steps": [paso]}, None)
    pend = {"run": "r1", "tool": "t1", "at": "2026-01-01T00:00:00Z"}
    s.update("sessions", "s1", {"preguntaPendiente": pend}, 1)
    return s


def test_se_guarda_sale_en_la_bandeja_y_se_deshace(store: Store) -> None:
    assert parciales.guardar(store, "s1", "t1", 0, VERDE) == {"0": {**VERDE, "adjuntos": []}}
    registro = Registro([extension(Config.model_validate({}))])
    guardadas = bandeja.items(store, None, AHORA, registro=registro)["parciales"]
    assert guardadas["t1"]["0"]["elegidas"] == ["Verde"]
    assert parciales.guardar(store, "s1", "t1", 0, None) == {}
    assert store.list(parciales.COLECCION) == []


def test_una_consulta_cerrada_no_admite_respuestas_y_se_olvida(store: Store) -> None:
    parciales.guardar(store, "s1", "t1", 0, VERDE)
    doc = store.get("sessions", "s1")
    assert doc
    store.update("sessions", "s1", {"preguntaPendiente": {"__delete__": True}}, doc["version"])
    assert parciales.guardar(store, "s1", "t1", 1, VERDE) is None
    asyncio.run(parciales.limpiar(Nucleo(store=store, cfg=Config.model_validate({})), AHORA))
    assert store.list(parciales.COLECCION) == []


@pytest.mark.parametrize(
    ("k", "respuesta"),
    [(2, VERDE), (-1, VERDE), (True, VERDE), ("0", VERDE), (0, {}), (0, {"elegidas": [1]})],
)
def test_lo_mal_formado_se_rechaza(store: Store, k: Any, respuesta: Any) -> None:
    with pytest.raises(ValueError):
        parciales.guardar(store, "s1", "t1", k, respuesta)


def _vencer(store: Store) -> list[dict[str, Any]]:
    """Lo que se manda a la conversación cuando pasa el plazo más largo."""
    enviados: list[dict[str, Any]] = []

    class Runner:
        async def start(self, sid: str, prompt: str, **kw: Any) -> str:
            enviados.append(kw)
            return "run"

    store.set("config", "vencimientos", {"activo": True}, None)
    nucleo = Nucleo(store=store, cfg=Config.model_validate({}), runner=Runner())
    for cuando in (AHORA, AHORA + timedelta(days=30)):
        asyncio.run(vencimientos.vencer(nucleo, cuando))
    return enviados


def test_al_vencer_manda_lo_que_la_persona_si_contesto(store: Store) -> None:
    parciales.guardar(store, "s1", "t1", 0, VERDE)
    (envio,) = _vencer(store)
    assert [r["elegidas"] for r in envio["respuestas"]] == [["Verde"], ["Azul (Recomendada)"]]


@pytest.mark.parametrize("comentario", ["", "Falta el precio"])
def test_al_vencer_solo_avisos_el_comentario_no_se_pierde(store: Store, comentario: str) -> None:
    avisos = [{"question": q, "header": q, "informativo": True} for q in ("Hecho", "Listo")]
    store.update("runs", "r1", {"steps": [{"id": "t1", "pregunta": avisos}]}, 1)
    leido = {"header": "Hecho", "elegidas": ["Visto"], "otra": comentario, "nota": ""}
    parciales.guardar(store, "s1", "t1", 0, leido)
    enviados = _vencer(store)
    if not comentario:  # nada que decir: se cierra sin gastar un turno
        assert enviados == []
        return
    (envio,) = enviados
    assert envio["respuestas"] == [leido, {**leido, "header": "Listo", "otra": ""}]
