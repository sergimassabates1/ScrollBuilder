"""Las redes por HTTP: sesión, CSRF, lo que pide un plugin y la vuelta de la red."""

from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from plugins_falsos import carpeta, png, sellada
from redes_falsas import RedesFalsas
from starlette.testclient import TestClient
from test_plugins_ext import _cliente

from bandeja import integraciones_ext, plugins_ext, redes
from bandeja.config import Config
from bandeja.plugins import Plugins

SECRETO = "secreto-de-la-app-1234"
CASA = "https://testserver"


@pytest.fixture
def falsa(monkeypatch: pytest.MonkeyPatch) -> RedesFalsas:
    f = RedesFalsas()
    monkeypatch.setattr(redes, "pedir_http", f)
    return f


@pytest.fixture
def c(tmp_path: Path, falsa: RedesFalsas) -> TestClient:
    claves = str(tmp_path / "secretos" / "claves.json")
    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos"), "opencode_claves": claves})
    p = Plugins(cfg.data_dir)
    p.instalar_carpeta(carpeta(tmp_path / "p", "pub", permisos=["redes.publicar"], redes=["x"]))
    p.instalar_carpeta(carpeta(tmp_path / "q", "mudo"))
    foto = tmp_path / "foto.png"
    foto.write_bytes(png())
    p.poner_medio("pub", foto)
    return _cliente(
        tmp_path,
        plugins_ext.extension(cfg),
        integraciones_ext.extension(cfg),
        ajustes={"opencode_claves": claves},
    )


def _ids(c: TestClient) -> set[str]:
    return {f["id"] for f in c.get("/api/integraciones").json()["proveedores"]}


def _conecta(c: TestClient) -> str:
    r = c.post("/api/integraciones/x", json={"cliente": "cliente-1", "clave": SECRETO})
    assert r.status_code == 200 and SECRETO not in r.text
    url = c.post("/api/redes/x/conectar", json={"origen": CASA}).json()["url"]
    return parse_qs(urlsplit(url).query)["state"][0]


def test_la_red_de_un_plugin_sale_en_integraciones_y_se_va_con_el(c: TestClient) -> None:
    assert "x" in _ids(c) and "linkedin" not in _ids(c)
    assert c.post("/api/plugins/quitar", json={"id": "pub"}).status_code == 200
    assert "x" not in _ids(c)


def test_conectar_y_publicar_de_principio_a_fin(c: TestClient, falsa: RedesFalsas) -> None:
    estado = _conecta(c)
    # En el móvil la red vuelve a otro navegador: sin la cookie.
    otro = TestClient(c.app, base_url=CASA)
    r = otro.get("/api/redes/vuelta", params={"state": estado, "code": "abc"})
    assert r.status_code == 200 and "@marca" in r.text
    assert "script" not in r.headers["content-security-policy"]
    assert otro.get("/api/redes/vuelta", params={"state": estado, "code": "abc"}).status_code == 400
    visto = c.post(sellada(c, "/api/plugins/pub/llamar"), json={"metodo": "redes.ver"}).json()[
        "resultado"
    ]
    (red,) = visto["redes"]
    pide: dict[str, Any] = {
        "red": "x",
        "cuenta": red["cuentas"][0]["id"],
        "texto": "hola",
        "medio": "foto.png",
        "ref": "m/1",
    }
    p = c.post(sellada(c, "/api/plugins/pub/redes/preparar"), json=pide).json()
    assert p["usuario"] == "@marca" and p["usd"] == 0.015 and falsa.publicados == []
    publicar = sellada(c, "/api/plugins/pub/redes/publicar")
    r = c.post(publicar, json=pide)
    assert (r.status_code, r.json()["error"]) == (409, "cambiado")
    e = c.post(publicar, json={**pide, "huella": p["huella"]}).json()
    while e["estado"] in ("subiendo", "enviando"):
        e = c.get(f"/api/redes/envios/{e['id']}").json()
    assert e["estado"] == "publicado" and len(falsa.publicados) == 1


def test_un_plugin_sin_permiso_o_en_otra_red_no_puede(c: TestClient) -> None:
    r = c.post(sellada(c, "/api/plugins/mudo/llamar"), json={"metodo": "redes.ver"})
    assert (r.status_code, r.json()["error"]) == (403, "sin_permiso")
    for id_, red in (("mudo", "x"), ("pub", "linkedin")):
        for que in ("preparar", "publicar", "cifras"):
            ruta = sellada(c, f"/api/plugins/{id_}/redes/{que}")
            r = c.post(ruta, json={"red": red, "ref": "a"})
            assert (r.status_code, r.json()["error"]) == (403, "sin_permiso")


def test_sin_sesion_y_sin_csrf(c: TestClient) -> None:
    rutas = (
        "/api/redes/x/conectar",
        "/api/redes/x/desconectar",
        "/api/plugins/pub/redes/preparar",
        "/api/plugins/pub/redes/publicar",
        "/api/plugins/pub/redes/cifras",
    )
    del c.headers["x-csrf"]
    assert [c.post(r, json={}).status_code for r in rutas] == [403] * 5
    c.cookies.clear()
    assert [c.post(r, json={}).status_code for r in rutas] == [401] * 5
    assert c.get("/api/redes/x").status_code == c.get("/api/redes/envios/a").status_code == 401


@pytest.mark.parametrize("origen", ["https://malo.es", "http://testserver", None, "javascript:x"])
def test_solo_se_vuelve_a_esta_bandeja(c: TestClient, origen: Any) -> None:
    _conecta(c)
    assert c.post("/api/redes/x/conectar", json={"origen": origen}).status_code == 422


def test_la_vuelta_no_ejecuta_lo_que_traiga(c: TestClient, falsa: RedesFalsas) -> None:
    r = c.get("/api/redes/vuelta", params={"state": "<script>", "error": "<script>alert(1)"})
    assert r.status_code == 400 and "<script" not in r.text and falsa.llamadas == []


def test_las_sesiones_no_leen_las_cuentas(tmp_path: Path) -> None:
    cfg = Config.model_validate({"opencode_claves": str(tmp_path / "secretos" / "claves.json")})
    niega = integraciones_ext.extension(cfg).permisos_deny
    assert f"Read(/{tmp_path}/secretos/**)" in niega and "Bash(*redes-cuentas.json*)" in niega
