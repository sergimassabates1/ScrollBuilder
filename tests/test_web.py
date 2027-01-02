"""La web de la bandeja: ficheros, API que llama, textos y vistas de extensión.

Casi todo se comprueba leyendo los JS; lo que se ejecuta (el registro de vistas de extensión, el
menú de tablero.js) va por Node con un DOM de mentira (fixtures/*.mjs).
"""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from starlette.routing import Route
from starlette.testclient import TestClient

from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Extension, Registro, Vista
from bandeja.store import Store

WEB = Path(__file__).resolve().parents[1] / "src" / "bandeja" / "web"
FIX = Path(__file__).parent / "fixtures"
JS = sorted(WEB.glob("*.js"))
NODE = shutil.which("node")
# Las vistas que la web pinta por su cuenta (VISTAS_NUCLEO de extensiones.py), en el orden del menú.
VISTAS_NUCLEO = [
    "bandeja",
    "chat",
    "ajustes",
    "silla",
    "directo",
    "empresas",
    "roles",
    "todas",
]
# Siguen existiendo y reservan su id, pero ya no salen en el menú.
VISTAS_OCULTAS = {"silla", "empresas", "roles"}
# Lo que `window.BandejaExt` da a las extensiones, en orden alfabético: ni una función más sin su test.
API_EXT = [
    "abrirConversacion",
    "abrirPrimero",
    "abrirSesion",
    "abrirTarea",
    "alCambiarVista",
    "alEntrar",
    "alias",
    "anadirVista",
    "api",
    "apiSeguro",
    "aviso",
    "avisoBreve",
    "bandeja",
    "borrador",
    "borradorPlugin",
    "cadaSeccion",
    "cargarBandeja",
    "colorCss",
    "colorScope",
    "controlDeCarta",
    "controlPregunta",
    "ctxBandeja",
    "deAviso",
    "enCola",
    "enMarcha",
    "enfocarTarjeta",
    "entranSolas",
    "escribiendo",
    "esperar",
    "esperarEnvios",
    "etiquetaEspacio",
    "h",
    "hablarDe",
    "hablarDeTarea",
    "hace",
    "hayControlPregunta",
    "irA",
    "itemBandeja",
    "logoScope",
    "nombreScope",
    "pendientes",
    "pendientesFuera",
    "persona",
    "poner",
    "ponerNumero",
    "primerPaso",
    "procesos",
    "pulso",
    "punto",
    "quitarVista",
    "recargarTareas",
    "recuperado",
    "repintar",
    "repintarBandeja",
    "repintarPrimeros",
    "resumen",
    "seccion",
    "seguirPrimeros",
    "sinSalir",
    "tarea",
    "tarjetaPregunta",
    "tarjetaVisual",
    "valorador",
    "vista",
]
# Lo que dejó de ser del núcleo: ninguna vista ni llamada a la API de esto en la web.
FUERA = ("demo", "autonomia", "integraciones", "aprendizajes", "personas", "ecosistema", "finanzas")


def _cliente(
    tmp_path: Path, registro: Registro | None = None, static_dir: Path = WEB
) -> TestClient:
    auth_path = tmp_path / "auth.json"
    crear_usuario(auth_path, "ana", "una-contrasena-larga")
    cfg = Config.model_validate({"data_dir": tmp_path, "auth_path": auth_path})
    app = crear_app(
        Store(tmp_path / "t.db"),
        None,  # type: ignore[arg-type]
        Auth(auth_path),
        cfg,
        static_dir=static_dir,
        usuario="ana",
        registro=registro,
    )
    return TestClient(app, base_url="https://localhost")


def _entrar(c: TestClient) -> None:
    r = c.post("/login", json={"usuario": "ana", "password": "una-contrasena-larga"})
    assert r.is_success


def _todo_el_js() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in JS)


def test_index_movil_e_instalable(tmp_path: Path) -> None:
    r = _cliente(tmp_path).get("/")
    assert r.status_code == 200
    assert '<meta name="viewport"' in r.text
    assert 'rel="manifest"' in r.text
    assert "/static/app.js?v=" in r.text
    assert "/static/tablero.js?v=" in r.text
    assert "/static/styles.css?v=" in r.text


def test_index_enlaza_ficheros_que_existen(tmp_path: Path) -> None:
    c = _cliente(tmp_path)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    enlaces = re.findall(r'(?:src|href)="(/static/[^"]+)"', c.get("/").text)
    assert len(enlaces) >= 5
    for enlace in enlaces:
        assert (WEB / enlace.removeprefix("/static/").split("?")[0]).is_file(), enlace
        assert c.get(enlace).status_code == 200, enlace
    # app.js (bandeja y chat) va antes que tablero.js, que lo usa.
    assert (
        html.index("/static/dictado-puro.js")  # app.js lo usa al cargar
        < html.index("/static/cola-envio.js")  # app.js también
        < html.index("/static/voz-continua.js")  # y la conexión del texto en vivo
        < html.index("/static/app.js")
        < html.index("/static/llevar.js")  # usa SBN, que lo pone app.js
        < html.index("/static/carrusel.js")  # preguntas.js y app.js lo usan al pintar
        < html.index("/static/preguntas.js")
        < html.index("/static/visuales.js")
        < html.index("/static/ajustes-modelos.js")
        < html.index("/static/movil.js")  # ajustes-acceso.js lo pinta
        < html.index("/static/ajustes-acceso.js")
        < html.index("/static/ajustes-permisos.js")  # cuelga de SBAJ, como los demás
        < html.index("/static/ajustes-brevedad.js")  # también
        < html.index("/static/enlaces.js")
        < html.index("/static/nav-movil.js")  # la barra del móvil: tablero.js la usa
        < html.index("/static/tablero.js")
    )
    # Nada de lo que ya no es del núcleo se carga de la página.
    for nombre in (*FUERA, "uso-grafico", "directo-anillos", "utilidad"):
        assert f"/static/{nombre}" not in html, nombre


