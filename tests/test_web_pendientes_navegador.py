"""Varias tarjetas sin contestar de una misma conversación, en un navegador real.

Dos llamadas a `preguntar` del mismo run salen como dos tarjetas sueltas; un solo mensaje de grupo las
contesta y, al recargar el chat, las dos salen «Respondida» (no «Sin responder»). Playwright para Node
(`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def _q(header: str, opciones: tuple[str, str]) -> dict[str, Any]:
    return {
        "question": f"¿Qué {header.lower()}?",
        "header": header,
        "multiSelect": False,
        "options": [{"label": o, "description": "Una opción."} for o in opciones],
    }


def _dos_pendientes(tmp_path: Path) -> Store:
    store = Store(tmp_path / "t.db")
    at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    store.set(
        "sessions", "s-dos", {"scope": "demo", "title": "Charla con dos", "started": True}, None
    )
    pasos = [
        {"type": "tool", "id": "q1", "name": "mcp__bandeja__preguntar", "input": {}, "output": "ok", "pregunta": [_q("Color", ("Azul", "Verde"))]},
        {"type": "tool", "id": "q2", "name": "mcp__bandeja__preguntar", "input": {}, "output": "ok", "pregunta": [_q("Tamaño", ("Grande", "Pequeño"))]},
    ]  # fmt: skip
    store.set(
        "runs",
        "run-dos",
        {"session": "s-dos", "status": "done", "prompt": "elige", "createdAt": at, "endedAt": at, "steps": pasos},
        None,
    )  # fmt: skip
    doc = store.get("sessions", "s-dos")
    assert doc is not None
    pend = {"run": "run-dos", "tool": "q2", "tambien": ["q1"], "at": at}
    store.update("sessions", "s-dos", {"preguntaPendiente": pend}, doc["version"])
    return store


def test_dos_tarjetas_pendientes_se_contestan_con_un_mensaje_y_salen_respondidas_al_recargar(
    tmp_path: Path,
) -> None:
    store = _dos_pendientes(tmp_path)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion(
            "pendientes_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["enBandeja"] == ["q1", "q2"]  # dos tarjetas sueltas, en el orden en que se hicieron
    assert res["antes"] == ["Pregunta para ti"] * 2, res  # en el chat, ninguna sale caducada
    assert res["trasEnviar"] == ["Respondida"] * 2, res
    assert res["trasRecargar"] == ["Respondida"] * 2, res  # y al recargar siguen respondidas
    assert res["errores"] == []


def test_al_contestar_una_la_otra_sigue_viva_en_el_chat(tmp_path: Path) -> None:
    store = _dos_pendientes(tmp_path)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion(
            "pendientes_navegador.js", url, carpeta_capturas(tmp_path), extra=["una"], timeout=120
        )
    assert res["trasEnviar"] == ["Respondida", "Pregunta para ti"], res
    assert res["trasRecargar"] == ["Respondida", "Pregunta para ti"], res
    assert res["errores"] == []
