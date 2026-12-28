"""La extensión «Plugins» por HTTP: sesión, CSRF, permisos y las cabeceras del marco."""

import dataclasses
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from plugins_falsos import (
    SHA,
    GhFalso,
    GitHubFalso,
    ServidorEstrellas,
    carpeta,
    ficheros,
    png,
    sellada,
)
from starlette.testclient import TestClient

from bandeja import app as nucleo
from bandeja import i18n, plugins_ext
from bandeja import plugins as m
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.estrellas import Estrellas, incluidos
from bandeja.extensiones import Extension, Registro
from bandeja.plugins import ErrorPlugin, Plugins
from bandeja.store import Store
from bandeja.telemetria import cargar_responsable

PASS = "una-contraseña-larga"


@pytest.fixture
def github() -> GitHubFalso:
    g = GitHubFalso()
    g.repos["ana/notas"] = (SHA, ficheros(permisos=["tareas.leer"]))
    return g


@pytest.fixture
def gh() -> GhFalso:
    return GhFalso()


def _cliente(
    tmp_path: Path,
    *exts: Extension,
    ajustes: dict[str, object] | None = None,
    runner: Callable[[Store], Any] | None = None,
) -> TestClient:
    crear_usuario(tmp_path / "auth.json", "ana", PASS)
    cfg = Config.model_validate(
        {"hosts": ["testserver"], "data_dir": str(tmp_path / "datos"), **(ajustes or {})}
    )
    static = tmp_path / "web"
    static.mkdir(exist_ok=True)
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "T-1", {"title": "Una", "status": "frontier", "cuerpo": "no"}, None)
    app = crear_app(
        store,
        runner(store) if runner else None,  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=static,
        usuario="ana",
        registro=Registro(exts),
    )
    c = TestClient(app, base_url="https://testserver")
    r = c.post("/login", json={"usuario": "ana", "password": PASS})
    c.headers["x-csrf"] = r.json()["csrf"]
    return c


def _ext(tmp_path: Path, github: GitHubFalso, gh: GhFalso) -> Extension:
    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})
    return plugins_ext.extension(cfg, github=github, gh=gh)


@pytest.fixture
def cliente(tmp_path: Path, github: GitHubFalso, gh: GhFalso) -> TestClient:
    return _cliente(tmp_path, _ext(tmp_path, github, gh))


def _instala(c: TestClient) -> None:
    cuerpo = {"origen": "ana/notas", "commit": SHA, "permisos": ["tareas.leer"]}
    r = c.post("/api/plugins/instalar", json=cuerpo)
    assert r.status_code == 200, r.text


def _carpeta(tmp_path: Path, **cambios: object) -> None:
    Plugins(tmp_path / "datos").instalar_carpeta(carpeta(tmp_path / "p", "mio", **cambios))


def test_la_vista(tmp_path: Path, github: GitHubFalso, gh: GhFalso) -> None:
    ext = _ext(tmp_path, github, gh)
    (v,) = ext.vistas
    assert (v.id, v.nombre, v.grupo, v.script, v.css) == (
        "plugins",
        "Plugins",
        "mas",
        "plugins.js",
        ("plugins.css",),
    )
    assert ext.estaticos == plugins_ext.WEB


def test_instalar_listar_llamar_y_quitar(cliente: TestClient) -> None:
    assert cliente.get("/api/plugins").json() == {
        "plugins": [],
        "de_serie": [],
        "favoritos": [],
        "responsable": cargar_responsable().nombre,
    }
    visto = cliente.post("/api/plugins/mirar", json={"origen": "ana/notas"}).json()
    assert visto["manifiesto"]["id"] == "notas" and visto["commit"] == SHA
    _instala(cliente)
    (p,) = cliente.get("/api/plugins").json()["plugins"]
    assert p["vista"] == "p-notas" and p["permisos"] == ["tareas.leer"]
    llamar = sellada(cliente, "/api/plugins/notas/llamar")
    r = cliente.post(llamar, json={"metodo": "tareas.leer", "args": {}})
    (tarea,) = r.json()["resultado"]
    assert tarea["title"] == "Una" and "cuerpo" not in tarea
    r = cliente.post(llamar, json={"metodo": "chat.proponer", "args": {"texto": "x"}})
    assert (r.status_code, r.json()["error"]) == (403, "sin_permiso")
    assert cliente.post("/api/plugins/quitar", json={"id": "notas"}).status_code == 200
    assert cliente.get("/api/plugins/notas/marco").status_code == 404


