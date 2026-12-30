"""Una pregunta sobre los objetivos enseña cómo quedan, y «Ver más» es la misma lámina en todas las tarjetas.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext, objetivos_cambiar, objetivos_ext
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright

LARGO = "Medimos la instalación en tres equipos y tarda más de lo que queríamos. "


def _objetivo(store: Store, gid: str, dias: int, **datos: Any) -> None:
    doc = store.get("goals", gid)
    objetivos_cambiar.cambiar(
        store,
        gid,
        datos,
        by="yo",
        motivo="prueba",
        origen="persona",
        ahora=datetime.now(UTC) - timedelta(days=dias),
        if_version=doc["version"] if doc else None,
    )


def _pregunta(texto: str, **extra: Any) -> dict[str, Any]:
    return {
        "question": texto,
        "header": "Objetivos",
        "multiSelect": False,
        "por_que": {"tipo": "estrategia", "texto": "Es una meta tuya."},
        "desbloquea": LARGO * 3,
        "si_no": "Nada se rompe: sigue como está.",
        "options": [
            {"label": "Cerrarlo (Recomendada)", "description": "El trabajo pasa al otro."},
            {"label": "Seguir dos semanas", "description": "Se vuelve a medir."},
        ],
        **extra,
    }


def _pendiente(store: Store, sid: str, preguntas: list[dict[str, Any]], at: datetime) -> None:
    cuando = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    store.set("sessions", sid, {"scope": "demo", "title": sid, "createdAt": cuando}, None)
    paso = {
        "type": "tool",
        "id": f"t-{sid}",
        "name": "mcp__bandeja__preguntar",
        "input": {},
        "output": "ok",
        "pregunta": preguntas,
    }
    run = {"session": sid, "status": "done", "prompt": "x", "createdAt": cuando}
    store.set("runs", f"r-{sid}", {**run, "steps": [paso]}, None)
    pendiente = {"run": f"r-{sid}", "tool": f"t-{sid}", "at": cuando}
    store.update("sessions", sid, {"preguntaPendiente": pendiente}, 1)


def test_los_objetivos_se_ven_y_ver_mas_es_igual_en_todas(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    dentro = (datetime.now() + timedelta(days=9)).strftime("%Y-%m-%d")
    base = {"scope": "demo", "horizon": "semana"}
    for k, titulo in enumerate(("Publicar la web", "Que se vea premium", "Primeros usuarios")):
        _objetivo(store, f"g{k}", 30, title=titulo, order=k, **base)
    _objetivo(store, "g3", 1, title="Medir las visitas", order=4, **base)
    _objetivo(store, "g4", 30, title="Elegir el nombre", order=5, **base)
    _objetivo(store, "g2", 1, due=dentro)
    for n in range(10):
        tarea = {"title": f"Tarea {n}", "scope": "demo", "status": "done" if n < 8 else "frontier"}
        store.set("tasks", f"T-{n}", {**tarea, "owner": "claude", "goal": f"g{n % 2}"}, None)
    casos = {
        "s1": [_pregunta("¿Cerramos la meta?", objetivos=True), _pregunta("¿Juntamos las dos?")],
        "s2": [_pregunta("¿Qué color?"), _pregunta("¿Qué tamaño?")],
        "s3": [_pregunta("¿Qué precio ponemos?")],
    }
    at = datetime.now(UTC)
    for n, (sid, preguntas) in enumerate(casos.items()):
        _pendiente(store, sid, preguntas, at - timedelta(minutes=9 - n))

    cfg = config(tmp_path)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res: dict[str, Any] = guion(
            "feed_objetivos_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )

    assert res["errores"] == []
    assert res["fotos"] == 1  # solo la lleva la pregunta que la pide, y una vez por grupo
    assert res["plegada"] == ["Primeros usuarios", "Medir las visitas", "Publicar la web"]
    assert res["cambios"][1:] == ["Nuevo"] and res["cambios"][0].startswith("Hasta el")
    assert res["abierta"] == 5 and res["texto_boton"] == "Ver menos"
    # la lámina suelta, la del grupo y la del chat son la misma pieza: mismo fondo, borde y enlace
    assert len(res["estilos"]) == 1, res["estilos"]
    assert res["sueltos"] == 0  # ningún detalle fuera de su lámina
    assert res["estrellas"] == 5
    assert res["desborda"] is False


def test_con_varios_proyectos_la_decision_sigue_a_la_vista(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for p in range(4):
        for k in range(4):
            datos = {"scope": f"p{p}", "horizon": "semana", "title": f"Objetivo {k} del {p}"}
            if (p, k) == (3, 1):
                datos["due"] = "2026-01-02"
            _objetivo(store, f"g{p}{k}", 30 if k else 1, order=k, **datos)
            tarea = {"title": "T", "scope": f"p{p}", "status": "frontier", "goal": f"g{p}{k}"}
            store.set("tasks", f"T-{p}{k}", tarea, None)
            store.set("tasks", f"U-{p}{k}", tarea, None)
    preguntas = [_pregunta("¿Cerramos la meta?", objetivos=True)]
    _pendiente(store, "s1", preguntas, datetime.now(UTC) - timedelta(minutes=9))
    out = carpeta_capturas(tmp_path)
    marca = out / "varios-abierta.marca"
    marca.unlink(missing_ok=True)

    def cerrar_una() -> None:
        for _ in range(300):
            if marca.exists():
                doc = store.get("tasks", "T-00")
                assert doc is not None
                store.set("tasks", "T-00", {**doc["data"], "status": "done"}, doc["version"])
                return
            time.sleep(0.1)

    cfg = config(tmp_path)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    hilo = threading.Thread(target=cerrar_una, daemon=True)
    hilo.start()
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res: dict[str, Any] = guion("feed_objetivos_varios_navegador.js", url, out, timeout=120)
    assert res["errores"] == []
    assert res["lineas"] == 3 and res["metas_plegada"] == 0
    assert res["alto_foto"] <= 340
    # «Ver más» añade proyectos, todos plegados; cada uno se abre por su cuenta
    assert res["boton"] == "Ver 1 proyecto más"
    assert res["tras_ver_mas"] == {"lineas": 4, "metas": 0}
    assert res["metas_de_uno"] == [f"Objetivo {k} del 0" for k in range(4)]
    assert res["opciones_a_la_vista"], res  # se puede contestar sin bajar
    # cerrar una tarea cambia el anillo y no pliega lo que se está leyendo ni quita el foco
    assert res["tras_cambio"] == {"abierta": True, "post": False, "foco": True}
    assert res["chat"] == 1 and res["chat_recargado"] == 1
    assert res["vencidos"] == 1  # lo vencido se dice con palabras, no solo con el color


def test_cada_objetivo_se_despliega_y_se_comenta_con_la_respuesta_o_solo(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    base = {"scope": "demo", "horizon": "semana"}
    dentro = (datetime.now() + timedelta(days=9)).strftime("%Y-%m-%d")
    kpi = {"value": 3, "target": 10, "unit": "ventas"}
    _objetivo(store, "g0", 30, title="Publicar la web", order=0, **base)
    _objetivo(store, "g1", 30, title="Que se vea bien", order=1, **base)
    _objetivo(store, "g2", 30, title="Medir las visitas", order=2, **base)
    _objetivo(store, "g3", 30, title="Primeras ventas", order=3, due=dentro, kpi=kpi, **base)
    for n in range(4):
        estado = "done" if n == 0 else "frontier"
        tarea = {"title": f"Paso {n}", "scope": "demo", "status": estado, "goal": "g3"}
        store.set("tasks", f"T-{n}", tarea, None)
    at = datetime.now(UTC)
    for n, sid in enumerate(("s1", "s2", "s3")):
        _pendiente(store, sid, [_pregunta(f"¿Seguimos {n}?", objetivos=True)], at)
    aviso = {"question": "Así quedan", "header": "Aviso", "multiSelect": False}
    _pendiente(store, "s4", [{**aviso, "informativo": True, "objetivos": True}], at)
    cfg = config(tmp_path)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        guion_js = "feed_objetivos_comentar_navegador.js"
        res: dict[str, Any] = guion(guion_js, url, carpeta_capturas(tmp_path), timeout=120)
    assert res["errores"] == []
    for dato in ("3 de 10 ventas", "1 de 4 hechas", "Paso 1"):
        assert dato in res["detalle"]
    assert res["pie_vacio"] is False and res["comentado"] is True
    assert res["foco"] is True and res["desborda"] is False
    assert res["boton"] == "Enviar 1 comentario"
    assert res["solapa_abierta"] is False and res["solapa"] is False  # las opciones se tocan
    feed, del_aviso, solo, con = (m["respuestas"][0] for m in res["mensajes"])
    assert feed["elegidas"] == ["Cerrarlo"]
    assert "«Primeras ventas»: Mejor 5 ventas que 10" in feed["nota"]
    assert res["aviso_sigue"] is True
    assert "En general, bien" in del_aviso["otra"] and "Del aviso" in del_aviso["otra"]
    assert solo["elegidas"] == [] and "«Publicar la web»: Comentario 1" in solo["otra"]
    assert con["elegidas"] == ["Cerrarlo"] and "Comentario 2" in con["nota"]


def test_lo_cumplido_tiene_su_publicacion_y_se_va_al_verla(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    base = {"scope": "demo", "horizon": "semana"}
    for k, titulo in enumerate(("Publicar la web", "Elegir el nombre", "Primeras ventas")):
        _objetivo(store, f"g{k}", 30, title=titulo, order=k, **base)
        estado = "done" if k < 2 else "frontier"
        tarea = {"title": f"Paso {k}", "scope": "demo", "status": estado, "goal": f"g{k}"}
        hecho = datetime.now(UTC) - timedelta(hours=k + 1)
        fin = {"doneAt": hecho.strftime("%Y-%m-%dT%H:%M:%SZ")} if k < 2 else {}
        store.set("tasks", f"T-{k}", {**tarea, **fin}, None)
    _pendiente(store, "s1", [_pregunta("¿Seguimos?", objetivos=True)], datetime.now(UTC))
    cfg = config(tmp_path)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        guion_js = "feed_objetivos_cumplidos_navegador.js"
        res: dict[str, Any] = guion(guion_js, url, carpeta_capturas(tmp_path), timeout=120)
    assert res["errores"] == []
    assert res["en_pregunta"] == ["Primeras ventas"]
    assert res["titulo"] == "2 objetivos cumplidos"
    assert res["cumplidos"] == ["Publicar la web", "Elegir el nombre"]
    # es para leer: de las tres publicaciones, solo cuentan como decisión las otras dos
    assert len(res["tipos"]) == 3 and res["decisiones"] == "· 2 decisiones", res["tipos"]
    assert res["deshecha"] is True and res["tras_recargar"] == 0
    vistos = {d["id"] for d in store.list("mazo") if d["data"].get("estado") == "descartada"}
    assert {"l:g0", "l:g1"} <= vistos
