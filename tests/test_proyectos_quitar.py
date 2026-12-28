"""Quitar un proyecto desde la app y recuperarlo (`bandeja.proyectos_quitar`)."""

import json
import tomllib
from pathlib import Path

import pytest
from navegador import (
    CLAVE,
    USUARIO,
    WEB,
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)
from starlette.testclient import TestClient

from bandeja import circulo, fichas, proyectos, proyectos_quitar
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config, cargar_config
from bandeja.store import Store

AT = "2026-01-02T03:04:05+00:00"

TABLAS = """# la mía
port = 9001

[proyectos.uno]
repo = "{casa}/uno"
name = "Uno"  # suyo
[proyectos.uno.git]
merge = false

# este es el dos
[proyectos.dos]
repo = "{casa}/dos"
name = "Dos"

[ext.algo]
x = 1
"""
EN_LINEA = """# la mía
port = 9001
proyectos = {{ "uno" = {{ "repo" = "{casa}/uno", "name" = "Uno", git = {{ merge = false }} }}, "dos" = {{ "repo" = "{casa}/dos", "name" = "Dos" }} }}
idioma = "es"
ext = {{ "algo" = {{ "x" = 1 }} }}
"""


@pytest.fixture
def casa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    casa = tmp_path / "casa"
    for rel in ("uno", "dos", "tres"):
        (casa / rel).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(casa))
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "BANDEJA_CONFIG"):
        monkeypatch.delenv(var, raising=False)
    return casa


def _montar(casa: Path, texto: str) -> tuple[Store, Config, Path]:
    ruta = casa / ".config" / "bandeja" / "config.toml"
    ruta.parent.mkdir(parents=True)
    ruta.write_text(texto.format(casa=casa), encoding="utf-8")
    ruta.chmod(0o640)
    cfg = cargar_config(ruta)
    store = Store(casa.parent / "t.db")
    fichas.sincronizar(store, cfg)
    return store, cfg, ruta


def _trabajando(store: Store, scope: str, sesion: str = "s1") -> None:
    store.set("sessions", sesion, {"scope": scope, "title": "x"}, None)
    store.set("runs", f"r-{sesion}", {"session": sesion, "status": "running"}, None)


def _visibles(cfg: Config, store: Store) -> list[str]:
    return [p["id"] for p in circulo.proyectos(cfg, store)]


@pytest.mark.parametrize("texto", [TABLAS, EN_LINEA], ids=["tablas", "en-linea"])
def test_quitar_y_recuperar_dejan_lo_demas_igual(casa: Path, texto: str) -> None:
    store, cfg, ruta = _montar(casa, texto)
    antes = cargar_config(ruta)
    assert proyectos_quitar.quitar(store, cfg, ruta, "uno", AT) == "Uno"
    fichas.sincronizar(store, cfg)
    leida = cargar_config(ruta)
    assert list(leida.scopes) == list(cfg.scopes) == ["dos"]
    assert leida.port == 9001 and leida.ext == {"algo": {"x": 1}}
    assert "# la mía" in ruta.read_text() and "Uno" not in ruta.read_text()
    assert ruta.stat().st_mode & 0o777 == 0o640
    guardado = ruta.parent / proyectos.QUITADOS
    assert guardado.stat().st_mode & 0o777 == 0o600
    assert _visibles(cfg, store) == ["dos"]
    assert proyectos_quitar.quitados(store) == [{"id": "uno", "name": "Uno"}]
    assert (casa / "uno").is_dir()

    assert proyectos_quitar.recuperar(store, cfg, ruta, "uno", AT) == "Uno"
    fichas.sincronizar(store, cfg)
    assert cargar_config(ruta).scopes == antes.scopes == cfg.scopes  # también su override de git
    assert sorted(_visibles(cfg, store)) == ["dos", "uno"]
    assert proyectos_quitar.quitados(store) == [] and json.loads(guardado.read_text()) == {}


