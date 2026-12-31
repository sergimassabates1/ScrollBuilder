"""Publicar en un Worker que ya existe: solo si es una web, y sin tocar su dominio.

Cloudflare y `wrangler` son dobles: una API local y un `npx` falso que sirve lo que recibe.
"""

from __future__ import annotations

import functools
import json
import sys
import threading
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from bandeja import i18n, publicar, publicar_mcp, publicar_workers
from bandeja.config import Config, ScopeCfg
from bandeja.store import Store

CLAVE = "clave-de-ejemplo-larga-123"
CUENTA = "a" * 32
WEB = {"id": "mi-web", "has_assets": True, "has_modules": False, "compatibility_date": "2026-05-01"}

NPX = """#!{python}
import json, pathlib, shutil, sys
a = json.loads(pathlib.Path("wrangler.json").read_text())
with open({registro!r}, "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "ajustes": a}}) + "\\n")
shutil.copytree(a["assets"]["directory"], {servido!r}, dirs_exist_ok=True)
"""


@dataclass
class Nube:
    url: str
    registro: Path
    workers: list[dict[str, Any]] = field(default_factory=lambda: [dict(WEB)])
    dominios: list[dict[str, str]] = field(
        default_factory=lambda: [{"hostname": "127.0.0.1", "service": "mi-web"}]
    )
    estado: int = 200

    def subidas(self) -> list[dict[str, Any]]:
        if not self.registro.exists():
            return []
        return [json.loads(x) for x in self.registro.read_text().splitlines()]


def _servir(manejar: Any) -> ThreadingHTTPServer:
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), manejar)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor


@pytest.fixture
def nube(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Nube]:
    servido = tmp_path / "servido"
    servido.mkdir()

    class Web(SimpleHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

    class Api(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            assert self.headers["Authorization"] == f"Bearer {CLAVE}"
            que = n.workers if self.path.endswith("/scripts") else n.dominios
            self.send_response(n.estado)
            self.end_headers()
            self.wfile.write(json.dumps({"result": que}).encode())

        def log_message(self, *a: Any) -> None:
            pass

    web = _servir(functools.partial(Web, directory=str(servido)))
    api = _servir(Api)
    n = Nube(f"http://127.0.0.1:{web.server_address[1]}", tmp_path / "subidas.jsonl")
    monkeypatch.setattr(publicar_workers, "API", f"http://127.0.0.1:{api.server_address[1]}")
    binarios = tmp_path / "bin"
    binarios.mkdir()
    (binarios / "npx").write_text(
        NPX.format(python=sys.executable, registro=str(n.registro), servido=str(servido))
    )
    (binarios / "npx").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binarios}:/usr/bin:/bin")
    yield n
    web.shutdown()
    api.shutdown()


@pytest.fixture
def pub(tmp_path: Path, nube: Nube) -> publicar.Publicaciones:
    repo = tmp_path / "repo"
    (repo / "web").mkdir(parents=True)
    (repo / "web" / "index.html").write_text("uno")
    cfg = Config(
        hosts=["testserver"],
        data_dir=tmp_path / "datos",
        claves_path=tmp_path / "secretos" / "claves.json",
        proyectos={"web": ScopeCfg(name="Web", repo=repo)},
    )
    cfg.data_dir.mkdir()
    p = publicar.Publicaciones(
        Store(tmp_path / "s.db"), cfg, responde=lambda u, v: publicar.responde_con(u, v, 2)
    )
    p.preparar("web", {"destino": _destino(nube.url), "carpeta": "web"})
    p.aprobar("web", p.estado("web")["firma"])
    p.poner_clave("web", CLAVE)
    return p


def _destino(url: str, **mas: str) -> dict[str, str]:
    return {"tipo": "workers", "proyecto": "mi-web", "cuenta": CUENTA, "url": url, **mas}


def _servido(nube: Nube) -> str:
    with urllib.request.urlopen(f"{nube.url}/index.html", timeout=5) as r:
        return str(r.read().decode())


def test_se_publica_dos_veces_sin_tocar_el_dominio(
    pub: publicar.Publicaciones, nube: Nube, tmp_path: Path
) -> None:
    """Si los ajustes llevan `routes` o abren workers.dev, wrangler pisa el DNS o duplica la web."""
    assert pub.publicar("web")["publicada"]
    assert _servido(nube) == "uno"
    (tmp_path / "repo" / "web" / "index.html").write_text("dos")
    assert pub.publicar("web")["publicada"]
    assert _servido(nube) == "dos"
    ultima = nube.subidas()[-1]
    assert ultima["argv"][2:] == ["deploy", "--config", "wrangler.json"]
    directorio = ultima["ajustes"]["assets"].pop("directory")
    assert directorio.startswith(str(tmp_path / "datos"))  # la copia revisada, no el repo
    assert ultima["ajustes"] == {
        "name": "mi-web",
        "compatibility_date": "2026-05-01",
        "workers_dev": False,
        "preview_urls": False,
        "assets": {},
    }


@pytest.mark.parametrize(
    ("cambio", "dice"),
    [
        ({"workers": []}, "no existe el Worker"),
        ({"workers": [{**WEB, "has_modules": True}]}, "tiene código"),
        ({"workers": [{**WEB, "handlers": ["fetch"]}]}, "tiene código"),
        ({"workers": [{"id": "mi-web", "has_assets": True}]}, "no confirma"),
        ({"dominios": [{"hostname": "127.0.0.1", "service": "otro"}]}, "no es un dominio"),
        ({"estado": 403}, "no ha aceptado la clave"),
        ({"estado": 500}, "no pude preguntar"),
    ],
)
def test_ante_la_duda_no_sube_nada(
    pub: publicar.Publicaciones, nube: Nube, cambio: dict[str, Any], dice: str
) -> None:
    """Si se sube igual, se sustituye un Worker con código, se crea uno o se publica en otra web."""
    for campo, valor in cambio.items():
        setattr(nube, campo, valor)
    with pytest.raises(publicar.ErrorPublicar, match=dice) as exc:
        pub.publicar("web")
    assert exc.value.codigo == "destino" and nube.subidas() == []
    assert CLAVE not in str(exc.value) and pub.estado("web")["versiones"] == []


def test_los_ajustes_de_los_ficheros_no_se_pierden(pub: publicar.Publicaciones, nube: Nube) -> None:
    """Si `not_found_handling` no llega a wrangler, la web pierde su página de «no encontrado»."""
    destino = _destino(nube.url, not_found_handling="404-page")
    pub.preparar("web", {"destino": destino, "carpeta": "web"})
    pub.aprobar("web", pub.estado("web")["firma"])
    pub.publicar("web")
    assert nube.subidas()[0]["ajustes"]["assets"]["not_found_handling"] == "404-page"


def test_la_direccion_workers_dev_de_otro_worker_no_vale(pub: publicar.Publicaciones) -> None:
    """Si se acepta, se sube encima de un Worker distinto del que la persona ve en la dirección."""
    with pytest.raises(ValueError, match="no es la del Worker"):
        pub.preparar(
            "web",
            {"destino": _destino("https://otra.yo.workers.dev"), "carpeta": "web"},
        )


def test_en_ingles_claude_tambien_sabe_que_existe_el_destino() -> None:
    """Cambiar la descripción sin su traducción la deja en inglés como antes, sin avisar."""
    catalogo = json.loads(i18n.CATALOGO.read_text(encoding="utf-8"))
    ingles = catalogo[publicar_mcp.DESCRIPCION]
    for dato in ("{tipo: workers", "(Pages)", "html_handling", "not_found_handling"):
        assert dato in ingles
