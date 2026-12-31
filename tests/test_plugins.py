"""Los plugins: formato, disco, GitHub y lo que cada uno puede pedir (ADR-039)."""

import io
import json
import os
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from plugins_falsos import OTRO_SHA, SHA, GitHubFalso, carpeta, ficheros, manifiesto, png

from bandeja import plugins as m
from bandeja.plugins import ErrorPlugin, GitHub, Plugins


@pytest.fixture
def gh() -> GitHubFalso:
    g = GitHubFalso()
    g.repos["ana/notas"] = (SHA, ficheros(permisos=["tareas.leer"]))
    return g


@pytest.fixture
def plugins(tmp_path: Path, gh: GitHubFalso) -> Plugins:
    return Plugins(tmp_path / "datos", gh)


def _error(fn: Any, *args: Any) -> ErrorPlugin:
    with pytest.raises(ErrorPlugin) as e:
        fn(*args)
    return e.value


# --- el manifiesto ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cambios", "dice"),
    [
        ({"extra": 1}, "clave desconocida"),
        ({"permisos": ["red"]}, "permiso desconocido"),
        ({"permisos": "tareas.leer"}, "lista"),
        ({"id": "../x"}, "id"),
        ({"id": "A"}, "id"),
        ({"id": "x" * 39}, "id"),
        ({"nombre": "\u041c\u0430\u0455"}, "nombre"),
        ({"nombre": "Chat"}, "nombre"),
        ({"nombre": " MÁS. "}, "nombre"),
        ({"nombre": "En directo"}, "nombre"),
        ({"nombre": "\u0421hat"}, "nombre"),
        ({"nombre": "Ch\u200bat"}, "nombre"),
        ({"nombre": "x" * 41}, "nombre"),
        ({"nombre": "a\nb"}, "nombre"),
        ({"descripcion": "x" * 141}, "descripcion"),
        ({"autor": ""}, "autor"),
        ({"version": "1.0"}, "version"),
        ({"licencia": "Propietaria"}, "licencia"),
        ({"formato": 2}, "formato"),
        ({"formato": True}, "formato"),
    ],
)
def test_manifiesto_invalido_se_explica(cambios: dict[str, Any], dice: str) -> None:
    crudo = json.dumps(manifiesto(**cambios)).encode()
    assert dice in _error(m.leer_manifiesto, crudo).detalle


@pytest.mark.parametrize("crudo", [b"{", b"[]", b"\xff", b"[" * 5000])
def test_manifiesto_que_no_es_un_objeto(crudo: bytes) -> None:
    assert _error(m.leer_manifiesto, crudo).status == 422


@pytest.mark.parametrize(
    "origen", ["o/r", "https://github.com/o/r", "https://github.com/o/r.git", "o/r/"]
)
def test_origenes_admitidos(origen: str) -> None:
    assert m.leer_origen(origen) == ("o", "r")


@pytest.mark.parametrize(
    "origen",
    [
        "http://github.com/o/r",
        "https://github.com.evil.test/o/r",
        "https://evil.test/o/r",
        "o/..",
        "o/.",
        "../r",
        "o/r/../x",
        "o/r?x=1",
        "o/r#x",
        "o@evil/r",
        "o/r\n",
        "/tmp/carpeta",
        None,
    ],
)
def test_origenes_rechazados(origen: Any) -> None:
    if origen == "o/r\n":  # el salto del final se recorta: sigue siendo o/r
        assert m.leer_origen(origen) == ("o", "r")
        return
    assert _error(m.leer_origen, origen).error == "origen"


# --- carpetas -------------------------------------------------------------------------------------


@pytest.mark.parametrize("nombre", ["index.html", "bandeja-plugin.json", "icono.svg", "LICENSE"])
def test_un_enlace_simbolico_no_se_lee(tmp_path: Path, plugins: Plugins, nombre: str) -> None:
    c = carpeta(tmp_path / "p")
    secreto = tmp_path / "secreto"
    secreto.write_text("no", encoding="utf-8")
    (c / nombre).unlink(missing_ok=True)
    (c / nombre).symlink_to(secreto)
    assert "enlace simbólico" in _error(plugins.instalar_carpeta, c).detalle


def test_un_enlace_puesto_despues_de_instalar_no_se_sirve(tmp_path: Path, plugins: Plugins) -> None:
    c = carpeta(tmp_path / "p")
    plugins.instalar_carpeta(c)
    (tmp_path / "secreto").write_text("no", encoding="utf-8")
    (c / "index.html").unlink()
    (c / "index.html").symlink_to(tmp_path / "secreto")
    assert _error(plugins.indice, "notas").status == 422
    assert "enlace" in plugins.lista()[0]["error"]


