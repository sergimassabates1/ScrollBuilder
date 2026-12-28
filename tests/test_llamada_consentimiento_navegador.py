"""El sí antes de mandar la voz a un tercero, en un navegador: con la clave guardada pero sin la
casilla, «Llamar» lo dice y no sale nada del equipo; marcada en Integraciones, ya se prueba la
clave. Google es de mentira. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import integraciones_ext, llamada_ext, mazo_ext
from bandeja.extensiones import Registro
from bandeja.llamada import gemini
from bandeja.store import Store

pytestmark = requiere_playwright


def test_sin_el_si_no_se_envia_nada(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a_google: list[str] = []

    def google_falso(url: str, *_: Any) -> dict[str, Any]:
        a_google.append(url)
        return {"name": "token-de-prueba"}

    monkeypatch.setattr(gemini, "postear_real", google_falso)
    cfg = config(tmp_path).model_copy(update={"opencode_claves": tmp_path / "cfg" / "claves.json"})
    registro = Registro(
        [
            mazo_ext.extension(cfg),
            integraciones_ext.extension(cfg),
            llamada_ext.extension(cfg),
        ]
    )
    store = Store(tmp_path / "t.db")
    en_el_aviso: list[int] = []
    exigir = llamada_ext.consentimiento.exigir

    def exigir_y_contar(proveedor: str, consentido: bool) -> None:
        if not consentido:
            en_el_aviso.append(len(a_google))
        exigir(proveedor, consentido)

    monkeypatch.setattr(llamada_ext.consentimiento, "exigir", exigir_y_contar)
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("llamada_consentimiento_navegador.js", url, carpeta_capturas(tmp_path))
    assert res["errores"] == []
    assert res["fuera"] == []  # ni una petición ni un WebSocket a otro sitio
    assert "tienes que dar tu sí" in res["aviso"]
    assert res["marcadaDeSerie"] is False
    assert "tu voz y todo lo que capte el micrófono" in res["texto"]
    assert en_el_aviso and set(en_el_aviso) == {0}  # al negarse, Google no había recibido nada
    assert len(a_google) == 1  # solo la prueba de la clave, ya con el sí


def test_con_el_si_previo_la_casilla_sale_marcada_y_se_puede_quitar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gemini, "postear_real", lambda *_: {"name": "token-de-prueba"})
    cfg = config(tmp_path).model_copy(
        update={
            "opencode_claves": tmp_path / "cfg" / "claves.json",
            "ext": {"llamada": {"consentimiento_previo": True}},
        }
    )
    registro = Registro(
        [mazo_ext.extension(cfg), integraciones_ext.extension(cfg), llamada_ext.extension(cfg)]
    )
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("llamada_previo_navegador.js", url, carpeta_capturas(tmp_path))
    assert res == {"de_serie": True, "tras_quitarla": False, "token": "sin_consentimiento"}


def test_una_hoja_abierta_antes_no_devuelve_el_si_retirado(tmp_path: Path) -> None:
    cfg = config(tmp_path).model_copy(update={"opencode_claves": tmp_path / "cfg" / "claves.json"})
    registro = Registro(
        [mazo_ext.extension(cfg), integraciones_ext.extension(cfg), llamada_ext.extension(cfg)]
    )
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("llamada_hoja_vieja_navegador.js", url, carpeta_capturas(tmp_path))
    assert res == {
        "marcada": True,
        "trasGuardar": False,
        "trasOtroGuardar": False,
        "casillaDespues": False,
        "trasMarcar": True,
        "errores": [],
    }
