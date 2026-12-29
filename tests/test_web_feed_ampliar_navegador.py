"""Todo lo que se enseña en el Feed (HTML, PDF, vídeo e imagen) lleva su icono y se abre a pantalla completa,
en el móvil y en el ordenador. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from typing import Any

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    png,
    requiere_playwright,
    servidor,
)

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = requiere_playwright
CLASES = ["html", "pdf", "video", "imagen", "mini", "accion"]
HTML = (
    "<!doctype html><meta name=viewport content='width=device-width'>"
    "<style>body{display:flex}</style><main><h1>Informe</h1>"
    + "<p>Una línea del informe que hay que leer entera.</p>" * 60
    + "</main>"
)


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("feed_ampliar")
    fuentes = tmp / "fuentes"
    fuentes.mkdir()
    (fuentes / "html.html").write_text(HTML)
    (fuentes / "pdf.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    (fuentes / "video.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (fuentes / "accion.html").write_text(HTML)
    png(fuentes / "imagen.png", 1)
    png(fuentes / "mini.png", 2)
    almacen = Visuales(tmp / "v", [fuentes])
    store = Store(tmp / "t.db")
    at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    for f in sorted(fuentes.iterdir()):
        sid = f.stem
        ficha = almacen.guardar({"ruta": str(f), "titulo": f"Muestra {sid}"})
        pregunta: dict[str, Any] = {"question": f"Mira {sid}", "header": "Aviso"}
        if sid == "mini":  # la imagen que solo acompaña a una decisión
            pregunta["options"] = [{"label": "Sí (Recomendada)"}, {"label": "No"}]
        elif sid == "accion":  # «Acción en tu PC»: su adjunto sale con «Ver más»
            pregunta |= {
                "bloqueoPc": True,
                "pasos": [{"texto": "Abre el informe", "comando": ""}],
                "options": [{"label": "Hecho"}, {"label": "Ahora no"}],
            }
        else:
            pregunta["informativo"] = True
        pasos = [{"id": f"v-{sid}", "visual": ficha}, {"id": f"t-{sid}", "pregunta": [pregunta]}]
        store.set("sessions", sid, {"scope": "demo", "title": "Charla", "createdAt": at}, None)
        store.set("runs", f"r-{sid}", {"session": sid, "status": "done", "steps": pasos}, None)
        pendiente = {"run": f"r-{sid}", "tool": f"t-{sid}", "at": at}
        store.update("sessions", sid, {"preguntaPendiente": pendiente}, 1)
    registro = Registro([extension(config(tmp))])
    with servidor(tmp, store, RunnerFalso(store), registro=registro) as url:
        return guion("feed_ampliar_navegador.js", url, carpeta_capturas(tmp))


@pytest.mark.parametrize("ancho", ["390", "1280"])
@pytest.mark.parametrize("clase", CLASES)
def test_el_icono_abre_a_pantalla_completa(res: dict[str, Any], ancho: str, clase: str) -> None:
    visto = res[ancho][clase]
    assert visto["dentro"]  # el icono se ve entero dentro de su recuadro
    assert visto["abre"] == {"mini": "imagen", "accion": "html"}.get(clase, clase)
    assert visto["llena"]
    assert visto["cierra"]  # atrás lo cierra y se sigue en el Feed


@pytest.mark.parametrize("ancho", ["390", "1280"])
def test_un_html_se_reconoce_se_abre_al_tocarlo_y_va_firmado(
    res: dict[str, Any], ancho: str
) -> None:
    visto = res[ancho]
    assert visto["pildora"].startswith("HTML") and "Toca para verlo entero" in visto["pildora"]
    assert visto["firma"] == "by Scroll Builder"
    assert visto["debajo"]  # también con el `body` en fila


def test_sin_errores(res: dict[str, Any]) -> None:
    assert res["errores"] == []
