"""El tablero de la web escapa todo lo que viene de datos.

tablero.js venía del artifact, que corría aislado en claude.ai. En el núcleo corre en el origen
con sesión: un HTML sin escapar escrito por un agente engañado podría lanzar `claude -p`. Se pintan
todas las vistas y fichas con datos envenenados en cada campo y no debe salir marcado crudo.
"""

import json
import re
import shutil
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "bandeja" / "web"
RENDER = Path(__file__).parent / "fixtures" / "tablero_render.mjs"
NODE = shutil.which("node")
P = "\"'><img src=x onerror=alert(1)>"


def _doc(doc_id: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"id": doc_id, "version": 1, "data": data}


def _datos() -> dict[str, Any]:
    hoy = date.today().isoformat()
    ahora = datetime.now(UTC).isoformat()
    entregable = {
        "verdict": P,
        "by": P,
        "at": P,
        "done": [P],
        "notDone": [P],
        "check": {
            "result": P,
            "oracle": P,
            "how": P,
            "evidence": [P, 'https://x/"><img src=x onerror=alert(1)>'],
            "ownOracle": True,
        },
        "followUps": [P],
        "audit": {"result": P, "by": P, "at": P, "note": P},
    }
    venenosa = {
        "title": P,
        "status": P,
        "kind": P,
        "priority": P,
        "scope": "s1",
        "owner": "r1",
        "area": "ar",
        "start": P,
        "due": P,
        "labels": [P],
        "desc": P,
        "prompt": P,
        "oracle": P,
        "oracleBy": P,
        "blockedBy": [P, "tB"],
        "epic": P,
        "from": P,
        "goal": "g1",
        "question": {"id": P, "text": P, "to": "yo", "options": [P]},
        "lastAction": {"at": P, "summary": P, "by": P},
        "lane": {"by": P, "where": P, "note": P, "beatAt": P},
        "startedAt": P,
        "updatedAt": P,
        "doneOn": P,
        "deliverable": entregable,
        "deliverableLog": [entregable],
        "cost": {
            "byModel": {P: {"output": P, "input": P, "cacheRead": P, "cacheWrite": P}},
            "naturaleza": P,
            "reason": P,
            "wallSeconds": P,
            "sessions": [P],
        },
        "git": {
            "prs": [{"n": P, "state": P, "url": P, "title": P, "repo": P, "at": P}],
            "branches": [{"name": P, "url": P, "repo": P, "ahead": P, "pushed": False}],
            "commits": [{"sha": P, "url": P, "msg": P, "repo": P, "at": P}],
            "commitCount": P,
            "syncedAt": P,
        },
        "impacto": {
            "tipo": P,
            "resumen": P,
            "metricas": [{"nombre": P, "antes": 1, "despues": 2, "unidad": P, "mejorEs": P}],
        },
        "destacado": {"at": P, "decision": "si", "titular": P, "porQue": P, "by": P, "dia": P},
    }
    return {
        "vistas": [
            {"id": "ext", "nombre": P, "grupo": "principal", "icono": P},
            {"id": P, "nombre": P, "grupo": "mas", "icono": P},
        ],
        "seq": 1,
        # La pastilla «Esperando tu respuesta» lleva el id de la sesión: también escapado.
        "esperando": {"tA": {"session": P, "desde": P, "dias": 5}, "tF": {"session": P, "dias": 1}},
        "scopes": [
            _doc(
                "s1",
                {
                    "name": P,
                    "color": P,
                    "type": "company",
                    "objective": P,
                    "pitch": P,
                    "context": P,
                    "prefix": P,
                    "from": "2026-11-01",
                    "to": "2026-12-16",
                    "order": P,
                    "areas": [{"k": "ar", "n": P, "c": P}],
                    "panel": {
                        "health": P,
                        "pending": P,
                        "slug": P,
                        "phase": P,
                        "note": P,
                        "updated": P,
                    },
                },
            ),
            _doc("s2", {"name": P, "color": P, "type": "company", "panel": {"health": P}}),
        ],
        "roles": [_doc("r1", {"scope": "s1", "name": P, "context": P, "order": P})],
        "goals": [
            _doc(
                "g1",
                {
                    "scope": "s1",
                    "title": P,
                    "short": P,
                    "note": P,
                    "due": P,
                    "kpi": {"value": P, "target": P, "unit": P},
                },
            ),
            _doc("m1", {"scope": "s1", "type": "milestone", "title": P, "due": hoy, "ref": P}),
            _doc("m2", {"scope": "s1", "type": "milestone", "title": P, "due": P}),
        ],
        "tasks": [
            _doc("tA", venenosa),
            _doc("tF", {**venenosa, "owner": "yo"}),  # tuya: la ficha editable
            _doc(
                "tB",
                {
                    "id": "OTRO",  # el id del documento manda
                    "title": P,
                    "status": P,
                    "scope": "s1",
                    "owner": "yo",
                    "priority": 1,
                    "start": hoy,
                    "due": hoy,
                    "kind": "build",
                    "git": {"prs": [{"n": 1, "state": P, "url": P, "title": P}]},
                },
            ),
            _doc(
                "tC",
                {
                    "title": P,
                    "status": "done",
                    "scope": "s1",
                    "doneOn": hoy,
                    "impacto": {"tipo": P, "resumen": P},
                    "destacado": {"at": ahora, "decision": "si", "dia": hoy, "titular": P},
                },
            ),
            _doc(
                "tD",
                {
                    "title": P,
                    "status": "running",
                    "scope": "s1",
                    "owner": "r1",
                    "startedAt": ahora,
                    "lane": {"by": P, "where": P, "note": P, "beatAt": ahora},
                },
            ),
            _doc(
                "tE",
                {
                    "title": P,
                    "status": "blocked-question",
                    "scope": "s2",
                    "owner": "r1",
                    "question": {"id": P, "text": P, "to": "r1"},
                    "start": "2026-02-30",
                    "due": "no-es-fecha",
                },
            ),
        ],
        "config": [
            _doc(
                "main",
                {
                    "focus": "s1",
                    "urgentLimit": P,
                    "viaA": {"tag": P, "title": P, "text": P, "refs": ["tA", P], "items": [P]},
                    "viaB": {"tag": P, "title": P, "text": P},
                    "method": P,
                    "destiny": {"when": P, "title": P, "text": P, "items": [P]},
                    "risk": P,
                    "versions": P,
                    "issueModel": {"v2Since": "2026-01-01", "v5Since": P},
                },
            )
        ],
        "gpu": [
            _doc(
                "main",
                {
                    "device": P,
                    "holder": {"task": "tD", "by": P, "since": P, "beatAt": P, "note": P},
                    "queue": [{"task": "tA", "by": P, "at": P, "note": P}, {"task": P}],
                },
            )
        ],
    }


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_tablero_escapa_todo_lo_que_viene_de_datos(tmp_path: Path) -> None:
    datos = tmp_path / "datos.json"
    datos.write_text(json.dumps(_datos(), ensure_ascii=False), encoding="utf-8")
    # Con timeout: una fecha inválida no debe colgar el Cronograma.
    r = subprocess.run(
        [str(NODE), str(RENDER), str(WEB / "tablero.js"), str(datos)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout)
    pintado = {**out["vistas"], **out["fichas"]}
    assert len(pintado) >= 7 + 6 + 5 + 1
    for nombre, html in pintado.items():
        assert html, nombre
        assert "<img src=x" not in html, f"{nombre}: HTML sin escapar"
        assert "&lt;img src=x" in html, f"{nombre}: no pinta los datos"
    assert out["ids"]["tB"] == "tB"
    # El nombre, el id y el icono de una vista de extensión también son datos: el menú (barra y
    # buscador de «Más») los escapa, y un icono con marcado suelto no llega al menú.
    menu = out["menu"] + out["mas"]
    sin_valores = re.sub(
        r'"[^"]*"', '""', menu
    )  # el texto escapado de un atributo no es un atributo
    assert "<img src=x" not in menu and not re.search(r"<[^>]*\sonerror", sin_valores)
    assert menu.count("&lt;img src=x") >= 2
    # La que espera al usuario lo dice, con la sesión escapada.
    assert 'data-act="verconv"' in out["fichas"]["tarea-tA"]
    assert "Esperando tu respuesta" in out["vistas"]["todas"]
    # Desde 3 días, dice cuánto lleva; antes, no.
    assert "esperando desde hace 5 días" in out["fichas"]["tarea-tA"]
    assert "desde hace" not in out["fichas"]["tarea-tF"]
    assert 'data-tf="title"' in out["fichas"]["tarea-tF"], "la ficha de una tarea tuya se edita"
    assert 'data-tf="title"' not in out["fichas"]["tarea-tA"], "la de un agente, no"
    # Lo que ya no es del núcleo (impacto, panel de la empresa, orquestador) no se pinta aunque
    # llegue en los datos.
    for html in out["fichas"].values():
        assert "Impacto" not in html
    assert "Salud" not in "".join(out["vistas"].values())
    assert "Semana:" not in out["vistas"]["directo"] and "dx-rep" not in out["vistas"]["directo"]


# --- visuales que enseña Claude ----------------------------------------------------


def _cliente_visuales(tmp_path: Path) -> tuple[Any, Any]:
    from starlette.testclient import TestClient

    from bandeja.app import crear_app
    from bandeja.auth import Auth, crear_usuario
    from bandeja.config import Config
    from bandeja.store import Store
    from bandeja.visuales import Visuales

    crear_usuario(tmp_path / "auth.json", "ana", "una-contrasena-larga")
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path),
            "auth_path": str(tmp_path / "auth.json"),
            "visuales_dir": str(tmp_path / "vis"),
        }
    )
    app = crear_app(
        Store(tmp_path / "t.db"),
        None,  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=WEB,
        usuario="ana",
    )
    c = TestClient(app, base_url="https://localhost")
    assert c.post("/login", json={"usuario": "ana", "password": "una-contrasena-larga"}).is_success
    (tmp_path / "t").mkdir()
    return c, Visuales(tmp_path / "vis", [tmp_path / "t"])


