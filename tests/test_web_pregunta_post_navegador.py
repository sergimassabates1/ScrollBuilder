"""Las preguntas del hilo del chat son el mismo post que en el Feed, en un navegador real.

Pregunta, permiso, varias seguidas y «Acción en tu PC». Playwright para Node; sin él, se salta."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import pedir_permiso
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright

POR_QUE = "Cambia lo que paga cada cliente y no se puede deshacer sin avisarles."


def _q(header: str, **extra: Any) -> dict[str, Any]:
    return {
        "question": f"¿Qué hacemos con {header}?",
        "header": header,
        "multiSelect": False,
        "options": [
            {"label": "Subirlo ahora (Recomendada)", "description": "Más margen desde enero."},
            {"label": "Esperar a marzo", "description": "Sin quejas en Navidad."},
        ],
        **extra,
    }


def test_toda_pregunta_del_hilo_es_un_post(tmp_path: Path) -> None:
    contexto = {
        "por_que": {"tipo": "estrategia", "texto": POR_QUE},
        "desbloquea": "La página de precios",
        "si_no": "Se queda como está.",
    }
    permiso = pedir_permiso.pregunta(
        {
            "accion": "Publicar en Cloudflare la versión del servidor que suma las estrellas",
            "herramienta": "Bash",
            "regla": "Bash(npx --yes wrangler deploy)",
            "por_que": "El servidor actual no entiende las estrellas.",
            "si_no": "Las estrellas no suman.",
        }
    )
    pc = {
        **_q("Tu PC", **contexto),
        "question": "Reinicia el servicio",
        "bloqueoPc": True,
        "pasos": [{"texto": "En una terminal", "comando": "sudo systemctl restart x"}],
        "options": [{"label": "Hecho"}, {"label": "Ahora no"}],
    }
    casos = {
        "simple": [_q("Precio")],
        "contexto": [_q("Precio", **contexto)],
        "varias": [_q("Kit"), _q("Plazo", **contexto)],
        "pc": [pc],
        "permiso": [permiso],
    }
    store = Store(tmp_path / "t.db")
    store.set("sessions", "sa", {"scope": "demo", "title": "Charla", "owner": "ana"}, None)
    for i, (caso, preguntas) in enumerate(casos.items()):
        paso = {
            "type": "tool",
            "id": f"t-{caso}",
            "name": "mcp__bandeja__preguntar",
            "input": {},
            "output": "ok",
            "pregunta": preguntas,
        }
        run = {
            "session": "sa",
            "status": "done",
            "prompt": caso,
            "steps": [paso],
            "createdAt": f"2026-01-01T10:0{i}:00.000Z",
        }
        store.set("runs", f"r{i}", run, None)
    # Un Sí / No abierto en su propia conversación.
    sino = {**_q("Aviso"), "options": [{"label": "Sí"}, {"label": "No"}]}
    store.set("sessions", "sc", {"scope": "demo", "title": "Sí o no", "owner": "ana"}, None)
    corrida = {"session": "sc", "status": "done", "prompt": "x", "steps": []}
    corrida["createdAt"] = "2026-01-01T10:00:00.000Z"
    corrida["steps"] = [{**paso, "id": "t-sino", "pregunta": [sino]}]
    store.set("runs", "rc", corrida, None)
    # Otra conversación con una pregunta de opciones aún por contestar.
    store.set("sessions", "sb", {"scope": "demo", "title": "Otra", "owner": "ana"}, None)
    run = {
        "session": "sb",
        "status": "done",
        "prompt": "hola",
        "createdAt": "2026-01-01T10:00:00.000Z",
        "steps": [{**paso, "id": "t-abierta", "pregunta": casos["contexto"]}],
    }
    store.set("runs", "rb", run, None)
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res: dict[str, Any] = guion(
            "pregunta_post_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["errores"] == []
    assert res["posts"] == [True] * len(casos)  # ninguna con la tarjeta antigua
    assert res["antiguo"] == 0
    assert res["tipos"] == ["Pregunta", "Pregunta", "Pregunta", "Acción en tu PC", "Sí / No"]
    assert res["texto"] == POR_QUE
    assert res["detalle"] == [True, False]  # corto: cabe entero en su lámina, sin «Ver más»
    assert res["pildoras"] == ["Sí, esta vez", "Sí, siempre", "No"]
    assert res["enviar"] == [False, True]  # llega al elegir
    assert res["comentar"] is True
    assert res["desborda"] == {"390": [], "1280": []}
    assert res["enviado"]["respondeA"] == "t-permiso"
    assert res["enviado"]["respuestas"][0]["elegidas"] == ["Sí, esta vez"]
    assert res["respondida"] == "respondida"
    assert res["enviarALaVista"] is True  # al elegir, «Enviar» no queda bajo el pliegue
    assert res["abierta"] == {"letras": ["A", "B"], "equipo": True, "elegida": [True, False]}
    assert res["nota"] == [True, True]  # lo escrito se ve aunque luego decida el equipo
    assert res["salto"] == 0  # salir de un campo de texto no mueve el hilo
    assert res["sino"] == {"pildoras": 2, "equipo": True, "alto": True}
