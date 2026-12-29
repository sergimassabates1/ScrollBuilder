"""El «Rumbo» en un navegador real, a 390 y 1280 px y en los dos idiomas. Playwright para Node;
sin él, se salta."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import automaticas, uso
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize(("idioma", "ancho"), [("es", "390"), ("en", "1280")])
def test_se_enciende_llega_la_carta_y_se_cambia_lo_primero(
    tmp_path: Path, idioma: str, ancho: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "idioma": idioma,
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Tienda online"}},
        }
    )
    store.set("goals", "M1", {"scope": "web", "title": "Vender 10 al mes", "horizon": "mes"}, None)
    pregunta = {"to": "yo", "text": "¿Qué precio?"}
    espera = {
        "title": "Poner precio",
        "scope": "web",
        "status": "blocked-question",
        "question": pregunta,
    }
    store.set("tasks", "T-3", {**espera, "owner": "claude"}, None)
    for tid, titulo, prioridad in (("T-1", "Arreglar el pago", 2), ("T-2", "Fotos", 3)):
        tarea = {"title": titulo, "scope": "web", "status": "frontier", "owner": "claude"}
        store.set("tasks", tid, {**tarea, "priority": prioridad}, None)

    # Con las tareas automáticas encendidas la carta lleva el plan; el lanzador, quieto en la prueba
    async def quieto(*_a: Any) -> bool:
        return False

    monkeypatch.setattr(automaticas, "pasada", quieto)
    entregada = {"session": None, "entregada": "2026-01-01T00:00:00Z"}
    hecha = {"title": "Portada", "scope": "web", "status": "running", "owner": "claude"}
    store.set("tasks", "T-4", {**hecha, "lane": entregada}, None)
    store.set("config", "automaticas", {"proyectos": ["web"], "aLaVez": 3}, None)
    ahora = datetime.now(UTC)
    semana = {"utilization": 0.2, "resetsAt": (ahora + timedelta(days=3)).isoformat()}
    dato = {"windows": {uso.VENTANA_SEMANAL: semana}, "at": ahora.isoformat()}
    store.set("uso", "claude", dato, None)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "rumbo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[idioma, ancho],
        )
    texto = res.pop("texto")
    assert res.pop("pie") == {"botones": 4, "enFila": True, "dedo": True}
    assert ("80 %" in texto) or ("80%" in texto), texto
    assert ("Waiting for your answer" if idioma == "en" else "Espera tu respuesta") in texto
    assert res == {
        "errores": [],
        "desborda": False,
        "estado": 200,
        "habia": True,
        "trasUndo": False,
        "sigue": 1,
        "votada": "true",
    }
    (voto,) = [d["data"] for d in store.list("valoraciones")]
    assert (voto["voto"], voto["comentario"]) == ("dislike", "Sobra la suscripción")
    assert (voto["clase"], voto["que"]["tipo"]) == ("rumbo", "carta")
    orden = "1. Arreglar el pago (Tienda online)\n2. Fotos (Tienda online)"
    revisar = "Reviews first" if idioma == "en" else "Primero, revisar"
    entran = "Starting, in order" if idioma == "en" else "Entran, en orden"
    assert orden in texto, texto  # una por línea
    assert texto.lower().index(revisar.lower()) < texto.lower().index(entran.lower()), texto
    assert "Arreglar el pago" in texto and ("Vender 10 al mes" in texto)
    # El día, en el idioma de la app y no en el del navegador
    dia = r"[A-Z][a-z]+day \d" if idioma == "en" else r"(lun|mar|mié|jue|vie|sáb|dom)[a-z]* \d"
    assert re.search(dia, texto), texto
    assert ("Going first" if idioma == "en" else "Irá primero") in texto, texto
    fotos = store.get("tasks", "T-2")
    assert fotos is not None and fotos["data"]["priority"] == 3  # deshecho