def test_el_comentario_del_siguiente_se_queda(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    assert "# este es el dos\n[proyectos.dos]" in ruta.read_text()


def test_con_una_conversacion_en_marcha_no_se_quita(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    _trabajando(store, "dos")
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)  # la de otro no cuenta
    original = ruta.read_text()
    with pytest.raises(proyectos_quitar.Trabajando, match="trabajando en «Dos»"):
        proyectos_quitar.quitar(store, cfg, ruta, "dos", AT)
    assert ruta.read_text() == original and _visibles(cfg, store) == ["dos"]


def test_si_la_config_no_se_puede_cambiar_no_cambia_nada(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    original = ruta.read_text()
    monkeypatch.setattr(proyectos_quitar, "_sin_tablas", lambda texto, *_: texto)
    with pytest.raises(ValueError, match="Borra a mano"):
        proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    assert ruta.read_text() == original and "uno" in cfg.scopes
    assert not store.get("scopes", "uno")["data"].get("fuera")
    assert not (ruta.parent / proyectos.QUITADOS).exists()


def test_uno_que_solo_esta_en_el_tablero(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    store.set("scopes", "viejo", {"name": "Viejo", "context": "algo"}, None)
    original = ruta.read_text()
    proyectos_quitar.quitar(store, cfg, ruta, "viejo", AT)
    assert "viejo" not in _visibles(cfg, store) and ruta.read_text() == original
    with pytest.raises(KeyError):  # ya está quitado
        proyectos_quitar.quitar(store, cfg, ruta, "viejo", AT)
    proyectos_quitar.recuperar(store, cfg, ruta, "viejo", AT)
    assert "viejo" in _visibles(cfg, store)
    assert store.get("scopes", "viejo")["data"]["context"] == "algo"


def test_lo_que_diga_el_tablero_no_da_acceso_a_una_carpeta(casa: Path) -> None:
    """Una sesión puede escribir en el tablero: recuperar solo usa lo guardado junto a la config."""
    store, cfg, ruta = _montar(casa, TABLAS)
    ficha = {"name": "X", "fuera": True, "quitado": AT, "repo": str(casa), "config": {"repo": "/"}}
    store.set("scopes", "x", ficha, None)
    proyectos_quitar.recuperar(store, cfg, ruta, "x", AT)
    assert "x" not in cfg.scopes and "x" not in cargar_config(ruta).scopes


def test_un_proyecto_nuevo_no_hereda_el_id_de_uno_quitado(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    assert proyectos.anadir(cfg, ruta, str(casa / "tres"), "Uno")[0] == "uno-2"


def test_se_puede_anadir_con_los_proyectos_en_una_linea(casa: Path) -> None:
    _, cfg, ruta = _montar(casa, EN_LINEA)
    antes = cargar_config(ruta)
    sid, _ = proyectos.anadir(cfg, ruta, str(casa / "tres"))
    leida = cargar_config(ruta)
    assert {k: v for k, v in leida.scopes.items() if k != sid} == antes.scopes
    assert leida.idioma == "es" and tomllib.loads(ruta.read_text())["port"] == 9001


def test_por_la_web(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, 'hosts = ["testserver"]\n' + TABLAS)
    crear_usuario(cfg.auth_path, USUARIO, CLAVE)
    app = crear_app(
        store, RunnerFalso(store), Auth(cfg.auth_path), cfg, static_dir=WEB, config_ruta=ruta
    )
    c = TestClient(app, base_url="https://testserver")
    assert c.delete("/api/proyectos/uno").status_code == 401
    csrf = c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).json()["csrf"]
    assert c.delete("/api/proyectos/uno").status_code == 403
    cab = {"x-csrf": csrf}
    _trabajando(store, "uno")
    r = c.delete("/api/proyectos/uno", headers=cab)
    assert r.status_code == 409 and "trabajando" in r.json()["detalle"]
    store.update("runs", "r-s1", {"status": "done"}, 1)
    assert c.delete("/api/proyectos/uno", headers=cab).json() == {"id": "uno", "name": "Uno"}
    for lista in ("/api/scopes", "/api/proyectos"):
        assert [p["id"] for p in c.get(lista).json()] == ["dos"]  # sin reiniciar
    assert c.get("/api/proyectos/quitados").json() == [{"id": "uno", "name": "Uno"}]
    assert c.delete("/api/proyectos/uno", headers=cab).status_code == 404
    # Añadir otra vez su carpeta es recuperarlo, con su id.
    r = c.post("/api/proyectos", json={"ruta": "~/uno"}, headers=cab)
    assert r.json() == {"id": "uno", "name": "Uno"}
    assert c.delete("/api/proyectos/uno", headers=cab).status_code == 200
    assert c.post("/api/proyectos/quitados/uno", headers=cab).status_code == 200
    assert sorted(p["id"] for p in c.get("/api/scopes").json()) == ["dos", "uno"]


@requiere_playwright
@pytest.mark.parametrize("ancho", [390, 1280])
def test_en_ajustes_se_quita_y_se_deshace(tmp_path: Path, ancho: int) -> None:
    cfg = config(tmp_path)
    (tmp_path / "otro").mkdir()
    ruta = tmp_path / "config.toml"
    ruta.write_text(
        "".join(
            f'[proyectos.{sid}]\nrepo = "{repo}"\nname = "{nombre}"\n'
            for sid, repo, nombre in (
                ("demo", cfg.scopes["demo"].repo, "Demo"),
                ("otro", tmp_path / "otro", "Otro"),
            )
        )
    )
    cfg.scopes = cargar_config(ruta).scopes
    store = Store(tmp_path / "t.db")
    _trabajando(store, "demo")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg, config_ruta=ruta) as url:
        r = guion(
            "ajustes_proyecto_quitar_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho)],
        )
    assert r["errores"] == [] and r["sobra"] <= 0
    assert r["pregunta"] == "¿Quitar «Otro»?" and r["focoEnNo"]
    assert r["trasNo"] == r["trasDeshacer"] == ["demo", "otro"]
    assert r["trasQuitar"] == ["demo"] and r["enLaApp"] is False
    assert "trabajando en «Demo»" in r["trabajando"]
    assert sorted(cargar_config(ruta).scopes) == ["demo", "otro"]
