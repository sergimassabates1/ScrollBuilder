"""Otro plugin ocupa el id del que está abierto, en un navegador de verdad y a tres anchos."""

from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from plugins_falsos import SHA, GitHubFalso, ficheros

from bandeja import i18n, plugins_ext
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins
from bandeja.store import Store

pytestmark = requiere_playwright

# Lo que se hace aquí solo son botones: nada dispara `input` ni se guarda.
PANTALLA_A = """<!doctype html><button id="sumar">Sumar</button> <b id="cuenta">0</b>
<button id="enlace">Enlace</button> <button id="bajar">Bajar</button><script>
var n=0;function no(){}
document.getElementById("sumar").onclick=function(){
document.getElementById("cuenta").textContent=++n;};
document.getElementById("enlace").onclick=function(){bandeja.enlace("https://ejemplo.com").catch(no);};
document.getElementById("bajar").onclick=function(){bandeja.descargar("a.png").catch(no);};
</script>"""


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_al_cambiar_de_plugin_no_se_hereda_ni_se_pierde_nada(tmp_path: Path, idioma: str) -> None:
    cfg = config(tmp_path).model_copy(update={"idioma": idioma})
    gh = GitHubFalso()
    extra = {
        "permisos": ["espacio.interfaz", "enlaces.proponer"],
        "espacio": {"barra": [{"vista": "plugin", "nombre": "Hoy"}]},
    }
    for repo, html in (("eva/a", PANTALLA_A), ("eva/b", "<!doctype html><p>Soy B</p>")):
        gh.repos[repo] = (SHA, ficheros("mio", **extra))
        gh.repos[repo][1]["index.html"] = html.encode()
    Plugins(cfg.data_dir, gh).instalar("eva/a", SHA, extra["permisos"])
    store = Store(tmp_path / "t.db")
    ext = Registro([plugins_ext.extension(cfg, github=gh)])
    try:
        with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
            x = guion(
                "plugins_cambio_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=120,
                extra=[idioma],
            )
    finally:
        i18n.fijar("es")
    assert x["errores"] == []
    for ancho, visto in x["anchos"].items():
        donde = (ancho, visto)
        assert visto["sale"] and visto["sigue"] and visto["propuesta"] == 0, donde
        assert visto["cuenta"] == "2", donde
        assert visto["espacio"] is None, donde
        assert visto["entero"] and not visto["desborda"], donde
        assert visto["texto"].startswith("Ha cambiado" if idioma == "es" else "It "), donde
