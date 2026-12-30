"""Las tareas que esperan algo de la persona, en un navegador real: móvil en español y ordenador en
inglés. Playwright para Node; sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import correo, esperan, i18n
from bandeja.config import Config
from bandeja.esperan_ayuda import Ayudante
from bandeja.extensiones import Extension, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright
VIEJA = "2026-01-10T12:00:00Z"


AYUDAS: dict[str, dict[str, Any]] = {
    "D-1": {
        "quien": "persona",
        "tipo": "correo",
        "titulo": "Pide precio a la gestoría",
        "porque": "Sin su presupuesto no se puede abrir la tienda.",
        "falta": "",
        "correo": {
            "para": ["hola@gestoria.example"],
            "asunto": "Presupuesto para una tienda online",
            "texto": "Hola:\n\n¿Podéis pasarme un presupuesto para llevar la contabilidad de una "
            "tienda online? Somos una sola persona y empezamos ahora.\n\nGracias.",
        },
    },
    "D-2": {
        "quien": "persona",
        "tipo": "decision",
        "titulo": "Elige el nombre de la tienda",
        "porque": "Hay dos libres. Sin nombre no se puede publicar la web.",
        "falta": "",
        "opciones": [
            {"label": "Lumbre", "efecto": "Corto y fácil de decir.", "recomendada": True},
            {"label": "Brasa", "efecto": "Hay un bar que se llama igual.", "recomendada": False},
        ],
    },
    "D-3": {
        "quien": "persona",
        "tipo": "pasos",
        "titulo": "Abre la cuenta del banco",
        "porque": "Hace falta para cobrar los primeros pedidos.",
        "falta": "Qué banco prefieres.",
        "pasos": [
            {"texto": "Entra en https://banco.example/empresas y pide una cuenta.", "copiar": ""},
            {"texto": "Pon este nombre de empresa:", "copiar": "Tienda Lumbre"},
        ],
    },
    "D-6": {
        "quien": "claude",
        "tipo": "pasos",
        "titulo": "Compara tres proveedores de cajas",
        "porque": "Claude busca los precios y te enseña una tabla.",
        "falta": "",
    },
}


@pytest.mark.parametrize(("idioma", "ancho"), [("es", "390"), ("en", "1280")])
def test_cada_tarea_llega_preparada_y_se_resuelve_desde_su_carta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, idioma: str, ancho: str
) -> None:
    """Si un botón no llega o la carta no enseña lo preparado, la persona no puede desbloquear."""
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "idioma": idioma,
            "proyectos": {"demo": {"repo": str(tmp_path), "name": "Tienda online"}},
        }
    )
    store.set("scopes", "demo", {"name": "Tienda online", "type": "company"}, None)
    store.set("config", "main", {"focus": ["demo"]}, None)
    base = {"scope": "demo", "owner": "yo", "status": "frontier", "createdAt": VIEJA}
    for n in range(1, 10):
        t = {"title": f"Tarea suelta {n}", "desc": f"Qué hay que hacer en la {n}."}
        store.set("tasks", f"D-{n}", {**base, **t}, None)
    ia = {"title": "Publicar la web", "owner": "demo-cto", "status": "pending"}
    store.set("tasks", "IA-5", {**base, **ia, "blockedBy": ["D-5"]}, None)
    enviados: list[dict[str, Any]] = []
    monkeypatch.setattr(Ayudante, "de", lambda _s, tid, _t, _f: (False, AYUDAS.get(tid)))
    monkeypatch.setattr(esperan, "_cuenta", lambda _cfg: ("ana@example.com", "x"))
    monkeypatch.setattr(correo, "enviar", lambda _e, _c, b: enviados.append(b))
    previo = i18n.idioma()
    i18n.fijar(idioma)
    try:
        registro = Registro([extension(cfg)])
        with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
            res = guion(
                "esperan_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=120,
                extra=[idioma, ancho],
            )
    finally:
        i18n.fijar(previo)
    assert res["errores"] == [] and not res["desbordaba"]
    assert res["antes"] == ["D-1", "D-2", "D-3", "D-4", "D-5"]  # cinco a la vez, no las nueve
    assert res["copiado"] == "Presupuesto cambiado" and res["valor"] == "Tienda Lumbre"
    pasos = ("correo", "decide", "hecho", "comenta", "no", "claude", "luego")
    assert {k: res[k]["estado"] for k in pasos} == dict.fromkeys(pasos, 200)
    assert [(b["para"], b["asunto"]) for b in enviados] == [
        (["hola@gestoria.example"], "Presupuesto cambiado")
    ]
    datos = {d["id"]: d["data"] for d in store.list("tasks")}
    assert datos["D-1"]["status"] == datos["D-3"]["status"] == "done"
    assert datos["D-2"]["qlog"][-1]["answer"] == "Brasa" and datos["D-2"]["owner"] != "yo"
    assert datos["D-4"]["qlog"][-1]["answer"] == "Hazlo con el logo azul"
    assert datos["D-5"]["status"] == "cancelled" and not datos["IA-5"].get("blockedBy")
    assert datos["D-6"]["owner"] != "yo"


def test_con_otro_lanzador_no_se_ofrece_darsela_a_claude(tmp_path: Path) -> None:
    """El botón acabaría en un «no disponible»: las tareas las lanza una extensión."""
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "proyectos": {"demo": {"repo": str(tmp_path), "name": "Tienda online"}},
        }
    )
    store.set("scopes", "demo", {"name": "Tienda online", "type": "company"}, None)
    store.set("config", "main", {"focus": ["demo"]}, None)
    tarea = {"scope": "demo", "owner": "yo", "status": "frontier", "title": "Elegir el nombre"}
    store.set("tasks", "D-1", {**tarea, "createdAt": VIEJA}, None)
    registro = Registro([extension(cfg), Extension(nombre="otro", lanza_tareas=True)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "esperan_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=["es", "390", "ajeno"],
        )
    assert res == {"errores": [], "hecho": 1, "claude": 0}


def test_un_encargo_de_varias_lineas_no_se_sale_de_su_caja(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La caja medía siempre una línea y el resto se pintaba encima de los otros pasos."""
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "proyectos": {"demo": {"repo": str(tmp_path), "name": "Tienda online"}},
        }
    )
    encargo = "Arregla estos tres fallos:\n" + "\n".join(
        f"{i}) `_ejemplo_{i}`: " + "una explicación larga " * 6 for i in range(1, 4)
    )
    encargo = encargo.strip()
    corto = "Entrega los cambios.\nDi en palabras llanas qué hay."
    ayuda = {
        "quien": "persona",
        "tipo": "pasos",
        "titulo": "Arreglar con ayuda tres fallos",
        "porque": "Claude lo intentó solo sin entregarlo.",
        "falta": "",
        "pasos": [
            {"texto": "Abre una sesión de Claude en el proyecto.", "copiar": ""},
            {"texto": "Pega este encargo y envíalo.", "copiar": encargo},
            {"texto": "Responde a lo que te pregunte.", "copiar": ""},
            {"texto": "Pide que entregue los cambios.", "copiar": corto},
        ],
    }
    store.set("scopes", "demo", {"name": "Tienda online", "type": "company"}, None)
    store.set("config", "main", {"focus": ["demo"]}, None)
    tarea = {"scope": "demo", "owner": "yo", "status": "frontier", "title": "Arreglar fallos"}
    store.set("tasks", "D-1", {**tarea, "createdAt": VIEJA}, None)
    monkeypatch.setattr(Ayudante, "de", lambda _s, _tid, _t, _f: (False, ayuda))
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("esperan_varias_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)
    assert res["errores"] == []
    assert res["copiado"] == encargo
    for ancho, cajas in res["cajas"].items():
        assert len(cajas) == 2, ancho
        for c in cajas:
            assert c["dentro"] and 34 < c["alto"] <= 134, (ancho, c)
