"""El Feed del ordenador: el micrófono encima de «Tus proyectos» y los proyectos con tokens asignados arriba."""

from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from test_plugins_acoplado_navegador import OidoFalso
from test_web_proyectos_navegador import NOMBRES, _datos

from bandeja import circulo_ext, mazo_ext, objetivos_ext
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("simple", [True, False], ids=["sencilla", "la de siempre"])
def test_microfono_y_activos_arriba_en_el_ordenador(tmp_path: Path, simple: bool) -> None:
    """Si falla, no se puede pedir hablando desde el ordenador, el botón tapa el Feed, el micro se
    queda abierto al cambiar de vista o un proyecto sin tokens sale por encima de uno que los tiene."""
    store = Store(tmp_path / "t.db")
    _datos(store)
    store.set("config", "barra", {"simple": simple, "ofrecer": False}, None)
    pct = {"p3": {"pct": 60, "punto": 1.0}, "p6": {"pct": 40, "punto": 1.0}}
    store.set("circulo", "limites", {"millones": {"p3": 60.0, "p6": 40.0}, "pct": pct}, None)
    base = config(tmp_path).model_dump(exclude_unset=True)
    base.pop("scopes", None)
    base["proyectos"] = {f"p{i}": {"repo": str(tmp_path), "name": n} for i, n in enumerate(NOMBRES)}
    cfg = Config.model_validate(base)
    registro = Registro([m.extension(cfg) for m in (mazo_ext, objetivos_ext, circulo_ext)])
    runner = RunnerFalso(store)
    runner.prompts.append("")  # `_datos` ya usa la conversación s1
    with servidor(
        tmp_path, store, runner, registro=registro, cfg=cfg, transcriptor=OidoFalso()
    ) as url:
        res = guion("micro_ordenador_navegador.js", url, carpeta_capturas(tmp_path), extra=[])

    assert res["errores"] == []
    assert res["lado"] == ["Taller", "Brisa", "# Sin tokens asignados", "Olivar"]
    assert res["lista"][:4] == ["Taller", "Brisa", "# Sin tokens asignados", "Olivar"]
    assert len(res["lista"]) == 9
    assert res["botones"] == {"feed": 1, "proyectos": 0}
    assert res["tapa"] == {"1280": False, "800": False}
    assert res["hoja"] == {"dentro": True, "graba": True, "tapa": False, "encima": True}
    assert res["fuera"] == {"hoja": True, "vivas": 1}
    assert res["alSalir"] == {"hoja": False, "vivas": 0}
    assert res["aviso"] is True
    assert res["dictado"] and res["cerrada"]
    assert res["pedido"].split("\n") == ["Pídeme el informe", "Olivar"]
    assert any("Pídeme el informe" in p for p in runner.prompts)
