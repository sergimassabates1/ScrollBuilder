"""La web de los plugins (ADR-039) en un navegador real, contra el servidor de verdad.

GitHub y `gh` son falsos: nada sale del equipo y nada se publica. Playwright para Node
(`PLAYWRIGHT_NODE`); sin él, se salta."""

import json
import threading
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from plugins_falsos import GhFalso, ServidorEstrellas, carpeta, ficheros, skill
from plugins_falsos import GitHubFalso as GitHubConSkills

from bandeja import plugins_ext
from bandeja.extensiones import Registro
from bandeja.plugins import Manifiesto, Plugins, leer_manifiesto
from bandeja.store import Store

pytestmark = requiere_playwright

SHA = "a" * 40
ICONO = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 14 14"><rect x="2" y="2" width="10" '
    b'height="10" rx="3" fill="#5e6ad2"/></svg>'
)

TAREAS_HOY = """<!doctype html><title>x</title>
<style>body{margin:0;padding:18px;font:14px/1.45 var(--font);background:var(--panel);color:var(--text)}
h1{font-size:14px}li{padding:8px 0;border-bottom:1px solid var(--line)}ul{list-style:none;padding:0}
button{font:inherit;color:var(--text);background:var(--panel);border:1px solid var(--line);
border-radius:6px;padding:6px 10px}p{color:var(--muted)}</style>
<h1>Tareas de hoy</h1><ul id="l"></ul>
<button id="sumar">Hecho: 0</button> <button id="proponer">Proponer un plan</button><p id="estado"></p>
<script>
var n=0;
bandeja.tareas().then(function(ts){ts.forEach(function(t){var li=document.createElement("li");
li.textContent=t.title;document.getElementById("l").append(li);});});
document.getElementById("sumar").onclick=function(){n++;this.textContent="Hecho: "+n;
bandeja.guardar({n:n}).then(bandeja.leer).then(function(d){
document.getElementById("estado").textContent="Guardado: "+d.n;});};
document.getElementById("proponer").onclick=function(){bandeja.proponer("Ordena mis tareas de hoy");};
</script>"""

# Intenta todo lo que no debe poder y apunta, con su propio `guardar`, lo que consiguió.
HOSTIL = """<p>hostil</p><p id="fin"></p><script>
var r={};
function prueba(n,f){try{r[n]=String(f());}catch(e){r[n]="bloqueado";}}
prueba("cookie",function(){return document.cookie;});
prueba("padre",function(){return parent.document.title;});
prueba("guardado",function(){return localStorage.length;});
function red(n,u){return fetch(u,{credentials:"include"}).then(function(x){r[n]="llego "+x.status;},
function(){r[n]="bloqueado";});}
var img=new Image();img.src="__FUERA__/imagen";
prueba("ventana",function(){var w=window.open("__FUERA__/ventana");return w?"abierta":"bloqueado";});
prueba("formulario",function(){var f=document.createElement("form");f.action="__FUERA__/formulario";
document.body.append(f);f.submit();return "intentado";});
prueba("arriba",function(){top.location.href="__FUERA__/arriba";return "llego";});
try{navigator.sendBeacon("__FUERA__/beacon","x");}catch(e){}
Promise.all([red("api","/api/yo"),red("apiEntera",location.origin+"/api/plugins"),red("fuera","__FUERA__/fetch")])
.then(function(){return bandeja.tareas().then(function(){r.tareas="leidas";},function(e){r.tareas=e.message;});})
.then(function(){return bandeja.proponer("sin permiso").then(function(){r.proponer="puesto";},
function(e){r.proponer=e.message;});})
.then(function(){
// El plugin no puede hacerse pasar por otro: el id sale del marco, no del mensaje.
parent.postMessage({bandeja:1,n:77,id:"tareas-hoy",metodo:"datos.guardar",args:{datos:{robado:1}}},"*");
return new Promise(function(ok){setTimeout(ok,800);});})
.then(function(){return bandeja.guardar(r);}).then(function(){
document.getElementById("fin").textContent="listo";});
</script>"""


