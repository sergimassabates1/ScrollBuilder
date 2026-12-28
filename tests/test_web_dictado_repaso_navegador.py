"""Mientras se dicta, lo que el equipo ya ha repasado sustituye a lo escrito, sin tocar lo de
alrededor ni lo que la persona corrigió. En un navegador real, con un oído de mentira.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from collections.abc import Iterator
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import voz
from bandeja.store import Store

pytestmark = requiere_playwright


class OidoConRepaso:
    """«ola equipo» y una pausa, y luego «seguimos»; pasados 4 s de audio, manda el repaso."""

    en_vivo = True
    refina = ()

    def __init__(self) -> None:
        self.mandado: set[str] = set()

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        pass

    def pasada_vista(
        self, id_: str, audio: Any, idioma: str | None, final: bool, res: Any = None
    ) -> None:
        if res is not None and not final and res["segundos"] > 4 and id_ not in self.mandado:
            self.mandado.add(id_)
            res["repaso"] = [{"ini": 0.0, "fin": 1.5, "texto": "Hola, equipo."}]

    def parcial(
        self, audio: Any, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        dur = len(voz.decodificar(audio)) / voz.MUESTREO
        palabras = [
            {"ini": 0.0, "fin": 0.3, "texto": "ola"},
            {"ini": 0.4, "fin": 0.8, "texto": "equipo"},
            {"ini": 2.3, "fin": 2.6, "texto": "seguimos"},
        ]
        return {
            "palabras": [w for w in palabras if w["ini"] >= desde and w["fin"] <= dur],
            "pausas": [{"ini": 0.9, "fin": min(2.2, dur)}] if dur > 1 and desde < 1 else [],
            "segundos": dur,
            "idioma": "es",
            "idioma_fijo": True,
        }


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("dictado-repaso")
    store = Store(tmp_path / "t.db")
    store.set(
        "sessions",
        "sa",
        {"scope": "demo", "title": "Conversación A", "task": None, "owner": "ana", "started": True},
        None,
    )
    with servidor(tmp_path, store, RunnerFalso(store), transcriptor=OidoConRepaso()) as url:
        yield guion("dictado_repaso_navegador.js", url, carpeta_capturas(tmp_path), timeout=90)


def test_lo_repasado_se_ve_sin_parar_y_lo_demas_sigue_igual(corrida: dict[str, Any]) -> None:
    """Si no, los fallos se quedan a la vista hasta parar, o se pierde lo de alrededor."""
    assert corrida["antes"].startswith("Nota: ola equipo")
    assert corrida["repasado"] == "Nota: Hola, equipo. seguimos"
    assert corrida["grabando"] == "grabando"
    assert corrida["alParar"] == "Nota: Hola, equipo. seguimos"
    assert corrida["errores"] == []


def test_lo_que_corrige_la_persona_no_se_pisa(corrida: dict[str, Any]) -> None:
    """Si el repaso escribiera encima, se perdería su corrección."""
    assert corrida["tocado"].startswith("Adiós equipo") and "Hola" not in corrida["tocado"]


def test_una_palabra_seleccionada_para_corregirla_sigue_seleccionada(
    corrida: dict[str, Any],
) -> None:
    """Si el repaso moviera la selección, lo que se teclea caería en mitad de otras palabras."""
    assert corrida["detras"] == "seguimos"
    assert corrida["detrasTexto"].startswith("Hola, equipo. equipazo")
    assert corrida["dentro"] == "equipo"
    assert corrida["dentroTexto"].startswith("ola equipazo seguimos")
