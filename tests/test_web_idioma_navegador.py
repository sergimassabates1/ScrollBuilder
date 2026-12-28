"""Las pantallas principales en inglés no enseñan español, y al revés (ADR-045).

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta. Los datos de prueba van sin idioma
(«T-1», «Demo»): lo que escribe la persona o Claude no se traduce."""

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import plugins, telemetria
from bandeja.config import Config, cargar_config
from bandeja.extensiones import registro_de
from bandeja.instalar import crear_config
from bandeja.store import Store

pytestmark = requiere_playwright

ESPANOL = re.compile(
    r"[áéíóúñ¿¡]|\b(de|del|el|la|los|las|que|para|con|sin|por|tarea|tareas|proyecto|proyectos|hoy|"
    r"nada|ver|cerrar|guardar|ajustes|semana|hace|objetivos|reportes|reuniones|empresa|color|rayas|"
    r"borde|prioridad|lleno|hueca|enviada|espera|pregunta|preguntas|respuesta|antes|falta)\b",
    re.IGNORECASE,
)
INGLES = re.compile(
    r"\b(the|your|with|task|tasks|project|projects|today|nothing|settings|close|save|goals|reports|"
    r"week|ago|more)\b",
    re.IGNORECASE,
)
# No se traducen: el nombre de quien responde de los datos y los identificadores de skill.
AJENO = re.compile(re.escape(telemetria.cargar_responsable().nombre) + r"|^[a-z]+(-[a-z]+)+$")


@pytest.mark.parametrize("idioma", ["en", "es"])
@pytest.mark.parametrize("datos", [True, False], ids=["con_datos", "primer_uso"])
@pytest.mark.parametrize("ancho", [390, 1280])
def test_recorrido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, idioma: str, datos: bool
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    ruta = tmp_path / "config" / "config.toml"
    crear_config(ruta)
    cfg: Config = cargar_config(ruta)
    cfg.idioma = idioma
    cfg.data_dir = tmp_path / "datos"
    cfg.auth_path = tmp_path / "auth.json"
    cfg.adjuntos_dir = cfg.data_dir / "adjuntos"
    cfg.visuales_dir = cfg.data_dir / "visuales"
    cfg.claves_path = tmp_path / "claves" / "claves.json"
    cfg.opencode_claves = tmp_path / "claves" / "opencode.json"
    cfg.push_path = tmp_path / "claves" / "webpush.json"
    (tmp_path / "demo").mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))  # nada del equipo real
    if datos:
        proyecto = {"repo": str(tmp_path / "demo"), "name": "Demo"}
        cfg.scopes = Config.model_validate({"proyectos": {"demo": proyecto}}).scopes
    # Sin red: el catálogo de plugins de fuera lo escribe su autor y no se juzga aquí.
    monkeypatch.setattr(plugins.GitHub, "_buscar", lambda *a: [])
    monkeypatch.setattr(plugins.GitHub, "_pedir", lambda *a, **k: None)
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    pregunta = {"id": "q1", "text": "A or B?", "to": "yo", "options": ["A", "B"]}
    for tid, estado, extra in (
        (
            ("T-1", "blocked-question", {"question": pregunta}),
            ("T-2", "frontier", {"priority": 1}),
            ("T-3", "running", {"lane": {"by": "claude", "beatAt": ahora}}),
        )
        if datos
        else ()
    ):
        tarea = {"scope": "demo", "owner": "yo", "title": tid, "status": estado, **extra}
        store.set("tasks", tid, tarea, None)
    if datos:
        store.set("sessions", "s-demo", {"scope": "demo", "title": "Demo"}, None)
    store.set("scopes", "demo", {"name": "Demo", "color": "#0ea5e9", "type": "company"}, None)
    store.set(
        "goals", "g1", {"scope": "demo", "title": "G1", "horizon": "semana", "order": 1}, None
    )
    with servidor(
        tmp_path, store, RunnerFalso(store), registro_de(cfg), cfg=cfg, config_ruta=ruta
    ) as url:
        res = guion(
            "idioma_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[str(ancho), idioma, "datos" if datos else "vacio"],
        )
    assert res["errores"] == [] and res["lang"] == idioma
    otro = ESPANOL if idioma == "en" else INGLES
    # Las vistas de extensión y el camino de crear un plugin se recorrieron de verdad.
    vistas = {"plugins", "integraciones", "consumo", "crear-plugin"}
    assert vistas | ({"ficha-T-1", "ficha-T-2", "ficha-T-3"} if datos else set()) <= set(
        res["vistas"]
    )
    sobran = {
        v: sorted(t for t in textos if otro.search(t) and t != "Español" and not AJENO.search(t))
        for v, textos in res["vistas"].items()
    }
    assert {v: t for v, t in sobran.items() if t} == {}
