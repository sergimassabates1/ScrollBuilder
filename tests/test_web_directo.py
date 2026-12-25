"""Agrupación de la vista «En directo» de la bandeja , ejecutada con Node.

Se extrae el bloque entre `/* directo:start */` y `/* directo:end */` de `tablero.js` y se evalúa
fuera del navegador: `modeloDirecto` es una función pura que decide quién trabaja en qué empresa.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parents[1]
TABLERO = ROOT / "src/bandeja/web/tablero.js"
NODE = shutil.which("node")
AHORA = "2026-11-20T18:00:00Z"

pytestmark = pytest.mark.skipif(NODE is None, reason="sin node")

ROLES = {
    "proy-a-cto": {"name": "CTO", "scope": "proy-a"},
    "proy-b-clo": {"name": "CLO", "scope": "proy-b"},
    "proy-b-cos": {"name": "Chief of Staff", "scope": "proy-b"},
}
ORDEN = ["proy-a", "personal", "proy-c", "proy-b"]


def _bloque() -> str:
    js = TABLERO.read_text(encoding="utf-8")
    areas = TABLERO.with_name("areas.js").read_text(encoding="utf-8")
    return areas + js[js.index("/* directo:start */") : js.index("/* directo:end */")]


def modelo(tareas: list[dict[str, Any]], runs: Any = None, listas: Any = None) -> Any:
    arg = {"tasks": tareas, "roles": ROLES, "scopeOrder": ORDEN, "now": f"Date.parse('{AHORA}')"}
    if runs is not None:
        arg["runs"] = runs
    if listas is not None:
        arg["listas"] = listas
    arg_js = json.dumps(arg).replace(f"\"Date.parse('{AHORA}')\"", f"Date.parse('{AHORA}')")
    codigo = (
        _bloque()
        + f"\nconst m=modeloDirecto({arg_js});"
        + "\nprocess.stdout.write(JSON.stringify(m,(k,v)=>k==='t'?v.id:v));"
    )
    salida = subprocess.run(
        [str(NODE), "-e", codigo], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(salida.stdout)


def corriendo(id: str, scope: str, by: str | None, beat: str, **campos: Any) -> dict[str, Any]:
    t: dict[str, Any] = {"id": id, "title": id, "scope": scope, "st": "running", "owner": "yo"}
    if by:
        t["lane"] = {"by": by, "beatAt": beat, "note": "en ello"}
    else:
        t["updatedAt"] = beat
    t.update(campos)
    return t


def test_agrupa_por_empresa_y_persona() -> None:
    m = modelo(
        [
            corriendo("B-30", "proy-b", "proy-b-clo", "2026-11-20T17:50:00Z"),
            corriendo("B-28", "proy-b", "proy-b-clo", "2026-11-20T12:00:00Z"),
            corriendo("B-1", "proy-b", "proy-b-cos", "2026-11-20T17:00:00Z"),
            corriendo("A-129", "proy-a", "proy-a-cto", "2026-11-20T17:30:00Z"),
        ]
    )
    assert [c["id"] for c in m["companies"]] == ["proy-a", "proy-b"]
    emp_b = m["companies"][1]
    assert [s["who"] for s in emp_b["seats"]] == ["proy-b-clo", "proy-b-cos"]
    clo = emp_b["seats"][0]
    assert [x["t"] for x in clo["tasks"]] == ["B-30", "B-28"]
    assert clo["fresh"] == "activo"
    assert m["totals"] == {
        "running": 4,
        "people": 3,
        "companies": 2,
        "stale": 0,
        "ask": 0,
        "failed": 0,
        "waiting": 0,
        "ready": 0,
    }


def test_quien_es_el_lane_y_no_el_dueno() -> None:
    """Las tareas del usuario (owner yo) las trabaja el Chief of Staff, sin rol en el tablero."""
    m = modelo([corriendo("C-47", "proy-c", "proy-c-cos", "2026-11-20T17:42:00Z")])
    seat = m["companies"][0]["seats"][0]
    assert seat["who"] == "proy-c-cos"
    assert seat["name"] == "Coordinación"
    assert seat["sigla"] == "Coor"


def test_sin_lane_trabaja_el_dueno_y_yo_es_usuario() -> None:
    m = modelo([corriendo("C-23", "proy-c", "yo", "2026-11-20T17:00:00Z")])
    seat = m["companies"][0]["seats"][0]
    assert (seat["who"], seat["name"], seat["sigla"]) == ("yo", "Tú", "Tú")


def test_frescura_activo_quieto_sin_senal() -> None:
    m = modelo(
        [
            corriendo("A-1", "proy-a", "proy-a-cto", "2026-11-20T16:30:00Z"),
            corriendo("B-1", "proy-b", "proy-b-clo", "2026-11-20T10:00:00Z"),
            corriendo("C-1", "proy-b", "proy-b-cos", "2026-11-18T10:00:00Z"),
        ]
    )
    fresh = {x["t"]: x["fresh"] for c in m["companies"] for s in c["seats"] for x in s["tasks"]}
    assert fresh == {"A-1": "activo", "B-1": "quieto", "C-1": "sin"}
    assert m["totals"]["stale"] == 1
    assert [s["who"] for s in m["companies"][1]["seats"]] == ["proy-b-clo", "proy-b-cos"]


def test_epic_sin_lane_no_es_trabajo_de_nadie() -> None:
    m = modelo(
        [
            corriendo("A-30", "proy-a", None, "2026-11-17T13:00:00Z", kind="plan-epic"),
            corriendo("A-129", "proy-a", "proy-a-cto", "2026-11-20T17:30:00Z"),
        ]
    )
    emp_a = m["companies"][0]
    assert [x["id"] for x in emp_a["epics"]] == ["A-30"]
    assert [x["t"] for s in emp_a["seats"] for x in s["tasks"]] == ["A-129"]
    assert m["totals"]["running"] == 1
    assert m["totals"]["stale"] == 0


def test_atascadas_aparte_con_lo_tuyo_primero() -> None:
    m = modelo(
        [
            {
                "id": "A-45",
                "scope": "proy-a",
                "st": "blocked-question",
                "owner": "proy-a-cos",
                "question": {"text": "¿?", "to": "proy-a-cos"},
            },
            {"id": "B-34", "scope": "proy-b", "st": "failed", "owner": "proy-b-coo"},
            {
                "id": "A-132",
                "scope": "proy-a",
                "st": "blocked-question",
                "owner": "yo",
                "question": {"text": "¿Aviso legal?", "to": "yo"},
            },
        ]
    )
    assert [x["id"] for x in m["att"]] == ["A-132", "B-34", "A-45"]
    assert m["companies"] == []
    assert {c["id"]: c["att"] for c in m["idle"]} == {"proy-a": 2, "proy-b": 1}
    t = m["totals"]
    assert (t["ask"], t["failed"], t["waiting"]) == (1, 1, 1)


def test_listas_para_arrancar_sin_las_pausadas() -> None:
    m = modelo(
        [
            {"id": "A-1", "scope": "proy-a", "st": "frontier"},
            {"id": "A-2", "scope": "proy-a", "st": "frontier"},
            {"id": "B-2", "scope": "proy-b", "st": "frontier", "paused": True},
            {"id": "B-3", "scope": "proy-b", "st": "done"},
            corriendo("B-1", "proy-b", "proy-b-cos", "2026-11-20T17:00:00Z"),
        ]
    )
    assert m["totals"]["ready"] == 2
    assert m["companies"][0]["id"] == "proy-b"
    assert m["companies"][0]["ready"] == 0
    assert [(c["id"], c["ready"]) for c in m["idle"]] == [("proy-a", 2)]


def test_el_usuario_en_dos_empresas_cuenta_una_persona() -> None:
    m = modelo(
        [
            corriendo("C-1", "proy-c", "yo", "2026-11-20T17:00:00Z"),
            corriendo("A-9", "proy-a", "yo", "2026-11-20T17:00:00Z"),
        ]
    )
    assert m["totals"]["people"] == 1
    assert m["totals"]["companies"] == 2


def test_datos_raros_no_rompen() -> None:
    m = modelo(
        [
            {"id": "X-1", "scope": "proy-a", "st": "running", "lane": {"by": 3, "beatAt": "nope"}},
            {"scope": "proy-a", "st": "running"},
            {
                "id": "constructor",
                "scope": "constructor",
                "st": "running",
                "lane": {"by": "toString"},
            },
        ]
    )
    quien = sorted(s["who"] for c in m["companies"] for s in c["seats"])
    assert quien == ["toString", "yo"]
    assert m["totals"]["stale"] == 2


def test_vista_pinta_foco_multiple(tmp_path: Path) -> None:
    """Con config.focus en lista la vista se pinta y marca «foco» en cada empresa."""
    doc = lambda i, d: {"id": i, "version": 1, "data": d}  # noqa: E731
    ahora = "2099-01-01T00:00:00Z"
    datos = {
        "scopes": [
            doc("proy-a", {"name": "Proyecto A", "type": "company", "color": "#ef8a3c"}),
            doc("proy-b", {"name": "Proyecto B", "type": "company", "color": "#2bb3a3"}),
        ],
        "roles": [doc("proy-a-cto", {"name": "CTO", "scope": "proy-a"})],
        "goals": [],
        "config": [doc("main", {"focus": ["proy-a", "proy-b"]})],
        "gpu": [],
        "tasks": [
            doc(
                "A-1",
                {
                    "title": "a",
                    "scope": "proy-a",
                    "status": "running",
                    "lane": {"by": "proy-a-cto", "beatAt": ahora, "note": "x"},
                },
            ),
            doc(
                "B-1",
                {
                    "title": "b",
                    "scope": "proy-b",
                    "status": "running",
                    "lane": {"by": "yo", "beatAt": ahora, "note": "y"},
                },
            ),
        ],
    }
    ruta = tmp_path / "datos.json"
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    render = ROOT / "tests/fixtures/tablero_render.mjs"
    salida = subprocess.run(
        [str(NODE), str(render), str(TABLERO), str(ruta)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    html = json.loads(salida.stdout)["vistas"]["directo"]
    assert html.count('<span class="tag">foco</span>') == 2
    # Cada empresa se pliega y se despliega; por defecto, plegada
    assert html.count('<details class="dx-co"') == 2
    assert html.count('data-dxfold="co:') == 2
    assert not re.search(r"<details[^>]* open", html)  # nada desplegado hasta que se pide
    assert html.count("<summary") >= 2
    assert 'data-act="dxall"' in html


def test_el_modelo_no_sabe_de_orquestador() -> None:
    """Sin orquestador ni ritmo de la semana: el modelo solo agrupa por empresa y persona."""
    tareas = [corriendo("A-129", "proy-a", "proy-a-cto", "2026-11-20T17:30:00Z")]
    m = modelo(tareas)
    assert set(m) == {"companies", "idle", "att", "totals"}
    # Una foto de orquestador que llegara de un servidor distinto no cambia nada.
    extra = {
        "tasks": tareas,
        "roles": ROLES,
        "scopeOrder": ORDEN,
        "now": 0,
        "orquestador": {"modo": "on", "uso": {"u": 0.5}, "empresas": [{"scope": "x"}]},
    }
    codigo = (
        _bloque()
        + f"\nprocess.stdout.write(JSON.stringify(Object.keys(modeloDirecto({json.dumps(extra)}))));"
    )
    claves = subprocess.run(
        [str(NODE), "-e", codigo], capture_output=True, text=True, check=True, timeout=30
    ).stdout
    assert sorted(json.loads(claves)) == ["att", "companies", "idle", "totals"]


def _vista(tmp_path: Path, extra: dict[str, Any] | None = None) -> str:
    doc = lambda i, d: {"id": i, "version": 1, "data": d}  # noqa: E731
    datos: dict[str, Any] = {
        "scopes": [
            doc("proy-a", {"name": "Proyecto A", "type": "company", "color": "#ef8a3c"}),
            doc("proy-b", {"name": "Proyecto B", "type": "company", "color": "#2bb3a3"}),
        ],
        "roles": [doc("proy-a-cto", {"name": "CTO", "scope": "proy-a"})],
        "goals": [],
        "config": [],
        "gpu": [],
        "tasks": [
            doc(
                "A-1",
                {
                    "title": "a",
                    "scope": "proy-a",
                    "status": "running",
                    "lane": {"by": "proy-a-cto", "beatAt": "2099-01-01T00:00:00Z", "note": "x"},
                },
            )
        ],
        **(extra or {}),
    }
    ruta = tmp_path / "datos.json"
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    render = ROOT / "tests/fixtures/tablero_render.mjs"
    salida = subprocess.run(
        [str(NODE), str(render), str(TABLERO), str(ruta)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return str(json.loads(salida.stdout)["vistas"]["directo"])


def test_vista_directo_sin_orquestador_ni_anillos(tmp_path: Path) -> None:
    html = _vista(tmp_path)
    assert "tarea en marcha" in html and 'class="dx-lista"' in html  # el pintado genérico sigue
    for fuera in ("dx-ritmo", "dx-rep", "Semana:", "dx-anillos", "dxa-host", "validado"):
        assert fuera not in html, fuera


def test_vista_directo_ignora_una_foto_de_orquestador(tmp_path: Path) -> None:
    foto = {"modo": "seco", "uso": {"u": 0.75, "techo": 0.9}, "empresas": [{"scope": "proy-a"}]}
    assert _vista(tmp_path, {"orquestador": foto}) == _vista(tmp_path)


def test_vista_directo_nombra_al_usuario_como_tu(tmp_path: Path) -> None:
    html = _vista(
        tmp_path,
        {
            "tasks": [
                {
                    "id": "A-2",
                    "version": 1,
                    "data": {
                        "title": "b",
                        "scope": "proy-b",
                        "status": "running",
                        "lane": {"by": "yo", "beatAt": "2099-01-01T00:00:00Z", "note": "y"},
                    },
                }
            ]
        },
    )
    assert "<b>Tú</b>" in html


# --- quién corre de verdad (`BandejaExt.procesos`) ---------------------------------------------


def test_sin_dato_de_procesos_todo_running_cuenta_como_en_marcha() -> None:
    m = modelo([corriendo("B-2", "proy-b", "proy-b-clo", "2026-11-20T13:00:00Z")])
    assert m["totals"]["running"] == 1 and "sinProceso" not in m["totals"]


def test_running_sin_proceso_ni_latido_reciente_no_cuenta_como_en_marcha() -> None:
    m = modelo(
        [
            corriendo("B-1", "proy-b", "proy-b-clo", "2026-11-20T17:50:00Z"),  # con proceso
            corriendo("B-2", "proy-b", "proy-b-clo", "2026-11-20T13:00:00Z"),  # 5 h sin señal
            corriendo("B-3", "proy-b", "proy-b-cos", "2026-11-20T17:30:00Z"),  # sin proceso, late
            corriendo("A-9", "proy-a", "proy-a-cto", "2026-11-05T09:00:00Z"),  # hace 15 días
        ],
        runs={"B-1": {"minutos": 3, "ultima": "2026-11-20T17:57:00Z"}},
    )
    t = m["totals"]
    assert (t["running"], t["sinProceso"]) == (2, 2)  # B-1 (proceso) y B-3 (lane que late)
    assert [c["id"] for c in m["companies"]] == ["proy-b"]
    # A-9 no tiene a nadie: su empresa sale entre las «sin nadie ahora», con su tarea sin proceso.
    assert [c["id"] for c in m["idle"]] == ["proy-a"] and len(m["idle"][0]["sin"]) == 1


def test_con_el_lanzador_parado_nadie_trabaja() -> None:
    tareas = [corriendo(f"B-{i}", "proy-b", "proy-b-clo", "2026-11-19T10:00:00Z") for i in range(6)]
    m = modelo(tareas, runs={})
    assert m["totals"]["running"] == 0 and m["totals"]["sinProceso"] == 6
    assert m["companies"] == []


def test_la_frescura_de_un_proceso_es_la_de_su_actividad_no_la_del_lane() -> None:
    # El lane no late desde hace 5 h, pero el proceso escribió hace 2 min: está trabajando.
    m = modelo(
        [corriendo("B-1", "proy-b", "proy-b-clo", "2026-11-20T13:00:00Z")],
        runs={"B-1": {"minutos": 2, "ultima": "2026-11-20T17:58:00Z"}},
    )
    seat = m["companies"][0]["seats"][0]
    assert seat["fresh"] == "activo" and seat["beat"] == "2026-11-20T17:58:00Z"


def test_un_id_como_un_metodo_de_object_no_cuenta_como_proceso() -> None:
    m = modelo([corriendo("toString", "proy-b", "proy-b-clo", "2026-11-19T10:00:00Z")], runs={})
    assert m["totals"]["sinProceso"] == 1


def test_con_las_listas_del_servidor_la_cabecera_cuenta_solo_esas() -> None:
    """Sin esto la cabecera dice «1 lista» encima de «No hay tareas listas»."""
    tareas = [
        {"id": "A-1", "title": "A-1", "scope": "proy-a", "st": "frontier"},
        {"id": "A-2", "title": "A-2", "scope": "proy-a", "st": "frontier"},
        {"id": "B-1", "title": "B-1", "scope": "proy-b", "st": "frontier"},
    ]
    assert modelo(tareas)["totals"]["ready"] == 3  # sin el dato, como siempre
    m = modelo(tareas, listas={"proy-a": 1})  # proy-b no está encendido
    assert m["totals"]["ready"] == 1
    assert [(c["id"], c["ready"]) for c in m["idle"]] == [("proy-a", 1)]
    assert modelo(tareas, listas={"proy-a": 0})["totals"]["ready"] == 0
