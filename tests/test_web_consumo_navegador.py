"""La vista «Consumo» en un navegador: carga sus gráficos, cabe en móvil y PC y sale en los dos
idiomas. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import consumo_ext, i18n, reparto
from bandeja.extensiones import Registro
from bandeja.reparto import Reparto
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize(("ancho", "idioma"), [(390, "es"), (1280, "en")])
def test_consumo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, idioma: str) -> None:
    raiz = tmp_path / "claude"
    (raiz / "-p").mkdir(parents=True)
    cuando = (datetime.now(UTC) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    store = Store(tmp_path / "t.db")
    # La semana abierta alrededor de ahora: sin ella acaba el lunes a las 00:00 UTC y, justo después,
    # lo gastado «hace 5 minutos» cae en la anterior y la vista sale vacía.
    fin = (datetime.now(UTC) + timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
    store.set(
        "uso", "claude", {"windows": {"seven_day": {"utilization": 0.42, "resetsAt": fin}}}, None
    )
    for i, (titulo, modelo) in enumerate(
        [("Portada de la tienda", "claude-opus-5"), ("Carrito", "claude-sonnet-5")]
    ):
        store.set("sessions", f"s{i}", {"scope": "demo", "title": titulo}, None)
        uso = {"output_tokens": 900 * (i + 1)}
        mensaje = {"id": f"m{i}", "model": modelo, "usage": uso}
        fila = {"type": "assistant", "timestamp": cuando, "message": mensaje}
        (raiz / "-p" / f"s{i}.jsonl").write_text(json.dumps(fila) + "\n")
    store.set("scopes", "demo", {"name": "Demo", "color": "#0ea5e9", "type": "company"}, None)
    monkeypatch.setattr(reparto, "Reparto", lambda s, o: Reparto(s, o, raiz))
    cfg = config(tmp_path)
    cfg.idioma = idioma
    i18n.fijar(idioma)
    try:
        registro = Registro([consumo_ext.extension(cfg)])
        with servidor(tmp_path, store, None, registro, cfg=cfg) as url:
            res = guion(
                "consumo_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=90,
                extra=[str(ancho), idioma],
            )
    finally:
        i18n.fijar("es")
    assert res["errores"] == [] and not res["desborda"]
    assert res["focoPie"] == "SUMMARY"
    primero = {"es": "Por modelo", "en": "By model"}[idioma]
    assert len(res["graficos"]) == 5 and res["graficos"][0] == primero
