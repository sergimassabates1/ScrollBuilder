"""Las rutas de Ajustes de las tareas automáticas: leer, guardar, 409 y con otro lanzador."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from test_automaticas import Mundo, Runner

from bandeja import automaticas
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro
from bandeja.store import Store


def _datos_cfg(tmp_path: Path, **extra: Any) -> dict[str, Any]:
    return {
        "data_dir": str(tmp_path / "datos"),
        "auth_path": str(tmp_path / "auth.json"),
        "proyectos": {"web": {"repo": str(tmp_path / "web"), "name": "Web"}},
        **extra,
    }


def _cliente(
    tmp_path: Path, *extensiones: Extension, **extra: Any
) -> tuple[TestClient, dict[str, str]]:
    (tmp_path / "web").mkdir()
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<p>hola</p>", encoding="utf-8")
    cfg = Config.model_validate(_datos_cfg(tmp_path, **extra))
    crear_usuario(cfg.auth_path, "ana", "clave-larga-de-prueba")
    store = Store(tmp_path / "t.db")
    store.set(
        "tasks",
        "T-1",
        {"scope": "web", "owner": "web", "status": "frontier", "updatedAt": "2026-01-01T00:00:00Z"},
        None,
    )
    app = crear_app(
        store,
        None,  # type: ignore[arg-type]
        Auth(cfg.auth_path),
        cfg,
        static_dir=static,
        registro=Registro(extensiones),
    )
    c = TestClient(app, base_url="http://localhost")
    r = c.post("/login", json={"usuario": "ana", "password": "clave-larga-de-prueba"})
    assert r.status_code == 200, r.text
    return c, {"x-csrf": r.json()["csrf"]}


def test_leer_guardar_y_chocar(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path)
    d = c.get("/api/automaticas").json()
    assert (d["disponible"], d["aLaVez"], d["limite"], d["version"], d["parado"]) == (
        True,
        1,
        70,
        0,
        None,
    )
    assert d["proyectos"] == [
        {
            "id": "web",
            "nombre": "Web",
            "color": "#2a78d6",
            "activo": False,
            "listas": 1,
            "tuyas": 0,
            "soloPrioritario": False,
        }
    ]
    cuerpo: dict[str, Any] = {"if_version": 0, "proyectos": ["web"], "aLaVez": 2, "limite": 90}
    assert c.put("/api/automaticas", json=cuerpo).status_code == 403  # sin CSRF
    d = c.put("/api/automaticas", json=cuerpo, headers=csrf).json()
    assert d["proyectos"][0]["activo"] and (d["aLaVez"], d["limite"]) == (2, 90)
    assert d["parado"] == "sin_dato"
    assert c.put("/api/automaticas", json=cuerpo, headers=csrf).status_code == 409
    mal = {**cuerpo, "if_version": d["version"], "proyectos": ["otro"]}
    assert c.put("/api/automaticas", json=mal, headers=csrf).status_code == 400


def test_el_reparto_se_guarda_y_lo_de_antes_sigue_valiendo(tmp_path: Path) -> None:
    """Si al actualizar se pierde lo guardado, o un guardado sin el campo apaga el reparto."""
    c, csrf = _cliente(tmp_path)
    store = Store(tmp_path / "t.db")
    antes = {"proyectos": ["web"], "aLaVez": 2, "limite": 90}
    store.set("config", "automaticas", antes, None)
    d = c.get("/api/automaticas").json()
    assert (d["proyectos"][0]["activo"], d["limite"], d["repartir"]) == (True, 90, False)
    cuerpo = {**antes, "if_version": d["version"], "repartir": True}
    d = c.put("/api/automaticas", json=cuerpo, headers=csrf).json()
    assert d["repartir"] and c.get("/api/automaticas").json()["repartir"]
    sin_campo = {**antes, "if_version": d["version"], "limite": 50}
    d = c.put("/api/automaticas", json=sin_campo, headers=csrf).json()
    assert (d["limite"], d["repartir"]) == (50, True)
    mal = {**cuerpo, "if_version": d["version"], "repartir": "si"}
    assert c.put("/api/automaticas", json=mal, headers=csrf).status_code == 400


def test_con_otro_lanzador_ni_se_ensena_ni_se_escribe(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path, Extension(nombre="propia", lanza_tareas=True))
    assert c.get("/api/automaticas").json() == {"disponible": False}
    cuerpo = {"if_version": 0, "proyectos": ["web"], "aLaVez": 1, "limite": 70}
    r = c.put("/api/automaticas", json=cuerpo, headers=csrf)
    assert r.status_code == 403 and "extensión" in r.json()["detalle"]
    assert c.get("/api/automaticas").json() == {"disponible": False}


def test_el_reparto_pide_sesion_csrf_y_los_mismos_proyectos(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path)
    cuerpo = {"cartaSemanal": True}
    sin_sesion = TestClient(c.app, base_url="http://localhost")
    assert sin_sesion.put("/api/automaticas/reparto", json=cuerpo).status_code == 401
    assert c.put("/api/automaticas/reparto", json=cuerpo).status_code == 403
    cambiados = {"pct": {"web": 50, "otro": 50}}
    assert c.put("/api/automaticas/reparto", json=cambiados, headers=csrf).status_code == 409


# --- «Que la haga Claude» / «La hago yo» ---------------------------------------------------------


def _quien(c: TestClient, csrf: dict[str, str], store: Store, tid: str, claude: bool = True) -> Any:
    doc = store.get("tasks", tid)
    cuerpo = {"if_version": doc["version"] if doc else 1, "claude": claude}
    return c.post(f"/api/tareas/{tid}/quien", json=cuerpo, headers=csrf)


def _tarea(store: Store, tid: str, **datos: Any) -> None:
    base = {"id": tid, "scope": "web", "title": f"Tarea {tid}", "status": "frontier"}
    store.set("tasks", tid, {**base, **datos}, None)


@pytest.mark.parametrize("owner_chat", [None, "claude-{scope}"])
def test_dada_en_la_ficha_la_trabaja_y_la_revisa(tmp_path: Path, owner_chat: str | None) -> None:
    """De principio a fin con el responsable que escribe la ruta, no uno puesto a mano."""
    extra = {"owner_chat": owner_chat} if owner_chat else {}
    c, csrf = _cliente(tmp_path, **extra)
    store = Store(tmp_path / "t.db")
    store.delete("tasks", "T-1", 1)
    ahora = datetime.now(UTC)
    hace_nada = ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
    # Sin `owner` y recién tocada por un agente
    _tarea(store, "T-2", lastAction={"at": hace_nada, "by": "web-cto", "summary": "creada"})
    cfg = Config.model_validate(_datos_cfg(tmp_path, **extra))
    runner = Runner(store)
    runner.reloj = ahora
    nucleo = Nucleo(store=store, cfg=cfg, runner=runner, registro=Registro())
    m = Mundo(store=store, runner=runner, nucleo=nucleo, sondeos=[])
    m.encender("web")
    assert not m.pasada()  # sin `owner` es del usuario: no se lanza sola
    assert c.get("/api/automaticas").json()["proyectos"][0]["tuyas"] == 1

    r = _quien(c, csrf, store, "T-2")
    assert r.status_code == 200, r.text
    owner = cfg.owner_de("web")
    assert r.json()["data"]["owner"] == owner and r.json()["data"]["lastAction"]["by"] == "yo"
    p = c.get("/api/automaticas").json()["proyectos"][0]
    assert (p["listas"], p["tuyas"]) == (1, 0)
    assert m.pasada()
    assert m.datos("T-2")["status"] == "running" and m.datos("T-2")["lane"]["by"] == owner
    assert _quien(c, csrf, store, "T-2", claude=False).status_code == 409  # en marcha
    m.entregar("T-2")
    assert m.pasada() and len(m.sesiones("review")) == 1


def test_darla_y_quitarsela(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path)
    store = Store(tmp_path / "t.db")
    assert c.get("/api/yo").json()["tareasDeClaude"] is True
    r = _quien(c, csrf, store, "T-1", claude=False)
    assert r.status_code == 200 and r.json()["data"]["owner"] == "yo"
    assert _quien(c, csrf, store, "T-1", claude=False).status_code == 409
    r = _quien(c, csrf, store, "T-1")
    assert r.json()["data"]["owner"] == "web"
    viejo = {"if_version": 1, "claude": False}
    assert c.post("/api/tareas/T-1/quien", json=viejo, headers=csrf).status_code == 409
    assert c.post("/api/tareas/T-1/quien", json=viejo).status_code == 403  # sin CSRF
    mal = {"if_version": 1, "claude": "si"}
    assert c.post("/api/tareas/T-1/quien", json=mal, headers=csrf).status_code == 400
    assert _quien(c, csrf, store, "T-9").status_code == 404
    # Por el PATCH de siempre no se cambia
    doc = store.get("tasks", "T-1")
    assert doc is not None
    cambio = {"if_version": doc["version"], "cambios": {"owner": "yo"}}
    assert c.patch("/api/tareas/T-1", json=cambio, headers=csrf).status_code in (400, 403)


@pytest.mark.parametrize(
    "datos",
    [
        {"scope": "casa"},
        {"scope": "no-configurado"},
        {"kind": "recordatorio"},
        {"status": "done"},
        {"status": "cancelled"},
        {"status": "running"},
        {"question": {"id": "q1", "to": "yo", "text": "¿Sí?"}},
    ],
)
def test_lo_que_no_cambia_de_manos(tmp_path: Path, datos: dict[str, Any]) -> None:
    c, csrf = _cliente(tmp_path)
    store = Store(tmp_path / "t.db")
    store.set("scopes", "casa", {"name": "Casa", "type": "personal"}, None)
    _tarea(store, "T-2", **datos)
    assert _quien(c, csrf, store, "T-2").status_code == 409
    assert "owner" not in c.get("/api/tareas/T-2").json()["data"]


def test_con_otro_lanzador_no_se_da_ninguna(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path, Extension(nombre="propia", lanza_tareas=True))
    store = Store(tmp_path / "t.db")
    assert "tareasDeClaude" not in c.get("/api/yo").json()
    assert _quien(c, csrf, store, "T-1", claude=False).status_code == 403


def test_encender_desde_en_directo_guarda_todo_o_nada(tmp_path: Path) -> None:
    """Gasta la suscripción: con algo cambiado en otra pantalla no sube cuántas van a la vez, y lo
    puesto en Ajustes sigue igual."""
    c, csrf = _cliente(tmp_path)
    ajustes = {"proyectos": [], "aLaVez": 1, "limite": 50, "repartir": True, "topeTarea": 4}
    c.put("/api/automaticas", json={"if_version": 0, **ajustes}, headers=csrf)
    c.put("/api/automaticas/concurrencia", json={"max": 9, "media": 8}, headers=csrf)

    def encender(**cambios: Any) -> Any:
        cuerpo = {"if_version": 1, "proyectos": ["web"], "maxVisto": 9, "max": 7, **cambios}
        return c.put("/api/automaticas/proyectos", json=cuerpo, headers=csrf)

    assert encender(if_version=0).status_code == 409
    assert encender(maxVisto=None).status_code == 409
    assert encender(proyectos=["otro"]).status_code == 400
    assert encender(max=99).status_code == 400
    d = c.get("/api/automaticas").json()
    assert (d["concurrencia"]["max"], d["proyectos"][0]["activo"], d["version"]) == (9, False, 1)
    d = encender().json()
    assert d["proyectos"][0]["activo"]
    assert (d["concurrencia"]["max"], d["concurrencia"]["media"]) == (7, 7)
    assert (d["limite"], d["repartir"], d["topeTarea"]) == (50, True, 4)


def test_si_falla_la_segunda_escritura_no_se_guarda_nada(tmp_path: Path) -> None:
    """Sin una sola transacción quedaría puesto cuántas van a la vez y las tareas sin encender."""
    c, csrf = _cliente(tmp_path)
    c.put("/api/automaticas/concurrencia", json={"max": 9}, headers=csrf)
    store = Store(tmp_path / "t.db")
    with closing(sqlite3.connect(tmp_path / "t.db")) as con, con:
        con.execute(
            "CREATE TRIGGER rota BEFORE INSERT ON docs WHEN NEW.id = 'automaticas' "
            "BEGIN SELECT RAISE(ABORT, 'disco roto'); END"
        )
    antes = store.get("config", "concurrencia")
    with pytest.raises(sqlite3.IntegrityError):
        automaticas.encender(
            store,
            proyectos=["web"],
            maximo=7,
            max_visto=9,
            if_version=0,
            conocidos={"web": None},
            ahora=datetime.now(UTC),
        )
    assert store.get("config", "concurrencia") == antes


def test_la_franja_de_tareas_a_la_vez(tmp_path: Path) -> None:
    """Sin tareas automáticas no sale; encendidas, guarda, no avisa si no llega al mínimo y bajar
    cuántas a la vez no tropieza con un mínimo puesto antes."""
    c, csrf = _cliente(tmp_path)
    assert c.get("/api/concurrencia").json() == {}
    cuerpo: dict[str, Any] = {"if_version": 0, "proyectos": ["web"], "aLaVez": 3, "limite": 90}
    c.put("/api/automaticas", json=cuerpo, headers=csrf)
    d = c.get("/api/concurrencia").json()
    assert (d["ajustes"]["min"], d["ajustes"]["media"], d["ajustes"]["max"]) == (0, 0, 3)
    d = c.put("/api/concurrencia", json={"min": 2, "media": 3}, headers=csrf).json()
    assert d["ajustes"]["min"] == 2 and "estado" not in d
    assert c.put("/api/concurrencia", json={"media": 9}, headers=csrf).status_code == 400
    r = c.put("/api/automaticas/concurrencia", json={"aLaVez": 1}, headers=csrf)
    assert r.status_code == 200, r.text
    d = c.get("/api/concurrencia").json()
    assert (d["ajustes"]["min"], d["ajustes"]["media"], d["ajustes"]["max"]) == (1, 1, 1)


def test_con_otro_lanzador_sin_franja_propia_no_sale(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path, Extension(nombre="propia", lanza_tareas=True))
    assert c.get("/api/concurrencia").json() == {}
    assert c.put("/api/concurrencia", json={"min": 1}, headers=csrf).status_code == 403