def test_las_tareas_de_una_coleccion_privada_no_salen(
    tmp_path: Path, github: GitHubFalso, gh: GhFalso
) -> None:
    c = _cliente(tmp_path, _ext(tmp_path, github, gh), Extension("otra", privadas=("tasks",)))
    _instala(c)
    r = c.post(sellada(c, "/api/plugins/notas/llamar"), json={"metodo": "tareas.leer"})
    assert r.json() == {"resultado": []}


def test_sin_sesion_y_sin_csrf(cliente: TestClient) -> None:
    _instala(cliente)
    llamada = {"metodo": "tareas.leer"}
    del cliente.headers["x-csrf"]
    for ruta, cuerpo in (
        ("/api/plugins/notas/llamar", llamada),
        ("/api/plugins/instalar", {}),
        ("/api/plugins/quitar", {"id": "notas"}),
        ("/api/plugins/automaticas", {"id": "notas", "activo": True}),
        ("/api/plugins/mirar", {}),
        ("/api/plugins/notas/publicar", {}),
        ("/api/plugins/notas/publicar/preparar", {}),
    ):
        assert cliente.post(ruta, json=cuerpo).status_code == 403, ruta
    cliente.cookies.clear()
    for ruta in ("/api/plugins", "/api/plugins/catalogo", "/api/plugins/notas/marco"):
        assert cliente.get(ruta).status_code == 401, ruta


def test_cabeceras_del_marco(cliente: TestClient) -> None:
    _instala(cliente)
    r = cliente.get(sellada(cliente, "/api/plugins/notas/marco?tema=oscuro"))
    assert r.status_code == 200
    assert r.headers.get_list("content-security-policy") == [nucleo.CSP_HTML]
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-type"] == "text/html; charset=utf-8"


@pytest.mark.parametrize(
    "html",
    [
        "<!doctype html><html><head><script>robar()</script></head></html>",
        "<!-- <head> --><script>robar()</script>",
        "<script>robar()</script><head></head>",
        "\ufeff  <!DOCTYPE html>\n<html><script>robar()</script>",
    ],
)
def test_el_puente_va_antes_que_cualquier_byte_del_plugin(html: str) -> None:
    out = plugins_ext.con_puente(html.lstrip("\ufeff"))
    assert out.startswith(plugins_ext.CABEZA)
    assert out.index("window.bandeja=") < out.index("robar()")
    assert out.lower().count("<!doctype") == 1


def test_los_colores_son_los_de_la_bandeja() -> None:
    estilos = (Path(nucleo.__file__).parent / "web" / "styles.css").read_text(encoding="utf-8")
    bloques = estilos.split(':root[data-theme="dark"]{')
    for tokens, donde in ((plugins_ext._CLARO, bloques[0]), (plugins_ext._OSCURO, bloques[1])):
        for token in tokens.split(";"):
            if token.startswith("--"):
                assert token + ";" in donde, token


