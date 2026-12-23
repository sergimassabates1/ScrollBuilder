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

Todas con el login y el CSRF de la bandeja. Además aporta las herramientas MCP de Gmail
(`correo_mcp`). Los proveedores de imágenes y de voz los declaran otras extensiones con
`Extension.integraciones`. La web está en `integraciones_web/`.

Se carga con `extensiones = ["bandeja.integraciones_ext:extension"]`.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import correo, i18n, integraciones, opencode, uso
from bandeja.correo_mcp import NOMBRES as HERRAMIENTAS_CORREO
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Vista
from bandeja.integraciones import ErrorIntegracion, Integracion, Integraciones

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
    assert n.protegido and n.leer_json and n.ahora, "Nucleo sin ayudas de rutas"
    protegido, _json, _ahora = n.protegido, n.leer_json, n.ahora
    store = n.store
    integ = servicio(n)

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
            "proveedores": [claude, *map(_local, opencode.LOCALES), *integ.filas(ahora)],
            "mes": f"{ahora:%Y-%m}",
        }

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

    return [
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
        ),
        estaticos=WEB,
        herramientas_mcp=("bandeja.correo_mcp:HERRAMIENTAS",),
        # Las herramientas de Gmail solo preparan: `correo_enviar` no envía (lo hace el usuario).
        permisos_allow=[f"mcp__bandeja__{t}" for t in HERRAMIENTAS_CORREO],
        # Las sesiones no leen ni tocan las claves: ni el JSON ni su carpeta de secretos.
        permisos_deny=[
            *(f"{h}(/{p})" for h in ("Read", "Edit") for p in (ruta, f"{secretos}/**")),
            f"Bash(*{ruta.name}*)",
        ],
    )
