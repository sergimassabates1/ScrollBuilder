"""Las rutas HTTP de la llamada en directo y del registro de llamadas (`bandeja.llamada_ext`).

- `GET /api/llamada/motores`: los modelos de voz que ofrece el selector de la pantalla.
- `POST /api/llamada/live/token` `{llamada?, sesion?, modelo?}`: token efímero de Gemini Live con el
  setup bloqueado (con el contexto de la conversación `sesion`, si se llama desde una) y el
  documento de la llamada, creado la primera vez. Con `modelo: "qwen"` devuelve un ticket de un
  solo uso y `ws`, el puente con Qwen Omni Realtime (`WS /api/llamada/live/qwen?ticket=…`); con
  `modelo: "openrouter"`, el de OpenRouter en directo (`WS /api/llamada/live/openrouter`).
- `POST /api/llamada/live/eventos` `{llamada, eventos, seguir}`: añade eventos al documento
  mientras pasa la llamada.
- `POST /api/llamada/live/audio?llamada=<id>`: la mezcla de la llamada en `audio/webm`, solo con
  `[ext.llamada] guardar_audio`. `GET /api/llamada/live/audio/<id>` la sirve, con login.
- `POST /api/llamada/live/mejora` `{llamada, t, texto}`: una mejora dicha en la llamada.
- `POST /api/llamada/live/fin` `{llamada?, transcripcion, encargos, segundos}`: guarda el final.
- `GET /api/llamadas` y `GET /api/llamadas/<id>`: lista y detalle (con `registro`, los turnos).
- `GET /api/llamadas/registro` y `/api/llamadas/registro/<id>`: lo mismo para leerlo, sin nada de
  cómo decidió la voz.
- `GET /api/llamadas/exportar.jsonl?llamada=&todas=1`: el JSONL para afinar.
- `POST /api/llamadas/<id>/valorar` y `POST /api/llamadas/mejoras/<id>`.
- `POST /api/llamada/live/consulta` `{que, proyecto?, tarea?, tema?, orden?}`: el estado de la
  bandeja en una frase para la voz, solo lectura.
- `POST /api/llamada/live/mazo` `{accion, actual?, ref?, posicion?, opcion?, texto?, ejecutar?,
  key?}`: la herramienta `mazo`. Sin `ejecutar` devuelve el plan; con él y la `key` del plan, lo
  hace.
- `POST /api/llamada/live/tarea` `{accion: prioridad|posponer, id?|ref?, …}`: la herramienta
  `tarea`.
- `POST /api/llamada/live/conversacion` `{ref?, proyecto?, posicion?, id?, carta?, llamada?}`:
  `abrir_conversacion`.
- `POST /api/llamada/live/conversaciones` y `…/integraciones`: no cambian nada; devuelven el plan y
  la web lo ejecuta.
- `POST /api/llamada/live/preferencia` `{cambio, tipo?, actual?}`: cómo hablarle a la persona.
- `GET /api/llamada/live/eventos-store?llamada=&desde=`: lo nuevo del store que la voz cuenta.
- `POST /api/llamada/live/encargo` `{llamada, proyecto, encargo, texto, …}`: un encargo por voz.
- `POST /api/llamada/live/voz-tiempo` `{llamada, sesion, segundos}`.
- `POST /api/llamada/live/<herramienta>`: una por cada `HerramientaVoz` de las extensiones.

Todas con el login y el CSRF del núcleo. Lo que es de una instalación (herramientas, consultas,
acciones del Mazo, el `source` de sus encargos, sus avisos) llega por `Extension.llamada`.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime
from functools import partial
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route, WebSocketRoute
from starlette.websockets import WebSocket

from bandeja import bandeja, i18n, integraciones_ext, mazo_preferencias
from bandeja.busqueda import Buscador
from bandeja.extensiones import ErrorHttp, Nucleo, Registro
from bandeja.llamada import encargo as llamada_encargo
from bandeja.llamada import eventos as llamada_eventos
from bandeja.llamada import gestion as llamada_gestion
from bandeja.llamada import herramientas as llamada_herramientas
from bandeja.llamada import live as llamada_live
from bandeja.llamada import openrouter as llamada_openrouter
from bandeja.llamada import qwen as llamada_qwen
from bandeja.llamada import registro as llamada_registro
from bandeja.llamada.consentimiento import SinConsentimiento
from bandeja.llamada.ganchos import AporteLlamada, HerramientaVoz, resolver
from bandeja.llamada.gemini import MODELO as GEMINI_MODELO
from bandeja.llamada.gemini import ErrorGoogle
from bandeja.llamada.motor import CAPACIDAD

Handler = Callable[[Request], Awaitable[Response]]


def _id(valor: Any) -> str:
    if not isinstance(valor, str) or not valor or len(valor) > 64:
        raise ValueError(i18n.t("falta el id de la llamada"))
    return valor


def entorno_setup(nucleo: Nucleo) -> dict[str, Any]:
    """Lo que `live.emitir_token` y `live.emitir_ticket_qwen` necesitan de esta instalación para
    armar el setup: sus pantallas, lo que suman sus extensiones (`Registro.llamada`) y las
    integraciones entre las que elige la voz (las de la pantalla de Integraciones)."""
    registro = nucleo.registro if nucleo.registro is not None else Registro()
    catalogo = list(integraciones_ext.servicio(nucleo).catalogo.values())
    return {
        "vistas": llamada_live.vistas_de(registro),
        "aporte": registro.llamada(nucleo),
        "integraciones": llamada_gestion.ids_integraciones(catalogo),
    }


def _quien() -> dict[str, str]:
    """Cómo nombra la web a quien usa la bandeja y el `tipo` de sus eventos de llamada."""
    return {
        "nombre": i18n.t(mazo_preferencias.nombre_usuario(inicio=True)),
        "tipo": llamada_live.tipo_usuario(),
    }


def rutas(n: Nucleo) -> list[BaseRoute]:
    """Las rutas de `bandeja.llamada_ext` (`Extension.rutas`)."""
    assert n.protegido and n.leer_json and n.ahora, "Nucleo sin ayudas de rutas"
    protegido, leer_json, ahora = n.protegido, n.leer_json, n.ahora
    store, runner, cfg = n.store, n.runner, n.cfg
    registro = n.registro if n.registro is not None else Registro()
    data = cfg.adjuntos.parent  # el audio es un dato personal: junto a los adjuntos, fuera de repos
    buscador = Buscador()

    def aporte() -> AporteLlamada:
        return registro.llamada(n)

    def nota() -> str:
        return registro.prompt_tarea() or bandeja.NOTA_TABLERO

    def integraciones() -> Any:
        return integraciones_ext.servicio(n)

    async def _cuerpo_opcional(request: Request) -> dict[str, Any]:
        if not await request.body():
            return {}
        return await leer_json(request)

    @protegido(False)
    async def motores(request: Request) -> Response:
        lista = registro.proveedores(CAPACIDAD)
        return JSONResponse(
            [{"id": p.id, "nombre": p.nombre} for p in lista if p.en_tarjeta and p.disponible()]
        )

    def permitido(proveedor: str, huella: str | None = None) -> bool:
        """¿Siguen la clave y el sí? Se lee del disco cada vez: se retira desde cualquier sitio.
        `huella` (`claveId`) es la de la clave con la que se abrió la llamada: otra ya no vale."""
        integ = integraciones()
        conf = integ.proveedor(proveedor)
        if huella is not None and str(conf.get("claveId") or "") != huella:
            return False
        return bool(conf.get("clave")) and bool(integ.consentido(proveedor))

    @protegido(False)
    async def live_permiso(request: Request) -> Response:
        """Lo que la página pregunta durante una llamada directa (Gemini) y justo antes de
        conectar."""
        modelo = request.query_params.get("modelo") or "gemini"
        proveedor = {
            "gemini": "gemini",
            "qwen": "qwen",
            "openrouter": llamada_openrouter.INTEGRACION,
        }.get(modelo)
        if proveedor is None:
            raise ValueError("modelo debe ser gemini, qwen u openrouter")
        huella = request.query_params.get("huella")
        vigente = await asyncio.to_thread(permitido, proveedor, huella)
        return JSONResponse({"vigente": vigente}, headers={"Cache-Control": "no-store"})

    @protegido(True)
    async def live_token(request: Request) -> Response:
        body = await _cuerpo_opcional(request)
        modelo = body.get("modelo") or "gemini"
        opciones = {
            "gemini": ("gemini", "Gemini", (GEMINI_MODELO,)),
            "qwen": ("qwen", "Qwen", llamada_qwen.MODELOS_QWEN),
            "openrouter": (
                llamada_openrouter.INTEGRACION,
                "OpenRouter",
                (llamada_openrouter.PREFIJO,),
            ),
        }
        if modelo not in opciones:
            raise ValueError("modelo debe ser gemini, qwen u openrouter")
        proveedor, nombre, motores = opciones[modelo]
        integ = integraciones()
        conf = integ.proveedor(proveedor)
        clave = conf.get("clave")
        huella = str(conf.get("claveId") or "")
        if not clave:
            raise ErrorHttp(
                409,
                {
                    "error": "sin_clave",
                    "detalle": i18n.t("Añade la clave de {0} en Integraciones").format(nombre),
                },
            )
        tope = integ.tope_eur(proveedor)
        gasto = await asyncio.to_thread(llamada_live.gasto_mes, store, ahora(), motores)
        if gasto["eur"] >= tope:
            raise ErrorHttp(
                409,
                {
                    "error": "tope",
                    "detalle": i18n.t(
                        "Has llegado al tope de {0} de {1} este mes. Súbelo en Integraciones."
                    ).format(llamada_live.importe(tope), nombre),
                },
            )
        llamada = body.get("llamada")
        if llamada is not None and not isinstance(llamada, str):
            raise ValueError("llamada debe ser texto")
        sesion = body.get("sesion")
        if sesion is not None and not isinstance(sesion, str):
            raise ValueError("sesion debe ser texto")
        # El sí a mandar la voz y el contexto al proveedor va con la clave (Integraciones).
        consentido = bool(integ.consentido(proveedor))
        entorno = await asyncio.to_thread(entorno_setup, n)
        try:
            if modelo == "openrouter":
                datos = await asyncio.to_thread(
                    llamada_live.emitir_ticket_openrouter,
                    str(integ.proveedor(proveedor).get("modelo") or llamada_openrouter.MODELO),
                    scopes=cfg.scopes,
                    ahora=ahora(),
                    store=store,
                    llamada=llamada,
                    sesion=sesion or None,
                    consentido=consentido,
                    **entorno,
                )
                return JSONResponse(datos)
            if modelo == "qwen":
                datos = await asyncio.to_thread(
                    llamada_live.emitir_ticket_qwen,
                    scopes=cfg.scopes,
                    ahora=ahora(),
                    store=store,
                    llamada=llamada,
                    sesion=sesion or None,
                    consentido=consentido,
                    **entorno,
                )
                return JSONResponse({**datos, "usuario": _quien()})
            datos = await asyncio.to_thread(
                llamada_live.emitir_token,
                str(clave),
                scopes=cfg.scopes,
                ahora=ahora(),
                store=store,
                llamada=llamada,
                sesion=sesion or None,
                consentido=consentido,
                sigue=lambda: permitido("gemini", huella),
                **entorno,
            )
        except SinConsentimiento as exc:
            raise ErrorHttp(409, {"error": "sin_consentimiento", "detalle": str(exc)}) from exc
        except llamada_live.SesionNoExiste as exc:
            raise ErrorHttp(
                404, {"error": "no existe", "detalle": i18n.t("Esa conversación ya no existe")}
            ) from exc
        except ErrorGoogle as exc:
            raise ErrorHttp(502, {"error": "google", "detalle": str(exc)[:300]}) from exc
        return JSONResponse({**datos, "usuario": _quien(), "huella": huella})

    async def live_qwen_ws(ws: WebSocket) -> None:
        """El puente con Qwen Omni Realtime. El ticket de un solo uso lo emitió `live_token` con
        el login; la clave de DashScope no sale del núcleo."""
        cfg_setup = llamada_qwen.canjear_ticket(ws.query_params.get("ticket") or "")
        integ = integraciones()
        conf = integ.proveedor("qwen")
        clave, huella = conf.get("clave"), str(conf.get("claveId") or "")
        # El sí se puede retirar entre el ticket y la conexión, o durante la llamada.
        if cfg_setup is None or not clave or not integ.consentido("qwen"):
            await ws.close(code=4401)
            return
        await ws.accept()
        await llamada_qwen.puente(
            ws, cfg_setup, str(clave), vigente=lambda: permitido("qwen", huella)
        )

    async def live_openrouter_ws(ws: WebSocket) -> None:
        """El puente con OpenRouter en directo, con el ticket de un solo uso de `live_token`."""
        dado = llamada_openrouter.canjear_ticket(ws.query_params.get("ticket") or "")
        integ = integraciones()
        conf = integ.proveedor(llamada_openrouter.INTEGRACION)
        clave, huella = conf.get("clave"), str(conf.get("claveId") or "")
        if dado is None or not clave or not integ.consentido(llamada_openrouter.INTEGRACION):
            await ws.close(code=4401)
            return
        await ws.accept()
        al_coste = (
            await asyncio.to_thread(llamada_live.apuntador_de_coste, store, dado["llamada"])
            if dado["llamada"]
            else None
        )
        await llamada_openrouter.puente(
            ws,
            dado["setup"],
            str(clave),
            modelo=dado["modelo"],
            al_coste=al_coste,
            vigente=lambda: permitido(llamada_openrouter.INTEGRACION, huella),
        )

    @protegido(True)
    async def live_eventos(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse(
            await asyncio.to_thread(llamada_live.guardar_eventos, store, body, ahora())
        )

    @protegido(True)
    async def live_audio_subir(request: Request) -> Response:
        llamada = request.query_params.get("llamada") or ""
        if not llamada:
            raise ValueError(i18n.t("falta la llamada"))
        guardar = llamada_live.guardar_audio_activo(n.ajustes("llamada"))
        # Apagado de serie: sin `[ext.llamada] guardar_audio`, el audio ni se lee. Una llamada a un
        # tercero nunca lo guarda.
        if not guardar:
            return JSONResponse({"ok": True, "guardado": False})
        doc = await asyncio.to_thread(store.get, llamada_live.COLECCION, llamada)
        if doc is not None and llamada_live.es_tercero(doc["data"]):
            raise ErrorHttp(
                409,
                {"error": "tercero", "detalle": i18n.t("Una llamada a un tercero no guarda audio")},
            )
        cuerpo = bytearray()
        async for trozo in request.stream():
            cuerpo += trozo
            if len(cuerpo) > llamada_live.AUDIO_MAX_BYTES:
                raise ErrorHttp(
                    413, {"error": "audio_grande", "detalle": i18n.t("El audio pasa de 50 MB")}
                )
        try:
            return JSONResponse(
                await asyncio.to_thread(
                    llamada_live.guardar_audio_de_llamada,
                    store,
                    data,
                    llamada,
                    bytes(cuerpo),
                    ahora(),
                    guardar=guardar,
                )
            )
        except llamada_live.AudioNoGuardado as exc:
            raise ErrorHttp(409, {"error": exc.motivo, "detalle": str(exc)}) from exc

    @protegido(False)
    async def live_audio_leer(request: Request) -> Response:
        datos = await asyncio.to_thread(
            llamada_live.audio_de_llamada, store, data, request.path_params["id"]
        )
        if datos is None:
            raise ErrorHttp(
                404, {"error": "no existe", "detalle": i18n.t("Esa llamada no tiene audio")}
            )
        return Response(datos, media_type=llamada_live.AUDIO_MIME)

    @protegido(True)
    async def live_mejora(request: Request) -> Response:
        body = await leer_json(request)
        try:
            return JSONResponse(
                await asyncio.to_thread(llamada_live.guardar_mejora, store, body, ahora())
            )
        except llamada_live.LlamadaTercero as exc:
            raise ErrorHttp(409, {"error": "tercero", "detalle": str(exc)}) from exc

    @protegido(True)
    async def live_fin(request: Request) -> Response:
        body = await leer_json(request)
        hecho = await asyncio.to_thread(llamada_live.guardar_fin, store, body, ahora())
        al_colgar = aporte().al_colgar
        if al_colgar is not None and hecho.get("id"):
            doc = await asyncio.to_thread(store.get, llamada_live.COLECCION, str(hecho["id"]))
            if doc is not None:
                await asyncio.to_thread(al_colgar, n, doc["data"])
        return JSONResponse(hecho)

    @protegido(False)
    async def ver_llamadas(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(llamada_live.listar, store))

    def _no_hay() -> ErrorHttp:
        return ErrorHttp(404, {"error": "no existe", "detalle": i18n.t("Esa llamada no existe")})

    @protegido(False)
    async def ver_llamada(request: Request) -> Response:
        try:
            datos = await asyncio.to_thread(
                llamada_registro.detalle, store, request.path_params["id"], data
            )
        except KeyError as exc:
            raise _no_hay() from exc
        return JSONResponse({**datos, "usuario": _quien()})

    @protegido(False)
    async def registro_llamadas(request: Request) -> Response:
        q = (request.query_params.get("q") or "")[:200]
        return JSONResponse(await asyncio.to_thread(llamada_registro.registro, store, q))

    @protegido(False)
    async def leer_llamada(request: Request) -> Response:
        try:
            datos = await asyncio.to_thread(
                llamada_registro.leer, store, request.path_params["id"], data
            )
        except KeyError as exc:
            raise _no_hay() from exc
        return JSONResponse(datos)

    @protegido(False)
    async def exportar_llamadas(request: Request) -> Response:
        llamada = request.query_params.get("llamada") or None
        todas = request.query_params.get("todas") in ("1", "true")
        filas = await asyncio.to_thread(llamada_registro.exportar, store, llamada, todas)
        seguro = re.sub(r"[^A-Za-z0-9_-]", "", llamada or "")[:80] or "todas"
        nombre = f"llamadas-{seguro}-{'turnos' if todas else 'valorados'}.jsonl"
        return Response(
            llamada_registro.a_jsonl(filas),
            media_type="application/x-ndjson",
            headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
        )

    @protegido(True)
    async def valorar_llamada(request: Request) -> Response:
        return JSONResponse(
            await asyncio.to_thread(
                llamada_live.valorar,
                store,
                request.path_params["id"],
                await leer_json(request),
                ahora(),
            )
        )

    @protegido(True)
    async def marcar_mejora(request: Request) -> Response:
        return JSONResponse(
            await asyncio.to_thread(
                llamada_live.marcar_mejora,
                store,
                request.path_params["id"],
                await leer_json(request),
                ahora(),
            )
        )

    @protegido(True)
    async def live_consulta(request: Request) -> Response:
        body = await leer_json(request)
        extra = {c.clave: c for c in aporte().consultas}

        def leer() -> str:
            # La foto del Feed: el mazo lee las mismas colecciones varias veces y decodificarlas
            # cada vez dejaba la voz callada en la llamada.
            foto = store.foto()
            lecturas = {
                clave: (lambda _s, _a, _n, c=c: c.leer(n, body)) for clave, c in extra.items()
            }
            texto = llamada_live.consultar(
                foto,
                cfg.scopes,
                body.get("que"),
                body.get("proyecto"),
                ahora(),
                body.get("tarea"),
                body.get("tema"),
                body.get("orden"),
                ritmo_uso=lambda _s, momento: registro.ritmo_uso(n, momento),
                lecturas=lecturas,
            )
            # `en_marcha` es la única lectura del paquete que una extensión puede ampliar.
            mas = extra.get("en_marcha")
            if mas is not None and body.get("que") == "en_marcha" and not body.get("proyecto"):
                texto += " " + mas.leer(n, body)
            return texto

        return JSONResponse({"texto": await asyncio.to_thread(leer)})

    def herramientas() -> llamada_herramientas.Herramientas:
        suyo = aporte()
        return llamada_herramientas.Herramientas(
            store,
            runner,
            ahora=ahora,
            owner_de=cfg.owner_de,
            nota=nota(),
            scopes=cfg.scopes,
            acciones=suyo.acciones_mazo,
            contexto=partial(llamada_live.contexto_conversacion, fuente=suyo.fuente_voz),
        )

    @protegido(True)
    async def live_mazo(request: Request) -> Response:
        return JSONResponse(await herramientas().mazo(await leer_json(request)))

    @protegido(True)
    async def live_tarea(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse(await asyncio.to_thread(herramientas().tarea, body))

    @protegido(True)
    async def live_conversacion(request: Request) -> Response:
        body = await leer_json(request)
        if body.get("carta") is not None:  # «abre la conversación de esto»
            return JSONResponse(await herramientas().conversacion_de_carta(body))
        return JSONResponse(await asyncio.to_thread(herramientas().conversacion, body))

    @protegido(True)
    async def live_preferencia(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse(await asyncio.to_thread(herramientas().preferencia, body))

    def gestion() -> llamada_gestion.Gestion:
        return llamada_gestion.Gestion(
            store,
            ahora=ahora,
            filas=lambda: llamada_gestion.filas_integraciones(store, integraciones(), ahora()),
            buscador=buscador,
            scopes=cfg.scopes,
        )

    @protegido(True)
    async def live_conversaciones(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse(await asyncio.to_thread(gestion().conversaciones, body))

    @protegido(True)
    async def live_integraciones(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse(await asyncio.to_thread(gestion().integraciones, body))

    @protegido(True)
    async def live_encargo(request: Request) -> Response:
        body = await leer_json(request)
        suyo = aporte()
        return JSONResponse(
            await llamada_encargo.crear_encargo(
                store,
                runner,
                body,
                scopes=cfg.scopes,
                owner_de=cfg.owner_de,
                nota=nota(),
                ahora=ahora(),
                fuente=suyo.fuente_voz,
                cierre=suyo.cierre_encargo,
            )
        )

    @protegido(True)
    async def live_voz_tiempo(request: Request) -> Response:
        body = await leer_json(request)
        sesion = body.get("sesion")
        if not isinstance(sesion, str) or not sesion:
            raise ValueError(i18n.t("falta la conversación"))
        return JSONResponse(
            await asyncio.to_thread(
                llamada_encargo.anotar_en_sesion,
                store,
                sesion,
                str(body.get("llamada") or ""),
                body.get("segundos"),
                ahora(),
                aporte().fuente_voz,
            )
        )

    @protegido(False)
    async def live_eventos_store(request: Request) -> Response:
        llamada = _id(request.query_params.get("llamada"))
        bruto = request.query_params.get("desde")
        try:
            desde = int(bruto) if bruto not in (None, "") else None
        except ValueError:
            raise ValueError(i18n.t("desde debe ser un número")) from None
        suyo = aporte()

        def avisos(momento: datetime) -> Sequence[Mapping[str, Any]]:
            return suyo.eventos(n, momento) if suyo.eventos is not None else []

        def leer() -> dict[str, Any]:
            no_preguntar = mazo_preferencias.leer(store)["no_preguntar"]
            hallado = llamada_eventos.eventos_store(
                store,
                llamada,
                desde,
                ahora(),
                no_preguntar=no_preguntar,
                es_encargo=suyo.es_encargo,
                avisos=avisos,
            )
            return llamada_eventos.con_conversaciones(
                hallado, store, runner, llamada, no_preguntar=no_preguntar
            )

        return JSONResponse(await asyncio.to_thread(leer))

    def _ruta_herramienta(h: HerramientaVoz) -> Route:
        @protegido(True)
        async def llamar(request: Request) -> Response:
            return JSONResponse(await resolver(h.llamar(n, await leer_json(request))))

        return Route(f"/api/llamada/live/{h.nombre}", llamar, methods=["POST"])

    return [
        Route("/api/llamada/motores", motores),
        Route("/api/llamada/live/token", live_token, methods=["POST"]),
        Route("/api/llamada/live/permiso", live_permiso),
        WebSocketRoute("/api/llamada/live/qwen", live_qwen_ws),
        WebSocketRoute(llamada_openrouter.RUTA_WS, live_openrouter_ws),
        Route("/api/llamada/live/eventos", live_eventos, methods=["POST"]),
        Route("/api/llamada/live/audio", live_audio_subir, methods=["POST"]),
        Route("/api/llamada/live/audio/{id}", live_audio_leer),
        Route("/api/llamada/live/mejora", live_mejora, methods=["POST"]),
        Route("/api/llamada/live/fin", live_fin, methods=["POST"]),
        Route("/api/llamadas", ver_llamadas),
        Route("/api/llamadas/exportar.jsonl", exportar_llamadas),
        Route("/api/llamadas/mejoras/{id}", marcar_mejora, methods=["POST"]),
        Route("/api/llamadas/registro", registro_llamadas),
        Route("/api/llamadas/registro/{id}", leer_llamada),
        Route("/api/llamadas/{id}", ver_llamada),
        Route("/api/llamadas/{id}/valorar", valorar_llamada, methods=["POST"]),
        Route("/api/llamada/live/consulta", live_consulta, methods=["POST"]),
        Route("/api/llamada/live/mazo", live_mazo, methods=["POST"]),
        Route("/api/llamada/live/tarea", live_tarea, methods=["POST"]),
        Route("/api/llamada/live/conversacion", live_conversacion, methods=["POST"]),
        Route("/api/llamada/live/preferencia", live_preferencia, methods=["POST"]),
        Route("/api/llamada/live/conversaciones", live_conversaciones, methods=["POST"]),
        Route("/api/llamada/live/integraciones", live_integraciones, methods=["POST"]),
        Route("/api/llamada/live/eventos-store", live_eventos_store),
        Route("/api/llamada/live/encargo", live_encargo, methods=["POST"]),
        Route("/api/llamada/live/voz-tiempo", live_voz_tiempo, methods=["POST"]),
        *(_ruta_herramienta(h) for h in aporte().herramientas),
    ]