def test_la_carpeta_cambiada_por_un_enlace_no_se_sigue(tmp_path: Path, plugins: Plugins) -> None:
    c = carpeta(tmp_path / "p")
    plugins.instalar_carpeta(c)
    otra = carpeta(tmp_path / "otra")
    c.rename(tmp_path / "vieja")
    c.symlink_to(otra)
    assert _error(plugins.indice, "notas").status == 422


def test_lo_que_no_es_un_fichero_normal_no_cuelga(tmp_path: Path, plugins: Plugins) -> None:
    c = carpeta(tmp_path / "p")
    os.mkfifo(c / "icono.svg")
    assert "no es un fichero normal" in _error(plugins.instalar_carpeta, c).detalle


@pytest.mark.parametrize(
    ("nombre", "tope"), [("index.html", 2 * 1024 * 1024), ("icono.svg", 20480)]
)
def test_tope_de_tamano(tmp_path: Path, plugins: Plugins, nombre: str, tope: int) -> None:
    c = carpeta(tmp_path / "p")
    (c / nombre).write_bytes(b"a" * (tope + 1))
    assert "pasa de" in _error(plugins.instalar_carpeta, c).detalle


def test_index_que_no_es_utf8(tmp_path: Path, plugins: Plugins) -> None:
    c = carpeta(tmp_path / "p")
    (c / "index.html").write_bytes(b"\xff\xfe")
    assert "UTF-8" in _error(plugins.instalar_carpeta, c).detalle


def test_la_carpeta_se_lee_en_vivo_sin_ganar_permisos(tmp_path: Path, plugins: Plugins) -> None:
    c = carpeta(tmp_path / "p")
    plugins.instalar_carpeta(c)
    carpeta(c, permisos=["tareas.leer"], version="2.0.0")
    (p,) = plugins.lista()
    assert p["version"] == "2.0.0" and p["permisos"] == []
    assert _error(plugins.llamar, "notas", "tareas.leer", {}, list).error == "sin_permiso"
    assert plugins.mirar_carpeta(c)["permisos_nuevos"] == ["tareas.leer"]
    plugins.instalar_carpeta(c)  # aceptarlos es instalar otra vez
    assert plugins.llamar("notas", "tareas.leer", {}, list) == []


def test_la_carpeta_no_puede_cambiar_de_id(tmp_path: Path, plugins: Plugins) -> None:
    c = carpeta(tmp_path / "p")
    plugins.instalar_carpeta(c)
    carpeta(c, "otro")
    assert _error(plugins.indice, "notas").status == 422


# --- desde GitHub --------------------------------------------------------------------------------


def test_mirar_e_instalar_lo_mirado(plugins: Plugins, gh: GitHubFalso) -> None:
    visto = plugins.mirar("https://github.com/ana/notas")
    assert visto["commit"] == SHA and visto["instalado"] is False
    assert visto["permisos_nuevos"] == []  # la primera vez no se marca nada como nuevo
    assert visto["permisos"][0]["texto"].startswith("Leer tus tareas")
    plugins.instalar("ana/notas", SHA, ["tareas.leer"])
    (p,) = plugins.lista()
    assert p["origen"] == {"tipo": "github", "repo": "ana/notas", "commit": SHA}
    assert p["vista"] == "p-notas" and p["icono"] is False and p["error"] is None
    assert "hola" in plugins.indice("notas")
    assert "GUIA.md" not in gh.pedidos


@pytest.mark.parametrize(
    ("commit", "permisos", "error"),
    [
        (OTRO_SHA, ["tareas.leer"], "cambio"),
        (None, ["tareas.leer"], "cambio"),
        (SHA, [], "permisos"),
        (SHA, ["tareas.leer", "chat.proponer"], "permisos"),
        (SHA, None, "permisos"),
    ],
)
def test_no_instala_nada_distinto_de_lo_mirado(
    plugins: Plugins, commit: Any, permisos: Any, error: str
) -> None:
    e = _error(plugins.instalar, "ana/notas", commit, permisos)
    assert (e.status, e.error) == (409, error)
    assert plugins.registro() == {}


def test_actualizar_marca_solo_los_permisos_nuevos(plugins: Plugins, gh: GitHubFalso) -> None:
    plugins.instalar("ana/notas", SHA, ["tareas.leer"])
    gh.repos["ana/notas"] = (OTRO_SHA, ficheros(permisos=["tareas.leer", "chat.proponer"]))
    visto = plugins.mirar("ana/notas")
    assert visto["instalado"] and visto["permisos_nuevos"] == ["chat.proponer"]