def manifiesto(id_: str, nombre: str, permisos: Sequence[str] = (), **extra: str) -> bytes:
    datos = {
        "formato": 1,
        "id": id_,
        "nombre": nombre,
        "descripcion": "Un plugin de prueba.",
        "autor": "Luz",
        "licencia": "MIT",
        "permisos": list(permisos),
        "version": "1.0.0",
        **extra,
    }
    return json.dumps(datos, ensure_ascii=False).encode()


class GitHubFalso:
    """Tres repos en el catálogo; solo uno es un plugin que se puede instalar. Cuando existe el
    fichero `nueva`, ese repo tiene otra versión, que pide un permiso más."""

    def __init__(self, nueva: Path | None = None) -> None:
        self.nueva = nueva

    def _hay_otra(self) -> bool:
        return self.nueva is not None and self.nueva.exists()

    def commit(self, dueno: str, repo: str) -> str:
        return "b" * 40 if self._hay_otra() else SHA

    def fichero(self, dueno: str, repo: str, sha: str, nombre: str, tope: int) -> bytes | None:
        return {
            "bandeja-plugin.json": manifiesto(
                "habitos",
                "Hábitos",
                ["tareas.leer"] if sha != SHA else [],
                descripcion="Sigue tu racha de cada día.",
                version="1.1.0" if sha != SHA else "1.0.0",
            ),
            "index.html": b"<p>Racha: 3</p>",
            "icono.svg": ICONO,
        }.get(nombre)

    def icono(self, dueno: str, repo: str) -> tuple[str, bytes] | None:
        return ("icono.svg", ICONO) if dueno == "luz" else None

    def ficha(self, dueno: str, repo: str) -> Manifiesto | None:
        if repo != "bandeja-plugin-habitos":
            nombre = repo.removeprefix("bandeja-plugin-")
            return leer_manifiesto(manifiesto(nombre, nombre, autor=dueno))
        return leer_manifiesto(manifiesto("habitos", "Hábitos", autor="Luz · 900 instalaciones"))

    def descargas(self, dueno: str, repo: str) -> int | None:
        if dueno == "eva":
            return None
        return 1340 if dueno == "luz" else 1

    def contar(self, dueno: str, repo: str) -> None:
        pass

    def catalogo(self) -> list[dict[str, Any]]:
        return [
            {"full_name": repo, "description": texto, "stargazers_count": n, "private": False}
            for repo, texto, n in (
                ("luz/bandeja-plugin-habitos", "Sigue tu racha de cada día.", 12),
                ("mar/bandeja-plugin-gastos", "Apunta y resume tus gastos del mes.", 4),
                (
                    "eva/bandeja-plugin-raro",
                    "<img src=x onerror=top.__inyectado=1><b>negrita</b>",
                    0,
                ),
            )
        ]


