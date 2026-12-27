"""Comentar en el Feed no pierde lo escrito ni lo dictado, en un navegador real y con un dictado de mentira.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_nada_de_lo_escrito_se_pierde(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC)

    def iso(d: datetime) -> str:
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")

    store.set("config", "feed_resultados", {"desde": iso(ahora - timedelta(days=1))}, None)
    hecho = {
        "at": iso(ahora - timedelta(minutes=5)),
        "done": ["Listo."],
        "check": {"evidence": "https://ejemplo.invalid/i"},
    }
    informe = {"scope": "demo", "status": "done", "title": "Informe de ventas"}
    store.set("tasks", "PRJ-1", {**informe, "pedida": hecho["at"], "deliverable": hecho}, None)
    pregunta = {"to": "yo", "text": "¿Qué color?", "options": ["Azul", "Verde"], "at": iso(ahora)}
    tarea = {"scope": "demo", "status": "blocked-question", "title": "Color", "question": pregunta}
    store.set("tasks", "PRJ-2", tarea, None)
    otra = {**tarea, "title": "Tamaño", "question": {**pregunta, "text": "¿Qué tamaño?"}}
    store.set("tasks", "PRJ-3", otra, None)
    for n in ("uno", "dos", "tres"):
        aviso = {"question": f"Aviso {n}.", "header": "Aviso", "informativo": True}
        store.set("sessions", n, {"scope": "demo", "title": n, "createdAt": iso(ahora)}, None)
        pasos = [{"id": f"t-{n}", "pregunta": [aviso]}]
        store.set("runs", f"r-{n}", {"session": n, "status": "done", "steps": pasos}, None)
        pendiente = {"run": f"r-{n}", "tool": f"t-{n}", "at": iso(ahora)}
        store.update("sessions", n, {"preguntaPendiente": pendiente}, 1)

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("feed_comentar_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)

    assert res["errores"] == []
    assert res["cerrado"] == "Escrito dictado"
    # vuelve el mismo cuadro: el final ni duplica ni pisa lo escrito
    assert res["reabierto"] == "Otra dictado y más"
    assert res["boton"] == "Enviar y cerrar" and res["visto"]
    assert res["like"] == ["like", "Comentario dos"]
    assert res["pronto"] == {"aviso": 1, "sigue": 1, "pulgar": "false", "envios": [True]}
    assert res["cambio"] and res["entrega"] == "Falta el gráfico"
    assert res["foto"] == ["Con foto dictado", 1]
    assert res["aMedias"]["envios"] == 0 and "guardado" in res["aMedias"]["aviso"]
