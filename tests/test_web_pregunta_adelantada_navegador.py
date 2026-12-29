"""Un mensaje suelto enviado mientras el turno aún no ha preguntado, en un navegador real.

El PC no deja esa pregunta pendiente (ya se escribió otra cosa): el chat abierto tiene que enseñarla
sin responder, como el Feed y como al recargar. Playwright para Node (`PLAYWRIGHT_NODE`); sin él,
se salta."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright

PASO = {
    "type": "tool",
    "id": "q1",
    "name": "mcp__bandeja__preguntar",
    "input": {},
    "output": "ok",
    "pregunta": [
        {
            "question": "¿Qué color?",
            "header": "Color",
            "multiSelect": False,
            "options": [{"label": o, "description": "Una opción."} for o in ("Azul", "Verde")],
        }
    ],
}


def _ahora() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class RunnerQuePregunta(RunnerFalso):
    """El turno `r0` sigue en marcha y pregunta cuando ya se le puede haber escrito otra cosa."""

    def __init__(self, store: Store, espera_mensaje: bool) -> None:
        super().__init__(store)
        self.espera_mensaje = espera_mensaje

    async def start(self, session_id: str, prompt: str, **kw: Any) -> str:  # type: ignore[override]
        rid = await super().start(session_id, prompt, **kw)
        doc = self.store.get("runs", rid)
        assert doc is not None
        self.store.update("runs", rid, {"createdAt": _ahora()}, doc["version"])
        return rid

    async def subscribe(self, session_id: str) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "start", "run": "r0", "texto": "elige", "createdAt": _ahora()}
        while self.espera_mensaje and not self.prompts:
            await asyncio.sleep(0.05)
        doc = self.store.get("runs", "r0")
        assert doc is not None
        self.store.update("runs", "r0", {"steps": [PASO], "status": "done"}, doc["version"])
        if not self.prompts:  # nadie escribió antes: el PC la deja pendiente
            sesion = self.store.get("sessions", session_id)
            assert sesion is not None
            pend = {"run": "r0", "tool": "q1", "at": _ahora()}
            self.store.update(
                "sessions", session_id, {"preguntaPendiente": pend}, sesion["version"]
            )
        yield {**PASO, "output": None}
        await asyncio.sleep(3600)


@pytest.mark.parametrize(
    ("suelto", "estado"), [(True, "Sin responder"), (False, "Pregunta para ti")]
)
def test_el_chat_abierto_y_el_feed_ensenan_las_mismas_preguntas_vivas(
    tmp_path: Path, suelto: bool, estado: str
) -> None:
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s1", {"scope": "demo", "title": "Charla", "started": True}, None)
    store.set(
        "runs",
        "r0",
        {"session": "s1", "status": "running", "prompt": "elige", "createdAt": _ahora()},
        None,
    )
    with servidor(tmp_path, store, RunnerQuePregunta(store, suelto)) as url:
        res: dict[str, Any] = guion(
            "pregunta_adelantada_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=["suelto" if suelto else "solo"],
            timeout=120,
        )
    assert res["enDirecto"] == [estado], res
    assert res["trasRecargar"] == [estado], res
    assert res["enFeed"] == ([] if suelto else ["q1"]), res
    assert res["errores"] == []
