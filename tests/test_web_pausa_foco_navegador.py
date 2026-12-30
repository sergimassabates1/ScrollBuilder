"""«En directo» → la fila del proyecto: pausa, reanudar y veto, en un navegador real. Playwright para Node; sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import automaticas
from bandeja.store import Store

pytestmark = requiere_playwright


def test_en_directo_se_pausa_un_proyecto_y_se_pone_y_quita_un_veto(tmp_path: Path) -> None:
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
    assert "en pausa" in res["pausado"] and "Legal" in res["veto"]
    bloqueado = store.get("config", "bloqueos")
    assert bloqueado and bloqueado["data"]["scopes"] == []
    assert [d["data"]["estado"] for d in store.list("directivas")] == ["retirada"]


class NoParaALaPrimera(RunnerFalso):
    """El primer `stop` falla; el siguiente para el run."""

    intentos = 0

    async def stop(self, session_id: str) -> int:
        self.intentos += 1
        if self.intentos == 1:
            raise RuntimeError("no se deja parar")
        doc = self.store.get("runs", "r-viva")
        assert doc is not None
        self.store.update("runs", "r-viva", {"status": "stopped"}, doc["version"])
        return 1


def test_el_tope_propio_se_dice_y_si_algo_no_se_para_se_puede_repetir(tmp_path: Path) -> None:
    """Un % que no es el suyo o un «Todo parado» con algo en marcha dejan a la persona a ciegas."""
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    store.set("scopes", "demo", {"name": "Demo"}, None)
    automaticas.guardar(
        store, proyectos=["demo"], a_la_vez=1, limite=70, if_version=0, conocidos=cfg.scopes
    )
    store.set("config", "concurrencia", {"techo": 0.85}, None)
    semana = {"utilization": 0.9, "resetsAt": "2099-01-01T00:00:00Z", "at": ahora}
    store.set("uso", "claude", {"windows": {"seven_day": semana}, "at": ahora}, None)
    tarea = {"scope": "demo", "title": "Algo largo", "owner": "demo", "status": "running"}
    store.set("tasks", "T-1", {**tarea, "lane": {"session": "s-viva", "beatAt": ahora}}, None)
    store.set("sessions", "s-viva", {"scope": "demo", "task": "T-1", "launcher": True}, None)
    run = {"session": "s-viva", "status": "running", "createdAt": ahora}
    store.set("runs", "r-viva", run, None)
    with servidor(tmp_path, store, NoParaALaPrimera(store), cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "pausa_apagado_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["errores"] == [] and res["desborda"] is False
    assert "85 %" in res["limite"] and "70 %" not in res["limite"]
    assert "queda algo en marcha" in res["fallo"] and "Todo parado" not in res["fallo"]
    assert "T-1" in res["aviso"]
    assert "Todo parado" in res["parado"]


def test_reanudar_una_sola_tarea_con_todo_parado_no_dice_que_algo_fallo(tmp_path: Path) -> None:
    """Un fallo que no hubo hace dudar de si «Parar todo» funciona."""
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    store.set("scopes", "demo", {"name": "Demo"}, None)
    automaticas.guardar(
        store, proyectos=["demo"], a_la_vez=1, limite=70, if_version=0, conocidos=cfg.scopes
    )
    store.set("config", "bloqueos", {"todo": True, "scopes": []}, None)
    store.set("config", "apagado", {"modo": "total"}, None)
    tarea = {"scope": "demo", "title": "Reanudada", "owner": "demo", "status": "running"}
    store.set("tasks", "T-1", {**tarea, "lane": {"session": "s-viva", "beatAt": ahora}}, None)
    store.set("sessions", "s-viva", {"scope": "demo", "task": "T-1", "launcher": True}, None)
    run = {"session": "s-viva", "status": "running", "createdAt": ahora}
    store.set("runs", "r-viva", run, None)
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "pausa_reanudada_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["errores"] == []
    assert "queda algo en marcha" in res["ajustes"]
    assert "no se pudo" not in res["ajustes"].lower()
