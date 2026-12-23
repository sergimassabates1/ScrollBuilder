"""La pasada final del dictado en catalán, en un navegador real: al parar, el texto de large-v3
sustituye al del oído de la GPU, salvo que el usuario haya tocado lo dictado mientras tanto.

Un solo guion corre todo una vez; cada test mira una parte. Playwright para Node (`PLAYWRIGHT_NODE`); sin
él, se salta."""

import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


class FinalFalso:
    """La pasada final de large-v3: el texto bueno, tras una espera."""

    def __init__(self, espera_s: float) -> None:
        self.espera_s = espera_s
        self.pedidos: list[str] = []

    def esperar(self, id_: str, plazo_s: float) -> dict[str, Any]:
        self.pedidos.append(id_)
        time.sleep(self.espera_s)
        return {"texto": "Bon dia, equip meu.", "trozos": 2}


class OidoCatalan:
    """Un oído que entiende «bon dia equip» (con un fallo) en catalán. Como en un dictado corto, no
    llega a dar por fijado el idioma: el texto final tiene que sustituirlo igual."""

    en_vivo = True
    refina = ("ca",)

    def __init__(self) -> None:
        self.final = FinalFalso(1.5)
        self.vistas: list[bool] = []
        self._c = threading.Lock()

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        pass

    def pasada_vista(
        self, id_: str, audio: Any, idioma: str | None, final: bool, res: Any = None
    ) -> None:
        with self._c:
            self.vistas.append(final)

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        return {"texto": "bon dia equip", "idioma": "ca", "segundos": 1.2, "modelo": "falso"}

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        palabras = [
            {"ini": 0.0, "fin": 0.4, "texto": "bon"},
            {"ini": 0.5, "fin": 0.8, "texto": "dia"},
            {"ini": 0.9, "fin": 1.3, "texto": "equip"},
        ]
        return {
            "palabras": palabras,
            "pausas": [],
            "segundos": 1.4,
            "idioma": "ca",
            "idioma_fijo": False,
        }


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("dictado-final")
    store = Store(tmp_path / "t.db")
    store.set(
        "sessions",
        "sa",
        {"scope": "demo", "title": "Conversación A", "task": None, "owner": "ana", "started": True},
        None,
    )
    oido = OidoCatalan()
    with servidor(tmp_path, store, RunnerFalso(store), transcriptor=oido) as url:
        res = guion("dictado_final_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)
    yield {**res, "oido": oido}


def test_el_texto_en_vivo_sale_primero_y_al_parar_lo_sustituye_el_de_large_v3(
    corrida: dict[str, Any],
) -> None:
    assert "bon dia equip" in corrida["vivoA"]  # lo que da el oído, enseguida
    assert corrida["textoA"].strip() == "Bon dia, equip meu."  # y al parar, el de large-v3
    assert corrida["estadoA"] == "reposo"
    assert corrida["oido"].final.pedidos  # el núcleo recibió la petición


def test_con_texto_antes_solo_cambia_lo_dictado(corrida: dict[str, Any]) -> None:
    assert corrida["vivoB"].startswith("Nota: ") and "bon dia equip" in corrida["vivoB"]
    assert corrida["textoB"] == "Nota: Bon dia, equip meu."


def test_si_el_usuario_escribe_mientras_se_afina_se_queda_lo_suyo(corrida: dict[str, Any]) -> None:
    """Sustituirlo borraría lo que acaba de escribir: se queda el texto en vivo con lo suyo."""
    assert "gracies" in corrida["textoC"]
    assert "bon dia equip" in corrida["textoC"]
    assert "Bon dia, equip meu." not in corrida["textoC"]
    assert corrida["estadoC"] == "reposo"


def test_sin_errores_de_javascript(corrida: dict[str, Any]) -> None:
    assert corrida["errores"] == []
