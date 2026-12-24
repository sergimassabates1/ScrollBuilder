"""El menú «/» del chat: qué skills salen y cómo se le preguntan a Claude Code (con uno falso)."""

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from navegador import config
from starlette.applications import Starlette
from starlette.testclient import TestClient

from bandeja import skills
from bandeja.extensiones import PaqueteClaude
from bandeja.runner import skills_propias
from bandeja.store import Store

COMANDOS = [
    {"name": "model", "description": "Set the AI model", "builtin": True},
    {
        "name": "code-review",
        "description": "Texto largo",
        "menuDescription": "Revisa el diff",
        "builtin": True,
        "argumentHint": "[--fix]",
    },
    {
        "name": "equipo:mi-skill",
        "description": "(equipo) Hace  algo.",
        "aliases": ["mi-skill"],
    },
    {"name": "equipo:repetida", "description": "Sin alias: el nombre corto es de otra"},
    {"name": "repetida", "description": "La otra", "source": "user"},
]


def _claude(tmp_path: Path, cuerpo: str) -> str:
    falso = tmp_path / "claude"
    falso.write_text(f"#!{sys.executable}\nimport json, sys, time\n{cuerpo}", encoding="utf-8")
    falso.chmod(0o755)
    return str(falso)


def test_salen_las_skills_y_no_los_mandos_de_la_terminal() -> None:
    lista = skills.de_comandos(COMANDOS)
    assert [s["nombre"] for s in lista] == [
        "mi-skill",
        "equipo:repetida",
        "repetida",
        "code-review",  # las de serie, al final
    ]
    assert lista[0]["descripcion"] == "Hace algo."
    assert lista[-1] == {
        "nombre": "code-review",
        "descripcion": "Revisa el diff",
        "args": "[--fix]",
        "origen": "claude",
    }


def test_cada_skill_dice_de_donde_viene() -> None:
    comandos = [
        {"name": "suelta", "source": "user"},
        {"name": "del-repo", "source": "project"},
        {"name": "equipo:una", "aliases": ["una"]},
        {"name": "pdf", "aliases": ["anthropic-skills:pdf"], "source": "synced"},
        {"name": "anthropic-skills:docs", "source": "synced"},
    ]
    assert [s["origen"] for s in skills.de_comandos(comandos)] == [
        "tuyas",
        "proyecto",
        "equipo",
        "claude",
        "claude",
    ]


def test_el_logo_del_harness_es_el_de_su_carpeta(tmp_path: Path) -> None:
    ficha = tmp_path / "h" / ".claude-plugin"
    ficha.mkdir(parents=True)
    (ficha / "plugin.json").write_text('{"name": "mi-harness"}', encoding="utf-8")
    cfg = config(tmp_path).model_copy(update={"plugin_dir": tmp_path / "h"})
    s = skills.Skills(cfg, "no-existe")
    rutas = skills.rutas(Store(tmp_path / "t.db"), cfg, s, protegido=lambda **_: lambda f: f)
    with TestClient(Starlette(routes=rutas)) as cliente:

        def origen() -> dict[str, str]:
            return cliente.get("/api/skills?scope=").json()["origenes"]["mi-harness"]

        assert origen() == {"nombre": "Mi Harness", "logo": ""}
        assert cliente.get("/api/skills/logo").status_code == 404
        (ficha / "icono.svg").write_text("<svg/>", encoding="utf-8")
        assert origen()["logo"] == "/api/skills/logo"
        r = cliente.get("/api/skills/logo")
        assert r.text == "<svg/>" and "sandbox" in r.headers["content-security-policy"]


def test_pregunta_una_vez_y_solo_se_queda_con_los_comandos(tmp_path: Path) -> None:
    veces = tmp_path / "veces"
    claude = _claude(
        tmp_path,
        f"""
open({str(veces)!r}, "a").write("x")
pide = json.loads(sys.stdin.readline())
assert pide["request"] == {{"subtype": "initialize"}}
print("ruido que no es JSON", flush=True)
datos = {{"commands": {COMANDOS!r}, "account": {{"email": "ana@example.com"}}}}
print(json.dumps({{"type": "control_response", "response": {{"subtype": "success",
    "request_id": pide["request_id"], "response": datos}}}}), flush=True)
time.sleep(60)  # sigue vivo: lo cierra la bandeja
""",
    )
    s = skills.Skills(config(tmp_path), claude)

    async def dos_a_la_vez() -> None:
        a, b = await asyncio.gather(s.de(tmp_path), s.de(tmp_path))
        assert a == b == await s.de(tmp_path)
        assert a is not None and len(a) == 4
        assert "ana@example.com" not in json.dumps(a)

    asyncio.run(dos_a_la_vez())
    assert veces.read_text() == "x"


def test_si_claude_falla_no_hay_lista_ni_se_reintenta_en_cada_tecla(tmp_path: Path) -> None:
    veces = tmp_path / "veces"
    claude = _claude(tmp_path, f'open({str(veces)!r}, "a").write("x")\n')
    s = skills.Skills(config(tmp_path), claude)

    async def dos_veces() -> None:
        assert await s.de(tmp_path) is None
        assert await s.de(tmp_path) is None

    asyncio.run(dos_veces())
    assert veces.read_text() == "x"


def test_las_de_plugins_salen_aunque_falten_las_del_proyecto(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("sessions", "oc", {"scope": "demo", "motor": "opencode"}, None)
    store.set("sessions", "cx", {"scope": "demo", "motor": "codex"}, None)
    paquete = PaqueteClaude(tmp_path, [("p-notas:apuntar", "Apunta algo")], "Notas")
    marca = tmp_path / "preguntado"
    s = skills.Skills(config(tmp_path), _claude(tmp_path, f"open({str(marca)!r}, 'w')\n"))
    rutas = skills.rutas(
        store, s.cfg, s, protegido=lambda **_: lambda f: f, de_plugins=lambda: [paquete]
    )
    with TestClient(Starlette(routes=rutas)) as cliente:

        def pide(consulta: str) -> tuple[list[str], str | None]:
            r = cliente.get(f"/api/skills?{consulta}").json()
            return [x["nombre"] for x in r["skills"]], r["motivo"]

        suya = ["p-notas:apuntar", *skills_propias().ordenes]
        assert "bandeja:crear-plugin" in suya
        assert pide("scope=demo&ya=1") == (suya, "cargando")
        assert not marca.exists()  # en el acto: no arranca `claude`
        assert pide("scope=demo") == (suya, "error") and marca.exists()
        assert pide("scope=") == pide("scope=&ya=1") == (suya, "sin_proyecto")
        assert pide("sesion=oc") == pide("sesion=oc&ya=1") == ([], "motor")
        assert pide("sesion=cx") == ([], "motor")
        s._listas[s.cfg.scope("demo").repo] = (
            0.0,
            [
                {"nombre": "propia", "origen": "tuyas"},
                {"nombre": "crear-plugin", "origen": "bandeja"},
            ],
        )
        assert pide("scope=demo&ya=1") == ([*suya, "propia"], None)


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_logica_del_menu_en_js() -> None:
    prueba = Path(__file__).parent / "js" / "skills.test.js"
    r = subprocess.run(["node", "--test", str(prueba)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
