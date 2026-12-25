"""Reportes por proyecto (apagados de fábrica) y el árbol de objetivos."""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import CLAVE, USUARIO, WEB, RunnerFalso, config, png
from starlette.testclient import TestClient
from test_runner import FAKE

from bandeja import circulo, circulo_ext, objetivos_ext, reportes, reportes_ext
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.extensiones import GASTOS_SUELTOS, Nucleo, Registro
from bandeja.runner import Runner
from bandeja.store import Store
from bandeja.visuales import Visuales

# Un martes: el último periodo terminado es del 8 al 14 de junio de 2026.
AHORA = datetime(2026, 6, 16, 12, tzinfo=UTC)


class ConResumen(RunnerFalso):
    def __init__(self, store: Store, respuesta: str | None) -> None:
        super().__init__(store)
        self.respuesta, self.pedidos = respuesta, []

    async def resumir(self, texto: str, sistema: str, scope: str | None = None) -> str | None:
        self.pedidos.append(texto)
        if self.respuesta is None:
            raise OSError("sin cuota")
        return self.respuesta


def sembrar(store: Store, tmp: Path) -> None:
    png(tmp / "portada.png", 1)
    vid = Visuales(tmp / "v", [tmp]).guardar_fichero(tmp / "portada.png", "Portada", "")["id"]
    tareas = {
        "A-1": {
            "title": "Portada nueva",
            "status": "done",
            "doneOn": "2026-06-10",
            "deliverable": {"done": ["Publicada"], "visuales": [vid]},
        },
        "A-2": {
            "title": "¿Qué precio?",
            "status": "blocked-question",
            "question": {"text": "¿9 o 12?", "to": "yo"},
        },
        "A-3": {"title": "De antes", "status": "done", "doneOn": "2026-05-01"},
    }
    for tid, t in tareas.items():
        store.set("tasks", tid, {"scope": "demo", **t}, None)


async def _ronda(n: Nucleo) -> None:
    extension = reportes_ext.extension(n.cfg)
    await extension.trabajos[0].fn(n, AHORA)
    f = n.extra.get("reportes")
    if f:
        await asyncio.gather(*f.en_curso.values())


@pytest.mark.parametrize(
    "respuesta",
    ['```json\n{"titular": "La portada ya está", "resumen": ["Portada publicada."]}\n```', None],
    ids=["con-claude", "claude-falla"],
)
def test_solo_encendido_sale_un_reporte_y_una_sola_vez(
    tmp_path: Path, respuesta: str | None
) -> None:
    """Si gastara suscripción apagado, o en cada vuelta, el usuario se quedaría sin cuota sin
    pedirlo; si Claude falla, el reporte tiene que salir igual con lo que dice el tablero."""
    store = Store(tmp_path / "t.db")
    sembrar(store, tmp_path)
    runner = ConResumen(store, respuesta)
    n = Nucleo(store=store, cfg=config(tmp_path), runner=runner)
    asyncio.run(_ronda(n))
    assert store.list(reportes.COLECCION) == [] and runner.pedidos == []

    reportes.encender(store, "demo", "semanal", True)
    asyncio.run(_ronda(n))
    asyncio.run(_ronda(n))
    (doc,) = store.list(reportes.COLECCION)
    d = doc["data"]
    assert (d["desde"], d["hasta"]) == ("2026-06-08", "2026-06-14")
    assert [h["id"] for h in d["hecho"]] == ["A-1"] and d["hechoTotal"] == 1
    assert [e["id"] for e in d["espera"]] == ["A-2"]
    assert [v["clase"] for v in d["ver"]] == ["imagen"]
    assert d["titular"] == ("La portada ya está" if respuesta else "")
    assert len(runner.pedidos) == 1


def test_un_reinicio_no_repite_la_llamada_y_el_manual_no_quita_el_del_lunes(
    tmp_path: Path,
) -> None:
    """Si el reporte solo se guardara al volver Claude, reiniciar a media llamada la pagaría dos
    veces; si el hecho a mano usara el id del automático, el lunes no saldría y se perdería lo
    cerrado después."""
    store = Store(tmp_path / "t.db")
    sembrar(store, tmp_path)
    reportes.encender(store, "demo", "semanal", True)

    class Colgado(ConResumen):
        async def resumir(self, texto: str, sistema: str, scope: str | None = None) -> str | None:
            self.pedidos.append(texto)
            await asyncio.sleep(3600)
            return None

    colgado = Colgado(store, None)

    async def cortado() -> None:
        n = Nucleo(store=store, cfg=config(tmp_path), runner=colgado)
        await reportes_ext.extension(n.cfg).trabajos[0].fn(n, AHORA)
        await asyncio.sleep(0.05)
        for t in n.extra["reportes"].en_curso.values():
            t.cancel()

    asyncio.run(cortado())
    despues = ConResumen(store, None)
    asyncio.run(_ronda(Nucleo(store=store, cfg=config(tmp_path), runner=despues)))
    assert len(colgado.pedidos) == 1 and despues.pedidos == []

    domingo = datetime(2026, 6, 21, 12, tzinfo=UTC)
    runner = ConResumen(store, None)
    n = Nucleo(store=store, cfg=config(tmp_path), runner=runner)

    async def a_mano() -> None:
        f = reportes_ext._fabrica(n)
        f.lanzar("demo", "semanal", domingo, auto=False)
        await asyncio.gather(*f.en_curso.values())

    asyncio.run(a_mano())
    despues_del_manual = {"scope": "demo", "title": "Domingo tarde", "status": "done"}
    store.set("tasks", "A-4", {**despues_del_manual, "doneOn": "2026-06-21"}, None)

    async def lunes() -> None:
        ext = reportes_ext.extension(n.cfg)
        await ext.trabajos[0].fn(n, datetime(2026, 6, 22, 12, tzinfo=UTC))
        await asyncio.gather(*n.extra["reportes"].en_curso.values())

    asyncio.run(lunes())
    auto = store.get(reportes.COLECCION, "semanal~demo~2026-06-21")
    assert auto and [h["id"] for h in auto["data"]["hecho"]] == ["A-4"]


