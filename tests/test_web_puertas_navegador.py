"""Las cuatro puertas en un navegador, a 390 y a 1280: un proyecto con datos y otro sin nada.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    png,
    requiere_playwright,
    servidor,
)

from bandeja import coste, mazo_ext, objetivos_cambiar, objetivos_ext
from bandeja.bienvenida import Bienvenida
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store
from bandeja.transcripts import codificar
from bandeja.visuales import Visuales

pytestmark = requiere_playwright


def _iso(dias: float) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _datos(tmp_path: Path, store: Store, cfg: Config) -> None:
    """«Café Norte» tiene de todo; «Huerta Viva», nada. Todo inventado."""
    objetivos_cambiar.cambiar(
        store,
        "g1",
        {"scope": "cafe", "title": "Abrir el segundo local en junio", "due": "2030-06-30"},
        by="yo",
        motivo="prueba",
        origen="persona",
        ahora=datetime.now(UTC) - timedelta(days=30),
        if_version=None,
    )
    almacen = Visuales(cfg.visuales, [tmp_path])
    vistas = []
    for i, titulo in enumerate(("Cartel de apertura", "Carta de invierno", "Vídeo del tostado")):
        png(tmp_path / f"{i}.png", i + 1)
        meta = almacen.guardar_fichero(tmp_path / f"{i}.png", titulo, "", de_confianza=True)
        vistas.append(meta["id"])
    tareas: list[tuple[str, str, dict[str, Any]]] = [
        ("Buscar local en el barrio", "done", {"doneAt": _iso(1)}),
        ("Diseñar el cartel", "done", {"doneAt": _iso(2), "deliverable": {"visuales": vistas}}),
        ("Pedir licencia de obra", "frontier", {}),
        ("Calcular el coste de la reforma", "frontier", {"area": "finanzas"}),
        ("Comparar dos préstamos", "done", {"doneAt": _iso(3), "area": "finanzas"}),
        ("Escribir la carta", "running", {"lane": {"beatAt": _iso(0)}}),
    ]
    for i, (titulo, estado, mas) in enumerate(tareas):
        t = {"title": titulo, "scope": "cafe", "status": estado, "goal": "g1", **mas}
        store.set("tasks", f"CAF-{i + 1}", t, None)
    identidad = {
        "colores": ["#3b2a20", "#f4efe6", "#c8643c"],
        "texto": "Cercana y sin rodeos. Hablamos como en la barra.",
        "logo": {"v": "1"},
    }
    store.set("scopes", "cafe", {"name": "Café Norte", "identidad": identidad}, None)
    store.set("scopes", "huerta", {"name": "Huerta Viva"}, None)
    logo = Bienvenida(store, cfg, None)._fichero_logo("cafe").with_suffix(".png")
    logo.parent.mkdir(parents=True, exist_ok=True)
    png(logo, 2)
    # Tokens: una conversación inventada en la carpeta de Claude de las pruebas (nunca la real).
    carpeta = coste.PROYECTOS_CLAUDE / codificar(cfg.scopes["cafe"].repo)
    carpeta.mkdir(parents=True, exist_ok=True)
    lineas = []
    for n, dias in enumerate((0.01, 8)):
        uso = {"input_tokens": 180_000 * (n + 1), "output_tokens": 42_000}
        mensaje = {"id": f"msg-{n}", "model": "claude-sonnet-5", "usage": uso}
        lineas.append(
            json.dumps({"type": "assistant", "timestamp": _iso(dias), "message": mensaje})
        )
    (carpeta / "prueba-puertas.jsonl").write_text("\n".join(lineas) + "\n", "utf-8")


def test_las_cuatro_puertas(tmp_path: Path) -> None:
    """Si falla, una pantalla desborda, no se vuelve, o sale una cifra que la app no tiene."""
    store = Store(tmp_path / "t.db")
    base = config(tmp_path).model_dump(exclude_unset=True)
    base.pop("scopes", None)
    for sid in ("cafe", "huerta"):
        (tmp_path / sid).mkdir()
    base["proyectos"] = {
        "cafe": {"repo": str(tmp_path / "cafe"), "name": "Café Norte"},
        "huerta": {"repo": str(tmp_path / "huerta"), "name": "Huerta Viva"},
    }
    cfg = Config.model_validate(base)
    _datos(tmp_path, store, cfg)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("puertas_navegador.js", url, carpeta_capturas(tmp_path), timeout=200)

    assert res["errores"] == [] and res["desbordan"] == []
    assert res["foco"] == "puerta:contenido"
    assert "Huerta Viva" in res["pedido"]
    textos = res["textos"]
    assert "#3B2A20" in textos["lleno-marca"]
    assert "Comparar dos préstamos" in textos["lleno-finanzas"]
    assert "Cartel de apertura" in textos["lleno-contenido"]
    assert "Tokens esta semana".lower() in textos["lleno-trabajo"].lower()
    for puerta in ("marca", "finanzas", "contenido", "trabajo"):
        assert "Pedírselo a Claude" in textos[f"vacio-{puerta}"]
    assert "€" not in "".join(textos.values())
