"""En una instalación limpia: un encargo terminado sale como carta «Resultado» y se acepta o se manda
rehacer, «no me lo preguntes» deja un aprendizaje y un recordatorio con opciones se decide en la carta.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import aprendizajes, recordatorios
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = requiere_playwright


SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360">'
    '<rect width="640" height="360" fill="#fff"/>'
    '<text x="32" y="56" font-family="Inter,sans-serif" font-size="28">Ventas del mes</text>'
    '<g fill="#5e6ad2"><rect x="60" y="200" width="100" height="120"/>'
    '<rect x="220" y="150" width="100" height="170"/><rect x="380" y="90" width="100" height="230"/>'
    "</g></svg>"
)


def _iso(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_resultado_regla_y_decision_desde_el_feed(tmp_path: Path, idioma: str) -> None:
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC)
    store.set("config", "feed_resultados", {"desde": _iso(ahora - timedelta(days=1))}, None)
    cfg = config(tmp_path).model_copy(update={"idioma": idioma})
    dibujo = tmp_path / "ventas.svg"
    dibujo.write_text(SVG, encoding="utf-8")
    captura = Visuales(cfg.visuales, [tmp_path]).guardar(
        {"ruta": str(dibujo), "titulo": "Ventas del mes", "para": "prueba", "origen": "dibujo"}
    )
    for tid, titulo in (("PRJ-1", "Informe de ventas"), ("PRJ-2", "Guía de inicio")):
        entrega = {
            "at": _iso(ahora - timedelta(minutes=5 if tid == "PRJ-1" else 1)),
            "done": ["Listo, con las cifras del mes y un gráfico."],
            "check": {"evidence": "https://ejemplo.invalid/informe"},
        }
        tarea = {"scope": "demo", "status": "done", "title": titulo, "pedida": entrega["at"]}
        if tid == "PRJ-1":
            entrega["visuales"] = [captura["id"]]
            tarea["pedido"] = "quiero ver las ventas del mes de un vistazo"
        store.set("tasks", tid, {**tarea, "deliverable": entrega}, None)
    ayer = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    rid, datos = recordatorios.nuevo(
        store,
        titulo="Elegir proveedor",
        cuando=ayer,
        scope="demo",
        pregunta="¿Con cuál seguimos?",
        opciones=["El actual", "El nuevo"],
        recomendada="El nuevo",
    )
    store.set("tasks", rid, datos, None)
    pregunta = {
        "to": "yo",
        "text": "¿De qué color va el botón principal?",
        "options": ["Azul", "Verde"],
        "at": _iso(ahora),
    }
    tarea = {"scope": "demo", "status": "blocked-question", "title": "Color del botón principal"}
    store.set("tasks", "PRJ-3", {**tarea, "question": pregunta}, None)

    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("feed_resultado_navegador.js", url, carpeta_capturas(tmp_path), extra=[idioma])

    assert res["errores"] == []
    assert [res[k] for k in ("aceptar", "rehacer", "decidir", "regla", "contesta")] == [200] * 5
    assert max(res["alturas"]) <= 0.9
    assert "de un vistazo" in res["texto"] and "cifras del mes" not in res["texto"]
    assert "cifras del mes" in res["mas"]
    assert res["probar"] == ("Test" if idioma == "en" else "Probar")
    assert ("RESULT" in res["texto"].upper()) and ("Accept" in res["texto"]) == (idioma == "en")
    aceptada, rehecha = (store.get("tasks", i)["data"] for i in ("PRJ-1", "PRJ-2"))
    assert aceptada["veredicto"]["accion"] == "aceptar"
    assert (rehecha["status"], rehecha["veredicto"]["accion"]) == ("frontier", "rehacer")
    decidido = store.get("tasks", rid)["data"]
    assert decidido["recordatorio"]["respuesta"]["eleccion"] == "El nuevo"
    (aprendido,) = aprendizajes.listar(store)
    assert (
        "botón principal" in aprendido["data"]["texto"]
        and "Siempre azul" in aprendido["data"]["texto"]
    )


def test_lo_que_se_tuerce_no_pierde_nada(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC)
    store.set("config", "feed_resultados", {"desde": _iso(ahora - timedelta(days=1))}, None)
    entrega = {"at": _iso(ahora), "done": ["Listo"]}
    tarea = {
        "scope": "demo",
        "status": "done",
        "title": "Informe de ventas",
        "pedida": entrega["at"],
    }
    store.set("tasks", "PRJ-1", {**tarea, "deliverable": entrega}, None)
    raro = {"recordarEl": "2026-01-01", "pregunta": {"text": "¿Sin opciones?"}}
    store.set(
        "tasks",
        "PRJ-2",
        {
            "scope": "demo",
            "kind": "recordatorio",
            "owner": "yo",
            "status": "frontier",
            "title": "Recordatorio raro",
            "recordatorio": raro,
        },
        None,
    )
    pregunta = {"to": "yo", "text": "¿De qué color va?", "options": ["Azul", "Verde"]}
    tarea = {"scope": "demo", "status": "blocked-question", "title": "Color del botón principal"}
    store.set("tasks", "PRJ-3", {**tarea, "question": {**pregunta, "at": _iso(ahora)}}, None)

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("feed_resultado_fallos_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    assert res["malEscrito"] == 1
    assert res["menu"] == ["Ir a la conversación", "No lo vi", "Abandonar encargo"]
    assert res["borrador"] == ["Falta el gráfico"]
    assert res["antes"] == []
    assert sorted(res["alIrse"]) == ["/api/aprendizajes", "/api/tareas/PRJ-3/tu-decides"]


def test_la_regla_de_un_grupo_que_crece_no_se_pierde(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    at = _iso(datetime.now(UTC))
    colores = {"question": "¿De qué color va el botón?", "header": "Color"}
    talla = {"question": "¿Qué tamaño de letra usamos?", "header": "Talla"}
    opciones = [{"label": "Uno"}, {"label": "Dos"}]
    preguntas = [{**q, "options": opciones} for q in (colores, talla)]
    store.set("sessions", "s1", {"scope": "demo", "title": "Página", "createdAt": at}, None)
    paso = {"id": "t1", "pregunta": preguntas}
    store.set("runs", "r1", {"session": "s1", "status": "done", "steps": [paso]}, None)
    pendiente = {"run": "r1", "tool": "t1", "at": at}
    store.update("sessions", "s1", {"preguntaPendiente": pendiente}, 1)

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        carpeta = carpeta_capturas(tmp_path)
        (carpeta / "marcada").unlink(missing_ok=True)

        def otra_pregunta() -> None:
            # con la regla ya marcada, la conversación deja otra pregunta
            for _ in range(300):
                if (carpeta / "marcada").exists():
                    break
                time.sleep(0.1)
            run = store.get("runs", "r1")
            nuevo = {
                "id": "t2",
                "pregunta": [{**colores, "question": "¿Y el pie?", "options": opciones}],
            }
            store.update("runs", "r1", {"steps": [paso, nuevo]}, run["version"])
            sesion = store.get("sessions", "s1")
            pend = {"run": "r1", "tool": "t2", "tambien": ["t1"], "at": at}
            store.update("sessions", "s1", {"preguntaPendiente": pend}, sesion["version"])

        hilo = threading.Thread(target=otra_pregunta, daemon=True)
        hilo.start()
        res = guion("feed_regla_grupo_navegador.js", url, carpeta)
        hilo.join(40)

    assert res["foco"] is True and res["atras"] is True
    assert res["regla"] == 200
    (aprendido,) = aprendizajes.listar(store)
    assert "color va el botón" in aprendido["data"]["texto"]
