"""Publicar y la terminal: con un `gh` falso siempre; aquí no se crea ningún repo de verdad."""

import io
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any

import pytest
from plugins_falsos import SHA, GhFalso, GitHubFalso, carpeta, ficheros, png

from bandeja import cli, plugins_cli, plugins_publicar
from bandeja.plugins import CONTADOR, ErrorPlugin, Plugins, leer_carpeta, validar

CORREO = "alguien" + "@" + "correo.test"
RUTA = "/home/" + "ana/notas"


@pytest.fixture
def gh() -> GhFalso:
    return GhFalso()


def _publica(c: Path, gh: GhFalso, privado: bool = False) -> str:
    p = plugins_publicar.preparar(c, privado, gh)
    return plugins_publicar.publicar(p, p.huella, gh)


@pytest.mark.parametrize(
    "texto",
    [
        "ghp_" + "a" * 36,
        "sk-ant-api03-" + "b1" * 20,
        "AKIA" + "A" * 16,
        "gsk_" + "a1" * 20,
        "sk_live_" + "a1" * 12,
        "sk_" + "a1" * 24,
        "hf_" + "a1" * 17,
        "npm_" + "a1" * 18,
        "glpat-" + "a1_b-" * 5,
        "Authorization: Basic " + "a1" * 12,
        "GOCSPX-" + "a1" * 14,
        "Authorization: Bearer " + "a1" * 20,
        "-----BEGIN RSA " + "PRIVATE KEY-----",
        'const apiKey = "' + "a1b2" * 6 + '";',
        CORREO,
        RUTA,
        "file:///Users/" + "ana/x",
        "C:\\Users\\" + "ana",
    ],
)
def test_con_algo_personal_no_se_publica(tmp_path: Path, gh: GhFalso, texto: str) -> None:
    c = carpeta(tmp_path / "p")
    (c / "index.html").write_text(f"<p>\n{texto}\n</p>", encoding="utf-8")
    with pytest.raises(ErrorPlugin) as e:
        _publica(c, gh)
    assert e.value.status == 422 and "línea 2" in e.value.detalle
    assert texto not in e.value.detalle and not gh.repos


@pytest.mark.parametrize(
    "texto",
    [
        "@media (max-width:1px){}",
        "icono" + "@" + "2x.png",
        "https://sitio.test/home/inicio",
        "sk-loading-spinner-animation-large",
        "const token = obtenerElToken();",
        "bearer of good news",
        "class='basic grid-template-columns-12'",
        "npm_config_registry",
    ],
)
def test_lo_normal_no_salta(texto: str) -> None:
    assert plugins_publicar.revisar({"index.html": texto.encode(), "LICENSE": b"MIT"}) == []


def test_un_fichero_en_otra_codificacion_no_se_publica() -> None:
    for crudo in ("clave".encode("utf-16"), "clave".encode("utf-16-le"), b"\xff"):
        (problema,) = plugins_publicar.revisar({"README.md": crudo, "LICENSE": b"MIT"})
        assert "UTF-8" in problema


def test_sin_licencia_no_se_publica(tmp_path: Path, gh: GhFalso) -> None:
    c = carpeta(tmp_path / "p")
    (c / "LICENSE").unlink()
    with pytest.raises(ErrorPlugin, match="LICENSE"):
        _publica(c, gh)


def test_solo_suben_los_admitidos_y_con_el_correo_de_noreply(tmp_path: Path, gh: GhFalso) -> None:
    c = carpeta(tmp_path / "p")
    (c / "GUIA.md").write_text("guía", encoding="utf-8")
    (c / ".env").write_text("SECRETO=1", encoding="utf-8")
    (c / "notas.txt").write_text(CORREO, encoding="utf-8")
    assert _publica(c, gh) == "https://github.com/ana/bandeja-plugin-notas"
    assert sorted(gh.ficheros("bandeja-plugin-notas")) == [
        "LICENSE",
        "bandeja-plugin.json",
        "index.html",
    ]
    # Repo vacío: la licencia sola (no instalable) y todo lo demás en un commit.
    assert len(gh.historia("bandeja-plugin-notas")) == 2
    assert [(metodo, que) for metodo, que, _ in gh.cuerpos] == [
        ("PUT", "contents/LICENSE"),
        ("POST", "git/blobs"),
        ("POST", "git/blobs"),
        ("POST", "git/trees"),
        ("POST", "git/commits"),
        ("PATCH", "git/refs/heads/main"),
    ]
    autor = "42+ana" + "@" + "users.noreply.github.com"
    firmados = [c_ for _, que, c_ in gh.cuerpos if que in ("contents/LICENSE", "git/commits")]
    assert [c_["author"]["email"] for c_ in firmados] == [autor, autor]
    assert [c_["committer"]["email"] for c_ in firmados] == [autor, autor]
    create = next(a for a in gh.llamadas if a[:2] == ["repo", "create"])
    assert create[2:4] == ["ana/bandeja-plugin-notas", "--public"]
    assert not any("auth" in a for a in gh.llamadas)


