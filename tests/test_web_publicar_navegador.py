"""«Publicar» en un navegador: del aviso en el Feed a la web en la calle, y cada estado de la pantalla.

Si algo se rompe aquí, la persona publica lo que no ha visto, o cree publicado lo que no lo está.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from navegador import carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import mazo_ext, publicar
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.publicar_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


class Callado(SimpleHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:
        pass


@pytest.mark.parametrize("ancho", [390, 1280])
def test_publicar(tmp_path: Path, ancho: int) -> None:
    repo = tmp_path / "taller"
    (repo / "public").mkdir(parents=True)
    (repo / "public" / "index.html").write_text("<h1>uno</h1>")
    (repo / "public" / "contacto.html").write_text("Llama al (612) 345 678")
    (tmp_path / "blog").mkdir()
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path / "datos",
            "auth_path": tmp_path / "auth.json",
            "claves_path": tmp_path / "claves.json",
            "proyectos": {
                "taller": {"repo": str(repo), "name": "Taller Nube"},
                "blog": {"repo": str(tmp_path / "blog"), "name": "Blog de Ana"},
            },
        }
    )
    store = Store(tmp_path / "t.db")
    servido = tmp_path / "servido" / "web"
    servido.parent.mkdir()
    web = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Callado, directory=str(servido)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    calle = f"http://127.0.0.1:{web.server_address[1]}"
    publicar.Publicaciones(store, cfg).preparar(
        "taller",
        {"destino": {"tipo": "carpeta", "ruta": str(servido), "url": calle}, "carpeta": "public"},
    )
    registro = Registro([mazo_ext.extension(cfg), extension(cfg)])
    try:
        with servidor(tmp_path, store, registro=registro, cfg=cfg) as url:
            res = guion(
                "publicar_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=100,
                extra=[str(ancho), str(repo / "public"), calle],
            )
    finally:
        web.shutdown()
    assert "¿Publico tu web?" in res["carta"]
    assert "Llama" not in res["revisar"] and "Teléfono" in res["revisar"]
    assert "No es un aislamiento" in res["revisar"]
    assert res["calle"] == ["<h1>uno</h1>", "<h1>dos</h1>", "<h1>uno</h1>", "<h1>dos</h1>"]
    assert res["sinCarta"] == 0  # con el sí dado, el Feed ya no lo pregunta
    assert ".env" in res["bloqueo"] and "Tu web sigue como estaba." in res["bloqueo"]
    assert "pdf (nuevo)" in res["cambio"]
    assert res["volverA"] >= 1 and res["trasRetirar"] == "revisar"
    assert res["foco"] is True  # Escape cierra el detalle y el foco vuelve
    assert res["lista"] == ["taller"] and res["otras"] == ["taller", "blog"]
    assert res["encargo"].startswith("Prepara la publicación")
    assert res["estados"] == {e: e for e in res["estados"]} and len(res["estados"]) == 10
    assert res["clave"] == {"clave": "cf-de-ejemplo"}
    assert res["pequenos"] == []  # todo lo que se toca mide 44 px
    assert res["fuera"] == []  # nada se sale por la derecha
    assert res["errores"] == []
