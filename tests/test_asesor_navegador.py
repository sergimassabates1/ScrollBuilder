"""El asesor en un navegador real (390 y 1280 px, en español y en inglés), con un `claude` falso."""

import json
from pathlib import Path

import pytest
from navegador import USUARIO, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import automaticas, i18n
from bandeja.config import Config
from bandeja.runner import Runner
from bandeja.store import Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")


def _respuesta(*propuestas: dict[str, object]) -> str:
    bloques = "\n\n".join(
        f"```propuesta\n{json.dumps(p, ensure_ascii=False)}\n```" for p in propuestas
    )
    return f"Todo en marcha.\n\n{bloques}"


@requiere_playwright
@pytest.mark.parametrize("idioma", ["es", "en"])
@pytest.mark.parametrize("ancho", [390, 1280])
def test_el_asesor_de_principio_a_fin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, idioma: str, ancho: int
) -> None:
    proyectos = {}
    for p, nombre in (("web", "Web"), ("app", "App")):
        (tmp_path / p).mkdir()
        proyectos[p] = {"repo": str(tmp_path / p), "name": nombre}
    base = config(tmp_path)
    cfg = Config.model_validate(
        {
            "data_dir": base.data_dir,
            "auth_path": base.auth_path,
            "adjuntos_dir": tmp_path / "a",
            "visuales_dir": tmp_path / "v",
            "proyectos": proyectos,
            "idioma": idioma,
        }
    )
    i18n.fijar(idioma)
    store = Store(tmp_path / "t.db")
    automaticas.guardar(
        store, proyectos=["web", "app"], a_la_vez=1, limite=50, if_version=0, conocidos=cfg.scopes
    )
    # Encendidas para que haya reparto, con todo apagado: aquí no tiene que arrancar ninguna tarea.
    store.set("config", "bloqueos", {"todo": True}, None)
    tarea = {"scope": "web", "title": "Arreglar el alta", "status": "frontier", "owner": "cto"}
    store.set("tasks", "W-1", {**tarea, "priority": 3}, None)
    store.set("tasks", "W-2", {**tarea, "title": "Fotos nuevas", "priority": 3}, None)
    monkeypatch.setenv(
        "FAKE_CLAUDE_FINAL",
        _respuesta(
            {"tipo": "reparto", "pct": {"web": 70, "app": 30}, "porque": "Web va atrasada"},
            {"tipo": "prioridad", "tarea": "W-1", "prioridad": 1, "porque": "Bloquea las altas"},
            {"tipo": "prioridad", "tarea": "W-2", "prioridad": 2, "porque": "Ayuda"},
        ),
    )
    carpeta = carpeta_capturas(tmp_path)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    with servidor(tmp_path, store, runner, cfg=cfg) as url:
        r = guion("asesor_navegador.js", url, carpeta, extra=[USUARIO, str(ancho), idioma])
    assert not r["errores"]
    assert r["desbordaAjustes"] <= 0 and r["desbordaChat"] <= 0
    assert r["abrirApagado"] == 0 and r["trasRecargar"] == 0
    reparto, prioridad, _ = r["tarjetas"]
    assert "Web: 50\u00a0% → 70\u00a0%" in reparto.splitlines() and "Web va atrasada" in reparto
    assert "Arreglar el alta" in prioridad
    esperado = ("Accept", "Usage") if idioma == "en" else ("Aceptar", "Consumo")
    assert esperado[0] in reparto and esperado[1] in r["encendido"]
    assert automaticas.partes(store, {"web", "app"}) == {"web": 0.7, "app": 0.3}
    doc = store.get("tasks", "W-1")
    assert doc and doc["data"]["priority"] == 1
    otra = store.get("tasks", "W-2")
    assert otra and otra["data"]["priority"] == 3  # la descartada no se aplicó
