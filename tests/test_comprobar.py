"""Las comprobaciones en este equipo (`bandeja.comprobar`), con un `npm` de mentira que corre los
guiones del proyecto: nada sale a la red."""

import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import comprobar
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.comprobar import Comprobador
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="el npm de mentira es un script")

WEB = Path(__file__).parents[1] / "src/bandeja/web"
NPM = '#!/bin/sh\n[ "$1" = run ] || exit 0\nexec sh "./$2.sh"\n'
GIT = ("-c", "user.name=Ana", "-c", "user.email=ana@example.com", "-c", "commit.gpgsign=false")


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *GIT, *args], check=True, capture_output=True)


def _guardar(repo: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "cambio")


def _proyecto(repo: Path, git: bool = True, **guiones: str) -> Path:
    repo.mkdir()
    (repo / "package.json").write_text(json.dumps({"scripts": dict.fromkeys(guiones, "x")}))
    for nombre, texto in guiones.items():
        (repo / f"{nombre}.sh").write_text(texto)
    if git:
        _git(repo, "init", "-q")
        _guardar(repo)
    return repo


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    (tmp_path / "bin").mkdir()
    npm = tmp_path / "bin/npm"
    npm.write_text(NPM)
    npm.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    return Config.model_validate(
        {
            "hosts": ["testserver"],
            "data_dir": str(tmp_path / "datos"),
            "auth_path": str(tmp_path / "auth.json"),
            "proyectos": {
                "tienda": {"repo": str(tmp_path / "tienda"), "name": "Mi tienda"},
                "club": {"repo": str(tmp_path / "club"), "name": "Club de lectura"},
            },
        }
    )


def _hasta(que: Callable[[], Any]) -> Any:
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        if valor := que():
            return valor
        time.sleep(0.02)
    raise AssertionError("no llegó a tiempo")


def _final(c: Comprobador, sid: str = "tienda") -> dict[str, Any]:
    return _hasta(lambda: (r := c.resultado(sid)).get("estado") not in comprobar.ACTIVOS and r)  # type: ignore[no-any-return]


def _huella(carpeta: Path) -> dict[str, tuple[int, str]]:
    return {
        str(f.relative_to(carpeta)): (f.stat().st_mode, hashlib.sha256(f.read_bytes()).hexdigest())
        for f in sorted(carpeta.rglob("*"))
        if f.is_file()
    }