def test_privado_no_lleva_el_tema(tmp_path: Path, gh: GhFalso) -> None:
    _publica(carpeta(tmp_path / "p"), gh, privado=True)
    repo = gh.repos["bandeja-plugin-notas"]
    assert repo["privado"] is True and repo["temas"] == []


def test_cada_version_publica_lleva_su_contador_y_una_privada_no(
    tmp_path: Path, gh: GhFalso
) -> None:
    c = carpeta(tmp_path / "p")
    _publica(c, gh)
    _publica(c, gh)  # otra vez la misma: no repite la versión
    versiones = gh.repos["bandeja-plugin-notas"]["versiones"]
    assert list(versiones) == ["v1.0.0"] and versiones["v1.0.0"][0] == CONTADOR
    carpeta(c, version="1.1.0")
    _publica(c, gh)
    assert list(versiones) == ["v1.0.0", "v1.1.0"]
    versiones["v1.1.0"] = ("", b"")  # hecha a mano, sin contador: se le añade
    _publica(c, gh)
    assert versiones["v1.1.0"][0] == CONTADOR
    _publica(carpeta(tmp_path / "q", "otro"), gh, privado=True)
    assert gh.repos["bandeja-plugin-otro"]["versiones"] == {}


def test_sin_permiso_para_crear_el_repo_da_el_enlace_relleno_y_luego_termina(
    tmp_path: Path, gh: GhFalso
) -> None:
    c = carpeta(tmp_path / "p")
    gh.sin_permiso = True
    p = plugins_publicar.preparar(c, False, gh)
    with pytest.raises(ErrorPlugin) as e:
        plugins_publicar.publicar(p, p.huella, gh)
    assert e.value.error == "crear_repo"
    url = urllib.parse.urlsplit(e.value.extra["url"])
    assert (url.netloc, url.path) == ("github.com", "/new")
    assert dict(urllib.parse.parse_qsl(url.query)) == {
        "owner": "ana",
        "name": "bandeja-plugin-notas",
        "description": "Apunta cosas.",
        "visibility": "public",
    }
    gh.repo("bandeja-plugin-notas")  # la persona lo crea en GitHub, vacío
    # Lo que ya confirmó sigue valiendo, y sin permiso para el tema también se publica.
    assert plugins_publicar.publicar(
        plugins_publicar.preparar(c, False, gh), p.huella, gh
    ).endswith("/ana/bandeja-plugin-notas")
    assert gh.repos["bandeja-plugin-notas"]["versiones"]


def _version_1(tmp_path: Path, gh: GhFalso) -> Path:
    """Publica la 1.0.0 (con icono) y deja la carpeta lista para la 1.1.0, ya sin él."""
    c = carpeta(tmp_path / "p")
    (c / "icono.svg").write_text("<svg/>", encoding="utf-8")
    _publica(c, gh)
    gh.cuerpos.clear()
    carpeta(c, version="1.1.0")
    (c / "index.html").write_text("<p>v2</p>", encoding="utf-8")
    (c / "icono.svg").unlink()
    return c


def test_una_version_nueva_es_un_solo_commit_con_los_borrados(tmp_path: Path, gh: GhFalso) -> None:
    c = _version_1(tmp_path, gh)
    antes = len(gh.historia("bandeja-plugin-notas"))
    _publica(c, gh)
    assert len(gh.historia("bandeja-plugin-notas")) == antes + 1
    assert gh.ficheros("bandeja-plugin-notas") == leer_carpeta(c)
    (arbol,) = [c_ for _, que, c_ in gh.cuerpos if que == "git/trees"]
    assert {e["path"]: e["sha"] is None for e in arbol["tree"]} == {
        "index.html": False,
        "bandeja-plugin.json": False,
        "icono.svg": True,
    }
    assert sum(a[:2] == ["repo", "create"] for a in gh.llamadas) == 1


def test_sin_cambios_no_hay_commit(tmp_path: Path, gh: GhFalso) -> None:
    c = carpeta(tmp_path / "p")
    _publica(c, gh)
    gh.cuerpos.clear()
    _publica(c, gh)
    assert gh.cuerpos == [] and len(gh.historia("bandeja-plugin-notas")) == 2


@pytest.mark.parametrize("donde", ["git/blobs", "git/trees", "git/commits", "git/refs"])
def test_un_fallo_a_mitad_no_toca_la_rama(tmp_path: Path, gh: GhFalso, donde: str) -> None:
    c = _version_1(tmp_path, gh)
    antes = gh.ficheros("bandeja-plugin-notas")
    gh.repos["bandeja-plugin-notas"]["temas"].clear()
    gh.falla = donde
    with pytest.raises(ErrorPlugin) as e:
        _publica(c, gh)
    assert e.value.error == "gh"
    assert gh.ficheros("bandeja-plugin-notas") == antes
    assert gh.repos["bandeja-plugin-notas"]["temas"] == []


