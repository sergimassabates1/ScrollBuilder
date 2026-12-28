"""La extensión «Plugins» de la Bandeja: instalar, abrir y publicar plugins.

Las rutas están en `docs` del contrato; todas con la sesión de la Bandeja y las que escriben con
CSRF. Lo importante de `GET /api/plugins/{id}/marco`: sale con `CSP_HTML` (`sandbox
allow-scripts`, sin red), así que el HTML del plugin corre en un origen opaco, sin la cookie ni la
API, y solo habla con la web por `postMessage`. El puente va **antes** de cualquier byte del
plugin. La web está en `plugins_web/`.

Se carga con `extensiones = ["bandeja.plugins_ext:extension"]`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic, time
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from bandeja import gastos_ia, i18n, plugins_mcp, plugins_publicar
from bandeja.app import CSP_HTML, CSP_SVG, CSP_VISUAL
from bandeja.estrellas import Estrellas, Pedir, incluidos
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, PaqueteClaude, Vista
from bandeja.plugins import (
    MEDIO_MAX,
    PREFIJO,
    ErrorPlugin,
    FuenteGitHub,
    Plugins,
    _escribir,
    leer_origen,
    repo_bloqueado,
)
from bandeja.redes import ErrorRed, Medio
from bandeja.redes import servicio as servicio_redes
from bandeja.telemetria import Telemetria

if TYPE_CHECKING:
    from bandeja.config import Config

FAVORITOS_MAX = 500
Handler = Callable[[Request], Awaitable[Response]]
WEB = Path(__file__).resolve().parent / "plugins_web"
ICONO = (
    '<path d="M5.5 2.5a1.5 1.5 0 0 1 3 0V4H11v2.5h1a1.5 1.5 0 0 1 0 3h-1V12H8.5v-1a1.5 1.5 0 0 0'
    '-3 0v1H3V9.5h1a1.5 1.5 0 0 0 0-3H3V4h2.5z" fill="none" stroke="currentColor" '
    'stroke-width="1.4" stroke-linejoin="round"/>'
)
CATALOGO_S = 600.0
# Las descargas cuestan una consulta por plugin y GitHub admite 60 por hora sin cuenta: se piden las
# de los primeros y se guardan una hora.
FICHAS_S = 3600.0
FICHAS_MAX = 15
ICONOS_MAX = 200
ICONOS_A_LA_VEZ = 4
ICONOS_PAUSA_S = 60.0
FICHAS_PAUSA_S = 900.0

# Los colores de `web/styles.css` que un plugin puede usar (un test los compara).
_CLARO = (
    "--bg:#f7f7f9;--panel:#ffffff;--line:#e4e5ea;--hover:#f0f0f4;--text:#1c1d21;--muted:#6c7079;"
    "--faint:#9a9ea7;--accent:#5e6ad2;--accent-soft:rgba(94,106,210,.12);--on-accent:#ffffff;"
    "--ok:#3d9f6f;--urgent:#e0612f;--s-prog:#d9a520;--s-q:#a254c9;color-scheme:light"
)
_OSCURO = (
    "--bg:#0f1012;--panel:#16171a;--line:#25272c;--hover:#1d1f23;--text:#e7e8eb;--muted:#8d929b;"
    "--faint:#5f636b;--accent:#7c86ea;--accent-soft:rgba(124,134,234,.16);--on-accent:#0f1012;"
    "--ok:#4cb782;--urgent:#f07b4f;--s-prog:#e9b949;--s-q:#c38ae6;color-scheme:dark"
)
_FUENTES = (
    '--font:"Inter",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;'
    '--mono:"JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,monospace'
)
_PUENTE = """(function(){
var n=0,espera={},oyen=[];
var q=/[?&]tema=(claro|oscuro)\\b/.exec(location.search);
if(q)document.documentElement.setAttribute("data-tema",q[1]);
addEventListener("message",function(e){
var d=e.data;
if(e.source!==parent||!d||d.bandeja!==1)return;
if(d.aviso==="tema"){if(d.tema==="claro"||d.tema==="oscuro"){q=[0,d.tema];
document.documentElement.setAttribute("data-tema",d.tema);}return;}
if(d.aviso==="cambio"){oyen.forEach(function(f){try{f();}catch(x){console.error(x);}});return;}
if(!espera[d.n])return;
var p=espera[d.n];delete espera[d.n];
if(d.error!==undefined&&d.error!==null)p[1](new Error(d.error));else p[0](d.resultado);
});
var tocado=0;["input","click","drop","pointerup","keydown"].forEach(function(t){
addEventListener(t,function(e){
if(tocado||(t!=="input"&&!e.isTrusted)||/^(Tab|Shift|Control|Alt|Meta|Escape)$/.test(e.key))return;
tocado=1;
parent.postMessage({bandeja:1,escrito:true},"*");},true);});
function pedir(metodo,args){return new Promise(function(ok,ko){
var i=++n;espera[i]=[ok,ko];
parent.postMessage({bandeja:1,n:i,metodo:metodo,args:args},"*");
});}
window.bandeja=Object.freeze({
tareas:function(){return pedir("tareas.leer",{});},
gastos:function(){return pedir("gastos.leer",{});},
leer:function(){return pedir("datos.leer",{});},
entregas:function(){return pedir("datos.entregas",{});},
medios:function(){return pedir("datos.medios",{});},
medio:function(nombre){return pedir("datos.medio",{nombre:nombre});},
contexto:function(c){return pedir("chat.contexto",c||{});},
enlace:function(url){return pedir("enlaces.proponer",{url:url});},
descargar:function(nombre){return pedir("datos.descargar",{nombre:nombre});},
subir:function(nombre,fichero){return pedir("medios.subir",{nombre:nombre,fichero:fichero});},
alCambiar:function(f){if(typeof f==="function")oyen.push(f);},
leerConVersion:function(){return pedir("datos.leer",{version:true});},
guardar:function(obj,version){var a={datos:obj};if(version!==undefined)a.version=version;
return pedir("datos.guardar",a);},
proponer:function(texto){return pedir("chat.proponer",{texto:texto});},
avisar:function(a){return pedir("avisos.programar",a||{});},
redes:function(){return pedir("redes.ver",{});},
conectarRed:function(red){return pedir("redes.conectar",{red:red});},
publicar:function(p){return pedir("redes.publicar",p||{});},
cifras:function(p){return pedir("redes.cifras",p||{});},
get tema(){return q?q[1]:matchMedia("(prefers-color-scheme:dark)").matches?"oscuro":"claro";},
get idioma(){return window.bandejaIdioma;}
});
})();"""
CABEZA = (
    '<!doctype html><meta charset="utf-8">'
    f"<style>:root{{{_FUENTES};{_CLARO}}}"
    f'@media (prefers-color-scheme:dark){{:root:not([data-tema="claro"]){{{_OSCURO}}}}}'
    f':root[data-tema="oscuro"]{{{_OSCURO}}}</style>'
    f"<script>{_PUENTE}</script>\n"
)
_DOCTYPE = re.compile(r"\A\s*<!doctype[^>]*>", re.IGNORECASE)


def _estilo(colores: dict[str, dict[str, str]]) -> str:
    """Los de su espacio, para que su pantalla y la app vayan a juego (ya comprobados)."""
    tokens = {"acento": "--accent", "fondo": "--bg", "panel": "--panel"}

    def tema(nombre: str) -> str:
        partes = [f"{tokens[k]}:{v}" for k, v in colores.get(nombre, {}).items()]
        if acento := colores.get(nombre, {}).get("acento"):
            partes.append(f"--accent-soft:{acento}24")
        return ";".join(partes)

    claro, oscuro = tema("claro"), tema("oscuro")
    return (
        f'<style>:root[data-tema="claro"]{{{claro}}}:root[data-tema="oscuro"]{{{oscuro}}}</style>\n'
    )


def con_puente(html: str, colores: dict[str, dict[str, str]] | None = None) -> str:
    """El puente y los colores delante de todo el documento. No se busca el `<head>` del plugin
    (un comentario bastaría para engañar a la búsqueda): el navegador mete en la cabeza lo que
    va antes de cualquier etiqueta suya."""
    idioma = f'<script>window.bandejaIdioma="{i18n.idioma()}";</script>\n'
    return CABEZA + idioma + (_estilo(colores) if colores else "") + _DOCTYPE.sub("", html, count=1)


def _catalogo(plugins: Plugins, cache: dict[str, Any]) -> dict[str, Any]:
    if "items" not in cache or monotonic() - cache["cuando"] > CATALOGO_S:
        cache["items"] = plugins.github.catalogo()
        cache["cuando"] = monotonic()
        cache["at"] = datetime.now(UTC).isoformat(timespec="seconds")
    instalados = {str(e["origen"].get("repo") or "").lower() for e in plugins.registro().values()}
    out = []
    for item in cache["items"]:
        try:
            dueno, repo = leer_origen(item.get("full_name"))
        except ErrorPlugin:
            continue
        nombre = f"{dueno}/{repo}"
        if repo_bloqueado(nombre) or item.get("private"):
            continue
        out.append(
            {
                "repo": nombre,
                "nombre": repo.removeprefix(PREFIJO)[:40],
                "descripcion": str(item.get("description") or "")[:140],
                "autor": dueno,
                "url": f"https://github.com/{nombre}",
                "instalado": nombre.lower() in instalados,
            }
        )
    return {"plugins": out, "at": cache["at"]}


def _leer_fichas(ruta: Path) -> dict[str, Any]:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        return {r: f for r, f in datos.items() if isinstance(f, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def _leer_apagadas(ruta: Path) -> frozenset[str]:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    return (
        frozenset(x for x in datos if isinstance(x, str))
        if isinstance(datos, list)
        else frozenset()
    )


def _fichas(plugins: Plugins, cache: dict[str, Any]) -> dict[str, Any]:
    """Nombre, autor y descargas de los primeros del catálogo. Se guardan en disco: reiniciar no
    gasta cupo. Al primer «sin cupo» se para, y no se insiste en un rato: es el mismo cupo que
    hace falta para instalar."""
    ruta = plugins.raiz / "fichas.json"
    guardadas = _leer_fichas(ruta)
    repos = [p["repo"] for p in _catalogo(plugins, cache)["plugins"][:FICHAS_MAX]]
    ahora = time()
    viejas = [r for r in repos if not 0 <= ahora - guardadas.get(r, {}).get("cuando", 0) < FICHAS_S]
    if monotonic() < cache.get("fichas_no_antes", 0.0):
        viejas = []
    alto = threading.Event()

    def una(repo: str) -> None:
        if alto.is_set():
            return
        dueno, nombre = leer_origen(repo)
        try:
            m = plugins.github.ficha(dueno, nombre)
            nueva: dict[str, Any] = {"cuando": ahora}
            if m is not None:
                nueva.update(nombre=m.nombre, autor=m.autor)
            else:  # vacío o de otra cosa: no se enseña, y se vuelve a mirar pronto
                guardadas[repo] = {"cuando": ahora - FICHAS_S + CATALOGO_S, "no_vale": True}
                return
            descargas = plugins.github.descargas(dueno, nombre)
            if descargas is not None:
                nueva["descargas"] = descargas
            guardadas[repo] = nueva
        except ErrorPlugin as exc:
            if exc.error in ("sin_cupo", "sin_red"):
                alto.set()
            else:  # un repo que no vale no deja sin datos a los demás
                guardadas[repo] = {"cuando": ahora, "no_vale": True}

    if viejas:
        with ThreadPoolExecutor(4) as hilos:
            list(hilos.map(una, viejas))
        if alto.is_set():
            cache["fichas_no_antes"] = monotonic() + FICHAS_PAUSA_S
        _escribir(ruta, json.dumps({r: guardadas[r] for r in repos if r in guardadas}).encode())
    return {
        r: {k: v for k, v in guardadas[r].items() if k != "cuando"} for r in repos if r in guardadas
    }


def rutas(
    n: Nucleo,
    github: FuenteGitHub | None,
    gh: plugins_publicar.Gh,
    tel: Telemetria | None = None,
    pedir_estrellas: Pedir | None = None,
) -> list[Route]:
    assert n.protegido is not None and n.leer_json is not None
    protegido, leer_json = n.protegido, n.leer_json
    plugins = Plugins(n.cfg.data_dir, github)
    cache: dict[str, Any] = {}
    telemetria = tel or Telemetria(n.cfg.data_dir)
    responsable = telemetria.responsable
    estrellas = Estrellas(
        plugins.raiz, responsable.endpoint if responsable.completo else "", pedir_estrellas
    )
    cifras_guardadas: tuple[float, dict[str, Any]] = (-FICHAS_S, {})
    registro = n.registro
    ruta_apagadas = plugins.raiz / "apagadas.json"
    ruta_encendidas = plugins.raiz / "encendidas.json"  # los privados, que nacen apagados
    ruta_favoritos = plugins.raiz / "favoritos.json"
    if registro is not None:
        registro.apagadas = lambda: _leer_apagadas(ruta_apagadas)
        registro.encendidas = lambda: _leer_apagadas(ruta_encendidas)
    cerrojo = threading.Lock()
    turno = threading.Lock()  # dos pestañas a la vez no gastan el cupo dos veces

    async def hilo(fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args)
        except (ErrorPlugin, ErrorRed) as exc:
            raise ErrorHttp(exc.status, exc.cuerpo()) from exc

    redes = servicio_redes(n)

    def tareas() -> list[dict[str, Any]]:
        if n.registro is not None and "tasks" in n.registro.privadas():
            return []
        return [dict(d) for d in n.store.list("tasks")]

    def gastos() -> list[dict[str, Any]]:
        return gastos_ia.leer(n, datetime.now(UTC))

    async def lista(request: Request) -> Response:
        de_serie = registro.plugins_de_serie() if registro is not None else []
        favoritos = sorted(_leer_apagadas(ruta_favoritos))  # mismo formato: una lista de textos
        instalados = await hilo(plugins.lista)
        await hilo(_contar, instalados, de_serie, favoritos)
        return JSONResponse(
            {
                "plugins": instalados,
                "de_serie": de_serie,
                "favoritos": favoritos,
                # A quién se manda una estrella; vacío si esta copia no tiene servidor.
                "responsable": responsable.nombre if estrellas.url else "",
            }
        )

    def _contar(
        instalados: list[dict[str, Any]], de_serie: list[dict[str, Any]], favoritos: list[str]
    ) -> None:
        """Solo cuentan los de la Bandeja: otro con el mismo id (de una carpeta) no lo es."""
        puestos = [p["id"] for p in instalados if (p.get("origen") or {}).get("tipo") == "incluido"]
        puestos += [p["id"] for p in de_serie if p["activo"] and not p["privado"]]
        ajenos = {p["id"] for p in instalados if p["id"] not in puestos}  # mismo id, otro origen
        ajenos |= {p["id"] for p in de_serie if p["privado"]}  # un privado no sale del equipo
        favoritos = [f for f in favoritos if f not in ajenos]
        with contextlib.suppress(OSError):  # la cuenta nunca rompe la lista
            telemetria.plugins_estado(puestos, favoritos)

    async def cifras(request: Request) -> Response:
        nonlocal cifras_guardadas
        cuando, datos = cifras_guardadas
        if not datos or monotonic() - cuando >= FICHAS_S:
            datos = await hilo(telemetria.cifras_plugins)
            cifras_guardadas = (monotonic(), datos)
        return JSONResponse({"cifras": datos})

    def _encender(id_: str, activo: bool, privado: bool) -> None:
        ruta = ruta_encendidas if privado else ruta_apagadas
        with cerrojo:
            antes = _leer_apagadas(ruta)
            nuevas = antes | {id_} if activo == privado else antes - {id_}
            ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            _escribir(ruta, json.dumps(sorted(nuevas)).encode())

    async def de_serie(request: Request) -> Response:
        c = await leer_json(request)
        id_, activo = c.get("id"), c.get("activo")
        if not isinstance(activo, bool):
            raise ValueError(i18n.t("`activo` es true o false"))
        privados = {p["id"]: p["privado"] for p in registro.plugins_de_serie()} if registro else {}
        if registro is None or id_ not in privados:
            raise ErrorHttp(
                404, {"error": "no_existe", "detalle": i18n.t("Ese plugin no viene de serie")}
            )
        motivo = None if activo else registro.ocupada(str(id_))
        if motivo:
            raise ErrorHttp(409, {"error": "ocupado", "detalle": motivo})
        await hilo(_encender, id_, activo, privados[id_])
        return JSONResponse({"ok": True})

    async def recomendados(request: Request) -> Response:
        return JSONResponse(await hilo(plugins.recomendados))

    async def catalogo(request: Request) -> Response:
        return JSONResponse(await hilo(_catalogo, plugins, cache))

    def _con_turno() -> dict[str, Any]:
        with turno:
            return _fichas(plugins, cache)

    async def fichas(request: Request) -> Response:
        return JSONResponse({"fichas": await hilo(_con_turno)})

    async def totales_estrellas(request: Request) -> Response:
        return JSONResponse({"estrellas": await hilo(estrellas.totales)})

    def _suma(clave: str) -> bool:
        """¿Puede salir su nombre del equipo? Solo el de un plugin público: los que vienen con
        Scroll Builder y los que se instalaron de GitHub o están en el catálogo."""
        instalados = plugins.registro()
        if "/" not in clave:
            origen = instalados.get(clave, {}).get("origen") or {"tipo": "incluido"}
            return clave in incluidos() and origen.get("tipo") == "incluido"
        if "items" not in cache:  # recién arrancada, con la pantalla ya abierta de antes
            with contextlib.suppress(ErrorPlugin):
                _catalogo(plugins, cache)
        repos = {str(e["origen"].get("repo") or "") for e in instalados.values()}
        repos |= {str(i.get("full_name") or "") for i in cache.get("items", [])}
        return clave.lower() in {r.lower() for r in repos}

    def _favorito(clave: str, favorito: bool) -> dict[str, Any]:
        """Se guarda aquí siempre y, si el plugin es público, suma en el total de Scroll Builder.
        `total` es la cifra nueva; `pendiente`, que aún no se pudo mandar."""
        if "/" in clave:
            leer_origen(clave)
        elif not re.fullmatch(r"[a-z0-9-]{2,38}", clave):
            raise ErrorPlugin(422, "clave", i18n.t("ese plugin no existe"))
        with cerrojo:
            antes = _leer_apagadas(ruta_favoritos)
            ahora = antes | {clave} if favorito else antes - {clave}
            if len(ahora) > FAVORITOS_MAX:
                demasiados = i18n.t("tienes demasiados favoritos: quita alguno")
                raise ErrorPlugin(422, "demasiados", demasiados)
            ruta_favoritos.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            _escribir(ruta_favoritos, json.dumps(sorted(ahora)).encode())
        # Quitarla no mira si es público: si nunca se apuntó para salir, `poner` no hace nada.
        cuenta = bool(estrellas.url) and (not favorito or _suma(clave))
        total = estrellas.poner(clave, favorito) if cuenta else None
        pendiente = cuenta and favorito and total is None
        return {"favorito": favorito, "total": total, "pendiente": pendiente}

    async def marcar_favorito(request: Request) -> Response:
        c = await leer_json(request)
        clave, favorito = c.get("clave"), c.get("favorito")
        if not isinstance(clave, str) or not isinstance(favorito, bool):
            raise ValueError(i18n.t("`clave` es un texto y `favorito`, true o false"))
        return JSONResponse(await hilo(_favorito, clave, favorito))

    async def mirar(request: Request) -> Response:
        cuerpo = await leer_json(request)
        return JSONResponse(await hilo(plugins.mirar, cuerpo.get("origen")))

    async def instalar(request: Request) -> Response:
        c = await leer_json(request)
        m = await hilo(
            plugins.instalar,
            c.get("origen"),
            c.get("commit"),
            c.get("permisos"),
            c.get("cambiar", False),
        )
        apartado = await hilo(plugins.apartado, m.id) if c.get("cambiar") is True else None
        return JSONResponse({"ok": True, "id": m.id, "vista": f"p-{m.id}", "apartado": apartado})

    async def quitar(request: Request) -> Response:
        c = await leer_json(request)
        await hilo(plugins.quitar, c.get("id"), c.get("borrar_datos", False))
        return JSONResponse({"ok": True})

    async def automaticas(request: Request) -> Response:
        c = await leer_json(request)
        activo = c.get("activo")
        if not isinstance(activo, bool):
            raise ValueError(i18n.t("`activo` es true o false"))
        await hilo(plugins.automaticas, c.get("id"), activo, c.get("huella"))
        return JSONResponse({"ok": True})

    async def marco(request: Request) -> Response:
        id_ = request.path_params["id"]
        html = await hilo(plugins.indice, id_, _sello(request))
        colores = await hilo(plugins.colores, id_)
        return HTMLResponse(
            con_puente(html, colores),
            headers={
                "Content-Security-Policy": CSP_HTML,
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Referrer-Policy": "no-referrer",
            },
        )

    def _imagen(hallado: tuple[str, bytes]) -> Response:
        tipo, crudo = hallado
        return Response(
            crudo,
            media_type=tipo,
            headers={
                "Content-Security-Policy": CSP_SVG,
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    async def medio(request: Request) -> Response:
        """Un fichero del plugin. Lo pide la web y se lo pasa al marco, que no tiene red."""
        tipo, ruta = await hilo(
            plugins.medio,
            request.path_params["id"],
            request.path_params["nombre"],
            _sello(request),
        )
        return FileResponse(
            ruta,
            media_type=tipo,
            headers={
                "Content-Security-Policy": CSP_VISUAL,
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    async def subir_medio(request: Request) -> Response:
        """Un fichero por petición, con el cuerpo en crudo, como los adjuntos del chat."""
        id_ = request.path_params["id"]
        sello = _sello(request)
        await hilo(plugins.puede_subir, id_, sello)
        crudo = bytearray()
        async for trozo in request.stream():
            crudo += trozo
            if len(crudo) > MEDIO_MAX:
                detalle = i18n.t("un fichero es como mucho de 40 MB")
                raise ErrorHttp(413, {"error": "demasiado", "detalle": detalle})
        nombre = request.path_params["nombre"]
        return JSONResponse(await hilo(plugins.subir_medio, id_, nombre, bytes(crudo), sello))

    async def icono(request: Request) -> Response:
        return _imagen(await hilo(plugins.icono, request.path_params["id"]))

    async def icono_incluido(request: Request) -> Response:
        return _imagen(await hilo(plugins.icono_incluido, request.path_params["id"]))

    iconos: dict[str, tuple[float, tuple[str, bytes] | None]] = {}

    turnos = asyncio.Semaphore(ICONOS_A_LA_VEZ)  # no ocupan los hilos del resto de la web
    no_antes = 0.0

    def _icono_de(repo: str) -> tuple[str, bytes]:
        """Se guarda una hora, también el «no tiene»: la lista se repinta a menudo."""
        nonlocal no_antes
        cuando, hallado = iconos.get(repo, (-FICHAS_S, None))
        if monotonic() - cuando >= FICHAS_S:
            if monotonic() < no_antes:
                raise ErrorPlugin(
                    503, "sin_red", i18n.t("GitHub no contesta: se prueba en un momento")
                )
            try:
                hallado = plugins.icono_catalogo(repo)
            except ErrorPlugin as exc:
                if exc.error in ("sin_red", "sin_cupo"):
                    no_antes = monotonic() + ICONOS_PAUSA_S
                if exc.error in ("sin_red", "sin_cupo", "origen", "bloqueado"):
                    raise  # ni un corte ni una petición mala se recuerdan
                hallado = None
            if len(iconos) >= ICONOS_MAX:
                iconos.clear()
            iconos[repo] = (monotonic(), hallado)
        if hallado is None:
            raise ErrorPlugin(404, "no_existe", i18n.t("este plugin no tiene icono"))
        return hallado

    async def icono_catalogo(request: Request) -> Response:
        repo = str(request.query_params.get("repo") or "")
        async with turnos:
            return _imagen(await hilo(_icono_de, repo))

    async def llamar(request: Request) -> Response:
        c = await leer_json(request)
        resultado = await hilo(
            plugins.llamar,
            request.path_params["id"],
            c.get("metodo"),
            c.get("args"),
            tareas,
            gastos,
            redes.para_plugin,
            _sello(request),
        )
        return JSONResponse({"resultado": resultado})

    def _lo_propuesto(id_: str, c: dict[str, Any], sello: str) -> dict[str, Any]:
        """Lo que un plugin pide publicar, con el fichero leído aquí: de él solo llega su nombre."""
        id_ = plugins.puede_publicar(id_, c.get("red"), sello)
        medio = None
        if nombre := c.get("medio"):
            tipo, ruta = plugins.medio(id_, nombre, sello)
            medio = Medio(str(nombre), tipo, ruta.read_bytes())
        suyo = {k: c.get(k) for k in ("red", "cuenta", "texto", "ref")}
        return {"plugin": id_, "medio": medio, "de": plugins.procedencia(id_), **suyo}

    async def redes_preparar(request: Request) -> Response:
        """Lo que se enseña a la persona antes de publicar. No publica nada."""
        c = await leer_json(request)
        id_, sello = request.path_params["id"], _sello(request)
        return JSONResponse(await hilo(lambda: redes.preparar(**_lo_propuesto(id_, c, sello))))

    async def redes_publicar(request: Request) -> Response:
        """El «Publicar» de la persona: única vía por la que sale algo (sesión, CSRF y huella)."""
        c = await leer_json(request)
        id_, otra = request.path_params["id"], c.get("otra_vez") is True
        sello = _sello(request)
        return JSONResponse(
            await hilo(
                lambda: redes.publicar(
                    **_lo_propuesto(id_, c, sello), huella=c.get("huella"), otra_vez=otra
                )
            )
        )

    async def redes_cifras(request: Request) -> Response:
        """Leer las cifras de lo publicado. No escribe nada en la red."""
        c = await leer_json(request)
        id_ = request.path_params["id"]
        await hilo(plugins.puede_publicar, id_, c.get("red"), _sello(request))
        return JSONResponse(await hilo(redes.cifras, c.get("red"), c.get("cuenta"), c.get("ids")))

    def _preparar(id_: str, privado: bool) -> plugins_publicar.Preparado:
        return plugins_publicar.preparar(plugins.carpeta_de(id_), privado, gh)

    def _publicar(id_: str, privado: bool, huella: object, crear: bool) -> str:
        return plugins_publicar.publicar(_preparar(id_, privado), huella, gh, crear)

    async def preparar(request: Request) -> Response:
        c = await leer_json(request)
        # Público salvo que se pida privado con un `true` de verdad.
        p = await hilo(_preparar, request.path_params["id"], _privado(c))
        return JSONResponse(p.dict())

    async def publicar(request: Request) -> Response:
        c = await leer_json(request)
        crear = c.get("seguir") is not True
        id_ = request.path_params["id"]
        url = await hilo(_publicar, id_, _privado(c), c.get("huella"), crear)
        return JSONResponse({"url": url})

    async def avisos(_: Request) -> Response:
        """Los avisos de plugins cuya hora ha llegado: la web abierta los enseña."""
        return JSONResponse({"avisos": await hilo(plugins.avisos_vencidos, time())})

    def get(ruta: str, fn: Handler) -> Route:
        return Route(ruta, protegido(False)(fn))

    def post(ruta: str, fn: Handler) -> Route:
        return Route(ruta, protegido(True)(fn), methods=["POST"])

    return [
        get("/api/plugins", lista),
        get("/api/plugins/recomendados", recomendados),
        get("/api/plugins/avisos", avisos),
        get("/api/plugins/cifras", cifras),
        get("/api/plugins/estrellas", totales_estrellas),
        get("/api/plugins/catalogo", catalogo),
        get("/api/plugins/catalogo/fichas", fichas),
        post("/api/plugins/favorito", marcar_favorito),
        post("/api/plugins/de-serie", de_serie),
        post("/api/plugins/mirar", mirar),
        post("/api/plugins/instalar", instalar),
        post("/api/plugins/quitar", quitar),
        post("/api/plugins/automaticas", automaticas),
        get("/api/plugins/{id}/marco", marco),
        get("/api/plugins/catalogo/icono", icono_catalogo),  # antes que la de {id}
        get("/api/plugins/incluidos/{id}/icono", icono_incluido),
        get("/api/plugins/{id}/icono", icono),
        get("/api/plugins/{id}/medios/{nombre}", medio),
        post("/api/plugins/{id}/medios/{nombre}", subir_medio),
        post("/api/plugins/{id}/llamar", llamar),
        post("/api/plugins/{id}/redes/preparar", redes_preparar),
        post("/api/plugins/{id}/redes/publicar", redes_publicar),
        post("/api/plugins/{id}/redes/cifras", redes_cifras),
        post("/api/plugins/{id}/publicar/preparar", preparar),
        post("/api/plugins/{id}/publicar", publicar),
    ]


def _sello(request: Request) -> str:
    """El de la pantalla que lo pide. Lo pone la web en la dirección, fuera del alcance del marco;
    sin él se contesta 409, igual que si es de otro."""
    return request.query_params.get("sello", "")


def _privado(cuerpo: dict[str, Any]) -> bool:
    privado = cuerpo.get("privado", False)
    if not isinstance(privado, bool):
        raise ValueError(i18n.t("`privado` es true o false"))
    return privado


def _para_chats(plugins: Plugins) -> list[PaqueteClaude]:
    return [
        PaqueteClaude(
            p.carpeta,
            [(o, s.descripcion) for o, s in zip(p.ordenes, p.skills, strict=True)],
            p.titulo,
            p.automaticas,
            f"/api/plugins/{p.nombre.removeprefix('p-')}/icono",
        )
        for p in plugins.paquetes_skills()
    ]


def _avisos_push(cfg: Config, ahora: datetime) -> list[tuple[str, dict[str, Any]]]:
    """Los mismos avisos, al móvil o al escritorio con Scroll Builder cerrado."""
    return [
        (
            a["clave"],
            {
                "title": a["nombre"],
                "body": a["texto"],
                "tag": f"sb-pl-{a['plugin']}",
                "vista": f"p-{a['plugin']}",
            },
        )
        for a in Plugins(cfg.data_dir).avisos_vencidos(ahora.timestamp())
    ]


def extension(
    cfg: Config,
    *,
    github: FuenteGitHub | None = None,
    gh: plugins_publicar.Gh = plugins_publicar.ejecutar_gh,
    telemetria: Telemetria | None = None,
    pedir_estrellas: Pedir | None = None,
) -> Extension:
    return Extension(
        nombre="plugins",
        avisos_push=lambda _n, _s, ahora: _avisos_push(cfg, ahora),
        rutas=lambda n: rutas(n, github, gh, telemetria, pedir_estrellas),
        vistas=(
            Vista(
                id="plugins",
                nombre="Plugins",
                script="plugins.js",
                css=("plugins.css",),
                grupo="mas",
                icono=ICONO,
            ),
        ),
        estaticos=WEB,
        herramientas_mcp=("bandeja.plugins_mcp:HERRAMIENTAS",),
        permisos_allow=[plugins_mcp.NOMBRE_COMPLETO],
        # El registro dice qué texto se aceptó y qué carga en automáticas: ningún run lo edita.
        # Freno de mejor esfuerzo: no cubre lo que se escriba con Bash.
        permisos_deny=[f"Edit(/{cfg.data_dir / 'plugins'}/**)"],
        escucha=lambda: plugins_mcp.escucha(Plugins(cfg.data_dir, github)),
        escucha_sin_proyecto=lambda: plugins_mcp.escucha_sin_proyecto(
            Plugins(cfg.data_dir, github)
        ),
        skills=lambda: _para_chats(Plugins(cfg.data_dir, github)),
        regla_sesion=lambda s: (
            Plugins(cfg.data_dir, github).instrucciones_espacio(
                s["espacio"], s.get("espacio_origen")
            )
            if s.get("espacio")
            else None
        ),
    )