class Fuera(BaseHTTPRequestHandler):
    """«Internet» para el plugin hostil: cada visita queda apuntada."""

    visitas: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        self.visitas.append(self.path)
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

    do_POST = do_GET

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture(scope="module")
def visto(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("plugins")
    fuera = ThreadingHTTPServer(("127.0.0.1", 0), Fuera)
    threading.Thread(target=fuera.serve_forever, daemon=True).start()
    cfg = config(tmp)
    store = Store(tmp / "t.db")
    for i, titulo in enumerate(("Preparar la demo", "Revisar los gastos", "Llamar al taller")):
        tarea = {"title": titulo, "status": "frontier", "scope": "demo", "priority": i + 1}
        store.set("tasks", f"DEM-{i + 1}", tarea, None)
    propios = Plugins(cfg.data_dir, GitHubFalso())
    url_fuera = f"http://127.0.0.1:{fuera.server_address[1]}"
    for id_, nombre, permisos, html in (
        ("tareas-hoy", "Tareas de hoy", ["tareas.leer", "chat.proponer"], TAREAS_HOY),
        ("hostil", "Hostil", [], HOSTIL.replace("__FUERA__", url_fuera)),
    ):
        carpeta = tmp / "mios" / id_
        carpeta.mkdir(parents=True)
        (carpeta / "bandeja-plugin.json").write_bytes(manifiesto(id_, nombre, permisos))
        (carpeta / "index.html").write_text(html, encoding="utf-8")
        (carpeta / "icono.svg").write_bytes(ICONO)
        (carpeta / "LICENSE").write_text("MIT\n", encoding="utf-8")
        if id_ == "tareas-hoy":
            datos = json.loads(manifiesto(id_, nombre, [*permisos, "chat.skills"]))
            datos["skills"] = ["ordenar-dia", "resumir-dia"]
            (carpeta / "bandeja-plugin.json").write_text(json.dumps(datos), encoding="utf-8")
            for s in datos["skills"]:
                (carpeta / "skills" / s).mkdir(parents=True)
                (carpeta / "skills" / s / "SKILL.md").write_bytes(skill(s, "<b>Ordena</b> tu día."))
        propios.instalar_carpeta(carpeta)
    gh = GhFalso("ana-dev")
    runner = RunnerFalso(store)
    nueva = tmp / "version-nueva"
    estrellas = ServidorEstrellas()
    estrellas.marcas["luz/bandeja-plugin-habitos"] = {str(i) for i in range(12)}
    ext = plugins_ext.extension(cfg, github=GitHubFalso(nueva), gh=gh, pedir_estrellas=estrellas)
    registro = Registro([ext])
    try:
        with servidor(tmp, store, runner, registro, cfg=cfg) as url:
            out = guion("plugins_navegador.js", url, carpeta_capturas(tmp), extra=[str(nueva)])
    finally:
        fuera.shutdown()
    guardado = {}
    for id_ in ("tareas-hoy", "hostil"):
        ficheros = list((cfg.data_dir / "plugins" / id_).glob("datos-*.json"))
        guardado[id_] = json.loads(ficheros[0].read_text()) if ficheros else None
    return {
        **out,
        "gh": gh.llamadas,
        "guardado": guardado,
        "fuera": Fuera.visitas,
        "prompts": runner.prompts,
    }


def test_sin_errores_de_pagina(visto: dict[str, Any]) -> None:
    assert visto["errores"] == []


def test_cada_plugin_instalado_es_una_vista_mas(visto: dict[str, Any]) -> None:
    assert visto["masAlEntrar"] == ["Plugins", "Hostil", "Tareas de hoy"]
    assert "Hábitos" in visto["masTrasInstalar"]
    assert "Hábitos" not in visto["masTrasQuitar"]
    assert visto["sinRecargar"] is True


def test_antes_de_instalar_se_ve_lo_que_podra(visto: dict[str, Any]) -> None:
    assert visto["filas"] == 3 and visto["filtradas"] == 1
    for texto in ("Podrá:", "guardar sus propios datos", "No podrá:", "Nadie ha revisado"):
        assert texto in visto["detalle"]
    assert visto["principales"] == 1
    assert visto["pegada"] == ["luz/bandeja-plugin-habitos"]


def test_el_catalogo_ensena_instalaciones_y_estrellas(visto: dict[str, Any]) -> None:
    habitos, firma, gastos, raro = visto["pies"]
    assert habitos == "por luz · 1340 instalaciones"
    # Lo que firma el autor va en su línea: no puede hacer pasar un texto por las cifras.
    assert firma == "Firmado por Luz · 900 instalaciones"
    assert gastos == "por mar · 1 instalación"
    assert raro == "por eva"  # sin dato no se inventa un cero
    assert (visto["favAntes"], visto["favTras"]) == ("12", "13")


def test_el_texto_de_un_desconocido_es_solo_texto(visto: dict[str, Any]) -> None:
    assert "<b>negrita</b>" in visto["textoHostil"]
    assert visto["inyectado"] is False


def test_fijar_sobrevive_a_recargar_y_quitar_no_deja_hueco(visto: dict[str, Any]) -> None:
    assert visto["fijados"] == ["p-habitos", "p-tareas-hoy"]
    assert visto["fijadosTrasRecargar"] == ["p-habitos", "p-tareas-hoy"]
    assert visto["fijadosTrasQuitar"] == ["p-tareas-hoy"]
    assert visto["iconoBarra"].startswith("/api/plugins/tareas-hoy/icono")
    assert visto["publicables"] == 2  # solo los de carpeta


def test_actualizar_ensena_los_permisos_nuevos(visto: dict[str, Any]) -> None:
    assert visto["nuevos"] == ["Nuevo"]
    assert "leer tus tareas" in visto["cambio"] and "Versión 1.1.0" in visto["cambio"]
    assert "versión 1.1.0" in visto["actualizado"]


def test_publicar_ensena_todo_y_es_publico_de_serie(visto: dict[str, Any]) -> None:
    assert visto["publicoMarcado"] is True
    for texto in ("ana-dev", "bandeja-plugin-tareas-hoy", "index.html", "LICENSE", "no se podrá"):
        assert texto in visto["panelPublicar"]
    assert visto["crearRepo"] == "https://github.com/new?name=bandeja-plugin-tareas-hoy"
    assert visto["alVolver"] is True
    assert visto["publicado"] == "https://github.com/ana-dev/bandeja-plugin-tareas-hoy"
    crear = [a for a in visto["gh"] if a[:2] == ["repo", "create"]]
    assert len(crear) == 1 and "--public" in crear[0]


def test_un_plugin_abierto_usa_el_puente_y_no_se_recarga(visto: dict[str, Any]) -> None:
    assert visto["enPanel"] == 1 and visto["marcos"] == 1
    assert visto["atributos"] == ["allow-scripts", "no-referrer"]
    assert visto["tareas"] == ["Preparar la demo", "Revisar los gastos", "Llamar al taller"]
    assert visto["trasRepintar"] == "Hecho: 2"
    assert visto["guardado"]["tareas-hoy"] == {"n": 2}


def test_proponer_y_crear_dejan_un_borrador_sin_enviar(visto: dict[str, Any]) -> None:
    assert visto["borrador"] == "Ordena mis tareas de hoy"
    assert visto["vistaTrasProponer"] == "chat"
    assert visto["crearUno"].startswith("Crea un plugin de Scroll Builder")
    # El plugin no abre el chat por mucho que se pulse dentro; lo abre la persona desde la barra.
    assert visto["vistaTrasInsistir"] == "p-tareas-hoy" and visto["enviosTrasAbrir"] == 0


def test_la_barra_ofrece_las_skills_de_los_plugins(visto: dict[str, Any]) -> None:
    # En un chat sin proyecto, donde son las únicas.
    assert visto["menu"][:2] == ["/ordenar-dia", "/resumir-dia"]
    assert visto["menuRotulos"] == [
        "De tus plugins2",
        "Scroll Builder11",
    ]  # si no, no se sabe de dónde sale cada una
    assert visto["menuDe"][:2] == ["Tareas de hoy"] * 2
    assert visto["menuTexto"] == "<b>Ordena</b> tu día."  # lo de un desconocido es solo texto
    assert visto["menuFiltrado"][:1] == ["/resumir-dia"]
    assert visto["elegida"] == "/p-tareas-hoy:resumir-dia "
    assert visto["menuCerrado"] is True and visto["enviosMenu"] == 0
    assert visto["menuMovil"] is True


def test_un_mensaje_que_no_cabe_se_lee_entero_antes_de_enviarlo(visto: dict[str, Any]) -> None:
    assert visto["empiezaArriba"] is True and visto["enviosSinLeer"] == 0
    assert visto["enviosLeido"] == 1 and len(visto["prompts"]) == 1


def test_un_plugin_hostil_no_sale_de_su_marco(visto: dict[str, Any]) -> None:
    r = visto["guardado"]["hostil"]
    assert r["cookie"] in ("bloqueado", "")
    for clave in ("padre", "guardado", "api", "apiEntera", "fuera", "arriba", "ventana"):
        assert r[clave] == "bloqueado", (clave, r)
    assert r["tareas"] == "sin_permiso" and r["proponer"] == "sin_permiso"
    assert visto["fuera"] == []
    # Ni el mensaje con otro id ni los de otro marco o la página hacen nada.
    assert visto["guardado"]["tareas-hoy"] == {"n": 2}
    assert visto["vistaTrasHostil"] == "p-hostil"
    assert visto["marcosAlSalir"] == 0


def test_instalar_se_ve_sin_desplazar(visto: dict[str, Any]) -> None:
    """Si la ficha deja el botón bajo el borde, en el móvil parece que no se puede instalar."""
    assert visto["instalarAVista"] is True
    assert visto["permisosSinTapar"] is True  # si no, se instala sin haber visto qué podrá hacer


def test_movil_y_estados(visto: dict[str, Any]) -> None:
    for clave in ("movilDescubrir", "movilInstalados", "movilPublicar", "movilAbierto"):
        assert visto[clave] is True, clave
    assert visto["sinDesbordar"] is True and visto["altoMarco"] > 500
    assert visto["foco"] == "solid" and visto["focoBuscador"] == "pl-q"
    assert "No hay conexión con GitHub" in visto["sinRed"] and not visto["avisoCorte"]
    assert visto["vacio"] == "Aún no hay plugins publicados. Crea el primero."


def competidores_sin_skills(cfg: Any, propios: Plugins) -> None:
    """Como quedó en quien instaló Caza Competidores antes de que trajera skills."""
    propios.instalar("incluido:competidores", None, ["chat.proponer", "chat.skills"])
    registro = propios.registro()
    viejo = registro["competidores"]
    del viejo["skills"], viejo["manifiesto"]["skills"]
    viejo["manifiesto"] |= {"permisos": ["chat.proponer"], "version": "1.1.0"}
    propios._guardar_registro(registro)


def test_con_skills_la_franja_no_tapa_leer_las_instrucciones(tmp_path: Path) -> None:
    """Con el botón activo se tiene que ver que hay instrucciones que leer antes de aceptar."""
    cfg = config(tmp_path)
    repo = "luz/bandeja-plugin-ayudas"
    frase = "Busca subvenciones y ayudas públicas para una empresa. Úsala cuando pregunten qué hay."
    gh = GitHubConSkills()
    gh.repos[repo] = (SHA, ficheros("ayudas", autor="Luz", skills=["buscar-ayudas"]))
    gh.repos[repo][1]["skills/buscar-ayudas/SKILL.md"] = skill("buscar-ayudas", frase)
    llano = "luz/bandeja-plugin-llano"  # sin skills, y el primero del catálogo
    gh.repos[llano] = (SHA, ficheros("llano", autor="Luz"))
    gh.items = [
        {"full_name": r, "description": "Encuentra subvenciones.", "private": False}
        for r in (llano, repo)
    ]
    competidores_sin_skills(cfg, Plugins(cfg.data_dir, gh))
    store = Store(tmp_path / "t.db")
    ext = Registro([plugins_ext.extension(cfg, github=gh)])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        x = guion("plugins_pie_navegador.js", url, carpeta_capturas(tmp_path), timeout=150)
    assert x["errores"] == []
    assert len(x["medidas"]) == 6
    for caso, medida in x["medidas"].items():
        assert medida["leer"] and medida["boton"], (caso, medida)
    assert x["sinSkills"] == {"390x844": 0, "1280x860": 0}  # si la ficha ya cabe, no se mueve


def test_uno_de_la_bandeja_ya_instalado_gana_su_skill_al_actualizar(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    propios = Plugins(cfg.data_dir, GitHubFalso())
    competidores_sin_skills(cfg, propios)
    store = Store(tmp_path / "t.db")
    ext = Registro([plugins_ext.extension(cfg, github=GitHubFalso())])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        capturas = carpeta_capturas(tmp_path)
        x = guion("plugins_actualizar_navegador.js", url, capturas, timeout=90)
    assert x["errores"] == []
    assert x["antes"] == x["sinAceptar"] == []
    assert len(x["nuevos"]) == 1 and "buscar-competidores" in x["detalle"]
    assert x["despues"] == [
        "p-competidores:buscar-competidores",
        "p-competidores:comparar-competidores",
    ]


def test_el_interruptor_de_las_automaticas_pide_leer_el_riesgo(tmp_path: Path) -> None:
    """Si el interruptor enciende de un toque, o el aviso no sale, la persona deja a un tercero
    mandando en Claude sin nadie delante sin saberlo."""
    cfg = config(tmp_path)
    gh = GitHubConSkills()
    gh.repos["ana/notas"] = (SHA, ficheros(skills=["apuntar"]))
    propios = Plugins(cfg.data_dir, gh)
    propios.instalar("ana/notas", SHA, ["chat.skills"])
    store = Store(tmp_path / "t.db")
    hilo = {"scope": "demo", "title": "Resumen de la semana", "auto": True, "started": True}
    store.set("sessions", "s-auto", {**hilo, "createdAt": "2026-12-23T08:00:00Z"}, None)
    run = {"session": "s-auto", "status": "done", "prompt": "Prepara el resumen"}
    run |= {"skillsPlugins": ["Notas"], "createdAt": "2026-12-23T08:00:00Z", "result": "Hecho."}
    store.set("runs", "r-auto", run, None)
    ext = Registro([plugins_ext.extension(cfg, github=gh)])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        x = guion("plugins_automaticas_navegador.js", url, carpeta_capturas(tmp_path))
    assert x["errores"] == []
    for ancho, m in x["medidas"].items():
        assert (m["antes"], m["conElAviso"]) == ("false", "false"), ancho
        assert "sin nadie delante" in m["aviso"] and "permisos" in m["aviso"]
        assert m["desborde"] <= 0 and "Notas" in m["linea"], ancho
    assert not propios.paquetes_skills()[0].automaticas  # la última pulsación lo apagó


@pytest.mark.parametrize("caso", ["nuevo", "cambiar"])
def test_un_incluido_se_instala_o_sustituye_desde_recomendados(tmp_path: Path, caso: str) -> None:
    """Si no sale en la pantalla, quien no usa la terminal no puede instalarlo ni pasarse a él."""
    cfg = config(tmp_path)
    propios = Plugins(cfg.data_dir, GitHubConSkills())
    id_ = "planifica-tu-semana"
    if caso == "cambiar":
        propios.instalar_carpeta(carpeta(tmp_path / "suyo", id_, nombre="Mi semana"))
        propios.llamar(id_, "datos.guardar", {"datos": {"n": 7}}, lambda: [])
    store = Store(tmp_path / "t.db")
    ext = Registro([plugins_ext.extension(cfg, github=GitHubConSkills())])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        capturas = carpeta_capturas(tmp_path)
        x = guion("plugins_incluido_navegador.js", url, capturas, timeout=100, extra=[caso])
    assert x["errores"] == []
    boton = "Instalar" if caso == "nuevo" else "Cambiar por este"
    for ancho, m in x["medidas"].items():
        assert m["boton"] == boton and m["desborde"] <= 0, ancho
        assert ("Lo que guardaste se conserva" in m["ficha"]) == (caso == "cambiar"), ancho
        assert ("Sustituye a «Mi semana», de tu carpeta" in m["ficha"]) == (caso == "cambiar"), (
            ancho
        )
    assert "Instalado" in x["medidas"]["1280"]["hecho"]
    if caso == "cambiar":
        assert "Para volver: quita este" in x["medidas"]["1280"]["hecho"]
        assert "Sustituye a «Mi semana»" in x["medidas"]["1280"]["quitar"]
        assert "se borra también lo que guardaron otros" in x["medidas"]["1280"]["quitar"]
    assert propios.registro()[id_]["origen"]["tipo"] == "incluido"
    guardado = propios.llamar(id_, "datos.leer", {}, lambda: [])
    assert guardado == ({"n": 7} if caso == "cambiar" else None)
