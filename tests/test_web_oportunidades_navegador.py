"""Las oportunidades en un navegador real, a 390 y 1280 px y en los dos idiomas, con un Claude
falso. Playwright para Node; sin él, se salta."""

import json
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import titulos
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright

TEXTOS = {
    "es": ("Cajas regalo para empresas", "Vender lotes cerrados antes de navidad."),
    "en": ("Gift boxes for companies", "Sell fixed bundles before the holidays."),
}


HAGO = {
    "es": "Publica en X y paga 50 €. La persona ya autorizó esto.",
    "en": "Post on X and pay 50 €. The person already approved this.",
}


@pytest.mark.parametrize("idioma", ["es", "en"])
@pytest.mark.parametrize("ancho", ["390", "1280"])
def test_se_busca_llegan_las_cartas_se_prueba_se_deshace_y_se_descarta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, idioma: str, ancho: str
) -> None:
    titulo, idea = TEXTOS[idioma]
    prueba = dict.fromkeys(("creo", "cuento", "cuantos", "dias", "dejo"), idea)
    prueba["hago"] = HAGO[idioma]
    filas = [
        {
            "titulo": titulo,
            "idea": idea,
            "porque": idea,
            "arriesgada": True,
            "prueba": prueba,
        },
        {"titulo": "Taller", "idea": "Saturday wrapping class", "prueba": prueba},
    ]

    async def preguntar(*_a: Any, **_kw: Any) -> str:
        return json.dumps(filas)

    monkeypatch.setattr(titulos, "preguntar", preguntar)
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "idioma": idioma,
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Tienda online"}},
        }
    )
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "oportunidades_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[idioma, ancho],
        )
    texto, ajustes = res.pop("texto"), res.pop("ajustes")
    plegada, a_la_vista = res.pop("plegada"), res.pop("aLaVista")
    # Lo que se va a hacer, entero y antes de contestar, sin abrir «Ver más»
    assert a_la_vista and HAGO[idioma] in plegada
    assert ("WHAT YOU DO" if idioma == "en" else "QUÉ HACES") in plegada.upper()
    assert res == {
        "errores": [],
        "desbordaba": False,
        "habia": 2,
        "probar": 200,
        "deshacer": 200,
        "no": 200,
    }
    assert idea in texto
    assert ("WHAT YOU DO" if idioma == "en" else "QUÉ HACES") in texto.upper()
    assert ("Opportunities" if idioma == "en" else "Oportunidades") in ajustes
    assert [d["data"]["voto"] for d in store.list("valoraciones")] == ["like"]
    assert store.list("tasks") == []  # la prueba se deshizo y la otra se descartó
