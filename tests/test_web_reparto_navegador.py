"""El reparto entre proyectos en un navegador real: «En directo» (Más ajustes) y su carta del Feed, a 390 px.
Playwright para Node; sin él, se salta."""

import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import automaticas, concurrencia, cuotas, recursos
from bandeja.circulo_ext import extension as circulo
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright

PROYECTOS = {"web": "Tienda online", "blog": "Blog de recetas", "app": "App del gimnasio"}


CON_GPU = recursos.Lectura(50, 8, 0.5, 16, mem_total_gb=64, gpu_usada_gb=2, gpu_total_gb=24)


def _montar(tmp_path: Path, idioma: str) -> tuple[Store, Config]:
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "idioma": idioma,
            "proyectos": {p: {"repo": str(tmp_path), "name": n} for p, n in PROYECTOS.items()},
        }
    )
    automaticas.guardar(
        store,
        proyectos=list(PROYECTOS),
        a_la_vez=2,
        limite=70,
        if_version=0,
        conocidos=cfg.scopes,
    )
    return store, cfg


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_en_directo_se_elige_el_reparto(tmp_path: Path, idioma: str) -> None:
    store, cfg = _montar(tmp_path, idioma)
    registro = Registro(
        [extension(cfg), circulo(cfg)]
    )  # «En directo» (y «Más ajustes») es de circulo
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "reparto_navegador.js", url, carpeta_capturas(tmp_path), timeout=120, extra=[idioma]
        )
    assert res["errores"] == [] and res["desborda"] is False and res["sinSumar"] is True
    assert res["cartaTrasGuardar"] == 0
    assert cuotas.vigente(store) == {"web": 0.7, "blog": 0.2, "app": 0.1}
    assert cuotas.leer(store)[0]["cartaSemanal"] is True


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_la_carta_semanal_se_cambia_desde_el_feed(tmp_path: Path, idioma: str) -> None:
    store, cfg = _montar(tmp_path, idioma)
    automaticas.guardar_reparto(store, cfg, {"cartaSemanal": True}, datetime.now(UTC))
    registro = Registro(
        [extension(cfg), circulo(cfg)]
    )  # «En directo» (y «Más ajustes») es de circulo
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "reparto_carta_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=150,
            extra=[idioma],
        )
    assert res == {"errores": [], "desborda": False, "estado": 200, "foco": "like"}
    assert cuotas.vigente(store) == {"web": 0.5, "blog": 0.3, "app": 0.2}
    assert [d["data"]["voto"] for d in store.list("valoraciones")] == ["like"]


def test_en_directo_un_repintado_no_quita_lo_que_se_escribe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(recursos, "leer", lambda: CON_GPU)
    store, cfg = _montar(tmp_path, "es")
    registro = Registro(
        [extension(cfg), circulo(cfg)]
    )  # «En directo» (y «Más ajustes») es de circulo
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "ajustes_repintado_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["errores"] == [] and res["sinGuardar"] is False
    assert res["cuota"] == [True, "7"] and res["tope"] == [True, "5"]
    # El interruptor de otra pestaña no se pinta mientras se escribe; sale al salir del campo
    assert res["repartirMientras"] == res["repartirAntes"] != res["repartirTras"]
    assert res["trasIntro"] != "INPUT"
    assert res["siguiente"][0] is True and res["siguiente"][1].endswith("5")
    assert cuotas.vigente(store) == {"web": 0.7, "blog": 0.2, "app": 0.1}
    assert concurrencia.propios(store).gpu_max_gb == 6


def test_no_se_pierde_ningun_cambio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recursos, "leer", lambda: CON_GPU)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # «Por proyecto» editable
    store, cfg = _montar(tmp_path, "es")
    registro = Registro(
        [extension(cfg), circulo(cfg)]
    )  # «En directo» (y «Más ajustes») es de circulo
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "ajustes_guardar_navegador.js", url, carpeta_capturas(tmp_path), timeout=180
        )
    assert res["errores"] == []
    assert {k: v for k, v in res["casos"].items() if v is not True} == {} and len(
        res["casos"]
    ) == 24
    assert res["repetidos"] == 0
    assert res["aviso"] == "Sin conexión con el PC: no se ha guardado lo de Tienda online"


def test_un_tope_por_tarea_de_menos_de_un_millon_no_quita_el_freno(tmp_path: Path) -> None:
    """Redondeado a 0 es «sin tope»: quien pide un freno más estricto se quedaba sin ninguno."""
    store, cfg = _montar(tmp_path, "es")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "tope_tarea_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["errores"] == [] and res["campo"] == "1" and res["alto"] >= 44
    assert automaticas.leer(store).tope_tarea == 1
