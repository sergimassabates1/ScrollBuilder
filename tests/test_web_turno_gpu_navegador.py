"""El turno de la GPU en un navegador: si algo se rompe aquí, la persona no sabe quién la tiene.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import os
from pathlib import Path

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja import i18n, turno_gpu
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize(("ancho", "idioma"), [(390, "es"), (1280, "en")])
def test_la_tarjeta_dice_quien_la_tiene_y_quien_espera(
    tmp_path: Path, ancho: int, idioma: str
) -> None:
    store = Store(tmp_path / "t.db")
    store.set("scopes", "demo", {"name": "Demo", "type": "company"}, None)
    store.set("tasks", "D-1", {"scope": "demo", "title": "Entrenar el clasificador"}, None)
    cfg = config(tmp_path)
    cfg.idioma = idioma
    previo = i18n.idioma()
    i18n.fijar(idioma)
    try:
        # Dos turnos pedidos de verdad por este proceso (vivo, así que no se limpian)
        libre = lambda: (2.0, 24.0, 22.0)  # noqa: E731
        uno = turno_gpu.Turno(store, "D-1", "yo", "python entrenar.py", 12, libre)
        dos = turno_gpu.Turno(store, "render.sh", "yo", "./render.sh", 8, libre)
        dos.pid = os.getppid()
        dos.marca = {"pid": dos.pid, "inicio": turno_gpu.inicio(dos.pid)}
        assert uno.intentar() and not dos.intentar()
        with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
            res = guion(
                "turno_gpu_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=90,
                extra=[str(ancho), idioma],
            )
    finally:
        i18n.fijar(previo)
    es = idioma == "es"
    assert ("Ocupada" if es else "Busy") in res["cabeza"]
    assert "python entrenar.py" in res["filas"][0] and "Entrenar el clasificador" in res["filas"][0]
    espera = "Espera a que la GPU quede libre" if es else "Waiting for the GPU to be free"
    assert espera in res["filas"][1] and "./render.sh" in res["filas"][1]
    assert res["cabe"] and res["errores"] == []