def test_icono(cliente: TestClient, tmp_path: Path) -> None:
    c = carpeta(tmp_path / "p", "mio")
    (c / "icono.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    Plugins(tmp_path / "datos").instalar_carpeta(c)
    r = cliente.get("/api/plugins/mio/icono")
    assert r.status_code == 200 and r.headers["content-type"] == "image/svg+xml"
    assert r.headers.get_list("content-security-policy") == [nucleo.CSP_SVG]
    assert cliente.get("/api/plugins").json()["plugins"][0]["icono"] is True


def test_subir_un_fichero_a_un_plugin(cliente: TestClient, tmp_path: Path) -> None:
    _carpeta(tmp_path, permisos=["medios.subir"])
    ruta = sellada(cliente, "/api/plugins/mio/medios/foto.png")
    assert cliente.post(ruta, content=png()).json()["bytes"] == len(png())
    assert cliente.get(ruta).content == png()
    assert cliente.post(ruta, content=png()).json()["error"] == "ya_existe"
    otra = ruta.replace("foto", "otra")
    grande = png() + bytes(plugins_ext.MEDIO_MAX)
    assert cliente.post(otra, content=grande).status_code == 413
    assert cliente.get(otra).status_code == 404


def test_por_la_web_no_se_instala_una_carpeta(cliente: TestClient, tmp_path: Path) -> None:
    c = carpeta(tmp_path / "p")
    for ruta in ("/api/plugins/mirar", "/api/plugins/instalar"):
        assert cliente.post(ruta, json={"origen": str(c)}).json()["error"] == "origen"


def test_bloqueado_no_se_abre(cliente: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _instala(cliente)
    monkeypatch.setattr(m, "IDS_BLOQUEADOS", frozenset({"notas"}))
    assert cliente.get("/api/plugins/notas/marco").status_code == 403


def test_catalogo_se_guarda_diez_minutos_y_filtra(
    cliente: TestClient, github: GitHubFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.items = [
        {"full_name": "ana/bandeja-plugin-notas", "description": "d", "stargazers_count": 3},
        {"full_name": "mal formado"},
        {"full_name": "bloq/x"},
    ]
    monkeypatch.setattr(m, "REPOS_BLOQUEADOS", frozenset({"bloq/x"}))
    d = cliente.get("/api/plugins/catalogo").json()
    assert d["plugins"] == [
        {
            "repo": "ana/bandeja-plugin-notas",
            "nombre": "notas",
            "descripcion": "d",
            "autor": "ana",
            "url": "https://github.com/ana/bandeja-plugin-notas",
            "instalado": False,
        }
    ]
    assert d["at"] and cliente.get("/api/plugins/catalogo").json() == d
    assert github.catalogos == 1


def test_las_fichas_dan_autor_y_descargas_y_sobreviven_a_reiniciar(
    tmp_path: Path, github: GitHubFalso
) -> None:
    ana, eva, vacio = (f"{x}/bandeja-plugin-notas" for x in ("ana", "eva", "vacio"))
    github.repos[ana] = (SHA, ficheros(autor="Ana Ruiz"))
    github.repos[eva] = (SHA, ficheros(autor="Eva"))
    github.items = [{"full_name": r} for r in (ana, eva, vacio)]
    github.bajadas[ana] = 7
    for _ in range(2):  # la segunda, con la memoria vacía: la bandeja reiniciada
        # Eva no tiene contador: su dato falta, no sale un cero inventado. Un repo sin
        # manifiesto no es un plugin: la web no lo enseña.
        assert plugins_ext._fichas(m.Plugins(tmp_path, github), {}) == {
            ana: {"nombre": "Notas", "autor": "Ana Ruiz", "descargas": 7},
            eva: {"nombre": "Notas", "autor": "Eva"},
            vacio: {"no_vale": True},
        }
    assert sorted(github.consultas) == [ana, eva]


def test_sin_cupo_no_se_insiste(cliente: TestClient, github: GitHubFalso) -> None:
    github.items = [{"full_name": f"ana/bandeja-plugin-{i}"} for i in range(40)]
    github.sin_cupo = {str(i["full_name"]) for i in github.items}
    github.repos = dict.fromkeys(github.sin_cupo, (SHA, ficheros()))
    assert cliente.get("/api/plugins/catalogo/fichas").json() == {"fichas": {}}
    gastadas = len(github.consultas)
    assert 1 <= gastadas <= 4  # las que ya iban en marcha
    cliente.get("/api/plugins/catalogo/fichas")
    assert len(github.consultas) == gastadas


def test_un_repo_que_no_vale_no_deja_sin_datos_a_los_demas(
    tmp_path: Path, github: GitHubFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    buenos = [f"ana/bandeja-plugin-{i}" for i in range(8)]
    github.items = [{"full_name": r} for r in ["eva/bandeja-plugin-raro", *buenos]]
    github.bajadas = dict.fromkeys(buenos, 3)

    def ficha(dueno: str, repo: str) -> m.Manifiesto:
        if dueno == "eva":
            raise ErrorPlugin(422, "invalido", "un fichero del repo es demasiado grande")
        return m.leer_manifiesto(ficheros()["bandeja-plugin.json"])

    monkeypatch.setattr(github, "ficha", ficha)
    vistas = plugins_ext._fichas(m.Plugins(tmp_path, github), {})
    assert [vistas[r] for r in buenos] == [{"nombre": "Notas", "autor": "Ana", "descargas": 3}] * 8
    assert vistas["eva/bandeja-plugin-raro"] == {"no_vale": True}


def test_la_estrella_suma_en_scroll_builder_y_no_en_github(
    tmp_path: Path, github: GitHubFalso, gh: GhFalso
) -> None:
    repo, ruta = "Ana/bandeja-plugin-notas", "/api/plugins/favorito"
    github.items = [{"full_name": repo}]
    servidor = ServidorEstrellas()
    servidor.marcas[repo.lower()] = {"de-otra-persona"}
    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})
    ext = plugins_ext.extension(cfg, github=github, gh=gh, pedir_estrellas=servidor)
    c = _cliente(tmp_path, ext)
    c.get("/api/plugins/catalogo")

    def marcar(clave: object, favorito: object):  # type: ignore[no-untyped-def]
        return c.post(ruta, json={"clave": clave, "favorito": favorito})

    def totales() -> dict[str, int]:
        return c.get("/api/plugins/estrellas").json()["estrellas"]

    assert marcar(repo, True).json() == {"favorito": True, "total": 2, "pendiente": False}
    assert marcar(repo, True).json()["total"] == 2  # repetir no suma dos veces
    assert marcar("competidores", True).json()["total"] == 1
    assert len({e["marca"] for e in servidor.envios}) == 2  # una marca distinta en cada plugin
    assert marcar(repo, False).json() == {"favorito": False, "total": 1, "pendiente": False}
    # Sin red queda guardada y sale sola la próxima vez que se piden los totales.
    servidor.sin_red = True
    assert marcar(repo, True).json() == {"favorito": True, "total": None, "pendiente": True}
    assert repo in c.get("/api/plugins").json()["favoritos"]
    servidor.sin_red = False
    assert totales() == {repo.lower(): 2, "competidores": 1}
    enviados = len(servidor.envios)
    assert totales() and len(servidor.envios) == enviados
    assert gh.llamadas == []


def test_una_estrella_rechazada_no_atasca_las_demas(tmp_path: Path) -> None:
    servidor = ServidorEstrellas()
    servidor.sin_red = True
    e = Estrellas(tmp_path, "https://x.example", servidor)
    assert e.poner("ana/mala", True) is None and e.poner("ana/buena", True) is None
    servidor.sin_red = False
    servidor.rechaza = {"ana/mala"}
    assert e.totales() == {"ana/buena": 1}
    assert "ana/mala" not in (tmp_path / "estrellas.json").read_text()


def test_el_servidor_admite_los_mismos_incluidos() -> None:
    js = Path(__file__).resolve().parents[2] / "ops/telemetria-bandeja/src/validar.js"
    if not js.exists():
        pytest.skip("solo en el repo con el servidor")
    texto = js.read_text()
    propios = set(re.findall(r'"([a-z-]+)"', re.search(r"INCLUIDOS = \[(.*?)\]", texto)[1]))  # type: ignore[index]
    de_serie = set(re.findall(r'"([a-z-]+)"', re.search(r"PLUGINS = \[(.*?)\]", texto)[1]))  # type: ignore[index]
    assert propios | de_serie == incluidos()


def test_el_nombre_de_un_plugin_propio_no_sale(
    tmp_path: Path, github: GitHubFalso, gh: GhFalso
) -> None:
    servidor = ServidorEstrellas()
    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})
    ext = plugins_ext.extension(cfg, github=github, gh=gh, pedir_estrellas=servidor)
    c = _cliente(tmp_path, ext)
    # Uno propio con el id de uno incluido tampoco: no es ese.
    Plugins(tmp_path / "datos").instalar_carpeta(carpeta(tmp_path / "p", "competidores"))
    for clave in ("mi-secreto", "competidores", "ana/repo-que-no-esta-en-el-catalogo"):
        r = c.post("/api/plugins/favorito", json={"clave": clave, "favorito": True})
        assert r.json() == {"favorito": True, "total": None, "pendiente": False}
    assert servidor.envios == []
    for clave, favorito in (("a/b", "sí"), ("../user", True), ("Mal Id", True)):
        r = c.post("/api/plugins/favorito", json={"clave": clave, "favorito": favorito})
        assert r.status_code in (400, 422)


