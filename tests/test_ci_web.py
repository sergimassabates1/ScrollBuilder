"""Ajustes, «Comprobaciones (CI)»: lo de GitHub de cada proyecto, por la API de la web."""

import subprocess
import sys
from pathlib import Path

import gh_falso
import pytest
from starlette.testclient import TestClient

from bandeja import ci
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Extension, Registro
from bandeja.store import Store

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="el gh de mentira es un script")

WEB = Path(__file__).parents[1] / "src/bandeja/web"


def _repo(carpeta: Path, origen: str | None) -> None:
    carpeta.mkdir()
    subprocess.run(["git", "-C", str(carpeta), "init", "-q"], check=True)
    if origen:
        subprocess.run(["git", "-C", str(carpeta), "remote", "add", "origin", origen], check=True)


def _cliente(tmp_path: Path, *extensiones: Extension) -> TestClient:
    _repo(tmp_path / "web", "git@github.com:ejemplo/demo.git")
    _repo(tmp_path / "local", None)
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "data_dir": str(tmp_path / "datos"),
            "auth_path": str(tmp_path / "auth.json"),
            "proyectos": {
                "web": {"repo": str(tmp_path / "web"), "name": "Mi web"},
                "local": {"repo": str(tmp_path / "local"), "name": "Sin GitHub"},
            },
        }
    )
    crear_usuario(tmp_path / "auth.json", "ana", "una-contraseña-larga")
    app = crear_app(
        Store(tmp_path / "t.db"),
        None,
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=WEB,
        usuario="ana",
        registro=Registro(extensiones),
    )
    c = TestClient(app, base_url="https://testserver")
    r = c.post(
        "/login",
        json={"usuario": "ana", "password": "una-contraseña-larga"},
        headers={"Origin": "https://testserver"},
    )
    assert r.status_code == 200, r.text
    return c


def test_solo_pide_a_github_cuando_se_mira_y_lo_guarda_un_rato(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = gh_falso.poner(tmp_path, monkeypatch)
    c = _cliente(tmp_path)
    assert gh.llamadas == []
    d = c.get("/api/ci?proyecto=web").json()
    assert [p["id"] for p in d["proyectos"]] == ["local", "web"]
    assert d["repo"] == "ejemplo/demo" and "falta" not in d and "error" not in d
    # ni los flujos apagados ni los que GitHub inventa
    assert [f["nombre"] for f in d["flujos"]] == ["CI"]
    assert [j["ultimo"]["resultado"] for j in d["flujos"][0]["jobs"]] == ["success", "failure"]
    assert d["runners"][0] == {"nombre": "equipo-1", "online": True, "ocupado": True}
    assert d["avisos"] == [] and "jobs_sin_leer" not in d["flujos"][0]
    assert (d["ahora"]["jobs_corriendo"], d["ahora"]["jobs_en_cola"]) == (1, 1)
    n = len(gh.llamadas)
    assert c.get("/api/ci?proyecto=web").json()["flujos"] == d["flujos"]
    assert len(gh.llamadas) == n
    c.get("/api/ci?proyecto=web&refrescar=1")
    assert len(gh.llamadas) == 2 * n
    # solo lecturas: `gh api` sin método ni campos
    assert all(x.startswith("api repos/ejemplo/demo/") for x in gh.llamadas)
    assert not any(f" {op}" in x for x in gh.llamadas for op in ("-X", "-f", "-F", "--method"))


@pytest.mark.parametrize(
    ("codigo", "texto", "frase"),
    [
        (4, "To get started with GitHub CLI, please run: gh auth login", "iniciar sesión"),
        (1, "gh: Bad credentials (HTTP 401) token ghp_secreto", "iniciar sesión"),
        (1, "gh: Not Found (HTTP 404)", "no puede ver las ejecuciones de ejemplo/demo"),
        (1, "gh: API rate limit exceeded (HTTP 403)", "cortado las peticiones"),
        (1, "error connecting to api.github.com ghp_secreto", "no contesta"),
    ],
)
def test_si_no_se_puede_leer_dice_que_falta_sin_repetir_lo_de_gh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, codigo: int, texto: str, frase: str
) -> None:
    gh = gh_falso.poner(tmp_path, monkeypatch)
    gh.fallar(codigo, texto)
    r = _cliente(tmp_path).get("/api/ci?proyecto=web")
    assert r.status_code == 200 and frase in r.json()["falta"]
    assert "ghp_secreto" not in r.text
    assert len(gh.llamadas) == 1  # sin la lista de flujos no se pide nada más


def test_sin_repo_de_github_o_sin_gh_tambien_lo_dice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sin_gh(args: list[str]) -> str:
        raise ci.ErrorGh("sin_gh", "no se pudo ejecutar gh")

    monkeypatch.setattr(ci, "gh", sin_gh)
    c = _cliente(tmp_path)
    assert "no tiene un repositorio de GitHub" in c.get("/api/ci?proyecto=local").json()["falta"]
    assert "Falta GitHub CLI" in c.get("/api/ci?proyecto=web").json()["falta"]


def test_sin_ser_admin_no_salen_los_runners_y_no_es_un_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = gh_falso.poner(tmp_path, monkeypatch)
    (gh.carpeta / "sin_admin").touch()
    d = _cliente(tmp_path).get("/api/ci?proyecto=web").json()
    assert d["runners"] == [] and "error" not in d and d["flujos"]


def test_con_mucho_que_leer_hay_tope_de_llamadas_y_se_dice_lo_que_falta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = gh_falso.poner(tmp_path, monkeypatch)
    (gh.carpeta / "mucho").touch()
    d = _cliente(tmp_path).get("/api/ci?proyecto=web").json()
    assert len(gh.llamadas) == 29
    assert d["avisos"] == [
        "Solo se leen 8 de 20 flujos.",
        "Solo se leen los trabajos de 6 de 15 ejecuciones activas.",
    ]
    # la ejecución falló aunque los trabajos leídos sean otra cosa, y se dice cuántos faltan
    assert d["flujos"][0]["ultimo_run"]["resultado"] == "failure"
    assert d["flujos"][0]["jobs_sin_leer"] == 143 and d["ahora"]["parcial"]


def test_sin_elegir_abre_el_primero_con_repositorio_de_github(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh_falso.poner(tmp_path, monkeypatch)
    c = _cliente(tmp_path)
    assert c.get("/api/ci").json()["proyecto"] == "web"  # «local» va antes y no tiene remoto
    assert c.get("/api/ci?proyecto=local").json()["proyecto"] == "local"


def test_una_extension_que_sirve_la_suya_quita_la_de_serie(tmp_path: Path) -> None:
    c = _cliente(tmp_path, Extension("propia", sirve_ci=True))
    assert c.get("/api/ci").status_code == 404
