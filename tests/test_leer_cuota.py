"""Con `leer_cuota = false` no se lanza la lectura de cuota y lo que depende del dato lo dice."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from navegador import RunnerFalso, config

from bandeja import automaticas, uso
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.store import Store


def test_apagada_no_se_lanza_y_no_arranca_nada_sin_avisar(tmp_path: Path) -> None:
    cfg = Config.model_validate({**config(tmp_path).model_dump(by_alias=True), "leer_cuota": False})
    store = Store(tmp_path / "t.db")
    sondeo = uso.Sondeo(store, "claude-que-no-existe", cfg.leer_cuota)

    async def pedir() -> bool:
        return sondeo.lanzar()

    assert asyncio.run(pedir()) is False and not sondeo.activo()
    store.set(
        "tasks", "T-1", {"scope": "demo", "title": "T", "owner": "demo", "status": "frontier"}, None
    )
    automaticas.guardar(
        store,
        proyectos=["demo"],
        a_la_vez=1,
        limite=70,
        repartir=False,
        if_version=0,
        conocidos=cfg.scopes,
    )
    runner = RunnerFalso(store)
    nucleo = Nucleo(store=store, cfg=cfg, runner=runner, registro=Registro())
    nucleo.extra["sondeo_uso"] = sondeo.lanzar
    ahora = datetime.now(UTC)
    asyncio.run(automaticas.pasada(nucleo, ahora))
    assert runner.prompts == []
    visto = automaticas.resumen(nucleo, ahora)
    assert visto["lecturaApagada"] and "leer_cuota" in visto["paradoFrase"]
    uso.Sondeo(store, "claude", True)  # al volver a encenderla deja de decirlo
    assert "leer_cuota" not in automaticas.resumen(nucleo, ahora)["paradoFrase"]


def test_de_serie_encendida() -> None:
    assert Config().leer_cuota is True


def test_con_clave_de_api_lo_dice(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "clave-de-prueba")
    store = Store(tmp_path / "t.db")
    nucleo = Nucleo(
        store=store, cfg=config(tmp_path), runner=RunnerFalso(store), registro=Registro()
    )
    automaticas.guardar(
        store,
        proyectos=["demo"],
        a_la_vez=1,
        limite=70,
        repartir=False,
        if_version=0,
        conocidos=nucleo.cfg.scopes,
    )
    visto = automaticas.resumen(nucleo, datetime.now(UTC))
    assert visto["conClave"] is True
    assert "ANTHROPIC_API_KEY" in visto["paradoFrase"] and "config.toml" in visto["paradoFrase"]
