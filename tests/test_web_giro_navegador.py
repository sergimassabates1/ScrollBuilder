"""Girar el móvil no cambia de aplicación: ni corta el dictado, ni repinta el Feed, ni pierde de
vista el HTML que se está viendo.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from test_plugins_acoplado_navegador import OidoFalso

from bandeja import mazo_ext
from bandeja.extensiones import Registro
from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = requiere_playwright

HTML = (
    "<!doctype html><meta name=viewport content='width=device-width'>"
    "<body style='margin:0'><video style='width:100%;aspect-ratio:16/9;background:#246'></video>"
    + "<p>Una línea del informe.</p>"
    * 40
)


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("giro")
    fuentes = tmp / "fuentes"
    fuentes.mkdir()
    (fuentes / "demo.html").write_text(HTML)
    ficha = Visuales(tmp / "v", [fuentes]).guardar(
        {"ruta": str(fuentes / "demo.html"), "titulo": "Demo"}
    )
    store = Store(tmp / "t.db")
    store.set("config", "barra", {"simple": True, "ofrecer": False}, None)
    store.set("scopes", "demo", {"name": "Guardería Sol", "color": "#2a78d6", "order": 1}, None)
    at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    pregunta = {"question": "¿Vale la demo?", "header": "Demo", "options": [{"label": "Sí"}]}
    pasos = [{"id": "v-1", "visual": ficha}, {"id": "t-1", "pregunta": [pregunta]}]
    store.set("sessions", "s", {"scope": "demo", "title": "Charla", "createdAt": at}, None)
    store.set("runs", "r", {"session": "s", "status": "done", "steps": pasos}, None)
    store.update("sessions", "s", {"preguntaPendiente": {"run": "r", "tool": "t-1", "at": at}}, 1)
    registro = Registro([mazo_ext.extension(config(tmp))])
    with servidor(tmp, store, RunnerFalso(store), registro=registro, transcriptor=OidoFalso()) as u:
        return guion("giro_navegador.js", u, carpeta_capturas(tmp))


def test_el_dictado_del_feed_sigue_al_girar(res: dict[str, Any]) -> None:
    assert res["dictado"] == {"abierta": True, "grabando": True, "pistas": 1}


def test_el_html_ampliado_se_sigue_viendo_al_girar(res: dict[str, Any]) -> None:
    assert res["ampliado"]["mismo"]  # ni se recarga ni se cierra
    assert res["ampliado"]["alto"] >= 250  # de los 390 de la pantalla tumbada


def test_el_feed_no_se_repinta_al_girar(res: dict[str, Any]) -> None:
    assert res["feed"]["mismo"] and res["feed"]["a_la_vista"]


def test_un_video_dentro_del_html_se_ve_entero_tumbado(res: dict[str, Any]) -> None:
    assert res["video"]["alto"] <= res["video"]["hueco"]


def test_en_el_feed_tumbado_la_demo_no_queda_en_una_tira(res: dict[str, Any]) -> None:
    assert res["feed"]["alto"] >= 250


def test_sin_errores(res: dict[str, Any]) -> None:
    assert [e for e in res["errores"] if "serviceWorker" not in e] == []