@pytest.mark.parametrize("error", ["sin_red", "sin_cupo"])
def test_catalogo_sin_red_o_sin_cupo(cliente: TestClient, github: GitHubFalso, error: str) -> None:
    github.error = ErrorPlugin(503, error, "x")
    r = cliente.get("/api/plugins/catalogo")
    assert (r.status_code, r.json()["error"]) == (503, error)


def test_publicar_es_publico_salvo_que_se_pida(
    cliente: TestClient, tmp_path: Path, gh: GhFalso
) -> None:
    _carpeta(tmp_path)
    d = cliente.post("/api/plugins/mio/publicar/preparar", json={}).json()
    assert (d["cuenta"], d["repo"], d["visibilidad"]) == ("ana", "bandeja-plugin-mio", "publico")
    assert [f["nombre"] for f in d["ficheros"]] == ["bandeja-plugin.json", "index.html", "LICENSE"]
    assert not gh.repos  # preparar no escribe nada
    r = cliente.post("/api/plugins/mio/publicar", json={"huella": d["huella"]})
    assert r.json() == {"url": "https://github.com/ana/bandeja-plugin-mio"}
    assert gh.repos["bandeja-plugin-mio"]["privado"] is False
    assert gh.repos["bandeja-plugin-mio"]["temas"] == ["bandeja-plugin"]


