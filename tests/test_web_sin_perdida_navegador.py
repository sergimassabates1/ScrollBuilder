"""El PC no contesta (reinicio, sin Internet) y ni los mensajes ni los dictados se pierden, en un
navegador real: IndexedDB de verdad, micro de mentira de Chromium y peticiones cortadas con Playwright.

Un solo guion corre todo una vez (tarda ~1 min por las esperas reales de reintento); cada test mira una parte.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import threading
from collections.abc import Iterator
from typing import Any

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja.store import Store

pytestmark = requiere_playwright


class OidoFalso:
    """Un oído que siempre entiende «hola equipo»; recuerda cuánto audio le llegó."""

    en_vivo = True

    def __init__(self) -> None:
        self.parciales: list[tuple[int, bool]] = []
        self.transcripciones: list[int] = []
        self._c = threading.Lock()

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        pass

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        with self._c:
            self.transcripciones.append(len(audio))
        return {"texto": "hola equipo", "idioma": "es", "segundos": 1.2, "modelo": "falso"}

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        with self._c:
            self.parciales.append((len(audio), final))
        palabras = [
            {"ini": 0.0, "fin": 0.5, "texto": "hola"},
            {"ini": 0.6, "fin": 1.0, "texto": "equipo"},
        ]
        return {"palabras": palabras, "pausas": [], "segundos": 1.0, "idioma": "es"}


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("sin-perdida")
    store = Store(tmp_path / "t.db")
    store.set(
        "sessions",
        "sa",
        {"scope": "demo", "title": "Conversación A", "task": None, "owner": "ana", "started": True},
        None,
    )
    runner = RunnerFalso(store)
    oido = OidoFalso()
    with servidor(tmp_path, store, runner, transcriptor=oido) as url:
        res = guion("sin_perdida_navegador.js", url, carpeta_capturas(tmp_path), timeout=240)
    yield {**res, "prompts": runner.prompts, "oido": oido}


def test_un_mensaje_durante_el_reinicio_sale_una_vez_y_el_aviso_se_quita_solo(
    corrida: dict[str, Any],
) -> None:
    """Si el envío durante los ~6 s de un despliegue se perdiera, el texto dictado desaparecería."""
    assert corrida["abortadosA"] == 2
    assert "mensaje durante el reinicio" in corrida["turnosA"]
    assert corrida["cuadroA"] == ""  # enviado: el cuadro se vació
    assert corrida["avisoReinicio"] == (
        "Scroll Builder se está reiniciando, normalmente para actualizarse. Tu PC sigue encendido."
    )
    assert corrida["avisoTrasVolver"] == ""  # al volver la conexión, el aviso se quita solo
    assert corrida["guardadosA"] == {
        "items": 0,
        "trozos": 0,
    }  # confirmado: ya no hace falta guardarlo
    assert corrida["prompts"].count("mensaje durante el reinicio") == 1


def test_un_mensaje_sin_confirmar_sobrevive_a_cerrar_la_pagina_y_se_reenvia(
    corrida: dict[str, Any],
) -> None:
    """Si cerrar la página con el PC caído borrara el mensaje, lo escrito se perdería sin aviso."""
    assert corrida["guardadosB"]["items"] == 1  # guardado en el móvil antes de que el PC conteste
    assert "mensaje que se queda en el móvil" in corrida["filaB"]
    assert "sin enviar" in corrida["filaB"]
    assert corrida["guardadosTrasReenviar"]["items"] == 0
    assert corrida["prompts"].count("mensaje que se queda en el móvil") == 1


def test_un_parcial_fallido_no_apaga_el_texto_en_vivo(corrida: dict[str, Any]) -> None:
    """Antes, un solo /api/voz/parcial fallido dejaba el dictado sin texto en vivo y, si coincidía con el
    final, se perdía lo dictado."""
    assert corrida["parcialesAbortadosC"] == 1
    assert "hola" in corrida["vivoC"]  # el texto en vivo volvió solo, antes de parar la grabación
    assert "hola equipo" in corrida["textoC"]
    assert corrida["estadoC"] == "reposo"
    assert corrida["guardadosC"] == {"items": 0, "trozos": 0}  # confirmado por el PC
    # el trozo se reenvió: el oído recibió audio de verdad tras los fallos
    assert any(final for _, final in corrida["oido"].parciales)


def test_con_el_pc_caido_al_parar_el_micro_queda_libre_y_el_audio_guardado(
    corrida: dict[str, Any],
) -> None:
    """Sin esto, «Terminando…» dejaría el micro y el botón de enviar colgados mientras el PC no contesta."""
    assert corrida["estadoD"] == "reposo"
    assert "guardado" in corrida["filaD"] and "al volver la conexión" in corrida["filaD"]
    assert corrida["guardadosD"]["items"] == 1 and corrida["guardadosD"]["trozos"] > 0
    assert "hola equipo" not in corrida["cuadroD"]  # aún no hay texto: el PC no contestaba
    # vuelve el PC: el texto llega solo, la tira se quita y el audio se olvida
    assert "hola equipo" in corrida["textoD"]
    assert corrida["filasTrasD"] == 0
    assert corrida["guardadosTrasD"] == {"items": 0, "trozos": 0}


def test_un_dictado_sin_transcribir_se_ofrece_al_reabrir_la_pagina(corrida: dict[str, Any]) -> None:
    """Si recargar con el PC caído borrara el audio, minutos de dictado se perderían."""
    assert corrida["guardadosE"]["items"] == 1 and corrida["guardadosE"]["trozos"] > 0
    assert "sin transcribir" in corrida["filaE"]
    assert "hola equipo" in corrida["filaETrasTranscribir"]
    assert corrida["guardadosTrasE"] == {"items": 0, "trozos": 0}
    assert corrida["pisaSinTeclado"] is False  # la tira no tapa la primera línea


def test_reenviar_un_dictado_fallido_escribe_el_texto_antes_de_borrar_el_audio(
    corrida: dict[str, Any],
) -> None:
    """Si «Reenviar» confirmaba el audio sin dejar el texto en ningún sitio, la cola borraba el audio y el
    dictado entero se perdía."""
    assert "no se pudo transcribir (fallo del oído)." in corrida["filaF"]
    assert corrida["guardadosF"]["items"] == 1 and corrida["guardadosF"]["trozos"] > 0
    assert "hola equipo" in corrida["filaFTrasReenviar"]  # el texto está a la vista...
    assert corrida["guardadosTrasF"] == {
        "items": 0,
        "trozos": 0,
    }  # ...y solo entonces se borra el audio


def test_sin_errores_de_javascript(corrida: dict[str, Any]) -> None:
    assert corrida["errores"] == []