def test_estaticos_servidos(tmp_path: Path) -> None:
    c = _cliente(tmp_path)
    for nombre in (
        "app.js",
        "cola-envio.js",
        "dictado-puro.js",
        "voz-continua.js",
        "voz-pcm.js",
        "pasos.js",
        "piezas.js",
        "preguntas.js",
        "visor-puro.js",
        "visuales.js",
        "voz-proveedores.js",
        "ajustes-modelos.js",
        "ajustes-acceso.js",
        "ajustes-permisos.js",
        "ajustes-ci.css",
        "ajustes-ci.js",
        "ajustes-comprobar.js",
        "ajustes-proyecto.css",
        "ajustes-proyecto.js",
        "ajustes-versiones.js",
        "ajustes-brevedad.js",
        "ajustes-carpeta.js",
        "asesor.js",
        "asesor.css",
        "barra.js",
        "carriles.js",
        "carrusel.js",
        "enlaces.js",
        "nav-movil.css",
        "nav-movil.js",
        "pareto.css",
        "pareto.js",
        "primer-herramientas.js",
        "bienvenida.css",
        "bienvenida.js",
        "proyecto-nuevo.css",
        "proyecto-nuevo.js",
        "idioma-movil.css",
        "idioma-movil.js",
        "tablero.js",
        "tip.js",
        "styles.css",
        "suscripciones.js",
        "telemetria.js",
        "actualizaciones.js",
        "manifest.webmanifest",
        "llevar.js",
        "niveles.js",
        "skills.js",
        "movil.html",
        "movil.js",
        "movil-canje.js",
        "icon.svg",
        "icon-180.png",
        "icon-192.png",
        "icon-512.png",
    ):
        assert c.get(f"/static/{nombre}").status_code == 200, nombre


def test_la_web_no_arrastra_ficheros_de_otras_vistas() -> None:
    nombres = {p.name for p in WEB.iterdir()}
    assert nombres == {
        "ajustes-acceso.js",
        "ajustes-ci.css",
        "ajustes-ci.js",
        "cola-publicacion.js",
        "ajustes-comprobar.js",
        "anillos.css",
        "anillos.js",
        "directo-concurrencia.js",
        "directo-hilo.css",
        "directo-hilo.js",
        "directo-vias.css",
        "directo-vias.js",
        "directo-concurrencia.css",
        "ajustes-proyecto.css",
        "ajustes-proyecto.js",
        "ajustes-versiones.js",
        "documento-gestos.js",
        "documento-tema.js",
        "areas.js",
        "errores.js",
        "volver.js",
        "limite.js",
        "estrella.js",
        "directo-automaticas.css",
        "directo-automaticas.js",
        "directo-bloqueos.css",
        "directo-bloqueos.js",
        "directo-pausas.css",
        "directo-pausas.js",
        "directo-humano.css",
        "directo-humano.js",
        "directo-runs.css",
        "directo-runs.js",
        "movil.html",
        "movil.js",
        "movil-canje.js",
        "movimiento.js",
        "niveles.js",
        "novedades.js",
        "llevar.js",
        "skills.js",
        "ajustes-modelos.js",
        "ajustes-permisos.js",
        "ajustes-brevedad.js",
        "ajustes-carpeta.js",
        "asesor.js",
        "asesor.css",
        "barra.js",
        "primer-herramientas.js",
        "bienvenida.css",
        "bienvenida.js",
        "proyecto-nuevo.css",
        "proyecto-nuevo.js",
        "idioma-movil.css",
        "idioma-movil.js",
        "app.js",
        "cache-rapida.js",
        "cancelar.css",
        "cancelar.js",
        "limpieza.css",
        "limpieza.js",
        "carriles.js",
        "carrusel.js",
        "cola-envio.js",
        "coste.js",
        "cuenta.html",
        "cuenta.js",
        "cuenta-vuelta.js",
        "dictado-puro.js",
        "enlaces.js",
        "espacios.js",
        "fonts",
        "icon-180.png",
        "icon-192.png",
        "icon-512.png",
        "icon.svg",
        "index.html",
        "manifest.webmanifest",
        "nav-movil.css",
        "visor-puro.js",
        "nav-movil.js",
        "pareto.css",
        "pareto.js",
        "pasos.js",
        "piezas.js",
        "preguntas.js",
        "reloj.js",
        "styles.css",
        "suscripciones.js",
        "telemetria.js",
        "actualizaciones.js",
        "sw.js",
        "tablero.js",
        "tip.js",
        "visuales.js",
        "voz-continua.js",
        "voz-pcm.js",
        "voz-proveedores.js",
    }


@pytest.mark.skipif(NODE is None, reason="sin node")
@pytest.mark.parametrize("js", JS, ids=lambda p: p.name)
def test_js_parsea(js: Path) -> None:
    r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr


def test_js_solo_llama_rutas_que_existen(tmp_path: Path) -> None:
    app = _cliente(tmp_path).app
    rutas = {r.path for r in app.routes if isinstance(r, Route)}  # type: ignore[attr-defined]
    llamadas = re.findall(r"[`'\"](/(?:api|login|logout)[^`'\"?]*)", _todo_el_js())
    assert llamadas, "la web no llama a la API"
    for llamada in llamadas:
        patron = re.sub(r"/\$\{[^}]+\}", "/{id}", llamada)  # segmento de ruta
        patron = re.sub(r"\$\{[^}]+\}$", "", patron)  # sufijo de query (`${qs()}`)
        assert patron in rutas, f"{llamada} no existe en crear_app"


def test_la_web_no_llama_a_la_api_de_otras_vistas() -> None:
    js = _todo_el_js()
    for ruta in (
        "/api/demo",
        "/api/autonomia",
        "/api/integraciones",
        "/api/aprendizajes",
        "/api/personas",
        "/api/ecosistema",
        "/api/finanzas",
        "/api/reportes",
        "/api/objetivos",
        "/api/orquestador",
        "/api/uso/reparto",
    ):
        assert ruta not in js, ruta
    for palabra in ("PANEL_URL", "SBN_ANILLOS", "hablarDeReporte"):
        assert palabra not in js, palabra


