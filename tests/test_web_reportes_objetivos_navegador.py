"""Las vistas Reportes y Objetivos en un navegador.

Si algo se rompe aquí, la persona pulsa el interruptor o cuelga una tarea y no pasa nada.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import objetivos_ext, reportes, reportes_ext
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


class ConResumen(RunnerFalso):
    async def resumir(
        self, texto: str, sistema: str, scope: str | None = None, **_: object
    ) -> str | None:
        return '{"titular": "La portada ya está publicada", "resumen": ["Falta elegir el precio."]}'


@pytest.mark.parametrize("ancho", [390, 1280])
def test_reportes_y_objetivos(tmp_path: Path, ancho: int) -> None:
    cfg = config(tmp_path)
    store = Store(tmp_path / "t.db")
    _, fin = reportes.periodo("semanal", datetime.now(UTC).astimezone(), cerrado=True)
    for tid, t in {
        "A-1": {
            "title": "Portada nueva",
            "status": "done",
            "doneOn": str(fin - timedelta(days=1)),
            "goal": "suelta",
            "deliverable": {
                "check": {"evidence": ["https://example.com/a", "https://example.com/b"]}
            },
        },
        "A-2": {
            "title": "Precio del plan",
            "status": "blocked-question",
            "question": {"text": "¿9 o 12?", "to": "yo"},
        },
        "A-3": {"title": "Escribir el correo de aviso", "status": "frontier"},
    }.items():
        store.set("tasks", tid, {"scope": "demo", "owner": "yo", **t}, None)
    store.set("scopes", "demo", {"name": "Demo", "color": "#0ea5e9", "type": "company"}, None)
    store.set(
        "goals",
        "suelta",
        {"scope": "demo", "title": "Avisar a la lista", "horizon": "semana", "order": 9},
        None,
    )
    registro = Registro([reportes_ext.extension(cfg), objetivos_ext.extension(cfg)])
    runner = ConResumen(store)
    with servidor(tmp_path, store, runner, registro, cfg=cfg) as url:
        res = guion(
            "reportes_objetivos_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=90,
            extra=[str(ancho)],
        )
    assert res["deSerie"] == "false"
    assert res["titular"] == "La portada ya está publicada"
    assert res["mes"] == "0/1"  # la tarea colgada de la semana cuenta en su mes
    assert res["ficha"] == "Semana: Página de compra publicada"
    assert res["anchoReportes"] and res["anchoObjetivos"]  # nada se sale por la derecha
    assert res["paraVer"] == 2 and res["sobran"] == 0  # se ven los dos: no «faltan» más
    assert res["alineados"] and res["repetido"] == 0
    assert res["trasFallo"] == "Semana: Página de compra publicada"  # no enseña lo que no se guardó
    assert "No se ha guardado" in res["aviso"]
    assert res["objetivo"].startswith("Avisar a la lista")
    assert "Precio del plan" in runner.prompts[-1] and "¿Qué falta?" in runner.prompts[-1]
    assert res["intentos"] >= 2 and len(runner.prompts) == 1  # reenviado, preguntado una vez
    assert res["errores"] == []
