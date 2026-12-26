"""La web con `?v=<huella>` se guarda un año; sin versión o con una vieja, siempre se revalida.

La apertura de la bandeja revalidaba ~87 ficheros en cada visita aunque su URL ya llevara la huella. Lo que
importa aquí es lo contrario: que tras un despliegue nadie reciba JS viejo bajo una URL «inmutable».
"""

import re
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store
from bandeja.terminal import extension

INMUTABLE = "public, max-age=31536000, immutable"


@pytest.fixture
def web(tmp_path: Path) -> tuple[TestClient, Path]:
    auth_path = tmp_path / "auth.json"
    crear_usuario(auth_path, "ana", "una-contraseña-larga")
    cfg = Config.model_validate({"hosts": ["testserver"]})
    static = tmp_path / "web"
    static.mkdir()
    (static / "app.js").write_text("// v1")
    (static / "styles.css").write_text("body{}")
    (static / "index.html").write_text(
        '<meta name="bandeja-web" content=""><link rel="stylesheet" href="/static/styles.css">'
        '<script src="/static/app.js" defer></script>'
    )
    app = crear_app(
        Store(tmp_path / "t.db"),
        object(),
        Auth(auth_path),
        cfg,
        static_dir=static,
        usuario="ana",
        registro=Registro([extension()]),
    )
    return TestClient(app, base_url="https://testserver"), static


def _url(c: TestClient, fichero: str) -> str:
    m = re.search(rf'"(/static/{re.escape(fichero)}\?v=[0-9a-f]+)"', c.get("/").text)
    assert m, fichero
    return m.group(1)


def test_el_html_y_las_urls_sin_version_se_revalidan_siempre(web: tuple[TestClient, Path]) -> None:
    c, _ = web
    assert c.get("/").headers["cache-control"] == "no-cache"
    assert c.get("/static/app.js").headers["cache-control"] == "no-cache"
    assert c.get("/static/index.html").headers["cache-control"] == "no-cache"
    assert c.get("/ext/terminal/terminal.js").headers["cache-control"] == "no-cache"


def test_las_fuentes_que_pide_el_css_sin_version_no_se_revalidan(
    web: tuple[TestClient, Path],
) -> None:
    c, static = web
    (static / "fonts").mkdir()
    (static / "fonts" / "inter.woff2").write_bytes(b"wOF2")
    assert c.get("/static/fonts/inter.woff2").headers["cache-control"] == "public, max-age=86400"
    # las fuentes y los logos de una extensión, igual (el Mazo y el equipo traen los suyos)
    for ruta in ("/ext/terminal/fonts/x.woff2", "/ext/terminal/logos/empresas/x.svg"):
        assert c.get(ruta).headers["cache-control"] == "public, max-age=86400", ruta


def test_un_estatico_con_su_huella_actual_es_inmutable(web: tuple[TestClient, Path]) -> None:
    c, _ = web
    r = c.get(_url(c, "app.js"))
    assert r.status_code == 200 and r.text == "// v1"
    assert r.headers["cache-control"] == INMUTABLE
    assert c.get(_url(c, "styles.css")).headers["cache-control"] == INMUTABLE
    # La API nunca se guarda, lleve lo que lleve.
    assert c.get("/api/salud?v=abc").headers["cache-control"] == "no-store"


def test_tras_un_despliegue_la_url_vieja_deja_de_ser_inmutable_y_la_nueva_trae_el_js_nuevo(
    web: tuple[TestClient, Path],
) -> None:
    c, static = web
    vieja = _url(c, "app.js")
    (static / "app.js").write_text("// v2 distinto")
    nueva = _url(c, "app.js")
    assert nueva != vieja  # la huella cambia con el fichero
    assert c.get(nueva).text == "// v2 distinto"
    assert c.get(nueva).headers["cache-control"] == INMUTABLE
    # Quien aún pide la URL vieja recibe lo de hoy pero sin que nadie lo guarde como «para siempre».
    assert c.get(vieja).headers["cache-control"] == "no-cache"
    # La del otro fichero no se ve afectada: cada uno tiene su huella.
    assert c.get(_url(c, "styles.css")).headers["cache-control"] == INMUTABLE


def test_una_version_inventada_no_es_inmutable(web: tuple[TestClient, Path]) -> None:
    c, _ = web
    for q in ("?v=", "?v=000000000000", "?v=x&v=y", "?otro=1", f"?v=../{_url(c, 'app.js')[-12:]}"):
        assert c.get(f"/static/app.js{q}").headers["cache-control"] == "no-cache", q
    assert c.get("/static/no-existe.js?v=abc").status_code == 404


def test_un_script_de_extension_es_inmutable_solo_con_la_huella_de_su_extension(
    web: tuple[TestClient, Path],
) -> None:
    c, _ = web
    c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"})
    vista = next(v for v in c.get("/api/yo").json()["vistas"] if v["id"] == "terminal")
    r = c.get(vista["script"])
    assert r.status_code == 200 and r.headers["cache-control"] == INMUTABLE
    for css in vista["css"]:
        assert c.get(css).headers["cache-control"] == INMUTABLE
    assert c.get("/ext/terminal/terminal.js?v=000000000000").headers["cache-control"] == "no-cache"
    assert c.get("/ext/otra/terminal.js?v=000000000000").status_code == 404


def test_la_revalidacion_de_un_inmutable_sigue_siendo_304(web: tuple[TestClient, Path]) -> None:
    c, _ = web
    url = _url(c, "app.js")
    etag = c.get(url).headers["etag"]
    r = c.get(url, headers={"if-none-match": etag})
    assert r.status_code == 304
    assert r.headers["cache-control"] == INMUTABLE


def test_el_index_sin_sesion_nace_con_la_raiz_oculta_y_con_sesion_no(
    web: tuple[TestClient, Path],
) -> None:
    """Sin sesión el «Cargando…» de la raíz parpadearía antes del acceso: no se pinta."""
    c, static = web
    (static / "index.html").write_text('<meta name="bandeja-web" content=""><div id="root">x</div>')
    assert '<div id="root" hidden>' in c.get("/").text
    r = c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"})
    assert r.status_code == 200
    assert '<div id="root">' in c.get("/").text


def test_el_index_solo_ensena_el_acceso_sin_una_sesion_valida(
    web: tuple[TestClient, Path],
) -> None:
    c, static = web
    (static / "index.html").write_text('<main class="login" hidden></main><div id="root">x</div>')
    r = c.get("/")
    assert '<main class="login">' in r.text and r.headers["vary"] == "Cookie, Sec-Fetch-Site"
    c.cookies.set("bandeja_sesion", "caducada")
    assert '<main class="login">' in c.get("/").text
    c.cookies.clear()
    ajena = c.get("/", headers={"sec-fetch-site": "cross-site"}).text  # no se sabe: «Cargando…»
    assert '<main class="login" hidden>' in ajena and '<div id="root">' in ajena
    assert c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"}).is_success
    assert '<main class="login" hidden>' in c.get("/").text