def test_dice_que_paso_falla_sin_tocar_el_proyecto_ni_ver_las_claves(
    cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si un paso escribe en la carpeta de verdad, ve una clave del proceso o su fallo se pierde."""
    monkeypatch.setenv("CLAVE_DE_ALGO", "valor-de-ejemplo")
    repo = _proyecto(
        cfg.scopes["tienda"].repo,
        lint="echo limpio > nuevo.txt\nchmod -R u+w .\ngit tag v9\ngit push -q origin v9 || true\n",
        test='echo "clave: [$CLAVE_DE_ALGO]"\necho "el total no cuadra"\nexit 1\n',
        build="exit 0\n",
    )
    antes = _huella(repo)
    c = Comprobador(cfg)
    assert c.pedir("tienda")
    r = _final(c)
    assert r["estado"] == "mal"
    assert [(p["id"], p["estado"]) for p in r["pasos"]] == [
        ("preparar", "pasa"),
        ("estilo", "pasa"),
        ("pruebas", "falla"),
        ("construir", "pasa"),
    ]
    assert r["pasos"][2]["detalle"] == "clave: []\nel total no cuadra"
    assert _huella(repo) == antes
    assert not list(c.base.glob("*/copia-*"))


def test_comprueba_lo_guardado_y_avisa_de_lo_que_esta_a_medias(cfg: Config) -> None:
    """Si un cambio a medias, sin guardar, hace fallar (o pasar) lo que ya estaba guardado."""
    repo = _proyecto(cfg.scopes["tienda"].repo, test="exit 0\n")
    (repo / "test.sh").write_text("exit 1\n")
    c = Comprobador(cfg)
    c.pedir("tienda")
    assert _final(c)["estado"] == "bien"
    v = c.vista("tienda")
    assert v["sin_guardar"] and not v["cambio"]
    _guardar(repo)
    v = c.vista("tienda")
    assert v["cambio"] and not v["sin_guardar"]


def test_un_proyecto_sin_git_tambien_y_su_env_no_se_copia(cfg: Config) -> None:
    """Si quien no usa git no puede comprobar nada, o sus claves acaban en la copia."""
    repo = _proyecto(cfg.scopes["tienda"].repo, git=False, test="[ ! -e .env ] && [ -e a.txt ]\n")
    (repo / ".env").write_text("CLAVE=ejemplo\n")
    (repo / "a.txt").write_text("a")
    c = Comprobador(cfg)
    c.pedir("tienda")
    assert _final(c)["estado"] == "bien"
    v = c.vista("tienda")
    assert not v["puede_solo"] and not v["cambio"]
    (repo / "a.txt").write_text("otra cosa")
    assert c.vista("tienda")["cambio"]


def test_parar_mata_todo_lo_que_lanzo(cfg: Config, tmp_path: Path) -> None:
    """Si al pulsar «Parar» sigue vivo un servidor que lanzó una prueba y se come el ordenador."""
    marca = tmp_path / "pid"
    suelto = "setsid " if sys.platform == "linux" else ""
    _proyecto(cfg.scopes["tienda"].repo, test=f"{suelto}sleep 300 &\necho $! > {marca}\nwait\n")
    c = Comprobador(cfg)
    c.pedir("tienda")
    pid = int(_hasta(lambda: marca.exists() and marca.read_text().strip()))
    assert c.parar("tienda")
    assert _final(c)["estado"] == "parada"

    def muerto() -> bool:
        r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
        return not r.stdout.strip() or r.stdout.strip().startswith("Z")

    _hasta(muerto)


def test_sola_solo_si_se_enciende_y_una_vez_por_cambio(cfg: Config) -> None:
    """Si corre sin haberlo encendido, repite el mismo cambio cada minuto o calla un fallo."""
    repo = _proyecto(cfg.scopes["tienda"].repo, test="exit 1\n")
    c = Comprobador(cfg)
    assert c.pasada() == [] and c.resultado("tienda") == {}
    c.poner_solo("tienda", True)
    c.pasada()
    primero = _final(c)
    assert primero["estado"] == "mal"
    fallos = c.pasada()
    assert fallos == ["tienda"]
    assert comprobar.avisos(cfg, fallos)[0]["title"].startswith("Mi tienda")
    assert c.pasada() == [] and c.resultado("tienda") == primero  # ni repite ni vuelve a avisar
    (repo / "test.sh").write_text("exit 0\n")
    _guardar(repo)
    c.pasada()
    assert _final(c)["estado"] == "bien"


def test_si_falta_un_programa_lo_dice_y_no_insiste(cfg: Config, tmp_path: Path) -> None:
    """Si sin `npm` se vuelve a intentar en cada vuelta, sin fin, o el error no dice qué falta."""
    _proyecto(cfg.scopes["tienda"].repo, test="exit 0\n")
    (cfg.scopes["tienda"].repo / "bun.lock").write_text("")
    _guardar(cfg.scopes["tienda"].repo)
    if comprobar.shutil.which("bun", path=comprobar._entorno()["PATH"]):
        pytest.skip("este equipo tiene bun")
    c = Comprobador(cfg)
    c.poner_solo("tienda", True)
    c.pasada()
    r = _final(c)
    assert r["estado"] == "error" and "bun" in r["falta"]
    fallos = c.pasada()
    assert c.resultado("tienda") == r and fallos == ["tienda"]
    otra = Comprobador(cfg)  # un reinicio
    assert otra.pasada() == [] and otra.resultado("tienda") == r and not otra._parar


def test_un_reinicio_a_medias_no_se_queda_comprobando_para_siempre(cfg: Config) -> None:
    """Si tras apagar el ordenador a mitad la pantalla dice «Comprobando…» para siempre."""
    casa = cfg.data_dir / "comprobaciones/tienda"
    (casa / "copia-vieja").mkdir(parents=True)
    pasos = [{"id": "pruebas", "estado": "en_marcha"}]
    (casa / "resultado.json").write_text(json.dumps({"estado": "en_marcha", "pasos": pasos}))
    c = Comprobador(cfg)
    r = c.resultado("tienda")
    assert (r["estado"], r["pasos"][0]["estado"]) == ("interrumpida", "saltado")
    assert not (casa / "copia-vieja").exists()


def test_lo_que_corto_un_reinicio_se_repite_una_sola_vez(cfg: Config) -> None:
    """Si un corte deja un cambio sin comprobar, o una comprobación que tumba el equipo vuelve a
    hacerlo en cada arranque."""
    repo = _proyecto(cfg.scopes["tienda"].repo, test="exit 0\n")
    casa = cfg.data_dir / "comprobaciones/tienda"
    casa.mkdir(parents=True)
    cortada = {"estado": "en_marcha", "pasos": [], "commit": comprobar.commit_de(repo)}
    (casa / "resultado.json").write_text(json.dumps(cortada))
    c = Comprobador(cfg)
    c.poner_solo("tienda", True)
    c.pasada()
    assert _final(c)["estado"] == "bien"
    (casa / "resultado.json").write_text(json.dumps({**cortada, "reintento": True}))
    c = Comprobador(cfg)
    c.pasada()
    assert c.resultado("tienda")["estado"] == "interrumpida"


def test_no_da_el_resultado_hasta_que_se_puede_volver_a_pedir(
    cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si lo que se guarda mientras se borra la copia se queda sin comprobar."""
    repo = _proyecto(cfg.scopes["tienda"].repo, test="exit 0\n")
    borrar = comprobar._borrar
    monkeypatch.setattr(comprobar, "_borrar", lambda p: (time.sleep(0.2), borrar(p)))
    c = Comprobador(cfg)
    c.poner_solo("tienda", True)
    c.pasada()
    assert _final(c)["estado"] == "bien"
    (repo / "test.sh").write_text("exit 1\n")
    _guardar(repo)
    c.pasada()
    assert _final(c)["estado"] == "mal"


def test_quitar_el_proyecto_para_su_comprobacion(cfg: Config) -> None:
    """Si un proyecto quitado sigue ocupando el turno y ya no hay botón para pararlo."""
    _proyecto(cfg.scopes["tienda"].repo, test="sleep 300\n")
    c = Comprobador(cfg)
    c.pedir("tienda")
    _hasta(lambda: c.resultado("tienda")["estado"] == "en_marcha")
    del cfg.scopes["tienda"]
    c.pasada()
    assert _final(c)["estado"] == "parada"


@pytest.mark.parametrize(
    ("ficheros", "esperado"),
    [
        (
            {
                "pyproject.toml": '[project]\nname="a"\n[dependency-groups]\n'
                'dev=["pytest>=8","ruff","mypy"]\n[tool.mypy]\nfiles=["src"]\n',
                "uv.lock": "",
            },
            [
                "uv sync --frozen",
                "uv run --no-sync ruff check .",
                "uv run --no-sync mypy",
                "uv run --no-sync pytest -q",
            ],
        ),
        (
            {
                "package.json": '{"scripts":{"test":"echo \\"Error: no test specified\\"",'
                '"build":"vite build"}}',
                "pnpm-lock.yaml": "",
            },
            ["pnpm install --frozen-lockfile", "pnpm run build"],
        ),
        (
            {
                "pyproject.toml": '[tool.uv.workspace]\nmembers=["p/*"]\n'
                '[dependency-groups]\ndev=["pytest"]\n'
            },
            ["uv sync --all-packages", "uv run --no-sync pytest -q"],
        ),
        ({"pyproject.toml": "esto no es toml [", "package.json": "[]"}, []),
        ({"index.html": "<p>hola</p>"}, []),
    ],
)
def test_reconoce_que_hay_que_comprobar(
    tmp_path: Path, ficheros: dict[str, str], esperado: list[str]
) -> None:
    """Si un proyecto corriente sale sin nada que comprobar, o el de `npm init` sale siempre roto."""
    for nombre, texto in ficheros.items():
        (tmp_path / nombre).write_text(texto)
    assert [" ".join(p.orden) for p in comprobar.pasos_de(tmp_path)] == esperado


def test_por_la_web_y_solo_con_la_sesion(cfg: Config, tmp_path: Path) -> None:
    """Si alguien sin sesión (o una conversación) puede correr código, o el botón no hace nada."""
    _proyecto(cfg.scopes["tienda"].repo, test="exit 0\n")
    cfg.scopes["club"].repo.mkdir()
    crear_usuario(tmp_path / "auth.json", "ana", "una-contraseña-larga")
    app = crear_app(
        Store(tmp_path / "t.db"),
        None,
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=WEB,
        usuario="ana",
        registro=Registro(()),
    )
    c = TestClient(app, base_url="https://testserver")
    origen = {"Origin": "https://testserver"}
    assert c.post("/api/comprobar", json={"proyecto": "tienda"}, headers=origen).status_code == 401
    r = c.post(
        "/login", json={"usuario": "ana", "password": "una-contraseña-larga"}, headers=origen
    )
    csrf = {**origen, "X-CSRF": r.json().get("csrf", "")}
    assert c.post("/api/comprobar", json={"proyecto": "tienda"}).status_code == 403
    assert c.post("/api/comprobar", json={"proyecto": "../x"}, headers=csrf).status_code == 400
    r = c.post("/api/comprobar", json={"proyecto": "tienda"}, headers=csrf)
    assert r.status_code == 200, r.text
    url = "/api/comprobar?proyecto=tienda"
    _hasta(lambda: c.get(url).json()["resultado"]["estado"] == "bien")
    r = c.put("/api/comprobar", json={"proyecto": "tienda", "solo": True}, headers=csrf)
    assert r.json()["solo"] is True
