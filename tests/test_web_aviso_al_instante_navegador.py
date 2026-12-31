"""Al tocar un aviso, el Feed sale al momento con lo último que había, «Actualizando…» va en su barra sin tapar nada
y los avisos del Feed se van. Playwright para Node; sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from bandeja.extensiones import Extension, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_tocar_un_aviso(tmp_path: Path, ancho: int) -> None:
    store = Store(tmp_path / "t.db")

    def hora(minutos: int) -> str:
        return (datetime.now(UTC) - timedelta(minutes=minutos)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def resultado(tid: str, titulo: str) -> None:
        tarea = {"scope": "demo", "status": "done", "title": titulo, "pedida": hora(5)}
        store.set("tasks", tid, {**tarea, "deliverable": {"at": hora(5), "done": ["Listo"]}}, None)

    store.set("config", "feed_resultados", {"desde": hora(1440)}, None)
    for i in range(3):
        resultado(f"PRJ-{i}", f"Informe {i}")
    nuevas: list[str] = []

    async def nueva(_r: object) -> PlainTextResponse:
        nuevas.append("x")
        resultado(f"PRJ-9{len(nuevas)}", f"Nueva {len(nuevas)}")
        return PlainTextResponse("ok")

    cfg = config(tmp_path)
    prueba = Extension(nombre="prueba", rutas=lambda _n: [Route("/api/prueba/nueva", nueva)])
    registro = Registro([extension(cfg), prueba])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "aviso_al_instante_navegador.js", url, carpeta_capturas(tmp_path), extra=[str(ancho)]
        )

    assert res["errores"] == [] and res["sinCsrf"] == []
    assert res["trasCorte"] is True and res["adjunto"] is True
    assert res["trasEntrar"] is None
    assert (res["sinLlegar"], res["alLlegar"]) == ("(1) Scroll Builder", "Scroll Builder")
    # Con la app cerrada: el Feed sale antes de que el PC conteste a nada.
    assert res["feedMs"] < res["red"] < res["nuevaMs"]
    senal = {"texto": "Actualizando…", "cuantas": 1, "enLaBarra": True, "caja": False}
    senal |= {"bajoLaBarra": False, "cabe": True}
    assert res["senal"] == senal
    assert res["trasCargar"] is None
    assert not res["titulo"].startswith("(")
    assert res["avisosAntes"] == ["bandeja-mazo", "otra", "sb-feed"]
    assert res["avisosDespues"] == []  # con la app delante, ningún aviso hace falta
    assert res["abiertaMs"] < res["red"]
    assert res["abiertaSenal"] == senal
    assert res["abiertaAvisos"] == ["otra"]
    assert res["caducada"] == {"raiz": False, "yo": None, "titulo": "Scroll Builder"}
