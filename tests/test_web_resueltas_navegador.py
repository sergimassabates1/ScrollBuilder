"""La fallida que se cerró sola se ve en la limpieza, con su motivo, y se deshace de un toque.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from test_resueltas import AHORA, SI, _fallida, _hecha

from bandeja import resueltas
from bandeja.extensiones import registro_de
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_se_ve_el_motivo_y_se_deshace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    store = Store(tmp_path / "t.db")
    store.set("scopes", "web", {"name": "Mi web", "type": "company"}, None)
    _fallida(store)
    _hecha(store, **{"from": "T-1"})

    async def juzgar(*_: object) -> dict[str, object]:
        return {k: SI[k] for k in ("resuelta", "por", "motivo")}

    monkeypatch.setattr(resueltas, "juzgar", juzgar)
    nucleo = SimpleNamespace(store=store)
    casos = resueltas.por_juzgar(store, AHORA)
    assert asyncio.run(resueltas.revisar(nucleo, casos, AHORA)) == ["T-1"]  # type: ignore[arg-type]
    cfg = config(tmp_path)
    cfg.extensiones = [f"bandeja.{n}_ext:extension" for n in ("mazo", "objetivos", "circulo")]
    with servidor(tmp_path, store, RunnerFalso(store), registro_de(cfg), cfg=cfg) as url:
        res = guion(
            "resueltas_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=60,
            extra=[str(ancho)],
        )
    assert res["errores"] == [] and res["cabe"]
    assert "Cerrada sola" in res["texto"] and "T-2 midió lo que faltaba" in res["texto"]
    doc = store.get("tasks", "T-1")
    assert doc and doc["data"]["status"] == "failed"
