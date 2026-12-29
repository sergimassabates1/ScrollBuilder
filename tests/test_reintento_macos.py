"""El relanzado del `macos` que se queda sin máquina (`.github/scripts/reintentar_macos.py`)."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest

_RUTA = Path(__file__).parents[1] / ".github/scripts/reintentar_macos.py"
_spec = importlib.util.spec_from_file_location("reintentar_macos", _RUTA)
assert _spec and _spec.loader
reintento = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(reintento)


def _trabajo(name: str = "macos", conclusion: str = "cancelled", pasos: int = 0) -> dict[str, Any]:
    return {"id": 7, "name": name, "conclusion": conclusion, "steps": [{}] * pasos}


class ApiFalsa:
    def __init__(self, intentos: list[str], trabajos: list[dict[str, Any]], ultima: int = 1):
        self.intentos, self.trabajos, self.ultima = intentos, trabajos, ultima
        self.hechos, self.relanzados = 1, 0

    def __call__(self, *args: str) -> Any:
        if args[0] == "-X":
            self.relanzados += 1
            self.hechos += 1
            return None
        ruta = args[0]
        if "/jobs" in ruta:
            return {"jobs": self.trabajos}
        if "/workflows/" in ruta:
            fork = {"id": 50, "event": "pull_request"}
            return {"workflow_runs": [fork, {"id": self.ultima, "event": "push"}]}
        return {
            "id": 1,
            "workflow_id": 2,
            "status": "completed",
            "run_attempt": self.hechos,
            "conclusion": self.intentos[self.hechos - 1],
        }


def _vigilar(api: ApiFalsa) -> str:
    return str(reintento.vigilar(api, "ejemplo/demo", "1", dormir=lambda _: None))


def test_relanza_hasta_que_sale() -> None:
    api = ApiFalsa(["failure", "failure", "success"], [_trabajo()])
    assert _vigilar(api) == "nada que relanzar: success"
    assert api.relanzados == 2


def test_relanza_tambien_si_la_ejecucion_sale_cancelada() -> None:
    api = ApiFalsa(["cancelled", "success"], [_trabajo()])
    assert _vigilar(api) == "nada que relanzar: success"
    assert api.relanzados == 1


def test_se_rinde_a_los_cuatro_intentos() -> None:
    api = ApiFalsa(["failure"] * 4, [_trabajo()])
    assert "se deja en rojo" in _vigilar(api)
    assert api.relanzados == 3


@pytest.mark.parametrize(
    "trabajos",
    [
        [_trabajo(conclusion="failure", pasos=5)],
        [_trabajo(pasos=3)],  # cortado a medias: eso sí lo ha causado algo
        [_trabajo(), _trabajo("check", "failure", 4)],
    ],
)
def test_un_fallo_de_verdad_no_se_toca(trabajos: list[dict[str, Any]]) -> None:
    api = ApiFalsa(["failure"], trabajos)
    assert "rojo de verdad" in _vigilar(api)
    assert api.relanzados == 0


def test_no_le_quita_el_turno_a_un_commit_nuevo() -> None:
    api = ApiFalsa(["failure"], [_trabajo()], ultima=99)
    assert "más nueva" in _vigilar(api)
    assert api.relanzados == 0
