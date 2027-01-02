"""La vista Demos en un navegador: elegir sitio, preparar, activar una demo de verdad y apagarla.

Si algo se rompe aquí, la persona ve un botón que no hace nada o activa un comando que no ha visto.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from navegador import carpeta_capturas, guion, requiere_playwright, servidor
from puertos import libre
from test_demos import RunnerEnMarcha

from bandeja import demos
from bandeja.config import Config
from bandeja.demos_ext import extension
from bandeja.extensiones import Extension, Registro
from bandeja.store import Store

pytestmark = requiere_playwright


class Ocupada:
    """La demo de otra extensión, con algo que la frena la primera vez."""

    id, nombre, proyecto = "p", "Tienda", "tienda"
    on = False

    def horas(self) -> dict[str, int]:
        return {"min": 1, "max": 4, "defecto": 2}

    def estado(self) -> dict[str, Any]:
        return {"on": self.on, "until": None, "url": "https://p.example"}

    def encender(self, horas: int, forzar: bool) -> None:
        if not forzar:
            raise demos.ErrorDemo("La GPU está ocupada.", "ocupada")
        self.on = True

    def apagar(self) -> None:
        self.on = False


class ClaudePrepara(RunnerEnMarcha):
    """Lo que hace Claude tras «Preparar»: trabaja hasta que el guion lo suelta, deja la receta y
    termina. Con un tiempo fijo, en un PC cargado acababa mientras el guion aún cambiaba de sitio."""

    def __init__(self, store: Store, d: demos.Demos, receta: dict[str, Any], suelta: Path) -> None:
        super().__init__(store)
        self.d, self.receta, self.suelta = d, receta, suelta

    async def start(self, session_id: str, prompt: str, *a: Any, **kw: Any) -> str:
        rid = await super().start(session_id, prompt, *a, **kw)

        def acabar() -> None:
            for _ in range(900):
                if self.suelta.exists():
                    break
                time.sleep(0.1)
            self.d.guardar_receta("blog", self.receta)
            self.estado_run(rid, "done")

        threading.Thread(target=acabar, daemon=True).start()
        return rid


@pytest.mark.parametrize("ancho", [390, 1280])
def test_demos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int) -> None:
    monkeypatch.setattr(demos.Procesos, "con_systemd", lambda self: False)
    proyectos = {}
    for id_, nombre in (("blog", "Blog"), ("tienda", "Tienda"), ("juego", "Juego de cartas")):
        (tmp_path / id_).mkdir()
        (tmp_path / id_ / "index.html").write_text(f"<h1>{nombre}</h1>")
        proyectos[id_] = {"repo": str(tmp_path / id_), "name": nombre}
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path / "datos",
            "auth_path": tmp_path / "auth.json",
            "proyectos": proyectos,
        }
    )
    store = Store(tmp_path / "t.db")
    propia = Extension(nombre="otra", demos=lambda n: [Ocupada()])
    receta = {"comando": "python3 -m http.server $PORT", "puerto": libre()}
    suelta = tmp_path / "suelta"
    runner = ClaudePrepara(store, demos.Demos(store, cfg), receta, suelta)
    with servidor(tmp_path, store, runner, Registro([extension(cfg), propia]), cfg=cfg) as url:
        try:
            res = guion(
                "demos_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=90,
                extra=[str(ancho), str(suelta)],
            )
        finally:
            demos.Demos(store, cfg).apagar("blog")
    assert res["sitios"] == ["Este equipo", "Mi servidor", "Un servicio externo"]
    assert "usuario@" in res["servidorMalo"]
    assert res["pide"] == "Elige dónde corre y Claude prepara Blog"
    assert res["focoAlPedir"] == "sitio:local"
    assert "en este equipo" in res["donde"] and res["trasDejarlo"] == "local"
    assert res["focoAlAbrir"] == "n:blog" and res["flechas"] is True
    assert res["sobra"] <= 0
    assert "http.server" in res["ejecuta"]  # el comando, a la vista antes de activarla
    assert res["titulo"] == "Blog"  # la demo abierta de verdad
    assert "GPU" in res["ocupada"] and res["forzada"] == "encendida"
    assert res["apagada"] == "apagada"
    assert res["ajustes"] == "true"
    assert res["ancho"] is True  # nada se sale por la derecha
    assert res["errores"] == []
