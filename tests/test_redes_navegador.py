"""Conectar una red y publicar desde un plugin, en un navegador real y con una X simulada."""

from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from plugins_falsos import carpeta, png
from redes_falsas import RedesFalsas

from bandeja import integraciones_ext, plugins_ext, redes
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins
from bandeja.store import Store

pytestmark = requiere_playwright

# `texto` con marcado: en la hoja tiene que verse, no ejecutarse.
PANTALLA = """<!doctype html><title>x</title><button id="con">Conectar</button><button id="pub">Publicar</button>
<p id="r"></p><script>
var di=function(x){document.getElementById("r").textContent=JSON.stringify(x);},mal=function(e){di({error:e.message});};
document.getElementById("con").onclick=function(){bandeja.conectarRed("x").then(di,mal);};
document.getElementById("pub").onclick=function(){bandeja.redes().then(function(v){var c=v.redes.filter(function(r){return r.id==="x";})[0].cuentas[0];
return bandeja.publicar({red:"x",cuenta:c&&c.id,texto:"Hola <img src=x onerror=alert(1)>",medio:"foto.png",ref:"a/1"});}).then(di,mal);};
window.otra=function(){return bandeja.publicar({red:"linkedin-pagina",ref:"a"}).then(di,mal);};
window.seguidas=function(){bandeja.conectarRed("x").then(di,mal);};
</script>"""


def test_conectar_y_publicar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    falsa = RedesFalsas()
    monkeypatch.setattr(redes, "pedir_http", falsa)
    cfg = config(tmp_path).model_copy(
        update={"opencode_claves": tmp_path / "secretos" / "claves.json"}
    )
    p = Plugins(cfg.data_dir)
    src = carpeta(tmp_path / "src", "pub", permisos=["redes.publicar"], redes=["x", "linkedin"])
    (src / "index.html").write_text(PANTALLA)
    p.instalar_carpeta(src)
    foto = tmp_path / "foto.png"
    foto.write_bytes(png(320, 200))
    p.poner_medio("pub", foto)
    store = Store(tmp_path / "t.db")
    registro = Registro([plugins_ext.extension(cfg), integraciones_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro, cfg=cfg) as url:
        r = guion("redes_navegador.js", url, carpeta_capturas(tmp_path))
    assert r["errores"] == [] and r["desborda"] == [False] * 6, r
    assert r["vuelta"].endswith("/api/redes/vuelta")
    # La que se copia es la que se manda a la red, en el alta y con las claves ya guardadas.
    assert r["vuelta"] == r["guardada"] == r["enviadaX"]
    assert r["guardadaLinkedIn"] == r["enviadaLinkedIn"] and r["enviadaLinkedIn"]
    assert r["conectada"] == '{"cuentas":1}'
    assert r["sinDeclarar"] == '{"error":"red_no_declarada"}'
    assert r["texto"] == "Hola <img src=x onerror=alert(1)>"
    assert r["recien"] is True  # «Publicar» no responde nada más abrirse
    assert r["cancelado"] == '{"estado":"cancelado","url":null,"cuando":null}'
    assert r["seguida"] == '{"error":"ocupado"}'
    assert '"estado":"publicado","url":"https://x.com/marca/status/99"' in r["publicado"]
    assert r["corte"].startswith("No se sabe si ha llegado")
    assert r["repetida"] == "Publicado."  # la misma no sale otra vez: enseña la que salió
    assert "@marca" in r["integraciones"]
    assert len(falsa.publicados) == 1
