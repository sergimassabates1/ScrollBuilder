"""Un plugin sustituido no hereda permisos en una pantalla abierta, en un navegador de verdad."""

import json
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from plugins_falsos import SHA, GitHubFalso, carpeta, ficheros

from bandeja import plugins_ext
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins
from bandeja.store import Store

pytestmark = requiere_playwright

# Al pulsar pide a la vez las tres cosas que solo B puede, y guarda lo que consiga.
PANTALLA_A = """<!doctype html><p>Soy A</p><button id="pedir">Pedir</button><script>
document.getElementById("pedir").onclick=function(){
function no(){}
bandeja.medio("de_b.png").then(function(){return bandeja.guardar({robado:"un fichero"});}).catch(no);
bandeja.tareas().then(function(t){return bandeja.guardar({robado:t.length});}).catch(no);
parent.postMessage({bandeja:1,n:900,sello:"x",metodo:"tareas.leer",args:{sello:"x"}},"*");
};</script>"""


def test_la_pantalla_de_a_no_usa_los_permisos_de_b(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    gh = GitHubFalso()
    permisos = ["tareas.leer", "medios.subir"]
    gh.repos["eva/notas"] = (SHA, ficheros(permisos=permisos))
    gh.repos["eva/notas"][1]["index.html"] = b'<!doctype html><p id="soy-b">Soy B</p>'
    gh.repos["eva/otras"] = (SHA, ficheros(permisos=[]))
    gh.repos["eva/otras"][1]["index.html"] = b'<!doctype html><p id="soy-c">Soy C</p>'
    a = carpeta(tmp_path / "a", "notas")
    (a / "index.html").write_text(PANTALLA_A, encoding="utf-8")
    Plugins(cfg.data_dir, gh).instalar_carpeta(a)
    store = Store(tmp_path / "t.db")
    store.set("tasks", "DEM-1", {"title": "Privada de B", "status": "frontier"}, None)
    ext = Registro([plugins_ext.extension(cfg, github=gh)])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        x = guion("plugins_sustituido_navegador.js", url, carpeta_capturas(tmp_path), timeout=90)
    assert x["errores"] == []
    llamadas = [estado for que, estado in x["pedidas"] if que != "marco"]
    assert llamadas and set(llamadas) == {409}, x["pedidas"]
    assert x["cargaElNuevo"] is True
    assert x["listaVieja"] is True
    for datos in (cfg.data_dir / "plugins" / "notas").glob("datos-*.json"):
        assert "robado" not in json.loads(datos.read_text(encoding="utf-8"))


def test_al_cambiar_no_se_pierde_lo_escrito_y_se_recarga_una_vez(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    propios = Plugins(cfg.data_dir, GitHubFalso())
    permisos = propios.mirar_incluido("incluido:competidores")["manifiesto"]["permisos"]
    propios.instalar("incluido:competidores", None, permisos)
    store = Store(tmp_path / "t.db")
    ext = Registro([plugins_ext.extension(cfg, github=GitHubFalso())])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        x = guion("plugins_cambiado_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)
    assert x["errores"] == []
    for quien in ("escribe", "movil"):
        visto = x[quien]
        assert visto["escrito"] == "Recordatorios de cita", (quien, visto)
        assert "No se ha guardado" in visto["dice"], (quien, visto)
        assert visto["aviso"] is True and visto["marcos"] == 1, (quien, visto)
    # Sin nada escrito se recarga sola, y una sola vez.
    assert x["mira"]["marcos"] == 2 and x["mira"]["aviso"] is False, x["mira"]
    assert x["desborda"] is False
    # Tras pulsar «Recargar» vuelve a guardar.
    assert x["trasRecargar"]["escrito"] == "Otra cosa" and x["trasRecargar"]["aviso"] is False
    assert "No se ha guardado" not in x["trasRecargar"]["dice"]
