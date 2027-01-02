"""Webs privadas: solo con la sesión, aisladas de la app y sin salir del equipo."""

from __future__ import annotations

import base64
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import demos_mcp, publicar, publicar_mcp, publicar_privada
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config, ScopeCfg
from bandeja.extensiones import Registro
from bandeja.publicar_ext import extension
from bandeja.store import Store

PRIVADA = {"destino": {"tipo": "privada"}, "carpeta": "web"}
FICHEROS = {
    "index.html": (
        '<!doctype html><html><head><link rel="stylesheet" href="/css/e.css" integrity="x">'
        '</head><body><!-- ñ --><a href="blog/">blog</a>&amp;<img srcset="p.png 1x, p.png 2x">'
        '<script src="app.js" defer></script></body></html>'
    ),
    "css/e.css": '@import "f.css"; body{background:url(../p.png)} a{b:url(https://x.invalid/a)}',
    "css/f.css": "h1{color:red}",
    "app.js": "window.listo=1",
    "p.png": "png",
    "blog/index.html": "<p>blog</p>",
}


def _dato(uri: str) -> str:
    return base64.b64decode(uri.split("base64,")[1].split('"')[0]).decode()


def _sembrar(carpeta: Path, ficheros: dict[str, str]) -> None:
    for rel, texto in ficheros.items():
        (carpeta / rel).parent.mkdir(parents=True, exist_ok=True)
        (carpeta / rel).write_text(texto, encoding="utf-8")


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    repo = tmp_path / "repo"
    _sembrar(repo / "web", FICHEROS)
    return Config(
        hosts=["testserver"],
        data_dir=tmp_path / "datos",
        claves_path=tmp_path / "secretos" / "claves.json",
        proyectos={"web": ScopeCfg(name="Web", repo=repo)},
    )


def _cliente(tmp_path: Path, cfg: Config, store: Store) -> TestClient:
    crear_usuario(tmp_path / "auth.json", "ana", "s3creta-larga")
    (tmp_path / "estaticos").mkdir()
    app = crear_app(
        store,
        None,
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=tmp_path / "estaticos",
        usuario="ana",
        registro=Registro([extension(cfg)]),
    )
    return TestClient(app, base_url="https://testserver")


def test_cada_pagina_lleva_todo_dentro(tmp_path: Path) -> None:
    _sembrar(tmp_path, FICHEROS)
    html = publicar_privada.montar(tmp_path, "index.html")
    assert html.startswith("<!doctype html><html><head><script>")
    assert "<!-- ñ -->" in html and "&amp;" in html and '<a href="blog/">' in html
    assert "integrity" not in html and "app.js" not in html and "p.png" not in html
    css = _dato(html.split('href="')[1])
    assert "https://x.invalid/a" in css and "data:image/png;base64," in css
    assert "color:red" in _dato(css.split('@import "')[1])
    assert _dato(html.split('<script src="')[1]) == "window.listo=1"


def test_no_mete_nada_de_fuera_de_la_web(tmp_path: Path) -> None:
    (tmp_path / "secreto.txt").write_text("secreto")
    web = tmp_path / "web"
    _sembrar(web, {"index.html": '<img src="../secreto.txt"><img src="%2e%2e/secreto.txt">'})
    (web / "enlace.txt").symlink_to(tmp_path / "secreto.txt")
    assert "base64" not in publicar_privada.montar(web, "index.html").split("</script>")[1]
    assert publicar_privada.pagina_de(web, "../secreto.html") is None
    assert publicar_privada.pagina_de(web, "enlace.txt") is None


def test_una_pagina_que_pesa_demasiado_se_dice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sembrar(tmp_path, {"index.html": '<img src="p.png">', "p.png": "x" * 100})
    monkeypatch.setattr(publicar_privada, "TOPE", 90)
    with pytest.raises(publicar_privada.Demasiado):
        publicar_privada.montar(tmp_path, "index.html")