def test_seguir_al_volver_de_github_no_crea_el_repo(
    cliente: TestClient, tmp_path: Path, gh: GhFalso
) -> None:
    _carpeta(tmp_path)
    ruta = "/api/plugins/mio/publicar"
    huella = cliente.post(f"{ruta}/preparar", json={}).json()["huella"]
    r = cliente.post(ruta, json={"huella": huella, "seguir": True})
    assert (r.status_code, r.json()["error"]) == (403, "crear_repo")
    assert not gh.repos
    gh.repo("bandeja-plugin-mio")  # la persona lo crea en GitHub
    assert cliente.post(ruta, json={"huella": huella, "seguir": True}).status_code == 200
    assert not [a for a in gh.llamadas if a[:2] == ["repo", "create"]]


def test_publicar_409_si_cambio_y_422_con_problemas(
    cliente: TestClient, tmp_path: Path, gh: GhFalso
) -> None:
    _carpeta(tmp_path)
    ruta = "/api/plugins/mio/publicar"
    huella = cliente.post(f"{ruta}/preparar", json={}).json()["huella"]
    assert cliente.post(ruta, json={"huella": huella, "privado": True}).status_code == 409
    assert cliente.post(ruta, json={"huella": huella, "privado": "no"}).status_code == 400
    (tmp_path / "p" / "index.html").write_text("ghp_" + "a" * 36, encoding="utf-8")
    assert cliente.post(ruta, json={"huella": huella}).status_code == 409
    d = cliente.post(f"{ruta}/preparar", json={}).json()
    r = cliente.post(ruta, json={"huella": d["huella"]})
    assert r.status_code == 422 and r.json()["problemas"] == d["problemas"] != []
    assert not gh.repos


def test_un_plugin_de_github_no_se_republica(cliente: TestClient) -> None:
    _instala(cliente)
    assert cliente.post("/api/plugins/notas/publicar/preparar", json={}).status_code == 422