def test_vistas_del_nucleo_en_orden() -> None:
    js = (WEB / "tablero.js").read_text(encoding="utf-8")
    m = re.search(r"const VIEWS_BASE=\[(.*?)\];", js)
    assert m, "no encuentro VIEWS_BASE"
    vistas = re.findall(r'\["([a-z]+)","[^"]+"\]', m.group(1))
    assert vistas == VISTAS_NUCLEO
    # Se entra por el Mazo; si la extensión no lo registra, `boot()` cae a la bandeja.
    assert re.search(r'\|\|"cartas";', js), "la vista por defecto es el Mazo"
    assert re.search(r'view="bandeja"', js), "sin Mazo registrado se entra por la bandeja"
    # El registro del servidor reserva exactamente esos ids.
    from bandeja.extensiones import VISTAS_NUCLEO as DEL_SERVIDOR

    assert set(DEL_SERVIDOR) == set(VISTAS_NUCLEO)


def test_sin_nombres_de_nadie_en_la_web() -> None:
    """La web es genérica: ni el nombre de quien la escribió ni el del proyecto de origen."""
    patron = re.compile(
        "|".join(("ser" + "gi", "mas" + "sabates", "startup" + r"[- ]builder")), re.I
    )
    # La dirección del repo público (fallos y estrella) es lo único que lo lleva.
    url = "https://github.com/ser" + "gimas" + "sabates1/scrollbuilder"
    repo = re.compile(re.escape(url) + r"(?![A-Za-z0-9_-])")
    for p in sorted(WEB.rglob("*")):
        if p.is_file():
            texto = p.read_text(encoding="utf-8", errors="ignore")
            texto = repo.sub("", texto)
            assert not patron.search(texto), p.name


def test_sin_escritura_ni_claude_ai() -> None:
    todo = _todo_el_js() + (WEB / "index.html").read_text(encoding="utf-8")
    assert "window.claude" not in todo
    assert "ArtifactData" not in todo
    assert not re.search(r"canWrite\s*=\s*true", todo)
    assert re.search(r"const canWrite\s*=\s*false", todo)
    for escritura in ("+ Nueva", "Eliminar", 'data-act="del"', 'data-act="set"', "updateTask"):
        assert escritura not in todo, escritura


def test_solo_se_editan_las_tareas_del_usuario() -> None:
    """La ficha edita las tareas del usuario; las de los agentes siguen de solo lectura."""
    js = (WEB / "tablero.js").read_text(encoding="utf-8")
    assert re.search(r"const canEdit=t=>!!t&&\(isMine\(t\)\|\|", js)
    assert 'type==="personal"' in js.split("const canEdit=", 1)[1].split("\n", 1)[0]
    # Toda escritura pasa por editTask, que vuelve a mirar canEdit; nadie llama a la API a mano.
    assert js.count('metodo:"PATCH"') == 1
    assert (
        'if(!canEdit(t)&&!(t&&Object.keys(cambios).join()==="area")) return Promise.resolve(false);'
        in js
    )
    assert "cuerpo:{if_version:VER[id]" in js, "cada cambio lleva la versión que se leyó"
    # La ficha solo pinta controles si la tarea es tuya.
    assert "const ed=canEdit(t);" in js
    assert "${ed?editProps(t):" in js and "${ed?editDesc(t):" in js


def test_textos_clave() -> None:
    js = _todo_el_js()
    for texto in (
        "Nada pendiente. El equipo sigue trabajando.",
        "No se llega a tu PC: puede estar apagado, suspendido o sin Internet.",
        "Demasiados intentos. Prueba en 15 minutos.",
        "Recomendada",
        "Otra…",
        "Tú decides",
        "Posponer a mañana",
        "Algún día",
        "Hablar de esta tarea",
        "Falló",
        "Abrir",
    ):
        assert texto in js, texto


def test_chat_no_pide_marcar_conversaciones_como_vistas() -> None:
    # Una conversación terminada no deja nada pendiente: ni botón, ni contador, ni ruta.
    app = (WEB / "app.js").read_text(encoding="utf-8")
    tablero = (WEB / "tablero.js").read_text(encoding="utf-8")
    for resto in ("como vistas", "sesiones/vistas", "seenAt", "sinVer("):
        assert resto not in app, resto
    assert "terminadas()" not in tablero


def test_bandeja_no_pregunta_minutos() -> None:
    # El usuario no declara su tiempo: lo que se mide es la espera, desde el timeline.
    js = _todo_el_js()
    assert "¿Cuánto te ha llevado?" not in js
    assert "cuerpo.minutos" not in js


def test_css_con_los_tokens_del_tablero() -> None:
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert "--accent:#5e6ad2" in css
    assert '"Inter"' in css
    assert "prefers-color-scheme:dark" in css
    for clase in (".dcard", ".dc-op.rec", "details.tool", ".login-caja", ".c-turnos", ".mo-fila"):
        assert clase in css, clase


def test_app_js_valida_los_colores_que_van_a_css() -> None:
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "--sc:${colorScope(" not in js
    assert "--sc:${colorCss(" in js


def test_ni_cloudflare_ni_el_navegador_guardan_la_web(tmp_path: Path) -> None:
    c = _cliente(tmp_path)
    for ruta in ("/", "/static/app.js", "/static/tablero.js", "/static/styles.css"):
        r = c.get(ruta)
        assert r.status_code == 200, ruta
        assert "no-cache" in r.headers.get("cache-control", ""), ruta
    assert "no-store" in c.get("/api/yo").headers.get("cache-control", "")


def test_interruptor_de_detalle_en_el_chat() -> None:
    """Junto a «Enviar», un toggle «Detalle»: sin él, cada turno resume sus herramientas en una
    línea que se despliega al tocarla. Por defecto, desactivado; se recuerda en localStorage."""
    js = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert '"Detalle"' in js
    assert 'role: "switch"' in js
    # Por defecto desactivado: solo «1» lo activa. Leer y guardar, dentro de try/catch.
    assert re.search(r'try \{[^}]*localStorage\.getItem\("sb\.detalle"\) === "1"', js)
    assert re.search(r'try \{[^}]*localStorage\.setItem\("sb\.detalle"', js)
    assert "t-compacto" in js
    assert "herramientas" in js
    assert ".chat.sin-detalle .turno:not(.abierto) details.tool{display:none}" in css
    assert ".chat:not(.sin-detalle) .t-compacto{display:none}" in css


