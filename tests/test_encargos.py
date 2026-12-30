import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import encargos
from bandeja.store import Store

DESDE = datetime(2026, 1, 1, tzinfo=UTC)


def _run(store: Store, sid: str, n: int, prompt: str, *orden: str, **campos: Any) -> None:
    pasos = [{"type": "tool", "name": "Bash", "input": o} for o in orden]
    creado = (DESDE + timedelta(minutes=n)).isoformat()
    datos = {"session": sid, "prompt": prompt, "createdAt": creado, "steps": pasos, **campos}
    store.set("runs", f"{sid}-{n}", datos, None)


def test_cuenta_apuntados_y_sin_apuntar_sin_sacar_texto(tmp_path: Path) -> None:
    store = Store(tmp_path / "store.db")
    store.set("sessions", "chat", {"scope": "demo"}, None)
    store.set("sessions", "auto", {"scope": "demo", "auto": True}, None)
    store.set("sessions", "local", {"scope": "demo", "motor": "opencode"}, None)
    _run(store, "chat", 1, "haz un logo")
    _run(store, "chat", 2, "más grande")
    # Se apunta al contestar la pregunta de botones: cuenta para el encargo que la abrió
    _run(store, "chat", 3, "A", "bandeja tablero set --coll tasks --id X-1", respondeA="q")
    _run(store, "chat", 4, "arregla el menú", "bandeja tablero get --coll tasks --id X-1")
    _run(store, "chat", 5, "/compact")
    _run(store, "auto", 1, "lo lanzó el sistema")
    _run(store, "local", 1, "secreto local")
    enviado: list[str] = []

    store.set("tasks", "X-1", {"pedida": DESDE.isoformat()}, None)
    store.set("tasks", "X-9", {"pedida": DESDE.isoformat()}, None)

    async def clasificar(entrada: str) -> str:
        enviado.append(entrada)
        return 'claro: {"encargos": [1, 3, 9]}'

    r = asyncio.run(encargos.contar(store, DESDE, clasificar))

    assert r["total"] == {
        "conversaciones": 2,
        "mensajes": 4,
        "encargos": 2,
        "apuntados": 1,
        "enSuTarea": 0,
        "sinConfirmar": 0,
        "sinApuntar": 1,
        "sinApuntarConAlgoEnElFeed": 0,
        "sinClasificar": 1,
    }
    assert r["control"] == {"tareasPedidas": 2, "casadasConUnEncargo": 0}
    assert "secreto local" not in "".join(enviado)
    assert "logo" not in json.dumps(r) + encargos._texto(r)


@pytest.mark.parametrize(
    ("sesion", "antes"),
    [
        # Pasó de Codex u OpenCode a Claude: la conversación ya no lo dice, sus runs sí
        ({}, {"motor": "codex"}),
        ({}, {"modelo": "opencode-go/kimi-k3"}),
        # Elegido el modelo y sin lanzar: ningún run lleva motor todavía
        ({"model": "codex/modelo"}, {}),
        ({"model": "opencode-go/kimi-k3"}, {}),
    ],
)
def test_lo_escrito_para_otro_proveedor_no_llega_a_claude(
    tmp_path: Path, sesion: dict[str, str], antes: dict[str, str]
) -> None:
    store = Store(tmp_path / "store.db")
    store.set("sessions", "chat", {"scope": "demo", **sesion}, None)
    _run(store, "chat", 1, "secreto ajeno", **antes)
    _run(store, "chat", 2, "otro secreto")

    async def clasificar(entrada: str) -> str:
        raise AssertionError(entrada)

    total = asyncio.run(encargos.contar(store, DESDE, clasificar))["total"]
    assert total["sinClasificar"] == 2


def test_respuesta_que_no_vale_no_se_inventa(tmp_path: Path) -> None:
    store = Store(tmp_path / "store.db")
    store.set("sessions", "chat", {"scope": "demo"}, None)
    _run(store, "chat", 1, "haz un logo")

    async def clasificar(_: str) -> None:
        return None

    total = asyncio.run(encargos.contar(store, DESDE, clasificar))["total"]
    assert (total["encargos"], total["sinClasificar"]) == (0, 1)


def test_una_conversacion_sin_encargos(tmp_path: Path) -> None:
    store = Store(tmp_path / "store.db")
    store.set("sessions", "chat", {"scope": "demo"}, None)
    _run(store, "chat", 1, "¿cómo va?")

    async def clasificar(_: str) -> str:
        return '{"encargos": []}'

    total = asyncio.run(encargos.contar(store, DESDE, clasificar))["total"]
    assert (total["mensajes"], total["encargos"], total["sinClasificar"]) == (1, 0, 0)


def test_reconoce_las_formas_de_apuntar() -> None:
    lote = '[{"op": "set", "collection": "tasks", "doc_id": "X-1"}]'
    ficheros = dict(
        [encargos._fichero_escrito(json.dumps({"file_path": "/tmp/w.json", "content": lote}))]
    )
    crea, duda, nada = (True, False), (False, True), (False, False)
    casos = {
        "bandeja tablero set --coll tasks --id X-1 --data @x": crea,
        "bandeja tablero recordar --titulo a --cuando 2026-01-01": crea,
        "bandeja tablero batch --data @/tmp/w.json": crea,
        f"bandeja tablero batch --data '{lote}'": crea,
        "bandeja tablero batch --data @/tmp/no-visto.json": duda,
        "bandeja tablero update --coll tasks --id X-1 --if-version 2": duda,
        "bandeja tablero get --coll tasks; bandeja tablero set --coll goals --id g": nada,
    }
    for orden, esperado in casos.items():
        assert encargos._escritura(orden, ficheros) == esperado, orden


def test_una_tarea_pedida_se_casa_aunque_la_escriba_un_guion(tmp_path: Path) -> None:
    store = Store(tmp_path / "store.db")
    store.set("sessions", "chat", {"scope": "demo"}, None)
    _run(store, "chat", 1, "haz un logo", "python3 apuntar.py X-7")
    _run(store, "chat", 9, "arregla el menú", "bandeja tablero get --coll tasks --id X-7")
    store.set("tasks", "X-7", {"pedida": (DESDE + timedelta(minutes=2)).isoformat()}, None)
    # El primer run acabó antes de que se leyera: nombrarla después no la hace suya
    doc = store.get("runs", "chat-1")
    assert doc is not None
    fin = (DESDE + timedelta(minutes=3)).isoformat()
    store.update("runs", "chat-1", {"endedAt": fin}, doc["version"])

    async def clasificar(_: str) -> str:
        return '{"encargos": [1, 2]}'

    r = asyncio.run(encargos.contar(store, DESDE, clasificar))

    assert (r["total"]["apuntados"], r["total"]["sinApuntar"]) == (1, 1)
    assert r["control"] == {"tareasPedidas": 1, "casadasConUnEncargo": 1}