def test_lo_que_escriba_claude_en_goals_no_tumba_el_arbol_y_lo_quitado_se_oculta(
    cliente: tuple[TestClient, Store],
) -> None:
    """Un `parent` raro dejaba sin datos a todos los proyectos; y un objetivo quitado seguía en la
    vista del proyecto, que solo mira `oculto`."""
    c, store = cliente
    raro = {"scope": "demo", "title": "Raro", "horizon": "semana", "parent": ["x"]}
    store.set("goals", "raro", raro, None)
    r = c.get("/api/arbol")
    assert r.status_code == 200, r.text
    (o,) = r.json()["proyectos"][0]["objetivos"]
    assert o["parent"] is None

    cuerpo = {"if_version": o["version"], "status": "abandonado"}
    assert c.patch("/api/arbol/raro", json=cuerpo).json()["proyectos"][0]["objetivos"] == []
    assert store.get("goals", "raro")["data"]["oculto"] is True  # type: ignore[index]


@pytest.fixture
def cliente(tmp_path: Path) -> Iterator[tuple[TestClient, Store]]:
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    crear_usuario(tmp_path / "auth.json", USUARIO, CLAVE)
    registro = Registro([objetivos_ext.extension(cfg), reportes_ext.extension(cfg)])
    app = crear_app(
        store,
        RunnerFalso(store),
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=WEB,
        usuario=USUARIO,
        registro=registro,
    )
    with TestClient(app, base_url="https://127.0.0.1") as c:
        r = c.post("/login", json={"usuario": USUARIO, "password": CLAVE})
        c.headers["x-csrf"] = r.json()["csrf"]
        yield c, store


def test_una_tarea_cuelga_de_la_semana_y_cuenta_en_su_mes(
    cliente: tuple[TestClient, Store],
) -> None:
    """Si el enlace no se guardara o el mes no sumara lo de sus semanas, el árbol mentiría; y una
    tarea no puede colgar del objetivo de otro proyecto."""
    c, store = cliente
    store.set("tasks", "A-1", {"scope": "demo", "title": "Portada", "status": "done"}, None)
    store.set("goals", "ajeno", {"scope": "otro", "title": "Ajeno"}, None)

    def arbol(r: Any) -> dict[str, Any]:
        assert r.status_code == 200, r.text
        return r.json()["proyectos"][0]

    mes = arbol(c.post("/api/arbol", json={"scope": "demo", "title": "Vender", "horizon": "mes"}))
    mid = mes["objetivos"][0]["id"]
    nuevo = {"scope": "demo", "title": "Portada lista", "horizon": "semana", "parent": mid}
    p = arbol(c.post("/api/arbol", json=nuevo))
    sid = next(o["id"] for o in p["objetivos"] if o["horizon"] == "semana")
    assert [t["id"] for t in p["sinObjetivo"]] == []  # las hechas no se piden colgar

    assert c.put("/api/arbol-tarea/A-1", json={"goal": "ajeno"}).status_code == 400
    p = arbol(c.put("/api/arbol-tarea/A-1", json={"goal": sid}))
    assert store.get("tasks", "A-1")["data"]["goal"] == sid  # type: ignore[index]
    assert "updatedAt" not in store.get("tasks", "A-1")["data"]  # type: ignore[index]
    por_id = {o["id"]: o for o in p["objetivos"]}
    assert (por_id[mid]["hechas"], por_id[mid]["total"]) == (1, 1)

    p = arbol(c.put("/api/arbol-tarea/A-1", json={"goal": None}))
    assert "goal" not in store.get("tasks", "A-1")["data"]  # type: ignore[index]


def test_el_resumen_cuenta_en_el_gasto_del_proyecto_y_respeta_su_limite(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El resumen no es un run: sin apuntarlo aparte, el límite del proyecto no lo vería y los
    reportes gastarían suscripción por encima de él."""
    argv_log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(argv_log))
    monkeypatch.setenv("FAKE_CLAUDE_RESULTADO", '{"titular": "Hecho", "resumen": ["Una."]}')
    cfg = config(tmp_path).model_copy(update={"runs": tmp_path_factory.mktemp("estado") / "runs"})
    store = Store(tmp_path / "t.db")
    sembrar(store, tmp_path)
    registro = Registro([circulo_ext.extension(cfg)])
    runner = Runner(store, cfg, tmp_path, str(FAKE), registro=registro)
    n = Nucleo(store=store, cfg=cfg, runner=runner, registro=registro)

    async def a_mano() -> dict[str, Any]:
        f = reportes_ext._fabrica(n)
        f.lanzar("demo", "semanal", AHORA, auto=False)
        await asyncio.gather(*f.en_curso.values())
        (doc,) = store.list(reportes.COLECCION)
        return doc["data"]

    assert asyncio.run(a_mano())["titular"] == "Hecho"
    (gasto,) = store.list(GASTOS_SUELTOS)
    gastado = circulo.consumo(store, datetime.now(UTC))["demo"]
    assert gastado == circulo.millones(gasto["data"]["tokens"]) > 0

    circulo.fijar(cfg, store, "demo", gastado)  # justo en el límite
    antes = argv_log.read_text()
    d = asyncio.run(a_mano())
    assert d["frenado"] and d["titular"] == "" and d["hechoTotal"] == 1
    assert argv_log.read_text() == antes and len(store.list(GASTOS_SUELTOS)) == 1
