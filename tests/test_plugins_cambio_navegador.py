"""Otro plugin ocupa el id del que está abierto, en un navegador de verdad y a tres anchos."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from plugins_falsos import OTRO_SHA, SHA, GitHubFalso, ficheros

from bandeja import i18n, plugins_ext
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins
from bandeja.store import Store

pytestmark = requiere_playwright

# Lo que se hace aquí solo son botones: nada dispara `input` ni se guarda.
PANTALLA_A = """<!doctype html><button id="sumar">Sumar</button> <b id="cuenta">0</b> <i id="dice"></i>
<button id="enlace">Enlace</button> <button id="bajar">Bajar</button><script>
var n=0;function no(){}
function dice(p){p.then(function(){},function(e){
document.getElementById("dice").textContent+=e.message+" ";});}
document.getElementById("sumar").onclick=function(){
document.getElementById("cuenta").textContent=++n;};
document.getElementById("enlace").onclick=function(){dice(bandeja.enlace("https://ejemplo.com"));};
document.getElementById("bajar").onclick=function(){dice(bandeja.descargar("a.png"));};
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
        assert visto["destacado"], donde
        # No se ofrece: el plugin lo sabe y no puede decir «lo tienes arriba».
        assert visto["dice"].split() == ["ha_cambiado", "ha_cambiado"], donde
        assert visto["texto"].startswith("Ha cambiado" if idioma == "es" else "It "), donde


# Trabajo que no dispara `input` ni `click`: un trazo con el dedo y un juego de teclas.
PANTALLA_TRAZO = """<!doctype html><title>x</title>
<canvas id="lienzo" width="200" height="200" style="touch-action:none;background:#ccc"></canvas>"""


def test_dibujar_o_usar_el_teclado_es_trabajo_a_medias(tmp_path: Path) -> None:
    """Si el plugin se recargase solo y borrase un dibujo o una partida jugada con las teclas."""
    cfg = config(tmp_path)
    gh = GitHubFalso()

    def version(sha: str, numero: str) -> None:
        gh.repos["eva/a"] = (sha, ficheros("mio", version=numero))
        gh.repos["eva/a"][1]["index.html"] = PANTALLA_TRAZO.encode()

    version(SHA, "1.0.0")
    Plugins(cfg.data_dir, gh).instalar("eva/a", SHA, [])
    version(OTRO_SHA, "2.0.0")
    store = Store(tmp_path / "t.db")
    ext = Registro([plugins_ext.extension(cfg, github=gh)])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        x = guion(
            "plugins_trabajo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[OTRO_SHA],
        )
    assert x["errores"] == []
    # Con solo el tabulador no hay nada que perder: ese se pone al día solo.
    assert x["aviso"] == {"trazo": True, "teclas": True, "tabulador": False}


def test_el_origen_viaja_desde_la_app_y_lo_de_antes_se_conserva(tmp_path: Path) -> None:
    """Si un chat o el espacio dejaran de apuntar de qué plugin son (app, chat de debajo, etiqueta
    y «sí» del espacio guardado antes de apuntarlo), el sustituto heredaría lo del anterior."""
    cfg = config(tmp_path)
    gh = GitHubFalso()
    extra = {
        "permisos": ["espacio.interfaz", "espacio.instrucciones", "chat.acoplado"],
        "espacio": {"barra": [{"vista": "plugin", "nombre": "Hoy"}], "instrucciones": "Claro."},
    }
    for repo in ("eva/a", "eva/b"):
        gh.repos[repo] = (SHA, ficheros("mio", **extra))
    plugins = Plugins(cfg.data_dir, gh)
    plugins.instalar("eva/a", SHA, extra["permisos"])
    (antes,) = [p["de"] for p in plugins.lista()]
    store = Store(tmp_path / "t.db")
    ext = Registro([plugins_ext.extension(cfg, github=gh)])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        x = guion("plugins_origen_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)
    assert x["errores"] == []
    assert x["espacioDeAntes"] == {"activo": "mio", "origen": antes}
    assert x["chatDeLaApp"] == antes
    assert x["chatDeDebajo"] == antes
    assert x["etiquetaConElSuyo"] == 1
    assert x["etiquetaConElSustituto"] == 0
    assert x["espacioConElSustituto"] is None


def test_el_chat_de_debajo_no_lo_sigue_el_sustituto(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    gh = GitHubFalso()
    extra = {"permisos": ["chat.acoplado"]}

    def publica(repo: str, sha: str, texto: str) -> None:
        gh.repos[repo] = (sha, ficheros("mio", **extra))
        gh.repos[repo][1]["index.html"] = f"<!doctype html><p>{texto}</p>".encode()

    class Actualiza(RunnerFalso):  # al primer envío, el repo de A ya trae versión nueva
        async def start(self, *args: Any, **kwargs: Any) -> str:
            publica("eva/a", "b" * 40, "Soy A2")
            return await super().start(*args, **kwargs)

    publica("eva/a", SHA, "Soy A")
    publica("eva/b", SHA, "Soy B")
    Plugins(cfg.data_dir, gh).instalar("eva/a", SHA, extra["permisos"])
    store = Store(tmp_path / "t.db")
    runner = Actualiza(store)
    ext = Registro([plugins_ext.extension(cfg, github=gh)])
    with servidor(tmp_path, store, runner, ext, cfg=cfg) as url:
        x = guion("plugins_cambio_chat_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)
    assert x["errores"] == []
    # Lo apuntado solo por id pasa al que lo ocupaba; lo de un id sin plugin se olvida.
    assert x["viejas"] == ["sb-acoplado-mio@H/uno"]
    assert x["actualizado"]["sigue"] is True
    assert x["sustituto"] == {"sigue": False, "campo": ""}
    assert x["sesiones"] == 2  # el mensaje al sustituto abre otra; la anterior sigue en la lista
    assert x["vuelta"]["sigue"] is True