def test_se_publica_sin_aprobar_se_abre_solo_con_sesion_y_no_sale_nada(
    tmp_path: Path, cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _nada(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("una web privada no sale del equipo")

    monkeypatch.setattr(urllib.request, "urlopen", _nada)
    monkeypatch.setattr("subprocess.run", _nada)
    store = Store(tmp_path / "s.db")
    p = publicar.Publicaciones(store, cfg)
    p.preparar("web", PRIVADA)
    assert p.lista()[0]["estado"] == "lista" and p.web_privada("web") is None
    carta = p.pendientes(None, p.reloj())
    assert len(carta) == 1 and carta[0]["url"] == ""
    assert carta[0]["titulo"] == "Tu web privada está lista" and p.lista()[0]["privada"]
    f = p.publicar("web")
    assert f["publicada"] and f["aprobada"] and not p.pendientes(None, p.reloj())

    c = _cliente(tmp_path, cfg, store)
    for ruta in ("/w/web/_pagina", "/w/web/_estado"):
        assert c.get(ruta).status_code == 401
    # El marco no dice nada de la web.
    marco = c.get("/w/web/blog/")
    assert marco.status_code == 200 and "blog" not in marco.text
    assert c.get("/w/web", follow_redirects=False).headers["location"] == "/w/web/"
    assert c.post("/login", json={"usuario": "ana", "password": "s3creta-larga"}).status_code == 200
    r = c.get("/w/web/_pagina?f=blog%2F")
    assert r.status_code == 200 and "<p>blog</p>" in r.text
    csp = r.headers["content-security-policy"]
    assert csp.startswith("sandbox allow-scripts;") and "allow-same-origin" not in csp
    assert "connect-src 'none'" in csp and "http" not in csp  # nada de fuera
    assert r.headers["cache-control"] == "private, no-store"
    falta = c.get("/w/web/_pagina?f=no-esta")
    assert falta.status_code == 404 and '{sb:"falta"}' in falta.text
    assert "allow-same-origin" not in falta.headers["content-security-policy"]
    assert c.get("/w/otro/_estado").status_code == 404


def test_volver_sin_aprobar_y_un_env_no_sale(tmp_path: Path, cfg: Config) -> None:
    p = publicar.Publicaciones(Store(tmp_path / "s.db"), cfg)
    repo = cfg.scopes["web"].repo
    p.preparar("web", PRIVADA)
    p.publicar("web")
    _sembrar(Path(repo) / "web", {"index.html": "<h1>dos</h1>"})
    assert p.publicar("web")["puedeVolver"]
    p.volver("web")
    copia = p.web_privada("web")
    assert copia and "blog" in (copia / "index.html").read_text()
    _sembrar(Path(repo) / "web", {".env": "A=1"})
    with pytest.raises(publicar.ErrorPublicar):
        p.publicar("web")


def test_pasar_a_un_destino_de_fuera_pide_el_si(tmp_path: Path, cfg: Config) -> None:
    p = publicar.Publicaciones(Store(tmp_path / "s.db"), cfg)
    p.preparar("web", PRIVADA)
    p.publicar("web")
    fuera = {"tipo": "carpeta", "ruta": str(tmp_path / "x"), "url": "http://127.0.0.1:1"}
    p.preparar("web", {**PRIVADA, "destino": fuera})
    with pytest.raises(publicar.ErrorPublicar) as error:
        p.publicar("web")
    assert error.value.codigo == "aprobar" and p.web_privada("web")


def test_el_destino_privado_no_lleva_direccion() -> None:
    with pytest.raises(ValueError):
        publicar.validar_receta({**PRIVADA, "destino": {"tipo": "privada", "url": "https://a.b"}})


def test_un_css_repetitivo_o_una_direccion_rota_no_tumban_la_app(tmp_path: Path) -> None:
    roto = "<style>" + "url(" * 100_000 + '</style><img src="//[x">'
    _sembrar(tmp_path, {"index.html": roto})
    antes = time.perf_counter()
    assert '<img src="//[x">' in publicar_privada.montar(tmp_path, "index.html")
    assert time.perf_counter() - antes < 5  # medido sin el arreglo: 39 s con 160 KB


def test_un_si_de_antes_no_vale_tras_pasar_por_privada(tmp_path: Path, cfg: Config) -> None:
    p = publicar.Publicaciones(Store(tmp_path / "s.db"), cfg, responde=lambda _u, _v: True)
    servido = tmp_path / "servido"
    fuera = {"tipo": "carpeta", "ruta": str(servido), "url": "http://127.0.0.1:1"}
    p.preparar("web", {**PRIVADA, "destino": fuera})
    p.aprobar("web", p.estado("web")["firma"])
    p.publicar("web")
    p.preparar("web", PRIVADA)
    p.preparar("web", {**PRIVADA, "destino": fuera})
    with pytest.raises(publicar.ErrorPublicar) as error:
        p.publicar("web")
    assert error.value.codigo == "aprobar"


def test_retirar_la_web_privada_la_cierra_y_guarda_las_copias(tmp_path: Path, cfg: Config) -> None:
    store = Store(tmp_path / "s.db")
    p = publicar.Publicaciones(store, cfg)
    p.preparar("web", PRIVADA)
    version = p.publicar("web")["actual"]
    f = p.retirar_web("web")
    assert f["actual"] is None and not f["publicada"] and p.web_privada("web") is None
    assert [v["id"] for v in f["versiones"]] == [version] and f["versiones"][0]["puedeVolver"]
    assert p.lista()[0]["estado"] == "lista"
    assert not p.pendientes(None, p.reloj())  # la retiraste tú: el Feed no te la vuelve a ofrecer
    c = _cliente(tmp_path, cfg, store)
    assert c.post("/api/publicar/web/retirar_web").status_code == 401
    r = c.post("/login", json={"usuario": "ana", "password": "s3creta-larga"})
    csrf = {"x-csrf": r.json()["csrf"]}
    assert c.get("/w/web/_estado").status_code == 404
    p.volver("web", version)
    assert p.web_privada("web")
    r = c.post("/api/publicar/web/retirar_web", headers=csrf)
    assert r.status_code == 200 and p.web_privada("web") is None
    with pytest.raises(publicar.ErrorPublicar):
        p.retirar_web("web")  # ya no hay nada puesto


def test_una_web_de_fuera_no_se_retira_desde_aqui(tmp_path: Path, cfg: Config) -> None:
    p = publicar.Publicaciones(Store(tmp_path / "s.db"), cfg, responde=lambda _u, _v: True)
    fuera = {"tipo": "carpeta", "ruta": str(tmp_path / "servido"), "url": "http://127.0.0.1:1"}
    p.preparar("web", {**PRIVADA, "destino": fuera})
    p.aprobar("web", p.estado("web")["firma"])
    p.publicar("web")
    with pytest.raises(publicar.ErrorPublicar):
        p.retirar_web("web")
    assert p.estado("web")["publicada"]


def test_claude_retira_la_web_y_borra_la_clave_si_se_lo_piden(
    tmp_path: Path, cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "s.db")
    p = publicar.Publicaciones(store, cfg)
    p.preparar("web", PRIVADA)
    p.publicar("web")
    p.poner_clave("web", "cf-de-ejemplo-9a2c")
    monkeypatch.setattr(demos_mcp, "_nucleo", lambda: SimpleNamespace(store=store, cfg=cfg))
    for accion in ("retirar_web", "quitar_clave"):
        r = publicar_mcp.HERRAMIENTAS.llamar("publicar_web", {"accion": accion, "proyecto": "web"})
        assert r and not r["isError"]
    assert p.web_privada("web") is None and p.estado("web")["clave"] is None