def test_chat_fija_oculta_elige_modelo_y_pinta_subagentes() -> None:
    """Lista con fijadas y ocultas, modelo en las opciones y tarjeta por subagente que se ve
    aunque «Detalle» esté apagado."""
    js = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    for texto in ('"Fijadas"', '"Ocultas"', '"Modelo"', "Vale desde el siguiente mensaje"):
        assert texto in js, texto
    assert 'metodo: "PATCH"' in js
    assert (
        "{ pinned: !d.pinnedAt }" in js and "{ hidden: true }" in js and "{ hidden: false }" in js
    )
    assert "{ model: m, " in js
    assert 'ev.type === "agent"' in js and "pintarAgente" in js
    assert ".chat.sin-detalle .turno:not(.abierto) .agente details.tool{display:block}" in css
    assert ".agentes{display:grid" in css


def test_lista_por_dia_carga_al_bajar_buscador_y_version() -> None:
    """Grupos por día ordenados por el último mensaje, de 30 en 30, buscador y aviso de
    versión nueva (sin recargar sola: se perdería un borrador)."""
    js = (WEB / "app.js").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    for texto in (
        '"Hoy"',
        '"Ayer"',
        "IntersectionObserver",
        "Buscar en las conversaciones",
        "/api/sesiones/buscar?q=",
        "Hay una versión nueva de Scroll Builder.",
        "lastMessageAt",
    ):
        assert texto in js, texto
    assert "const PAGINA = 30;" in js
    assert '<meta name="bandeja-web" content="">' in html


def test_buscador_no_pierde_el_foco_y_descarta_respuestas_viejas() -> None:
    js = (WEB / "app.js").read_text(encoding="utf-8")
    # El buscador del chat entra en la regla de los campos de escribir (test_repintar_al_escribir_js).
    assert (
        "const SIN_CURSOR" in js
        and '"search"' not in js.split("const SIN_CURSOR")[1].split("\n")[0]
    )
    # Y cualquier cuadro largo con el cursor, estés donde estés (el Mazo): repintar lo sacaría del DOM y cerraría el teclado.
    assert 'a.tagName === "TEXTAREA" && a.isConnected' in js
    # El turno de la búsqueda sube al teclear, no al dispararse el temporizador.
    i, j = js.index("function alEscribirBusqueda"), js.index("tBuscar = setTimeout")
    assert "++nBusqueda" in js[i:j]


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
@pytest.mark.parametrize(
    ("focus", "esperado"),
    [
        ("proy-a", {"ids": ["proy-a"], "b": False, "a": True, "nombres": "Proyecto A"}),
        (
            ["proy-a", "proy-b"],
            {
                "ids": ["proy-a", "proy-b"],
                "b": True,
                "a": True,
                "nombres": "Proyecto A y Proyecto B",
            },
        ),
        (None, {"ids": [], "b": False, "a": False, "nombres": ""}),
    ],
)
def test_foco_admite_varias_empresas(focus: object, esperado: dict[str, object]) -> None:
    # `config/main.focus` puede ser una lista y ninguna de esas empresas sale «en pausa».
    js = (WEB / "tablero.js").read_text(encoding="utf-8")
    assert "focusId(" not in js, "queda una comparación con un único scope en foco"
    inicio = js.index("const focusIds=")
    bloque = js[inicio : js.index("\n", js.index("const focusNames=", inicio))]
    pausa = re.search(r"const isPaused=.*?;\n", js)
    assert pausa
    prog = (
        f"const D={{config:{{main:{{focus:{json.dumps(focus)}}}}},scopes:{{"
        '"proy-a":{id:"proy-a",name:"Proyecto A",type:"company"},'
        '"proy-b":{id:"proy-b",name:"Proyecto B",type:"company"}}};'
        "const cfg=()=>D.config.main||{};"
        f"{bloque}\n{pausa.group(0)}"
        "console.log(JSON.stringify({ids:focusIds(),b:!isPaused(D.scopes['proy-b']),"
        "a:!isPaused(D.scopes['proy-a']),nombres:focusNames()}));"
    )
    r = subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True)
    assert json.loads(r.stdout) == esperado


def test_preguntas_con_botones_en_el_chat_y_en_la_bandeja() -> None:
    # La llamada a mcp__bandeja__preguntar no es una fila de herramienta sino una tarjeta.
    app = (WEB / "app.js").read_text(encoding="utf-8")
    pq = (WEB / "preguntas.js").read_text(encoding="utf-8")
    assert "ev.pregunta && window.SBP" in app  # el hilo pinta la tarjeta, no la fila
    assert "preguntas_chat" in app  # la Bandeja las trae
    assert "respondeA: tool" in app  # contestar = mensaje normal con `respondeA`
    assert "S.chat.respuestas.set(m.respondeA" in app  # el historial la deja respondida al recargar
    for texto in (
        "Claude te pregunta",
        "Enviar",
        "Otra…",
        "Recomendada",
        "Nota opcional",
        "Respondida",
    ):
        assert texto in pq, texto
    assert "Respuestas del usuario:" in pq
    assert "multiSelect" in pq and '"checkbox"' in pq and '"radio"' in pq


def test_la_tarjeta_de_pregunta_se_ve_aunque_el_detalle_este_apagado() -> None:
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert ".pq{" in css
    # Las filas de herramienta se esconden sin «Detalle»; la tarjeta no es una `details.tool`.
    assert ".pq" not in "".join(linea for linea in css.splitlines() if "sin-detalle" in linea)


def test_tarjeta_contestada_desde_otro_sitio_se_marca_respondida() -> None:
    # Contestar desde la Bandeja (con el chat abierto) o desde otro dispositivo (evento
    # `start` del directo) marca la tarjeta; no la deja «Sin responder».
    app = (WEB / "app.js").read_text(encoding="utf-8")
    anadir = app.split("function anadirTurno(m) {", 1)[1].split("class Turno", 1)[0]
    assert anadir.index("m.respondeA") < anadir.index("caducar()")  # primero marca, luego caduca
    assert "respondeA: ev.respondeA" in app and "respuestas: ev.respuestas" in app


