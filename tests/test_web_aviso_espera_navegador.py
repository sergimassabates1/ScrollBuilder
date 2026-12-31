"""Un «Enviar cuando se renueve» en espera no pide nada: ni el título, ni el icono, ni la barra lo cuentan, tampoco al
recargar fuera del Feed. Playwright para Node; sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_lo_que_espera_su_hora_no_se_cuenta(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")

    def hora(minutos: int) -> str:
        return (datetime.now(UTC) + timedelta(minutes=minutos)).strftime("%Y-%m-%dT%H:%M:%SZ")

    run = {"session": "s1", "status": "error", "prompt": "Haz el informe", "createdAt": hora(-9)}
    store.set("runs", "r1", run, None)
    espera = {"run": "r1", "hasta": hora(180), "desde": hora(-5)}
    sesion = {"scope": "demo", "title": "Informe", "createdAt": hora(-9), "updatedAt": hora(-9)}
    store.set("sessions", "s1", {**sesion, "alRenovar": espera}, None)

    cfg = config(tmp_path)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("aviso_espera_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    for momento in ("enFeed", "enChat", "recargado"):
        foto = res[momento]
        # La carta está (si no, la prueba no probaría nada) y no suma.
        assert [c[1] for c in foto["visto"][1]] == [True], momento
        assert not foto["titulo"].startswith("("), momento
        assert not foto["icono"], momento
        assert foto["barra"] == "", momento
