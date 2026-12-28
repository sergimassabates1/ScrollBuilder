"""La extensión «Demos» de la bandeja: encender la demo de cualquier proyecto con un botón.

- `GET  /api/demos`: dónde corren y una fila por proyecto.
- `GET  /api/demos-sitio`: solo dónde corren (barato: no mira ninguna demo).
- `PUT  /api/demos-sitio` `{sitio?, servidor?}`: el sitio de todos los proyectos.
- `POST /api/demos-sitio/probar`: comprueba que se entra en el servidor.
- `PUT  /api/demos/{id}` `{sitio}`: el sitio de un proyecto (`null`: el de todos).
- `POST /api/demos/{id}/preparar` `{nota?}`: abre una conversación en el proyecto para que Claude
  deje la receta.
- `POST /api/demos/{id}/encender` `{horas?, firma?, forzar?}` y `/apagar`.

La lógica está en `demos.py`; la web, en `demos_web/`. Se carga con
`extensiones = ["bandeja.demos_ext:extension"]`. Otra extensión mete aquí sus demos con
`Extension.demos`."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import demos, demos_mcp, i18n, sesiones
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Trabajo, Vista

if TYPE_CHECKING:
    from bandeja.config import Config

WEB = Path(__file__).resolve().parent / "demos_web"
NOMBRE = "demos"

_SITIO = {
    "local": (
        "en este equipo. La receta es `comando` y `puerto`. El comando se queda en primer plano y "
        "corre en la carpeta del proyecto; elige un puerto libre que no sea el típico (3000, 5173, "
        "8000), para no chocar con otros proyectos"
    ),
    "servidor": (
        "en el servidor del usuario, «{servidor}», por SSH. Lleva allí el proyecto (git o rsync, "
        "sin claves ni ficheros .env), instala lo que necesite dentro de su carpeta y sin sudo, y "
        "averigua en qué dirección se abre. La receta es `comando`, `puerto`, `carpeta` (la del "
        "servidor) y `url`. No toques nada más de ese servidor; si hace falta abrir un puerto o "
        "cambiar el dominio, díselo al usuario"
    ),
    "externo": (
        "en un servicio externo (Vercel, Netlify, Fly…). Si ya está publicada, busca su dirección. "
        "Si no, propón un servicio gratuito y pregunta al usuario antes de publicar, crear cuentas "
        "o gastar. La receta es solo `url`"
    ),
}


def prompt_preparar(nombre: str, pid: str, sitio: str, servidor: str, nota: str) -> str:
    donde = i18n.t(_SITIO[sitio]).format(servidor=servidor)
    texto = i18n.t(
        "Prepara la demo del proyecto «{0}» para que el usuario la encienda con un botón. "
        "Tiene que correr {1}.\n\n"
        "1. Mira cómo se arranca el proyecto (README, package.json, Makefile, compose…) y elige "
        "lo que mejor lo enseña a otra persona.\n"
        "2. Instala las dependencias que falten y comprueba que arranca; para lo que arranques. "
        "En este equipo, que escuche solo en 127.0.0.1: así no se ve desde la red.\n"
        "3. Guarda la receta con la herramienta `{2}` (`accion: preparar`, `proyecto: {3}`).\n"
        "4. Si no hay nada que enseñar todavía, no inventes una demo: dilo y propón la más "
        "pequeña.\n\n"
        "No cambies el código del proyecto salvo que sin eso no arranque. Acaba con una o dos "
        "frases: qué se verá al encenderla."
    ).format(nombre, donde, demos_mcp.HERRAMIENTA, pid)
    return texto + ("\n\n" + i18n.t("El usuario añade: «{0}»").format(nota) if nota else "")


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido and n.leer_json and n.ahora, i18n.t("Nucleo sin ayudas de rutas")
    protegido, _json, _ahora = n.protegido, n.leer_json, n.ahora
    d = demos.de(n)
    abriendo: dict[str, asyncio.Lock] = {}

    async def _hacer(fn: Callable[..., Any], *args: Any, **kw: Any) -> Any:
        """Fuera del bucle de eventos (systemd, SSH, URLs) y con los errores en llano."""
        try:
            return await asyncio.to_thread(fn, *args, **kw)
        except demos.ErrorDemo as exc:
            raise ErrorHttp(409, {"error": exc.codigo, "detalle": str(exc)}) from exc

    async def _cuerpo(request: Request) -> dict[str, Any]:
        return await _json(request) if await request.body() else {}

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await _hacer(d.todas))

    @protegido(False)
    async def ver_config(request: Request) -> Response:
        return JSONResponse(d.config())

    @protegido(True)
    async def configurar(request: Request) -> Response:
        body = await _json(request)
        return JSONResponse(await _hacer(d.configurar, body.get("sitio"), body.get("servidor")))

    @protegido(True)
    async def probar(request: Request) -> Response:
        destino = d.config()["servidor"]
        if not destino:
            raise ValueError(i18n.t("Escribe antes tu servidor."))
        await _hacer(d.servidor_.probar, destino)
        return JSONResponse({"ok": True})

    @protegido(True)
    async def cambiar(request: Request) -> Response:
        body = await _json(request)
        if set(body) != {"sitio"}:
            raise ValueError(i18n.t("solo se cambia `sitio`"))
        pid = request.path_params["id"]
        await _hacer(d.elegir_sitio, pid, body["sitio"])
        return JSONResponse(await _hacer(d.estado, pid))

    @protegido(True)
    async def preparar(request: Request) -> Response:
        pid = request.path_params["id"]
        nota = str((await _cuerpo(request)).get("nota") or "").strip()[: demos.NOTA_MAX]
        async with abriendo.setdefault(pid, asyncio.Lock()):  # un doble toque, una conversación
            fila = await _hacer(d.estado, pid)
            if fila["estado"] == "preparando":
                return JSONResponse(fila)
            if fila.get("propia"):
                raise ValueError(i18n.t("esta demo ya está preparada"))
            if fila["estado"] in ("encendida", "arrancando") and fila["sitio"] != "externo":
                raise ErrorHttp(
                    409, {"error": "encendida", "detalle": i18n.t("Apágala antes de cambiarla.")}
                )
            if fila["sitio"] is None:
                raise ErrorHttp(
                    409,
                    {"error": "sitio", "detalle": i18n.t("Elige antes dónde corren tus demos.")},
                )
            texto = prompt_preparar(
                fila["nombre"], pid, fila["sitio"], d.config()["servidor"], nota
            )
            sid = n.runner.new_session(pid, i18n.t("Preparar la demo"), None, n.cfg.owner_de(pid))
            rid = await n.runner.start(
                sid, texto, display=nota or i18n.t("Prepara la demo del proyecto")
            )
            sesiones.del_usuario(n.store, sid, _ahora())
            await _hacer(d.preparando, pid, sid, rid)
            return JSONResponse(await _hacer(d.estado, pid))

    @protegido(True)
    async def encender(request: Request) -> Response:
        body = await _cuerpo(request)
        firma, forzar = body.get("firma"), body.get("forzar", False)
        if not isinstance(forzar, bool):
            raise ValueError(i18n.t("`forzar` es verdadero o falso"))
        fila = await _hacer(
            d.encender,
            request.path_params["id"],
            horas=body.get("horas"),
            firma=firma if isinstance(firma, str) else None,
            forzar=forzar,
        )
        return JSONResponse(fila)

    @protegido(True)
    async def apagar(request: Request) -> Response:
        olvidar = (await _cuerpo(request)).get("olvidar", False)
        if not isinstance(olvidar, bool):
            raise ValueError(i18n.t("`olvidar` es verdadero o falso"))
        return JSONResponse(await _hacer(d.apagar, request.path_params["id"], olvidar=olvidar))

    return [
        Route("/api/demos", ver),
        Route("/api/demos-sitio", ver_config),
        Route("/api/demos-sitio", configurar, methods=["PUT"]),
        Route("/api/demos-sitio/probar", probar, methods=["POST"]),
        Route("/api/demos/{id}", cambiar, methods=["PUT"]),
        Route("/api/demos/{id}/preparar", preparar, methods=["POST"]),
        Route("/api/demos/{id}/encender", encender, methods=["POST"]),
        Route("/api/demos/{id}/apagar", apagar, methods=["POST"]),
    ]


async def _vuelta(n: Nucleo, ahora: datetime) -> bool:
    return await asyncio.to_thread(demos.de(n).revisar)


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.demos_ext:extension"]`."""
    return Extension(
        nombre=NOMBRE,
        rutas=rutas,
        vistas=(
            # Al entrar: el selector de sitio, el paso del primer uso y Ajustes → Demos.
            Vista(
                "demos-sitio",
                "Dónde corren las demos",
                "demos-sitio.js",
                css=("demos.css",),
            ),
            Vista("demo", "Demos", "demos.js", demanda="demo"),
        ),
        estaticos=WEB,
        trabajos=[Trabajo("apagado", _vuelta)],
        herramientas_mcp=("bandeja.demos_mcp:HERRAMIENTAS",),
        permisos_allow=[demos_mcp.NOMBRE_COMPLETO],
        # Lo que se ejecuta y lo que el usuario aprobó: solo por la API y la herramienta.
        privadas=(demos.COLECCION, demos.CONFIG[0]),
    )
