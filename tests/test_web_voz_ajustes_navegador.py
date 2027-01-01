"""Ajustes → Voz en un navegador real y en un móvil: con el modelo de serie (solo idioma y palabras) y sin él.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import time
from pathlib import Path
from typing import Any

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja import voz_config, voz_parakeet
from bandeja.extensiones import Extension, Proveedor, Registro
from bandeja.store import Store

pytestmark = requiere_playwright


class OidoRepasable:
    en_vivo = True
    repasable = True
    modelo = "falso"

    def __init__(self, conf: Any) -> None:
        pass

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        pass


def test_se_eligen_idioma_repaso_y_vocabulario_y_siguen_al_recargar(tmp_path: Path) -> None:
    local = Proveedor(
        id="local",
        nombre="En este equipo (Whisper)",
        capacidad="voz",
        crear=OidoRepasable,
        disponible=lambda: True,
        tipo="local",
    )
    store = Store(tmp_path / "t.db")
    with servidor(
        tmp_path,
        store,
        RunnerFalso(store),
        registro=Registro([Extension(nombre="local-falso", proveedores=[local])]),
        cfg=config(tmp_path).model_copy(update={"voz": "local"}),
    ) as url:
        res = guion("voz_ajustes_navegador.js", url, carpeta_capturas(tmp_path), timeout=90)
    assert res["antes"] == ["auto", "no"]
    assert res["despues"] == ["es", "si"]
    assert res["vocabulario"] == ["mini PC | en vez de «Minecraft», «mini pez»", "Kubernetes"]
    assert not res["desborda"] and res["errores"] == []


def test_con_el_modelo_de_serie_solo_hay_idioma_y_palabras(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Modelos, claves o gráficos que elegir donde ya no hay nada que elegir."""
    ultra = tmp_path / "ultra"
    ultra.mkdir()
    for n in voz_parakeet.FICHEROS:
        (ultra / n).write_text("")
    monkeypatch.setenv("BANDEJA_PARAKEET_DIR", str(ultra))
    monkeypatch.setattr(voz_parakeet, "disponible", lambda: True)
    monkeypatch.setattr(voz_config, "find_spec", lambda n: object())
    store = Store(tmp_path / "t.db")
    with servidor(
        tmp_path, store, RunnerFalso(store), registro=Registro([]), cfg=config(tmp_path)
    ) as url:
        res = guion("voz_ajustes_navegador.js", url, carpeta_capturas(tmp_path), timeout=90)
    assert res["antes"] == ["auto"] and res["despues"] == ["es"]
    assert res["idiomas"] == ["auto", "es", "en"]
    assert res["controles"] == {"botones": 0, "modelos": 0, "graficos": 0, "abierto": False}
    assert res["vocabulario"] == ["mini PC | en vez de «Minecraft», «mini pez»", "Kubernetes"]
    assert not res["desborda"] and res["errores"] == []


@pytest.mark.parametrize("caso", ["acaba", "falla"])
def test_la_primera_vez_se_espera_a_la_descarga_y_no_se_pregunta_nada(
    caso: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quien dicta antes de que acabe la descarga veía proveedores y claves que elegir, o el chat
    bloqueado unos minutos; y, si la descarga fallaba, «No he oído nada»."""
    fin = [float("inf")]

    def lanzar(self: Any) -> None:
        fin[0] = min(fin[0], time.monotonic() + 10)
        self.hecho = 0.3

    ultra = voz_parakeet.Descarga
    monkeypatch.setattr(voz_parakeet, "disponible", lambda: True)
    monkeypatch.setattr(voz_config, "find_spec", lambda n: object())
    monkeypatch.setattr(ultra, "lanzar", lanzar)
    monkeypatch.setattr(ultra, "lista", lambda self: caso == "acaba" and time.monotonic() > fin[0])
    monkeypatch.setattr(ultra, "bajando", lambda self: time.monotonic() <= fin[0] < float("inf"))

    def texto(self: Any, pcm: Any, idioma: str | None = None) -> str:
        if not self.listo():
            raise RuntimeError(self.falta())
        return "hola de verdad"

    def parcial(self: Any, *a: Any) -> dict[str, Any]:
        raise RuntimeError(self.falta())

    monkeypatch.setattr(voz_parakeet.OidoLigero, "texto", texto)
    monkeypatch.setattr(voz_parakeet.OidoLigero, "parcial", parcial)
    monkeypatch.setattr(voz_parakeet.OidoLigero, "preparar", lambda self: self.descarga.lanzar())
    store = Store(tmp_path / "t.db")
    sesion = {"scope": "demo", "title": "Conversación A", "owner": "ana", "started": True}
    store.set("sessions", "sa", sesion, None)
    with servidor(
        tmp_path, store, RunnerFalso(store), registro=Registro([]), cfg=config(tmp_path)
    ) as url:
        res = guion(
            "voz_primera_vez_navegador.js", url, carpeta_capturas(tmp_path), 90, extra=[caso]
        )
    assert "se escribirá solo al acabar de descargar la voz (30 %)" in res["tira"]
    assert "se transcribirá al volver la conexión" in res["tiraSinPc"]
    assert "%" not in res["tiraSinPc"]
    assert res["libre"] and res["pisa"] == [False, False, False]
    assert res["texto"].split() == ["escribo", "otra", "cosa"] + (
        ["hola", "de", "verdad"] if caso == "acaba" else []
    )
    dicho = " ".join(res["avisos"])
    assert "No he oído nada" not in dicho
    assert ("No se pudo descargar el modelo de voz" in dicho) == (caso == "falla")
    assert res["tarjetas"] == 0 and res["errores"] == []


def test_sin_dictado_local_la_tarjeta_da_el_comando_y_deja_la_nube(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quien instaló sin voz no sabe cómo añadirla desde el móvil, o se queda sin la opción de nube."""
    monkeypatch.setattr(voz_parakeet, "disponible", lambda: False)
    monkeypatch.setattr(voz_config, "find_spec", lambda n: None)
    origen = 'git = "https://github.com/alguien/scrollbuilder"'
    recibo = f'[tool]\nrequirements = [{{ name = "bandeja", {origen} }}]\n'
    monkeypatch.setattr(voz_config, "_recibo", lambda: recibo)
    store = Store(tmp_path / "t.db")
    sesion = {"scope": "demo", "title": "Conversación A", "owner": "ana", "started": True}
    store.set("sessions", "sa", sesion, None)
    with servidor(
        tmp_path, store, RunnerFalso(store), registro=Registro([]), cfg=config(tmp_path)
    ) as url:
        res = guion("voz_sin_local_navegador.js", url, carpeta_capturas(tmp_path), 90)
    assert res["copiado"].startswith("curl ") and res["copiado"] == voz_config.orden_voz()
    assert "Groq" in res["nube"] and "OpenAI" in res["nube"]
    assert not res["fuera"] and res["errores"] == []
