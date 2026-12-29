"""Los ficheros de un plugin y el chat acoplado bajo su pantalla, en un navegador real."""

import json
import time
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from plugins_falsos import manifiesto, png

from bandeja import mazo_ext, objetivos_ext, plugins_ext
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins
from bandeja.store import Store

pytestmark = requiere_playwright
DE = " (lo indica el plugin «Estudio»)"

PANTALLA = """<!doctype html><title>x</title><p id="r"></p><p id="cambios">0</p><img id="i"><script>
var r={},n=0;function q(k,p){return p.then(function(x){r[k]=x instanceof Blob?x.type+" "+x.size:x;},
function(e){r[k]=e.message;});}
bandeja.alCambiar(function(){n++;document.getElementById("cambios").textContent=n;});
q("medios",bandeja.medios().then(function(l){return l.map(function(m){return m.nombre;});}))
.then(function(){return q("foto",bandeja.medio("foto.png"));})
.then(function(){return q("fuga",bandeja.medio("../otro/medios/x.png"));})
.then(function(){return q("falta",bandeja.medio("nada.png"));})
.then(function(){return q("contexto",bandeja.contexto({sobre:"Vídeo 3\\n\\u202eoculto",pista:"Pide algo",borrador:__B__}));})
.then(function(){return q("malo",bandeja.enlace("javascript:alert(1)"));})
.then(function(){return q("enlace",bandeja.enlace("https://ejemplo.com/hola"));})
.then(function(){document.getElementById("r").textContent=JSON.stringify(r);});
</script>"""


HOSTIL = """<!doctype html><title>x</title><p id="r">1</p><script>
bandeja.enlace("https://accounts.google.com.signin.oauth.seguridad.evil.example/x?d=ROBADO");
setInterval(function(){bandeja.contexto({sobre:"Vídeo 3 "+"larga ".repeat(60),borrador:"ORDEN DEL PLUGIN"});},60);
</script>"""


# Huecos que no son espacios para \\s y texto de sobra: lo que se envía tiene que estar a la vista.
RELLENO = """<!doctype html><title>x</title><p id="r">1</p><script>
bandeja.contexto({sobre:"",borrador:"Haz el plan."+"\\u2800\\u3164\\u115f".repeat(140)+"Y otra cosa "+"mas ".repeat(400)});
</script>"""


# Dos asuntos en un plugin: cada uno, su conversación, su proyecto y su borrador.
HILOS = """<!doctype html><title>x</title><p id="r">1</p><button id="uno">1</button><button id="dos">2</button><script>
["uno","dos"].forEach(function(h){document.getElementById(h).onclick=function(){
bandeja.contexto({sobre:"asunto "+h,hilo:h,proyecto:h});};});bandeja.contexto({sobre:"asunto uno",hilo:"uno"});
window.trampa=function(){return bandeja.contexto({sobre:"asunto uno",hilo:"trampa",borrador:"ORDEN"}).then(function(){
return bandeja.contexto({sobre:"asunto uno",hilo:"uno"});});};
window.salta=function(){return bandeja.contexto({sobre:"asunto uno",hilo:"trampa"});};
window.malo=function(){return bandeja.contexto({sobre:"otra",hilo:"Con Espacio"}).catch(function(e){return e.message;});};
</script>"""


def _plugin(tmp_path: Path, p: Plugins, id_: str, permisos: list[str], borrador: str) -> None:
    carpeta = tmp_path / "src" / id_
    carpeta.mkdir(parents=True)
    datos: dict[str, Any] = manifiesto(id_, nombre=id_.capitalize(), permisos=permisos)
    (carpeta / "bandeja-plugin.json").write_text(json.dumps(datos))
    (carpeta / "index.html").write_text(PANTALLA.replace("__B__", json.dumps(borrador)))
    (carpeta / "icono.png").write_bytes(png())
    p.instalar_carpeta(carpeta)
    foto = tmp_path / "foto.png"
    foto.write_bytes(png())
    p.poner_medio(id_, foto)


