"""El «recorrido» en un navegador real: la carta del Feed con su tira y su botón, el documento en el
visor (con sus capturas ampliables dentro del marco aislado) y la tarjeta del chat.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    png,
    requiere_playwright,
    servidor,
)

from bandeja import visuales
from bandeja.extensiones import Registro
from bandeja.hilo import Pasos
from bandeja.mazo_ext import extension
from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = requiere_playwright


def sembrar(store: Store, tmp: Path, entrada: dict[str, Any]) -> None:
    """Una conversación cuyo último turno enseñó `entrada`, guardada como lo hace un run."""
    alm = Visuales(tmp / "v", (tmp,))
    respuesta = visuales.respuesta(alm.guardar(entrada))
    pasos = Pasos(str(tmp))
    pasos.herramienta({"id": "t1", "name": visuales.NOMBRE_COMPLETO, "input": entrada})
    pasos.resultado({"tool_use_id": "t1", "content": respuesta})
    at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    sesion = {"scope": "demo", "title": "Primera vez", "createdAt": at, "usuarioAt": at}
    store.set("sessions", "s1", {**sesion, "lastRun": {"id": "r1", "endedAt": at}}, None)
    run = {"session": "s1", "status": "done", "prompt": "Enséñalo", "createdAt": at}
    store.set("runs", "r1", {**run, "endedAt": at, "steps": pasos.lista()}, None)


def test_recorrido_en_el_feed_en_el_visor_y_en_el_chat(tmp_path: Path) -> None:
    moviles, ordenador = [], []
    for i in range(6):
        png(tmp_path / f"m{i}.png", i % 5, 195, 422)
        moviles.append({"imagen": str(tmp_path / f"m{i}.png"), "titulo": f"Pantalla {i + 1}"})
    for i in range(3):
        png(tmp_path / f"o{i}.png", i, 640, 400)
        ordenador.append({"imagen": str(tmp_path / f"o{i}.png"), "titulo": f"Ventana {i + 1}"})
    entrada = {
        "titulo": "La primera vez",
        "para": "mirar",
        "recorrido": {
            "resumen": {"columnas": ["Desde", "Hace", "Acaba"], "filas": [["Móvil", "a", "b"]]},
            "partes": [
                {"titulo": "En el móvil", "pasos": moviles},
                {"titulo": "En el ordenador", "pasos": ordenador},
            ],
            "cierre": {"titulo": "Qué falta", "puntos": ["Nada"]},
        },
    }
    store = Store(tmp_path / "t.db")
    sembrar(store, tmp_path, entrada)

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("recorrido_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    for nombre, v in res["vistas"].items():
        movil = not nombre.startswith("1280")
        assert v["cartas"] == 1 and v["marcosEnElPost"] == 0, nombre
        assert v["etiqueta"] == "Recorrido" and v["cuenta"] == "9 pasos · 2 partes", nombre
        assert v["tira"] == 4 and v["cortada"] and v["alto"] <= 0.9, nombre
        assert v["sobraFeed"] <= 0 and v["sobraDoc"] <= 0 and v["sobraChat"] <= 0, nombre
        assert (v["titulo"], v["pasos"], v["porFila"]) == ("La primera vez", 9, 2 if movil else 4)
        assert v["grande"] and v["vuelve"] and v["historial"] == 0 and v["atrasCierra"], nombre
        assert v["chat"] == {"marcos": 0, "sueltas": 1, "cuenta": "9 pasos · 2 partes"}, nombre
