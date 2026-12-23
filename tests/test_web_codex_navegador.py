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
    datos = {"scope": "demo", "title": "Con Codex", "task": None, "owner": "ana", "started": True}
    motor = {"motor": "codex", "model": "codex/default", "lastMessageAt": "2026-11-20T09:00:00Z"}
    store.set("sessions", "cx", {**datos, **motor}, None)
    # Eligió Codex, pero contesta Claude (plan agotado); y un mensaje que espera la pausa de un 429.
    claude = {"motor": None, "model": "codex/default", "contesta": "sonnet"}
    otra = {**datos, **claude, "title": "Contesta Claude", "lastMessageAt": "2026-11-20T08:00:00Z"}
    store.set("sessions", "cl", otra, None)
    pausa = {**datos, **motor, "title": "En pausa", "lastMessageAt": "2026-11-20T07:00:00Z"}
    store.set("sessions", "pa", pausa, None)
    store.set(
        "runs",
        "r-pa",
        {
            "session": "pa",
            "status": "queued",
            "prompt": "sigue",
            "esperaMotor": {"motor": "codex", "segundos": 48},
            "createdAt": "2026-11-20T07:00:00Z",
        },
        None,
    )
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


def test_con_codex_la_caja_de_texto_no_nombra_a_claude(corrida: dict[str, Any]) -> None:
    """Si siguiera diciendo «Claude», quien eligió Codex no sabría quién le va a contestar."""
    assert corrida["cajaAntes"].endswith("a Claude")
    for caja in (corrida["cajaAbierta"], corrida["cajaElegido"]):
        assert caja.endswith("a Codex") and "Claude" not in caja


def test_la_caja_y_el_selector_nombran_a_quien_contesta_y_la_pausa_se_dice(
    corrida: dict[str, Any],
) -> None:
    assert corrida["cajaClaude"].endswith("a Claude")
    assert "Sonnet" in corrida["selectorClaude"] and "Codex" not in corrida["selectorClaude"]
    assert "como mucho en 48 s" in corrida["pausa"] and "Codex" in corrida["pausa"]
