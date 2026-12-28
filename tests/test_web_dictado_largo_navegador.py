"""Un dictado no se corta por largo, solo si se deja de hablar; suena al empezar y al acabar, y el
modelo sigue a la vista mientras se graba. En un navegador real, con un oído de mentira.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import voz
from bandeja.store import Store

pytestmark = requiere_playwright


SESION = {
    "scope": "demo",
    "title": "Conversación A",
    "task": None,
    "owner": "ana",
    "started": True,
    "model": "opus",
}


class OidoNumerado:
    """Una palabra por cada medio segundo de audio, con su número: se ve si falta o se repite."""

    en_vivo = True
    refina = ()

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        pass

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        """De una vez, lo que falta desde `desde`: es lo que pide la web si el en vivo no sigue."""
        r = self.parcial(audio, desde, None)
        return {"texto": " ".join(p["texto"] for p in r["palabras"]), "idioma": "es"}

    def parcial(
        self, audio: Any, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        dur = len(voz.decodificar(audio)) / voz.MUESTREO
        n = int(dur * 2)
        palabras = [{"ini": k / 2 + 0.1, "fin": k / 2 + 0.3, "texto": f"n{k}"} for k in range(n)]
        return {
            "palabras": [p for p in palabras if p["ini"] >= desde],
            "pausas": [],
            "segundos": dur,
            "idioma": "es",
            "idioma_fijo": True,
        }


class Oido:
    """Primer dictado: habla sin parar. Los siguientes: dos palabras y silencio, con el audio
    contado cuarenta veces más rápido (30 s de silencio pasan en menos de uno)."""

    en_vivo = True
    refina = ()

    def __init__(self) -> None:
        self.calla = False

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        pass

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        return {"texto": "hola equipo", "idioma": "es", "segundos": 1.0, "modelo": "falso"}

    def parcial(
        self, audio: Any, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        real = len(audio) / 16_000
        dur = 2.0 + real * 40 if self.calla else real
        palabras = [
            {"ini": 0.0, "fin": 0.4, "texto": "hola"},
            {"ini": 0.5, "fin": 1.0, "texto": "equipo"},
        ]
        return {
            "palabras": [p for p in palabras if p["ini"] >= desde],
            "pausas": [{"ini": max(desde, 1.0), "fin": dur}] if self.calla else [],
            "segundos": dur,
            "idioma": "es",
            "idioma_fijo": True,
        }


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("dictado-largo")
    store = Store(tmp_path / "t.db")
    store.set(
        "sessions",
        "sa",
        SESION,
        None,
    )
    oido = Oido()
    with servidor(tmp_path, store, RunnerFalso(store), transcriptor=oido) as url:
        carpeta = carpeta_capturas(tmp_path)
        habla = guion("dictado_largo_navegador.js", url, carpeta, timeout=120, extra=["habla"])
        oido.calla = True
        calla = guion("dictado_largo_navegador.js", url, carpeta, timeout=120, extra=["calla"])
    yield {"habla": habla, "calla": calla}


def test_a_los_cuatro_minutos_sigue_grabando(corrida: dict[str, Any]) -> None:
    assert corrida["habla"]["estadoTrasMinutos"] == "grabando"
    assert corrida["habla"]["reloj"].startswith("20:")


def test_suena_al_empezar_y_al_acabar(corrida: dict[str, Any]) -> None:
    assert corrida["habla"]["notasGrabando"] == ["empieza"]
    assert corrida["habla"]["notas"] == ["empieza", "acaba"]


def test_el_modelo_se_ve_y_se_cambia_sin_cortar_el_dictado(corrida: dict[str, Any]) -> None:
    for ancho in ("1280", "390", "360"):
        m = corrida["habla"]["anchos"][ancho]
        assert m["modelo"] >= 60 and m["dentro"] and not m["solapan"], (ancho, m)
        assert m["fila"] < 12, (ancho, m)  # todos los botones en la misma fila
    assert corrida["habla"]["tocado"] != corrida["habla"]["modeloAntes"]
    assert corrida["habla"]["modeloDespues"].startswith(corrida["habla"]["tocado"])
    assert corrida["habla"]["estadoTrasModelo"] == "grabando"


def test_si_deja_de_hablar_para_solo_suena_y_lo_dice(corrida: dict[str, Any]) -> None:
    assert corrida["calla"]["estadoSolo"] == "reposo"
    assert corrida["calla"]["notas"] == ["empieza", "acaba"]
    assert "sin oírte" in corrida["calla"]["aviso"]
    assert corrida["calla"]["texto"].strip() == "hola equipo"


@pytest.mark.parametrize("modo", ["cae", "cae-sin-vivo"])
def test_si_cae_la_conexion_sigue_grabando_y_no_falta_ni_se_repite_nada(
    tmp_path: Path, modo: str
) -> None:
    """Si tras un corte se pierde o se repite lo dictado, tanto si el texto en vivo vuelve como
    si no y al parar se transcribe de una vez."""
    store = Store(tmp_path / "t.db")
    store.set("sessions", "sa", SESION, None)
    with servidor(tmp_path, store, RunnerFalso(store), transcriptor=OidoNumerado()) as url:
        r = guion(
            "dictado_largo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[modo],
        )
    assert r["estadoCaido"] == "grabando"
    palabras = r["texto"].split()
    assert len(palabras) >= 20, r  # lo de antes, lo de durante el corte y lo de después
    assert palabras == [f"n{k}" for k in range(len(palabras))], r
    assert r["errores"] == []
    if modo == "cae-sin-vivo":
        assert "200 transcribir" in r["voz"], r


def test_sin_errores_de_javascript(corrida: dict[str, Any]) -> None:
    assert corrida["habla"]["errores"] == corrida["calla"]["errores"] == []
