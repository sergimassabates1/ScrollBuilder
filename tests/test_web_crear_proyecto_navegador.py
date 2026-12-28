"""El proyecto creado desde el chat y la tarjeta que lo confirma, en un navegador real. Playwright para
Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.proyecto_nuevo import desde_chat
from bandeja.store import Store

pytestmark = requiere_playwright

ENCARGO = "Haz una web para el club:\n- apuntarse\n- ver el libro del mes" + "\n- otra cosa" * 80


def _run(store: Store, sid: str, scope: str, pasos: list[dict[str, Any]], **mas: Any) -> None:
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    store.set("sessions", sid, {"scope": scope, "title": sid, "createdAt": at, **mas}, None)
    run = {"session": sid, "status": "done", "prompt": "crea un proyecto", "createdAt": at}
    store.set("runs", f"r-{sid}", {**run, "steps": pasos}, None)


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("crear")
    store = Store(tmp / "t.db")
    herramienta = {"type": "tool", "name": desde_chat.NOMBRE_COMPLETO, "summary": "Club de Lectura"}
    ficha = {"sesion": "s-nueva", "proyecto": "demo", "nombre": "Club de Lectura"}
    ficha |= {"encargo": "Haz una web para el club", "limite": 12.5}
    enlace = "Hecho: [Abrir conversación](/?abrir=sesion:s-nueva)"
    hecho = [
        {**herramienta, "id": "t1", "output": "Creado", "proyecto": ficha},
        {"type": "text", "text": enlace},
    ]
    _run(store, "s-hecho", "", hecho)
    _run(store, "s-nueva", "demo", [{"type": "text", "text": "Empiezo con el encargo"}])
    datos = desde_chat.validar({"nombre": "Club de Lectura", "encargo": ENCARGO, "limite": 10})
    pregunta = [desde_chat.pregunta(datos, "a" * 32)]
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    pend = {"run": "r-s-confirma", "tool": "t2", "at": at}
    confirma = [{**herramienta, "id": "t2", "output": "Todavía no", "pregunta": pregunta}]
    _run(store, "s-confirma", "", confirma, preguntaPendiente=pend)
    registro = Registro([extension(config(tmp))])
    with servidor(tmp, store, RunnerFalso(store), registro=registro) as url:
        return guion("crear_proyecto_navegador.js", url, carpeta_capturas(tmp), timeout=90)


def test_el_proyecto_creado_lleva_a_su_conversacion(res: dict[str, Any]) -> None:
    """Si se rompe, te dicen que está creado pero no puedes llegar a él, o sale el texto en bruto."""
    assert res["errores"] == []
    assert res["creado"] == {
        "nombre": "Club de Lectura",
        "meta": "Proyecto creado · 12,5 % de la semana",
        "encargo": "Haz una web para el club",
        "filas": 0,
    }
    assert res["trasBoton"] == res["trasEnlace"] == ["r-s-nueva"]
    assert res["pestanas"] == 1  # el enlace no abre otra
    assert res["cabe"] == {"390": True, "1280": True}


def test_la_confirmacion_ensena_el_encargo_entero_y_solo_dos_botones(res: dict[str, Any]) -> None:
    """Si se rompe, dices que sí a un encargo que no has podido leer, o el «no» del Feed no llega."""
    assert res["confirma"]["texto"].endswith(ENCARGO)
    assert res["confirma"]["botones"] == ["Crear proyecto", "Ahora no"]
    assert res["confirma"]["decide"] == 0
    assert res["confirma"]["lineas"] is True  # el encargo conserva sus líneas
    assert res["chat"] == ["Crear proyecto"]
    assert res["feed"] == ["Ahora no"]
    assert res["enFeed"] == {"entero": True, "siDebajo": True}
