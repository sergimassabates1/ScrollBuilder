"""La extensión «Integraciones» de la bandeja: claves, cuentas y Gmail.

- `GET  /api/integraciones`: una fila por integración (la clave nunca vuelve: solo `…1234`), con el
  gasto del mes frente al tope y, en Claude, el uso semanal.
- `POST /api/integraciones/{id}` `{clave?, modelo?, topeEur?, activo?}` (en Gmail, `{email?,
  clave?}`): alta o cambio; lo que no venga, se queda.
- `POST /api/integraciones/{id}/probar`: una llamada mínima con la clave guardada.
- `DELETE /api/integraciones/{id}`: desconecta (borra la clave de este PC).
- `GET  /api/correo/pendientes`, `POST /api/correo/pendientes/{id}/enviar` `{huella}` y
  `/descartar`: los correos que una sesión preparó y esperan el «Enviar» del usuario. Es la única
  vía por la que sale un correo (con sesión, CSRF y la huella de lo que vio).
- Redes sociales (`redes.py`), las que pide algún plugin instalado: `POST /api/integraciones/{id}`
  `{cliente, clave}` guarda la app; `POST /api/redes/{id}/conectar` `{origen}` da la dirección donde
  la persona da permiso y `/desconectar` `{cuenta}` quita una cuenta; `GET /api/redes/{id}` es su
  fila y `GET /api/redes/envios/{id}`, cómo va una publicación.
- `GET /api/redes/vuelta`: donde la red devuelve a la persona. **La única sin cookie**: en el móvil
  vuelve a otro navegador. Vale por el `state` de un solo uso que se creó con su sesión.

Las demás, con el login y el CSRF de la bandeja. Además aporta las herramientas MCP de Gmail
(`correo_mcp`). Los proveedores de imágenes y de voz los declaran otras extensiones con
`Extension.integraciones`. La web está en `integraciones_web/`.

Se carga con `extensiones = ["bandeja.integraciones_ext:extension"]`.
"""

from __future__ import annotations

import asyncio
import html
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import correo, i18n, integraciones, opencode, uso
from bandeja.correo_mcp import NOMBRES as HERRAMIENTAS_CORREO
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Vista
from bandeja.integraciones import ErrorIntegracion, Integracion, Integraciones
from bandeja.plugins import Plugins
from bandeja.redes import REDES, VUELTA, ErrorRed
from bandeja.redes import servicio as servicio_redes

if TYPE_CHECKING:
    from collections.abc import Sequence

    from bandeja.config import Config

WEB = Path(__file__).resolve().parent / "integraciones_web"
NOMBRE = integraciones.EXT


