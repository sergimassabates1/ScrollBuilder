"""Áreas de una tarea (ADR-044): la traducción desde los cargos, la zona que no se toca y la skill
que pide cada sesión."""

import asyncio
import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bandeja import areas
from bandeja.config import Config
from bandeja.editar_tarea import editar
from bandeja.runner import SKILLS_PLUGIN, Runner
from bandeja.store import Store

AHORA = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
AREAS_JS = Path(__file__).resolve().parents[1] / "src" / "bandeja" / "web" / "areas.js"


def _tarea(store: Store, tid: str, **datos: str) -> None:
    store.set("tasks", tid, {"title": tid, "scope": "web", "status": "running", **datos}, None)


def test_area_de_una_tarea_y_la_zona_que_no_es_area() -> None:
    """Si falla, una tarea antigua se cuenta en otra área o una zona (PER, ANT) pisa la suya."""
    assert areas.area_de({"owner": "mi-app-cto"}) == "tech"
    assert areas.area_de({"owner": "web-disenador"}) == "producto"
    assert areas.area_de({"owner": "web-cto", "area": "legal"}) == "legal"
    assert areas.area_de({"owner": "web-cto", "area": "PER"}) == "tech"
    assert areas.area_de({"owner": "yo", "area": "PER"}) == ""
    assert areas.nombre_visible("Chief of Staff") == "Coordinación"
    assert areas.nombre_visible("Guionista") == "Guionista"


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_la_web_y_python_traducen_igual() -> None:
    """Si falla, la web enseña un área y el servidor cuenta o lanza con otra."""
    casos = [*areas.AREA_DE_ROL, "Chief of Staff", "Diseñador", "Guionista"]
    js = (
        AREAS_JS.read_text(encoding="utf-8")
        + f"\nconst A=SBAreas;process.stdout.write(JSON.stringify([{json.dumps(casos)}.map(A.nombre),"
        + "A.LISTA.map(a=>[a[0],a[1]]),A.POR_ROL]));"
    )
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, timeout=30)
    assert json.loads(out.stdout) == [
        [areas.nombre_visible(c) for c in casos],
        [list(a) for a in areas.AREAS.items()],
        areas.AREA_DE_ROL,
    ]


def test_el_area_se_cambia_tambien_en_la_de_un_agente_pero_no_la_zona(tmp_path: Path) -> None:
    """Si falla, no se puede reclasificar una tarea, o al hacerlo se borra su zona."""
    store = Store(tmp_path / "t.db")
    _tarea(store, "A-1", owner="web-cto")
    _tarea(store, "A-2", owner="yo", area="PER")
    editar(store, "A-1", if_version=1, cambios={"area": "legal"}, ahora=AHORA)
    doc = store.get("tasks", "A-1")
    assert doc and doc["data"]["area"] == "legal" and doc["data"]["status"] == "running"
    with pytest.raises(ValueError, match="zona"):
        editar(store, "A-2", if_version=1, cambios={"area": "tech"}, ahora=AHORA)


def test_cada_sesion_con_area_tiene_su_agente_o_su_skill(tmp_path: Path) -> None:
    """Si falla, una tarea reclasificada la trabaja el rol antiguo, o sin agente nadie le dice qué
    skill de área usar."""
    plugin = tmp_path / "plugin"
    (plugin / "agents").mkdir(parents=True)
    (plugin / "agents" / "cto.md").write_text("x")
    (plugin / ".claude-plugin").mkdir()
    (plugin / ".claude-plugin" / "plugin.json").write_text('{"name": "p"}')
    cfg = Config.model_validate(
        {"plugin_dir": str(plugin), "proyectos": {"web": {"repo": str(tmp_path), "name": "Web"}}}
    )
    store = Store(tmp_path / "t.db")
    runner = Runner(store, cfg, tmp_path)
    _tarea(store, "A-1", owner="web-cos", area="tech")
    _tarea(store, "A-2", owner="web-cto", area="legal")

    async def abrir(tid: str, owner: str) -> dict[str, str]:
        doc = store.get("sessions", runner.new_session("web", tid, tid, owner))
        assert doc
        return doc["data"]

    # La revisión de A-2 la abre otro responsable: ni agente ni skill del área que produjo.
    revisa = asyncio.run(abrir("A-2", "web-cos"))
    assert revisa["agent"] is None and runner._pista_area(revisa) == []
    # Sin `area` escrita, todo como antes de las áreas.
    _tarea(store, "A-3", owner="web-disenador")
    assert runner._pista_area(asyncio.run(abrir("A-3", "web-disenador"))) == []

    con = asyncio.run(abrir("A-1", "web-cos"))
    sin = asyncio.run(abrir("A-2", "web-cto"))
    assert con["agent"] == "p:cto" and runner._pista_area(con) == []
    assert sin["agent"] is None and "bandeja:area-legal" in runner._pista_area(sin)[0]


def test_cada_area_trae_su_skill_corta() -> None:
    """Si falla, una sesión pide `bandeja:area-<id>` y no existe, o su descripción infla todas las
    conversaciones."""
    for area in areas.AREAS:
        texto = (SKILLS_PLUGIN / "skills" / f"area-{area}" / "SKILL.md").read_text("utf-8")
        cabecera = texto.split("---")[1]
        assert f"name: area-{area}\n" in cabecera
        assert len(cabecera) < 250 and len(texto.splitlines()) <= 40, area
