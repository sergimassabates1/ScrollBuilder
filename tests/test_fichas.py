"""Cada proyecto de la config tiene su ficha en el tablero (`bandeja.fichas`)."""

from pathlib import Path

from navegador import CLAVE, USUARIO, WEB, RunnerFalso, config
from starlette.testclient import TestClient

from bandeja import circulo, fichas
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import AjustesProyecto, Extension, Registro
from bandeja.store import Store
from bandeja.volcado import importar, volcar


def _cfg(tmp_path: Path, **nombres: str) -> Config:
    proyectos = {sid: {"repo": str(tmp_path), "name": n} for sid, n in nombres.items()}
    return Config.model_validate(
        {**config(tmp_path).model_dump(exclude={"scopes"}), "proyectos": proyectos}
    )


def test_al_arrancar_y_al_anadir_por_la_web(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    repo = tmp_path / "tienda"
    repo.mkdir()
    cfg = config(tmp_path / "datos").model_copy(update={"hosts": ["testserver"]})
    ruta = tmp_path / "datos" / "config.toml"
    ruta.parent.mkdir()
    ruta.write_text('hosts = ["testserver"]\n')
    crear_usuario(cfg.auth_path, USUARIO, CLAVE)
    store = Store(tmp_path / "t.db")
    app = crear_app(
        store, RunnerFalso(store), Auth(cfg.auth_path), cfg, static_dir=WEB, config_ruta=ruta
    )
    # el que ya estaba en la config, sin haber hecho nada
    assert store.get("scopes", "demo")["data"]["name"] == "Demo"
    c = TestClient(app, base_url="https://testserver")
    csrf = c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).json()["csrf"]
    r = c.post("/api/proyectos", json={"ruta": "~/tienda"}, headers={"x-csrf": csrf})
    assert r.status_code == 200
    ficha = store.get("scopes", "tienda")["data"]
    assert (
        ficha["name"] == "tienda" and ficha["color"] != store.get("scopes", "demo")["data"]["color"]
    )


def test_renombrar_y_quitar_en_la_config(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    fichas.sincronizar(store, _cfg(tmp_path, a="Uno", b="Dos", c="Tres"))
    store.update("scopes", "b", {"name": "Puesto en el tablero"}, 1)
    store.update("scopes", "c", {"identidad": {"nota": "x"}}, 1)
    fichas.sincronizar(store, _cfg(tmp_path, a="Primero", b="Segundo"))
    assert store.get("scopes", "a")["data"]["name"] == "Primero"
    assert store.get("scopes", "b")["data"]["name"] == "Puesto en el tablero"
    assert store.get("scopes", "c")["data"]["fuera"] is True  # con algo suyo no se borra
    fichas.sincronizar(store, _cfg(tmp_path, c="Tres"))
    assert "fuera" not in store.get("scopes", "c")["data"]
    assert store.get("scopes", "a") is None  # nadie la tocó
    assert store.get("scopes", "b")["data"]["fuera"] is True  # el nombre sí es suyo


def test_la_ficha_que_dejo_ajustes_se_completa_y_la_ajena_no_se_toca(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("scopes", "a", {"name": "Uno", "identidad": {"nota": "x"}}, None)
    store.set("scopes", "b", {"name": "Dos", "type": "company"}, None)
    store.set("scopes", "suelta", {"name": "Solo del tablero"}, None)
    fichas.sincronizar(store, _cfg(tmp_path, a="Uno", b="Otro"))
    a = store.get("scopes", "a")["data"]
    assert a["color"] and a["identidad"] == {"nota": "x"}
    assert store.get("scopes", "b") == {**store.get("scopes", "b"), "version": 1}
    assert store.get("scopes", "suelta")["version"] == 1


def test_con_proyectos_solo_del_tablero_no_se_escribe_nada(tmp_path: Path) -> None:
    crear_usuario(tmp_path / "auth.json", USUARIO, CLAVE)
    store = Store(tmp_path / "t.db")
    propia = Extension(nombre="propia", ajustes_proyecto=AjustesProyecto(solo_tablero=True))
    crear_app(
        store,
        RunnerFalso(store),
        Auth(tmp_path / "auth.json"),
        config(tmp_path),
        static_dir=WEB,
        registro=Registro([propia]),
    )
    assert store.list("scopes") == []


def test_un_volcado_se_importa_sobre_las_fichas_recien_puestas(tmp_path: Path) -> None:
    viejo = Store(tmp_path / "viejo.db")
    viejo.set("scopes", "demo", {"name": "La de antes", "type": "company"}, None)
    volcar(viejo, tmp_path / "volcado")
    nuevo = Store(tmp_path / "nuevo.db")
    fichas.sincronizar(nuevo, config(tmp_path))
    importar(nuevo, tmp_path / "volcado")
    assert nuevo.get("scopes", "demo")["data"] == {"name": "La de antes", "type": "company"}


def test_un_nombre_puesto_antes_no_lo_pisa_la_config(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    antes = {
        "a": {"name": "Mi nombre"},
        "b": {"name": "Otro nombre", "lastAction": {"by": "yo"}},
        "c": {"name": "El mío", "identidad": {"nota": "x"}},
    }
    for sid, datos in antes.items():
        store.set("scopes", sid, datos, None)
    for _ in range(2):  # ni al arrancar ni las veces siguientes
        fichas.sincronizar(store, _cfg(tmp_path, a="Uno", b="Dos", c="Tres"))
    for sid, datos in antes.items():
        ficha = store.get("scopes", sid)["data"]
        assert ficha["name"] == datos["name"] and ficha["color"]


def test_uno_quitado_con_algo_suyo_no_sale_en_el_circulo(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    fichas.sincronizar(store, _cfg(tmp_path, a="Uno", b="Dos"))
    store.update("scopes", "b", {"identidad": {"nota": "x"}}, 1)
    cfg = _cfg(tmp_path, a="Uno")
    fichas.sincronizar(store, cfg)
    assert [p["id"] for p in circulo.proyectos(cfg, store)] == ["a"]