def test_una_primera_subida_a_medias_no_es_instalable_y_se_repite(
    tmp_path: Path, gh: GhFalso
) -> None:
    c = carpeta(tmp_path / "p")
    gh.falla = "git/commits"
    with pytest.raises(ErrorPlugin):
        _publica(c, gh)
    assert list(gh.ficheros("bandeja-plugin-notas")) == ["LICENSE"]
    assert gh.repos["bandeja-plugin-notas"]["temas"] == []
    gh.falla = None
    (c / "LICENSE").write_text("MIT License, otra", encoding="utf-8")
    _publica(c, gh)
    assert gh.ficheros("bandeja-plugin-notas") == leer_carpeta(c)
    assert gh.repos["bandeja-plugin-notas"]["temas"] == ["bandeja-plugin"]


def test_si_la_rama_avanza_se_para_y_lo_dice(tmp_path: Path, gh: GhFalso) -> None:
    c = _version_1(tmp_path, gh)
    gh.repos["bandeja-plugin-notas"]["temas"].clear()
    gh.avanza = True
    with pytest.raises(ErrorPlugin, match="ha cambiado mientras se publicaba") as e:
        _publica(c, gh)
    assert (e.value.status, e.value.error) == (409, "cambio_remoto")
    assert "otro" in gh.ficheros("bandeja-plugin-notas")  # lo suyo sigue ahí
    assert gh.repos["bandeja-plugin-notas"]["temas"] == []


@pytest.mark.parametrize("privado", [True, False])
def test_no_cambia_la_visibilidad(tmp_path: Path, gh: GhFalso, privado: bool) -> None:
    gh.repo("bandeja-plugin-notas", privado=not privado)
    with pytest.raises(ErrorPlugin, match="no cambio su visibilidad"):
        _publica(carpeta(tmp_path / "p"), gh, privado)
    assert not gh.cuerpos


@pytest.mark.parametrize(
    "ajeno",
    [{"README.md": b"otra cosa"}, {"bandeja-plugin.json": ficheros("otro")["bandeja-plugin.json"]}],
)
def test_no_escribe_en_un_repo_que_es_de_otra_cosa(
    tmp_path: Path, gh: GhFalso, ajeno: dict[str, bytes]
) -> None:
    gh.repo("bandeja-plugin-notas", **ajeno)
    with pytest.raises(ErrorPlugin) as e:
        _publica(carpeta(tmp_path / "p"), gh)
    assert e.value.error == "repo_ajeno" and not gh.cuerpos


def test_sin_gh_dice_que_hacer(tmp_path: Path, gh: GhFalso) -> None:
    gh.sin_gh = True
    with pytest.raises(ErrorPlugin) as e:
        _publica(carpeta(tmp_path / "p"), gh)
    assert e.value.error == "sin_gh" and "cli.github.com" in e.value.detalle


def test_gh_va_con_lista_de_argumentos_y_sin_preguntar(monkeypatch: pytest.MonkeyPatch) -> None:
    visto: dict[str, Any] = {}

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        visto.update(kw, argv=argv)
        return subprocess.CompletedProcess(argv, 0, b"{}", b"")

    monkeypatch.setattr(subprocess, "run", run)
    plugins_publicar.ejecutar_gh(["api", "user"])
    assert visto["argv"] == ["gh", "api", "user"] and not visto.get("shell")
    assert visto["env"]["GH_PROMPT_DISABLED"] == "1"


# --- la terminal ---------------------------------------------------------------------------------


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


def _cli(tmp_path: Path, gh: GhFalso, *args: str, **kw: Any) -> int:
    ns = cli._parser().parse_args(["plugin", *args])
    return plugins_cli.main(ns, tmp_path / "datos", gh=gh, **kw)


def _terminal(monkeypatch: pytest.MonkeyPatch, escrito: str) -> None:
    monkeypatch.setattr("sys.stdin", _Tty(escrito))
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)


def test_publicar_sin_terminal_se_niega(
    tmp_path: Path, gh: GhFalso, capsys: pytest.CaptureFixture[str]
) -> None:
    c = carpeta(tmp_path / "p")
    assert _cli(tmp_path, gh, "publicar", str(c)) == 2
    assert "persona" in capsys.readouterr().err
    assert gh.llamadas == []


