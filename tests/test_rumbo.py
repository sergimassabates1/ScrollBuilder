"""La carta «Rumbo»: apagada de serie, una por periodo y solo si algo cambió, respeta las pausas y
cambia qué va primero con un toque que se puede deshacer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, _mundo
from test_automaticas_web import _cliente, _datos_cfg

from bandeja import automaticas, bloqueos, rumbo, uso
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

HOY = datetime(2026, 3, 10, 12, 0).astimezone()


@pytest.fixture
def mundo(tmp_path: Path) -> tuple[Store, Config]:
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "proyectos": {
                p: {"repo": str(tmp_path), "name": n}
                for p, n in (("web", "Tienda"), ("blog", "Blog"))
            },
        }
    )
    for tid, scope, datos in (
        ("T-1", "web", {"priority": 1, "createdAt": "2026-01-01"}),
        ("T-2", "web", {"priority": 3, "createdAt": "2026-01-02"}),
        ("T-3", "blog", {"priority": 3, "createdAt": "2026-01-03"}),
    ):
        tarea = {"title": f"Tarea {tid}", "scope": scope, "status": "frontier", "owner": "claude"}
        store.set("tasks", tid, {**tarea, **datos}, None)
    rumbo._guardar(store, {"frecuencia": "dia"})
    return store, cfg


def preparar(mundo: tuple[Store, Config], cuando: datetime = HOY) -> bool:
    return rumbo.preparar(mundo[0], mundo[1], Registro(), cuando)


def tarjetas(mundo: tuple[Store, Config], cuando: datetime = HOY) -> list[dict[str, Any]]:
    return rumbo.tarjetas(mundo[0], mundo[1], Registro(), None, cuando)


def carta(mundo: tuple[Store, Config], cuando: datetime = HOY) -> dict[str, Any]:
    [c] = tarjetas(mundo, cuando)
    return c


def cambiar(store: Store, tid: str, **datos: Any) -> None:
    doc = store.get("tasks", tid)
    assert doc is not None
    store.update("tasks", tid, datos, doc["version"])


def preguntar(store: Store, tid: str, **datos: Any) -> None:
    pregunta = {"to": "yo", "text": "¿Sigo?"}
    cambiar(store, tid, status="blocked-question", question=pregunta, **datos)


def test_apagada_de_serie_y_una_por_periodo_solo_con_cambios(mundo: tuple[Store, Config]) -> None:
    store = mundo[0]
    rumbo._guardar(store, {"frecuencia": None})
    assert not preparar(mundo) and tarjetas(mundo) == []
    rumbo._guardar(store, {"frecuencia": "dia"})
    assert not preparar(mundo, HOY.replace(hour=7))  # antes de las 8 no sale
    assert preparar(mundo)
    c = carta(mundo)
    assert c["primero"]["id"] == "T-1" and [t["id"] for t in c["otras"]] == ["T-2"]
    assert c["queda"] is None  # sin dato de uso no se inventa
    store.set("tasks", "T-9", {"title": "x", "scope": "web", "status": "done"}, None)
    assert not preparar(mundo, HOY + timedelta(hours=1))  # la de hoy ya salió
    manana = HOY + timedelta(days=1)
    uso.registrar(store, {"rateLimitType": "seven_day", "utilization": 0.4}, "prueba")
    assert not preparar(mundo, manana)  # solo cambió el uso: nada nuevo que contar
    preguntar(store, "T-3")
    assert preparar(mundo, manana)
    c = carta(mundo, manana)
    assert c["queda"] == 60 and c["proyectos"][1]["esperan"] == ["T-3"]


def test_respeta_pausar_todo_y_el_proyecto_en_pausa(mundo: tuple[Store, Config]) -> None:
    store, cfg = mundo
    bloqueos.guardar(store, {"todo": True}, HOY, "yo", cfg.scopes)
    assert not preparar(mundo)
    bloqueos.guardar(store, {"todo": False, "scopes": ["web"]}, HOY, "yo", cfg.scopes)
    assert preparar(mundo)
    c = carta(mundo)
    assert [p["id"] for p in c["proyectos"]] == ["blog"] and c["primero"]["scope"] == "blog"
    bloqueos.guardar(store, {"todo": True}, HOY, "yo", cfg.scopes)
    assert tarjetas(mundo) == []  # la que ya salió tampoco se enseña


def test_primero_otra_cambia_prioridades_y_se_deshace(mundo: tuple[Store, Config]) -> None:
    store, cfg = mundo

    def prioridad(tid: str) -> Any:
        doc = store.get("tasks", tid)
        assert doc is not None
        return doc["data"].get("priority")

    assert preparar(mundo)
    with pytest.raises(rumbo.Cambiada):
        rumbo.primero(store, cfg, Registro(), "T-3", HOY)  # es de otro proyecto
    rumbo.primero(store, cfg, Registro(), "T-2", HOY)
    assert (prioridad("T-1"), prioridad("T-2"), prioridad("T-3")) == (2, 1, 3)
    rumbo.al_dia(store, cfg, Registro(), HOY)
    assert carta(mundo)["primero"]["id"] == "T-2"
    doc = store.get("tasks", "T-1")
    assert doc is not None
    store.update("tasks", "T-1", {"priority": 4}, doc["version"])  # alguien la cambia después
    rumbo.deshacer(store, HOY)
    assert (prioridad("T-1"), prioridad("T-2")) == (4, 3)


def test_una_carta_vieja_no_pisa_las_prioridades_cambiadas_despues(
    mundo: tuple[Store, Config],
) -> None:
    store, cfg = mundo
    assert preparar(mundo)
    doc = store.get("tasks", "T-1")
    assert doc is not None
    store.update("tasks", "T-1", {"priority": 2}, doc["version"])  # la persona, después
    with pytest.raises(rumbo.Cambiada):
        rumbo.primero(store, cfg, Registro(), "T-2", HOY)
    otra = store.get("tasks", "T-2")
    assert otra is not None and otra["data"]["priority"] == 3
    rumbo.al_dia(store, cfg, Registro(), HOY)
    assert carta(mundo)["prioridades"] == {"T-1": 2, "T-2": 3, "T-3": 3}
    rumbo.primero(store, cfg, Registro(), "T-2", HOY)  # con la carta al día, sí


def test_por_la_web_una_carta_vieja_se_avisa_y_se_actualiza(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path, extension(Config.model_validate(_datos_cfg(tmp_path))))
    store = Store(tmp_path / "t.db")
    for tid in ("T-2", "T-3"):
        tarea = {"title": tid, "scope": "web", "status": "frontier", "owner": "claude"}
        store.set("tasks", tid, {**tarea, "priority": 3}, None)
    assert c.put("/api/rumbo", json={"frecuencia": "dia"}, headers=csrf).status_code == 200
    [vieja] = c.get("/api/bandeja").json()["rumbo"]
    otra = vieja["otras"][0]["id"]
    primera = vieja["primero"]["id"]
    doc = store.get("tasks", primera)
    assert doc is not None
    store.update("tasks", primera, {"priority": 1}, doc["version"])  # la persona, después
    cuerpo = {"periodo": vieja["id"], "primero": otra}
    r = c.put("/api/rumbo/carta", json=cuerpo, headers=csrf)
    assert r.status_code == 409 and "no he tocado nada" in r.json()["error"]
    [nueva] = c.get("/api/bandeja").json()["rumbo"]
    assert nueva["prioridades"][primera] == 1
    cuerpo["primero"] = nueva["otras"][0]["id"]
    assert c.put("/api/rumbo/carta", json=cuerpo, headers=csrf).status_code == 200
    assert c.get("/api/bandeja").json()["rumbo"] == []


def test_la_carta_dice_la_semana_de_ahora(mundo: tuple[Store, Config]) -> None:
    store = mundo[0]
    renueva = int((HOY + timedelta(days=2)).timestamp())
    info = {"rateLimitType": "seven_day", "utilization": 0.6, "resetsAt": renueva}
    uso.registrar(store, info, "prueba")
    assert preparar(mundo) and carta(mundo)["queda"] == 40
    despues = carta(mundo, HOY + timedelta(days=7))  # esa semana ya acabó
    assert despues["queda"] is None and despues["renueva"] is None
    doc = store.get(uso.COLECCION, uso.DOC)
    assert doc is not None
    semana = {"utilization": 1.04, "resetsAt": None}
    store.update(uso.COLECCION, uso.DOC, {"windows": {"seven_day": semana}}, doc["version"])
    assert carta(mundo)["queda"] == 0


def test_la_carta_dice_lo_que_va_primero_ahora(mundo: tuple[Store, Config]) -> None:
    store = mundo[0]
    assert preparar(mundo) and carta(mundo)["primero"]["id"] == "T-1"
    cambiar(store, "T-1", status="done")
    assert carta(mundo)["primero"]["id"] == "T-2"


def test_la_carta_no_cuenta_lo_dejado_para_mas_tarde(mundo: tuple[Store, Config]) -> None:
    store = mundo[0]
    preguntar(store, "T-2")
    preguntar(store, "T-3")
    assert preparar(mundo)
    assert [p["esperan"] for p in carta(mundo)["proyectos"]] == [["T-2"], ["T-3"]]
    cambiar(store, "T-3", snoozeUntil=(HOY + timedelta(days=1)).isoformat())
    assert [p["esperan"] for p in carta(mundo)["proyectos"]] == [["T-2"], []]


def test_con_todo_en_pausa_no_queda_una_carta_vacia(mundo: tuple[Store, Config]) -> None:
    store, cfg = mundo
    assert preparar(mundo)
    bloqueos.guardar(store, {"scopes": ["web", "blog"]}, HOY, "yo", cfg.scopes)
    assert tarjetas(mundo) == []


# --- el plan en orden ------------------------------------------------------------------------------


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    mundo = _mundo(tmp_path)
    mundo.encender("web", a_la_vez=3)
    mundo.uso()
    return mundo


def plan(m: Mundo) -> dict[str, Any]:
    p = automaticas.plan(m.store, m.nucleo.cfg, Registro(), m.ahora)
    assert p is not None
    return p


def test_el_plan_dice_lo_que_el_lanzador_hace_despues(m: Mundo) -> None:
    for n, prioridad in enumerate((3, 1, 2, 2, 3), start=1):
        m.tarea(f"T-{n}", priority=prioridad)
    previsto = plan(m)
    entran = [t["id"] for t in previsto["entran"]]
    assert previsto["pedidas"] == 3 and previsto["parado"] is None and previsto["libres"] == 0
    assert entran == ["T-2", "T-3", "T-4"] and previsto["enCola"] == 2
    assert m.pasada() and sorted(m.sesiones("task")) == sorted(entran)


def _frenos(m: Mundo, **frenos: Any) -> None:
    a = automaticas.leer(m.store)
    automaticas.guardar(
        m.store,
        proyectos=list(a.proyectos),
        a_la_vez=a.a_la_vez,
        limite=a.limite,
        repartir=a.repartir,
        if_version=a.version,
        conocidos=m.nucleo.cfg.scopes,
        **frenos,
    )


def test_el_plan_no_promete_la_que_paso_del_tope_por_tarea(m: Mundo) -> None:
    m.tarea("T-1", priority=1)
    m.pasada()
    m.acabar("failed", error="error_max_turns")
    for d in m.store.list("runs"):
        m.store.update("runs", d["id"], {"tokens": {"opus": {"output": 1_000_000}}}, d["version"])
    m.encender()
    m.pasada(61)  # apagadas, vuelve a la cola; al encenderlas otra vez, la persona pone el tope
    m.encender("web", a_la_vez=3)
    assert m.datos("T-1")["status"] == "frontier"
    m.tarea("T-2", priority=2)
    _frenos(m, tope_tarea=1)
    m.runner.reloj += timedelta(minutes=61)
    m.uso()
    previsto = plan(m)
    assert [t["id"] for t in previsto["entran"]] == ["T-2"]
    ficha = automaticas.ficha(m.store, m.nucleo.cfg, "T-1", m.ahora)
    assert ficha["motivo"] == automaticas.CORTE_TAREA
    antes = len(m.runner.lanzados)
    m.pasada()
    assert len(m.runner.lanzados) == antes + 1 and len(m.sesiones_de("T-2")) == 1


def test_el_plan_no_promete_la_revision_que_corto_el_limite(m: Mundo) -> None:
    m.tarea("T-1")
    _frenos(m, cortar=True)
    m.pasada()
    m.entregar("T-1")
    m.pasada()
    m.semana = 0.69
    m.pasada()  # corta la revisión
    m.semana = 0.67  # por debajo del corte, pero sin margen para seguir
    m.uso()
    assert plan(m)["revisiones"] == 0
    m.pasada()
    assert not m.vivos()
    m.semana = 0.1
    m.uso()
    assert plan(m)["revisiones"] == 1


def test_el_plan_dice_por_que_para_el_reparto_por_horas(m: Mundo) -> None:
    """Con una media de 1, entra una y la siguiente la frena el ritmo por horas."""
    m.encender("web", a_la_vez=3, repartir=True)
    _frenos(m, por_hora=True)
    m.renueva, m.semana = "2026-12-28T12:00:00Z", 0.36
    m.uso()
    m.store.set("config", "concurrencia", {"min": 1, "media": 1}, None)
    puntos = [
        {"at": (m.ahora - timedelta(hours=2)).isoformat(), "u": 0.26},
        {"at": m.ahora.isoformat(), "u": 0.36},
    ]
    m.store.set("uso", "historial", {"puntos": puntos}, None)
    for n in (1, 2, 3):
        m.tarea(f"T-{n}")
    previsto = plan(m)
    assert len(previsto["entran"]) == 1
    assert "deprisa" in str(previsto["parado"])


def test_el_plan_dice_cuanto_trabajo_falta_y_lo_que_no_arranca(m: Mundo) -> None:
    m.tarea("T-1")
    m.tarea("T-2", blockedBy=["T-1"])
    previsto = plan(m)
    assert [t["id"] for t in previsto["entran"]] == ["T-1"] and previsto["libres"] == 2
    assert previsto["noArrancan"] == "1 espera a otra"


def test_al_limite_no_entra_ninguna_pero_se_ve_el_orden(m: Mundo) -> None:
    m.semana = 0.99
    m.uso()
    m.tarea("T-1")
    previsto = plan(m)
    assert previsto["parado"] and previsto["entran"] == [] and previsto["libres"] == 0
    assert [t["id"] for t in previsto["despues"]] == ["T-1"] and previsto["enCola"] == 1
    assert not m.pasada() and m.sesiones("task") == []


def test_la_carta_lleva_el_plan_solo_con_tareas_automaticas(mundo: tuple[Store, Config]) -> None:
    store = mundo[0]
    assert preparar(mundo)
    assert carta(mundo)["plan"] is None
    store.set("config", "automaticas", {"proyectos": ["web"], "aLaVez": 3}, None)
    assert carta(mundo)["plan"]["pedidas"] == 3


def entregar(m: Mundo, tid: str) -> None:
    lane = {"session": None, "entregada": "2026-01-01T00:00:00Z"}
    m.tarea(tid, status="running", lane=lane)


@pytest.mark.parametrize(("entregas", "listas"), [(2, 3), (2, 1), (3, 0)])
def test_las_revisiones_van_antes_y_lo_previsto_es_lo_que_entra(
    m: Mundo, entregas: int, listas: int
) -> None:
    for n in range(entregas):
        entregar(m, f"E-{n}")
    for n in range(listas):
        m.tarea(f"T-{n}")
    previsto = plan(m)
    entran = [t["id"] for t in previsto["entran"]]
    assert previsto["revisiones"] == entregas
    assert previsto["libres"] == max(0, 3 - entregas - listas)
    m.pasada()
    assert len(m.sesiones("review")) == entregas and sorted(m.sesiones("task")) == sorted(entran)


def test_una_revision_al_tope_no_resta_hueco(m: Mundo, monkeypatch: pytest.MonkeyPatch) -> None:
    entregar(m, "E-1")
    monkeypatch.setattr(automaticas, "_que_revision", lambda *a: automaticas.PREGUNTAR)
    assert plan(m)["revisiones"] == 0


def test_una_tarea_mal_escrita_no_tumba_la_bandeja(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path, extension(Config.model_validate(_datos_cfg(tmp_path))))
    store = Store(tmp_path / "t.db")
    tarea = {"title": "rota", "scope": "web", "status": "frontier", "owner": "claude"}
    store.set("tasks", "T-9", {**tarea, "priority": 1, "labels": 5}, None)
    store.set("config", "automaticas", {"proyectos": ["web"], "aLaVez": 3}, None)
    ahora = datetime.now(UTC)
    semana = {"utilization": 0.1, "resetsAt": (ahora + timedelta(days=3)).isoformat()}
    dato = {"windows": {uso.VENTANA_SEMANAL: semana}, "at": ahora.isoformat()}
    store.set("uso", "claude", dato, None)
    assert c.put("/api/rumbo", json={"frecuencia": "dia"}, headers=csrf).status_code == 200
    r = c.get("/api/bandeja")
    assert r.status_code == 200
    [carta_] = r.json()["rumbo"]
    assert [t["id"] for t in carta_["plan"]["entran"]] == ["T-1"]


def test_si_el_plan_falla_la_carta_sale_sin_el(
    mundo: tuple[Store, Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert preparar(mundo)

    def roto(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("x")

    monkeypatch.setattr(automaticas, "plan", roto)
    assert carta(mundo)["plan"] is None


def test_la_carta_solo_se_rehace_si_cambia_algo(
    mundo: tuple[Store, Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg = mundo
    assert preparar(mundo)
    veces: list[int] = []
    real = rumbo.foto
    monkeypatch.setattr(rumbo, "foto", lambda *a: veces.append(1) or real(*a))
    memo = rumbo.Memo()

    def mirar(cuando: datetime = HOY) -> dict[str, Any]:
        [c] = rumbo.tarjetas(store, cfg, Registro(), None, cuando, memo)
        return c

    mirar()
    mirar()
    assert len(veces) == 1
    store.set("runs", "r-1", {"session": "s", "status": "running"}, None)  # arranca algo
    mirar()
    doc = store.get("runs", "r-1")
    assert doc is not None
    store.update("runs", "r-1", {"steps": [{"t": "text"}]}, doc["version"])  # solo avanza
    mirar()
    assert len(veces) == 2
    cambiar(store, "T-1", title="Otro título")
    assert mirar()["primero"]["titulo"] == "Otro título" and len(veces) == 3
    mirar(HOY + timedelta(minutes=2))  # lo que cambia con la hora
    assert len(veces) == 4


def test_lo_escrito_tras_la_foto_no_queda_apuntado_como_visto(mundo: tuple[Store, Config]) -> None:
    """`/api/bandeja` lee una foto: la memoria no puede dar por visto lo que no está en ella."""
    store, cfg = mundo
    assert preparar(mundo)
    memo = rumbo.Memo()

    def primero(leido: Store) -> str:
        [c] = rumbo.tarjetas(leido, cfg, Registro(), None, HOY, memo)
        return str(c["primero"]["id"])

    foto = store.foto()
    foto.list("tasks")  # la lectura ya ha cogido las tareas…
    cambiar(store, "T-1", status="done")  # …y justo entonces se cierra una
    assert primero(foto) == "T-1"  # esta lectura aún la ve
    assert primero(store.foto()) == "T-2"  # la siguiente ya no


def test_lo_que_se_toque_en_la_carta_no_se_queda_en_la_memoria(mundo: tuple[Store, Config]) -> None:
    store, cfg = mundo
    assert preparar(mundo)
    memo = rumbo.Memo()
    [c] = rumbo.tarjetas(store, cfg, Registro(), None, HOY, memo)
    c["primero"]["titulo"] = "tocado"
    [c] = rumbo.tarjetas(store, cfg, Registro(), None, HOY, memo)
    assert c["primero"]["titulo"] == "Tarea T-1"


def test_el_plan_pone_delante_lo_cortado_que_seguira_solo(m: Mundo) -> None:
    """Con la semana parada, la carta enseñaba hasta la renovación un orden que no era."""
    m.encender("web", a_la_vez=1)
    _frenos(m, cortar=True)
    m.tarea("T-1", priority=3)
    m.pasada()
    sesion = m.vivos()
    m.semana = 0.69
    m.pasada()
    m.tarea("T-2", priority=1)
    m.uso()
    parado = plan(m)
    assert parado["entran"] == [] and [t["id"] for t in parado["despues"]] == ["T-1", "T-2"]
    assert not parado["noArrancan"]
    m.semana = 0.1
    m.uso()
    previsto = plan(m)
    assert [t["id"] for t in previsto["entran"]] == ["T-1"]
    assert [t["id"] for t in previsto["despues"]] == ["T-2"] and previsto["libres"] == 0
    m.pasada()
    assert m.vivos() == sesion


@pytest.mark.parametrize("por_que", [automaticas.SIN_SESION, automaticas.FALLANDO])
def test_el_plan_no_promete_la_cortada_con_claude_sin_sesion_o_fallando(
    m: Mundo, por_que: str
) -> None:
    m.encender("web")
    _frenos(m, cortar=True)
    m.tarea("T-1")
    m.pasada()
    m.semana = 0.69
    m.pasada()
    m.semana = 0.1
    m.uso()
    hasta = (m.ahora + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    estado = m.store.get(automaticas.COLECCION, automaticas.DOC_ESTADO)
    assert estado is not None
    espera = {"espera": {"motivo": por_que, "hasta": hasta}}
    m.store.update(automaticas.COLECCION, automaticas.DOC_ESTADO, espera, estado["version"])
    previsto = plan(m)
    assert previsto["parado"] and previsto["entran"] == []
    assert [t["id"] for t in previsto["despues"]] == ["T-1"]
    antes = len(m.runner.lanzados)
    m.pasada()
    assert len(m.runner.lanzados) == antes
