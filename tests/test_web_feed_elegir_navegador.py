"""Elegir una imagen entre varias es una publicación (carrusel y A, B, C, D), no una por imagen con
su pulgar; dos temas distintos siguen siendo dos. Playwright para Node (`PLAYWRIGHT_NODE`)."""

from datetime import UTC, datetime
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_cuatro_logos_son_una_publicacion_y_elegir_uno_descarta_los_demas(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def imagen(letra: str, titulo: str, origen: str = "generada") -> dict[str, str]:
        ficha = {"clase": "imagen", "id": letra * 32, "titulo": titulo, "origen": origen}
        return {**ficha, "para": "mirar"}

    logos = [imagen(x, f"Logo de la tienda ({i}/4)") for i, x in enumerate("abcd", 1)]
    pasos = {
        "s1": [
            {"visual": imagen("e", "La portada nueva", "captura")},
            {"visual": imagen("f", "Las ventas de la semana", "captura")},
            {"visuales": logos},
        ],
        "s2": [{"visuales": [imagen(x, f"Cartel ({i}/2)") for i, x in enumerate("89", 1)]}],
    }
    for sid, suyos in pasos.items():
        run = {"session": sid, "status": "done", "endedAt": at, "steps": suyos}
        store.set("runs", f"p{sid}", run, None)
        ultimo = {"id": f"p{sid}", "status": "done", "endedAt": at}
        sesion = {"scope": "demo", "title": "Tienda", "createdAt": at, "lastRun": ultimo}
        store.set("sessions", sid, sesion, None)

    runner = RunnerFalso(store)
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, runner, registro=registro) as url:
        res = guion("feed_elegir_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    assert sorted(res["titulos"]) == [
        "Cartel: ¿cuál eliges?",
        "La portada nueva",
        "Las ventas de la semana",
        "Logo de la tienda: ¿cuál eliges?",
    ]
    letras = [f"Opción {x}" for x in "ABCD"]
    assert res["carrusel"] == letras
    assert res["botones"] == ["A", "B", "C", "D"] and res["enUnaFila"]
    assert res["pulgares"] == [0, 2]  # ninguno al elegir; en un tema suelto, los de siempre
    assert res["ampliada"] == letras  # a pantalla completa también están las cuatro
    assert "Logo de la tienda: ¿cuál eliges?" not in res["quedan"]
    (elegir, comentar) = res["envios"]
    assert elegir["respondeA"] == "elige-" + "a" * 32
    assert elegir["respuestas"][0]["elegidas"] == ["Opción C"]
    assert comentar["respuestas"][0]["otra"] == "El segundo, pero en verde"
    # a Claude le llega cuál es, y las otras tres quedan descartadas sin tocarlas
    assert f"Elegida: Opción C (visual {'c' * 32})" in runner.prompts[0]
    assert f"Opción B (visual {'9' * 32})" in runner.prompts[1]
    assert "Elegida" not in runner.prompts[1]
    veredictos = {d["id"][0]: d["data"]["tipo"] for d in store.list("veredictos")}
    assert veredictos == {"a": "descartar", "b": "descartar", "c": "esta", "d": "descartar"}
