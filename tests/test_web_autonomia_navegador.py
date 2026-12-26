"""La vista «Autonomía» en un navegador: enseña lo que sale de contar la base, sin datos lo dice y
cabe en móvil y PC, en los dos idiomas. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import autonomia_ext, i18n
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


def _sembrar(store: Store) -> None:
    """Esta semana 24 ejecuciones, 3 con bloqueo (12,5 %); la anterior 25, 10 con bloqueo (40 %);
    y 7 preguntas esta semana: una por día."""
    ahora = datetime.now(UTC)
    ordenes = ["git push origin main", "npm install", "git push", "curl https://example.com"]

    def run(rid: str, hace: int, bloqueos: int, preguntas: int = 0) -> None:
        cuando = (ahora - timedelta(days=hace)).strftime("%Y-%m-%dT%H:%M:%SZ")
        denegadas = [
            {"tool_name": "Bash", "tool_input": {"command": ordenes[(hace + i) % len(ordenes)]}}
            for i in range(bloqueos)
        ]
        pasos = [{"type": "tool", "name": "mcp__bandeja__preguntar"}] * preguntas
        datos = {"createdAt": cuando, "session": rid, "permissionDenials": denegadas}
        store.set("runs", rid, {**datos, "steps": pasos}, None)

    for i in range(24):
        run(f"n{i}", i % 6, 2 if i < 3 else 0, preguntas=1 if i < 7 else 0)
    for i in range(25):
        run(f"v{i}", 7 + i % 7, 1 if i < 10 else 0)


@pytest.mark.parametrize(
    ("ancho", "idioma", "datos"),
    [(390, "es", True), (1280, "en", True), (390, "es", False), (1280, "es", False)],
)
def test_autonomia(tmp_path: Path, ancho: int, idioma: str, datos: bool) -> None:
    store = Store(tmp_path / "t.db")
    if datos:
        _sembrar(store)
    cfg = config(tmp_path)
    cfg.idioma = idioma
    i18n.fijar(idioma)
    try:
        registro = Registro([autonomia_ext.extension(cfg)])
        with servidor(tmp_path, store, None, registro, cfg=cfg) as url:
            res: dict[str, Any] = guion(
                "autonomia_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=90,
                extra=[str(ancho), idioma, "datos" if datos else "vacia"],
            )
    finally:
        i18n.fijar("es")
    assert res["errores"] == [] and not res["desborda"]
    if not datos:
        assert res["cifras"] == ["\u2013", "\u2013"] and res["graficos"] == 0
        assert res["veredicto"] == ["Sin datos suficientes"]
        assert len(res["vacio"]) == 1 and "Todavía no hay datos" in res["vacio"][0]
        return
    pct, dia, veredicto = {
        "es": ("12,5 %", "1,0 / día", "Más autónomo"),
        "en": ("12.5%", "1.0 / day", "More autonomous"),
    }[idioma]
    assert [c.replace("\u00a0", " ") for c in res["cifras"]] == [pct, dia]
    assert res["veredicto"] == [veredicto] and res["vacio"] == []
    assert res["graficos"] == 2
    assert "Bash git push" in res["acciones"]
