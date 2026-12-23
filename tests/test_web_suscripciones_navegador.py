"""Un anillo por suscripción en la cabecera y su panel, en un navegador real (375 y 1280 px).

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import carpeta_capturas, config, guion, requiere_playwright, servidor
from test_suscripciones import CHATGPT, LIMITES, codex_falso, iso

from bandeja import opencode, suscripciones
from bandeja.store import Store

pytestmark = requiere_playwright


def test_anillos_y_cambio_de_principal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Si con tres anillos la cabecera del móvil empuja «Ajustes» fuera, el panel se sale de la
    pantalla o «Hacer principal» no reordena los anillos."""
    ahora = datetime.now(UTC)
    resets = iso(ahora + timedelta(days=3))
    uso_go = {
        vid: {"percent": p, "resetsAt": resets}
        for vid, p in (("rolling", 12), ("weekly", 85), ("monthly", 40))
    }
    monkeypatch.setattr(suscripciones, "FETCH", lambda *a, **k: {"usage": uso_go})
    monkeypatch.setenv(suscripciones.ENV_CODEX, codex_falso(tmp_path, CHATGPT, LIMITES))
    store = Store(tmp_path / "t.db")
    ventanas = {
        "five_hour": {"utilization": 0.21, "resetsAt": iso(ahora + timedelta(hours=3))},
        "seven_day": {"utilization": 0.62, "resetsAt": resets},
    }
    store.set("uso", "claude", {"windows": ventanas, "at": iso(ahora)}, None)
    cfg = config(tmp_path)
    cfg.opencode_claves = tmp_path / "claves.json"
    opencode.Claves(cfg.opencode_claves).guardar("opencode-go", "sk-go-de-prueba")
    with servidor(tmp_path, store, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "suscripciones_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    for caso, r in res.items():
        assert r["orden"] == ["claude", "opencode-go", "codex"], caso
        assert r["ordenTras"] == ["opencode-go", "claude", "codex"], caso
        for nombre, pct in (("Claude", "62 %"), ("OpenCode Go", "85 %"), ("Codex", "81 %")):
            assert f"Uso de {nombre}: {pct}" in r["titulo"], caso
        assert r["botonDentro"] and r["ajustesDentro"] and r["panelDentro"], caso
        assert r["unaFila"] and r["unaFilaSinConexion"] and r["tituloEntero"], caso
        assert r["sinDesborde"] and r["abiertoTras"] and r["cerrado"], caso
        assert r["foco"] == "uso-btn" and r["errores"] == [], caso
