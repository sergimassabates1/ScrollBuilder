"""Crear un proyecto hablando, en el navegador: cada paso cabe y su botón se ve, en los anchos,
temas e idiomas, con teclado, sin movimiento, sin conexión y con Claude fallando.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_proyecto_hablado import leido
from test_web_bienvenida_navegador import _preparar

from bandeja import i18n, objetivos
from bandeja.config import Config
from bandeja.extensiones import registro_de
from bandeja.store import Store

pytestmark = requiere_playwright

COLORES = ["#1f5c38", "#f2ead8", "#a63a0a"]
TEXTOS = {
    "es": (
        "Taller Norte",
        "Bicis hechas a mano en el barrio",
        "vender 20 bicis al mes",
        "tener web",
    ),
    "en": (
        "North Workshop",
        "Handmade bikes for the neighbourhood",
        "sell 20 bikes a month",
        "have a website",
    ),
}


class Modelo(RunnerFalso):
    def __init__(self, store: Store, respuestas: list[str | None]) -> None:
        super().__init__(store)
        self.respuestas = respuestas

    async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str | None:
        await asyncio.sleep(1.2)
        return self.respuestas.pop(0)


def _probar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, tema: str, idioma: str
) -> tuple[dict[str, Any], Config, Store]:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, idioma)
    nombre, idea, meta, web = TEXTOS[idioma]
    primero = leido(nombre=nombre, idea=idea, colores=COLORES)
    modelo = Modelo(store, [primero, leido(objetivos=[meta, web]), None, leido()])
    try:
        with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
            res = guion(
                "proyecto_nuevo_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=150,
                extra=[str(ancho), tema, idioma],
            )
    finally:
        i18n.fijar("es")
    assert res["errores"] == []
    return res, cfg, store


@pytest.mark.parametrize("idioma", ["es", "en"])
@pytest.mark.parametrize("tema", ["light", "dark"])
@pytest.mark.parametrize("ancho", [390, 375, 1280])
def test_de_la_pregunta_al_proyecto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, tema: str, idioma: str
) -> None:
    res, cfg, store = _probar(tmp_path, monkeypatch, ancho, tema, idioma)
    es = idioma == "es"
    nombre, _, meta, _ = TEXTOS[idioma]
    # Paso 1: solo la pregunta, la línea de apoyo y la caja.
    assert res["botones1"] == 0
    assert res["paso1"].split("\n")[0] == (
        "¿Qué quieres crear?" if es else "What do you want to create?"
    )
    assert len([x for x in res["paso1"].split("\n") if x]) == 2
    for clave in ("cabe1", "cabe2", "cabe2b", "cabeFallo", "cabeElegir", "cabeHoja", "cabe2e"):
        assert res[clave], clave
    assert res["sinRed"][1] == "Taller Norte" and res["sinRed"][0]
    assert res["nombre"] == nombre and res["muestras"] == 3
    assert ("supuesto" if es else "assumed") in res["pildoras"]
    assert res["pregunta1"].startswith("¿Qué quieres conseguir" if es else "What do you want")
    assert res["pregunta2"].startswith("¿Es una empresa" if es else "Is it a business")
    assert res["tipo"] == ("Empresa" if es else "Company")
    assert res["movimiento"] != "none" and res["quieto"] == "none"
    assert res["sigueAbierta"] == 1 and res["foco"]
    assert res["recargado"] == ["Taller Sur" if es else "South Workshop", res["tipo"], 1]
    assert res["fallo"] and res["sinCarpeta"] and "mi-tienda" in res["carpeta"]
    assert res["limpio"] and not res["inerte"]
    sid = next(i for i, s in cfg.scopes.items() if s.name == res["recargado"][0])
    assert res["elegido"] == res["recargado"][0]
    assert cfg.scopes[sid].repo.name == "mi-tienda"
    ficha = store.get("scopes", sid)
    assert ficha and ficha["data"]["origen"] == "empezado"
    assert ficha["data"]["identidad"]["colores"] == COLORES
    assert [g["data"]["title"] for g in store.list(objetivos.COLECCION)] == [meta]