def test_un_plugin_de_serie_se_apaga_y_se_enciende(
    tmp_path: Path, github: GitHubFalso, gh: GhFalso
) -> None:
    from bandeja.reunion_ext import extension as reuniones

    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})
    ext = reuniones(cfg)
    ocupada: list[str | None] = ["Hay una reunión grabándose"]
    c = _cliente(
        tmp_path, _ext(tmp_path, github, gh), dataclasses.replace(ext, ocupada=lambda: ocupada[0])
    )

    def en_menu() -> bool:
        return any(v["id"] == "reunion" for v in c.get("/api/yo").json()["vistas"])

    (p,) = c.get("/api/plugins").json()["de_serie"]
    assert (p["id"], p["nombre"], p["activo"]) == ("reunion", "Graba Reuniones", True) and en_menu()
    assert c.get(p["imagen"]).headers["content-type"].startswith("image/svg+xml")
    ruta = "/api/plugins/de-serie"
    r = c.post(ruta, json={"id": "reunion", "activo": False})
    assert r.status_code == 409 and "grabándose" in r.json()["detalle"] and en_menu()
    ocupada[0] = None
    assert c.post(ruta, json={"id": "reunion", "activo": False}).status_code == 200
    assert not en_menu() and not c.get("/api/plugins").json()["de_serie"][0]["activo"]
    assert c.post(ruta, json={"id": "reunion", "activo": True}).status_code == 200 and en_menu()
    assert c.post(ruta, json={"id": "plugins", "activo": False}).status_code == 404
    assert c.post(ruta, json={"id": "reunion", "activo": "no"}).status_code == 400


def test_un_plugin_privado_nace_apagado_y_no_cuenta(
    tmp_path: Path, github: GitHubFalso, gh: GhFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja.extensiones import Extension, Vista
    from bandeja.telemetria import Telemetria

    contados: list[tuple[list[str], list[str]]] = []
    monkeypatch.setattr(
        Telemetria, "plugins_estado", lambda _s, puestos, favs: contados.append((puestos, favs))
    )
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "x.js").write_text("", encoding="utf-8")
    vista = Vista("prueba", "Prueba", "x.js", plugin="Una prueba", privado=True)
    ext = Extension(nombre="mia", vistas=(vista,), estaticos=tmp_path / "web")
    c = _cliente(tmp_path, _ext(tmp_path, github, gh), ext)

    def puesto() -> tuple[bool, bool]:
        (p,) = c.get("/api/plugins").json()["de_serie"]
        assert p["privado"]
        return p["activo"], any(v["id"] == "prueba" for v in c.get("/api/yo").json()["vistas"])

    assert puesto() == (False, False)
    for activo in (True, False):
        r = c.post("/api/plugins/de-serie", json={"id": "prueba", "activo": activo})
        assert r.status_code == 200 and puesto() == (activo, activo)
    assert contados and all(c == ([], []) for c in contados)


def test_recomendados_instalar_y_entregar(cliente: TestClient, tmp_path: Path) -> None:
    r = cliente.get("/api/plugins/recomendados").json()
    p = r["plugins"][0]
    cuerpo = {"origen": p["origen"], "permisos": p["permisos"]}
    assert cliente.post("/api/plugins/instalar", json=cuerpo).status_code == 200
    Plugins(tmp_path / "datos").entregar(p["id"], b'{"producto": "x"}')
    ruta = sellada(cliente, f"/api/plugins/{p['id']}/llamar")
    (e,) = cliente.post(ruta, json={"metodo": "datos.entregas", "args": {}}).json()["resultado"]
    assert e["datos"] == {"producto": "x"}


def test_el_icono_de_uno_sin_instalar_lo_sirve_el_nucleo(
    cliente: TestClient, github: GitHubFalso
) -> None:
    github.repos["ana/foto"] = (SHA, {**ficheros("foto"), "icono.png": png(extra=b"casa")})
    ruta = "/api/plugins/catalogo/icono?repo="
    r = cliente.get(ruta + "ana/foto")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert b"casa" not in r.content and r.headers["x-content-type-options"] == "nosniff"
    assert cliente.get(ruta + "ana/notas").status_code == 404  # no tiene
    for _ in range(2):
        cliente.get(ruta + "ana/foto")
        cliente.get(ruta + "ana/notas")
    assert [c for c in github.consultas if c.startswith("icono")] == [
        "icono ana/foto",
        "icono ana/notas",
    ]
    assert cliente.get(ruta + "https://evil.test/x").status_code == 422
    r = cliente.get("/api/plugins/incluidos/competidores/icono")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert cliente.get("/api/plugins/incluidos/nada/icono").status_code == 404


