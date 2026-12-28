"""El aviso «Tu encargo no llegó a empezar» en un navegador real: uno solo, con el nombre, un
toque lanza un único agente y el aviso no vuelve. Playwright para Node; sin él, se salta."""

from collections.abc import Iterator
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("encargo-sin-empezar")
    store = Store(tmp_path / "t.db")
    store.set(
        "tasks",
        "VOZ-1",
        {
            "scope": "demo",
            "title": "Preparar el resumen de la semana",
            "status": "frontier",
            "labels": ["Voz"],
            "timeline": [{"status": "frontier", "by": "reinicio"}],
            "lastAction": {"by": "reinicio"},
        },
        None,
    )
    runner = RunnerFalso(store)
    with servidor(tmp_path, store, runner) as url:
        salida = guion("encargo_sin_empezar_navegador.js", url, carpeta_capturas(tmp_path), 120)
        yield {**salida, "lanzados": len(runner.prompts)}


def test_un_solo_aviso_con_el_nombre_en_escritorio_y_movil(corrida: dict[str, Any]) -> None:
    for ancho in ("escritorio", "movil"):
        assert corrida[ancho]["avisos"] == 1
        assert "Tu encargo no llegó a empezar" in corrida[ancho]["texto"]
        assert "Preparar el resumen de la semana" in corrida[ancho]["texto"]
        assert corrida[ancho]["dentro"] is True


def test_en_el_movil_los_botones_miden_44_px(corrida: dict[str, Any]) -> None:
    assert len(corrida["toques"]) == 2
    assert all(ancho >= 44 and alto >= 44 for ancho, alto in corrida["toques"])


def test_con_el_aviso_de_version_a_la_vez_no_se_pisan(corrida: dict[str, Any]) -> None:
    for caso in ("apilado390", "apilado375", "apiladoEscritorio"):
        assert corrida[caso]["hueco"] >= 4, caso
        assert corrida[caso]["dentro"] is True, caso


def test_lanzarlo_arranca_un_agente_y_el_aviso_no_vuelve(corrida: dict[str, Any]) -> None:
    assert corrida["trasLanzar"] == 0 and corrida["trasRecargar"] == 0
    assert corrida["atrasadaTraia"] == 1 and corrida["trasAtrasada"] == 0
    assert corrida["lanzados"] == 1
    assert corrida["errores"] == []
