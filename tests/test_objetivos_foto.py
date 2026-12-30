"""La foto de los objetivos que acompaña a una pregunta sobre ellos: cómo quedan y qué cambió."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from bandeja import bandeja, i18n, objetivos_cambiar, objetivos_foto
from bandeja.store import Store

HOY = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)


def _cambiar(store: Store, gid: str, dias: int, **cambios: Any) -> None:
    doc = store.get("goals", gid)
    objetivos_cambiar.cambiar(
        store,
        gid,
        cambios,
        by="yo",
        motivo="prueba",
        origen="persona",
        ahora=HOY - timedelta(days=dias),
        if_version=doc["version"] if doc else None,
    )


def _semana(store: Store, gid: str, dias: int, **extra: Any) -> None:
    _cambiar(store, gid, dias, scope="web", title=gid, horizon="semana", **extra)


def test_cada_objetivo_dice_como_queda_y_lo_que_le_paso_esta_semana(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for gid in ("igual", "hecho", "fecha", "quitado", "antiguo"):
        _semana(store, gid, 30, due="2026-03-05")
    _semana(store, "reciente", 1)
    _semana(store, "idea", 1, status="propuesto")
    _cambiar(store, "hecho", 2, status="logrado")
    _cambiar(store, "fecha", 2, due="2026-03-20")
    _cambiar(store, "quitado", 2, status="abandonado")
    _cambiar(store, "antiguo", 20, status="logrado")  # hace más de una semana: ya no es noticia
    for tid, estado in (("T-1", "done"), ("T-2", "frontier")):
        tarea = {"title": tid, "scope": "web", "status": estado, "goal": "igual"}
        store.set("tasks", tid, tarea, None)

    foto = objetivos_foto.foto(store, HOY, {"web": "Tienda"})
    assert foto is not None
    [p] = foto["proyectos"]
    metas = {m["id"]: m for m in p["metas"]}
    assert p["nombre"] == "Tienda"
    assert {i: m["cambio"] for i, m in metas.items()} == {
        "igual": None,
        "fecha": "fecha",
        "quitado": "fuera",
        "reciente": "nuevo",
        "idea": "propuesto",
    }
    assert (metas["igual"]["hechas"], metas["igual"]["total"]) == (1, 2)
    assert metas["igual"]["vencido"] and not metas["fecha"]["vencido"]


def test_solo_los_proyectos_en_foco_y_el_de_la_pregunta_delante(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for scope, hz in (("a", "semana"), ("b", "mes"), ("c", "semana")):
        _cambiar(store, f"g-{scope}", 1, scope=scope, title=scope, horizon=hz)
    store.set("config", "main", {"focus": ["a", "b"]}, None)
    foto = objetivos_foto.foto(store, HOY, {}, primero="b")
    assert foto is not None
    assert [p["id"] for p in foto["proyectos"]] == ["b", "a"]  # «b» solo tiene objetivos de mes


def test_solo_la_lleva_la_pregunta_que_la_pide(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    _semana(store, "g", 1)
    pide = {"scope": "web", "questions": [{"question": "¿Seguimos?", "objetivos": True}]}
    otra = {"scope": "web", "questions": [{"question": "¿Azul?"}]}
    r = objetivos_foto.poner(store, {"preguntas_chat": [pide, otra]}, HOY, {})["preguntas_chat"]
    assert r[0]["objetivos"]["proyectos"][0]["metas"][0]["titulo"] == "g"
    assert r[1] == otra


def test_un_cambio_largo_a_la_vez_no_tapa_el_logro(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    _semana(store, "g", 30, detail="a" * 300)
    _cambiar(store, "g", 1, status="logrado", detail="b" * 300)
    assert objetivos_foto.foto(store, HOY, {}) is None  # lo cumplido no sale con lo que falta
    [carta] = objetivos_foto.cumplidos(store, None, HOY)
    assert carta["title"] == "g" and carta["since"].startswith("2026-03-09")


def test_lo_nuevo_se_reconoce_aunque_se_apuntara_en_ingles(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    i18n.fijar("en")
    _semana(store, "g", 1)
    for idioma in ("en", "es"):  # también si después se cambia de idioma
        i18n.fijar(idioma)
        foto = objetivos_foto.foto(store, HOY, {})
        assert foto is not None
        assert foto["proyectos"][0]["metas"][0]["cambio"] == "nuevo"


def test_al_desplegar_un_objetivo_sale_su_detalle_y_solo_lo_que_hay(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    _cambiar(store, "mes", 30, scope="web", title="Vivir de la tienda", horizon="mes")
    kpi = {"value": 3, "target": 10, "unit": "ventas"}
    _semana(store, "ventas", 30, short="Vender", parent="mes", kpi=kpi)
    _semana(store, "vacio", 30)
    for tid, estado in (("T-1", "frontier"), ("T-2", "running"), ("T-3", "done")):
        tarea = {"title": f"Paso {tid}", "scope": "web", "status": estado, "goal": "ventas"}
        store.set("tasks", tid, tarea, None)
    foto = objetivos_foto.foto(store, HOY, {})
    assert foto is not None
    metas = {m["id"]: m["detalle"] for m in foto["proyectos"][0]["metas"]}
    assert metas["ventas"] == {
        "entero": "ventas",
        "medida": "3 de 10 ventas",
        "tareas": ["Paso T-2", "Paso T-1"],  # lo que está en marcha, primero; lo hecho no sale
        "sirve": "Vivir de la tienda",
    }
    assert metas["vacio"] == {}


def test_lo_cumplido_sale_una_vez_por_proyecto_y_no_vuelve_al_verlo(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    kpi = {"value": 3, "target": 10, "unit": "ventas"}
    for gid in ("tareas", "a-medias", "logrado", "viejo"):
        _semana(store, gid, 30)
    _semana(store, "cifra", 30, kpi=kpi)
    _cambiar(store, "logrado", 2, status="logrado")
    _cambiar(store, "viejo", 20, status="logrado")  # hace más de una semana: ya no es noticia
    for n, (gid, estado) in enumerate(
        (("tareas", "done"), ("a-medias", "done"), ("a-medias", "frontier"), ("cifra", "done"))
    ):
        tarea = {"title": "T", "scope": "web", "status": estado, "goal": gid}
        store.set("tasks", f"T-{n}", {**tarea, "doneAt": "2026-03-10T08:00:00Z"}, None)

    foto = objetivos_foto.foto(store, HOY, {})
    assert foto is not None
    quedan = {m["id"]: m.get("pct") for m in foto["proyectos"][0]["metas"]}
    assert quedan == {"a-medias": None, "cifra": 30}  # con sus tareas hechas, manda su cifra
    [carta] = objetivos_foto.cumplidos(store, None, HOY)
    assert [m["id"] for m in carta["metas"]] == ["tareas", "logrado"]  # lo último, primero
    assert objetivos_foto.cumplidos(store, "otro", HOY) == []

    bandeja.descartar(store, "l:tareas", ahora=HOY)
    [queda] = objetivos_foto.cumplidos(store, None, HOY)
    assert [m["id"] for m in queda["metas"]] == ["logrado"] and queda["key"] != carta["key"]
    bandeja.descartar(store, "l:logrado", ahora=HOY)
    assert objetivos_foto.cumplidos(store, None, HOY) == []