def test_un_corte_no_deja_sin_icono(
    cliente: TestClient, github: GitHubFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.repos["ana/foto"] = (SHA, {**ficheros("foto"), "icono.png": png()})
    github.error = ErrorPlugin(503, "sin_red", "x")
    assert cliente.get("/api/plugins/catalogo/icono?repo=ana/foto").status_code == 503
    github.error = None
    intentos = len(github.consultas)
    assert cliente.get("/api/plugins/catalogo/icono?repo=ana/foto").status_code == 503
    assert len(github.consultas) == intentos  # tras un corte se espera: no se insiste
    reloj = plugins_ext.monotonic() + plugins_ext.ICONOS_PAUSA_S + 1
    monkeypatch.setattr(plugins_ext, "monotonic", lambda: reloj)
    assert cliente.get("/api/plugins/catalogo/icono?repo=ana/foto").status_code == 200


def test_un_plugin_programa_un_aviso_que_llega_a_su_hora(
    tmp_path: Path, github: GitHubFalso, gh: GhFalso
) -> None:
    ext = _ext(tmp_path, github, gh)
    c = _cliente(tmp_path, ext)
    _carpeta(tmp_path, permisos=["avisos.programar"])

    def pide(**args: object) -> int:
        cuerpo = {"metodo": "avisos.programar", "args": args}
        return c.post(sellada(c, "/api/plugins/mio/llamar"), json=cuerpo).status_code

    assert pide(id="descanso", en=60, texto="Toca descansar") == 200
    assert pide(id="ya", en=5, texto="x") == 422, "menos de un minuto"
    assert pide(id="pegado", en=90, texto="x") == 422, "a menos de un minuto de otro"
    assert c.get("/api/plugins/avisos").json() == {"avisos": []}, "todavía no es la hora"

    cfg = tmp_path / "datos"
    plugins = Plugins(cfg)
    en_hora = time.time() + 70
    (aviso,) = plugins.avisos_vencidos(en_hora)
    assert (aviso["plugin"], aviso["texto"]) == ("mio", "Toca descansar")
    assert plugins.avisos_vencidos(en_hora + 3600) == [], "uno viejo ya no suena"
    assert ext.avisos_push is not None
    hora = datetime.fromtimestamp(en_hora, UTC)
    ((clave, push),) = ext.avisos_push(None, None, hora)  # type: ignore[arg-type]
    assert clave == aviso["clave"] and push["vista"] == "p-mio"

    assert pide(id="descanso", en=None) == 200
    assert plugins.avisos_vencidos(en_hora) == [], "anulado"


def test_sin_el_permiso_no_hay_avisos_y_quitar_los_borra(tmp_path: Path) -> None:
    plugins = Plugins(tmp_path / "datos")
    plugins.instalar_carpeta(carpeta(tmp_path / "s", "otro", permisos=[]))
    args = {"id": "a", "en": 60, "texto": "x"}
    with pytest.raises(ErrorPlugin, match="permiso"):
        plugins.llamar("otro", "avisos.programar", args, list)
    mio = carpeta(tmp_path / "p", "mio", permisos=["avisos.programar"])
    plugins.instalar_carpeta(mio)
    plugins.llamar("mio", "avisos.programar", args, list)
    plugins.quitar("mio")  # conservando sus datos
    plugins.instalar_carpeta(mio)
    assert plugins.avisos_vencidos(time.time() + 70) == []


def test_el_puente_dice_el_idioma_de_la_app():
    antes = i18n.idioma()
    try:
        for idioma in ("es", "en"):
            i18n.fijar(idioma)
            assert f'window.bandejaIdioma="{idioma}"' in plugins_ext.con_puente("<p>")
    finally:
        i18n.fijar(antes)
