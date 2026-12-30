"""La ficha de una tarea se entiende de un vistazo y su prioridad la cambia siempre la persona.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import objetivos_ext
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_la_ficha_ensena_lo_principal_y_pliega_lo_demas(tmp_path: Path, ancho: int) -> None:
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC)
    at = (ahora - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    vence = (ahora + timedelta(days=9)).date().isoformat()
    store.set("scopes", "demo", {"name": "Panadería", "type": "company", "color": "#e0912f"}, None)
    store.set("roles", "demo-cto", {"name": "CTO", "scope": "demo"}, None)
    meta = {"scope": "demo", "title": "Conseguir los 10 primeros encargos por internet"}
    store.set("goals", "g1", {**meta, "horizon": "mes", "status": "activo"}, None)
    desc = (
        "Página `/encargos` con el catálogo del día, cantidad y hora de recogida.\n\n"
        "## Alcance\n- Formulario con validación en servidor.\n- Pago con tarjeta en modo prueba.\n"
        "- Correo de confirmación.\n\n## Fuera\n- Reparto a domicilio.\n- Cuentas de cliente."
    )
    entrega = {
        "at": at,
        "by": "demo-cto",
        "verdict": "cumple",
        "done": [
            "El catálogo se lee de la hoja de cálculo cada mañana",
            "Avisa si falta un precio",
        ],
        "notDone": ["Fotos de cada pan"],
        "check": {"oracle": "Sale el pan de hoy", "result": "pasa", "how": "Tres días seguidos"},
    }
    base = {"scope": "demo", "owner": "demo-cto", "kind": "build", "goal": "g1", "updatedAt": at}
    for tid, t in {
        "PAN-12": {
            "title": "Página para encargar pan por internet",
            "resumen": "Que cualquiera pueda encargar el pan desde el móvil y recogerlo sin cola.",
            "desc": desc,
            "status": "running",
            "priority": 2,
            "due": vence,
            "oracle": "Un encargo de prueba llega al correo y sale en la lista del día.",
            "blockedBy": ["PAN-20"],
            "epic": "PAN-11",
            "prompt": "Construye la página de encargos.",
            "noctx": True,
            "lane": {"by": "demo-cto", "beatAt": at, "note": "Probando el pago con tarjeta"},
            "lastAction": {"at": at, "by": "demo-cto", "summary": "Formulario terminado"},
        },
        "PAN-11": {"title": "Elegir qué se vende por internet", "status": "frontier"},
        "PAN-20": {
            "title": "Catálogo del día",
            "desc": desc,
            "status": "done",
            "priority": 3,
            "doneOn": ahora.date().isoformat(),
            "deliverable": entrega,
            "cost": {"byModel": {"sonnet": {"input": 9000, "output": 4000}}, "wallSeconds": 1500},
        },
        "PAN-30": {
            "title": "Llamar al proveedor de harina",
            "owner": "yo",
            "desc": "Preguntar el precio de la integral.",
            "status": "frontier",
            "priority": 2,
            "due": vence,
        },
    }.items():
        store.set("tasks", tid, {**base, **t}, None)
    cfg = config(tmp_path)
    registro = Registro([objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro, cfg=cfg) as url:
        res = guion(
            "ficha_tarea_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=90,
            extra=[str(ancho)],
        )
    assert res["errores"] == [] and res["cabe"]
    # Al entrar: el resumen a la vista; el texto técnico y todo lo demás, plegado y sin desplazarse.
    assert (res["abiertos"], res["texto"]) == (0, False)
    assert res["trasVerMas"] is True
    assert {"Cómo se comprueba", "Tareas relacionadas", "Más detalles"} <= set(res["pliegues"])
    assert res["siguen"] == len(res["pliegues"]) and res["otraPlegada"] == 0
    assert res["masSobra"] is False  # un texto que cabe no lleva «Ver más»
    doc = store.get("tasks", "PAN-12")
    assert res["prioridad"] == "Urgente"
    assert doc and (doc["data"]["priority"], doc["data"]["priorityBy"]) == (1, "yo")
    assert doc["data"]["status"] == "running" and doc["data"]["lane"]["note"]
