"""El Feed enseña arriba lo más nuevo, y lo que llega espera en una píldora sin mover nada.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from bandeja.extensiones import Extension, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_lo_mas_nuevo_arriba_sin_mover_lo_que_se_lee(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    base = datetime.now(UTC) - timedelta(hours=8)

    def preguntar(k: int) -> None:
        """Cuanto mayor `k`, más nueva."""
        at = (base + timedelta(hours=k)).strftime("%Y-%m-%dT%H:%M:%SZ")
        opciones = [{"label": "Publicar ya"}, {"label": "Esperar al lunes"}, {"label": "No"}]
        texto = f"Pregunta {k}: ¿publicamos la página de precios esta semana?"
        pregunta = [{"question": texto, "header": "Decisión", "options": opciones}]
        store.set("sessions", f"s{k}", {"scope": "demo", "title": f"C{k}", "createdAt": at}, None)
        paso = {"id": f"t{k}", "pregunta": pregunta}
        store.set("runs", f"r{k}", {"session": f"s{k}", "status": "done", "steps": [paso]}, None)
        pendiente = {"run": f"r{k}", "tool": f"t{k}", "at": at}
        store.update("sessions", f"s{k}", {"preguntaPendiente": pendiente}, 1)

    async def nueva(r: Request) -> PlainTextResponse:
        preguntar(int(r.path_params["k"]))
        return PlainTextResponse("ok")

    for k in (3, 1, 4, 2):
        preguntar(k)
    cfg = config(tmp_path)
    prueba = Extension(nombre="prueba", rutas=lambda _n: [Route("/api/prueba/nueva/{k}", nueva)])
    registro = Registro([extension(cfg), prueba])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("feed_orden_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    assert res["alAbrir"] == ["c:t4", "c:t3", "c:t2", "c:t1"]
    assert res["espera"] == res["alAbrir"] and abs(res["quieta"]) <= 1
    assert abs(res["leyendo"]) <= 1
    assert res["una"].strip() == "Mostrar 1 publicación"
    assert res["dos"].strip() == "Mostrar 2 publicaciones" and res["logos"] == 1
    assert res["arriba"] == 0 and res["seVe"] and res["oculta"]
    assert res["final"][:2] == ["c:t6", "c:t5"]
