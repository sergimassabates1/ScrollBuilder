"""Ajustes, «Por proyecto»: quién puede cambiarlo y dónde se guarda cada cosa."""

from pathlib import Path

from starlette.testclient import TestClient

from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.store import Store

ORIGEN = {"Origin": "https://localhost"}
WEB = Path(__file__).resolve().parents[1] / "src" / "bandeja" / "web"


def _app(tmp_path: Path) -> tuple[TestClient, Store]:
    """Una instalación recién hecha: el proyecto está en la config y no tiene ficha en el tablero."""
    (tmp_path / "demo").mkdir()
    crear_usuario(tmp_path / "auth.json", "ana", "una-contrasena-larga")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "adjuntos_dir": tmp_path / "adjuntos",
            "git": {"push": False, "pr": False, "merge": False},
            "proyectos": {"demo": {"repo": str(tmp_path / "demo"), "name": "Demo"}},
        }
    )
    store = Store(tmp_path / "t.db")
    auth = Auth(tmp_path / "auth.json")
    app = crear_app(store, None, auth, cfg, static_dir=WEB, usuario="ana")  # type: ignore[arg-type]
    return TestClient(app, base_url="https://localhost"), store


def _entrar(c: TestClient) -> dict[str, str]:
    r = c.post(
        "/login", json={"usuario": "ana", "password": "una-contrasena-larga"}, headers=ORIGEN
    )
    return {"x-csrf": r.json()["csrf"], **ORIGEN}


def test_sin_sesion_o_sin_csrf_no_se_cambian_los_permisos(tmp_path: Path) -> None:
    c, store = _app(tmp_path)
    cuerpo = {"if_version": 0, "cambios": {"push": True}}
    assert c.get("/api/proyectos/demo").status_code == 401
    assert c.put("/api/proyectos/demo/git", json=cuerpo, headers=ORIGEN).status_code in (401, 403)
    _entrar(c)
    assert c.put("/api/proyectos/demo/git", json=cuerpo, headers=ORIGEN).status_code == 403
    assert store.get("config", "git") is None


def test_de_fabrica_todo_apagado_y_lo_guardado_se_lee(tmp_path: Path) -> None:
    c, store = _app(tmp_path)
    cab = _entrar(c)
    d = c.get("/api/proyectos/demo").json()
    assert (d["git"]["push"], d["git"]["pr"], d["git"]["merge"]) == (False, False, False)
    # lo que una instalación ya tenía guardado, en los mismos sitios de siempre
    store.set("config", "git", {"proyectos": {"demo": {"push": True}}}, None)
    store.set("config", "modelos", {"proyectos": {"demo": {"codigo": "opus"}}}, None)
    store.update("scopes", "demo", {"identidad": {"texto": "Sobrio"}}, 1)
    d = c.get("/api/proyectos/demo").json()
    assert d["git"]["override"] == {"push": True} and d["git"]["push"] is True
    assert "modelos" not in d  # sin pantalla, no son del paquete ni cuentan
    assert d["identidad"]["texto"] == "Sobrio"
    assert c.get("/api/proyectos").json()[0]["propios"] == 1
    # guardar otra cosa no pisa lo que había
    r = c.put(
        "/api/proyectos/demo/git",
        json={"if_version": d["git"]["version"], "cambios": {"pr": True}},
        headers=cab,
    )
    assert r.json()["git"]["override"] == {"push": True, "pr": True}


def test_la_identidad_crea_la_ficha_del_proyecto_que_no_la_tenia(tmp_path: Path) -> None:
    c, store = _app(tmp_path)
    cab = _entrar(c)
    store.delete("scopes", "demo", 1)  # sin la que se pone al arrancar
    r = c.put(
        "/api/proyectos/demo/identidad",
        json={"if_version": 0, "cambios": {"texto": "Verde"}},
        headers=cab,
    )
    assert r.status_code == 200 and r.json()["identidad"]["texto"] == "Verde"
    doc = store.get("scopes", "demo")
    assert doc is not None and doc["data"]["name"] == "Demo"
    nada = c.put("/api/proyectos/nada/git", json={"if_version": 0, "cambios": {}}, headers=cab)
    assert nada.status_code == 404


def test_versiones_volver_y_copia_piden_sesion_csrf_y_el_si(tmp_path: Path) -> None:
    c, _ = _app(tmp_path)
    base = "/api/proyectos/demo/versiones"
    assert c.get(base).status_code == 401
    cab = _entrar(c)
    assert c.post(f"{base}/volver", json={"a": "ayer"}, headers=ORIGEN).status_code == 403
    d = c.get(base).json()
    assert d["versiones"] == [] and d["ayer"] is None and "base de datos" in d["aviso"]
    r = c.post(f"{base}/volver", json={"a": "ayer"}, headers=cab)
    assert r.status_code == 400
    (tmp_path / "nube").mkdir()
    # la carpeta de datos de la app no vale como destino, y sin «confirmado» no se copia
    cuerpo = {"carpeta": str(tmp_path / "nube")}
    assert c.put(f"{base}/copia", json=cuerpo, headers=cab).status_code == 400
    assert c.get("/api/proyectos/nada/versiones").status_code == 404
