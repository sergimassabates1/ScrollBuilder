"""Lo que hay detrás de las cuatro puertas de un proyecto: solo datos que la app ya guarda."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from navegador import CLAVE, USUARIO, RunnerFalso, config, png, servidor

from bandeja import mazo_ext, objetivos_ext, proyecto_puertas, publicar
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store
from bandeja.visuales import Visuales


def _iso(dias: float) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pedir(tmp_path: Path, store: Store, cfg: Config, sid: str = "demo") -> tuple[int, Any]:
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    runner = RunnerFalso(store)
    with (
        servidor(tmp_path, store, runner, registro=registro, cfg=cfg) as url,
        httpx.Client(base_url=url) as c,
    ):
        c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).raise_for_status()
        r = c.get(f"/api/proyectos-estado/{sid}")
    return r.status_code, r.json()


def test_un_proyecto_sin_nada_sale_vacio(tmp_path: Path) -> None:
    """Si falla, la pantalla enseña algo que la app no sabe."""
    _, r = _pedir(tmp_path, Store(tmp_path / "t.db"), config(tmp_path))
    assert r["marca"] == {
        "logo": None,
        "colores": [],
        "letra": None,
        "texto": "",
        "imagenes": [],
        "web": None,
    }
    assert r["finanzas"] == {"total": 0, "tareas": []}
    assert r["contenido"] == {"piezas": [], "total": 0, "web": None}
    assert r["trabajo"]["abiertas"] == 0 and r["trabajo"]["hecho"] == []
    assert _pedir(tmp_path, Store(tmp_path / "u.db"), config(tmp_path), "otro")[0] == 404


def test_cada_puerta_sale_de_lo_que_hay_de_ese_proyecto(tmp_path: Path) -> None:
    """Si falla, se cuela lo de otro proyecto, o una web que no responde pasa por publicada."""
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    foto = tmp_path / "a.png"
    png(foto, 3)
    meta = Visuales(cfg.visuales, [tmp_path]).guardar_fichero(foto, "Cartel", "", de_confianza=True)
    tareas: dict[str, dict[str, Any]] = {
        "T-1": {"status": "running", "lane": {"beatAt": _iso(0)}},
        "T-2": {"status": "frontier", "area": "finanzas"},
        "T-3": {"status": "done", "doneAt": _iso(1), "deliverable": {"visuales": [meta["id"]]}},
        "T-4": {"status": "done", "doneAt": _iso(40)},
        "T-5": {"status": "cancelled", "area": "finanzas"},
        "T-6": {"status": "frontier", "scope": "otro", "area": "finanzas"},
    }
    for tid, t in tareas.items():
        store.set("tasks", tid, {"title": tid, "scope": "demo", **t}, None)
    identidad = {"colores": ["#112233", "red"], "texto": "Cercana y clara."}
    store.set("scopes", "demo", {"name": "Demo", "identidad": identidad}, None)
    version = {"id": "v1", "destino": {"url": "https://ejemplo.test"}}
    web = {"versiones": [version], "actual": "v1", "publicada": False}
    store.set(publicar.COLECCION, "demo", web, None)

    _, r = _pedir(tmp_path, store, cfg)
    t = r["trabajo"]
    assert (t["abiertas"], t["enMarcha"], t["enCola"], t["hechasSemana"]) == (2, 1, 1, 1)
    assert [x["id"] for x in r["finanzas"]["tareas"]] == ["T-2"]
    assert [(p["id"], p["tarea"]) for p in r["contenido"]["piezas"]] == [(meta["id"], "T-3")]
    assert r["contenido"]["web"] is None  # enviada, pero no comprobada
    assert r["marca"]["colores"] == ["#112233"] and r["marca"]["texto"] == "Cercana y clara."
    store.update(publicar.COLECCION, "demo", {"publicada": True}, 1)
    assert _pedir(tmp_path, store, cfg)[1]["contenido"]["web"] == "https://ejemplo.test"


def _visual(tmp_path: Path, cfg: Config, i: int) -> str:
    foto = tmp_path / f"{i}.png"
    png(foto, i % 5 + 1)
    almacen = Visuales(cfg.visuales, [tmp_path])
    return str(almacen.guardar_fichero(foto, f"Pieza {i}", "", de_confianza=True)["id"])


def test_el_total_cuenta_tambien_las_piezas_que_no_caben(tmp_path: Path) -> None:
    """Si falla, un proyecto con muchas entregas dice que solo tiene 24."""
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    ids = [_visual(tmp_path, cfg, i) for i in range(proyecto_puertas.PIEZAS_MAX + 3)]
    entrega = {"visuales": [*ids, ids[0]]}  # la repetida no suma
    tarea = {"title": "T", "scope": "demo", "status": "done", "deliverable": entrega}
    store.set("tasks", "T-1", tarea, None)
    c = _pedir(tmp_path, store, cfg)[1]["contenido"]
    assert (len(c["piezas"]), c["total"]) == (proyecto_puertas.PIEZAS_MAX, len(ids))


def test_lo_cancelado_o_abandonado_no_sale_como_entregado(tmp_path: Path) -> None:
    """Si falla, «Entregado» enseña trabajo que la persona tiró."""
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    casos: dict[str, dict[str, Any]] = {
        "T-bien": {"status": "done"},
        "T-cancelada": {"status": "cancelled"},
        "T-abandonada": {"status": "done", "veredicto": {"accion": "abandonar"}},
    }
    ids = {}
    for i, (tid, extra) in enumerate(casos.items()):
        ids[tid] = _visual(tmp_path, cfg, i)
        entrega = {"visuales": [ids[tid]]}
        t = {"title": tid, "scope": "demo", "deliverable": entrega, **extra}
        store.set("tasks", tid, t, None)
    c = _pedir(tmp_path, store, cfg)[1]["contenido"]
    assert [p["id"] for p in c["piezas"]] == [ids["T-bien"]] and c["total"] == 1


def test_la_web_publicada_es_la_de_la_version_que_esta_puesta(tmp_path: Path) -> None:
    """Si falla, tras cambiar la receta se enlaza a un sitio donde aún no se ha publicado nada."""
    store = Store(tmp_path / "t.db")
    versiones = [
        {"id": "v1", "destino": {"url": "https://vieja.test"}},
        {"id": "v2", "destino": {"url": "https://puesta.test"}},
    ]
    receta = {"destino": {"url": "https://sin-publicar.test"}}
    web = {"receta": receta, "versiones": versiones, "actual": "v2", "publicada": True}
    store.set(publicar.COLECCION, "demo", web, None)
    r = _pedir(tmp_path, store, config(tmp_path))[1]
    assert r["contenido"]["web"] == "https://puesta.test"
