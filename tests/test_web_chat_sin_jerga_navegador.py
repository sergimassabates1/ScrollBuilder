"""La conversación a la vista, sin jerga (SB-929-CHAT): ni tokens, ni porcentajes, ni «Compactar»; y todo
sigue tras un botón. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_las_cifras_y_los_mandos_de_la_conversacion_van_tras_un_boton(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    sesion = {"scope": "demo", "title": "Mi tienda", "owner": "ana", "model": "opus"}
    contexto = {"tokens": 80_000, "ventana": 1_000_000}
    store.set("sessions", "a", {**sesion, "started": True, "contexto": contexto}, None)
    uso = {"input": 10, "output": 20, "cacheRead": 0, "cacheWrite": 0}
    run = {
        "session": "a",
        "status": "done",
        "prompt": "¿Por dónde empiezo?",
        "seconds": 2,
        "tokens": {"claude-opus-5-6": uso},
        "steps": [{"type": "text", "text": "Por los precios."}],
        "createdAt": "2026-01-01T10:00:00.000Z",
    }
    store.set("runs", "r1", run, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        v = guion("chat_sin_jerga_navegador.js", url, carpeta_capturas(tmp_path))
    for ancho in ("390", "1280"):
        o = v[ancho]
        for jerga in ("tokens", "%", "Compactar", "Bajo"):
            assert jerga not in o["cerrado"], (ancho, jerga)
        assert o["micros"] == 1, ancho
        for mando in ("Cambiar el título", "Ocultar de la lista", "Resumir para hacer sitio"):
            assert mando in o["menu"], (ancho, mando)
        assert "8 %" in o["menu"] and o["escape"], ancho
        assert "20 tokens de salida · 10 de entrada" in o["pie"], ancho
