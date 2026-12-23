"""Codex en la web: el botón «Seguir con …» de una respuesta parada a medias y la opción de Codex
desactivada en Ajustes. Navegador real."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_codex import Falso

from bandeja.store import Store

pytestmark = requiere_playwright


def _sesion(store: Store, sid: str, titulo: str, seguir: dict[str, Any]) -> None:
    datos = {"scope": "demo", "title": titulo, "task": None, "owner": "ana", "started": True}
    store.set("sessions", sid, {**datos, "lastMessageAt": "2026-11-20T10:01:00Z"}, None)
    store.set(
        "runs",
        f"r-{sid}",
        {
            "session": sid,
            "status": "failed",
            "prompt": "añade una fila",
            "error": "se paró",
            "seguir": seguir,
            "createdAt": "2026-11-20T10:00:00Z",
            "endedAt": "2026-11-20T10:01:00Z",
        },
        None,
    )


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("codex-web")
    (tmp_path / "bin").mkdir()
    falso = Falso(tmp_path / "bin")
    store = Store(tmp_path / "t.db")
    _sesion(store, "sq", "A medias", {"modelo": "codex/default", "nombre": "Codex"})
    runner = RunnerFalso(store)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("BANDEJA_CODEX_BIN", str(falso.bin))
        mp.setenv("CODEX_HOME", str(Path(tmp_path) / "codex-home"))
        with servidor(tmp_path, store, runner) as url:
            res = guion("codex_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)
    yield {**res, "prompts": runner.prompts}


def test_seguir_con_manda_el_mensaje_de_continuar_y_codex_sale_desactivado_donde_no_vale(
    corrida: dict[str, Any],
) -> None:
    assert corrida["errores"] == []
    assert corrida["boton"] == "Seguir con Codex"
    assert corrida["prompts"] == ["Sigue desde donde se quedó, sin repetir lo que ya está hecho."]
    assert corrida["elegido"] == "Codex"
    assert corrida["desactivado"] and "Codex" in corrida["motivo"]
    assert not corrida["enConversacion"] and corrida["secundaria"] == "codex/default"
    assert corrida["estado"].startswith("Codex: conectado.")