def _guardar(alm: Any, tmp_path: Path, nombre: str, datos: bytes) -> str:
    (tmp_path / "t" / nombre).write_bytes(datos)
    return str(alm.guardar({"ruta": str(tmp_path / "t" / nombre), "titulo": "x"})["id"])


def _directivas(csp: str) -> dict[str, str]:
    return {d.strip().split(" ", 1)[0]: d.strip() for d in csp.split(";") if d.strip()}


def test_un_html_de_claude_no_se_ejecuta_en_el_origen_de_la_bandeja(tmp_path: Path) -> None:
    """Un HTML de Claude puede venir de una web envenenada: con `sandbox` (sin allow-same-origin)
    corre en un origen opaco, también abierto en una pestaña: no lee la cookie ni la API."""
    c, alm = _cliente_visuales(tmp_path)
    vid = _guardar(alm, tmp_path, "demo.html", b"<script>fetch('/api/datos')</script>")
    r = c.get(f"/api/visuales/{vid}")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    csp = r.headers["content-security-policy"]
    d = _directivas(csp)
    assert d["sandbox"] == "sandbox allow-scripts"  # sin allow-same-origin, forms ni popups
    assert "allow-same-origin" not in csp
    assert d["default-src"] == "default-src 'none'"
    assert d["connect-src"] == "connect-src 'none'"  # sin fetch: ni exfiltrar ni llamar a la API
    assert d["form-action"] == "form-action 'none'"
    assert d["frame-ancestors"] == "frame-ancestors 'self'"
    assert "https:" not in csp and "http:" not in csp
    assert r.headers["x-content-type-options"] == "nosniff"
    # La CSP de la página (CabecerasHtml) no la pisa: sería script-src 'self' en el origen.
    assert "script-src 'self'" not in csp
    assert r.headers.get("cross-origin-resource-policy") == "same-origin"


