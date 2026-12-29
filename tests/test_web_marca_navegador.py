"""«Crear logo y marca» en el navegador: cada pantalla cabe, un solo botón principal y las carreras
(recargar a mitad, fallo y reintento, «Otra marca» en vuelo, crear mientras dibuja con la respuesta
perdida).

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_proyecto_hablado import leido
from test_proyecto_marca import COLORES, OTROS, marca_dicha, pagina, svg
from test_web_bienvenida_navegador import _preparar

from bandeja import i18n, logo_dibujado, objetivos
from bandeja.bienvenida import Bienvenida
from bandeja.config import Config
from bandeja.extensiones import registro_de
from bandeja.proyecto_nuevo import marca
from bandeja.proyecto_nuevo.hablado import Borrador
from bandeja.store import Store

pytestmark = requiere_playwright

PROPUESTOS = ("Abrir una lista de espera para las primeras revisiones", "Elegir las primeras bicis")


class Pintor(RunnerFalso):
    """El logo tarda lo que diga cada respuesta: `(segundos, svg o None)`."""

    def __init__(self, store: Store, ficha: str, logos: list[tuple[float, str | None]]) -> None:
        super().__init__(store)
        self.ficha, self.logos = ficha, logos

    async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str | None:
        if sistema == logo_dibujado.SISTEMA_LOGO:
            tarda, dice = self.logos.pop(0)
            await asyncio.sleep(tarda)
            return dice
        await asyncio.sleep(0.3)
        if sistema.startswith("Escribes la primera página"):
            return pagina()
        if sistema.startswith("Completas la marca"):
            return marca_dicha(OTROS, PROPUESTOS)
        return self.ficha


def _probar(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    modo: str,
    ancho: int,
    tema: str,
    idioma: str,
    logos: list[tuple[float, str | None]],
    tipo: str = "empresa",
) -> tuple[dict[str, Any], Config, Store]:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, idioma)
    monkeypatch.setattr(marca, "SEGUIR_S", 2.5)
    ficha = leido(
        nombre="Taller Norte",
        idea="Bicis hechas a mano en el barrio",
        tipo=tipo,
        origen="cero",
        objetivos=["vender veinte bicis hechas a mano cada mes", "abrir los sábados"],
        colores=COLORES,
    )
    modelo = Pintor(store, ficha, logos)
    try:
        with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
            res = guion(
                "marca_vuelta_navegador.js" if modo == "vuelta" else "marca_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=150,
                extra=[str(ancho)] if modo == "vuelta" else [str(ancho), tema, idioma, modo],
            )
    finally:
        i18n.fijar("es")
    assert res["errores"] == [] and res.get("mal", []) == []
    return res, cfg, store


@pytest.mark.parametrize(
    ("ancho", "tema", "idioma"),
    [(390, "dark", "es"), (375, "light", "es"), (375, "dark", "en"), (1280, "light", "en")],
)
def test_fallo_reintento_recarga_y_otra_marca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, tema: str, idioma: str
) -> None:
    logos = [(6.0, None), (0.3, svg("#f2ead8")), (5.0, svg("#000000"))]
    res, cfg, store = _probar(tmp_path, monkeypatch, "entero", ancho, tema, idioma, logos)
    es = idioma == "es"
    assert res["botones2"] == (
        ["Crear logo y marca", "Crear sin logo"]
        if es
        else ["Create logo and brand", "Create without logo"]
    )
    assert res["titulo3"] == ("Creando tu marca" if es else "Creating your brand")
    assert res["tiempo"] == (
        f"Unos {marca.SEGUNDOS['empresa']}" if es else f"About {marca.SEGUNDOS['empresa']}"
    ) + (" segundos" if es else " seconds")
    assert res["enMarcha"][1] == res["recargado"][1] == "logo:haciendo"
    assert res["fallo"][0] == ["colores:listo", "logo:fallo", "web:listo"]
    assert res["fallo"][1] == ("Reintentar el logo" if es else "Retry the logo")
    assert res["animado"] == "pn-dibuja" and res["quieto"] == "none"
    assert res["recorte"] == ["none", "none"]
    assert res["propuestos"] == 1
    assert res["plegadas"] == [0, "Ver 2 ideas de objetivos" if es else "See 2 goal ideas", 2]
    assert res["plegadasDespues"].endswith("Añadidas: 1" if es else "Added: 1")
    assert min(res["huecos"]) >= 16 and max(res["huecos"]) == min(res["huecos"]), res["huecos"]
    assert all(arriba >= 6 and abajo >= 6 for arriba, abajo in res["relleno"]), res["relleno"]
    alto, escala = res["vista"]
    assert alto >= 88 and escala < 0.6, res["vista"]
    assert res["grande"] == [1, "", True]  # un solo botón (cerrar), sin scripts, y se cierra
    assert res["otra"] == [("Creando otra marca" if es else "Creating another brand"), True]
    assert res["mientras"] == [True, True]
    assert res["elegido"] == "Taller Norte"
    metas = [g["data"]["title"] for g in store.list(objetivos.COLECCION)]
    assert sorted(metas) == sorted(
        ["vender veinte bicis hechas a mano cada mes", "abrir los sábados", PROPUESTOS[0]]
    )
    sid = next(i for i, s in cfg.scopes.items() if s.name == "Taller Norte")
    identidad = store.get("scopes", sid)
    assert identidad and identidad["data"]["identidad"]["colores"] == OTROS
    logo = Bienvenida(store, cfg, None).logo(sid)
    assert logo and "#000000" in logo.read_text()
    guardada = (cfg.scopes[sid].repo / "web" / "index.html").read_text()
    assert "Leer sin ruido" in guardada and "Content-Security-Policy" in guardada


@pytest.mark.parametrize(
    ("modo", "ancho", "tipo"), [("tarde", 390, "empresa"), ("personal", 375, "personal")]
)
def test_se_sigue_sin_esperar_y_se_crea_mientras_dibuja(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, modo: str, ancho: int, tipo: str
) -> None:
    # En lo personal llega con el paso 4 a la vista; en lo otro, después de crear.
    tarda = 5.0 if modo == "personal" else 9.0
    res, cfg, store = _probar(
        tmp_path, monkeypatch, modo, ancho, "light", "es", [(tarda, svg("#f2ead8"))], tipo
    )
    assert "Puedes seguir" in res["tardando"] and res["elegido"] == "Taller Norte"
    cosa = "icono" if modo == "personal" else "logo"
    assert res["botones2"] == [
        f"Crear {'icono' if cosa == 'icono' else 'logo y marca'}",
        f"Crear sin {cosa}",
    ]
    assert f"{cosa} llega en cuanto esté" in res["falta"]
    sid = next(i for i, s in cfg.scopes.items() if s.name == "Taller Norte")
    assert len([s for s in cfg.scopes.values() if s.name == "Taller Norte"]) == 1
    assert Bienvenida(store, cfg, None).logo(sid)
    identidad = store.get("scopes", sid)
    assert identidad and identidad["data"]["identidad"]["logo"]
    if modo == "personal":
        assert res["muestras"] == 1 and len(identidad["data"]["identidad"]["colores"]) == 1


@pytest.mark.parametrize(("ancho", "tema", "idioma"), [(375, "light", "es"), (1280, "dark", "en")])
def test_la_carpeta_se_avisa_y_un_logo_agotado_se_reintenta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, tema: str, idioma: str
) -> None:
    cfg, ruta, store, casa_ = _preparar(tmp_path, monkeypatch, idioma)
    (casa_ / "huerta").mkdir(exist_ok=True)
    modelo = Pintor(
        store,
        leido(nombre="Faro", idea="Un boletín", origen="cero", colores=COLORES),
        [(60.0, None), (0.3, svg("#f2ead8"))],
    )
    motor = Borrador(store, cfg, modelo, ruta)

    async def preparar() -> None:
        motor.contar("Faro, un boletín")
        await motor.esperar()
        bid = str(motor.leer()["id"])  # type: ignore[index]
        motor.marca(bid, "crear")
        await asyncio.sleep(1)
        motor.crear(borrador=bid)
        for t in list(motor._haciendo):  # el logo se queda a deber
            t.cancel()
        await motor.esperar_marca()
        doc = store.get("proyecto_nuevo", f"creado-{bid}")
        assert doc
        doc["data"]["marca"]["fallidos"] = marca.RETOMAR_MAX
        store.set("proyecto_nuevo", doc["id"], doc["data"], doc["version"])
        modelo.ficha = leido(nombre="Huerta", idea="Cestas", origen="empezado", colores=COLORES)
        motor.contar("La huerta, que ya tengo empezada")
        await motor.esperar()
        motor.cambiar({"carpeta": str(casa_ / "huerta")})

    asyncio.run(preparar())
    try:
        with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
            res = guion(
                "marca_deuda_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=120,
                extra=[str(ancho), tema, idioma],
            )
    finally:
        i18n.fijar("es")
    es = idioma == "es"
    assert res["errores"] == []
    assert ("Claude" in res["sale"]) and ("Faro" in res["aviso"])
    assert res["falta"].startswith("El logo no ha salido." if es else "The logo didn't come out.")
    assert res["despues"] == 0 and res["alto"] >= 44


@pytest.mark.parametrize("ancho", [375, 390])
def test_el_foco_la_pagina_los_fallos_y_crear_sin_respuesta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    # El logo tarda lo bastante para que la consulta periódica siga durante casi todo.
    logos = [(25.0, svg("#f2ead8"))]
    res, cfg, _ = _probar(tmp_path, monkeypatch, "vuelta", ancho, "light", "es", logos)
    assert res["visor"] == [True, ""] and res["pedidas"] == 0
    for paso in ("paso4", "paso3"):
        visto = res[paso]
        assert visto["desborda"] <= 1 and not visto["fuera"], (paso, visto)
        assert visto["reintentar"] == 1, (paso, visto)
    assert res["paso4"]["dicho"] == [
        "No ha salido: letra, logo y página web. Se queda lo de antes. Reintentar"
    ]
    assert res["sigue"] == 1 and res["creado"]
    assert len([s for s in cfg.scopes.values() if s.name == "Taller Norte"]) == 1