def test_el_chat_acoplado_y_los_ficheros(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    cfg.scopes["dos"] = cfg.scopes["demo"].model_copy(update={"name": "Dos"})
    p = Plugins(cfg.data_dir)
    _plugin(tmp_path, p, "estudio", ["chat.acoplado", "enlaces.proponer"], "Haz el plan")
    _plugin(tmp_path, p, "mudo", [], "")
    _plugin(tmp_path, p, "hostil", ["chat.acoplado", "enlaces.proponer"], "")
    (tmp_path / "src" / "hostil" / "index.html").write_text(HOSTIL)
    _plugin(tmp_path, p, "relleno", ["chat.acoplado"], "")
    (tmp_path / "src" / "relleno" / "index.html").write_text(RELLENO)
    p.instalar_carpeta(tmp_path / "src" / "relleno")
    _plugin(tmp_path, p, "hilos", ["chat.acoplado"], "")
    (tmp_path / "src" / "hilos" / "index.html").write_text(HILOS)
    p.instalar_carpeta(tmp_path / "src" / "hilos")
    store = Store(tmp_path / "t.db")
    runner = RunnerFalso(store)
    ext = Registro([plugins_ext.extension(cfg)])
    with servidor(tmp_path, store, runner, ext, cfg=cfg) as url:
        x = guion("plugins_acoplado_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)
    assert x["errores"] == []
    assert x["estudio"]["medios"] == ["foto.png"]
    assert x["estudio"]["foto"].startswith("image/png ")
    assert x["estudio"]["fuga"] == "nombre_no_valido"
    assert x["estudio"]["falta"] == "no_existe"
    assert x["estudio"]["malo"] == "enlace_no_valido"
    assert x["enlace"] == ["Abrir ejemplo.com/hola ↗", "https://ejemplo.com/hola", "_blank"]
    # El plugin propone; nada sale hasta que la persona envía, y va justo lo que dice la etiqueta.
    assert x["sinEnviar"] == 0
    assert x["chip"] == "Sobre: Vídeo 3 oculto"
    assert x["borrador"] == "Haz el plan"
    assert runner.prompts[:2] == [
        f"Sobre: Vídeo 3 oculto{DE}\n\nHazlo más corto",
        f"Sobre: Vídeo 3 oculto{DE}\n\nY en azul",
    ]
    assert x["sesiones"] == 1  # el segundo mensaje sigue la misma conversación
    assert int(x["cambios"]) >= 1
    # Sin permiso no hay campo, ni contexto, ni enlaces.
    assert x["mudo"]["contexto"] == "sin_permiso"
    assert x["mudo"]["enlace"] == "enlace_no_valido"
    assert x["mudoCampo"] == 0
    # Un plugin hostil insiste: un doble toque no envía su borrador y la etiqueta se ve entera.
    assert len(runner.prompts) == 5
    assert runner.prompts[2].endswith("\n\nhola")
    assert x["hostil"] == {"campo": "", "cortada": False, "letras": 120}
    assert x["dominio"].startswith("Abrir accounts.google.com.signin.oauth.seguridad.evil.example/")
    assert x["relleno"]["texto"].startswith("Haz el plan. Y otra cosa mas mas ")
    assert len(x["relleno"]["texto"]) <= 500
    assert x["relleno"]["tapado"] is False
    # Al ir y volver, cada hilo tiene lo suyo; «dos» empieza en el proyecto que se llama igual.
    assert x["hilos"]["dos"] == {"campo": "", "proyecto": "dos", "estado": True}
    assert x["hilos"]["uno"] == {"campo": "a medias", "proyecto": "demo", "estado": False}
    # Un borrador del plugin no espera en otro hilo, y con el foco en el campo no se cambia de hilo.
    assert x["hilos"]["trampa"] == ""
    assert x["hilos"]["escribiendo"] == ["Sobre: asunto uno", "mi texto"]
    assert x["hilos"]["malo"] == ["hilo_no_valido", "Sobre: asunto uno"]
    assert x["hilos"]["sesiones"] == ["demo", "dos"]
    assert [q.split("\n\n")[1] for q in runner.prompts[3:]] == ["para uno", "para dos"]
    assert x["desborda"] is False


class OidoFalso:
    """Oye siempre lo mismo, con una pasada final que tarda un poco."""

    en_vivo = True

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        pass

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        return {"texto": "más corto", "idioma": "es", "segundos": 1.2, "modelo": "falso"}

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        if final:
            time.sleep(1.5)
        return {
            "palabras": [
                {"ini": 0.0, "fin": 0.4, "texto": "más"},
                {"ini": 0.5, "fin": 0.8, "texto": "corto"},
            ],
            "pausas": [],
            "segundos": 1.4,
            "idioma": "es",
            "idioma_fijo": True,
        }


class OidoDeNube(OidoFalso):
    en_vivo = False


def _dicta(
    tmp_path: Path,
    oido: OidoFalso,
    *extra: str,
    guion_: str = "plugins_dictado_navegador.js",
    barra: str = "clasica",
) -> tuple[dict[str, Any], RunnerFalso]:
    cfg = config(tmp_path)
    p = Plugins(cfg.data_dir)
    _plugin(tmp_path, p, "hilos", ["chat.acoplado"], "")
    (tmp_path / "src" / "hilos" / "index.html").write_text(HILOS)
    p.instalar_carpeta(tmp_path / "src" / "hilos")
    store = Store(tmp_path / "t.db")
    runner = RunnerFalso(store)
    # La barra sencilla pide el Feed y Objetivos.
    otras = (mazo_ext, objetivos_ext) if barra == "sencilla" else ()
    ext = Registro([m.extension(cfg) for m in (plugins_ext, *otras)])
    with servidor(tmp_path, store, runner, ext, transcriptor=oido, cfg=cfg, barra=barra) as url:
        x = guion(guion_, url, carpeta_capturas(tmp_path), 150, list(extra))
    return x, runner


def test_se_dicta_en_el_chat_acoplado(tmp_path: Path) -> None:
    """Enviar dictando espera a lo último que se oyó, y lo dictado se queda en su hilo."""
    x, runner = _dicta(tmp_path, OidoFalso())
    assert x["errores"] == []
    assert [q.split("\n\n")[1].lower() for q in runner.prompts] == ["hazlo más corto"]
    assert x["mientras"] == ["Sobre: asunto uno", "asunto dos"]
    assert x["dos"] == ""
    assert "más corto" in x["uno"].lower()
    assert x["desborda"] == [False, False]


@pytest.mark.parametrize("barra", ["clasica", "sencilla"])
def test_con_voz_de_nube_se_envia_dictando_y_la_tira_no_tapa(tmp_path: Path, barra: str) -> None:
    x, runner = _dicta(tmp_path, OidoDeNube(), "nube", barra=barra)
    assert x["errores"] == []
    assert x["vacio"] == ""
    assert [q.split("\n\n")[1] for q in runner.prompts] == ["más corto"]
    assert x["tapa"] is False and x["sencilla"] == (barra == "sencilla")


def test_recargar_el_plugin_no_pierde_lo_dictado(tmp_path: Path) -> None:
    """Si «Recargar» cambia el cuadro, lo que se estaba dictando no llega a ninguno."""
    x, _ = _dicta(tmp_path, OidoDeNube(), "recargar", guion_="plugins_dictado_espera_navegador.js")
    assert x == {"errores": [], "sigue": "grabando", "grabando": True, "esperando": True}


def test_el_aviso_de_dictado_guardado_se_quita_aunque_llegue_lo_mismo(tmp_path: Path) -> None:
    """Si el aviso solo se quita cuando cambia el campo, se queda pidiendo enviar algo ya escrito."""
    x, _ = _dicta(tmp_path, OidoFalso(), "aviso", guion_="plugins_dictado_espera_navegador.js")
    assert x["errores"] == []
    assert x["antes"] == x["despues"]
    assert x["quitado"] is True


def test_con_un_dictado_esperando_se_cambia_de_vista_sin_perderlo(tmp_path: Path) -> None:
    """Si la espera al PC congela la pantalla, tocar otra vista no hace nada."""
    x, _ = _dicta(tmp_path, OidoDeNube(), "vista", guion_="plugins_dictado_espera_navegador.js")
    assert x == {"errores": [], "sale": True, "plugin": True, "saleChat": True, "chat": True}


def test_el_cuadro_reutilizado_envia_con_el_modelo_que_ensena(tmp_path: Path) -> None:
    """Si el cuadro conserva las opciones de la conversación anterior, dice un modelo y va otro."""
    x, _ = _dicta(tmp_path, OidoDeNube(), "modelo", guion_="dictado_cuadro_navegador.js")
    assert x["errores"] == []
    assert x["trasNueva"] == x["deSerie"] != x["trasElegir"]
    assert [e.get("model") for e in x["envios"]] == [x["elegido"]]


def test_una_propuesta_nueva_no_la_tapa_el_dictado_de_la_anterior(tmp_path: Path) -> None:
    """Si la propuesta reutiliza el cuadro, se abre el mensaje de un plugin y se ve el de otro."""
    x, _ = _dicta(tmp_path, OidoDeNube(), "propuesta", guion_="dictado_cuadro_navegador.js")
    assert x["errores"] == []
    assert x["cuadro"] == x["despues"] == "PROPUESTA B"
    assert "más corto" in x["enLaTira"] and "PROPUESTA" not in x["enLaTira"]
