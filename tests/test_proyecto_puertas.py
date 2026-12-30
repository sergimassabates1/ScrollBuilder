"""Lo que hay detrás de las cuatro puertas de un proyecto: solo datos que la app ya guarda."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from navegador import CLAVE, USUARIO, RunnerFalso, config, png, servidor

from bandeja import (
    aprendizajes,
    mazo_ext,
    objetivos_ext,
    plugins,
    proyecto_marca_plugin,
    proyecto_puertas,
    publicar,
)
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
        "guia": None,
        "plugin": False,
    }
    assert r["objetivos"] == {"lista": [], "propuestos": []} and r["aprendizajes"] == []
    assert r["finanzas"] == {"total": 0, "tareas": []}
    assert r["contenido"] == {
        "piezas": [],
        "total": 0,
        "web": None,
        "calendario": [],
        "plugin": False,
    }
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


def _marca_del_plugin(tmp_path: Path, cfg: Config) -> plugins.Plugins:
    """«Lanza tu Marca» instalado, con una marca del proyecto, otra de otro y una sin proyecto."""
    caja = plugins.Plugins(cfg.data_dir)
    visto = caja.mirar_incluido("incluido:lanza-tu-marca")
    caja.instalar("incluido:lanza-tu-marca", None, visto["manifiesto"]["permisos"])
    png(tmp_path / "poster.png", 2)
    caja.poner_medio("lanza-tu-marca", tmp_path / "poster.png")
    return caja


def _entregar(caja: plugins.Plugins, datos: dict[str, Any]) -> None:
    caja.entregar("lanza-tu-marca", json.dumps(datos).encode())


def test_la_marca_y_el_calendario_salen_de_las_marcas_del_proyecto(tmp_path: Path) -> None:
    """Si falla, se cuela la marca de otro, falta lo entregado sin abrir el plugin o sale la red."""
    cfg = config(tmp_path)
    caja = _marca_del_plugin(tmp_path, cfg)
    publicacion = {"id": "p1", "pieza": "MV-1", "red": "x", "fecha": "2030-01-05", "hora": "10:00"}
    _entregar(
        caja,
        {
            "para": "cafe-norte",
            "marca": {
                "nombre": "Café Norte",
                "proyecto": "demo",
                "logo": "no-esta.png",
                "colores": [{"nombre": "Tostado", "hex": "#3b2a20"}, {"hex": "rojo"}],
            },
            "piezas": [{"id": "MV-1", "titulo": "Apertura", "poster": "poster.png"}],
            "publicaciones": [publicacion, {"id": "p2", "texto": "Sin fecha aún"}],
        },
    )
    _entregar(caja, {"para": "cafe-norte", "quitar": {"publicaciones": ["p2"]}})
    _entregar(
        caja,
        {"para": "ajena", "marca": {"proyecto": "otro"}, "publicaciones": [{"id": "z"}]},
    )
    # Sin proyecto, cuenta si se llama como él
    _entregar(caja, {"para": "demo", "marca": {"nombre": "Demo"}, "publicaciones": [{"id": "s"}]})

    _, r = _pedir(tmp_path, Store(tmp_path / "t.db"), cfg)
    guia = r["marca"]["guia"]
    assert guia["nombre"] == "Café Norte" and guia["logos"] == []
    assert [c["hex"] for c in guia["colores"]] == ["#3b2a20"]
    calendario = r["contenido"]["calendario"]
    assert [p["id"] for p in calendario] == ["cafe-norte/p1", "demo/s"]
    assert calendario[0]["titulo"] == "Apertura" and "red" not in calendario[0]
    assert calendario[0]["imagen"].startswith(
        "/api/plugins/lanza-tu-marca/medios/poster.png?sello="
    )


def test_los_objetivos_y_aprendizajes_son_los_del_proyecto(tmp_path: Path) -> None:
    """Si falla, sale un aprendizaje de otro proyecto o no se puede aceptar un propuesto."""
    store = Store(tmp_path / "t.db")
    for gid, scope, estado in (("g1", "demo", "activo"), ("g2", "demo", "propuesto")):
        meta = {"scope": scope, "title": gid, "type": "goal", "horizon": "mes", "status": estado}
        store.set("goals", gid, {**meta, "due": "2030-01-31"}, None)
    store.set("tasks", "T-1", {"title": "a", "scope": "demo", "status": "done", "goal": "g1"}, None)
    aprendizajes.apuntar(store, "Siempre en corto", None)
    aprendizajes.apuntar(store, "Nunca con prisa", "demo")
    aprendizajes.apuntar(store, "De otro", "otro")

    _, r = _pedir(tmp_path, store, config(tmp_path))
    (g,) = r["objetivos"]["lista"]
    assert (g["id"], g["due"], g["hechos"], g["total"]) == ("g1", "2030-01-31", 1, 1)
    assert [(p["id"], p["version"]) for p in r["objetivos"]["propuestos"]] == [("g2", 1)]
    assert [(a["texto"], a["general"]) for a in r["aprendizajes"]] == [
        ("Nunca con prisa", False),
        ("Siempre en corto", True),
    ]


def _leer(caja: plugins.Plugins, nombre: str = "Demo") -> dict[str, Any]:
    return proyecto_marca_plugin.leer(caja, "demo", nombre)


def test_una_marca_sin_proyecto_se_empareja_por_el_nombre_entero(tmp_path: Path) -> None:
    """Si falla, un proyecto enseña la marca de otro cuyo nombre empieza igual."""
    caja = _marca_del_plugin(tmp_path, config(tmp_path))
    marca = {"nombre": "Asociación de Vecinos del Norte"}
    _entregar(caja, {"para": "vecinos", "marca": marca})
    assert _leer(caja, "Asociación de Vecinos del Sur")["guia"] is None
    assert _leer(caja, "Asociación de Vecinos del")["guia"] is None
    assert _leer(caja, "asociacion de vecinos del norte")["guia"] is not None


def test_lo_que_subio_la_persona_no_se_pierde_al_sumar_una_entrega(tmp_path: Path) -> None:
    """Si falla, una lista nueva de imágenes esconde las que subió, y el plugin las conserva."""
    caja = _marca_del_plugin(tmp_path, config(tmp_path))
    png(tmp_path / "nueva.png", 4)
    caja.poner_medio("lanza-tu-marca", tmp_path / "nueva.png")
    subida = [{"titulo": "Mía", "medio": "poster.png", "subida": True}]
    _entregar(caja, {"para": "demo", "marca": {"proyecto": "demo", "visuales": subida}})
    otra = [{"titulo": "De Claude", "medio": "nueva.png"}]
    _entregar(caja, {"para": "demo", "marca": {"visuales": otra}})
    assert [v["titulo"] for v in _leer(caja)["guia"]["visuales"]] == ["De Claude", "Mía"]
    _entregar(caja, {"para": "demo", "quitar": {"visuales": ["poster.png"]}})
    assert [v["titulo"] for v in _leer(caja)["guia"]["visuales"]] == ["De Claude"]


def test_un_dato_raro_del_plugin_no_tumba_el_proyecto(tmp_path: Path) -> None:
    """Si falla, un `id` o una `pieza` que no son texto dejan el proyecto sin cargar."""
    caja = _marca_del_plugin(tmp_path, config(tmp_path))
    _entregar(
        caja,
        {
            "para": "demo",
            "marca": {"proyecto": "demo", "visuales": [{"medio": ["x"]}]},
            "piezas": [{"id": ["MV"]}, {"id": 7}],
            "publicaciones": [{"id": {"a": 1}}, {"id": "bien", "pieza": ["MV"]}],
            "quitar": {"publicaciones": [["x"]]},
        },
    )
    assert [p["id"] for p in _leer(caja)["calendario"]] == ["demo/bien"]
