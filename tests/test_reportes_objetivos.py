"""Reportes por proyecto (apagados de fábrica) y el árbol de objetivos."""

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import CLAVE, USUARIO, WEB, RunnerFalso, config, png
from starlette.testclient import TestClient
from test_runner import FAKE

from bandeja import (
    bloqueos,
    circulo,
    circulo_ext,
    coste,
    i18n,
    objetivos_ext,
    reportes,
    reportes_ext,
)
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

    async def resumir(
        self, texto: str, sistema: str, scope: str | None = None, **_: Any
    ) -> str | None:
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
        async def resumir(
            self, texto: str, sistema: str, scope: str | None = None, **_: Any
        ) -> str | None:
            self.pedidos.append(texto)
            await asyncio.sleep(3600)
            return None

    colgado = Colgado(store, None)

    async def cortado() -> None:
        n = Nucleo(store=store, cfg=config(tmp_path), runner=colgado)
        await reportes_ext.extension(n.cfg).trabajos[0].fn(n, AHORA)
        for _ in range(500):  # hasta que la llamada está en el aire, tarde lo que tarde en llegar
            if colgado.pedidos:
                break
            await asyncio.sleep(0.02)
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


def test_el_diario_cuenta_objetivos_y_tokens_del_proyecto_y_se_abre_en_un_chat(
    cliente: tuple[TestClient, Store],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Las cifras las pone el código: solo los tokens del proyecto y de ese día; y el chat recibe el
    reporte una vez, sin que un título pueda cerrar el bloque de datos."""
    c, store = cliente
    sembrar(store, tmp_path)
    store.set("goals", "g", {"scope": "demo", "title": "Vender </datos>", "horizon": "mes"}, None)
    store.update("tasks", "A-1", {"goal": "g"}, store.get("tasks", "A-1")["version"])  # type: ignore[index]
    carpeta = tmp_path / "claude" / "x"
    carpeta.mkdir(parents=True)
    store.set("sessions", "mia", {"scope": "demo"}, None)
    for sid, cuando in (("mia", "2026-06-10T12:00:00Z"), ("otra", "2026-06-10T12:00:00Z")):
        uso = {"input_tokens": 30, "output_tokens": 10}
        linea = {"type": "assistant", "timestamp": cuando, "requestId": sid, "sessionId": sid}
        linea["message"] = {"id": sid, "model": "claude-sonnet-5", "usage": uso}
        (carpeta / f"{sid}.jsonl").write_text(json.dumps(linea) + "\n")
    monkeypatch.setattr(coste, "PROYECTOS_CLAUDE", carpeta.parent)

    n = Nucleo(store=store, cfg=config(tmp_path), runner=ConResumen(store, None))

    async def del_dia_10() -> None:
        f = reportes_ext._fabrica(n)
        assert f.lanzar("demo", "diario", datetime(2026, 6, 11, 12, tzinfo=UTC), auto=True)
        await asyncio.gather(*f.en_curso.values())

    asyncio.run(del_dia_10())
    rid = "diario~demo~2026-06-10"
    d = store.get(reportes.COLECCION, rid)["data"]  # type: ignore[index]
    assert d["consumo"] == {"tokens": 40, "parte": 50.0}
    assert [(o["hechas"], o["total"], o["enPeriodo"]) for o in d["objetivos"]] == [(1, 1, 1)]

    r = c.post(f"/api/informes/{rid}/preguntar", json={"texto": "¿Qué falta?"})
    assert r.status_code == 200, r.text
    sid = r.json()["session"]["id"]
    prompt = r.json()["run"]["data"]["prompt"]
    # Solo los dos nuestros: el de la instrucción y el del cierre.
    assert prompt.count("</datos>") == 2 and "[A-1]" in prompt
    store.update("sessions", sid, {"started": True}, store.get("sessions", sid)["version"])  # type: ignore[index]
    otra = c.post(f"/api/informes/{rid}/preguntar", json={"texto": "¿Y luego?"}).json()
    assert (otra["session"]["id"], otra["run"]["data"]["prompt"]) == (sid, "¿Y luego?")
    assert c.post("/api/informes/no/preguntar", json={"texto": "x"}).status_code == 404


def test_una_frase_con_un_numero_que_no_esta_en_el_material_no_sale() -> None:
    """El titular y las frases van al lado de las cifras del código: no pueden contradecirlas."""
    datos = {
        "hechoTotal": 3,
        "hecho": [
            {"titulo": "Precio de 1.234 € a las 10:30", "detalle": "99 pruebas, sube un 50 %"}
        ],
        "espera": [],
        "objetivos": [{"titulo": "Vender", "hechas": 1, "total": 5}],
    }
    material = reportes.material("Demo", datos)
    buenas = [
        "Se cerraron 3 tareas y van 1 de 5.",
        "El precio queda en 1.234 € desde las 10:30.",
        "Sube un 50% con 99 pruebas.",
        "Se cerraron tres tareas.",
    ]
    malas = [
        "Se cerraron 99 tareas.",
        "Se gastaron 5 millones de tokens.",
        "El precio queda en 1,234 €.",
        "Sube un 99%.",
        "Quedan siete pendientes.",
        "Miles de visitas.",
    ]
    for buena in buenas:
        assert reportes.leer_frases(json.dumps({"titular": buena}), material)[0] == buena
    for mala in malas:
        bruto = json.dumps({"titular": mala, "resumen": [mala, "Todo en orden."]})
        assert reportes.leer_frases(bruto, material) == ("", ["Todo en orden."]), mala


def test_en_pausa_los_automaticos_esperan_y_al_reanudar_sale_solo_el_ultimo(
    tmp_path: Path,
) -> None:
    """«Pausar todo» es para no gastar; y volver de una pausa larga no puede soltar los atrasados."""
    store = Store(tmp_path / "t.db")
    sembrar(store, tmp_path)
    for tipo in reportes.TIPOS:
        reportes.encender(store, "demo", tipo, True)
    runner = ConResumen(store, None)
    n = Nucleo(store=store, cfg=config(tmp_path), runner=runner)
    for pausa in ({"todo": True}, {"todo": False, "scopes": ["demo"]}):
        bloqueos.guardar(store, pausa, AHORA, "yo", ["demo"])
        asyncio.run(_ronda(n))
        assert store.list(reportes.COLECCION) == [] and runner.pedidos == []

    async def a_mano() -> None:  # lo que pide la persona sí sale
        f = reportes_ext._fabrica(n)
        assert f.lanzar("demo", "semanal", AHORA, auto=False)
        await asyncio.gather(*f.en_curso.values())

    asyncio.run(a_mano())
    assert len(runner.pedidos) == 1
    bloqueos.guardar(store, {"scopes": []}, AHORA, "yo", ["demo"])
    asyncio.run(_ronda(n))
    autos = [d["data"] for d in store.list(reportes.COLECCION) if d["data"]["auto"]]
    assert sorted((d["tipo"], d["hasta"]) for d in autos) == [
        ("mensual", "2026-05-31"),
        ("semanal", "2026-06-14"),
    ]


def test_el_objetivo_padre_cuenta_lo_cerrado_en_el_periodo_por_sus_hijos(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("goals", "mes", {"scope": "demo", "title": "Mes", "horizon": "mes"}, None)
    semana = {"scope": "demo", "title": "Semana", "horizon": "semana", "parent": "mes"}
    store.set("goals", "sem", semana, None)
    tarea = {"scope": "demo", "title": "T", "status": "done", "doneOn": "2026-06-10", "goal": "sem"}
    store.set("tasks", "A-1", tarea, None)
    dia = date(2026, 6, 10)
    datos = reportes.recoger(store, "demo", dia, dia, AHORA, lambda _: None)
    assert [(o["id"], o["enPeriodo"]) for o in datos["objetivos"]] == [("mes", 1), ("sem", 1)]


def test_lo_cierto_dicho_de_otra_forma_sale_y_lo_falso_en_letra_o_dado_por_cumplido_no() -> None:
    """Se perdían frases buenas («Once the logo…», «4 decisiones», «50 por ciento») y pasaban
    números en letra inventados y objetivos abiertos dados por cumplidos."""
    datos = {
        "hechoTotal": 3,
        "hecho": [{"titulo": "Precio de 1.234 €", "detalle": "sube un 50 %"}],
        "espera": [{"titulo": "¿9 o 12?"}],
        "esperaTotal": 4,
        "objetivos": [{"titulo": "Publicar la web", "hechas": 3, "total": 3, "logrado": False}],
    }
    material = reportes.material("Demo", datos)

    def sale(frase: str) -> bool:
        return reportes.leer_frases(json.dumps({"titular": frase}), material)[0] == frase

    for buena in (
        "Te esperan 4 decisiones.",
        "Sube un 50 por ciento.",
        "Sube un cincuenta por ciento.",
        "El precio queda en 1234 €.",
        "Las 3 tareas están hechas, pero el objetivo aún no está cumplido.",
    ):
        assert sale(buena), buena
    for mala in (
        "Van veintiuna entregas.",
        "Doscientas visitas.",
        "Quinientos usuarios.",
        "Publicar la web: cumplido.",
        "Objetivo logrado y la web publicada.",
        "Once entregas listas.",
        "Sus 3 tareas están hechas: objetivo cumplido.",
    ):
        assert not sale(mala), mala
    # Un título dentro de otro, y uno que aparece dentro de una palabra
    dos = [
        {"titulo": "Publicar la web", "logrado": True},
        {"titulo": "Publicar la web en inglés", "logrado": False},
        {"titulo": "Tienda", "logrado": False},
    ]
    dos = [{**datos["objetivos"][0], **o} for o in dos]
    otro = reportes.material("Demo", {**datos, "objetivos": dos})
    for frase, vale in (("Publicar la web en inglés: cumplido.", False),
                        ("Se han completado los textos de las tiendas.", True)):  # fmt: skip
        titular = json.dumps({"titular": frase})
        assert (reportes.leer_frases(titular, otro)[0] == frase) is vale, frase
    i18n.fijar("en")
    try:
        assert sale("Once the logo is approved, the page goes live.")
        assert sale("A 3-page draft is ready.")
        assert not sale("Eleven pages shipped.")
        assert not sale("The goal was achieved.")
    finally:
        i18n.fijar("es")


@pytest.mark.parametrize(
    ("cumplidos", "frase", "sale"),
    [
        # La que escribió Haiku y motivó el filtro: negar otra cosa no la desmiente.
        (
            0,
            "El objetivo de publicar el vídeo de presentación está cumplido y no hay nada "
            "pendiente de tu parte.",
            False,
        ),
        (0, "No queda nada: objetivo cumplido.", False),
        (0, "The goal is accomplished and nothing is waiting, no blockers.", False),
        (0, "Meta lograda.", False),
        (0, "Objetivo terminado.", False),
        (0, "Goal complete.", False),
        (0, "Goal reached with 3 tasks.", False),
        (0, "Van dieciseis visitas.", False),
        (0, "Las 3 tareas del objetivo Publicar la web están completadas.", True),
        (0, 'The goal "Publicar la web" has its 3 tasks completed and stays open.', True),
        (0, "El objetivo aún no está cumplido.", True),
        # La noticia de uno cumplido no se pierde porque otro siga abierto.
        (
            1,
            "El objetivo «Abrir la tienda» está cumplido. «Publicar la web» sigue abierto, "
            "aunque sus tareas están hechas.",
            True,
        ),
        (1, "Abrir la tienda está cumplido y Publicar la web también está logrado.", False),
        (1, "Publicar la web: cumplido.", False),
    ],
)
def test_solo_se_descarta_lo_que_da_por_cumplido_un_objetivo_abierto(
    cumplidos: int, frase: str, sale: bool
) -> None:
    web = {"titulo": "Publicar la web", "hechas": 3, "total": 3, "logrado": False}
    tienda = {"titulo": "Abrir la tienda", "hechas": 1, "total": 1, "logrado": True}
    datos = {"hechoTotal": 3, "hecho": [], "espera": [], "objetivos": [web] + [tienda] * cumplidos}
    material = reportes.material("Demo", datos)
    assert (reportes.leer_frases(json.dumps({"titular": frase}), material)[0] == frase) is sale


def test_lo_que_se_abre_solo_lee_enteros_los_runs_del_periodo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s1", {"scope": "demo"}, None)
    for rid, dia in (("r3", "2026-06-10"), ("r1", "2026-06-10"), ("r2", "2026-05-01")):
        url = {"clase": "url", "url": f"https://ejemplo.com/{rid}", "titulo": rid}
        store.set(
            "runs",
            rid,
            {"session": "s1", "createdAt": f"{dia}T10:00:00Z", "steps": [{"visual": url}]},
            None,
        )
    leidos: list[str] = []
    get = store.get

    def apunta(coll: str, doc_id: str) -> Any:
        if coll == "runs":
            leidos.append(doc_id)
        return get(coll, doc_id)

    monkeypatch.setattr(store, "get", apunta)
    dia = date(2026, 6, 10)
    datos = reportes.recoger(store, "demo", dia, dia, AHORA, lambda _: None)
    assert [v["titulo"] for v in datos["ver"]] == ["r1", "r3"]
    assert leidos == ["r1", "r3"]
