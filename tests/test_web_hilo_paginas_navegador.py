"""El hilo de una conversación por páginas, en un navegador real: al abrir, solo las últimas respuestas;
al subir, las anteriores llegan solas y lo que se lee no se mueve. Playwright para Node
(`PLAYWRIGHT_NODE`); sin él, se salta."""

from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright
N = 30


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp_path = tmp_path_factory.mktemp("paginas")
    store = Store(tmp_path / "t.db")
    for sid, n in (("larga", N), ("corta", 2)):
        at = "2026-12-20T10:00:00Z"
        store.set("sessions", sid, {"scope": "demo", "title": sid, "createdAt": at}, None)
        for i in range(n):
            texto = "\n\n".join([f"Respuesta {i}", *["Una línea más de texto."] * 12])
            run = {
                "session": sid,
                "status": "done",
                "prompt": f"mensaje {i}",
                "createdAt": f"2026-12-20T10:{i:02d}:00Z",
                "steps": [{"type": "text", "text": texto}],
            }
            store.set("runs", f"{sid}-{i}", run, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        return guion("hilo_paginas_navegador.js", url, carpeta_capturas(tmp_path), timeout=90)


@pytest.mark.parametrize("vista", ["pc", "movil"])
def test_abre_por_el_final_y_sube_por_paginas_sin_saltar(res: dict[str, Any], vista: str) -> None:
    x = res[vista]
    todos = [f"larga-{i}" for i in range(N)]
    assert x["alAbrir"] == todos[-6:] and x["alFinal"] is True
    assert x["trasFallo"] == {"n": 6, "boton": x["trasFallo"]["boton"]}
    assert "Reintentar" in x["trasFallo"]["boton"]
    assert x["trasReintentar"] == todos[-16:]
    assert abs(x["salto"]) <= 2  # lo que se leía sigue a la misma altura
    assert x["arriba"] == todos and x["botonAlAcabar"] == 0
    assert abs(x["saltoVista"]) <= 2  # ni cambiando de vista con la página en vuelo
    assert x["trasRecargaLenta"][-16:] == todos[-16:]
    assert x["pedidos"][:5] == ["", "larga-24", "larga-24", "larga-14", "larga-4"]
    assert x["corta"] == ["corta-0", "corta-1"] and x["botonCorta"] == 0
    assert x["errores"] == []
