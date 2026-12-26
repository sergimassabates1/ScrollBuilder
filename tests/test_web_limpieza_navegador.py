"""La limpieza del tablero en un navegador, en los dos idiomas y en móvil y PC.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from test_limpieza_tablero import _sembrar

from bandeja import i18n
from bandeja.extensiones import Extension, Registro, registro_de
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("idioma", ["es", "en"])
@pytest.mark.parametrize("ancho", [390, 1280])
def test_aceptar_descartar_deshacer_y_elegir_frecuencia(
    tmp_path: Path, ancho: int, idioma: str
) -> None:
    store = Store(tmp_path / "t.db")
    store.set("scopes", "web", {"name": "Mi web", "type": "company"}, None)
    _sembrar(store)
    cfg = config(tmp_path)
    cfg.idioma = idioma
    i18n.fijar(idioma)
    # Como una instalación nueva: con el Feed y el círculo de «En directo»
    cfg.extensiones = [f"bandeja.{n}_ext:extension" for n in ("mazo", "objetivos", "circulo")]
    registro = registro_de(cfg)
    with servidor(tmp_path, store, RunnerFalso(store), registro, cfg=cfg) as url:
        res = guion(
            "limpieza_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=90,
            extra=[str(ancho), idioma],
        )
    assert res["errores"] == []
    assert res["cabe"] and res["cabeAjustes"]
    # De 5 se ven 4; salen de la lista la descartada y la deshecha
    assert res["filas"] == 4 and res["quedan"] == 3
    cancelar, nunca = ("Cancelar", "Nunca") if idioma == "es" else ("Cancel", "Never")
    assert cancelar in res["texto"] and res["marcada"] == nunca
    if idioma == "en":
        for palabra in ("Limpieza", "Dejarla", "tarea", "Cada semana"):
            assert palabra not in res["ajustes"], palabra
        assert "Keep it" in res["texto"]
    doc = store.get("tasks", "T-2")
    assert doc and doc["data"]["status"] == "frontier"
    conf = store.get("config", "limpieza")
    assert conf and conf["data"]["frecuencia"] == "semanal"


def test_con_la_limpieza_de_una_extension_no_sale_nada(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("scopes", "web", {"name": "Mi web", "type": "company"}, None)
    _sembrar(store)
    registro = Registro([Extension("mia", limpia_tareas=True)])
    with servidor(tmp_path, store, RunnerFalso(store), registro) as url:
        res = guion("limpieza_ajena_navegador.js", url, carpeta_capturas(tmp_path), timeout=60)
    assert res == {"directo": 0, "ajustes": 0, "bandeja": 0, "errores": []}
