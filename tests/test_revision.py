"""La revisión de una entrega con las reglas de serie, sobre un tablero temporal."""

import asyncio
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import revision
from bandeja.cli import _parser
from bandeja.runner import SKILLS_PLUGIN
from bandeja.store import Store

AHORA = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
AT = "2026-12-23T12:00:00Z"
ENTREGADA = "2026-12-23T11:00:00Z"
VIEJA = "2026-12-19T12:00:00Z"


class Runner:
    """Como `bandeja.runner.Runner`: la sesión y su run quedan en el almacén."""

    def __init__(self, store: Store, falla: str = "") -> None:
        self.store, self.falla = store, falla
        self.prompts: list[tuple[str, str | None]] = []

    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str:
        if self.falla == "sesion":
            raise RuntimeError("sin sesión")
        sid = f"rev-{len(self.store.list('sessions'))}"
        datos = {"scope": scope, "title": title, "task": task_id, "owner": owner, "model": model}
        self.store.set("sessions", sid, datos, None)
        return sid

    async def start(self, session_id: str, prompt: str, display: str | None = None) -> str:
        if self.falla == "run":
            raise RuntimeError("sin run")
        self.prompts.append((prompt, display))
        rid = f"r-{session_id}"
        self.store.set("runs", rid, {"session": session_id, "status": "running"}, None)
        return rid


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _entregada(store: Store, tid: str = "T-1", **datos: Any) -> None:
    base = {
        "id": tid,
        "scope": "web",
        "title": "Medir",
        "owner": "web-tech",
        "status": "running",
        "lane": {"by": "web-tech", "session": "w-1", "entregada": ENTREGADA},
        "updatedAt": VIEJA,
    }
    store.set("tasks", tid, {**base, **datos}, None)


def _datos(store: Store, coll: str, id_: str) -> dict[str, Any]:
    doc = store.get(coll, id_)
    assert doc is not None
    return dict(doc["data"])


def _revisar(store: Store, runner: Runner, **kw: Any) -> list[revision.Resultado]:
    kw.setdefault("scopes", ("web",))
    return asyncio.run(revision.revisar(store, runner, AHORA, **kw))


def _acabar(store: Store) -> None:
    """Las revisiones en marcha terminan sin cerrar la tarea."""
    for d in store.list("runs"):
        store.update("runs", d["id"], {"status": "done"}, d["version"])


@pytest.mark.parametrize(
    "tarea",
    [
        {"owner": "web-tech"},
        {},
        {"owner": None},
        {"owner": "yo"},
        {"owner": "web-cos"},
        {"owner": "web-tech", "area": "coordinacion"},
        {"area": "coordinacion"},
        {"owner": "web-revisor"},
        {"owner": "web-revisor-2"},
    ],
    ids=str,
)
def test_quien_revisa_nunca_es_el_dueno(tarea: dict[str, Any]) -> None:
    """Si falla, alguien revisa su propio trabajo."""
    quien = revision.revisor("web", tarea)
    assert quien.startswith("web-") and quien != tarea.get("owner")


def test_el_estado_antiguo_progress_tambien_cuenta_como_entregada() -> None:
    tarea = {"status": "progress", "lane": {"entregada": ENTREGADA}}
    assert revision.entregada_en(tarea) == ENTREGADA


def test_la_entrega_pasa_a_quien_revisa_con_su_sesion(store: Store) -> None:
    """Si falla, la revisión no se encuentra por su sesión o la tarea queda con quien la hizo."""
    _entregada(store)
    runner = Runner(store)
    assert _revisar(store, runner) == [revision.Resultado("web", "T-1", "lanzada")]
    tarea = _datos(store, "tasks", "T-1")
    assert tarea["lane"] == {
        "by": "web-revisor",
        "session": "w-1",
        "entregada": ENTREGADA,
        "note": "en revisión",
        "beatAt": AT,
    }
    assert tarea["status"] == "running" and tarea["lastAction"]["by"] == "planificador"
    sesion = _datos(store, "sessions", "rev-0")
    marcas = {k: sesion[k] for k in ("review", "auto", "entregada", "trabajo", "tipo", "owner")}
    assert marcas == {
        "review": "T-1",
        "auto": True,
        "entregada": ENTREGADA,
        "trabajo": "w-1",
        "tipo": "supervision",
        "owner": "web-revisor",
    }
    assert runner.prompts == [("/bandeja:revisar-tarea T-1", "Revisión · T-1")]
    assert _revisar(store, runner) == []  # con la revisión viva, no se repite
    assert revision.pendientes(store).revisando == 1


def test_no_se_revisa_mientras_el_run_de_trabajo_sigue_vivo(store: Store) -> None:
    """Si falla, se revisa un entregable a medio escribir."""
    _entregada(store)
    store.set("runs", "r-w", {"session": "w-1", "status": "running"}, None)
    assert revision.pendientes(store).entregas == ()


