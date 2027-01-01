"""«En directo»: lo que corre de verdad y lo que espera a la persona, por la API."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import circulo, directo
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Directo, Extension, Registro
from bandeja.runner import Runner
from bandeja.store import Store

WEB = Path(__file__).parents[1] / "src/bandeja/web"


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _cabeceras(c: TestClient) -> dict[str, str]:
    r = c.post(
        "/login",
        json={"usuario": "ana", "password": "una-contraseña-larga"},
        headers={"Origin": "https://testserver"},
    )
    return {"x-csrf": r.json()["csrf"], "Origin": "https://testserver"}


def _app(tmp_path: Path, *extensiones: Extension) -> tuple[Store, TestClient]:
    (tmp_path / "web").mkdir()
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "data_dir": str(tmp_path / "datos"),
            "auth_path": str(tmp_path / "auth.json"),
            "proyectos": {"web": {"repo": str(tmp_path / "web"), "name": "Mi web"}},
        }
    )
    store = Store(tmp_path / "t.db")
    crear_usuario(tmp_path / "auth.json", "ana", "una-contraseña-larga")
    registro = Registro(extensiones)
    app = crear_app(
        store,
        Runner(store, cfg, tmp_path, registro=registro),
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=WEB,
        usuario="ana",
        registro=registro,
    )
    cliente = TestClient(app, base_url="https://testserver")
    r = cliente.post(
        "/login",
        json={"usuario": "ana", "password": "una-contraseña-larga"},
        headers={"Origin": "https://testserver"},
    )
    assert r.status_code == 200, r.text
    return store, cliente


def _tarea(store: Store, tid: str, **campos: Any) -> None:
    base = {"scope": "web", "owner": "web", "status": "frontier", "title": f"Tarea {tid}"}
    store.set("tasks", tid, {**base, **campos}, None)


def test_recien_instalada_no_hay_nada_en_marcha_ni_esperando_y_mirar_no_escribe(
    tmp_path: Path,
) -> None:
    store, c = _app(tmp_path)
    antes = {x: store.versiones(x) for x in ("tasks", "sessions", "runs", "config")}
    runs = c.get("/api/directo/runs").json()
    assert runs["runs"] == [] and runs["sinProceso"] == []
    assert runs["totales"] == {"tareas": 0, "personas": 0, "empresas": 0}
    assert runs["lanzador"] == {"motivo": None} and "yo" not in runs
    assert c.get("/api/directo/humanas").json()["t"] == []
    assert c.get("/api/bandeja").json()["en_marcha_n"] == 0
    assert {x: store.versiones(x) for x in antes} == antes


def test_cuenta_lo_que_corre_y_no_lo_reclamado_sin_nadie(tmp_path: Path) -> None:
    store, c = _app(tmp_path)
    hace = lambda h: _iso(datetime.now(UTC) - timedelta(hours=h))  # noqa: E731
    _tarea(store, "T-1", status="running", lane={"by": "web-cto", "beatAt": hace(9)})
    _tarea(store, "T-2", status="running", lane={"by": "web-cto", "beatAt": hace(9)})
    store.set("sessions", "s1", {"scope": "web", "task": "T-1", "model": "sonnet"}, None)
    store.set("runs", "r1", {"session": "s1", "status": "running", "createdAt": hace(1)}, None)
    _tarea(store, "T-3", owner="yo", title="Elegir el nombre")
    _tarea(store, "T-4", status="pending", blockedBy=["T-3"])
    runs = c.get("/api/directo/runs").json()
    assert [f["task"] for f in runs["runs"]] == ["T-1"]
    assert [x["id"] for x in runs["sinProceso"]] == ["T-2"]
    assert c.get("/api/bandeja").json()["en_marcha_n"] == 1
    humanas = c.get("/api/directo/humanas").json()
    assert [(x["id"], x["bloquea"]) for x in humanas["t"]] == [("T-3", 1)]


@pytest.mark.parametrize("apagado", [False, True])
def test_dice_por_que_no_arranca_solo_cuando_hay_algo_que_explicar(
    tmp_path: Path, apagado: bool
) -> None:
    store, c = _app(tmp_path)
    if apagado:
        store.set("config", "bloqueos", {"todo": True}, None)
    motivo = c.get("/api/directo/runs").json()["lanzador"]["motivo"]
    assert motivo == ("Todo en pausa: no empiezo tareas nuevas." if apagado else None)


def test_una_extension_pone_lo_suyo(tmp_path: Path) -> None:
    store, c = _app(
        tmp_path,
        Extension(
            nombre="mia",
            lanza_tareas=True,
            directo=Directo(
                yo="Ana",
                por_que=lambda n, ahora, en_marcha, con_run: {"motivo": f"parado con {en_marcha}"},
                toca=lambda tarea, ahora: False,
            ),
        ),
    )
    _tarea(store, "T-1", owner="yo", kind="recordatorio")
    runs = c.get("/api/directo/runs").json()
    assert runs["yo"] == "Ana" and runs["lanzador"] == {"motivo": "parado con 0"}
    assert c.get("/api/directo/humanas").json()["t"] == []


def test_con_un_chat_suelto_o_en_pausa_sigue_diciendo_por_que(tmp_path: Path) -> None:
    store, c = _app(tmp_path)
    store.set("config", "automaticas", {"proyectos": ["web"], "aLaVez": 1}, None)
    store.set("sessions", "s1", {"scope": "web"}, None)
    store.set("runs", "r1", {"session": "s1", "status": "running"}, None)
    motivo = lambda: c.get("/api/directo/runs").json()["lanzador"]["motivo"]  # noqa: E731
    # Un chat sin tarea no llena el cupo
    assert motivo() == "Sin dato de uso: no arranco nada hasta tener uno reciente."
    _tarea(store, "T-1", status="running")
    store.set("sessions", "s2", {"scope": "web", "task": "T-1"}, None)
    store.set("runs", "r2", {"session": "s2", "status": "running"}, None)
    assert motivo() is None  # lleno: nada que explicar
    store.set("config", "bloqueos", {"todo": True}, None)
    assert motivo() == "Todo en pausa: no empiezo tareas nuevas."


def test_el_circulo_y_la_lista_cuentan_lo_mismo(tmp_path: Path) -> None:
    store, c = _app(tmp_path)
    store.set("sessions", "s1", {"scope": "web"}, None)  # un chat sin tarea
    store.set("runs", "r1", {"session": "s1", "status": "running"}, None)
    _tarea(store, "T-1", status="running")
    store.set("sessions", "s2", {"scope": "web", "task": "T-1"}, None)
    store.set("runs", "r2", {"session": "s2", "status": "running"}, None)
    _tarea(store, "T-2", status="running", lane={"by": "web-cto", "beatAt": "2026-01-01T00:00:00Z"})
    ahora = datetime.now(UTC)
    # Entregada y sin revisor: espera algo, ni «en marcha» ni en la cifra
    _tarea(
        store,
        "T-3",
        status="running",
        lane={"by": "web-cto", "beatAt": _iso(ahora), "entregada": True},
    )
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path / "datos"),
            "proyectos": {"web": {"repo": str(tmp_path / "web"), "name": "Web"}},
        }
    )
    celdas = {t["i"]: (t["e"], t.get("sp")) for t in circulo.tareas(cfg, store, ahora, Registro())}
    assert celdas == {"T-1": ("r", None), "T-2": ("a", 1), "T-3": ("a", None)}
    runs = c.get("/api/directo/runs").json()
    assert [x["id"] for x in runs["sinProceso"]] == ["T-2"]
    assert directo.en_marcha_por_proyecto(store, ahora) == {"web": runs["totales"]["tareas"]}
    assert runs["totales"]["tareas"] == 2


def test_los_mandos_paran_y_reanudan_las_tareas_automaticas(tmp_path: Path) -> None:
    store, c = _app(tmp_path)
    mandos = c.get("/api/directo/mandos").json()
    assert mandos["bloqueos"]["proyectos"] == [] and mandos["pausadas"] == []  # nada que mandar
    h = _cabeceras(c)
    # Un proyecto en pausa sin ninguna automática: «las tareas listas empiezan solas» sería falso.
    r = c.put("/api/directo/bloqueos", json={"scopes": ["web"]}, headers=h).json()
    assert r["bloqueos"]["scopes"] == ["web"] and r["bloqueos"]["proyectos"] == []
    c.put("/api/directo/bloqueos", json={"scopes": []}, headers=h)
    store.set("config", "automaticas", {"proyectos": ["web"]}, None)
    r = c.post("/api/directo/apagado", json={"modo": "suave"}, headers=h).json()
    assert r["apagado"] == "suave" and r["bloqueos"]["todo"] is True
    r = c.post("/api/directo/apagado", json={"modo": "encendido"}, headers=h).json()
    assert r["apagado"] == "encendido"
    r = c.put("/api/directo/bloqueos", json={"scopes": ["web"]}, headers=h).json()
    assert r["bloqueos"]["scopes"] == ["web"] and r["bloqueos"]["proyectos"][0]["id"] == "web"
    store.set("pausas", "T-9", {"scope": "web", "at": "2026-01-01T00:00:00Z"}, None)
    assert [p["task"] for p in c.get("/api/directo/mandos").json()["pausadas"]] == ["T-9"]
    assert c.post("/api/directo/apagado", json={"modo": "suave"}).status_code == 403  # sin CSRF
    _tarea(store, "T-1", status="running")
    r = c.post("/api/directo/tareas/T-1/pausar", headers=h).json()
    assert "T-1" in [p["task"] for p in r["pausadas"]]
    r = c.post("/api/directo/tareas/T-1/reanudar", headers=h).json()
    assert "T-1" not in [p["task"] for p in r["pausadas"]] and r["reanudada"] is False


def test_con_otro_lanzador_sin_mandos_no_se_ofrece_ninguno(tmp_path: Path) -> None:
    store, c = _app(tmp_path, Extension(nombre="mia", lanza_tareas=True))
    store.set("config", "automaticas", {"proyectos": ["web"]}, None)
    assert c.get("/api/directo/mandos").json()["bloqueos"]["proyectos"] == []
    h = _cabeceras(c)
    assert c.put("/api/directo/bloqueos", json={"scopes": []}, headers=h).status_code == 403
