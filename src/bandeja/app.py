"""API HTTP y web de la bandeja.

Todo pide la cookie `bandeja_sesion` salvo `/login`, `/` y los estáticos; lo que escribe pide además
la cabecera `X-CSRF`. Escucha solo en 127.0.0.1: desde fuera se llega por el túnel de Cloudflare.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import math
import os
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from concurrent.futures import CancelledError, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qs, quote

from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import HTTPConnection, Request
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)
from starlette.routing import BaseRoute, Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocket

from bandeja import (
    __version__,
    acceso_web,
    actualizacion,
    actualizaciones_web,
    ajustes_proyecto_web,
    asesor_web,
    automaticas_web,
    avisos_feed,
    bandeja,
    barra,
    bienvenida,
    bienvenida_web,
    brevedad_web,
    cancelar_web,
    ci_web,
    circulo,
    codex,
    cola_web,
    comprobar_web,
    dictado_log,
    directo,
    directo_concurrencia,
    directo_mandos,
    directo_semana,
    directo_web,
    equipo,
    feed_visto,
    fichas,
    git_tareas,
    github_estado,
    hilo,
    hoja,
    i18n,
    limpieza_web,
    llevar,
    modelos,
    modelos_web,
    movil,
    opencode,
    opencode_web,
    orden_proyectos,
    pareto,
    pedir_estrella,
    pedir_permiso,
    permisos_web,
    pesos,
    proyectos,
    proyectos_web,
    skills,
    solo_carpeta_web,
    suscripciones,
    telemetria_web,
    uso,
    versiones_web,
    voz_config,
    voz_gpu,
    voz_prioridad,
    voz_vocabulario,
    voz_ws,
)
from bandeja import cuentas as cuentas_web
from bandeja import editar_tarea as editar_tarea_
from bandeja import sesiones as sesiones_
from bandeja import vistas_uso as vistas_uso_
from bandeja.acceso import Acceso, HostsPermitidos, SistemaReal
from bandeja.adjuntos import IMAGENES, TAMANO_MAX, Adjuntos, Demasiado, Lleno
from bandeja.auth import CONFIANZA_S, VALIDEZ_S, Auth, ip_cliente
from bandeja.busqueda import Buscador, actividad
from bandeja.claves import Claves
from bandeja.config import Config, dir_estado, huella_instalacion
from bandeja.contexto import COMPACTAR
from bandeja.cuentas import Cuentas
from bandeja.editar_tarea import NoEsTuya
from bandeja.extensiones import ErrorHttp, Nucleo, Registro
from bandeja.i18n import web as i18n_web
from bandeja.llamada import sin_arrancar
from bandeja.proyecto_nuevo import (
    atender,
    desde_chat,
    hablado,
    hablado_web,
    quitar_chat,
    sin_carpeta,
)
from bandeja.renovacion import AlRenovar
from bandeja.store import Store, VersionConflict
from bandeja.telemetria import Telemetria
from bandeja.titulos import Titulador
from bandeja.visuales import Visuales
from bandeja.voz import (
    AUDIO_MAX_S,
    ID_GRABACION,
    IDIOMAS,
    MUESTREO,
    FueraDeOrden,
    Grabaciones,
    TranscriptorLike,
)
from bandeja.webpush import Extras, Feed, Push

COOKIE = "bandeja_sesion"  # de serie; cada instalación usa `cfg.cookie`
COOKIE_CONFIANZA = "bandeja_dispositivo"  # ya se escribió aquí la contraseña (`cuentas.py`)
# Safari no guarda una cookie `Secure` que llega por http://127.0.0.1 (Chrome y Firefox sí, porque
# tratan el loopback como contexto seguro): sin esto, en un Mac el login no se queda.
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
# Un proxy (nginx, Cloudflare, Tailscale serve) puede reescribir el Host a 127.0.0.1 aunque fuera
# se entre por https: si llega alguna de estas cabeceras, no es una entrada directa.
CABECERAS_PROXY = ("x-forwarded-for", "x-forwarded-proto", "forwarded", "cf-connecting-ip")


def _cookie_secure(request: Request) -> bool:
    """`Secure` siempre, salvo en una entrada directa por el loopback (sin proxy delante)."""
    if request.url.hostname not in LOOPBACK:
        return True
    return any(h in request.headers for h in CABECERAS_PROXY)


log = logging.getLogger("bandeja.app")


def nombre_cookie(cfg: Config, base: str) -> str:
    """Las otras cookies (dispositivo, intento de cuenta) también se comparten entre puertos: con un
    nombre de sesión propio llevan también el suyo. Con el de serie no cambian."""
    return base if cfg.cookie == COOKIE else f"{base}_{cfg.cookie}"


def token_de(request: HTTPConnection, cfg: Config) -> str | None:
    """La cookie de sesión: la actual y, si no está, una de las `cookie_legado` (las sesiones
    abiertas antes de cambiar el nombre siguen valiendo).

    A la API no se le reconoce en una petición que el navegador marca como de otro sitio: WebKit
    manda la cookie `SameSite=Strict` al navegar un marco aislado (una web privada, un HTML de
    Claude) y Chromium no (SB-930)."""
    de_otro_sitio = request.headers.get("sec-fetch-site") == "cross-site"
    if de_otro_sitio and request.url.path.startswith("/api/"):
        return None
    for nombre in (cfg.cookie, *cfg.cookie_legado):
        if token := request.cookies.get(nombre):
            return token
    return None


def hosts_validos(cfg: Config) -> list[str]:
    """Los `hosts` de la config más los de `BANDEJA_HOSTS_EXTRA` (separados por comas). Sin esta
    lista, un DNS rebinding podría hablar con la bandeja desde otra web."""
    extra = os.environ.get("BANDEJA_HOSTS_EXTRA", "")
    return [*cfg.hosts, *(h.strip() for h in extra.split(",") if h.strip())]


KEEPALIVE_S = 15
TITULO_MAX = 60
# el título que escribe el usuario a mano puede ser más largo que el automático
TITULO_EDITADO_MAX = 120
# `cid`: lo pone la web al guardar el mensaje en el móvil, para reenviarlo sin duplicarlo
ID_MENSAJE = re.compile(r"[A-Za-z0-9-]{8,64}")
RESPUESTAS_MAX = 4  # preguntas por tarjeta y opciones elegidas por pregunta
# preguntas de un grupo (tarjetas de una conversación) que se contestan con un solo mensaje
GRUPO_MAX = 6
# Lo que la web pinta como tablero. Nunca `runs` ni `sessions`: son internas del núcleo.
LOGOS_DIR = Path(__file__).parent / "integraciones_web" / "logos"
COLECCIONES_TABLERO = ("scopes", "roles", "goals", "tasks", "config", "gpu")
# Las extensiones añaden las suyas (`Extension.colecciones`): no van en la carga entera, la web
# las refresca con /api/datos?docs=<coleccion>/<id>.
DOCS_MAX = 200
VOZ_TURNOS = 12  # los últimos turnos de los que salen los nombres para el dictado
HILO_LIMITE_MAX = 500  # turnos por petición del historial de una conversación
# Una página se corta antes de su `limite` si sus turnos pesan más que esto (uno llega a 1 MB).
HILO_PAGINA_BYTES = 400_000
# Un dictado de 10 minutos en opus pesa ~5 MB; esto corta subidas absurdas, no dictados largos.
AUDIO_MAX = 80 * 1024 * 1024  # una hora de dictado; el túnel no deja pasar más de 100 MB
# Lo que espera la pasada final de large-v3 antes de rendirse: más que lo que espera la
# web (`ESPERA_AFINAR_MS`, 10 s), para que su respuesta no llegue a una petición ya cortada.
FINAL_ESPERA_S = 12.0
# Defensa en profundidad contra XSS: la página no tiene scripts ni manejadores inline, así que solo
# se ejecuta lo de /static. `blob:` en img-src: la vista previa local de una imagen que se está
# subiendo (URL.createObjectURL; solo la crea nuestro propio script). Los estilos inline
# (atributos style) sí hacen falta. Las fuentes van en /static.
CSP = (
    "default-src 'self'; script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; img-src 'self' data: blob:; "
    # La llamada con Gemini Live habla directo con Google por WebSocket.
    "connect-src 'self' wss://generativelanguage.googleapis.com; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; "
    # Un HTML de Claude en su tarjeta no puede navegar a otra web (phishing, exfiltrar).
    "frame-src 'self'"
)

# Visuales de Claude: cada respuesta lleva su propia CSP, que CabecerasHtml no pisa. Todo
# en `sandbox` (origen opaco, también abierto en una pestaña): ni la cookie ni la API de la
# bandeja. Un HTML ejecuta sus scripts, sin fetch, recursos de fuera ni formularios: solo lo que
# lleva dentro. Navegar a otra web lo corta el `frame-src` de la página; abierto aparte, no.
CSP_VISUAL = "default-src 'none'; sandbox"
CSP_SVG = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"
CSP_HTML = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' data: blob:; "
    "style-src 'unsafe-inline' data:; img-src data: blob:; media-src data: blob:; "
    "font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; "
    "frame-ancestors 'self'"
)
# Un PDF no va en `sandbox`: Chrome se niega a pintarlo. Su visor no corre en el origen.
CSP_PDF = "frame-ancestors 'self'"
# El contenido de un id no cambia nunca (es una copia): el navegador lo guarda, Cloudflare no.
CACHE_VISUAL = "private, max-age=604800, immutable"


# Ficheros web del paquete que no son de `static_dir` y que también puede pedir la vista de otra
# extensión (los gráficos de consumo): cuentan en la huella aunque la suya no esté cargada.
COMUNES: tuple[tuple[str, Path], ...] = (("consumo/", Path(__file__).parent / "consumo_web"),)


def _carpetas_web(
    static_dir: Path, extensiones: Sequence[tuple[str, Path]]
) -> list[tuple[str, Path]]:
    return [("", static_dir), *COMUNES, *((f"ext/{n}/", c) for n, c in extensiones)]


def huella_web(static_dir: Path, extensiones: Sequence[tuple[str, Path]] = ()) -> str:
    """Huella de toda la web, con los ficheros de las extensiones (`/ext/<nombre>/`): cambia con
    cada despliegue que toque un fichero y así la página abierta avisa para recargar."""
    h = hashlib.sha256(i18n.sello().encode())
    for prefijo, carpeta in _carpetas_web(static_dir, extensiones):
        for f in sorted(carpeta.iterdir()):
            if f.is_file():
                h.update(prefijo.encode() + f.name.encode() + b"\0" + f.read_bytes())
    return h.hexdigest()[:12]


def mapa_web(static_dir: Path, extensiones: Sequence[tuple[str, Path]] = ()) -> dict[str, str]:
    """Huella de cada fichero de la web (`app.js`, `ext/<nombre>/x.js`…): dice qué cambió entre la
    versión que una página tiene abierta y la de ahora."""
    mapa: dict[str, str] = {}
    for prefijo, carpeta in _carpetas_web(static_dir, extensiones):
        for f in sorted(carpeta.iterdir()):
            if f.is_file():
                mapa[prefijo + f.name] = _huella_fichero(f)[:8]
    return mapa


def ficheros_cambiados(antes: dict[str, str], ahora: dict[str, str]) -> list[str]:
    """Los ficheros que difieren entre dos mapas (nuevos, quitados o con otra huella), ordenados."""
    return sorted(k for k in antes.keys() | ahora.keys() if antes.get(k) != ahora.get(k))


def _huella_fichero(fichero: Path) -> str:
    return hashlib.sha256(i18n.sello().encode() + fichero.read_bytes()).hexdigest()[:12]


def _dentro(carpeta: Path, rel: str) -> Path | None:
    """El fichero `rel` de `carpeta`, o None si no existe o se sale de ella (`..`)."""
    if not rel:
        return None
    try:
        fichero = (carpeta / rel).resolve()
        if not fichero.is_file() or not fichero.is_relative_to(carpeta.resolve()):
            return None
    except (OSError, ValueError):
        return None
    return fichero


def _rutas_de_extensiones(registro: Registro, nucleo: Nucleo) -> list[BaseRoute]:
    """Las rutas de cada extensión. Si dos ponen la misma, responde la primera: se avisa."""
    todas: list[BaseRoute] = []
    duenos: dict[tuple[str, str], str] = {}
    for e in registro.extensiones:
        if not e.rutas:
            continue
        repetidas: dict[str, list[str]] = {}
        for r in e.rutas(nucleo):
            todas.append(r)
            if not isinstance(r, Route):
                continue
            for metodo in r.methods or ():
                dueno = duenos.setdefault((metodo, r.path), e.nombre)
                if dueno != e.nombre and r.path not in repetidas.setdefault(dueno, []):
                    repetidas[dueno].append(r.path)
        for dueno, rutas in repetidas.items():
            log.warning(
                "La extensión «%s» repite rutas que ya pone «%s» (%s): solo responde «%s». "
                "Quita una de las dos de `extensiones` en la configuración y reinicia.",
                e.nombre,
                dueno,
                ", ".join(rutas),
                dueno,
            )
    return todas


def _index_versionado(static_dir: Path, extensiones: Sequence[tuple[str, Path]] = ()) -> str:
    """index.html con `?v=<huella>` en cada /static/…: un despliegue cambia la URL y ninguna caché
    (Cloudflare o el navegador) sirve un fichero viejo junto a uno nuevo. La huella de toda la web
    va en `<meta name="bandeja-web">`: la página abierta la compara con /api/yo y avisa si hay
    otra."""
    fichero_html = static_dir / "index.html"
    html = (
        i18n.traducir(fichero_html)
        if i18n_web.propio(fichero_html)
        else fichero_html.read_text(encoding="utf-8")
    )
    html = html.replace(
        '<meta name="bandeja-web" content="">',
        f'<meta name="bandeja-web" content="{huella_web(static_dir, extensiones)}">',
    )

    def versionar(m: re.Match[str]) -> str:
        fichero = static_dir / m.group(2)
        if not fichero.is_file():
            return m.group(0)
        return f'{m.group(1)}"/static/{m.group(2)}?v={_huella_fichero(fichero)}"'

    return re.sub(r'((?:src|href)=)"/static/([^"?]+)"', versionar, html)


# Un fichero cuya URL lleva `?v=<huella>` no cambia nunca bajo esa URL (si cambia, `index.html` o
# `/api/yo` anuncian otra huella): el navegador y Cloudflare lo guardan un año y la apertura no
# revalida cada fichero. Sin versión (o con una que el servidor ya no anuncia), `no-cache`.
CACHE_VERSIONADO = "public, max-age=31536000, immutable"
CACHE_LOGOS = "public, max-age=86400"


class CabecerasHtml:
    """Pone la CSP en toda respuesta HTML (`/` y `/static/index.html`) y la caché de la web.

    `version_valida(ruta, v)` dice si `v` es la huella que el servidor anuncia ahora para ese
    fichero: solo entonces se da `immutable`. Sin ella (o si no cuadra), se revalida siempre.
    """

    def __init__(
        self, app: ASGIApp, version_valida: Callable[[str, str], bool] | None = None
    ) -> None:
        self.app = app
        self.version_valida = version_valida

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        ruta = scope.get("path", "")

        async def enviar(message: Message) -> None:
            if message["type"] == "http.response.start":
                cabeceras = MutableHeaders(scope=message)
                # Un visual trae su CSP en `sandbox`: poner aquí la de la página lo
                # ejecutaría en el origen de la bandeja.
                if cabeceras.get("content-type", "").startswith("text/html"):
                    if "content-security-policy" not in cabeceras:
                        cabeceras["Content-Security-Policy"] = CSP
                    cabeceras["X-Content-Type-Options"] = "nosniff"
                # Cloudflare guarda .js y .css 4 h si el origen no dice nada, y mezclaba ficheros
                # viejos con nuevos tras desplegar: la web revalida siempre, la API nunca
                # se guarda.
                if ruta.startswith("/api/visuales/") and message.get("status") in (200, 206):
                    cabeceras["Cache-Control"] = CACHE_VISUAL
                elif ruta.startswith("/api/"):
                    cabeceras["Cache-Control"] = "no-store"
                elif ruta.startswith(("/static/", "/ext/")) and (
                    "/logos/" in ruta or "/fonts/" in ruta
                ):
                    # Los pide el CSS (sin `?v=`) y casi no cambian: no se revalidan en cada visita.
                    cabeceras["Cache-Control"] = CACHE_LOGOS
                elif ruta == "/" or ruta.startswith(("/static/", "/ext/")):
                    if message.get("status") in (200, 206, 304) and self._versionada(scope):
                        cabeceras["Cache-Control"] = CACHE_VERSIONADO
                    elif ruta == "/static/icon.svg":
                        # Lo pide también el JS sin `?v=`: como los logos, para no revalidarlo.
                        cabeceras["Cache-Control"] = CACHE_LOGOS
                    else:
                        cabeceras["Cache-Control"] = "no-cache"
            await send(message)

        await self.app(scope, receive, enviar)

    def _versionada(self, scope: Scope) -> bool:
        """¿La URL lleva la `?v=` que el servidor anuncia ahora para ese fichero?"""
        ruta = scope.get("path", "")
        if self.version_valida is None or ruta == "/":
            return False
        versiones = parse_qs(scope.get("query_string", b"").decode("latin-1")).get("v", [])
        return len(versiones) == 1 and self.version_valida(ruta, versiones[0])


class RunnerApp(bandeja.RunnerLike, Protocol):
    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str: ...

    def subscribe(self, session_id: str) -> AsyncIterator[dict[str, Any]]: ...

    async def stop(self, session_id: str) -> int: ...

    def hay_en_marcha(self) -> bool: ...

    al_renovar: AlRenovar


Handler = Callable[[Request], Awaitable[Response]]


def push_defecto(
    cfg: Config,
    data: Path | None = None,
    extras: Extras | None = None,
    feed: Feed | None = None,
) -> Push:
    """Las claves del push, en `Config.push_path` y nunca dentro de un repo ni de los
    datos. `sub` (el contacto VAPID) es el primer nombre público de `hosts`."""
    publico = next(
        (h for h in cfg.hosts if h not in ("127.0.0.1", "localhost", "::1")), "localhost"
    )
    return Push(
        cfg.push,
        sub=f"https://{publico}",
        prohibidas=[
            *([data] if data else [cfg.data_dir]),
            *(s.repo for s in cfg.scopes.values()),
            *([cfg.plugin_dir] if cfg.plugin_dir else []),
            *([cfg.respaldo_repo] if cfg.respaldo_repo else []),
        ],
        extras=extras,
        feed=feed,
        ficha_de=Visuales(cfg.visuales, ()).ficha,  # como `/api/bandeja`: lo construido no avisa
    )


def _ahora() -> datetime:
    return datetime.now(UTC)


def _instante(valor: str) -> datetime:
    dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def crear_app(
    store: Store,
    runner: RunnerApp,
    auth: Auth,
    cfg: Config,
    *,
    static_dir: Path,
    usuario: str = "usuario",
    lifespan: Any = None,
    hosts: list[str] | None = None,
    sondeo_uso: Callable[[], bool] | None = None,
    transcriptor: TranscriptorLike | None = None,
    titulador: Titulador | None = None,
    registro: Registro | None = None,
    push: Push | None = None,
    detectar_equipo: Callable[[], dict[str, Any]] | None = None,
    acceso: Acceso | None = None,
    telemetria: Telemetria | None = None,
    cuentas: Cuentas | None = None,
    config_ruta: Path | None = None,
    codigos_movil: movil.Movil | None = None,
) -> Starlette:
    i18n.fijar(cfg.idioma)
    registro_ = registro or Registro()
    bandeja.registro_defecto(registro_)  # el push y la voz llaman a `items` sin registro

    def poner_fichas() -> None:
        # Con una extensión sin cargar no se sabe si los proyectos son solo los del tablero.
        try:
            if registro_.omitidas or registro_.ajustes_proyecto().solo_tablero:
                fichas.desmarcar(store, cfg)
                return
            fichas.sincronizar(store, cfg)
        except Exception:  # sin fichas se ve peor; sin arrancar no se ve nada
            log.exception("no se pudieron poner las fichas de los proyectos")

    avisados = set(cfg.scopes)
    altas: dict[str, str] = {}  # cuándo se creó cada proyecto: no cambia, se lee una vez

    def al_anadir() -> None:
        poner_fichas()
        # Las páginas abiertas (otro móvil, otra pestaña) se enteran por `/api/cambios`, aunque el
        # proyecto no tenga ficha en el tablero.
        for sid in avisados ^ cfg.scopes.keys():
            store.avisar("scopes", sid)
            altas.pop(sid, None)
        avisados.clear()
        avisados.update(cfg.scopes)
        getattr(runner, "config_cambiada", lambda: None)()

    barra.sembrar(store)  # antes de `poner_fichas`: mira si la instalación ya se usaba
    try:
        cfg.quitados = frozenset(proyectos.quitados_de(config_ruta)) - cfg.scopes.keys()
    except ValueError:
        cfg.quitados = None
        log.exception("no se pudo leer qué proyectos están quitados")
    poner_fichas()
    # Las últimas versiones de la web servidas (huella → huella de cada fichero), para decir a una
    # página abierta qué cambió desde la suya. Se guardan en disco: cada despliegue reinicia el
    # núcleo y la página abierta sigue con la huella vieja.
    ruta_webs = dir_estado() / "webs_vistas.json"  # estado, no datos: `data_dir` puede ser un repo
    webs_vistas: dict[str, dict[str, str]] = {}
    try:
        cargado = json.loads(ruta_webs.read_text(encoding="utf-8"))
        if isinstance(cargado, dict):
            webs_vistas.update(
                {
                    str(k): {str(f): str(h) for f, h in v.items()}
                    for k, v in cargado.items()
                    if isinstance(v, dict)
                }
            )
    except (OSError, ValueError, AttributeError):
        pass

    def web_actual() -> tuple[str, dict[str, str]]:
        ext = registro_.estaticos()
        huella = huella_web(static_dir, ext)
        mapa = webs_vistas.get(huella)
        if mapa is None:
            mapa = mapa_web(static_dir, ext)
            webs_vistas[huella] = mapa
            while len(webs_vistas) > 12:
                del webs_vistas[next(iter(webs_vistas))]
            try:
                ruta_webs.parent.mkdir(parents=True, exist_ok=True)
                tmp = ruta_webs.with_suffix(".tmp")
                tmp.write_text(json.dumps(webs_vistas), encoding="utf-8")
                tmp.replace(ruta_webs)
            except OSError:
                pass  # sin disco, el aviso sale sin detalle
        return huella, mapa

    # Web Push, con sus claves fuera de repos y datos.
    push_ = push or push_defecto(cfg)
    # sin repetir: una extensión puede declarar alguna de estas
    colecciones_refresco = tuple(
        dict.fromkeys((*COLECCIONES_TABLERO, "directivas", "pausas", *registro_.colecciones()))
    )
    nota_tarea = registro_.prompt_tarea() or bandeja.NOTA_TABLERO

    # acciones con X-Cid en curso (una a la vez por cid):
    # cid -> [candado, cuántas lo usan o esperan]
    candados_cid: dict[str, list[Any]] = {}

    def protegido(escribe: bool, enlace: bool = False) -> Callable[[Handler], Handler]:
        """`enlace`: además de la cookie, vale `?t=` firmado del recurso `{id}` (lectura)."""

        def deco(fn: Handler) -> Handler:
            async def envuelto(request: Request) -> Response:
                token = token_de(request, cfg)
                con_enlace = (
                    enlace
                    and not escribe
                    and auth.enlace_valido(
                        str(request.path_params.get("id", "")), request.query_params.get("t")
                    )
                )
                if not con_enlace and not auth.cookie_valida(token):
                    return JSONResponse({"error": "sin sesión"}, status_code=401)
                if escribe and not auth.csrf_valido(token, request.headers.get("x-csrf")):
                    return JSONResponse({"error": "csrf"}, status_code=403)
                cid = request.headers.get("x-cid") if escribe else None
                if not cid:
                    return await _ejecutar(request)
                if not ID_MENSAJE.fullmatch(cid):
                    return JSONResponse(
                        {"error": "inválido", "detalle": i18n.t("X-Cid inválido")}, status_code=400
                    )
                # Una acción reenviada por la cola del móvil (el PC se reinició y la respuesta
                # se perdió): la misma respuesta de la primera vez, sin repetirla ni dar un 409.
                # El cuerpo entra en la clave: el mismo cid con otro cuerpo no devuelve la
                # respuesta vieja.
                huella = hashlib.sha256(await request.body()).hexdigest()[:16]
                clave = f"{request.method} {request.url.path} {huella}"
                entrada = candados_cid.setdefault(cid, [asyncio.Lock(), 0])
                entrada[1] += 1
                try:
                    async with entrada[0]:
                        previo = store.accion_hecha(cid)
                        if previo is not None:
                            if previo[0] != clave:
                                return JSONResponse(
                                    {
                                        "error": "inválido",
                                        "detalle": i18n.t("X-Cid de otra acción"),
                                    },
                                    status_code=400,
                                )
                            return Response(
                                previo[2], status_code=previo[1], media_type="application/json"
                            )
                        resp = await _ejecutar(request)
                        if 200 <= resp.status_code < 300 and isinstance(resp, JSONResponse):
                            store.accion_guardar(
                                cid, clave, resp.status_code, bytes(resp.body).decode()
                            )
                        return resp
                finally:
                    entrada[1] -= 1
                    if entrada[1] == 0:  # nadie más lo espera: se suelta
                        candados_cid.pop(cid, None)

            async def _ejecutar(request: Request) -> Response:
                try:
                    return await fn(request)
                except VersionConflict as exc:
                    return JSONResponse(
                        {"error": "version", "current": exc.current}, status_code=409
                    )
                except ErrorHttp as exc:  # el error de una ruta de extensión, tal cual
                    return JSONResponse(exc.cuerpo, status_code=exc.status)
                except NoEsTuya as exc:
                    return JSONResponse({"error": "no es tuya", "detalle": str(exc)}, 403)
                except KeyError as exc:
                    return JSONResponse({"error": "no existe", "detalle": str(exc)}, 404)
                except (ValueError, TypeError) as exc:
                    return JSONResponse({"error": "inválido", "detalle": str(exc)}, 400)

            return envuelto

        return deco

    async def _json(request: Request) -> dict[str, Any]:
        try:
            body = await request.json()
        except json.JSONDecodeError as exc:
            raise ValueError(i18n.t("cuerpo JSON inválido")) from exc
        if not isinstance(body, dict):
            raise ValueError(i18n.t("se esperaba un objeto JSON"))
        return body

    almacen = Adjuntos(cfg.adjuntos)
    acceso_ = acceso or Acceso(cfg.auth_path.parent, cfg.port, SistemaReal())
    base_hosts = hosts or hosts_validos(cfg)
    cuentas_ = cuentas or Cuentas(cfg.auth_path.parent, cfg.cuentas_url)
    visuales_ = Visuales(cfg.visuales, ())  # solo se lee: lo guarda el servidor MCP
    ficha_visual = visuales_.ficha

    # Un solo login a la vez: así `bloqueada` y `check` no se cuelan en paralelo.
    candado_login = asyncio.Lock()

    def _run(rid: str) -> dict[str, Any] | None:
        doc = store.get("runs", rid)
        return dict(doc) if doc else None

    # --- login -----------------------------------------------------------------

    async def login(request: Request) -> Response:
        try:
            body = await _json(request)
        except ValueError:
            return JSONResponse({"error": i18n.t("cuerpo inválido")}, status_code=400)
        estado = await comprobar_password(
            request, str(body.get("password", "")), str(body.get("usuario", ""))
        )
        if estado == 429:
            return JSONResponse(
                {"error": i18n.t("Demasiados intentos. Prueba en 15 minutos.")}, 429
            )
        if estado != 200:
            return JSONResponse({"error": i18n.t("Usuario o contraseña incorrectos.")}, 401)
        return abrir_sesion(request)

    async def comprobar_password(request: Request, password: str, nombre: str = usuario) -> int:
        """200, 401 o 429 (esa dirección está bloqueada por fallos)."""
        ip = ip_cliente(request.headers, request.client.host if request.client else "?")
        async with candado_login:
            if auth.bloqueada(ip):
                return 429
            # scrypt (~70 ms) fuera del bucle de eventos
            return 200 if await asyncio.to_thread(auth.check, nombre, password, ip) else 401

    def abrir_sesion(request: Request, confiar: bool = True) -> Response:
        """Una sesión nueva: la del login, la del móvil que entra con un código y la de la cuenta.
        `confiar`: en este dispositivo ya se demostró la contraseña (o el QR de una sesión)."""
        token = auth.emitir_cookie()
        resp = JSONResponse({"csrf": auth.csrf_para(token)})
        resp.set_cookie(
            cfg.cookie,
            token,
            max_age=VALIDEZ_S,
            httponly=True,
            secure=_cookie_secure(request),
            samesite="strict",
        )
        if confiar and cuentas_.activas:
            resp.set_cookie(
                nombre_cookie(cfg, COOKIE_CONFIANZA),
                auth.emitir_confianza(),
                max_age=CONFIANZA_S,
                path="/cuenta",
                httponly=True,
                secure=_cookie_secure(request),
                samesite="strict",
            )
        return resp

    @protegido(escribe=True)
    async def logout(request: Request) -> Response:
        resp = JSONResponse({"ok": True, "salirDe": cuentas_.salir_de})
        for nombre in (cfg.cookie, *cfg.cookie_legado):
            resp.delete_cookie(
                nombre, httponly=True, secure=_cookie_secure(request), samesite="strict"
            )
        # Cerrar sesión en un equipo prestado lo olvida: la próxima vez pide la contraseña.
        resp.delete_cookie(
            nombre_cookie(cfg, COOKIE_CONFIANZA), path="/cuenta", httponly=True, samesite="strict"
        )
        return resp

    def _modelos_chat() -> list[str]:
        """Los de la config y, si Codex está conectado, su modelo por defecto."""
        extra = [codex.POR_DEFECTO] if codex.conectado() else []
        return list(dict.fromkeys([*cfg.chat_models, *extra]))

    def _codex_por_defecto() -> bool:
        cadena = _fuera_de_claude("")
        return codex.es_codex(next(iter(cadena), None)) and codex.conectado()

    @protegido(escribe=False)
    async def yo(request: Request) -> Response:
        token = token_de(request, cfg) or ""
        web, mapa = web_actual()
        desde = request.query_params.get("desde", "")
        previo = webs_vistas.get(desde)
        encargos = await asyncio.to_thread(sin_arrancar.para_web, store)
        return JSONResponse(
            {
                "usuario": usuario,
                "csrf": auth.csrf_para(token),
                "modelos": await asyncio.to_thread(_modelos_chat),
                # Peso de cada modelo en el límite de uso: el selector del chat lo formatea.
                "pesos": pesos.para_web(),
                # La conversación nueva sale con Codex sin elegirlo: la web avisa de sus límites.
                **({"codexPorDefecto": True} if _codex_por_defecto() else {}),
                # Con el que empieza una conversación sin proyecto (las demás, en /api/scopes).
                "modeloSinProyecto": modelos.modelo_de_tipo(store, "conversacion", None),
                "web": web,
                # Ficheros que cambiaron desde la web de la página (`?desde=`); [] si no se sabe
                # (el núcleo se reinició y ya no recuerda aquella versión).
                "cambios": ficheros_cambiados(previo, mapa)
                if previo is not None and desde != web
                else [],
                "puedeAnadirProyectos": proyectos.editable(config_ruta),
                # Sin otro lanzador, un responsable sin rol es Claude y la ficha deja dársela.
                **({} if registro_.lanza_tareas() else {"tareasDeClaude": True}),
                # Cómo llamar a la persona (`Extension.directo`); sin ella, la web dice «ti».
                **({"persona": nombre} if (nombre := registro_.directo().yo) else {}),
                "idioma": i18n.idioma(),
                "vistas": registro_.vistas(),  # las pestañas de las extensiones
                "logo": registro_.logo(),  # el logo de la barra lateral, si una extensión lo da
                # Encargos por voz cortados antes de empezar: el aviso con «Lanzarlo».
                **({"sinArrancar": encargos} if encargos else {}),
            }
        )

    mirando_github: asyncio.Task[dict[str, Any]] | None = None

    @protegido(escribe=False)
    async def github(request: Request) -> Response:
        """Qué falta para usar GitHub: lo pide el paso de «Empieza por aquí»."""
        # Varias pestañas a la vez comparten la misma comprobación.
        nonlocal mirando_github
        if mirando_github is None or mirando_github.done():
            mirando_github = asyncio.create_task(asyncio.to_thread(github_estado.comprobar))
        return JSONResponse(await asyncio.shield(mirando_github))

    actualizacion.ocupan_los_runs(lambda: runner.hay_en_marcha())
    commit = actualizacion.commit_instalado()  # el que se cargó, aunque luego cambie el disco

    async def salud(request: Request) -> Response:
        """Sin login y sin datos: que es una bandeja, de quién, qué versión corre y si un
        reinicio cortaría algo (para el actualizador). `/api/yo` sigue igual."""
        return JSONResponse(
            {
                "bandeja": True,
                "instalacion": huella_instalacion(cfg.data_dir),
                "version": __version__,
                "commit": commit,
                "ocupada": actualizacion.ocupada(),
            },
            headers={"Cache-Control": "no-store"},
        )

    # --- bandeja y tareas --------------------------------------------------------

    def _fuera_de_claude(scope: str) -> list[str]:
        """Los modelos con los que empezaría ahora una conversación si no va con Claude."""
        ref = modelos.respaldo_de_tipo(store, "conversacion", scope)
        return modelos.cadena_de_tipo(store, "conversacion") or ([ref] if ref else [])

    @protegido(escribe=False)
    async def scopes(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(_scopes))

    def _scopes() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        foto = store.foto()  # la misma lectura para todos los proyectos
        color = circulo.colores(cfg.scopes, {d["id"]: d["data"] for d in foto.list("scopes")})
        for sid, s in cfg.scopes.items():
            items = bandeja.items(foto, sid, _ahora(), ficha_visual, registro_)
            pendientes = (
                len(items["preguntas"])
                + len(items["preguntas_chat"])
                + len(items["visuales_por_juzgar"])
            )
            # El modelo con el que empieza una conversación nueva: el del tipo «conversación»
            # en Ajustes, con la sobrescritura de la empresa si la hay.
            lista = _fuera_de_claude(sid)
            if lista and (
                codex.conectado()
                if codex.es_codex(lista[0])
                else opencode.es_local(lista[0]) or opencode.binario()
            ):
                modelo = lista[0]
            else:
                modelo = modelos.modelo_de_tipo(store, "conversacion", sid)
            out.append(
                {
                    "id": sid,
                    "name": s.name,
                    "color": color[sid],
                    "pendientes": pendientes,
                    "modelo": modelo,
                }
            )
        # Solo estos pueden tener tarjeta al empezar: en los demás la web no la espera.
        con_tarjeta = hablado.hablados(store)
        for fila in out:
            if fila["id"] in con_tarjeta:
                fila["hablado"] = True
        # El logo con el que nació, si lo tiene: el mismo en el Feed y en «Proyectos».
        for fila in out:
            if logo := bienvenida.url_logo_aceptado(foto, cfg, fila["id"]):
                fila["logo"] = logo
        # Los que solo están en el tablero también son proyectos: la web les pide la carpeta al
        # elegirlos.
        for sid, nombre in sin_carpeta(store, cfg).items():
            suyo = {"pendientes": 0, "modelo": "", "sinCarpeta": True}
            out.append({"id": sid, "name": nombre, "color": color.get(sid), **suyo})
        for fila in out:
            if fila["id"] not in altas:
                altas[fila["id"]] = store.alta_de("scopes", fila["id"])
            fila["creado"] = altas[fila["id"]]
        partes = orden_proyectos.asignado(store, cfg, registro_)
        for fila in out:
            fila["asignado"] = round(partes.get(fila["id"], 0.0), 2)
        return sorted(out, key=lambda f: -f["asignado"])

    @protegido(escribe=False)
    async def ver_bandeja(request: Request) -> Response:
        scope = request.query_params.get("scope") or None

        def calcular() -> Response:  # en otro hilo: mientras, el servidor sigue contestando
            items = bandeja.items(store.foto(), scope, _ahora(), ficha_visual, registro_)
            if "en_marcha_n" not in items:  # el número del menú, el mismo que en «En directo»
                marcha = directo.totales(store, _ahora(), registro_.etiqueta_persona)
                items["en_marcha_n"] = marcha["tareas"]
            items["feed_visto"] = feed_visto.leer(store)  # el número cuenta solo lo no visto
            return JSONResponse(items)

        return await asyncio.to_thread(calcular)

    @protegido(escribe=True)
    async def ver_feed(request: Request) -> Response:
        """La persona está mirando el Feed: estas publicaciones ya no cuentan como nuevas."""
        claves = feed_visto.validas((await _json(request)).get("claves"))

        def apuntar() -> list[str]:
            vivas = avisos_feed.cartas(store, registro_, _ahora(), ficha_visual)
            return feed_visto.apuntar(store, claves, vivas)

        visto = await asyncio.to_thread(apuntar)
        push_.feed_mirado()
        return JSONResponse({"visto": visto})

    @protegido(escribe=False)
    async def push_clave(request: Request) -> Response:
        return JSONResponse({"clave": await asyncio.to_thread(push_.clave_publica)})

    @protegido(escribe=True)
    async def push_suscribir(request: Request) -> Response:
        push_.suscribir(await _json(request), _ahora())
        return JSONResponse({"ok": True, "dispositivos": push_.n_suscripciones()})

    @protegido(escribe=True)
    async def uso_vistas(request: Request) -> Response:
        """Las visitas a cada vista que apunta la web al salir de ella (barra del móvil, «Más»…)."""
        try:
            res = vistas_uso_.apuntar_lote(
                store, (await _json(request)).get("eventos"), ahora=_ahora()
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse(res)

    @protegido(escribe=True)
    async def push_baja(request: Request) -> Response:
        quitada = push_.baja((await _json(request)).get("endpoint"))
        return JSONResponse({"ok": True, "quitada": quitada})

    @protegido(escribe=True)
    async def push_probar(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(push_.probar))

    async def service_worker(request: Request) -> Response:
        """El service worker, en la raíz para que su alcance sea toda la bandeja. Sin
        caché: el navegador lo revisa en cada carga y un despliegue lo cambia al momento."""
        cabeceras = {"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"}
        if i18n_web.propio(static_dir / "sw.js"):
            return i18n_web.respuesta(static_dir / "sw.js", request.headers, cabeceras)
        return FileResponse(static_dir / "sw.js", media_type="text/javascript", headers=cabeceras)

    def _version(body: dict[str, Any]) -> int:
        v = body.get("if_version")
        if not isinstance(v, int) or isinstance(v, bool):
            raise ValueError(i18n.t("falta if_version"))
        return v

    @protegido(escribe=True)
    async def responder(request: Request) -> Response:
        body = await _json(request)
        option = body.get("option")
        if option is not None and (not isinstance(option, int) or isinstance(option, bool)):
            raise ValueError(i18n.t("option inválida"))
        texto = body.get("texto")
        try:  # las imágenes de «Otro», subidas antes con /api/adjuntos
            adjuntos = almacen.resolver(body.get("adjuntos"))
        except KeyError as exc:
            raise ValueError(exc.args[0]) from None
        rid = await bandeja.responder(
            store,
            runner,
            request.path_params["id"],
            if_version=_version(body),
            option=option,
            texto=str(texto) if texto is not None else None,
            ahora=_ahora(),
            owner_de=cfg.owner_de,
            nota=nota_tarea,
            adjuntos=adjuntos,
        )
        if rid is not None:
            _mostrar_run(rid)  # contestar es intervenir: la conversación pasa a ser del usuario
        return JSONResponse({"run": _run(rid) if rid is not None else None})

    @protegido(escribe=True)
    async def lanzar_encargo(request: Request) -> Response:
        rid = await sin_arrancar.lanzar(
            store,
            runner,
            request.path_params["id"],
            owner_de=cfg.owner_de,
            nota=nota_tarea,
            ahora=_ahora(),
        )
        if rid is not None:
            _mostrar_run(rid)
        return JSONResponse({"run": _run(rid) if rid is not None else None})

    @protegido(escribe=True)
    async def descartar_encargo(request: Request) -> Response:
        sin_arrancar.descartar(store, request.path_params["id"], _ahora())
        return JSONResponse({})

    @protegido(escribe=True)
    async def tu_decides(request: Request) -> Response:
        body = await _json(request)
        rid = await bandeja.tu_decides(
            store,
            runner,
            request.path_params["id"],
            if_version=_version(body),
            ahora=_ahora(),
            owner_de=cfg.owner_de,
            nota=nota_tarea,
        )
        _mostrar_run(rid)  # contestar es intervenir: la conversación pasa a ser del usuario
        return JSONResponse({"run": _run(rid)})

    @protegido(escribe=True)
    async def posponer(request: Request) -> Response:
        body = await _json(request)
        valor = body.get("hasta", "")  # null: que vuelva ya
        hasta = None if valor is None else _instante(str(valor))
        ahora = _ahora()
        if hasta is not None and timedelta() <= ahora - hasta <= timedelta(minutes=5):
            hasta = None  # una pestaña con la web de antes manda «ahora» para traerla ya
        doc = bandeja.posponer(
            store, request.path_params["id"], if_version=_version(body), hasta=hasta, ahora=ahora
        )
        return JSONResponse(doc)

    @protegido(escribe=True)
    async def algun_dia(request: Request) -> Response:
        body = await _json(request)
        doc = bandeja.algun_dia(
            store, request.path_params["id"], if_version=_version(body), ahora=_ahora()
        )
        return JSONResponse(doc)

    @protegido(escribe=False)
    async def tareas(request: Request) -> Response:
        scope = request.query_params.get("scope")
        status = request.query_params.get("status")
        docs = [
            d
            for d in store.list("tasks")
            if (not scope or d["data"].get("scope") == scope)
            and (not status or d["data"].get("status") == status)
        ]
        return JSONResponse(docs)

    def con_color(foto: Store, docs: list[Any]) -> list[Any]:
        """Un proyecto sin color propio sale en el tablero con el mismo que en el resto."""
        fichas = {d["id"]: d["data"] for d in foto.list("scopes")}
        color = circulo.colores(cfg.scopes, fichas)
        return [
            d
            if d["data"].get("color") or d["id"] not in color
            else {**d, "data": {**d["data"], "color": color[d["id"]]}}
            for d in docs
        ]

    @protegido(escribe=False)
    async def datos(request: Request) -> Response:
        """El tablero entero (solo lectura), o solo `?docs=coll/id,…` para refrescar lo cambiado."""
        seq, _ = store.changes_since(1 << 62)  # solo el último seq: así la web sondea desde aquí
        pedidos = [x for x in (request.query_params.get("docs") or "").split(",") if x]
        if not pedidos:

            def tablero() -> Response:
                foto = store.foto()
                body: dict[str, Any] = {c: foto.list(c) for c in COLECCIONES_TABLERO}
                body["scopes"] = con_color(foto, body["scopes"])
                body["seq"] = seq
                return JSONResponse(body)

            return await asyncio.to_thread(tablero)
        if len(pedidos) > DOCS_MAX:
            raise ValueError("demasiados documentos")
        out: dict[str, Any] = {c: [] for c in colecciones_refresco}
        borrados = []
        for ref in pedidos:
            coll, _, doc_id = ref.partition("/")
            if coll not in colecciones_refresco or not doc_id:
                continue
            doc = store.get(coll, doc_id)
            if doc is None:
                borrados.append(ref)
            else:
                out[coll].append(doc)
        if out.get("scopes"):
            out["scopes"] = con_color(store, out["scopes"])
        out["borrados"] = borrados
        out["seq"] = seq
        return JSONResponse(out)

    @protegido(escribe=False)
    async def tarea(request: Request) -> Response:
        doc = store.get("tasks", request.path_params["id"])
        if doc is None:
            raise KeyError(request.path_params["id"])
        return JSONResponse(doc)

    @protegido(escribe=False)
    async def pregunta_de_tarea(request: Request) -> Response:
        tid = request.path_params["id"]
        return JSONResponse(bandeja.pregunta_de_tarea(store, tid, ficha_visual))

    @protegido(escribe=True)
    async def editar_tarea(request: Request) -> Response:
        """El usuario cambia una tarea suya: `{if_version, cambios: {status, due, …}}`."""
        body = await _json(request)
        cambios = body.get("cambios")
        if not isinstance(cambios, dict):
            raise ValueError(i18n.t("falta cambios"))
        previo = store.get("tasks", request.path_params["id"])
        if previo and cambios.get("status") == "done" and not registro_.sigue_git():
            antes = previo["data"]
            motivo = await asyncio.to_thread(
                git_tareas.motivo_no_cerrar,
                cfg,
                previo["id"],
                antes,
                {**antes, "status": "done"},
            )
            if motivo:
                raise ValueError(motivo)
        doc = editar_tarea_.editar(
            store,
            request.path_params["id"],
            if_version=_version(body),
            cambios=cambios,
            ahora=_ahora(),
        )
        return JSONResponse(doc)

    # --- chat ------------------------------------------------------------------

    def _mensaje(body: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        """Texto y adjuntos de un mensaje: vale sin texto si lleva adjuntos, como en Claude Code."""
        texto = str(body.get("texto") or "").strip()
        try:
            adjuntos = almacen.resolver(body.get("adjuntos"))
        except KeyError as exc:
            raise ValueError(exc.args[0]) from None  # un id malo es un mensaje inválido
        if not texto and not adjuntos:
            raise ValueError(i18n.t("mensaje vacío"))
        return texto, adjuntos

    def _cid(body: dict[str, Any]) -> str | None:
        """Identificador que la web pone a cada mensaje al guardarlo en el móvil: si el PC lo
        recibió pero la respuesta se perdió (reinicio, corte), el reenvío no crea un segundo
        mensaje."""
        cid = body.get("cid")
        if cid is None:
            return None
        if not isinstance(cid, str) or not ID_MENSAJE.fullmatch(cid):
            raise ValueError(i18n.t("cid inválido"))
        return cid

    def _run_de_cid(cid: str | None) -> str | None:
        """El run que ya creó el mensaje `cid`, si lo hay."""
        if not cid:
            return None
        docs = store.query("runs", [("cid", "==", cid)], sin=("steps",))
        return str(docs[0]["id"]) if docs else None

    def _marcar_cid(rid: str, cid: str | None) -> None:
        if not cid:
            return
        for _ in range(5):  # el runner también escribe el run (queued → running): se reintenta
            doc = store.get("runs", rid)
            if doc is None:
                return
            try:
                store.update("runs", rid, {"cid": cid}, doc["version"])
                return
            except VersionConflict:
                continue

    def _titulo(texto: str, adjuntos: list[dict[str, Any]]) -> str:
        # Nunca los nombres de los archivos: `sessions` va entera al respaldo de GitHub.
        n = len(adjuntos)
        return (texto or ("1 adjunto" if n == 1 else f"{n} adjuntos"))[:TITULO_MAX]

    @protegido(escribe=True)
    async def subir_adjunto(request: Request) -> Response:
        """Un archivo por petición, con el cuerpo en crudo: sin multipart (otra dependencia)."""
        largo = request.headers.get("content-length")
        if largo and largo.isdigit() and int(largo) > TAMANO_MAX:
            return JSONResponse({"error": "demasiado grande"}, status_code=413)
        try:
            meta = await almacen.guardar(
                request.query_params.get("nombre") or "archivo",
                request.headers.get("content-type") or "",
                request.stream(),
            )
        except Demasiado as exc:
            return JSONResponse({"error": "demasiado grande", "detalle": str(exc)}, 413)
        except Lleno as exc:
            return JSONResponse({"error": "sin espacio", "detalle": str(exc)}, 507)
        return JSONResponse(meta)

    @protegido(escribe=False)
    async def ver_adjunto(request: Request) -> Response:
        meta = almacen.meta(request.path_params["id"])
        imagen = meta["tipo"] in IMAGENES
        nombre = quote(meta["nombre"])
        return FileResponse(
            meta["ruta"],
            media_type=meta["tipo"] if imagen else "application/octet-stream",
            headers={
                # Lo que no es una imagen se descarga; nada de lo subido se ejecuta en la web.
                "Content-Disposition": f"{'inline' if imagen else 'attachment'}; "
                f"filename*=UTF-8''{nombre}",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @protegido(escribe=False, enlace=True)
    async def ver_visual(request: Request) -> Response:
        """Lo que Claude enseñó con `mcp__bandeja__mostrar`, servido aislado."""
        meta = visuales_.meta(request.path_params["id"])
        csp = {"html": CSP_HTML, "pdf": CSP_PDF}.get(meta["clase"], CSP_VISUAL)
        if meta["tipo"] == "image/svg+xml":
            csp = CSP_SVG
        descarga = "descargar" in request.query_params
        modo = "attachment" if descarga else "inline"
        cabeceras = {
            "Content-Disposition": f"{modo}; filename*=UTF-8''{quote(meta['nombre'])}",
            "Content-Security-Policy": csp,
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Referrer-Policy": "no-referrer",
        }
        if meta["clase"] == "html" and not descarga:  # el fichero que se baja va tal cual
            datos = await asyncio.to_thread(Path(meta["ruta"]).read_bytes)
            return Response(hoja.con_tema(datos), media_type=meta["tipo"], headers=cabeceras)
        return FileResponse(meta["ruta"], media_type=meta["tipo"], headers=cabeceras)

    @protegido(escribe=False)
    async def enlace_visual(request: Request) -> Response:
        """La dirección de un visual con enlace firmado: el visor de PDF del navegador lo vuelve a
        pedir sin la cookie de sesión (`SameSite=Strict`) y daba «sin sesión»."""
        vid = request.path_params["id"]
        visuales_.meta(vid)  # KeyError → 404 si no existe
        return JSONResponse({"url": f"/api/visuales/{vid}?t={auth.enlace_para(vid)}"})

    @protegido(escribe=True)
    async def veredicto_visual(request: Request) -> Response:
        """El usuario juzga una imagen: `esta`, `ajustar` (con qué cambiar) o `descartar`.
        Se apunta (una vez por imagen). Solo `ajustar` pide trabajo: llega a su conversación como
        un mensaje y la reactiva. `esta` y `descartar` se registran y no la reactivan (un ok o un
        descarte no activan nada pendiente)."""
        vid = request.path_params["id"]
        body = await _json(request)
        sid = body.get("sesion")
        tipo = body.get("tipo")
        comentario = str(body.get("comentario") or "").strip()
        if not isinstance(sid, str) or store.get("sessions", sid) is None:
            raise KeyError(str(sid))
        meta: Any
        try:
            meta = visuales_.meta(vid)
        except KeyError:
            # Un enlace no está en el almacén: vale si esa conversación lo enseñó.
            meta = bandeja.enlace_de(store, str(sid), vid)
            if meta is None:
                raise  # → 404
        if tipo not in bandeja.VEREDICTOS:
            raise ValueError(
                i18n.t("tipo debe ser uno de: {0}").format(", ".join(bandeja.VEREDICTOS))
            )
        if tipo == "ajustar" and not comentario:
            raise ValueError(i18n.t("di qué cambiarías: el comentario no puede estar vacío"))
        if store.get("veredictos", vid) is not None:
            return JSONResponse(
                {"error": "juzgada", "detalle": i18n.t("ya tiene veredicto")}, status_code=409
            )
        run = None
        if tipo == "ajustar":
            texto = bandeja.texto_veredicto(
                tipo,
                meta["titulo"],
                meta.get("origen"),
                comentario,
                meta.get("modelo"),
                vid,
                str(meta.get("clase") or "imagen"),
            )
            sesion = store.get("sessions", sid)
            # Ajustar una imagen con su propia carta no contesta a lo demás que espera
            deja = sesion is not None and bandeja.imagen_suelta(store, sesion["data"], vid)
            enviar = (
                runner.start(sid, texto, deja_pendientes=True) if deja else runner.start(sid, texto)
            )
            run = _run(await enviar)
        store.set(
            "veredictos",
            vid,
            {
                "session": sid,
                "tipo": tipo,
                "comentario": comentario,
                "titulo": meta["titulo"],
                "origen": meta.get("origen"),
                "huella": meta.get("huella"),
                "at": _ahora().isoformat(timespec="seconds"),
            },
            None,
        )
        if run is not None:
            _mostrar(sid)
        return JSONResponse({"run": run})

    @protegido(escribe=False)
    async def ver_vista_visual(request: Request) -> Response:
        """La primera página de un PDF en PNG: los móviles no pintan un PDF dentro de la web."""
        ruta = visuales_.vista(request.path_params["id"])
        return _imagen_de_pdf(ruta, "image/png")

    # Dos páginas a la vez, en hilos propios: pasar deprisa un PDF largo no frena lo demás.
    pintores = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pdf")

    def _imagen_de_pdf(ruta: Path, tipo: str) -> Response:
        return FileResponse(
            ruta,
            media_type=tipo,
            headers={
                "Content-Security-Policy": CSP_VISUAL,
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    @protegido(escribe=False)
    async def paginas_visual(request: Request) -> Response:
        """Cuántas páginas tiene un PDF y su tamaño: el visor las pone en columna."""
        return JSONResponse(await asyncio.to_thread(visuales_.paginas, request.path_params["id"]))

    @protegido(escribe=False)
    async def ver_pagina_visual(request: Request) -> Response:
        """Una página de un PDF como imagen, para verlo entero sin salir de la web."""
        ruta = await asyncio.get_running_loop().run_in_executor(
            pintores, visuales_.pagina, request.path_params["id"], request.path_params["n"]
        )
        return _imagen_de_pdf(ruta, "image/jpeg")

    @protegido(escribe=False)
    async def sesiones(request: Request) -> Response:
        return await asyncio.to_thread(_sesiones, request.query_params.get("scope"))

    def _sesiones(scope: str | None) -> Response:
        foto = store.foto()
        docs = [d for d in foto.list("sessions") if not scope or d["data"].get("scope") == scope]
        docs.sort(key=lambda d: actividad(d["data"]), reverse=True)  # el último mensaje, antes
        # Lo que la sesión guardada no dice: si su pregunta sigue viva (la misma regla que el Mazo:
        # la de una tarea cancelada ya no espera a nadie) y si un mensaje suyo espera plaza.
        preguntan = {p["session"] for p in bandeja.preguntas_chat(foto, scope)}
        en_cola: set[str] = set(getattr(runner, "esperando_plaza", ()))
        return JSONResponse(
            [
                {**d, "estado": {"pregunta": d["id"] in preguntan, "enCola": d["id"] in en_cola}}
                for d in docs
            ]
        )

    buscador = Buscador()

    @protegido(escribe=False)
    async def buscar_sesiones(request: Request) -> Response:
        """Conversaciones cuyo título o lo que se dijo en ellas contiene todas las palabras."""
        q = (request.query_params.get("q") or "")[:200]
        return JSONResponse(await asyncio.to_thread(buscador.buscar, store, q))

    def _codex_vale(modelo: str | None, tipo: str | None) -> None:
        """Codex no se asigna a lo que tiene que entregar (commit, internet, tablero)."""
        if codex.es_codex(modelo) and tipo and tipo not in modelos.TIPOS_CODEX:
            raise ValueError(
                i18n.t(modelos.CODEX_NO).format(nombre=i18n.t(modelos.TIPOS[tipo]["nombre"]))
            )

    def _modelo(valor: Any) -> str:
        """Uno de Claude (`chat_models`), de Codex con sesión o `proveedor/modelo` de un proveedor
        que se pueda usar: local, gratis o con su clave."""
        if isinstance(valor, str):
            if valor in cfg.chat_models or (codex.es_codex(valor) and codex.conectado()):
                return valor
            if opencode.es_opencode(valor):
                con_clave = [p for p, c in claves_opencode.claves().items() if c]
                if opencode.disponibles([valor], {}, con_clave=con_clave):
                    return valor
                raise ValueError(
                    i18n.t("{0}: falta la clave de ese proveedor (Integraciones)").format(valor)
                )
        raise ValueError(
            i18n.t("modelo no permitido: {0} (elige entre {1})").format(
                repr(valor), cfg.chat_models
            )
        )

    def _esfuerzo(valor: Any) -> dict[str, str | None]:
        """`{modelo: nivel}`: cuánto piensa cada modelo en esta conversación. `null` lo quita (el
        modelo va con el suyo de serie)."""
        if not isinstance(valor, dict) or not 1 <= len(valor) <= 20:
            raise ValueError(i18n.t("effort debe ser un objeto {modelo: nivel}"))
        for ref, nivel in valor.items():
            _modelo(ref)
            niveles = opencode.ESFUERZOS if codex.es_externo(ref) else opencode.ESFUERZOS_CLAUDE
            if nivel is not None and nivel not in niveles:
                raise ValueError(i18n.t("esfuerzo no permitido: {0}").format(repr(nivel)))
        return dict(valor)

    def _mismo_motor(sid: str, modelo: str) -> None:
        """Una conversación que ya empezó no cambia de motor: Claude, Codex y OpenCode no se leen
        el historial, y cambiarlo la dejaría sin memoria o mandaría a otro sitio lo dicho."""
        sesion = (store.get("sessions", sid) or {"data": {}})["data"]
        en_marcha = (sesion.get("lastRun") or {}).get("status") == "running"
        if not (sesion.get("started") or sesion.get("motor") or en_marcha):
            return
        motor = codex.motor_de(modelo) if codex.es_externo(modelo) else None
        if motor != sesion.get("motor"):
            raise ValueError(i18n.t("esta conversación ya empezó con otro motor: abre una nueva"))

    def _sin_opencode(modelo: str | None) -> None:
        """Una conversación sin proyecto no corre con OpenCode: con un modelo suyo, la web
        enseñaría uno y correría otro."""
        if modelo is not None and opencode.es_opencode(modelo):
            raise ValueError(
                i18n.t("una conversación sin proyecto solo usa modelos de Claude o Codex")
            )

    def _cambiar_sesion(sid: str, cambios: dict[str, Any]) -> dict[str, Any]:
        for _ in range(5):  # el runner también escribe la sesión (started): se reintenta
            doc = store.get("sessions", sid)
            if doc is None:
                raise KeyError(sid)
            try:
                return dict(store.update("sessions", sid, cambios, doc["version"]))
            except VersionConflict:
                continue
        raise VersionConflict("sessions", sid, None)  # `protegido` lo da como 409

    def _mostrar(sid: str) -> None:
        """El usuario escribió: la conversación es suya y, si estaba oculta, vuelve a la
        lista. Va después de lanzar el run: si falla, el mensaje ya va."""
        sesiones_.del_usuario(store, sid, _ahora())

    def _mostrar_run(rid: str) -> None:
        run = store.get("runs", rid)
        if run is not None and run["data"].get("session"):
            _mostrar(str(run["data"]["session"]))

    @protegido(escribe=True)
    async def nueva_sesion(request: Request) -> Response:
        body = await _json(request)
        texto, adjuntos = _mensaje(body)
        cid = _cid(body)
        previo = _run_de_cid(cid)
        if previo is not None:  # reenvío de un mensaje que el PC ya recibió: la misma respuesta
            run = _run(previo)
            sid = str((run or {}).get("data", {}).get("session") or "")
            return JSONResponse({"session": store.get("sessions", sid), "run": run})
        await asyncio.to_thread(codex.estado)  # `_modelo` lo lee de su caché, sin parar el bucle
        modelo = _modelo(body["model"]) if body.get("model") is not None else None
        if body.get("task"):
            _codex_vale(modelo, modelos.tipo_de_sesion(store, str(body["task"])))
            sid, rid = await bandeja.hablar(
                store,
                runner,
                str(body["task"]),
                texto,
                adjuntos,
                owner_de=cfg.owner_de,
                nota=nota_tarea,
                model=modelo,
            )
            _marcar_cid(rid, cid)
            _mostrar(sid)
            return JSONResponse({"session": store.get("sessions", sid), "run": _run(rid)})
        scope = str(body.get("scope") or "")
        # `scope: ""` a propósito es una conversación sin proyecto; si falta, es un error.
        if scope not in cfg.scopes and body.get("scope") != "":
            raise ValueError(f"scope desconocido: {scope}")
        if not scope:
            _sin_opencode(modelo)
        espacio = body.get("espacio")
        espacio_origen = body.get("espacio_origen")  # quién ocupaba ese id al abrirlo
        if espacio is not None and not re.fullmatch(r"[a-z0-9-]{2,38}", str(espacio)):
            raise ValueError(i18n.t("espacio no válido"))
        if espacio_origen is not None and not re.fullmatch(r"[0-9a-f]{16}", str(espacio_origen)):
            raise ValueError(i18n.t("espacio no válido"))
        esfuerzo = _esfuerzo(body["effort"]) if body.get("effort") is not None else {}
        provisional = _titulo(texto, adjuntos)
        sid = runner.new_session(
            scope, provisional, None, cfg.owner_de(scope) if scope else "", model=modelo
        )
        # El espacio (un plugin) donde se abrió: solo sus conversaciones llevan sus instrucciones.
        if espacio is not None:
            origen = {"espacio_origen": espacio_origen} if espacio_origen else {}
            _cambiar_sesion(sid, {"espacio": espacio, **origen})
        if esfuerzo:
            _cambiar_sesion(sid, {"esfuerzo": {r: n for r, n in esfuerzo.items() if n}})
        rid = await runner.start(sid, texto, adjuntos=adjuntos)
        _marcar_cid(rid, cid)
        _titular(sid, scope, modelo, texto, provisional)
        _mostrar(sid)
        return JSONResponse({"session": store.get("sessions", sid), "run": _run(rid)})

    def _titular(sid: str, scope: str, modelo: str | None, texto: str, provisional: str) -> None:
        # Con un modelo local nada sale del equipo, tampoco para ponerle título con Haiku.
        lista = _fuera_de_claude(scope) if scope and not modelo else []
        en_equipo = any(opencode.es_local(r) for r in [modelo, *lista])
        if titulador is not None and not en_equipo:  # Haiku cambia el provisional por 2-4 palabras
            titulador.lanzar(sid, texto, provisional)

    async def abrir_en_proyecto(scope: str, texto: str, origen: str) -> str:
        """La primera conversación de un proyecto pedido desde otra (`origen`)."""
        provisional = _titulo(texto, [])
        sid = runner.new_session(scope, provisional, None, cfg.owner_de(scope))
        _cambiar_sesion(sid, {"pedidaDesde": origen})
        await runner.start(sid, texto)
        _titular(sid, scope, None, texto, provisional)
        _mostrar(sid)
        return sid

    @protegido(escribe=True)
    async def cambiar_sesion(request: Request) -> Response:
        """Fijar (recordatorio del usuario), ocultar, renombrar o cambiar el modelo de un chat."""
        body = await _json(request)
        sid = request.path_params["id"]
        if store.get("sessions", sid) is None:
            raise KeyError(sid)
        desconocidos = set(body) - {"pinned", "hidden", "model", "title", "espacio", "effort"}
        if desconocidos or not body:
            raise ValueError(
                i18n.t("campos no permitidos o vacío: {0}").format(sorted(desconocidos))
            )
        for campo in ("pinned", "hidden"):
            if campo in body and not isinstance(body[campo], bool):
                raise ValueError(i18n.t("{0} debe ser true o false").format(campo))
        if body.get("pinned") and body.get("hidden"):
            raise ValueError(i18n.t("una conversación no puede estar fijada y oculta a la vez"))
        borrar = {"__delete__": True}
        cambios: dict[str, Any] = {}
        if "espacio" in body:  # solo se quita: entrar en uno no cambia una conversación ya abierta
            if body["espacio"] is not None:
                raise ValueError(i18n.t("espacio solo admite null"))
            cambios["espacio"] = cambios["espacio_origen"] = borrar
        if "title" in body:
            titulo = body["title"].strip() if isinstance(body["title"], str) else ""
            if not titulo:
                raise ValueError(i18n.t("title debe ser un texto no vacío"))
            cambios["title"] = " ".join(titulo.split())[:TITULO_EDITADO_MAX]
        ahora = _ahora().isoformat(timespec="seconds").replace("+00:00", "Z")
        if "model" in body:
            await asyncio.to_thread(codex.estado)
            cambios["model"] = _modelo(body["model"])
            _codex_vale(
                cambios["model"], (store.get("sessions", sid) or {"data": {}})["data"].get("tipo")
            )
            if (store.get("sessions", sid) or {"data": {}})["data"].get("scope") == "":
                _sin_opencode(cambios["model"])
            _mismo_motor(sid, cambios["model"])
            cambios["modelAuto"] = False  # lo eligió el usuario: Ajustes ya no lo pisa
        if "effort" in body:
            await asyncio.to_thread(codex.estado)
            previo = (store.get("sessions", sid) or {"data": {}})["data"].get("esfuerzo") or {}
            juntos = {**previo, **_esfuerzo(body["effort"])}
            cambios["esfuerzo"] = {r: n for r, n in juntos.items() if n}
        if body.get("pinned") is True:  # fijar la saca de las ocultas
            cambios.update({"pinnedAt": ahora, "hiddenAt": borrar})
        elif body.get("pinned") is False:
            cambios["pinnedAt"] = borrar
        if body.get("hidden") is True:  # ocultar la quita de las fijadas
            cambios.update({"hiddenAt": ahora, "pinnedAt": borrar})
        elif body.get("hidden") is False:
            cambios["hiddenAt"] = borrar
        return JSONResponse(_cambiar_sesion(sid, cambios))

    def _respuestas(body: dict[str, Any], maximo: int = RESPUESTAS_MAX) -> list[dict[str, Any]]:
        """Lo que el usuario eligió en la tarjeta, validado y recortado: la tarjeta lo usa
        para marcar lo elegido al recargar, y el modelo recibe el mismo dato en `texto`."""
        brutas = body.get("respuestas")
        if brutas is None:
            return []
        if not isinstance(brutas, list) or len(brutas) > maximo:
            raise ValueError(i18n.t("respuestas debe ser una lista de hasta {n}").format(n=maximo))
        out = []
        for r in brutas:
            elegidas = r.get("elegidas") if isinstance(r, dict) else None
            if not isinstance(elegidas, list) or len(elegidas) > RESPUESTAS_MAX:
                raise ValueError(
                    i18n.t("cada respuesta lleva `elegidas`, una lista de hasta 4 opciones")
                )
            campos = [r.get("header"), r.get("otra") or "", r.get("nota") or "", *elegidas]
            if not all(isinstance(c, str) for c in campos):
                raise ValueError(i18n.t("las respuestas son textos"))
            out.append(
                {
                    "header": r["header"][:40],
                    "elegidas": [e[:500] for e in elegidas],
                    "otra": r.get("otra") or "",
                    "nota": r.get("nota") or "",
                }
            )
        return out

    quitandose: set[str] = set()  # peticiones de `quitar_proyecto` que se están haciendo ahora

    @protegido(escribe=True)
    async def mensaje(request: Request) -> Response:
        body = await _json(request)
        sid = request.path_params["id"]
        sesion = store.get("sessions", sid)
        if sesion is not None and cfg.quitado(sesion["data"].get("scope")):
            # Aquí, y no solo en el runner: antes de conceder un permiso o apuntar una respuesta.
            cuerpo = {"error": "proyecto_quitado", "detalle": i18n.t(proyectos.QUITADO)}
            return JSONResponse(cuerpo, status_code=409)
        if sesion is None:
            raise KeyError(sid)
        texto, adjuntos = _mensaje(body)
        cid = _cid(body)
        previo = _run_de_cid(cid)
        if previo is not None:  # reenvío de un mensaje que el PC ya recibió: la misma respuesta
            return JSONResponse({"run": _run(previo)})
        responde_a = body.get("respondeA")
        # un grupo de preguntas seguidas se contesta con UN mensaje: `respondeA` lleva la
        # lista de ids (de 2 a `GRUPO_MAX`, sin repetir). El run guarda la primera en `respondeA` y
        # el resto en `tambienRespondeA`.
        tambien: list[str] = []
        if isinstance(responde_a, list):
            ids = responde_a
            if (
                not 2 <= len(ids) <= GRUPO_MAX
                or len(set(ids)) != len(ids)
                or not all(isinstance(i, str) and i and len(i) <= 100 for i in ids)
            ):
                raise ValueError(
                    i18n.t("respondeA debe ser un id o una lista de 2 a {0} ids").format(GRUPO_MAX)
                )
            # Todas tienen que ser preguntas de ESTA conversación
            propias = {
                str(p.get("id"))
                for d in store.query("runs", [("session", "==", sid)])
                for p in (d["data"].get("steps") or [])
                if isinstance(p, dict) and p.get("pregunta") and p.get("id")
            }
            if not set(ids) <= propias:
                raise ValueError(
                    i18n.t("respondeA lleva una pregunta que no es de esta conversación")
                )
            responde_a, tambien = ids[0], ids[1:]
        elif responde_a is not None and (
            not isinstance(responde_a, str) or not responde_a or len(responde_a) > 100
        ):
            raise ValueError(i18n.t("respondeA debe ser el id de la pregunta"))
        maximo = GRUPO_MAX if tambien else RESPUESTAS_MAX
        respuestas = _respuestas(body, maximo) if responde_a else []
        # Sin `await` entre esta comprobación y `runner.start` (que escribe el run al momento):
        # dos dispositivos contestando a la vez no cuelan dos respuestas a la misma pregunta.
        contestadas = {responde_a, *tambien}
        if responde_a and any(
            contestadas & {d["data"].get("respondeA"), *(d["data"].get("tambienRespondeA") or [])}
            for d in store.query("runs", [("session", "==", sid)], sin=("steps",))
        ):
            return JSONResponse(
                {"error": "respondida", "detalle": i18n.t("esa pregunta ya tiene respuesta")},
                status_code=409,
            )
        permiso = pedir_permiso.permiso_de(store, sid, responde_a) if responde_a else None
        if permiso is not None:
            # La respuesta a una petición de permiso concede (o no) y el modelo recibe un
            # mensaje fijo; el usuario ve en el chat lo que eligió. `origen` lo saca del `claude`
            # en marcha (con sus reglas viejas): el run nuevo lee las reglas concedidas.
            data = getattr(runner, "data", None) or cfg.data_dir
            visto = texto
            texto = permisos_web.contestar(store, cfg, registro_, sid, permiso, respuestas, data)
            rid = await runner.start(
                sid,
                texto,
                display=visto,
                responde_a=responde_a,
                respuestas=respuestas,
                origen="permiso",
            )
            _marcar_cid(rid, cid)
            _mostrar(sid)
            return JSONResponse({"run": _run(rid)})
        # Antes que el store: al acabar un run, sus pasos se guardan y después dejan de estar aquí
        mirar = getattr(runner, "preguntas_en_curso", None)
        vivas = mirar(sid) if mirar and responde_a else []
        if tambien and any(
            desde_chat.accion_de(store, sid, str(i), clave, vivas)
            for i in (responde_a, *tambien)
            for clave in ("proyecto", quitar_chat.CLAVE)
        ):
            raise ValueError(i18n.t("esa tarjeta se contesta sola, no junto con otras preguntas"))
        proyecto = (
            desde_chat.accion_de(store, sid, responde_a, en_curso=vivas) if responde_a else None
        )
        if proyecto is not None:
            # El botón de crear un proyecto: Claude recibe un mensaje fijo y el usuario ve lo suyo.
            visto, texto = texto, desde_chat.contestar(store, sid, proyecto, respuestas)
            rid = await runner.start(
                sid, texto, display=visto, responde_a=responde_a, respuestas=respuestas
            )
            _marcar_cid(rid, cid)
            _mostrar(sid)
            return JSONResponse({"run": _run(rid)})
        quitando = (
            desde_chat.accion_de(store, sid, responde_a, quitar_chat.CLAVE, vivas)
            if responde_a
            else None
        )
        if (
            quitando is None
            and responde_a
            and not desde_chat.hay_tarjeta(store, sid, responde_a, vivas)
            and quitar_chat.sin_tarjeta(store, sid, respuestas)
        ):
            # Pulsó un botón cuya tarjeta aún no se encuentra (p. ej. tras un reinicio): a Claude
            # no le llega, porque lo contaría como hecho.
            espera = i18n.t("Claude aún está trabajando. Vuelve a pulsar en un momento.")
            return JSONResponse({"error": "espera", "detalle": espera}, status_code=409)
        if quitando is not None:
            # El botón de quitar o recuperar un proyecto: se hace aquí, con lo que se vio en la
            # tarjeta, y Claude solo recibe lo que ha pasado.
            if quitando in quitandose:  # otro dispositivo la acaba de contestar
                return JSONResponse(
                    {"error": "respondida", "detalle": i18n.t("esa pregunta ya tiene respuesta")},
                    status_code=409,
                )
            quitandose.add(quitando)
            try:
                visto = texto
                texto, cambiados = await asyncio.to_thread(
                    quitar_chat.contestar, store, cfg, config_ruta, sid, quitando, respuestas
                )
                if cambiados:
                    al_anadir()
                rid = await runner.start(
                    sid, texto, display=visto, responde_a=responde_a, respuestas=respuestas
                )
            finally:
                quitandose.discard(quitando)
            _marcar_cid(rid, cid)
            _mostrar(sid)
            return JSONResponse({"run": _run(rid), "proyectos": cambiados})
        # `tambien_responde_a` solo va si hay grupo: los runners de siempre no lo conocen
        grupo: dict[str, Any] = {"tambien_responde_a": tambien} if tambien else {}
        opciones: list[dict[str, Any]] = []
        elegida = None
        if isinstance(responde_a, str) and responde_a.startswith(bandeja.ELIGE):
            opciones = bandeja.opciones_de(store, sid, responde_a)
        if opciones:  # eligió entre varias imágenes: a Claude le llega cuál es cada una
            dichas = {e for r in respuestas for e in r["elegidas"]}
            elegida = next((f for f in opciones if f["opcion"] in dichas), None)
            grupo["display"] = texto
            texto = bandeja.texto_eleccion(opciones, elegida, texto)
        rid = await runner.start(
            sid, texto, adjuntos=adjuntos, responde_a=responde_a, respuestas=respuestas, **grupo
        )
        bandeja.apuntar_eleccion(store, sid, opciones, elegida, _ahora())
        _marcar_cid(rid, cid)
        if "borrador" in (store.get("sessions", sid) or {"data": {}})["data"]:  # ya se envió
            _cambiar_sesion(sid, {"borrador": {"__delete__": True}})
        _mostrar(sid)
        return JSONResponse({"run": _run(rid)})

    @protegido(escribe=True)
    async def parar(request: Request) -> Response:
        sid = request.path_params["id"]
        if store.get("sessions", sid) is None:
            raise KeyError(sid)
        return JSONResponse({"parados": await runner.stop(sid)})

    @protegido(escribe=True)
    async def compactar(request: Request) -> Response:
        """Como /compact en Claude Code: resume la conversación para liberar contexto."""
        sid = request.path_params["id"]
        doc = store.get("sessions", sid)
        if doc is None:
            raise KeyError(sid)
        if not doc["data"].get("started"):
            raise ValueError(i18n.t("la conversación aún no tiene nada que compactar"))
        rid = await runner.start(sid, COMPACTAR, display=COMPACTAR)
        return JSONResponse({"run": _run(rid)})

    @protegido(escribe=False)
    async def runs(request: Request) -> Response:
        sid = request.path_params["id"]
        # Los pasos ya los da /mensajes: aquí solo pesarían, y SQLite no los lee.
        docs = store.query("runs", [("session", "==", sid)], sin=("steps",))
        docs.sort(key=lambda d: str(d["data"].get("createdAt") or ""))
        return JSONResponse(docs)

    @protegido(escribe=False)
    async def historial(request: Request) -> Response:
        sid = request.path_params["id"]
        sesion = store.get("sessions", sid)
        if sesion is None:
            raise KeyError(sid)
        persona = str(sesion["data"].get("owner") or sesion["data"].get("agent") or "")
        limite = request.query_params.get("limite")
        desde = request.query_params.get("desde")
        antes = request.query_params.get("antes")
        if limite is None and desde is None:  # sin paginar: todos los turnos, como siempre
            return JSONResponse(
                hilo.mensajes(
                    store.query("runs", [("session", "==", sid)]),
                    persona=persona,
                    etiqueta=registro_.etiqueta_persona,
                )
            )
        # Paginado: los últimos `limite` turnos; con `antes=<run>`, los `limite` anteriores a ese;
        # con `desde=<run>`, ese y todos los siguientes (rehacer lo ya visto). Las cabeceras de
        # todos van sin sus pasos (SQLite no los lee) y solo los de la ventana se leen enteros:
        # abrir una conversación larga cuesta lo mismo que una corta.
        n = int(limite) if limite is not None else HILO_LIMITE_MAX
        if not 1 <= n <= HILO_LIMITE_MAX:
            raise ValueError(i18n.t("limite entre 1 y {0}").format(HILO_LIMITE_MAX))
        cabeceras = store.query("runs", [("session", "==", sid)], sin=("steps",))
        cabeceras.sort(key=lambda d: (str(d["data"].get("createdAt") or ""), d["id"]))
        sitio = {d["id"]: i for i, d in enumerate(cabeceras)}
        if desde is not None:
            if desde not in sitio:
                raise KeyError(desde)
            inicio = sitio[desde]
            runs = store.get_many("runs", [d["id"] for d in cabeceras[inicio:]])
        else:
            if antes is not None and antes not in sitio:
                raise KeyError(antes)
            fin = inicio = sitio[antes] if antes is not None else len(cabeceras)
            # Un turno sin acabar entra siempre en la primera página: el directo escribe en él.
            vivo = next(
                (
                    i
                    for i, d in enumerate(cabeceras)
                    if antes is None and d["data"].get("status") in ("queued", "running")
                ),
                fin,
            )
            runs = []
            bytes_ = 0
            while inicio > 0 and (
                not runs or inicio > vivo or (fin - inicio < n and bytes_ < HILO_PAGINA_BYTES)
            ):
                inicio -= 1
                leidos = store.get_many("runs", [cabeceras[inicio]["id"]])
                runs += leidos
                bytes_ += sum(len(json.dumps(d["data"].get("steps"))) for d in leidos)
            runs.reverse()  # en orden: dos del mismo instante no se cambian de sitio
        return JSONResponse(
            {
                "mensajes": hilo.mensajes(
                    runs, persona=persona, etiqueta=registro_.etiqueta_persona
                ),
                "anteriores": inicio,
            }
        )

    @protegido(escribe=False)
    async def eventos(request: Request) -> Response:
        sid = request.path_params["id"]

        async def flujo() -> AsyncIterator[str]:
            eventos = runner.subscribe(sid).__aiter__()
            # Suscrito antes del primer byte: la web pide al abrirse lo ya acabado, sin hueco.
            siguiente: asyncio.Future[dict[str, Any]] | None = asyncio.ensure_future(
                eventos.__anext__()
            )
            try:
                yield ": conectado\n\n"
                while True:
                    if siguiente is None:
                        siguiente = asyncio.ensure_future(eventos.__anext__())
                    hechos, _ = await asyncio.wait({siguiente}, timeout=KEEPALIVE_S)
                    if await request.is_disconnected():
                        return
                    if not hechos:
                        yield ": ping\n\n"  # latido: Cloudflare no corta el SSE inactivo
                        continue
                    try:
                        ev = siguiente.result()
                    except StopAsyncIteration:
                        return
                    siguiente = None
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            finally:
                if siguiente is not None:
                    siguiente.cancel()

        return StreamingResponse(
            flujo(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # --- dictado por voz -------------------------------------------------

    # Los fallos de voz van con 501 o 428 y no 502/503: la web lee 502/503/530 como «el PC está
    # apagado» (es lo que da el túnel).
    # Hilos propios: una cola de dictados no ocupa los del login (scrypt) ni los del resto.
    hilos_voz = ThreadPoolExecutor(max_workers=2, thread_name_prefix="bandeja-voz")
    # Los parciales van en su propio hilo: nunca hacen cola delante del texto final.
    hilos_vivo = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bandeja-voz-vivo")
    # Quien espera la pasada final de large-v3 no ocupa un hilo del texto ni del final.
    hilos_final = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bandeja-voz-espera")
    llegada_vivo: dict[str, float] = {}  # id de grabación → llegada de su primer trozo
    registro_dictado = dictado_log.RegistroDictado(dictado_log.carpeta_por_defecto(cfg.data_dir))

    # retraso, rtt, cada, ventana y, cola (en el núcleo) y red (lo que sobra del rtt)
    NAV = re.compile(
        r"(-?\d{1,7}|-),(-?\d{1,7}|-),(-?\d{1,7}|-),(-?\d{1,7}|-)(?:,(-?\d{1,7}|-),(-?\d{1,7}|-))?"
    )

    def _marcar_pasada(
        id_: str,
        parte: int,
        res: dict[str, Any],
        t0: float,
        final: bool,
        nav: str = "",
        cola: int | None = None,
        via: str = "http",
        disp: str = "-",
    ) -> None:
        """Una línea por pasada del dictado en vivo: con ella se mide en producción cuánto
        va el texto por detrás de la voz. El primer trozo llega ~0,25 s después de empezar a
        hablar; lo escrito hasta la última palabra va `retraso_aprox` s detrás de ella."""
        t_ini = llegada_vivo.get(id_)
        if final:
            llegada_vivo.pop(id_, None)
        ahora = time.monotonic()
        palabras = res.get("palabras") or []
        retraso = None
        if t_ini is not None and palabras:
            retraso = (ahora - t_ini) + 0.25 - float(palabras[-1].get("fin", 0.0))
        # Lo que midió el navegador en la pasada anterior (`nav`: retraso, ida y vuelta,
        # cada cuánto entrega un trozo y ventana, en ms) y en qué se fue esta pasada
        # (decodificar, VAD, oído).
        m = NAV.fullmatch(nav)
        t = res.get("tiempos") or {}
        formato = (
            "dictado vivo id=%s parte=%d audio=%.2f s pasada=%d ms palabras=%d retraso_aprox=%s"
            " ventana=%.2f s decod=%s vad=%s oido=%s"
            " cola=%s via=%s disp=%s nav_cola=%s nav_red=%s"
            " nav_retraso=%s nav_rtt=%s nav_cada=%s nav_ventana=%s"
        )
        args = (
            id_[:8],
            parte,
            float(res.get("segundos") or 0.0),
            round((ahora - t0) * 1000),
            len(palabras),
            f"{retraso:.2f} s" if retraso is not None else "-",
            float(res.get("ventana") or 0.0),
            *(t.get(k, "-") for k in ("decodificar", "vad", "oido")),
            cola if cola is not None else "-",
            via,
            disp,
            *(((g or "-") for g in m.groups()[4:]) if m else ("-",) * 2),
            *(((g or "-") for g in m.groups()[:4]) if m else ("-",) * 4),
        )
        log.info(formato, *args)
        # Copia en un fichero propio por mes (journald solo guarda ~3 días).
        registro_dictado.escribir(formato % args)

    def _titular_gpu() -> str | None:
        """Quién tiene el turno de GPU (`gpu/main`): diagnostica retrasos del dictado."""
        d = store.get("gpu", "main")
        h = (d or {"data": {}})["data"].get("holder")
        if not isinstance(h, dict):
            return None
        return i18n.t("{0} ({1}, desde {2})").format(h.get("task"), h.get("by"), h.get("since"))

    voz_gpu.TITULAR_GPU = _titular_gpu
    voz_gpu.NO_CONGELAR_CONFIG = list(cfg.gpu_no_congelar)
    grabaciones = Grabaciones()
    # El proveedor de voz lo elige el usuario la primera vez que dicta; `transcriptor`
    # fijo (tests, o quien embebe la app) se salta la elección.
    voz = voz_config.GestorVoz(
        store,
        Claves(cfg.claves_path),
        registro_,
        defecto=cfg.voz,
        fijo=transcriptor,
        detectar=detectar_equipo or equipo.detectar,
        nombres=tuple(s.name for s in cfg.scopes.values() if s.name),
    )

    def _preparar_voz(transcriptor: Any, sid: str) -> None:
        """Los nombres de la conversación (los últimos `VOZ_TURNOS` turnos) y el modelo."""
        try:  # los nombres son un extra: sin ellos se dicta igual
            cabeceras = store.query("runs", [("session", "==", sid)], sin=("steps",)) if sid else []
            cabeceras.sort(key=lambda d: str(d["data"].get("createdAt") or ""))
            turnos = hilo.mensajes(
                store.get_many("runs", [d["id"] for d in cabeceras[-VOZ_TURNOS:]])
            )
            escritos = [
                str(p.get("text") or "")
                for m in reversed(turnos)
                for p in reversed(m["steps"])
                if isinstance(p, dict) and p.get("type") == "text"
            ]
            voz.poner_conversacion(
                voz_vocabulario.de_conversacion(escritos, [str(m["texto"]) for m in turnos])
            )
            # Ya: el texto en vivo pidió su transcriptor antes que esto y no lo vuelve a pedir.
            voz.actual()
        except Exception:
            log.warning(
                i18n.t("no se pudieron sacar los nombres de la conversación"), exc_info=True
            )
        transcriptor.preparar()

    @protegido(escribe=True)
    async def voz_preparar(request: Request) -> Response:
        transcriptor = await asyncio.to_thread(voz.actual)
        if transcriptor is None:
            return voz_config.configurar()
        # Se carga en segundo plano: la respuesta vuelve ya y la grabación no espera.
        carga = asyncio.get_running_loop().run_in_executor(
            hilos_voz, _preparar_voz, transcriptor, request.query_params.get("sesion") or ""
        )
        carga.add_done_callback(lambda f: f.exception())  # un fallo saldrá al transcribir
        return JSONResponse(
            {
                "ok": True,
                "en_vivo": bool(getattr(transcriptor, "en_vivo", True)),
                # El texto en vivo puede ir por una conexión continua (`/api/voz/ws`)
                "ws": voz_ws.disponible(),
                # Idiomas en los que al parar se repasa la frase entera
                "refinar": list(getattr(transcriptor, "refina", ())),
            }
        )

    def _apagando() -> Response:
        return JSONResponse(
            {
                "error": i18n.t(
                    "Scroll Builder se está reiniciando; vuelve a intentarlo en unos segundos."
                )
            },
            status_code=503,
            headers={"Retry-After": "5"},
        )

    @protegido(escribe=True)
    async def voz_final(request: Request) -> Response:
        """El texto de large-v3 de todo el dictado, al parar (`voz_final.py`): lo que se
        transcribió en segundo plano mientras se hablaba y la cola que faltaba. `{"texto": ""}` si
        no hay pasada final (otro idioma, apagada) o no acabó a tiempo: la web se queda con lo que
        ya se veía."""
        transcriptor = await asyncio.to_thread(voz.actual)
        final = getattr(transcriptor, "final", None)
        id_ = request.query_params.get("id") or ""
        if final is None or not ID_GRABACION.fullmatch(id_):
            return JSONResponse({"texto": ""})
        t0 = time.monotonic()
        res = await asyncio.get_running_loop().run_in_executor(
            hilos_final, final.esperar, id_, FINAL_ESPERA_S
        )
        espera = round((time.monotonic() - t0) * 1000)
        # Una línea por dictado, en el registro del dictado: con ella se mide en producción cuánto
        # espera quien dicta tras soltar el micro (la pasada final y su cola).
        formato = "dictado final id=%s espera=%d ms trozos=%s palabras=%d"
        args = (
            id_[:8],
            espera,
            res["trozos"] if res else "-",
            len(str(res["texto"]).split()) if res else 0,
        )
        log.info(formato, *args)
        registro_dictado.escribir(formato % args)
        return JSONResponse({"texto": res["texto"] if res else "", "espera_ms": espera})

    @protegido(escribe=True)
    async def voz_transcribir(request: Request) -> Response:
        transcriptor = await asyncio.to_thread(voz.actual)
        if transcriptor is None:
            return voz_config.configurar()
        trozos, total = [], 0
        async for trozo in request.stream():
            total += len(trozo)
            if total > AUDIO_MAX:
                return JSONResponse(
                    {"error": i18n.t("El audio es demasiado largo.")}, status_code=413
                )
            trozos.append(trozo)
        audio = b"".join(trozos)
        if not audio:
            raise ValueError(i18n.t("audio vacío"))
        grabaciones.soltar(request.query_params.get("id") or "")  # la del texto en vivo, si la hubo
        # Si el texto en vivo falló a medias, la web pide solo lo que le falta.
        try:
            desde = float(request.query_params.get("desde") or 0)
        except ValueError:
            desde = 0.0
        if not math.isfinite(desde) or desde < 0:
            desde = 0.0
        try:
            bucle = asyncio.get_running_loop()
            return JSONResponse(
                await bucle.run_in_executor(hilos_voz, transcriptor.transcribir, audio, desde)
            )
        except (asyncio.CancelledError, CancelledError):
            # Un apagado limpio cancela el trabajo en curso: antes salía un 500 (CancelledError no
            # es un `Exception`). Si cancelaron el trabajo (el pool), es un «vuelve a intentarlo»;
            # si cancelaron esta petición (`cancelling() > 0`), la cancelación sigue su camino.
            tarea = asyncio.current_task()
            if tarea is not None and tarea.cancelling() > 0:
                raise
            return _apagando()
        except RuntimeError as exc:
            if "shutdown" in str(exc).lower():  # el pool ya no acepta trabajo: el servidor se apaga
                return _apagando()
            return JSONResponse({"error": str(exc)}, status_code=501)

    @protegido(escribe=True)
    async def voz_parcial(request: Request) -> Response:
        """Texto mientras se graba. La web sube solo lo nuevo (`parte` 0, 1,
        2…) de la grabación `id` y dice desde qué segundo le falta texto (`desde`). La última, al
        parar, lleva `fin=1`: transcribe con reintentos. Reenviar la última `parte` es idempotente
        (la web lo hace si se le perdió la respuesta)."""
        transcriptor = await asyncio.to_thread(voz.actual)
        if transcriptor is None:
            return voz_config.configurar()
        if not getattr(transcriptor, "en_vivo", True):  # la nube no da texto en vivo
            return JSONResponse(
                {"error": i18n.t("Este proveedor no da texto en vivo.")}, status_code=501
            )
        q = request.query_params
        id_ = q.get("id") or ""
        if not ID_GRABACION.fullmatch(id_):
            raise ValueError(i18n.t("id de grabación inválido"))
        try:
            parte = int(q.get("parte") or 0)
        except ValueError as exc:
            raise ValueError(i18n.t("parte inválida")) from exc
        try:
            desde = float(q.get("desde") or 0)
        except ValueError:
            desde = 0.0
        if not math.isfinite(desde) or desde < 0:
            desde = 0.0
        idioma = q.get("idioma")
        trozos, total = [], 0
        async for trozo in request.stream():
            total += len(trozo)
            if total > AUDIO_MAX:
                return JSONResponse(
                    {"error": i18n.t("El audio es demasiado largo.")}, status_code=413
                )
            trozos.append(trozo)
        datos = b"".join(trozos)
        final = q.get("fin") == "1"
        # La final no suelta la grabación: si a la web se le pierde la respuesta (el PC se reinicia
        # a medias, corte de Internet), reenvía la misma parte y encuentra el audio. Tras la final
        # no admite partes nuevas y caduca sola.
        try:
            audio = grabaciones.anadir(id_, parte, datos, final=final)
        except FueraDeOrden:
            return JSONResponse(
                {"error": i18n.t("Falta un trozo de la grabación.")}, status_code=409
            )
        except ValueError:
            return JSONResponse({"error": i18n.t("El audio es demasiado largo.")}, status_code=413)
        try:
            voz_prioridad.dictando()
            bucle = asyncio.get_running_loop()
            t_pasada = time.monotonic()
            if parte == 0:
                if len(llegada_vivo) >= 32:  # una grabación abandonada no se queda para siempre
                    llegada_vivo.pop(next(iter(llegada_vivo)), None)
                llegada_vivo[id_] = t_pasada
            marcas: list[float] = []

            idioma_ok = idioma if idioma in IDIOMAS else None
            anotar = getattr(transcriptor, "pasada_vista", None)

            def pasada() -> dict[str, Any]:
                marcas.append(time.monotonic())
                if anotar is not None and final:
                    anotar(id_, audio, idioma_ok, True)  # la cola se transcribe a la vez
                r: dict[str, Any] = transcriptor.parcial(audio, desde, idioma_ok, final)
                if anotar is not None:
                    anotar(id_, audio, idioma_ok, final, r)
                return r

            res = await bucle.run_in_executor(hilos_vivo, pasada)
            # Cuánto esperó la pasada dentro del núcleo (el hilo del oído ocupado) y cuánto
            # tardó; la web resta ambos de la ida y vuelta para saber lo que fue red.
            cola = round((marcas[0] - t_pasada) * 1000)
            res["servidor"] = {"cola": cola, "pasada": round((time.monotonic() - marcas[0]) * 1000)}
            _marcar_pasada(
                id_,
                parte,
                res,
                t_pasada,
                final,
                q.get("nav") or "",
                cola=cola,
                disp=dictado_log.dispositivo(request.headers.get("user-agent")),
            )
            return JSONResponse(res)
        except RuntimeError as exc:
            return JSONResponse({"error": str(exc)}, status_code=501)

    voz_ctx = voz_ws.Contexto(
        token_de=lambda c: token_de(c, cfg),
        cookie_valida=auth.cookie_valida,
        csrf_valido=auth.csrf_valido,
        transcriptor=voz.actual,
        grabaciones=grabaciones,
        hilos=hilos_vivo,
        marcar=_marcar_pasada,
        llegada_vivo=llegada_vivo,
        idiomas=IDIOMAS,
        tope_bytes=AUDIO_MAX_S * MUESTREO * 2,  # PCM de 16 bits
    )

    async def voz_continua(ws: WebSocket) -> None:
        """Texto en vivo por una conexión continua (`voz_ws.py`)."""
        if not voz_ws.disponible():
            await ws.close(code=1008)
            return
        await voz_ws.servir(ws, voz_ctx)

    @protegido(escribe=False)
    async def ver_uso(request: Request) -> Response:
        """Uso de la suscripción de Claude. Con un dato viejo, lanza un sondeo en segundo
        plano (o sigue el que ya corre) y devuelve lo que hay: la web vuelve a preguntar pronto."""
        ahora = _ahora()
        dato = uso.leer(store, ahora)
        # Ritmo real de la semana (fracción por hora, lo da una extensión) y cuándo se
        # agota.
        semanal = dato["windows"].get(uso.VENTANA_SEMANAL)
        ritmo = registro_.ritmo_uso(nucleo, ahora) if semanal else None
        dato["pendiente"] = ritmo
        dato["agotaAt"] = (
            uso.agota_at(float(semanal.get("utilization") or 0), ritmo, ahora) if semanal else None
        )
        dato["sondeando"] = bool(sondeo_uso and uso.viejo(dato, _ahora()) and sondeo_uso())
        dato["lecturaApagada"] = uso.lectura_apagada(store)
        dato["conClave"] = uso.con_clave()
        return JSONResponse(dato)

    @protegido(escribe=False)
    async def cambios(request: Request) -> Response:
        desde = int(request.query_params.get("desde") or 0)
        seq, lista = store.changes_since(desde)
        return JSONResponse({"seq": seq, "cambios": [list(c) for c in lista]})

    nucleo = Nucleo(
        store=store,
        cfg=cfg,
        runner=runner,
        protegido=protegido,
        leer_json=_json,
        version=_version,
        ahora=_ahora,
        registro=registro_,
    )
    nucleo.extra["voz"] = voz  # las extensiones (Reunión) piden el Whisper al mismo gestor
    # «Publicar»: el enlace de una web privada que sirve desde otro aparato.
    nucleo.extra["direccion_publica"] = lambda: cuentas_web.direccion_publica(
        acceso_.host_movil(), base_hosts
    )

    def _version_valida(ruta: str, v: str) -> bool:
        """`/static/x?v=…` vale si `v` es la huella actual del fichero (la de `index.html`);
        `/ext/<ext>/x?v=…`, si es la de su extensión (la que da `/api/yo`)."""
        if ruta.startswith("/static/"):
            carpeta, rel = static_dir, ruta[len("/static/") :]
            huella = _huella_fichero
        elif ruta.startswith("/ext/"):
            nombre, _, rel = ruta[len("/ext/") :].partition("/")
            carpeta_ext = next((c for n, c in registro_.estaticos() if n == nombre), None)
            ext = next((e for e in registro_.extensiones if e.nombre == nombre), None)
            if carpeta_ext is None or ext is None:
                return False
            return _dentro(carpeta_ext, rel) is not None and v == registro_.huella(ext)
        else:
            return False
        fichero = _dentro(carpeta, rel)
        return fichero is not None and huella(fichero) == v

    async def index(request: Request) -> Response:
        web_actual()  # recuerda esta versión: la página podrá preguntar qué cambió después
        html = _index_versionado(static_dir, registro_.estaticos())
        dentro = auth.cookie_valida(token_de(request, cfg))
        if not dentro and request.headers.get("sec-fetch-site") != "cross-site":
            # Sin sesión sale ya el acceso, sin esperar a `/api/yo`, y la raíz no parpadea antes.
            # Desde otra web no se sabe (la cookie, `SameSite=Strict`, no viaja): «Cargando…».
            html = html.replace('<div id="root">', '<div id="root" hidden>', 1)
            html = html.replace('class="login" hidden>', 'class="login">', 1)
        elif dentro and cfg.aviso_fijo:
            aviso = f'<p class="aviso-fijo" role="note">{escape(i18n.t(cfg.aviso_fijo))}</p>'
            html = html.replace('<div id="root">', aviso + '<div id="root">', 1)
        return HTMLResponse(
            html, headers={"Cache-Control": "no-cache", "Vary": "Cookie, Sec-Fetch-Site"}
        )

    claves_opencode = opencode.Claves(cfg.opencode_claves)
    catalogo_opencode = opencode.Catalogo()
    subs = suscripciones.Suscripciones(store, claves_opencode)

    @protegido(escribe=True)
    async def al_renovar(request: Request) -> Response:
        """«Enviar cuando se renueve» (POST, un toque) y deshacerlo (DELETE)."""
        sid = request.path_params["id"]
        if store.get("sessions", sid) is None:
            raise KeyError(sid)
        if request.method == "DELETE":
            runner.al_renovar.anular(sid)
        else:
            runner.al_renovar.programar(sid, str((await _json(request)).get("run") or ""))
        return JSONResponse({"session": store.get("sessions", sid)})

    rutas = [
        Route("/", index),
        Route("/login", login, methods=["POST"]),
        Route("/logout", logout, methods=["POST"]),
        Route("/api/yo", yo),
        Route("/api/github", github),
        Route("/api/salud", salud),
        Route("/api/scopes", scopes),
        Route("/api/bandeja", ver_bandeja),
        Route("/api/feed/visto", ver_feed, methods=["POST"]),
        Route("/sw.js", service_worker),
        Route("/api/push/clave", push_clave),
        Route("/api/push/suscribir", push_suscribir, methods=["POST"]),
        Route("/api/push/baja", push_baja, methods=["POST"]),
        Route("/api/vistas/uso", uso_vistas, methods=["POST"]),
        Route("/api/push/probar", push_probar, methods=["POST"]),
        Route("/api/datos", datos),
        Route("/api/tareas", tareas),
        Route("/api/tareas/{id}", tarea),
        Route("/api/tareas/{id}", editar_tarea, methods=["PATCH"]),
        Route("/api/tareas/{id}/pregunta", pregunta_de_tarea),
        Route("/api/tareas/{id}/responder", responder, methods=["POST"]),
        Route("/api/tareas/{id}/tu-decides", tu_decides, methods=["POST"]),
        Route("/api/encargos/{id}/lanzar", lanzar_encargo, methods=["POST"]),
        Route("/api/encargos/{id}/descartar", descartar_encargo, methods=["POST"]),
        Route("/api/tareas/{id}/posponer", posponer, methods=["POST"]),
        Route("/api/tareas/{id}/algun-dia", algun_dia, methods=["POST"]),
        Route("/api/sesiones", sesiones),
        Route("/api/sesiones/buscar", buscar_sesiones),
        Route("/api/sesiones", nueva_sesion, methods=["POST"]),
        Route("/api/sesiones/{id}", cambiar_sesion, methods=["PATCH"]),
        Route("/api/sesiones/{id}/mensajes", mensaje, methods=["POST"]),
        Route("/api/sesiones/{id}/mensajes", historial),
        Route("/api/sesiones/{id}/runs", runs),
        Route("/api/sesiones/{id}/parar", parar, methods=["POST"]),
        Route("/api/sesiones/{id}/al-renovar", al_renovar, methods=["POST", "DELETE"]),
        Route("/api/sesiones/{id}/compactar", compactar, methods=["POST"]),
        Route("/api/sesiones/{id}/eventos", eventos),
        Route("/api/adjuntos", subir_adjunto, methods=["POST"]),
        Route("/api/adjuntos/{id}", ver_adjunto),
        Route("/api/visuales/{id}", ver_visual),
        Route("/api/visuales/{id}/vista", ver_vista_visual),
        Route("/api/visuales/{id}/paginas", paginas_visual),
        Route("/api/visuales/{id}/pagina/{n:int}", ver_pagina_visual),
        Route("/api/visuales/{id}/enlace", enlace_visual),
        Route("/api/visuales/{id}/veredicto", veredicto_visual, methods=["POST"]),
        Route("/api/cambios", cambios),
        Route("/api/uso", ver_uso),
        # Las suscripciones (Claude, OpenCode Go, Codex) y cuál es la principal.
        *suscripciones.rutas(
            subs,
            protegido=protegido,
            leer_json=_json,
            version=_version,
        ),
        Route("/api/voz/preparar", voz_preparar, methods=["POST"]),
        Route("/api/voz/transcribir", voz_transcribir, methods=["POST"]),
        Route("/api/voz/parcial", voz_parcial, methods=["POST"]),
        Route("/api/voz/final", voz_final, methods=["POST"]),
        WebSocketRoute("/api/voz/ws", voz_continua),
        # Calidad frente a precio de los modelos (web/pareto.js).
        *pareto.rutas(protegido=protegido),
        # Ajustes: modelos por tipo de tarea.
        *modelos_web.rutas(
            store,
            claude=cfg.chat_models,
            claves=claves_opencode,
            catalogo=catalogo_opencode,
            cuotas=subs.estado,
            protegido=protegido,
            leer_json=_json,
            version=_version,
        ),
        # Las tareas automáticas (apagadas de serie).
        *automaticas_web.rutas(nucleo),
        # «En directo»: lo que corre de verdad y lo que espera a la persona.
        *directo_web.rutas(nucleo),
        *directo_mandos.rutas(nucleo),
        *directo_concurrencia.rutas(nucleo),
        *directo_semana.rutas(nucleo),
        *cancelar_web.rutas(nucleo),
        # Ajustes: las comprobaciones de GitHub de cada proyecto (solo lectura).
        *ci_web.rutas(nucleo),
        *comprobar_web.rutas(nucleo),
        # La limpieza del tablero: propone qué sobra; la persona acepta o descarta.
        *limpieza_web.rutas(nucleo),
        # Ajustes: regla de brevedad de las conversaciones.
        *brevedad_web.rutas(store, protegido=protegido, leer_json=_json, version=_version),
        *asesor_web.rutas(nucleo),
        *pedir_estrella.rutas(store, protegido=protegido),
        *barra.rutas(store, protegido=protegido, leer_json=_json),
        # Ajustes: desarrollo con OpenCode, cadenas de modelos por tipo.
        *opencode_web.rutas(
            store,
            claves_opencode,
            getattr(runner, "estado_opencode", lambda: None)(),
            catalogo=catalogo_opencode,
            protegido=protegido,
            leer_json=_json,
            version=_version,
        ),
        *voz_config.rutas(voz, protegido=protegido, leer_json=_json),
        # Telemetría opt-in: apagada hasta que la persona la activa.
        *telemetria_web.rutas(
            telemetria or Telemetria(cfg.data_dir), protegido=protegido, leer_json=_json
        ),
        # Los permisos «siempre» que concede el usuario a las sesiones.
        *permisos_web.rutas(store, protegido=protegido, leer_json=_json),
        # Ajustes: «Solo la carpeta del proyecto».
        *solo_carpeta_web.rutas(cfg, protegido=protegido, leer_json=_json),
        # Añadir proyectos desde la web (primer uso).
        *proyectos_web.rutas(
            store,
            cfg,
            config_ruta,
            protegido=protegido,
            leer_json=_json,
            al_anadir=al_anadir,
        ),
        # Crear un proyecto hablando: su borrador y «Crear proyecto».
        *hablado_web.rutas(
            store,
            cfg,
            config_ruta,
            runner,
            protegido=protegido,
            leer_json=_json,
            al_anadir=al_anadir,
        ),
        # Detrás: `/api/proyectos/{id}` no tapa a `/api/proyectos/candidatos`.
        *ajustes_proyecto_web.rutas(nucleo),
        *versiones_web.rutas(nucleo),
        # La bienvenida: agentes, proyectos y análisis con marca y objetivos.
        *bienvenida_web.rutas(
            store,
            cfg,
            config_ruta,
            runner,
            frena=lambda scope: registro_.frena_run(store, {"scope": scope}),
            protegido=protegido,
            leer_json=_json,
        ),
        # Ajustes: el idioma de la app.
        *i18n_web.rutas(cfg, config_ruta, protegido=protegido, leer_json=_json),
        # Ajustes: cómo se entra desde fuera.
        *acceso_web.rutas(acceso_, protegido=protegido, leer_json=_json),
        # Llevar una conversación sin proyecto a un proyecto.
        *llevar.rutas(store, runner, cfg, mostrar=_mostrar, protegido=protegido, leer_json=_json),
        # El menú «/» del chat: las skills de cada proyecto.
        *skills.rutas(
            store,
            cfg,
            skills.Skills(cfg, getattr(runner, "claude_bin", "claude")),
            protegido=protegido,
            de_plugins=registro_.skills,
        ),
        # Conectar un móvil con un QR.
        *movil.rutas(
            codigos_movil or movil.Movil(),
            acceso_,
            pagina=static_dir / "movil.html",
            abrir_sesion=abrir_sesion,
            protegido=protegido,
            leer_json=_json,
        ),
        # Entrar con una cuenta y ver tus equipos.
        *cuentas_web.rutas(
            cuentas_,
            pagina=static_dir / "cuenta.html",
            direccion=lambda: cuentas_web.direccion_publica(acceso_.host_movil(), base_hosts),
            segura=_cookie_secure,
            con_sesion=lambda r: auth.cookie_valida(token_de(r, cfg)),
            de_confianza=lambda r: auth.confianza_valida(
                r.cookies.get(nombre_cookie(cfg, COOKIE_CONFIANZA))
            ),
            abrir_sesion=abrir_sesion,
            comprobar_password=comprobar_password,
            poner_password=auth.cambiar_password,
            protegido=protegido,
            leer_json=_json,
            acceso=acceso_,
            cookie_intento=nombre_cookie(cfg, cuentas_web.COOKIE_INTENTO),
        ),
        *actualizaciones_web.rutas(protegido=protegido, leer_json=_json),
        *cola_web.rutas(nucleo),
        # Lo de cada extensión: sus rutas y sus ficheros (las vistas los cargan de /ext/<nombre>/).
        *_rutas_de_extensiones(registro_, nucleo),
        *(
            Mount(f"/ext/{nombre}", i18n_web.Estaticos(directory=carpeta), name=f"ext-{nombre}")
            for nombre, carpeta in registro_.estaticos()
        ),
        # Los logos de las suscripciones: los mismos ficheros que usa Integraciones.
        Mount("/static/logos", StaticFiles(directory=LOGOS_DIR), name="logos"),
        Mount("/static", i18n_web.Estaticos(directory=static_dir), name="static"),
    ]
    app = Starlette(
        routes=rutas,
        lifespan=lifespan,
        middleware=[
            # La lista se pide en cada petición: el host de un túnel nuevo entra sin reiniciar.
            Middleware(HostsPermitidos, hosts=lambda: [*base_hosts, *acceso_.hosts()]),
            # /api/datos pesa ~0,9 MB. Starlette no comprime text/event-stream: el SSE no se toca.
            Middleware(GZipMiddleware, minimum_size=1000, compresslevel=4),
            Middleware(CabecerasHtml, version_valida=_version_valida),
            Middleware(actualizacion.Conexiones),
        ],
    )
    # El servidor carga la voz al arrancar (oído siempre encendido): `cli` lo llama en su lifespan.
    app.state.precargar_voz = voz.precargar

    def precargar_modelos() -> None:  # así el selector abre con todos los proveedores a la vez
        with contextlib.suppress(Exception):
            subs.estado()  # las cuotas se piden aparte: que ya estén al abrirlo
            modelos_web.catalogo_de_chat(cfg.chat_models, claves_opencode, catalogo_opencode)

    app.state.precargar_modelos = precargar_modelos
    # Los proyectos que se piden desde un chat: `cli` lo deja corriendo en su lifespan.
    app.state.creador = atender.Creador(
        nucleo, config_ruta, al_anadir=al_anadir, abrir=abrir_en_proyecto
    )
    return app