def test_al_tope_no_se_lanza_mas_y_solo_otro_trabajo_lo_reinicia(store: Store) -> None:
    """Si falla, una revisión que no cierra la tarea se relanza sin fin."""
    _entregada(store)
    runner = Runner(store)
    agotadas: list[tuple[str, int]] = []
    reglas = revision.Reglas(al_tope=lambda s, e, a: agotadas.append((e.task, e.intentos)))
    for _ in range(revision.MAX_REVISIONES):
        assert _revisar(store, runner, reglas=reglas)[0].accion == "lanzada"
        _acabar(store)
    assert _revisar(store, runner, reglas=reglas)[0].accion == "agotada"
    assert agotadas == [("T-1", 3)] and len(store.list("sessions")) == 3
    doc = store.get("tasks", "T-1")
    assert doc is not None
    lane = {**doc["data"]["lane"], "session": "w-2"}  # otro run la trabajó
    store.update("tasks", "T-1", {"lane": lane}, doc["version"])
    assert _revisar(store, runner, reglas=reglas)[0].accion == "lanzada"


def test_una_revision_cortada_no_gasta_intento(store: Store) -> None:
    _entregada(store)
    runner = Runner(store)
    _revisar(store, runner)
    _acabar(store)
    sesion = store.get("sessions", "rev-0")
    assert sesion is not None
    store.update("sessions", "rev-0", {"cortada": True}, sesion["version"])
    (e,) = revision.pendientes(store).entregas
    assert e.intentos == 0


@pytest.mark.parametrize("falla", ["sesion", "run"])
def test_si_no_arranca_el_lane_queda_como_estaba(store: Store, falla: str) -> None:
    """Si falla, la tarea queda en manos de una revisión que no existe."""
    _entregada(store)
    antes = _datos(store, "tasks", "T-1")
    (r,) = _revisar(store, Runner(store, falla))
    assert r.accion == "saltada" and str(r.motivo).startswith("no se pudo lanzar: sin ")
    assert _datos(store, "tasks", "T-1") == antes
    (e,) = revision.pendientes(store).entregas
    assert e.intentos == (1 if falla == "run" else 0)  # la sesión que quedó cuenta


def test_no_pisa_una_tarea_que_cambio(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    _entregada(store)
    real = store.get

    def get(coll: str, id_: str, *a: Any, **k: Any) -> Any:
        doc = real(coll, id_, *a, **k)
        if doc is not None and coll == "tasks":
            monkeypatch.setattr(store, "get", real)
            store.update(coll, id_, {"pisada": True}, doc["version"])
        return doc

    monkeypatch.setattr(store, "get", get)
    (r,) = _revisar(store, Runner(store))
    assert r == revision.Resultado("web", "T-1", "saltada", "conflicto de versión al reclamar")
    assert store.list("sessions") == []


def test_lanzar_una_entrega_que_ya_no_es_la_misma_no_escribe(store: Store) -> None:
    _entregada(store)
    lanzar = revision.lanzar(store, Runner(store), "web", "T-1", VIEJA, AHORA)
    assert asyncio.run(lanzar) == "ya no está en revisión"
    assert store.list("sessions") == []


def test_las_de_un_proyecto_sin_configurar_se_saltan(store: Store) -> None:
    _entregada(store)
    (r,) = _revisar(store, Runner(store), scopes=())
    assert (r.accion, r.motivo) == ("saltada", "sin repo")
    assert store.list("sessions") == []


def test_lo_propio_entra_por_las_reglas(store: Store) -> None:
    _entregada(store)
    runner = Runner(store)
    textos = replace(revision.Textos(), por="yo", nota="mirando", titulo="Mira {tid}")
    reglas = revision.Reglas(
        textos=textos,
        revisor=lambda scope, task: "otra",
        prompt=lambda tid: f"/mira {tid}",
        marcas={"tamano": "S"},
    )
    _revisar(store, runner, reglas=reglas)
    lane = _datos(store, "tasks", "T-1")["lane"]
    sesion = _datos(store, "sessions", "rev-0")
    assert (lane["by"], lane["note"]) == ("otra", "mirando")
    assert (sesion["title"], sesion["tamano"]) == ("Mira T-1", "S")
    assert runner.prompts[0][0] == "/mira T-1"


def test_las_skills_de_tareas_existen_y_usan_comandos_del_cli() -> None:
    """Si falla, el prompt de serie pide una skill que no está o una skill enseña un comando
    que no existe."""
    plugin, nombre = revision.SKILL.split(":")
    assert plugin == "bandeja" and (SKILLS_PLUGIN / "skills" / nombre / "SKILL.md").is_file()
    for skill in ("trabajar-tarea", nombre):
        texto = (SKILLS_PLUGIN / "skills" / skill / "SKILL.md").read_text("utf-8")
        assert f"name: {skill}\n" in texto
        ordenes = re.findall(r"`(bandeja tablero [^`]+)`", texto)
        assert ordenes
        for orden in ordenes:
            argv = orden.split()[1:]
            argv = [re.sub(r"^'?<.*>'?$", "1", a) for a in argv]
            _parser().parse_args(argv)


def test_la_pregunta_de_una_tarea_pide_lenguaje_llano_coste_y_riesgo() -> None:
    """Si falla, la skill vuelve a pedir solo texto, opciones y recomendación, y la carta de una
    tarea puede callar lo que cuesta o lo que se arriesga."""
    texto = (SKILLS_PLUGIN / "skills" / "trabajar-tarea" / "SKILL.md").read_text("utf-8")
    regla = " ".join(texto.split("## Parar sin terminar")[1].split("\n## ")[0].split())
    for pide in ("no programa", "qué pasa si acepta", "cuánto cuesta", "qué riesgo corre"):
        assert pide in regla