def test_atras_del_movil_y_del_navegador_vuelve_a_la_vista_anterior() -> None:
    """Cada vista, ficha y conversación deja su entrada en el historial: el botón atrás del móvil o
    del ratón vuelve a lo anterior en vez de salir de la bandeja. La flecha de volver y «Cerrar» de
    la página usan el mismo atrás (si no, atrás reabriría lo que se acaba de cerrar)."""
    tablero = (WEB / "tablero.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "history.pushState(" in tablero and 'addEventListener("popstate"' in tablero
    set_view = tablero.split("function setView(", 1)[1].split("\n}\n", 1)[0]
    assert "navPush(" in set_view
    for abre in ("function openTaskSheet(", "function openRoleSheet("):
        # De ficha a ficha, se apila: atrás vuelve a la anterior.
        assert "navPush()" in tablero.split(abre, 1)[1].split("\n", 1)[0], abre
    # Cerrar la ficha no borra el historial a mano: lo lleva navPush/navAtras.
    cerrar = tablero.split("function closeSheet(", 1)[1].split("\n", 1)[0]
    assert "history." not in cerrar
    assert 'if(act==="close"){cerrarFicha();return;}' in tablero
    # La flecha de volver del chat en el móvil va atrás; una conversación abierta desde otra vista
    # no deja dos entradas.
    assert "onclick: salirDelHilo" in app and "SBT.volver(cerrarConversacion)" in app
    assert "abrirSesion(propias[0].id, ya)" in app
    assert "conversacion, irAConversacion" in app
    # Atrás con el teclado abierto repinta, y la conversación recién enviada
    # sustituye la entrada «nueva».
    assert "ae.blur()" in tablero.split("function navAplicar(", 1)[1].split("try{", 1)[0]
    enviar = app.split("recordarSesion(r.session.id);", 1)[1].split("\n", 2)[1]
    assert "SBT.nav(true)" in enviar
    assert "S.chat.sesion === id) volverALista();" in app


def test_visuales_en_el_chat_como_tarjeta() -> None:
    # `mcp__bandeja__mostrar` no es una fila de herramienta sino una tarjeta visual, que
    # sale también al recargar (el paso guardado lleva `visual`) y sin «Detalle».
    app = (WEB / "app.js").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert html.index("/static/app.js") < html.index("/static/visuales.js")
    assert html.index("/static/visuales.js") < html.index("/static/tablero.js")
    assert "ev.visual && window.SBV" in app
    assert "visual: p.visual" in app  # el historial guardado la vuelve a pintar
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert ".vis{" in css and ".vis-full{" in css
    assert ".vis" not in "".join(linea for linea in css.splitlines() if "sin-detalle" in linea)
    vis = (WEB / "visuales.js").read_text(encoding="utf-8")
    assert "popstate" in vis and "pushState" in vis  # atrás cierra la pantalla completa
    assert "prefers-reduced-motion" in vis


def test_imaginar_y_preguntas_con_imagen_en_el_chat() -> None:
    """Una tarjeta por imagen de `imaginar` (también al recargar) y una miniatura por
    opción en las preguntas, que se abre a pantalla completa con visuales.js."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    pq = (WEB / "preguntas.js").read_text(encoding="utf-8")
    assert "ev.visuales && window.SBV" in app and "visuales: p.visuales" in app
    assert "pregunta: p.pregunta" in app and "t.pregunta.imagenes(ev.pregunta)" in app
    assert "ev.preguntaFallida" in app
    assert "window.SBV.abrir" in pq and "/api/visuales/${id}" in pq
    assert "ev.stopPropagation()" in pq  # tocar la miniatura no marca la opción
    # Si el proveedor da menos imágenes que las pedidas, las tarjetas de más se quitan
    # (no salen como «No se pudo generar»).
    bloque = app.split("if (t.visuales) {", 1)[1].split("return;", 1)[0]
    assert "c.el.remove()" in bloque


# --- Aviso de la pregunta con imágenes y tareas que esperan al usuario -------------------


def test_bandeja_pone_primero_las_de_elegir_concepto_y_las_recarga_con_las_sesiones() -> None:
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "Number(b2.img) - Number(a.img)" in js  # con imágenes, antes que por antigüedad
    assert 'cols.has("sessions")' in js.split("async function cargarBandeja")[0]
    assert '"Elige concepto"' in js


def test_notificacion_del_navegador_con_permiso_pedido_por_boton() -> None:
    js = (WEB / "app.js").read_text(encoding="utf-8")
    # El permiso se pide tras un toque, nunca al cargar (el primero en la app: test_web_avisos_feed_…).
    assert js.count("Notification.requestPermission") == 1
    boton = js.split("function botonAvisos()")[1].split("\n  }\n")[0]
    assert "encenderAvisos()" in boton and 'addEventListener("click"' in boton
    assert "Avisarme en este navegador" in boton
    assert "new Notification(titulo, opciones)" in js
    assert "`Elige concepto: ${nombre}`" in js
    assert "icon: img ? `/api/visuales/${img}`" in js  # la primera miniatura, de icono
    # Solo si no la está mirando, y lo que ya había al abrir no avisa.
    assert "!document.hidden && nodoB.isConnected" in js
    assert "if (!avisosListos) { avisosListos = true; return; }" in js
    # El título de la pestaña lleva cuántas hay.
    assert "const titulo = n ? `(${n}) ${TITULO}` : TITULO;" in js
    # (con la pestaña oculta sigue mirando la bandeja: test_el_reloj_… más abajo, ejecutándolo)
    # Con permiso y push, el aviso con el móvil bloqueado lo da Web Push: sw.js lo enseña.
    assert 'navigator.serviceWorker.register("/sw.js")' in js and "PushManager" in js
    assert 'api("/api/push/clave")' in js and "/api/push/suscribir" in js


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_el_reloj_mira_la_bandeja_oculto_y_se_para_a_la_vista_y_al_volver_refresca(
    tmp_path: Path,
) -> None:
    """Con la pestaña oculta la bandeja se mira cada 30 s, con permiso de avisos o sin él (el «(2)» del título);
    a la vista no (lo hace el sondeo); y al volver se pide al momento la versión, sin esperar su minuto."""
    yo = {"usuario": "ana", "csrf": "x", "modelos": [], "web": "", "vistas": []}
    ordenes = [
        ["avanzar", 100],
        ["marca", "arranque"],
        ["avanzar", 31_000],
        ["marca", "visible"],  # a la vista: nada de «fondo»
        ["oculta", True],
        ["avanzar", 31_000],
        ["marca", "oculta"],
        ["oculta", False],
        ["marca", "alVolver"],
        ["avanzar", 61_000],
        ["marca", "unMinuto"],
    ]
    con = _app_ext(
        tmp_path, {"yo": yo, "reloj": True, "notificacion": "granted", "ordenes": ordenes}
    )
    assert "/api/bandeja" not in con["visible"]
    assert con["oculta"].count("/api/bandeja") == 1
    # volver a la pestaña revisa la versión ya (con `?desde=`: el núcleo dice qué cambió)
    assert any(u.startswith("/api/yo") for u in con["alVolver"])
    assert any(u.startswith("/api/yo") for u in con["unMinuto"])  # y sigue su ritmo de 60 s
    sin = _app_ext(
        tmp_path, {"yo": yo, "reloj": True, "notificacion": "denied", "ordenes": ordenes}
    )
    assert sin["oculta"].count("/api/bandeja") == 1


def test_tarea_esperando_al_usuario_lleva_su_pastilla_con_enlace() -> None:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "esperando: esperandoDe, abrirSesion" in app
    js = (WEB / "tablero.js").read_text(encoding="utf-8")
    assert "Esperando tu respuesta" in js
    assert js.count("${espTag(t)}") == 2  # fila y tarjeta del Directo
    assert "${espBlock(t)}" in js  # ficha
    assert 'if(act==="verconv"){e.stopPropagation();SBN.abrirSesion(id);return;}' in js
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert ".tag.esp{" in css and ".espbox{" in css


def test_la_bandeja_marca_la_espera_larga() -> None:
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "const ESPERA_LARGA = 3;" in js
    assert "`esperando desde hace ${dias} días`" in js
    assert "textoEspera(it.diasEsperando)" in js
    assert "return e && e.session ? e : null;" in js  # {session, desde, dias}


# --- vistas de extensión ----------------------------------------------------------------------


def _doc(i: str, d: dict[str, Any]) -> dict[str, Any]:
    return {"id": i, "version": 1, "data": d}


def _datos_minimos(vistas: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "scopes": [_doc("proy-a", {"name": "Proyecto A", "type": "company", "color": "#ef8a3c"})],
        "roles": [],
        "goals": [],
        "config": [],
        "gpu": [],
        "tasks": [_doc("A-1", {"title": "una", "scope": "proy-a", "status": "frontier"})],
        "vistas": vistas,
    }


def _tablero(tmp_path: Path, vistas: list[dict[str, Any]]) -> dict[str, Any]:
    ruta = tmp_path / "datos.json"
    ruta.write_text(json.dumps(_datos_minimos(vistas)), encoding="utf-8")
    r = subprocess.run(
        [str(NODE), str(FIX / "tablero_render.mjs"), str(WEB / "tablero.js"), str(ruta)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)  # type: ignore[no-any-return]


def _en_mas(out: dict[str, Any]) -> set[str]:
    """Las vistas que salen en el buscador de «Más»."""
    return set(re.findall(r'data-view="([a-z0-9_-]+)"', out["mas"]))


def _app_ext(tmp_path: Path, escenario: dict[str, Any]) -> dict[str, Any]:
    ruta = tmp_path / "escenario.json"
    ruta.write_text(json.dumps(escenario), encoding="utf-8")
    r = subprocess.run(
        [str(NODE), str(FIX / "app_ext_render.mjs"), str(WEB / "app.js"), str(ruta)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)  # type: ignore[no-any-return]


def _vista(id_: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": id_,
        "nombre": id_.capitalize(),
        "script": f"/ext/e/{id_}.js",
        "css": [f"/ext/e/{id_}.css"],
        "grupo": "principal",
        "icono": None,
        "extension": "e",
        **extra,
    }


def _registra(id_: str) -> str:
    return (
        f"BandejaExt.vista({id_!r}, {{"
        f"montar(donde) {{ __log.push('montar {id_} ' + (donde && donde.tag)); }},"
        f"cambios(lista) {{ __log.push('cambios {id_} ' + JSON.stringify(lista)); }},"
        f"refrescar() {{ __log.push('refrescar {id_}'); }} }});"
    )


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_sin_vistas_de_extension_no_hay_pestanas_de_otras_vistas(tmp_path: Path) -> None:
    out = _tablero(tmp_path, [])
    menu = out["menu"]
    pestanas = re.findall(r'data-view="([a-z0-9_-]+)"', menu)
    # `todas` ya no sale en la barra del móvil (Mazo/Bandeja, Chat, En directo, Más): va dentro de «Más».
    assert set(pestanas) == set(VISTAS_NUCLEO) - VISTAS_OCULTAS - {"todas"}
    for nombre in (*FUERA, "reportes", "entregables", "objetivos"):
        assert f'data-view="{nombre}"' not in menu, nombre
    assert "Panel de empresas" not in menu
    # Solo se monta la que está abierta (la bandeja): ninguna vista de fuera del núcleo.
    assert {m["vista"] for m in out["montajes"]} <= {"bandeja"}


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_el_menu_pinta_las_vistas_registradas_y_montar_las_llama(tmp_path: Path) -> None:
    vistas = [
        {"id": "extra", "nombre": "Extra", "grupo": "principal", "icono": ""},
        {"id": "otra", "nombre": "Otra cosa", "grupo": "mas", "icono": ""},
    ]
    out = _tablero(tmp_path, vistas)
    menu = out["menu"]
    # Ninguna sale en la barra por existir: se encuentran en el buscador de «Más».
    assert 'data-view="extra"' not in menu and 'data-view="otra"' not in menu
    assert _en_mas(out) >= {"extra", "otra"}
    # Con `fijada`, sale en la barra, detrás de los destinos de siempre.
    menu = _tablero(tmp_path, [{**vistas[0], "fijada": True}, vistas[1]])["menu"]
    orden = re.findall(r'<button class="nav-i[^"]*" data-view="([a-z0-9_-]+)"', menu)
    assert orden[-1] == "extra" and orden.index("directo") < orden.index("extra")
    assert 'data-view="otra"' not in menu
    # Al abrirlas, tablero.js monta su hueco y deja el trabajo a la vista registrada.
    montadas = {m["vista"] for m in out["montajes"]}
    assert {"extra", "otra"} <= montadas
    assert all(m["conDonde"] for m in out["montajes"] if m["vista"] in ("extra", "otra"))
    assert "montaje" in out["vistas"]["extra"] and "montado-extra" in out["vistas"]["extra"]
    # La abierta a pantalla completa se ve en la barra aunque no esté fijada.
    assert 'class="nav-i on" data-view="otra"' in out["vistas"]["otra"]
    # Y una vista del núcleo con una de extensión registrada no cambia.
    assert "montado-silla" not in out["vistas"]["silla"]


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_despues_coloca_una_vista_tras_otra_de_extension(tmp_path: Path) -> None:
    """`despues` también vale con otra vista de extensión (Aprendizajes tras el Mazo), aunque
    la que apunta llegue antes en la lista; si apunta a una que no existe, queda al final."""
    vistas = [
        {
            "id": "aprendizajes",
            "nombre": "Aprendizajes",
            "grupo": "principal",
            "icono": "",
            "despues": "cartas",
        },
        {"id": "objetivos", "nombre": "Objetivos", "grupo": "principal", "icono": ""},
        {"id": "suelta", "nombre": "Suelta", "grupo": "principal", "icono": "", "despues": "nadie"},
        {"id": "cartas", "nombre": "Mazo", "grupo": "principal", "icono": "", "despues": "bandeja"},
    ]
    out = _tablero(tmp_path, vistas)
    # Con Mazo, la Bandeja no sale en el escritorio.
    barra = re.findall(r'<button class="nav-i[^"]*" data-view="([a-z0-9_-]+)"', out["menu"])
    assert barra == ["cartas", "chat", "directo"]
    orden = re.findall(r'class="mas-fila[^"]*"[^>]*data-view="([a-z0-9_-]+)"', out["mas"])
    assert "bandeja" not in orden
    assert orden.index("objetivos") < orden.index("suelta")
    assert orden.count("aprendizajes") == 1


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_el_icono_de_una_vista_solo_se_pinta_si_es_un_svg_seguro(tmp_path: Path) -> None:
    ok = '<path d="M2 2h10" fill="none" stroke="currentColor" stroke-width="1.4"/><circle cx="7" cy="7" r="2"/>'
    malos = {
        "script": '<path d="M0 0"/></svg><script>alert(1)</script><svg>',
        "onload": '<path d="M0 0" onload="alert(1)"/>',
        "foreign": "<foreignObject><div>x</div></foreignObject>",
        "texto": 'hola <path d="M0 0"/>',
        "url": '<path d="M0 0" fill="url(javascript:alert(1))"/>',
        "href": '<use href="#x"/>',
        "comilla": '<path d="M0 0" fill="x" ><b>"/>',
    }
    vistas = [{"id": "buena", "nombre": "Buena", "grupo": "principal", "icono": ok}] + [
        {"id": f"mala{i}", "nombre": f"Mala{i}", "grupo": "principal", "icono": v}
        for i, v in enumerate(malos.values())
    ]
    menu = _tablero(tmp_path, vistas)["mas"]
    boton = lambda k: re.search(rf'data-view="{k}".*?(<svg.*?</svg>)', menu).group(1)  # noqa: E731
    assert ok in boton("buena")
    genericos = {boton(f"mala{i}") for i in range(len(malos))}
    assert len(genericos) == 1  # todas, con el mismo icono genérico
    assert "alert" not in menu and "<script" not in menu and "foreignObject" not in menu
    assert "onload" not in menu and "javascript:" not in menu
    # Cada botón del menú tiene un solo <svg> (nada se escapó del icono).
    for k in ["buena"] + [f"mala{i}" for i in range(len(malos))]:
        assert boton(k).count("<svg") == 1, k


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_registro_carga_css_y_scripts_y_monta_la_vista(tmp_path: Path) -> None:
    out = _app_ext(
        tmp_path,
        {
            "yo": {
                "usuario": "ana",
                "csrf": "x",
                "modelos": [],
                "web": "",
                "vistas": [_vista("uno")],
            },
            "scripts": {"/ext/e/uno.js": _registra("uno")},
            "ordenes": [["montar", "uno"], ["cambios", [["tasks", "A-1"]]]],
        },
    )
    assert out["antesDelLogin"] == []  # sin login no hay vistas
    assert out["enlaces"] == {"css": ["/ext/e/uno.css"], "js": ["/ext/e/uno.js"]}
    assert out["vistas"] == [
        {
            "id": "uno",
            "nombre": "Uno",
            "grupo": "principal",
            "icono": "",
            "fijada": False,
            "interna": False,
            "despues": "",
        }
    ]
    assert out["log"] == ["montar uno div", 'cambios uno [["tasks","A-1"]]']
    # Lo mínimo útil de app.js, y nada más.
    assert out["api"] == API_EXT


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_una_vista_que_nadie_registra_no_sale(tmp_path: Path) -> None:
    yo = {
        "usuario": "ana",
        "csrf": "x",
        "modelos": [],
        "web": "",
        "vistas": [_vista("uno"), _vista("dos"), _vista("tres")],
    }
    out = _app_ext(
        tmp_path,
        {
            "yo": yo,
            # `dos` no la registra su script; `tres` no carga (error 404)
            "scripts": {"/ext/e/uno.js": _registra("uno"), "/ext/e/dos.js": "/* sin registrar */"},
            "ordenes": [["montar", "dos"], ["montar", "tres"]],
        },
    )
    assert [v["id"] for v in out["vistas"]] == ["uno"]
    assert not any(x.startswith("montar dos") or x.startswith("montar tres") for x in out["log"])


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_solo_se_registran_las_vistas_que_el_servidor_anuncia(tmp_path: Path) -> None:
    pirata = "BandejaExt.vista('chat', {montar(){ __log.push('robo el chat'); }});" + _registra(
        "uno"
    ).replace("'uno'", "'sin-anunciar'")
    out = _app_ext(
        tmp_path,
        {
            "yo": {
                "usuario": "ana",
                "csrf": "x",
                "modelos": [],
                "web": "",
                "vistas": [_vista("uno")],
            },
            "scripts": {"/ext/e/uno.js": pirata},
            "ordenes": [["montar", "sin-anunciar"]],
        },
    )
    assert out["vistas"] == []
    assert not any("robo" in x or x.startswith("montar") for x in out["log"])


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_no_carga_scripts_ni_css_de_otro_origen(tmp_path: Path) -> None:
    ajena = _vista(
        "ajena", script="https://otro.example/ajena.js", css=["https://otro.example/a.css"]
    )
    peligro = _vista("peligro", script="javascript:alert(1)")
    sin_id = _vista("MAL id!")
    out = _app_ext(
        tmp_path,
        {
            "yo": {
                "usuario": "ana",
                "csrf": "x",
                "modelos": [],
                "web": "",
                "vistas": [ajena, peligro, sin_id, _vista("uno")],
            },
            "scripts": {"/ext/e/uno.js": _registra("uno")},
        },
    )
    assert out["enlaces"] == {"css": ["/ext/e/uno.css"], "js": ["/ext/e/uno.js"]}
    assert [v["id"] for v in out["vistas"]] == ["uno"]


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_una_vista_que_falla_no_rompe_la_bandeja(tmp_path: Path) -> None:
    roto = "BandejaExt.vista('roto', {montar() { throw new Error('boom'); }, cambios() { throw new Error('boom2'); }});"
    out = _app_ext(
        tmp_path,
        {
            "yo": {
                "usuario": "ana",
                "csrf": "x",
                "modelos": [],
                "web": "",
                "vistas": [_vista("roto"), _vista("uno")],
            },
            "scripts": {"/ext/e/roto.js": roto, "/ext/e/uno.js": _registra("uno")},
            "ordenes": [["montar", "roto"], ["cambios", [["tasks", "A-1"]]]],
        },
    )
    assert {v["id"] for v in out["vistas"]} == {"roto", "uno"}
    # `cambios` llega a la sana aunque la rota lance.
    assert 'cambios uno [["tasks","A-1"]]' in out["log"]


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_dos_vistas_pueden_compartir_script(tmp_path: Path) -> None:
    a, b = _vista("a1", script="/ext/e/pack.js"), _vista("b1", script="/ext/e/pack.js", grupo="mas")
    out = _app_ext(
        tmp_path,
        {
            "yo": {"usuario": "ana", "csrf": "x", "modelos": [], "web": "", "vistas": [a, b]},
            "scripts": {"/ext/e/pack.js": _registra("a1") + _registra("b1")},
        },
    )
    assert out["enlaces"]["js"] == ["/ext/e/pack.js"]  # una sola carga
    assert [(v["id"], v["grupo"]) for v in out["vistas"]] == [("a1", "principal"), ("b1", "mas")]


def test_app_js_cuida_la_carga_de_extensiones() -> None:
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "window.BandejaExt = {" in js
    assert "new URL(u, location.href).origin === location.origin" in js
    assert "EXT.anunciadas.find" in js  # solo cuentan las anunciadas por /api/yo
    assert "innerHTML" not in js


def test_el_servidor_da_las_vistas_a_la_web(tmp_path: Path) -> None:
    """De extremo a extremo: `/api/yo` anuncia la vista, el servidor sirve su script y su CSS
    en `/ext/<nombre>/` (mismo origen: la CSP solo deja `script-src 'self'`)."""
    est = tmp_path / "est"
    est.mkdir()
    (est / "uno.js").write_text(_registra("uno"), encoding="utf-8")
    (est / "uno.css").write_text(".x{}", encoding="utf-8")
    ext = Extension(
        nombre="e",
        estaticos=est,
        vistas=[Vista(id="uno", nombre="Uno", script="uno.js", css=("uno.css",), icono="<path/>")],
    )
    c = _cliente(tmp_path, Registro([ext]))
    _entrar(c)
    v = c.get("/api/yo").json()["vistas"]
    q = "?v=" + v[0]["script"].partition("?v=")[2]
    assert len(q) == 15
    assert v == [
        {
            "id": "uno",
            "nombre": "Uno",
            "script": "/ext/e/uno.js" + q,
            "css": ["/ext/e/uno.css" + q],
            "grupo": "principal",
            "icono": "<path/>",
            "extension": "e",
        }
    ]
    assert c.get(v[0]["script"]).status_code == 200
    assert c.get(v[0]["css"][0]).status_code == 200
    assert "script-src 'self'" in c.get("/").headers["content-security-policy"]


def test_sin_extensiones_no_hay_vistas(tmp_path: Path) -> None:
    c = _cliente(tmp_path)
    _entrar(c)
    assert c.get("/api/yo").json()["vistas"] == []


def test_la_meta_de_version_se_llama_bandeja_web(tmp_path: Path) -> None:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert '<meta name="bandeja-web" content="">' in html
    r = _cliente(tmp_path).get("/")
    assert re.search(r'<meta name="bandeja-web" content="[0-9a-f]{12}">', r.text)
    assert 'meta[name="bandeja-web"]' in (WEB / "app.js").read_text(encoding="utf-8")


def test_los_bloques_de_codigo_del_chat_llevan_boton_copiar() -> None:
    """En el móvil seleccionar a mano es incómodo: cada bloque ``` del chat sale con su «Copiar»."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert 'frag.append(bloqueCodigo(codigo.join("\\n")))' in app
    assert "navigator.clipboard.writeText" in app and 'execCommand("copy")' in app
    assert ".cod-copiar{" in css and "min-height:36px" in css
