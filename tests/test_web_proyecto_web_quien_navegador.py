"""En una tarea de un proyecto añadido desde la web se le puede pasar a Claude.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import subprocess
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.config import cargar_config
from bandeja.store import Store

pytestmark = requiere_playwright


def test_que_la_haga_claude_en_un_proyecto_anadido_por_la_web(tmp_path: Path) -> None:
    repo = tmp_path / "tienda"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    datos = tmp_path / "datos"  # aparte: la web no deja añadir una carpeta con sus datos dentro
    datos.mkdir()
    ruta = datos / "bandeja.toml"
    ruta.write_text(
        f'data_dir = "{datos}"\nauth_path = "{datos / "auth.json"}"\n'
        f'adjuntos_dir = "{datos / "a"}"\nvisuales_dir = "{datos / "v"}"\n',
        encoding="utf-8",
    )
    store = Store(datos / "t.db")
    for tid, scope in (("T-1", "tienda"), ("SIN-1", "no-existe"), ("CASA-1", "casa")):
        store.set(
            "tasks",
            tid,
            {"scope": scope, "title": f"Tarea {tid}", "owner": "yo", "status": "frontier"},
            None,
        )
    store.set("scopes", "casa", {"name": "Casa", "type": "personal"}, None)
    cfg = cargar_config(ruta)
    with servidor(datos, store, RunnerFalso(store), cfg=cfg, config_ruta=ruta) as url:
        carpeta = carpeta_capturas(datos)
        res = guion("proyecto_web_quien_navegador.js", url, carpeta, extra=[str(repo)])

    assert res["errores"] == []
    assert res["proyecto"]["id"] == "tienda"
    assert res["boton"] == ["Que la haga Claude"]
    assert res["SIN-1"] == 0 and res["CASA-1"] == 0
    tarea = store.get("tasks", "T-1")
    assert tarea is not None and tarea["data"]["owner"] != "yo"