def servicio(n: Nucleo) -> Integraciones:
    """Las integraciones de este servidor: el JSON de claves, con los proveedores que aportan las
    extensiones cargadas. Una vez por `Nucleo` (si no, `n.extra`)."""
    s = n.extra.get(NOMBRE)
    if s is None:
        ajustes = n.ajustes(NOMBRE)
        catalogo: list[Integracion] = []
        if n.registro is not None:
            for e in n.registro.extensiones:
                if e.integraciones is not None:
                    catalogo.extend(e.integraciones(n))
        s = Integraciones(
            integraciones.ruta_de(n.cfg),
            prohibidas=[Path(p) for p in ajustes.get("prohibidas", [])],
            catalogo=catalogo,
        )
        n.extra[NOMBRE] = s
    return s


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido and n.leer_json and n.ahora, i18n.t("Nucleo sin ayudas de rutas")
    protegido, _json, _ahora = n.protegido, n.leer_json, n.ahora
    store = n.store
    integ = servicio(n)
    redes = servicio_redes(n)

    async def red(fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args)
        except ErrorRed as exc:
            raise ErrorHttp(exc.status, exc.cuerpo()) from exc

    def _local(pid: str) -> dict[str, Any]:
        """Un programa de modelos en este equipo: nada que guardar, solo si responde ahora."""
        try:
            servidos = [m["id"] for m in opencode.modelos_locales(pid)]
            abierto = True
        except OSError:
            servidos, abierto = [], False
        return {
            "id": pid,
            "nombre": opencode.nombre_proveedor(pid),
            "tipo": "servidor",
            "soloLectura": True,
            "estado": "conectado" if servidos else "apagado" if not abierto else "sin-datos",
            "direccion": opencode.url_local(pid),
            "servidos": servidos,
            **integraciones.ficha(pid),
        }

    def _filas() -> dict[str, Any]:
        ahora = _ahora()
        semanal = uso.leer(store, ahora)
        ventana = semanal["windows"].get(uso.VENTANA_SEMANAL) or {}
        claude = {
            "id": "claude",
            "nombre": "Claude",
            "tipo": "suscripcion",
            "soloLectura": True,
            "estado": "conectado" if semanal.get("at") else "sin-datos",
            "uso": {
                "semanal": ventana.get("utilization"),
                "resetsAt": ventana.get("resetsAt"),
                "at": semanal.get("at"),
            },
            **integraciones.ficha("claude"),
        }
        return {
            "proveedores": [claude, *map(_local, opencode.LOCALES), *integ.filas(ahora), *_redes()],
            "mes": f"{ahora:%Y-%m}",
        }

    def _redes() -> list[dict[str, Any]]:
        try:
            return redes.filas(Plugins(n.cfg.data_dir).redes())
        except ErrorRed:  # su fichero roto no esconde las demás
            return []

    def _fila(nombre: str) -> dict[str, Any]:
        return cast(dict[str, Any], next(f for f in _filas()["proveedores"] if f["id"] == nombre))

    def _pendientes() -> correo.Pendientes:
        return correo.Pendientes.junto_a(integ.ruta)

    def _cuenta_gmail() -> tuple[str, str]:
        conf = integ.proveedor("gmail")
        if not (conf.get("email") and conf.get("clave")):
            raise ValueError(
                i18n.t("Gmail no está conectado: guarda el correo y la contraseña de aplicación")
            )
        return str(conf["email"]), str(conf["clave"])

    @protegido(False)
    async def ver_integraciones(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(_filas))

    @protegido(True)
    async def guardar_integracion(request: Request) -> Response:
        """Alta o cambio: `clave`, `modelo`, `topeEur` y `activo` (lo que no venga, se queda)."""
        nombre = request.path_params["id"]
        body = await _json(request)
        if nombre in REDES:
            await red(redes.guardar_app, nombre, body.get("cliente"), body.get("clave"))
            return JSONResponse(await red(redes.fila, nombre))
        antes = integ.proveedor("gmail").get("email") if nombre == "gmail" else None
        await asyncio.to_thread(integ.guardar, nombre, body, _ahora())
        if nombre == "gmail" and antes and integ.proveedor("gmail").get("email") != antes:
            await asyncio.to_thread(_pendientes().vaciar)  # otra cuenta: nada de lo anterior sale
        return JSONResponse(await asyncio.to_thread(_fila, nombre))

    async def _probar_gmail() -> Response:
        email, clave = _cuenta_gmail()
        try:
            detalle = await asyncio.to_thread(correo.probar, email, clave)
            error = None
        except correo.ErrorCorreo as exc:
            error, detalle = str(exc), str(exc)
        await asyncio.to_thread(
            integ.marcar_prueba, "gmail", error, _ahora(), None if error else detalle
        )
        fila = await asyncio.to_thread(_fila, "gmail")
        return JSONResponse(
            {"ok": error is None, "detalle": detalle, "fila": fila, "credito": None}
        )

    @protegido(True)
    async def probar_integracion(request: Request) -> Response:
        """Una llamada mínima con la clave guardada. Sin clave: 400."""
        nombre = request.path_params["id"]
        if nombre == "claude":
            raise ValueError(i18n.t("Claude es de solo lectura: no hay nada que probar"))
        if nombre in opencode.LOCALES:
            raise ValueError(
                i18n.t("un modelo local no lleva clave: su estado sale al abrir esta vista")
            )
        conf = integ.proveedor(nombre)
        if nombre == "gmail":
            return await _probar_gmail()
        integ.conocido(nombre)  # un proveedor que no existe: 404
        if integ.catalogo[nombre].url_defecto:
            if not conf:
                raise ValueError(i18n.t("guarda la dirección del servidor antes de probar"))
        elif not conf.get("clave"):
            raise ValueError(
                i18n.t("{0} no tiene clave: pégala y guárdala antes de probar").format(nombre)
            )
        probar = integ.catalogo[nombre].probar
        credito: Any = None
        detalle_ok = i18n.t("Conectado.")
        error = None
        if probar is not None:
            try:
                detalle_ok, credito = await asyncio.to_thread(probar, conf)
            except (ErrorIntegracion, ValueError) as exc:
                error = str(exc)
        await asyncio.to_thread(
            integ.marcar_prueba, nombre, error, _ahora(), None if error else detalle_ok
        )
        fila = await asyncio.to_thread(_fila, nombre)
        # `credito`: el de la clave en dólares si el proveedor lo da (OpenRouter), o None.
        return JSONResponse(
            {
                "ok": error is None,
                "detalle": error or detalle_ok,
                "fila": fila,
                "credito": None if error else credito,
            }
        )

    @protegido(True)
    async def borrar_integracion(request: Request) -> Response:
        nombre = request.path_params["id"]
        if nombre in REDES:
            await red(redes.borrar, nombre)
            return JSONResponse(await red(redes.fila, nombre))
        await asyncio.to_thread(integ.borrar, nombre)
        if nombre == "gmail":
            await asyncio.to_thread(_pendientes().vaciar)
        return JSONResponse(await asyncio.to_thread(_fila, nombre))

    @protegido(False)
    async def correo_pendientes(request: Request) -> Response:
        """Los correos que una sesión preparó y esperan el «Enviar» del usuario."""
        lista = await asyncio.to_thread(lambda: _pendientes().listar(_ahora()))
        return JSONResponse({"pendientes": lista})

    @protegido(True)
    async def correo_enviar_pendiente(request: Request) -> Response:
        """El «Enviar» del usuario: la única vía por la que sale un correo (sesión y CSRF)."""
        email, clave = _cuenta_gmail()
        huella = (await _json(request)).get("huella")
        if not isinstance(huella, str) or not huella:
            raise ValueError(i18n.t("falta `huella`: es lo que viste en pantalla"))
        try:
            enviado = await asyncio.to_thread(
                _pendientes().enviar, request.path_params["id"], email, clave, huella
            )
        except correo.ErrorCorreo as exc:
            raise ErrorHttp(502, {"error": i18n.t("no se envió"), "detalle": str(exc)}) from None
        return JSONResponse({"ok": True, "id": enviado["id"], "para": enviado["para"]})

    @protegido(True)
    async def correo_descartar_pendiente(request: Request) -> Response:
        await asyncio.to_thread(_pendientes().descartar, request.path_params["id"])
        return JSONResponse({"ok": True})

    @protegido(False)
    async def red_ver(request: Request) -> Response:
        return JSONResponse(await red(redes.fila, request.path_params["id"]))

    @protegido(True)
    async def red_conectar(request: Request) -> Response:
        base = _origen(request, (await _json(request)).get("origen"))
        return JSONResponse({"url": await red(redes.empezar, request.path_params["id"], base)})

    @protegido(True)
    async def red_desconectar(request: Request) -> Response:
        cuenta = (await _json(request)).get("cuenta")
        if not isinstance(cuenta, str) or not cuenta:
            raise ValueError(i18n.t("falta la cuenta"))
        await red(redes.borrar, request.path_params["id"], cuenta)
        return JSONResponse(await red(redes.fila, request.path_params["id"]))

    @protegido(False)
    async def red_envio(request: Request) -> Response:
        return JSONResponse(await red(redes.envio, request.path_params["id"]))

    async def red_vuelta(request: Request) -> Response:
        q = request.query_params
        try:
            r, cuentas = await asyncio.to_thread(
                redes.volver, q.get("state") or "", "" if "error" in q else q.get("code") or ""
            )
        except ErrorRed as exc:
            return _pagina(i18n.t("No se ha conectado"), exc.detalle, 400)
        titulo = i18n.t("{0} conectado").format(r.nombre)
        vuelve = i18n.t("Ya puedes cerrar esta página y volver a Scroll Builder.")
        return _pagina(titulo, f"{', '.join(cuentas)}. {vuelve}")

    return [
        Route(VUELTA, red_vuelta),
        Route("/api/redes/envios/{id}", red_envio),
        Route("/api/redes/{id}", red_ver),
        Route("/api/redes/{id}/conectar", red_conectar, methods=["POST"]),
        Route("/api/redes/{id}/desconectar", red_desconectar, methods=["POST"]),
        Route("/api/integraciones", ver_integraciones),
        Route("/api/integraciones/{id}", guardar_integracion, methods=["POST"]),
        Route("/api/integraciones/{id}", borrar_integracion, methods=["DELETE"]),
        Route("/api/integraciones/{id}/probar", probar_integracion, methods=["POST"]),
        Route("/api/correo/pendientes", correo_pendientes),
        Route("/api/correo/pendientes/{id}/enviar", correo_enviar_pendiente, methods=["POST"]),
        Route(
            "/api/correo/pendientes/{id}/descartar", correo_descartar_pendiente, methods=["POST"]
        ),
    ]