def test_un_fallo_a_medias_conserva_la_version_anterior(
    plugins: Plugins, gh: GitHubFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugins.instalar("ana/notas", SHA, ["tareas.leer"])
    antes = plugins.indice("notas")
    nuevos = ficheros(permisos=["tareas.leer"], version="2.0.0")
    nuevos["index.html"] = b"<p>nueva</p>"
    gh.repos["ana/notas"] = (OTRO_SHA, nuevos)

    def falla(*_: Any) -> None:
        raise OSError("disco lleno")

    with monkeypatch.context() as mp:
        mp.setattr(Plugins, "_guardar_registro", falla)
        with pytest.raises(OSError):
            plugins.instalar("ana/notas", OTRO_SHA, ["tareas.leer"])
    assert plugins.indice("notas") == antes
    assert len(list((plugins.raiz / "notas").glob("v-*"))) == 1
    plugins.instalar("ana/notas", OTRO_SHA, ["tareas.leer"])
    assert plugins.indice("notas") == "<p>nueva</p>"
    assert len(list((plugins.raiz / "notas").glob("v-*"))) == 1


def test_otro_origen_con_el_mismo_id_no_pisa_ni_hereda(
    tmp_path: Path, plugins: Plugins, gh: GitHubFalso
) -> None:
    plugins.instalar("ana/notas", SHA, ["tareas.leer"])
    plugins.llamar("notas", "datos.guardar", {"datos": {"secreto": 1}}, list)
    gh.repos["mal/notas"] = (SHA, ficheros())
    assert plugins.mirar("mal/notas")["id_ocupado"] is True
    assert _error(plugins.instalar, "mal/notas", SHA, []).error == "id_ocupado"
    plugins.quitar("notas")  # sin borrar los datos
    plugins.instalar("mal/notas", SHA, [])
    assert plugins.llamar("notas", "datos.leer", {}, list) is None
    plugins.quitar("notas")
    plugins.instalar("ana/notas", SHA, ["tareas.leer"])
    assert plugins.llamar("notas", "datos.leer", {}, list) == {"secreto": 1}
    plugins.quitar("notas", True)
    assert not (plugins.raiz / "notas").exists()


def test_quitar_no_toca_la_carpeta_de_la_persona(tmp_path: Path, plugins: Plugins) -> None:
    c = carpeta(tmp_path / "p")
    plugins.instalar_carpeta(c)
    plugins.quitar("notas", True)
    assert (c / "index.html").is_file() and plugins.lista() == []


def test_bloqueado_ni_se_instala_ni_se_abre(
    plugins: Plugins, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as mp:
        mp.setattr(m, "REPOS_BLOQUEADOS", frozenset({"ana/notas"}))
        assert _error(plugins.mirar, "Ana/Notas").error == "bloqueado"
        assert _error(plugins.instalar, "ana/notas", SHA, ["tareas.leer"]).error == "bloqueado"
    plugins.instalar("ana/notas", SHA, ["tareas.leer"])
    monkeypatch.setattr(m, "IDS_BLOQUEADOS", frozenset({"notas"}))
    assert plugins.lista()[0]["bloqueado"] is True
    assert _error(plugins.indice, "notas").error == "bloqueado"
    assert _error(plugins.llamar, "notas", "datos.leer", {}, list).error == "bloqueado"
    plugins.quitar("notas")


def test_un_repo_sin_manifiesto_no_descarga_lo_demas(plugins: Plugins, gh: GitHubFalso) -> None:
    gh.repos["ana/x"] = (SHA, {"index.html": b"x"})
    assert "no es un plugin" in _error(plugins.mirar, "ana/x").detalle
    assert gh.pedidos == ["bandeja-plugin.json"]


def test_un_registro_danado_no_se_pisa(plugins: Plugins) -> None:
    plugins.raiz.mkdir(parents=True)
    (plugins.raiz / "registro.json").write_text("{", encoding="utf-8")
    assert _error(plugins.instalar, "ana/notas", SHA, ["tareas.leer"]).error == "registro"
    assert (plugins.raiz / "registro.json").read_text(encoding="utf-8") == "{"


# --- el puente, en el servidor -------------------------------------------------------------------


def test_sin_permiso_no_hay_tareas_ni_borrador(tmp_path: Path, plugins: Plugins) -> None:
    plugins.instalar_carpeta(carpeta(tmp_path / "p"))
    for metodo in ("tareas.leer", "chat.proponer"):
        e = _error(plugins.llamar, "notas", metodo, {"texto": "x"}, list)
        assert (e.status, e.error) == (403, "sin_permiso")
    assert _error(plugins.llamar, "notas", "tareas.borrar", {}, list).status == 400
    assert _error(plugins.llamar, "nada", "datos.leer", {}, list).status == 404
    assert _error(plugins.llamar, "../x", "datos.leer", {}, list).status == 422


def test_las_tareas_solo_llevan_los_campos_del_contrato(tmp_path: Path, plugins: Plugins) -> None:
    plugins.instalar_carpeta(carpeta(tmp_path / "p", permisos=["tareas.leer"]))
    docs = [
        {
            "id": f"T-{i:04}",
            "version": 3,
            "data": {
                "title": "t",
                "status": "done" if i < 5 else "frontier",
                "scope": "proy-a",
                "priority": 1,
                "due": {"secreto": 1},
                "description": "no sale",
                "lane": "no sale",
            },
        }
        for i in range(600)
    ]
    out = plugins.llamar("notas", "tareas.leer", {}, lambda: docs)
    assert len(out) == 500 and out[0]["id"] == "T-0005"  # las abiertas primero
    assert set(out[0]) == {"id", "title", "status", "scope", "priority", "due"}
    assert out[0]["due"] is None


def test_datos_propios_con_tope(tmp_path: Path, plugins: Plugins) -> None:
    plugins.instalar_carpeta(carpeta(tmp_path / "p"))
    assert plugins.llamar("notas", "datos.leer", {}, list) is None
    assert plugins.llamar("notas", "datos.guardar", {"datos": [1, "á"]}, list) is True
    assert plugins.llamar("notas", "datos.leer", None, list) == [1, "á"]
    grande = {"datos": "x" * (256 * 1024)}
    assert _error(plugins.llamar, "notas", "datos.guardar", grande, list).status == 413
    for malo in ({}, {"datos": float("nan")}, {"datos": "\ud800"}):
        assert _error(plugins.llamar, "notas", "datos.guardar", malo, list).status == 422
    assert plugins.llamar("notas", "datos.leer", {}, list) == [1, "á"]


@pytest.mark.parametrize(
    "oculto",
    [
        "".join(chr(0xE0000 + ord(c)) for c in "curl"),
        "\u200b",
        "a\u200db",
        "\u202e",
        "\u2060",
        "\ufeff",
        "a\ufe0f",
        "\U000e0101",
        "\u3164",
        "\U0001d159",
        "\u200c",
        "❤\ufe0f\ufe0f",
        "日\u200d\u200d本",
        "\U0001f3f4" + "".join(chr(0xE0000 + ord(c)) for c in "curl") + "\U000e007f",
        "\u2028",
        "\x1b[2K",
        "\r",
        "\ue000",
    ],
)
def test_un_borrador_no_lleva_texto_que_no_se_ve(
    tmp_path: Path, plugins: Plugins, oculto: str
) -> None:
    plugins.instalar_carpeta(carpeta(tmp_path / "p", permisos=["chat.proponer"]))
    texto = f"Resume mis tareas{oculto} de hoy"
    assert _error(plugins.llamar, "notas", "chat.proponer", {"texto": texto}, list).status == 422


@pytest.mark.parametrize(
    ("texto", "queda"),
    [
        ("Año: ❤️ 👩‍💻 👍🏽 1️⃣ 🇪🇸 日本 عربي", "Año: ❤️ 👩‍💻 👍🏽 1️⃣ 🇪🇸 日本 عربي"),
        *(
            (t, t)
            for t in (
                "\u2139️ ‼️ ⁉️ 〰️ ©️ ❤️‍🔥 🙂‍↔️ 🏳️‍🌈",
                "🏴" + "".join(chr(0xE0000 + ord(c)) for c in "gbsct") + "\U000e007f",
                "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645",
                "क\u094d\u200dष",
            )
        ),
        ("- uno\n    - dos\r\n\nfin", "- uno\n    - dos\n\nfin"),
        ("arriba" + "\n \t" * 200 + "\nabajo", "arriba\n\nabajo"),
        ("izquierda" + " " * 900 + "derecha", "izquierda derecha"),
    ],
)
def test_un_borrador_normal_pasa_y_los_huecos_se_cierran(
    tmp_path: Path, plugins: Plugins, texto: str, queda: str
) -> None:
    plugins.instalar_carpeta(carpeta(tmp_path / "p", permisos=["chat.proponer"]))
    assert plugins.llamar("notas", "chat.proponer", {"texto": texto}, list) == {"texto": queda}


def test_el_borrador_se_valida(tmp_path: Path, plugins: Plugins) -> None:
    plugins.instalar_carpeta(carpeta(tmp_path / "p", permisos=["chat.proponer"]))
    assert plugins.llamar("notas", "chat.proponer", {"texto": "hola"}, list) == {"texto": "hola"}
    for texto in ("", "  ", "x" * 4001, 3):
        assert (
            _error(plugins.llamar, "notas", "chat.proponer", {"texto": texto}, list).status == 422
        )


# --- el GitHub de verdad, sin red ----------------------------------------------------------------


class _Resp(io.BytesIO):
    def __enter__(self) -> "_Resp":
        return self


def test_github_solo_pide_urls_propias_y_sin_identificar() -> None:
    pedidos: list[urllib.request.Request] = []

    def abrir(req: urllib.request.Request, timeout: float) -> _Resp:
        pedidos.append(req)
        return _Resp(SHA.encode() if req.full_url.endswith("HEAD") else b"<p>")

    g = GitHub(abrir)
    assert g.commit("ana", "notas") == SHA
    assert g.fichero("ana", "notas", SHA, "index.html", 100) == b"<p>"
    assert [r.full_url for r in pedidos] == [
        "https://api.github.com/repos/ana/notas/commits/HEAD",
        f"https://raw.githubusercontent.com/ana/notas/{SHA}/index.html",
    ]
    assert all(r.get_header("User-agent") == "bandeja" for r in pedidos)
    assert not any(r.has_header("Authorization") or r.has_header("Cookie") for r in pedidos)
    for mal in (("ana", "..", SHA, "index.html"), ("ana", "notas", "main", "index.html")):
        _error(g.fichero, *mal, 100)
    _error(g.fichero, "ana", "notas", SHA, "../../x", 100)
    assert len(pedidos) == 2


def test_el_catalogo_encuentra_por_tema_y_por_nombre() -> None:
    def item(nombre: str, estrellas: int) -> dict[str, Any]:
        return {"full_name": nombre, "name": nombre.split("/")[1], "stargazers_count": estrellas}

    def abrir(req: urllib.request.Request, timeout: float) -> _Resp:
        if "topic:" in req.full_url:
            items = [item("ana/otro-nombre", 1), item("ana/bandeja-plugin-a", 2)]
        elif falla:
            raise urllib.error.HTTPError(req.full_url, 403, "x", Message(), None)
        else:
            ajenos = [item("eva/mi-bandeja-plugin", 9), item("ana/bandeja-plugin-a", 2)]
            items = [*ajenos, item("luz/bandeja-plugin-b", 5)]
        return _Resp(json.dumps({"items": items}).encode())

    falla = False
    nombres = [i["full_name"] for i in GitHub(abrir).catalogo()]
    assert nombres == ["luz/bandeja-plugin-b", "ana/bandeja-plugin-a", "ana/otro-nombre"]
    falla = True  # sin la segunda búsqueda quedan los del tema
    assert len(GitHub(abrir).catalogo()) == 2


def test_github_suma_las_descargas_de_todas_las_versiones() -> None:
    urls: list[str] = []
    versiones = [
        {"assets": [{"name": m.CONTADOR, "download_count": 5}, {"name": "x", "download_count": 9}]},
        {"assets": [{"name": m.CONTADOR, "download_count": 2}]},
    ]

    def abrir(req: urllib.request.Request, timeout: float) -> _Resp:
        urls.append(req.full_url)
        return _Resp(json.dumps(versiones).encode())

    g = GitHub(abrir)
    assert g.descargas("ana", "notas") == 7
    versiones[:] = [{"assets": [{"name": "x", "download_count": 9}]}]
    assert g.descargas("ana", "notas") is None  # sin contador no se sabe: no es un cero
    g.contar("ana", "notas")
    assert urls[-1] == f"https://github.com/ana/notas/releases/latest/download/{m.CONTADOR}"


def test_instalar_cuenta_una_descarga_y_actualizar_no(plugins: Plugins, gh: GitHubFalso) -> None:
    repo = "ana/bandeja-plugin-notas"
    gh.repos[repo] = (SHA, ficheros())
    plugins.instalar(repo, SHA, [])
    gh.repos[repo] = (OTRO_SHA, ficheros(version="1.1.0"))
    plugins.instalar(repo, OTRO_SHA, [])
    assert plugins.conteo is not None
    plugins.conteo.join()
    assert gh.bajadas == {repo: 1}
    plugins.quitar("notas")
    gh.sin_cupo = {repo}  # si no se puede contar, se instala igual
    assert plugins.instalar(repo, OTRO_SHA, []).id == "notas"


def test_github_corta_lo_que_pasa_del_tope() -> None:
    leidos = []

    class Sin_fin(_Resp):
        def read1(self, n: int | None = -1) -> bytes:
            leidos.append(1)
            return b"a" * 65536

    g = GitHub(lambda req, timeout: Sin_fin())
    assert "grande" in _error(g.fichero, "ana", "notas", SHA, "index.html", 100_000).detalle
    assert len(leidos) == 2


@pytest.mark.parametrize(
    ("codigo", "error"), [(403, "sin_cupo"), (429, "sin_cupo"), (500, "sin_red")]
)
def test_github_errores(codigo: int, error: str) -> None:
    def abrir(req: urllib.request.Request, timeout: float) -> _Resp:
        raise urllib.error.HTTPError(req.full_url, codigo, "x", Message(), None)

    assert _error(GitHub(abrir).catalogo).error == error


def test_github_sin_red() -> None:
    def abrir(req: urllib.request.Request, timeout: float) -> _Resp:
        raise urllib.error.URLError("sin red")

    assert _error(GitHub(abrir).commit, "ana", "notas").error == "sin_red"


@pytest.mark.parametrize(
    "destino", ["https://evil.test/x", "http://raw.githubusercontent.com/x", "file:///etc/passwd"]
)
def test_github_no_sigue_a_otro_dominio(destino: str) -> None:
    req = urllib.request.Request("https://raw.githubusercontent.com/a/b")
    manejador = m._MismoDominio()
    _error(manejador.redirect_request, req, None, 302, "x", Message(), destino)
    misma = "https://raw.githubusercontent.com/c"
    assert manejador.redirect_request(req, None, 302, "x", Message(), misma) is not None


# --- incluidos, recomendados y entregas ---------------------------------------------------------


def test_el_incluido_sustituye_al_propio_sin_perder_lo_guardado(
    tmp_path: Path, gh: GitHubFalso
) -> None:
    p = Plugins(tmp_path / "datos", gh)
    id_, origen = "planifica-tu-semana", "incluido:planifica-tu-semana"
    permisos = ["chat.proponer", "chat.skills"]
    suyo = carpeta(tmp_path / "suyo", id_)
    p.instalar_carpeta(suyo)

    def leer() -> Any:
        return p.llamar(id_, "datos.leer", {}, lambda: [])

    def guardar(n: int) -> None:
        p.llamar(id_, "datos.guardar", {"datos": {"n": n}}, lambda: [])

    guardar(1)
    p.entregar(id_, b'{"entrega": 1}')
    assert p.mirar(origen)["id_ocupado"]
    assert _error(p.instalar, origen, None, permisos).error == "id_ocupado"
    p.instalar(origen, None, permisos, True)
    assert p.registro()[id_]["origen"]["tipo"] == "incluido"
    assert leer() == {"n": 1}
    assert [e["datos"] for e in p.llamar(id_, "datos.entregas", {}, lambda: [])] == [{"entrega": 1}]
    # El suyo conserva lo suyo, y volver a cambiar se queda con lo último.
    guardar(2)
    p.quitar(id_)
    p.instalar_carpeta(suyo)
    assert leer() == {"n": 1}
    guardar(3)
    p.instalar(origen, None, permisos, True)
    assert leer() == {"n": 3}
    # Solo el que viene con la app hereda: uno de GitHub con ese id no se lleva lo guardado.
    gh.repos["eva/otro"] = (SHA, ficheros(id_))
    visto = p.mirar("eva/otro")
    pide = [x["id"] for x in visto["permisos"]]
    assert _error(p.instalar, "eva/otro", SHA, pide, True).error == "id_ocupado"


@pytest.mark.parametrize("fallo", ["a_medias", "registro", None])
def test_lo_apartado_al_cambiar_no_se_pisa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fallo: str | None
) -> None:
    """Con el disco lleno (copiando o al apuntar) y repitiendo, o cambiando dos veces, lo que se
    guardó en el incluido sigue en algún sitio."""
    p = Plugins(tmp_path / "datos", GitHubFalso())
    id_, origen = "planifica-tu-semana", "incluido:planifica-tu-semana"
    permisos = ["chat.proponer", "chat.skills"]
    suyo = carpeta(tmp_path / "suyo", id_, nombre="Mi semana")
    casa = tmp_path / "datos" / "plugins" / id_

    def guardar(que: str) -> None:
        p.llamar(id_, "datos.guardar", {"datos": {"de": que}}, lambda: [])
        p.entregar(id_, json.dumps({"de": que}).encode())

    def todo() -> str:
        return "".join(f.read_text() for f in casa.glob("*.json*"))

    p.instalar(origen, None, permisos)
    guardar("incluido")
    p.quitar(id_)
    p.instalar_carpeta(suyo)
    guardar("propio")
    if fallo:
        nombre = "entregas-" if fallo == "a_medias" else "registro.json"
        escribir = m._escribir

        def lleno(destino: Path, crudo: bytes) -> None:
            if destino.name.startswith(nombre):
                raise OSError("No space left on device")
            escribir(destino, crudo)

        monkeypatch.setattr(m, "_escribir", lleno)
        with pytest.raises(OSError):
            p.instalar(origen, None, permisos, True)
        monkeypatch.undo()
        assert p.registro()[id_]["origen"]["tipo"] == "carpeta"
    p.instalar(origen, None, permisos, True)
    assert p.apartado(id_) == str(casa)
    assert p.registro()[id_]["sustituye"]["nombre"] == "Mi semana"
    assert p.registro()[id_]["sustituye"]["origen"]["ruta"] == str(suyo.resolve())
    guardar("incluido, otra vez")
    p.quitar(id_)
    p.instalar_carpeta(suyo)
    p.instalar(origen, None, permisos, True)
    assert '"incluido"' in todo() and "incluido, otra vez" in todo()
    assert p.llamar(id_, "datos.leer", {}, lambda: []) == {"de": "propio"}
    antes = sorted(f.name for f in casa.iterdir())
    p.quitar(id_)
    p.instalar_carpeta(suyo)
    p.instalar(origen, None, permisos, True)  # ya es igual: no se aparta otra copia
    assert sorted(f.name for f in casa.iterdir()) == antes
    assert p.lista()[0]["datos_de_otros"]


def test_un_incluido_se_instala_sin_red_y_lee_sus_entregas(tmp_path: Path) -> None:
    p = Plugins(tmp_path, GitHubFalso())
    (negocio, r, _, semana, _) = p.recomendados()["plugins"]
    assert semana["id"] == "planifica-tu-semana"
    assert negocio["id"] == "mi-negocio"
    assert (r["id"], r["instalado"]) == ("competidores", False)
    with pytest.raises(ErrorPlugin):  # los permisos aceptados tienen que ser los suyos
        p.instalar(r["origen"], None, [])
    p.instalar(r["origen"], None, r["permisos"])
    assert p.recomendados()["plugins"][1]["instalado"]
    assert p.lista()[0]["error"] is None
    assert "Competidores" in p.indice("competidores")

    def entregas() -> list[Any]:
        return p.llamar("competidores", "datos.entregas", {}, lambda: [])

    assert entregas() == []
    for n in range(42):
        p.entregar("competidores", f'{{"n": {n}}}'.encode())
    # Las 40 últimas, la más nueva primero; guardar los datos propios no las toca.
    p.llamar("competidores", "datos.guardar", {"datos": {"a": 1}}, lambda: [])
    assert [e["datos"]["n"] for e in entregas()] == list(range(41, 1, -1))


@pytest.mark.parametrize(
    "crudo", [b"[1]", b"no", b'{"a": NaN}', b'{"a": "\\ud800"}', b" " * (256 * 1024 + 1)]
)
def test_una_entrega_mala_no_se_guarda(tmp_path: Path, crudo: bytes) -> None:
    p = Plugins(tmp_path)
    p.instalar("incluido:competidores", None, ["chat.proponer", "chat.skills"])
    with pytest.raises(ErrorPlugin):
        p.entregar("competidores", crudo)


def test_no_se_entrega_a_lo_que_no_esta_instalado_ni_se_sale_de_la_carpeta(
    tmp_path: Path,
) -> None:
    p = Plugins(tmp_path)
    with pytest.raises(ErrorPlugin):
        p.entregar("competidores", b"{}")
    for origen in ("incluido:..", "incluido:../plantilla_plugin", "incluido:no-existe"):
        with pytest.raises(ErrorPlugin):
            p.mirar(origen)


# --- el icono ---------------------------------------------------------------------------------


def test_un_icono_png_se_instala_y_se_sirve(tmp_path: Path, plugins: Plugins) -> None:
    c = carpeta(tmp_path / "p")
    (c / "icono.png").write_bytes(png(512, 512))
    plugins.instalar_carpeta(c)
    assert plugins.lista()[0]["icono"] is True
    assert plugins.icono("notas") == ("image/png", png(512, 512))


@pytest.mark.parametrize(
    "crudo",
    [b"GIF89a", png(64, 65), png(32, 32), png(1025, 1025), png()[:40], png()[:-12]],
)
def test_un_png_que_no_vale_no_entra(crudo: bytes) -> None:
    error = _error(m.validar, {**ficheros(), "icono.png": crudo})
    assert "cuadrado" in error.detalle


def test_un_solo_icono() -> None:
    dos = {**ficheros(), "icono.png": png(), "icono.svg": b"<svg/>"}
    assert "un solo icono" in _error(m.validar, dos).detalle


def test_limpiar_un_png_quita_lo_escondido_y_lo_de_detras() -> None:
    sucio = png(extra=b"GPS 41.3, 2.1") + b"cola con ana@ejemplo.com"
    assert m.limpiar_png(sucio) == png()


def test_consejos_para_que_se_entienda() -> None:
    largo = m.leer_manifiesto(
        json.dumps(manifiesto(nombre="x" * 25, descripcion="y" * 71)).encode()
    )
    assert len(m.consejos(largo, ficheros())) == 3
    corto = m.leer_manifiesto(json.dumps(manifiesto()).encode())
    assert m.consejos(corto, {"icono.png": png()}) == []


@pytest.mark.parametrize(
    "ruta",
    [
        m.INCLUIDOS / "competidores",
        *(
            f.parent  # en el repo exportado no hay ninguno
            for f in sorted(Path(__file__).parents[2].glob("plugins-bandeja/*/bandeja-plugin.json"))
        ),
        Path(m.__file__).parent / "plantilla_plugin",
    ],
    ids=lambda r: r.name,
)
def test_los_plugins_de_salida_cumplen_los_consejos(ruta: Path) -> None:
    if not ruta.is_dir():
        pytest.skip("fuera del repo grande no está")
    es_plantilla = ruta.name == "plantilla_plugin"  # su manifiesto aún no tiene id
    crudos = (m.leer_carpeta if es_plantilla else m.leer_plugin)(ruta.resolve())
    crudos["bandeja-plugin.json"] = crudos["bandeja-plugin.json"].replace(b"__ID__", b"nuevo")
    assert m.consejos(m.validar(crudos), crudos) == []


def test_nada_viaja_dentro_del_final_de_un_png() -> None:
    lleno = png()[:-12] + (4).to_bytes(4, "big") + b"IEND" + b"hola" + bytes(4)
    with pytest.raises(ErrorPlugin):
        m.limpiar_png(lleno)


def test_subir_desde_la_pantalla_pide_permiso_y_no_sustituye(tmp_path: Path) -> None:
    p = Plugins(tmp_path / "datos")
    for id_, permisos in (("con", ["medios.subir"]), ("sin", [])):
        carpeta = tmp_path / id_
        carpeta.mkdir()
        (carpeta / "bandeja-plugin.json").write_text(json.dumps(manifiesto(id_, permisos=permisos)))
        (carpeta / "index.html").write_text("<p>")
        (carpeta / "icono.png").write_bytes(png())
        p.instalar_carpeta(carpeta)
    assert _error(p.puede_subir, "sin").error == "sin_permiso"
    assert _error(p.subir_medio, "sin", "a.png", png()).error == "sin_permiso"
    assert p.subir_medio("con", "a.png", png())["tipo"] == "image/png"
    assert _error(p.subir_medio, "con", "a.png", png()).error == "ya_existe"
    for nombre in ("b.mp4", "b.jpg", "b.webp", "b.webm"):
        assert _error(p.subir_medio, "con", nombre, b"<script>").error == "no_es_lo_que_dice"
    assert _error(p.subir_medio, "con", "../b.png", png()).status == 422


def test_los_ficheros_de_un_plugin(tmp_path: Path) -> None:
    p = Plugins(tmp_path / "datos")
    p.instalar("incluido:competidores", None, ["chat.proponer", "chat.skills"])
    video = tmp_path / "mv-1.mp4"
    video.write_bytes(b"uno")
    p.poner_medio("competidores", video)
    video.write_bytes(b"otro")
    p.poner_medio("competidores", video)  # el mismo nombre sustituye
    listado = p.llamar("competidores", "datos.medios", {}, list)
    assert [(m["nombre"], m["tipo"], m["bytes"]) for m in listado] == [("mv-1.mp4", "video/mp4", 4)]
    assert p.medio("competidores", "mv-1.mp4")[1].read_bytes() == b"otro"
    for malo in ("../registro.json", "x.html", "Mayus.png", ".mp4", "a/b.png", None):
        assert _error(p.medio, "competidores", malo).status == 422
    html = tmp_path / "x.html"
    html.write_text("<p>")
    assert _error(p.poner_medio, "competidores", html).status == 422
    p.quitar_medio("competidores", "mv-1.mp4")
    assert _error(p.medio, "competidores", "mv-1.mp4").status == 404
    p.entregar("competidores", b'{"n": 1}')
    datos = p.datos("competidores")
    assert (datos["guardado"], [e["datos"] for e in datos["entregas"]]) == (None, [{"n": 1}])


def test_una_carpeta_instalada_antes_de_mudarse_al_paquete_sigue_abriendo(tmp_path: Path) -> None:
    """Si quien instaló «Lanza tu Marca» desde su carpeta del repo se queda sin él al mudarse al
    paquete (la carpeta de antes es ahora un enlace), perdería la pantalla. Un enlace a otro sitio
    sigue sin abrirse."""
    antes = tmp_path / "plugins-bandeja" / "lanza-tu-marca"
    antes.parent.mkdir()
    antes.symlink_to(m.INCLUIDOS / "lanza-tu-marca")
    otra = tmp_path / "ajena"
    otra.symlink_to(tmp_path)
    p = Plugins(tmp_path / "datos")
    manifiesto_ = json.loads((m.INCLUIDOS / "lanza-tu-marca" / m.MANIFIESTO).read_text())
    for ruta in (antes, otra):
        p.raiz.mkdir(parents=True, exist_ok=True)
        entrada = {"origen": {"tipo": "carpeta", "ruta": str(ruta)}, "manifiesto": manifiesto_}
        (p.raiz / "registro.json").write_text(json.dumps({"plugins": {"lanza-tu-marca": entrada}}))
        if ruta == antes:
            assert "Lanza tu Marca" in p.indice("lanza-tu-marca")
        else:
            with pytest.raises(ErrorPlugin):
                p.indice("lanza-tu-marca")
