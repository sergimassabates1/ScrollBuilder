"""Contestar en el Feed se ve al momento en «Proyectos», y cada proyecto tiene siempre su nombre
y un solo color. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext, objetivos_cambiar, objetivos_ext
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright

PROYECTOS = {"olivar": "Olivar", "nido": "Nido", "marea": "Marea"}


def _iso(dias: float) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _datos(store: Store) -> None:
    """Solo «Olivar» está parado, y solo porque pregunta algo."""
    for sid, nombre in PROYECTOS.items():
        objetivos_cambiar.cambiar(
            store,
            f"g-{sid}",
            {"scope": sid, "title": f"Vender cajas de {nombre}", "due": "2030-01-31"},
            by="yo",
            motivo="prueba",
            origen="persona",
            ahora=datetime.now(UTC) - timedelta(days=1),
            if_version=None,
        )
        tarea = {"title": f"Paso de {nombre}", "scope": sid, "goal": f"g-{sid}"}
        store.set("tasks", f"T-{sid}", {**tarea, "status": "done", "doneAt": _iso(1)}, None)
    for sid, titulo in (("olivar", "Reservas"), ("nido", "Envíos")):
        if sid == "nido":  # un aviso: otra publicación en el Feed, que no espera respuesta
            paso = {"type": "text", "text": "Hecho."}
        else:
            pregunta = {
                "question": "¿Abro ya las reservas?",
                "header": titulo,
                "multiSelect": False,
                "options": [
                    {"label": "Abrir hoy", "description": "Ya."},
                    {"label": "El lunes", "description": "Con calma."},
                    {"label": "En marzo", "description": "Más tarde."},
                ],
            }
            paso = {
                "type": "tool",
                "id": f"t-{sid}",
                "name": "mcp__bandeja__preguntar",
                "input": {},
                "output": "ok",
                "pregunta": [pregunta],
            }
        ses = f"s-{sid}"
        store.set("sessions", ses, {"scope": sid, "title": titulo, "createdAt": _iso(0.1)}, None)
        run = {"session": ses, "status": "done", "prompt": "x", "createdAt": _iso(0.1)}
        store.set("runs", f"r-{sid}", {**run, "steps": [paso]}, None)
        if sid == "olivar":
            pendiente = {"run": f"r-{sid}", "tool": f"t-{sid}", "at": _iso(0.1)}
            store.update("sessions", ses, {"preguntaPendiente": pendiente}, 1)


def test_contestar_se_ve_al_momento_y_el_logo_no_cambia(tmp_path: Path) -> None:
    """Si falla, tras contestar «Proyectos» sigue pidiendo la respuesta, o el Feed enseña el id de
    un proyecto por su nombre, o su logo cambia de color de una pantalla a otra."""
    store = Store(tmp_path / "t.db")
    _datos(store)
    repo = str(tmp_path)
    base = config(tmp_path).model_dump(exclude_unset=True)
    base.pop("scopes", None)
    base["proyectos"] = {s: {"repo": repo, "name": n} for s, n in PROYECTOS.items()}
    cfg = Config.model_validate(base)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("al_momento_navegador.js", url, carpeta_capturas(tmp_path), timeout=280)

    print("tiempos (ms):", res["tiempos"])
    assert res["errores"] == []
    assert res["antes"]["punto"] and res["antes"]["aviso"] and res["antes"]["lado"] == "Parado"
    assert res["fallos"] == []  # cada cambio, en 2 s o menos
    assert res["sin_enviar"] == 1 and res["sin_enviar_movil"] == 1  # la respuesta no sale antes
    assert len(res["aperturas"]) == 20
    for vista in res["aperturas"]:
        assert set(vista["feed"]) <= set(PROYECTOS.values()) and "Olivar" in vista["feed"]
        assert vista["lado"] == sorted(PROYECTOS.values())
        assert vista["colorFeed"] == vista["colorLado"] == vista["colorProyectos"]
    assert len({v["colorFeed"] for v in res["aperturas"]}) == 1
