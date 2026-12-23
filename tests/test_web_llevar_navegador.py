"""«Llevar a un proyecto…» de punta a punta en un navegador.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import asyncio
from pathlib import Path
from typing import Any

from navegador import carpeta_capturas, guion, requiere_playwright, servidor
from test_llevar import Resumidor

from bandeja.store import Store

pytestmark = requiere_playwright


class Lento(Resumidor):
    async def resumir(self, texto: str, sistema: str) -> str | None:
        await asyncio.sleep(1.5)
        return await super().resumir(texto, sistema)


def test_llevar_a_un_proyecto(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for i, nombre in enumerate(("movil", "pc")):
        hora = f"2026-01-0{i + 1}T10:00:00Z"
        sesion = {"scope": "", "title": f"Charla {nombre}", "createdAt": hora, "started": True}
        store.set("sessions", nombre, sesion, None)
        run = {
            "session": nombre,
            "status": "done",
            "createdAt": hora,
            "endedAt": hora,
            "prompt": "Quiero un logo sencillo",
            "result": "Vale: dos colores y sin degradados.",
        }
        store.set("runs", f"r-{nombre}", run, None)
    runner = Lento(store)
    with servidor(tmp_path, store, runner) as url:
        res: dict[str, Any] = guion(
            "llevar_navegador.js", url, carpeta_capturas(tmp_path), timeout=90
        )
    for nombre in ("movil", "pc"):
        assert "> Objetivo: un logo." in res[nombre]["cuadro"]
        assert "sin enviar" in res[nombre]["nota"]
        assert "Llevada a Demo" in res[nombre]["enlace"]
        assert res[nombre]["alVolver"] == res[nombre]["cuadro"]
        assert res[nombre]["trasRecargar"] == res[nombre]["cuadro"] + "seguir con el logo"
        assert res[nombre]["trasEnviar"] == {"cuadro": "", "nota": 0}
        assert res[nombre]["textosGuardados"] == []  # al enviar no queda el texto en el dispositivo
    assert res["movil"]["sinRedTrasRecargar"] == {"cuadro": "", "nota": 0}
    assert res["envios"] == []  # nada se envía solo
    assert res["errores"] == []
    assert len(runner.prompts) == 2  # cada borrador llega una sola vez
