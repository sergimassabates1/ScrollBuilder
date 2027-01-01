"""Las rutas de Ajustes de las tareas automáticas: leer, guardar, 409 y con otro lanzador."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from test_automaticas import Mundo, Runner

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
    # Este test usa el reloj de verdad: la semana de la suscripción no puede tener fecha fija
    renueva = (ahora + timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
    m = Mundo(store=store, runner=runner, nucleo=nucleo, sondeos=[], renueva=renueva)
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


def test_encender_desde_en_directo_solo_cambia_los_proyectos(tmp_path: Path) -> None:
    """Gasta la suscripción: con algo cambiado en otra pantalla no se escribe, y los topes y lo
    puesto en Ajustes siguen igual."""
    c, csrf = _cliente(tmp_path)
    ajustes = {"proyectos": [], "aLaVez": 1, "limite": 50}
    c.put("/api/automaticas", json={"if_version": 0, **ajustes}, headers=csrf)
    c.put("/api/automaticas/concurrencia", json={"max": 9}, headers=csrf)

    def encender(**cambios: Any) -> Any:
        cuerpo = {"if_version": 1, "proyectos": ["web"], **cambios}
        return c.put("/api/automaticas/proyectos", json=cuerpo, headers=csrf)

    assert encender(if_version=0).status_code == 409
    assert encender(proyectos=["otro"]).status_code == 400
    d = c.get("/api/automaticas").json()
    assert (d["proyectos"][0]["activo"], d["version"]) == (False, 1)
    d = encender().json()
    assert d["proyectos"][0]["activo"]
    assert d["concurrencia"]["max"] == 9
    assert d["limite"] == 50


def test_la_franja_de_tareas_a_la_vez(tmp_path: Path) -> None:
    """Sin tareas automáticas no sale; encendidas, guarda un solo número."""
    c, csrf = _cliente(tmp_path)
    # También apagadas: el tope se ve y se cambia antes de empezar a gastar
    d = c.get("/api/concurrencia").json()
    assert (d["encendidas"], d["ajustes"]["max"]) == (False, 1)
    cuerpo: dict[str, Any] = {"if_version": 0, "proyectos": ["web"], "aLaVez": 3, "limite": 90}
    c.put("/api/automaticas", json=cuerpo, headers=csrf)
    d = c.get("/api/concurrencia").json()
    assert d["ajustes"]["max"] == 3 and not {"min", "media"} & set(d["ajustes"])
    d = c.put("/api/concurrencia", json={"max": 12}, headers=csrf).json()
    assert d["ajustes"]["max"] == 12
    r = c.put("/api/automaticas/concurrencia", json={"aLaVez": 1}, headers=csrf)
    assert r.status_code == 200, r.text
    assert c.get("/api/concurrencia").json()["ajustes"]["max"] == 1


@pytest.mark.parametrize(
    ("guardado", "vale"),
    [
        ({"min": 27, "media": 27, "max": 40}, 27),
        ({"media": 12, "max": 8}, 8),
        ({"media": 0, "max": 40}, 40),
        ({"min": 5, "max": 40}, 40),
        ({"min": 5, "media": 8}, 8),
        ({"min": 9}, 9),
        ({"min": 0, "media": 0}, 3),
        ({}, 3),
    ],
)
def test_lo_que_se_tenia_se_conserva(tmp_path: Path, guardado: dict[str, int], vale: int) -> None:
    c, csrf = _cliente(tmp_path)
    cuerpo: dict[str, Any] = {"if_version": 0, "proyectos": ["web"], "aLaVez": 3, "limite": 90}
    c.put("/api/automaticas", json=cuerpo, headers=csrf)
    store = Store(tmp_path / "t.db")
    store.set("config", "concurrencia", guardado, None)
    assert c.get("/api/concurrencia").json()["ajustes"]["max"] == vale
    # Al cambiar otra cosa, el documento se convierte sin perder el número
    r = c.put("/api/concurrencia", json={"techo": 0.8}, headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["ajustes"]["max"] == vale
    doc = store.get("config", "concurrencia")
    assert doc is not None and not {"min", "media"} & set(doc["data"])


def test_un_cliente_viejo_que_manda_el_minimo_no_rompe_nada(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path)
    cuerpo: dict[str, Any] = {"if_version": 0, "proyectos": ["web"], "aLaVez": 3, "limite": 90}
    c.put("/api/automaticas", json=cuerpo, headers=csrf)
    store = Store(tmp_path / "t.db")
    store.set("config", "concurrencia", {"max": 8}, None)
    for ruta in ("/api/concurrencia", "/api/automaticas/concurrencia"):
        for viejo in ({"min": 20}, {"min": 20, "media": None}):
            assert c.put(ruta, json=viejo, headers=csrf).status_code == 200
    doc = store.get("config", "concurrencia")
    assert doc is not None and (doc["data"], doc["version"]) == ({"max": 8}, 1)
    r = c.put("/api/concurrencia", json={"min": 20, "max": 5}, headers=csrf)
    assert r.json()["ajustes"]["max"] == 5


def test_quitar_el_maximo_no_resucita_el_minimo(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path)
    cuerpo: dict[str, Any] = {"if_version": 0, "proyectos": ["web"], "aLaVez": 3, "limite": 90}
    c.put("/api/automaticas", json=cuerpo, headers=csrf)
    Store(tmp_path / "t.db").set("config", "concurrencia", {"min": 5, "media": 8}, None)
    c.put("/api/automaticas/concurrencia", json={"aLaVez": 2}, headers=csrf)
    assert c.get("/api/concurrencia").json()["ajustes"]["max"] == 2


def test_con_otro_lanzador_sin_franja_propia_no_sale(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path, Extension(nombre="propia", lanza_tareas=True))
    assert c.get("/api/concurrencia").json() == {}
    assert c.put("/api/concurrencia", json={"min": 1}, headers=csrf).status_code == 403