def test_un_svg_de_claude_no_ejecuta_scripts(tmp_path: Path) -> None:
    c, alm = _cliente_visuales(tmp_path)
    vid = _guardar(alm, tmp_path, "logo.svg", b"<svg onload='alert(1)'/>")
    r = c.get(f"/api/visuales/{vid}")
    assert r.headers["content-type"].startswith("image/svg+xml")
    d = _directivas(r.headers["content-security-policy"])
    assert d["sandbox"] == "sandbox" and d["default-src"] == "default-src 'none'"
    assert "script-src" not in d


def test_el_tipo_se_sirve_por_la_extension_guardada_no_por_el_meta(tmp_path: Path) -> None:
    c, alm = _cliente_visuales(tmp_path)
    vid = _guardar(alm, tmp_path, "a.png", b"<script>alert(1)</script>")
    meta = tmp_path / "vis" / f"{vid}.meta.json"
    datos = json.loads(meta.read_text("utf-8"))
    datos.update({"tipo": "text/html", "clase": "html"})  # un meta manipulado no lo vuelve HTML
    meta.write_text(json.dumps(datos), "utf-8")
    r = c.get(f"/api/visuales/{vid}")
    assert r.headers["content-type"] == "image/png"


RENDER_VISUALES = Path(__file__).parent / "fixtures" / "visuales_render.mjs"


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_la_tarjeta_visual_escapa_y_aisla(tmp_path: Path) -> None:
    """visuales.js con un DOM mínimo: título y nota como texto, el HTML en un iframe con
    sandbox="allow-scripts" (sin allow-same-origin) y un enlace que no sea http(s) no se pinta."""
    vid = "0123456789abcdef0123456789abcdef"
    casos = [
        {"clase": "html", "id": vid},
        {"clase": "imagen", "id": vid},
        {"clase": "video", "id": vid},
        {"clase": "pdf", "id": vid, "vista": True},
        {"clase": "pdf", "id": vid, "nombre": P},
        {"clase": "url", "url": "javascript:alert(1)"},
        {"clase": "url", "url": "https://a.example.com/x"},
        {"clase": "imagen", "id": "../../api/datos"},
        {"clase": "otra", "id": vid},
    ]
    ruta = tmp_path / "casos.json"
    ruta.write_text(json.dumps([{**c, "titulo": P, "nota": P} for c in casos]), encoding="utf-8")
    r = subprocess.run(
        [str(NODE), str(RENDER_VISUALES), str(WEB / "visuales.js"), str(ruta)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    els = json.loads(r.stdout)
    iframes = [e for e in els if e["tag"] == "iframe"]
    assert iframes, "el HTML va en un iframe"
    for e in iframes:
        assert e["attrs"].get("sandbox") == "allow-scripts", e
        assert e["attrs"]["src"].startswith("/api/visuales/"), e
    for e in els:
        for k, v in e["attrs"].items():
            # Un atributo con texto de Claude (title, alt, aria-label) es inerte; lo que ejecuta
            # o carga, no puede llevarlo.
            assert not k.startswith("on") and k != "srcdoc", (e["tag"], k)
            if k in ("href", "src"):
                assert v.startswith(("/api/visuales/", "https://a.example.com")), (k, v)
                assert "api/datos" not in v, (k, v)
    assert any(e["attrs"].get("href") == "https://a.example.com/x" for e in els)
    assert any(P in e["textos"] for e in els)  # el título de Claude llega, como texto
    for e in els:
        if e["tag"] == "a" and e["attrs"].get("target") == "_blank":
            assert "noopener" in e["attrs"].get("rel", ""), e
    js = (WEB / "visuales.js").read_text(encoding="utf-8")
    for prohibido in ("innerHTML", "outerHTML", "insertAdjacentHTML", "srcdoc", "document.write"):
        assert prohibido not in js, prohibido


def test_la_bandeja_no_deja_que_un_html_de_claude_navegue_a_otra_web(tmp_path: Path) -> None:
    """La CSP del HTML no impide que navegue su propio marco: lo impide la de la página que lo
    contiene. Sin `frame-src 'self'`, la tarjeta podría pintar una página falsa de «vuelve a
    entrar» de otro dominio."""
    c, _alm = _cliente_visuales(tmp_path)
    d = _directivas(c.get("/").headers["content-security-policy"])
    assert d["frame-src"] == "frame-src 'self'"
