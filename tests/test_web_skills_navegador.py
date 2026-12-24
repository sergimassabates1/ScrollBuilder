"""El menú «/» y la línea de la skill usada, en un navegador (Playwright para Node; sin él, se salta)."""

import sys
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.extensiones import Extension, PaqueteClaude, Registro
from bandeja.runner import skills_propias
from bandeja.store import Store

pytestmark = requiere_playwright
PROPIAS = [f"/{o.partition(':')[2]}" for o in skills_propias().ordenes]

FALSO = """#!{python}
import json, sys
pide = json.loads(sys.stdin.readline())
c = [("diseno", "Diseño de producto: concepto, brief y revisión"), ("decidir-puerta", "Decide si un experimento pasa"),
     ("mom-test", "Revisa preguntas de entrevista"), ("calcular", "Calcula cifras ejecutando Python")]
datos = {{"commands": [{{"name": "equipo:" + n, "description": d, "aliases": [n]}} for n, d in c]}}
print(json.dumps({{"type": "control_response", "response": {{"request_id": pide["request_id"], "response": datos}}}}), flush=True)
"""


def test_menu_de_skills_y_skill_usada(tmp_path: Path) -> None:
    falso = tmp_path / "claude"
    falso.write_text(FALSO.format(python=sys.executable), encoding="utf-8")
    falso.chmod(0o755)
    store = Store(tmp_path / "t.db")
    hora = "2026-01-01T10:00:00Z"
    for sid, scope in (("con", "demo"), ("sin", "")):
        sesion = {"scope": scope, "title": f"Charla {sid}", "createdAt": hora, "started": True}
        store.set("sessions", sid, sesion, None)
        pasos: list[dict[str, Any]] = [
            {"type": "tool", "id": "t1", "name": "Read", "summary": "a.py", "input": "a.py"},
            {
                "type": "tool",
                "id": "t2",
                "name": "Skill",
                "summary": "equipo:diseno",
                "input": "equipo:diseno",
                "output": "Launching skill",
            },
            {"type": "text", "text": "La portada pide una sola acción principal."},
        ]
        run = {
            "session": sid,
            "status": "done",
            "createdAt": hora,
            "endedAt": hora,
            "prompt": "/mom-test revisa la portada",
            "steps": pasos,
        }
        store.set("runs", f"r-{sid}", run, None)
    runner = RunnerFalso(store)
    runner.claude_bin = str(falso)  # type: ignore[attr-defined]
    with servidor(tmp_path, store, runner) as url:
        res = guion("skills_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)
    assert res["errores"] == []
    for vista in ("pc", "movil"):
        x = res[vista]
        assert x["pedida"] == "/mom-test"
        assert x["usada"] == "Skill diseno"  # con «Detalle» apagado
        assert x["otrasHerramientas"] == 0
        assert x["todas"] == [*PROPIAS, "/diseno", "/decidir-puerta", "/mom-test", "/calcular"]
        assert x["filtradas"][:3] == ["/diseno", "/decidir-puerta", "/area-datos"]
        assert x["cabe"] is True
        assert x["puesta"] == {"cuadro": "/decidir-puerta ", "menu": False, "foco": True}
        assert x["avisoAbierta"] == 0
        assert x["sinProyectoFilas"] == PROPIAS and x["logos"] is True
    assert "Elige un proyecto" in res["pc"]["sinProyecto"]
    assert res["pc"]["porDescripcion"] == "/bandeja:area-legal "
    assert res["pc"]["trasEsc"] == {"cuadro": "/d", "menu": False}
    assert res["pc"]["avisoTrasEnviar"] is False and res["pc"]["vuelveTrasEnviar"] is True
    assert res["pc"]["nueva"] == len(PROPIAS) + 4
    assert runner.prompts == [
        "/calcular",
        "/hola",
    ]  # elegir no envía; escrita entera, Enter sí (solo en PC)


@pytest.mark.parametrize("contesta", [True, False])
def test_las_de_los_plugins_no_esperan_a_las_del_proyecto(tmp_path: Path, contesta: bool) -> None:
    suelta = tmp_path / "suelta"
    espera = f"""import pathlib, time
for _ in range(250):
    if pathlib.Path({str(suelta)!r}).exists(): break
    time.sleep(.1)
"""
    falso = tmp_path / "claude"
    cuerpo = FALSO.format(python=sys.executable).replace("pide =", espera + "pide =", 1)
    falso.write_text(cuerpo if contesta else f"#!{sys.executable}\n{espera}", encoding="utf-8")
    falso.chmod(0o755)
    store = Store(tmp_path / "t.db")
    sesion = {"scope": "demo", "title": "Charla", "createdAt": "2026-01-01T10:00:00Z"}
    store.set("sessions", "con", sesion, None)
    runner = RunnerFalso(store)
    runner.claude_bin = str(falso)  # type: ignore[attr-defined]
    de_plugin = [("p-notas:apuntar", "Apunta algo"), ("p-notas:leer", "Lee tus notas")]
    paquete = PaqueteClaude(tmp_path, de_plugin, "Notas")
    registro = Registro([Extension(nombre="notas", skills=lambda: [paquete])])
    with servidor(tmp_path, store, runner, registro) as url:
        capturas = carpeta_capturas(tmp_path)
        x = guion("skills_lento_navegador.js", url, capturas, timeout=90, extra=[str(suelta)])
    assert x["errores"] == []
    suyas, buscando = ["/apuntar", "/leer"], "Buscando las skills del proyecto…"
    assert x["antes"] == {"filas": [*suyas, *PROPIAS], "nota": buscando}
    assert x["sinCoincidir"] == {"filas": [], "nota": buscando}
    todas = [*suyas, *PROPIAS]
    todas += ["/diseno", "/decidir-puerta", "/mom-test", "/calcular"] if contesta else []
    nota = [] if contesta else ["No se pudieron leer las del proyecto."]
    assert x["despues"] == {
        "filas": todas,
        "nota": nota,
        "elegida": "/leer",  # la que se había marcado, aunque la lista crezca
    }
    assert x["alSeguir"][0] == "/leer"
    assert x["trasEnter"] == ("/p-notas:leer " if contesta else "")
    assert runner.prompts == ([] if contesta else ["/tus"])
    assert x["sinRed"] == {"filas": todas, "nota": nota}
