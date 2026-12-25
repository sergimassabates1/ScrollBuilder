"""La banda del aviso de un plugin en móvil, en un navegador real.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import time
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from plugins_falsos import carpeta

from bandeja import mazo_ext, plugins_ext
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins
from bandeja.store import Store

pytestmark = requiere_playwright


def test_un_aviso_a_la_vez_por_encima_de_todo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = config(tmp_path)
    plugins = Plugins(cfg.data_dir)
    # «pausas» vence antes que «agua»: sale primero aunque se instale y se ordene después.
    for id_, en, texto in (
        ("agua", 180, "Bebe un vaso de agua"),
        ("pausas", 60, "Toca descansar: levántate cinco minutos"),
    ):
        cambios = {"permisos": ["avisos.programar"], "nombre": id_.title()}
        plugins.instalar_carpeta(carpeta(tmp_path / id_, id_, **cambios))
        plugins.llamar(id_, "avisos.programar", {"id": "a", "en": en, "texto": texto}, list)
    ya = time.time() + 190  # las dos horas han llegado
    monkeypatch.setattr(plugins_ext, "time", lambda: ya)
    store = Store(tmp_path / "t.db")
    pregunta = {"to": "yo", "text": "¿Seguimos?", "options": ["A) Sí", "B) No"]}
    pregunta["at"] = "2026-01-01T00:00:00Z"
    tarea = {"scope": "demo", "status": "blocked-question", "title": "Seguir"}
    store.set("tasks", "PRJ-1", {**tarea, "question": pregunta}, None)
    ext = Registro([plugins_ext.extension(cfg), mazo_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        x = guion("plugins_avisos_navegador.js", url, carpeta_capturas(tmp_path), timeout=150)
    assert x["errores"] == []
    assert len(x["medidas"]) == 2
    for ancho, m in x["medidas"].items():
        for caso in ("monton", "visor", "despues"):
            v = m[caso]
            assert v["bandas"] == 1 and v["encima"] and v["dentro"], (ancho, caso, v)
            assert min(v["botones"]) >= 44 and v["alto"] <= 170, (ancho, caso, v)
        assert "1 aviso más" in m["monton"]["texto"], (ancho, m)
        assert "Toca descansar" in m["monton"]["texto"], (ancho, m)
        assert "más" not in m["despues"]["texto"] and m["abierto"].startswith("p-"), (ancho, m)
        assert m["final"] == 0, (ancho, m)
