"""Adjuntar desde el cuadro de la conversación y ver la imagen en grande, en un navegador real.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta. Servidor real con uvicorn, un runner falso
y datos ficticios."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, png, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_adjuntar_imagenes_y_soltar_un_pdf_en_la_conversacion(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    carpeta = carpeta_capturas(tmp_path)
    png(carpeta / "captura-de-prueba.png", 3, 640, 400)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion("adjuntos_visor_navegador.js", url, carpeta, timeout=180)
    assert res["movil"]["menu"] == ["Galería", "Archivo"]
    # Con un tipo que no es imagen, Chrome de Android no abre su selector de fotos.
    assert res["movil"]["accept"] == "image/*,application/x-galeria"
    assert res["movil"]["menuCerrado"] is True
    assert res["pc"]["menu"] == 0 and res["pc"]["accept"] is None
    assert res["pc"]["marcado"] == 1 and res["pc"]["desmarcado"] == 0
    assert res["pc"]["pdf"] == ["PDF", "informe-de-prueba.pdf"] and res["pc"]["pdfEnviado"] == "PDF"
    for r in res.values():
        assert r["chip"] == {"zoom": True, "sigue": True}
        assert r["hilo"] == {"zoom": True, "sigue": True}
        assert r["pestanas"] == 1 and r["errores"] == []
