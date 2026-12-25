"""El gráfico de calidad y precio en un navegador, a 375 y 1280 px, en claro y oscuro.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.config import cargar_config
from bandeja.extensiones import registro_de
from bandeja.instalar import crear_config
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.fixture(scope="module")
def visto(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("pareto")
    ruta = tmp / "config" / "config.toml"
    crear_config(
        ruta, idioma_elegido="es"
    )  # extensiones de serie; lo que se comprueba va en español
    cfg = cargar_config(ruta)
    cfg.data_dir = tmp / "datos"
    cfg.auth_path = tmp / "auth.json"
    cfg.opencode_claves = tmp / "claves" / "opencode.json"
    cfg.push_path = tmp / "claves" / "webpush.json"
    store = Store(tmp / "t.db")
    with servidor(tmp, store, RunnerFalso(store), registro_de(cfg), cfg=cfg) as url:
        return guion("pareto_navegador.js", url, carpeta_capturas(tmp))


def test_los_dos_graficos_caben_y_sus_etiquetas_no_se_pisan(visto: dict[str, Any]) -> None:
    """Si el gráfico desborda el móvil o dos nombres caen encima, no se lee qué modelo es cuál."""
    assert visto["errores"] == []
    assert len(visto["vistas"]) == 8
    for nombre, v in visto["vistas"].items():
        assert not v["desborda"] and v["pisadas"] == 0 and v["fuera"] == 0, (nombre, v)
        assert v["etiquetas"] >= v["frontera"] > 0, (nombre, v)
    assert "datos adaptados" in visto["vistas"]["imagen-375-light"]["pie"]


def test_tocar_un_modelo_elegible_lo_deja_elegido(visto: dict[str, Any]) -> None:
    """Si tocar (o Enter) no avisa a quien monta el gráfico, el selector no cambia."""
    for ancho in (375, 1280):
        assert visto[f"elegido-{ancho}"] == [
            "google/gemini-nano-banana-2.1",
            "meta/muse-image-2",
            "meta/muse-image-2",
        ]
        assert "Elegido" in visto[f"ficha-{ancho}"]
        assert visto[f"foco-{ancho}"] == "meta/muse-image-2"  # elegir no suelta el teclado


def test_integraciones_ensena_la_comparativa_sin_tocar_nada(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Si el gráfico volviera a quedar plegado dentro de una ficha, nadie lo encuentra."""
    tmp = tmp_path_factory.mktemp("comparar")
    ruta = tmp / "config" / "config.toml"
    crear_config(ruta)
    cfg = cargar_config(ruta)
    cfg.data_dir = tmp / "datos"
    cfg.auth_path = tmp / "auth.json"
    cfg.opencode_claves = tmp / "claves" / "opencode.json"
    cfg.push_path = tmp / "claves" / "webpush.json"
    store = Store(tmp / "t.db")
    with servidor(tmp, store, RunnerFalso(store), registro_de(cfg), cfg=cfg) as url:
        v = guion("integraciones_comparar.js", url, carpeta_capturas(tmp))
    assert v["errores"] == []
    for ancho in ("375", "1280"):
        for tipo, medida in v["vistas"][ancho].items():
            assert medida == {"visibles": 1, "desborda": False}, (ancho, tipo, medida)
    for ancho in (375, 1280):
        e = v[f"elegido-{ancho}"]
        assert e["hoja"] == [e["tocado"]] and e["pagina"] == [e["tocado"]], (ancho, e)
