"""Ajustes, bloque «Lo que he aprendido de ti» y el enganche de `aprendizajes` en una extensión.

- `POST /api/aprendizajes`: `{texto, proyecto?}`, desde una carta del Feed.
- `GET /api/aprendizajes`: `{items: [{id, version, texto, proyecto, proyecto_nombre, estado}]}`.
- `PUT /api/aprendizajes/{id}`: `{if_version, texto?, estado?}`.
- `DELETE /api/aprendizajes/{id}`: `{if_version}`.

La vista es `mazo_web/aprendizajes.js`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import aprendizajes, areas, i18n, vencimientos
from bandeja.config import Config
from bandeja.esperas import run_de_bandeja
from bandeja.extensiones import Extension, Nucleo, Vista
from bandeja.store import Doc, Store

# Lo que una regla no puede callar además de lo que frena los vencimientos. Va aparte: allí una
# palabra corriente haría esperar preguntas que pueden seguir solas; aquí, ante la duda, no.
_DE_LA_PERSONA = re.compile(
    r"\b(?:transferenc\w*|transfer\w*|precios?|tarifas?|cobr\w+|factur\w+|reembols\w+|n[oó]minas?|"
    r"sueldos?|salari\w*|dinero|presupuesto|inversi[oó]n|banco|pr[eé]stamos?|multa\w*|descuentos?|"
    r"(?:mand|env[ií]|publiqu|public)\w*|newsletters?|"
    r"(?:avis|escrib|contact|invit|llam)\w* (?:\w+ ){0,3}(?:clientes?|usuari[oa]s?|gente|"
    r"personas?|contactos?)|"
    r"(?:a|de) (?:los |las )?(?:clientes?|usuari[oa]s?|suscriptor(?:es|as))|"
    r"correos?|e-?mails?|tel[eé]fonos?|direcci[oó]n(?:es)?|datos|dni|pasaporte|contrase[nñ]as?|"
    r"(?:acceso|permisos?) (?:de )?administrador\w*|admin(?:istrator)? access|"
    r"producci[oó]n|sobr?e?escrib\w+|contrat\w+|legal\w*|demand\w*|abogad\w*|despe?d[ií]\w*|"
    r"revoc\w*|revoqu\w*|renov\w*|renuev\w*|cuotas?|al mes|al a[nñ]o|"
    r"mensual(?:es|idad(?:es)?)?|anual(?:es|idad(?:es)?)?|"
    r"t[eé]rminos|condiciones (?:de (?:uso|servicio|venta)|generales)|privacidad|cookies|"
    r"licencias?|"
    r"prices?|pricing|invoices?|refunds?|bank|loans?|salar(?:y|ies)|wages?|discounts?|"
    r"(?:a|the|pay|this) fine|fined|fines|fir(?:e|es|ed|ing)|su(?:e|es|ed|ing)|lawsuits?|lawyers?|"
    r"attorneys?|passwords?|passports?|id (?:number|card)|national id|"
    r"(?:notify|tell|warn|invite|contact|call|message|ask) (?:\w+ ){0,3}(?:customers?|users?|"
    r"people|clients?|subscribers?|contacts?)|"
    r"send\w*|sent|publish\w*|phones?|addresses|data|production|overwrit\w+|per (?:month|year)|"
    r"a month|"
    r"terms|privacy|licen[sc]\w*)\b",
    re.I,
)

# Las áreas cuyas preguntas decide la persona, aunque el texto no lo delate
AREAS_SUYAS = ("legal", "finanzas")
PROYECTO_MAX = 100  # un id de proyecto no llega ni de lejos


def _frases(valor: Any) -> list[str]:
    """Los textos que cuelgan de `valor`, sin ids ni fechas."""
    if isinstance(valor, str):
        return [valor]
    if isinstance(valor, list):
        return [t for x in valor for t in _frases(x)]
    if isinstance(valor, dict):
        fuera = ("at", "to", "id", "run", "tool", "imagen", "answer", "answeredAt")
        return [t for k, v in valor.items() if k not in fuera for t in _frases(v)]
    return []


def _admite(store: Store, tarea: Any, pregunta: Any, *textos: Any) -> bool:
    """¿Puede una regla aprendida callar preguntas como esta? Ante la duda, no."""
    if not isinstance(pregunta, dict) or pregunta.get("permiso") or pregunta.get("informativo"):
        return False
    if str(pregunta.get("header") or "").strip().lower() == "permiso":
        return False
    por = pregunta.get("por_que")
    if isinstance(por, dict) and por.get("tipo") in ("legal", "irreversible"):
        return False
    doc = store.get("tasks", tarea) if isinstance(tarea, str) and tarea else None
    t = doc["data"] if doc else {}
    if areas.area_de(t) in AREAS_SUYAS:
        return False
    todo = _frases([pregunta, t.get("title"), *textos])
    texto = "\n".join(todo)
    return not (vencimientos.sensible(texto) or _DE_LA_PERSONA.search(texto))


def _de_tarea(store: Store, it: dict[str, Any]) -> bool:
    doc = store.get("tasks", str(it.get("id")))
    pregunta = doc["data"].get("question") if doc else None
    suyo = [it.get(k) for k in ("title", "text", "options", "redaccion")]
    return _admite(store, it.get("id"), pregunta, *suyo)


def marcar_reglas(store: Store, items: dict[str, Any]) -> dict[str, Any]:
    """Cada pregunta del Feed dice si admite «Esto no me lo preguntes» (`regla`, una por
    pregunta)."""
    tareas = [{**it, "regla": [_de_tarea(store, it)]} for it in items.get("preguntas") or []]
    chats = []
    for it in items.get("preguntas_chat") or []:
        comun = (it.get("title"), it.get("redaccion"))
        admite = [
            not (it.get("bloqueoPc") or it.get("eleccion"))
            and _admite(store, it.get("task"), q, *comun)
            for q in it.get("questions") or []
        ]
        chats.append({**it, "regla": admite})
    return {**items, "preguntas": tareas, "preguntas_chat": chats}


def _se_admite(store: Store, de: Any) -> bool:
    """Lo mismo, leyendo la pregunta guardada de la que sale la regla: `{tarea}` o
    `{sesion, run, tool, k}`."""
    if not isinstance(de, dict):
        return False
    if de.get("tarea"):
        return _de_tarea(store, {"id": de["tarea"]})
    sesion = store.get("sessions", str(de.get("sesion")))
    k = de.get("k")
    if sesion is None or not isinstance(k, int):
        return False
    s = sesion["data"]
    # la tarjeta se lee del run: la respuesta puede haber llegado antes que su regla
    datos = run_de_bandeja(store, str(de.get("run")))
    if not datos or datos.get("session") != de.get("sesion"):
        return False
    pasos = [p for p in datos.get("steps") or [] if isinstance(p, dict)]
    paso = next((p for p in pasos if p.get("id") == de.get("tool")), None)
    preguntas = paso.get("pregunta") if paso else None
    if not isinstance(preguntas, list) or not 0 <= k < len(preguntas):
        return False
    return _admite(store, s.get("task"), preguntas[k], s.get("title"))


def _regla(pregunta: str) -> str:
    """La misma frase que escribe `mazo_web/regla.js`."""
    corta = pregunta if len(pregunta) <= 90 else f"{pregunta[:89]}…"
    base = i18n.t(
        "No me preguntes cosas como “{0}”: decide tú, salvo dinero, legal, lo que no se pueda "
        "deshacer, publicar o enviar fuera y datos de otras personas."
    )
    return base.format(corta)


def apuntar_de_carta(store: Store, tipo: str, it: dict[str, Any]) -> tuple[Doc, str | None] | None:
    """«Esto no me lo preguntes» dicho de la carta que se ve (`pregunta` de tarea o `chat`):
    `(el aprendizaje, estado de antes)`, o `None` si esa la decide la persona."""
    if tipo == "pregunta":
        de: dict[str, Any] = {"tarea": it.get("id")}
        pregunta = it.get("text") or it.get("title")
    else:
        qs = it.get("questions") or []
        if tipo != "chat" or it.get("bloqueoPc") or len(qs) != 1 or not isinstance(qs[0], dict):
            return None
        de = {"sesion": it.get("session"), "run": it.get("run"), "tool": it.get("id"), "k": 0}
        pregunta = qs[0].get("question") or qs[0].get("header") or it.get("title")
    if not pregunta or not _se_admite(store, de):
        return None
    antes = {d["id"]: d["data"].get("estado") for d in aprendizajes.listar(store)}
    scope = it.get("scope")
    # como el Feed: un proyecto que ya no está en la config no vuelve la regla general
    proyecto = str(scope) if scope and scope != "*" else None
    doc = aprendizajes.apuntar(store, _regla(str(pregunta)), proyecto)
    return doc, antes.get(doc["id"])


def rutas(n: Nucleo) -> list[BaseRoute]:
    assert n.protegido and n.leer_json and n.version  # los pone el servidor
    leer_json, version = n.leer_json, n.version

    def vista() -> JSONResponse:
        nombres = {i: s.name for i, s in n.cfg.scopes.items()}

        def donde(datos: Mapping[str, Any]) -> str | None:
            suyos = aprendizajes.ambito(datos)
            if suyos is None:
                return None  # general
            return ", ".join(nombres.get(p, p) for p in suyos) or i18n.t("No se usa aquí")

        items = [
            {
                "id": d["id"],
                "version": d["version"],
                "texto": d["data"].get("texto"),
                "estado": d["data"].get("estado"),
                "proyecto": d["data"].get("proyecto"),
                "proyecto_nombre": donde(d["data"]),
            }
            for d in reversed(aprendizajes.listar(n.store))
        ]
        return JSONResponse({"items": items})

    @n.protegido(False)
    async def ver(request: Request) -> Response:
        return vista()

    @n.protegido(True)
    async def cambiar(request: Request) -> Response:
        body = await leer_json(request)
        apr = request.path_params["id"]
        if request.method == "DELETE":
            n.store.delete(aprendizajes.COLECCION, apr, version(body))
            return vista()
        cambios: dict[str, Any] = {}
        if "texto" in body:
            cambios["texto"] = aprendizajes.limpiar(body["texto"])
        if "estado" in body:
            if body["estado"] not in aprendizajes.ESTADOS:
                raise ValueError(i18n.t("estado desconocido"))
            cambios["estado"] = body["estado"]
        if not cambios:
            raise ValueError(i18n.t("no hay cambios"))
        if n.store.get(aprendizajes.COLECCION, apr) is None:
            raise KeyError(apr)
        n.store.update(aprendizajes.COLECCION, apr, cambios, version(body))
        return vista()

    @n.protegido(True)
    async def nuevo(request: Request) -> Response:
        # «Esto no me lo preguntes» de una carta del Feed: lo dicta la persona con un toque
        body = await leer_json(request)
        # General solo si no dice ninguno: uno que ya no está en la config se queda con su nombre
        proyecto = body.get("proyecto") or None
        if proyecto is not None and not (
            isinstance(proyecto, str) and proyecto.strip() and len(proyecto) <= PROYECTO_MAX
        ):
            raise ValueError(i18n.t("proyecto: un id o nada"))
        if not _se_admite(n.store, body.get("de")):
            raise ValueError(i18n.t("Esta la decides tú: no se puede dejar de preguntar."))
        aprendizajes.apuntar(n.store, body.get("texto"), proyecto)
        return vista()

    return [
        Route("/api/aprendizajes", ver),
        Route("/api/aprendizajes", nuevo, methods=["POST"]),
        Route("/api/aprendizajes/{id}", cambiar, methods=["PUT", "DELETE"]),
    ]


def con_aprendizajes(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Suma a la extensión que da `fabrica` todo lo de los aprendizajes. La fábrica tiene que
    traer ya `rutas` y `estaticos`."""

    def con(cfg: Config) -> Extension:
        e = fabrica(cfg)
        suyas, editar = e.rutas, e.editar_bandeja
        assert suyas

        def marcar(store: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
            return marcar_reglas(store, editar(store, items, ahora) if editar else items)

        return replace(
            e,
            rutas=lambda n: [*suyas(n), *rutas(n)],
            editar_bandeja=marcar,
            # Sin pestaña: el script solo registra un bloque de Ajustes y se carga al abrirlos.
            vistas=(
                *e.vistas,
                Vista(
                    "aprendizajes",
                    i18n.t("Lo que he aprendido de ti"),
                    "aprendizajes.js",
                    css=("aprendizajes.css",),
                    demanda="ajustes",
                ),
            ),
            # Fuera del tablero: una tarea no se escribe sus propias instrucciones.
            privadas=(*e.privadas, aprendizajes.COLECCION),
            herramientas_mcp=(*e.herramientas_mcp, "bandeja.aprendizajes:HERRAMIENTA_MCP"),
            permisos_allow=(*e.permisos_allow, aprendizajes.NOMBRE_COMPLETO),
            escucha=lambda: aprendizajes.ESCUCHA,
            regla_siempre=aprendizajes.bloque,
        )

    return con