@pytest.mark.parametrize(
    ("escrito", "codigo"), [("si\n", 1), ("", 1), ("bandeja-plugin-notas\n", 0)]
)
def test_publicar_pide_el_nombre_del_repo(
    tmp_path: Path,
    gh: GhFalso,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    escrito: str,
    codigo: int,
) -> None:
    c = carpeta(tmp_path / "p")
    _terminal(monkeypatch, escrito)
    assert _cli(tmp_path, gh, "publicar", str(c)) == codigo
    assert bool(gh.repos) == (codigo == 0)
    out = capsys.readouterr().out
    assert "PÚBLICO" in out and "index.html" in out and "ana" in out


def test_nuevo_crea_un_plugin_valido_publicable_e_instalado(tmp_path: Path, gh: GhFalso) -> None:
    destino = tmp_path / "mi-nota"
    assert _cli(tmp_path, gh, "nuevo", "mi-nota", "--carpeta", str(destino)) == 0
    m = validar(leer_carpeta(destino))
    assert (m.id, m.licencia, m.permisos) == ("mi-nota", "MIT", ())
    assert plugins_publicar.revisar(leer_carpeta(destino)) == []
    assert (destino / "GUIA.md").is_file() and "__" not in (destino / "index.html").read_text()
    (p,) = Plugins(tmp_path / "datos").lista()
    assert p["origen"] == {"tipo": "carpeta", "ruta": str(destino.resolve())}
    assert _cli(tmp_path, gh, "nuevo", "mi-nota", "--carpeta", str(destino)) == 1  # no pisa
    assert _cli(tmp_path, gh, "nuevo", "../x") == 1
    assert _cli(tmp_path, gh, "nuevo", "mi-nota", "--carpeta", str(tmp_path / "otra")) == 1
    assert not (tmp_path / "otra").exists()
    assert _cli(tmp_path, gh, "comprobar", str(destino)) == 0
    assert _cli(tmp_path, gh, "comprobar", "mi-nota") == 0  # por su id, desde cualquier sitio
    assert _cli(tmp_path, gh, "quitar", "mi-nota") == 0
    assert _cli(tmp_path, gh, "instalar", str(destino)) == 0
    assert _cli(tmp_path, gh, "lista") == 0


def test_instalar_desde_github_por_la_terminal(
    tmp_path: Path, gh: GhFalso, capsys: pytest.CaptureFixture[str]
) -> None:
    g = GitHubFalso()
    g.repos["ana/notas"] = (SHA, ficheros(permisos=["tareas.leer"]))
    plugins = Plugins(tmp_path / "datos", g)
    assert _cli(tmp_path, gh, "instalar", "ana/notas", plugins=plugins) == 0
    assert "Leer tus tareas" in capsys.readouterr().out
    assert [p["id"] for p in plugins.lista()] == ["notas"]


def test_el_comando_entra_por_bandeja(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = tmp_path / "config.toml"
    config.write_text(f'data_dir = "{tmp_path / "datos"}"\n', encoding="utf-8")
    assert cli.main(["--config", str(config), "plugin", "lista"]) == 0


def test_al_volver_de_github_solo_sigue_si_el_repo_ya_esta(tmp_path: Path, gh: GhFalso) -> None:
    p = plugins_publicar.preparar(carpeta(tmp_path / "p"), False, gh)
    with pytest.raises(ErrorPlugin) as e:
        plugins_publicar.publicar(p, p.huella, gh, crear=False)
    assert e.value.error == "crear_repo"
    assert gh.repos == {} and not [a for a in gh.llamadas if a[:2] == ["repo", "create"]]


def test_un_403_por_limite_no_manda_a_crear_el_repo_a_mano(tmp_path: Path, gh: GhFalso) -> None:
    gh.error_crear = b"HTTP 403: You have exceeded a secondary rate limit"
    p = plugins_publicar.preparar(carpeta(tmp_path / "p"), False, gh)
    with pytest.raises(ErrorPlugin) as e:
        plugins_publicar.publicar(p, p.huella, gh)
    assert e.value.error == "gh"


def test_el_icono_png_se_publica_sin_metadatos(tmp_path: Path, gh: GhFalso) -> None:
    c = carpeta(tmp_path / "p")
    (c / "icono.png").write_bytes(png(extra=b"hecho en /home/ana por ana@ejemplo.com"))
    p = plugins_publicar.preparar(c, False, gh)
    assert p.problemas == [] and p.ficheros["icono.png"] == png()


def test_nuevo_sin_carpeta_va_al_sitio_fijo_y_no_al_cwd(
    tmp_path: Path, gh: GhFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.chdir(tmp_path)  # el chat está en un proyecto
    assert _cli(tmp_path, gh, "nuevo", "mi-nota") == 0
    (p,) = Plugins(tmp_path / "datos").lista()
    assert p["origen"]["ruta"] == str((tmp_path / "casa/scrollbuilder-plugins/mi-nota").resolve())
    assert not (tmp_path / "mi-nota").exists()