def _origen(request: Request, origen: object) -> str:
    """El de la página que lo pide, que es a donde la red tiene que volver: el mismo sitio al que
    llega esta petición, por https o en este equipo."""
    u = urlsplit(origen if isinstance(origen, str) else "")
    en_casa = u.hostname in ("127.0.0.1", "localhost")
    if u.netloc.lower() != request.headers.get("host", "").lower() or not (
        u.scheme == "https" or (u.scheme == "http" and en_casa)
    ):
        raise ErrorHttp(
            422,
            {
                "error": "sin_https",
                "detalle": i18n.t(
                    "Para conectar una red, abre Scroll Builder por https o en su ordenador."
                ),
            },
        )
    # X no admite «localhost», pero sí la misma dirección con números.
    return f"{u.scheme}://{u.netloc.lower().replace('localhost', '127.0.0.1', 1)}"


def _pagina(titulo: str, texto: str, status: int = 200) -> Response:
    t, x = html.escape(titulo), html.escape(texto)
    return HTMLResponse(
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>{t}</title><style>:root{{color-scheme:light dark}}body{{font:16px/1.5 system-ui;"
        "max-width:26rem;margin:20vh auto;padding:0 24px}h1{font-size:22px;margin:0 0 8px}</style>"
        f"<h1>{t}</h1><p>{x}</p>",
        status_code=status,
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            "Referrer-Policy": "no-referrer",
        },
    )


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.integraciones_ext:extension"]`."""
    ruta = integraciones.ruta_de(cfg)
    secretos = ruta.parent
    return Extension(
        nombre=NOMBRE,
        rutas=rutas,
        # Se carga al abrir la vista: no aporta nada que se vea antes.
        vistas=(
            Vista(
                NOMBRE,
                "Integraciones",
                "integraciones.js",
                css=("integraciones.css",),
                demanda=NOMBRE,
            ),
            # Al entrar: las filas de imágenes y Gmail del primer uso.
            Vista("integraciones-primer", "Integraciones", "primer.js"),
        ),
        estaticos=WEB,
        herramientas_mcp=("bandeja.correo_mcp:HERRAMIENTAS",),
        # Las herramientas de Gmail solo preparan: `correo_enviar` no envía (lo hace el usuario).
        permisos_allow=[f"mcp__bandeja__{t}" for t in HERRAMIENTAS_CORREO],
        # Las sesiones no leen ni tocan las claves: ni el JSON ni su carpeta de secretos.
        permisos_deny=[
            *(f"{h}(/{p})" for h in ("Read", "Edit") for p in (ruta, f"{secretos}/**")),
            f"Bash(*{ruta.name}*)",
            "Bash(*redes-cuentas.json*)",
            "Bash(*redes-envios.json*)",
        ],
    )
