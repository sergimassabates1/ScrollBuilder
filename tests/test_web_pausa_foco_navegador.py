"""Ajustes → «Pausa y foco» en un navegador real. Playwright para Node; sin él, se salta."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import automaticas
from bandeja.store import Store

pytestmark = requiere_playwright


def test_en_ajustes_se_pausa_un_proyecto_y_se_pone_y_quita_un_veto(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    store.set("scopes", "demo", {"name": "Demo"}, None)
    automaticas.guardar(
        store, proyectos=["demo"], a_la_vez=1, limite=70, if_version=0, conocidos=cfg.scopes
    )
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "pausa_foco_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["errores"] == [] and res["desborda"] is False
    assert "En pausa" in res["pausado"] and "Legal" in res["veto"]
    bloqueado = store.get("config", "bloqueos")
    assert bloqueado and bloqueado["data"]["scopes"] == []
    assert [d["data"]["estado"] for d in store.list("directivas")] == ["retirada"]
