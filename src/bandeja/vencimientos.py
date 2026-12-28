"""Las cartas del Feed que vencen solas y el orden por prioridad. Apagado de serie.

Encendido en Ajustes («Que las cartas no esperen para siempre»), por código y sin modelo:

- Una pregunta de conversación sin respuesta sigue la opción recomendada **solo si quien pregunta
  la declaró reversible** (`reversible: true`): en 1 día si es de gusto y en 7 si es de estrategia
  (`por_que.tipo`). Sin esa declaración espera.
- Un aviso para leer se da por visto a los 3 días.
- **Todo lo demás espera**: lo legal, lo irreversible, lo que habla de dinero, de borrar, de
  publicar o de enviar (aunque venga declarado reversible), los permisos, las acciones en el PC,
  las preguntas sin `por_que` o sin recomendada y las de tarea
  (no dicen de qué clase son). Ante la duda, espera.
- Las cartas salen por prioridad (lo que frena tareas, lo que solo puede decidir la persona, lo que
  está a punto de vencer, los días que lleva), cada una con sus motivos.

El plazo cuenta desde la primera vez que la carta se ve con esto encendido: encenderlo no contesta
de golpe lo atrasado, y una carta apartada vuelve a empezar al volver. Lo que un tipo silenciado
saca del Feed no vence: la persona no lo está viendo.

`GET`/`PUT /api/vencimientos` (`{if_version, activo}`). La web está en `mazo_web/vencer.js`.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import (
    bandeja,
    i18n,
    mazo_preferencias,
    modelos,
    objetivos_momento,
    parciales,
    sesiones,
    uso,
)
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro, Trabajo
from bandeja.objetivos_ext import aun_no_activo as objetivos_momento_activo
from bandeja.preguntas import HEADER_MAX, esta_recomendada
from bandeja.store import Store, VersionConflict

log = logging.getLogger("bandeja.vencimientos")

CONFIG, DOC = "config", "vencimientos"
COLECCION = "vencimientos"  # una por carta viva: desde cuándo corre su plazo
ORIGEN = "vencimiento"
PLAZOS = {"gusto": timedelta(days=1), "estrategia": timedelta(days=7)}
PLAZO_AVISO = timedelta(days=3)
RECORDAR = timedelta(days=7)
POR_VUELTA = 3  # respuestas automáticas por minuto, como mucho: cada una gasta suscripción

# Segunda puerta tras `reversible`, por si quien pregunta se equivoca al declararlo: dinero, lo que
# no se deshace, lo que sale fuera y lo legal. Cubre lo que frena el gesto de deslizar (`pideTocar`
# en cartas-puro.js) y algo más. Una lista de palabras tiene huecos: por eso no es la única.
_DINERO = re.compile(
    r"€|\$|£|\busd\b|\beur\b|\b(?:euros?|d[oó]lar(?:es)?|pag\w*|gast(?:ar|amos|o|a|e)|autorizas|"
    r"compr\w*|contrat\w*|suscrip\w*|presupuesto|pay\w*|paid|spen[dt]\w*|buy\w*|bought|purchas\w*|"
    r"subscri\w*|charg\w*|billing|invoic\w*|refund\w*|renew\w*|hir(?:e|es|ed|ing)|money|budget|"
    r"checkout|credit ?card|dollars?|pounds?|authori[sz]\w*|"
    r"invert\w*|inversi[oó]n\w*|invest\w*|precios?|prices?|pricing|cobr\w*|fees?|"
    r"transferenc\w*|factur\w*|n[oó]minas?|cuotas?)\b",
    re.I,
)
_SENSIBLE = re.compile(
    r"\b(?:firm(?:ar|amos|a|o|e|emos)|hacienda|present(?:ar|amos)|borr\w*|elimin\w*|public\w*|"
    r"env[ií]\w*|irreversib\w*|no se puede deshacer|despl(?:ie|e)g\w*|lanz(?:ar|amos|a|o)|"
    r"lancemos|reinici\w*|restablec\w*|restablezc\w*|resete\w*|descart\w*|vac[ií](?:ar|amos|a|o|e|emos)|"
    r"limpi\w*|legal\w*|contrato\w*|impuesto\w*|datos personales|"
    r"delet\w*|remov\w*|drop(?:s|ped|ping)?|eras\w*|wip(?:e|es|ed|ing)|destr\w*|purg\w*|truncat\w*|"
    r"overwr\w*|force[ -]?push\w*|reset\w*|revok\w*|terminat\w*|shut(?:ting)? ?down|publish\w*|"
    r"releas\w*|go(?:es|ing)? live|tweet\w*|sign(?:s|ed|ing)?|contracts?|tax(?:es)?|gdpr|"
    r"personal data|submit\w*|send\w*|sent|e-?mail\w*|permanent\w*|unrecoverable|"
    r"(?:can ?not|can.?t) be (?:undone|reversed|recovered)|deploy\w*|launch\w*|ship(?:s|ped|ping)?|"
    r"discard\w*|clear(?:s|ed|ing)?|"
    r"cancel\w*|c(?:e|ie)rr(?:ar|amos|a|o|e|emos)|close[sd]?|closing|sobr?es?crib\w*|quit(?:ar|amos|a|o|e|emos)|"
    r"migr\w*|(?:dar|damos|doy|demos) de baja|unsubscrib\w*|unpublish\w*|signature|legally|"
    r"mand(?:ar|amos|a|o|e|emos)|tu[ií]t\w*|contact\w*|producci[oó]n|production|"
    r"fusion\w*|merg(?:e|es|ed|ing)|post(?:s|ed|ing)? (?:it|this|them|the|to|on)|"
    r"make (?:it |this |the repo )?public|revoc\w*|revoqu\w*)\b",
    re.I,
)

# Lo que lee el modelo al vencer una carta (no la persona).
TEXTO_VENCIDA = (
    "La persona no ha contestado en {dias} y tiene encendido que las preguntas reversibles "
    "sigan la opción recomendada. Respuestas:\n{respuestas}\n"
    "Sigue con ello. No hagas por esta respuesta nada que cueste dinero, tenga efectos legales "
    "o no se pueda deshacer: para eso pregunta otra vez."
)


def sensible(texto: str) -> bool:
    """¿Habla de dinero, de algo legal o que no se deshace, o de salir fuera?"""
    return bool(_DINERO.search(texto) or _SENSIBLE.search(texto))


def _iso(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fecha(valor: Any) -> datetime | None:
    if not isinstance(valor, str):
        return None
    try:
        d = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _textos(it: dict[str, Any], pregunta: dict[str, Any]) -> str:
    """Todo lo que dice qué pasaría al seguir la recomendada."""
    por = pregunta.get("por_que")
    partes = [
        it.get("title"),
        pregunta.get("header"),
        pregunta.get("question"),
        pregunta.get("desbloquea"),
        pregunta.get("hicimos"),
        por.get("texto") if isinstance(por, dict) else None,
    ]
    for o in pregunta.get("options") or []:
        if isinstance(o, dict):
            partes += [o.get("label"), o.get("description")]
    return "\n".join(str(p) for p in partes if p)


def _indice(pregunta: dict[str, Any]) -> int | None:
    for i, o in enumerate(pregunta.get("options") or []):
        if isinstance(o, dict) and esta_recomendada(str(o.get("label") or "")):
            return i
    return None


def plazo(it: dict[str, Any]) -> tuple[str, timedelta | None]:
    """Qué pasa con una pregunta de conversación si nadie contesta: `("adelante_recomendada", en
    cuánto)`, `("visto", en cuánto)` o `("esperar", None)`."""
    preguntas = [q for q in it.get("questions") or [] if isinstance(q, dict)]
    if not preguntas or it.get("bloqueoPc"):
        return "esperar", None
    if all(q.get("informativo") is True for q in preguntas):
        return "visto", PLAZO_AVISO
    plazos = []
    for q in preguntas:
        if q.get("permiso") or str(q.get("header") or "").strip().lower() == "permiso":
            return "esperar", None
        texto = _textos(it, q)
        if sensible(texto):
            return "esperar", None
        if q.get("informativo") is True:
            continue
        por = q.get("por_que")
        tipo = por.get("tipo") if isinstance(por, dict) else None
        if (
            q.get("reversible") is not True
            or tipo not in PLAZOS
            or q.get("multiSelect")
            or _indice(q) is None
        ):
            return "esperar", None
        plazos.append(PLAZOS[tipo])
    return ("adelante_recomendada", max(plazos)) if plazos else ("esperar", None)


def prioridad(
    it: dict[str, Any],
    *,
    desde: datetime,
    vence: datetime | None,
    solo_persona: bool,
    ahora: datetime,
) -> dict[str, Any]:
    """`{"nivel": 1-3, "puntos", "motivos"}`: cada señal suma una cantidad fija, así se puede decir
    por qué una carta va antes que otra."""
    puntos, motivos = 0, []
    colgadas = it.get("colgadasTotal")
    if isinstance(colgadas, int) and colgadas > 0:
        puntos += 40
        uno = colgadas == 1
        texto = i18n.t("frena 1 tarea") if uno else i18n.t("frena {0} tareas").format(colgadas)
        motivos.append(texto)
    dias = max((ahora - (_fecha(it.get("since")) or ahora)).days, 0)
    if dias:
        puntos += 3 * min(dias, 7)
        motivos.append(
            i18n.t("lleva 1 día") if dias == 1 else i18n.t("lleva {0} días").format(dias)
        )
    if solo_persona:
        puntos += 10
        motivos.append(i18n.t("solo la decides tú"))
        if ahora - desde >= RECORDAR:
            puntos += 15
            motivos.append(i18n.t("lleva más de 7 días esperando"))
    if vence and vence - ahora <= timedelta(hours=24):
        puntos += 15
        motivos.append(i18n.t("vence en menos de un día"))
    nivel = 1 if puntos >= 50 else 2 if puntos >= 25 else 3
    return {"nivel": nivel, "puntos": puntos, "motivos": motivos}


def activo(store: Store) -> bool:
    doc = store.get(CONFIG, DOC)
    return bool(doc and doc["data"].get("activo") is True)


def leer(store: Store) -> dict[str, Any]:
    doc = store.get(CONFIG, DOC)
    return {"activo": activo(store), "version": doc["version"] if doc else 0}


def _id(clave: str) -> str:
    return hashlib.sha256(clave.encode()).hexdigest()[:32]


def _desde(store: Store, clave: str) -> datetime | None:
    doc = store.get(COLECCION, _id(clave))
    return _fecha(doc["data"].get("desde")) if doc else None


def _anotar(store: Store, it: dict[str, Any], *, tarea: bool, ahora: datetime) -> dict[str, Any]:
    """La carta con su `vence` y su `prioridad`."""
    desde = _desde(store, str(it["key"])) or ahora
    al_vencer, cuanto = ("esperar", None) if tarea else plazo(it)
    vence = desde + cuanto if cuanto else None
    nueva = {
        **it,
        "vence": {"at": _iso(vence) if vence else None, "alVencer": al_vencer},
        "prioridad": prioridad(
            it,
            desde=desde,
            vence=vence,
            solo_persona=al_vencer == "esperar",
            ahora=ahora,
        ),
    }
    if al_vencer == "adelante_recomendada" and vence:
        # La carta dice en su propia línea qué saldrá (cartas-puro.js, `lineaVence`): el «Si no
        # contestas» de quien preguntó, o el de la ficha redactada, la contradiría.
        nueva["questions"] = [
            {k: x for k, x in q.items() if k != "si_no"} for q in it.get("questions") or []
        ]
        if red := it.get("redaccion"):
            prefijo = i18n.t("Si no contestas: {0}").format("")
            ficha = [f for f in red.get("ficha", []) if not str(f).startswith(prefijo)]
            nueva["redaccion"] = {**red, "ficha": ficha}
    return nueva


def editar(store: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
    if not activo(store):
        return items
    for fuente, tarea in (("preguntas", True), ("preguntas_chat", False)):
        cartas = [_anotar(store, it, tarea=tarea, ahora=ahora) for it in items.get(fuente) or []]
        items[fuente] = sorted(
            cartas, key=lambda c: (-c["prioridad"]["puntos"], str(c.get("since") or ""))
        )
    return items


def _silenciada(store: Store, it: dict[str, Any], silenciados: frozenset[str]) -> bool:
    carta = SimpleNamespace(tipo="chat", crudo=it)
    return mazo_preferencias.tipo_de_carta(cast(Any, carta)) in silenciados


def _ya_contestada(store: Store, sid: str, tool: str) -> bool:
    return any(
        tool == d["data"].get("respondeA") or tool in (d["data"].get("tambienRespondeA") or [])
        for d in store.query("runs", [("session", "==", sid)], sin=("steps",))
    )


def _comentada(store: Store, tool: str) -> bool:
    """¿Escribió o adjuntó algo la persona en esa consulta? Entonces hay que enviarlo."""
    return any(r.get("otra") or r.get("adjuntos") for r in parciales.leer(store, tool).values())


async def _seguir(n: Nucleo, it: dict[str, Any], dias: int) -> bool:
    sid, tool = str(it["session"]), str(it["id"])
    if _ya_contestada(n.store, sid, tool):
        return False
    sesion = n.store.get("sessions", sid)
    modelo = str(sesion["data"].get("model") or "") if sesion else ""
    if uso.agotado(n.store, modelo or modelos.modelo_de_tipo(n.store, "conversacion")):
        return False  # sin cupo: se intenta cuando lo haya
    respuestas, lineas = [], []
    hechas = parciales.leer(n.store, tool)  # lo que la persona sí contestó manda
    if any(r.get("adjuntos") for r in hechas.values()):
        return False  # sus imágenes no caben en esta respuesta: espera a que conteste el resto
    for k, q in enumerate(it["questions"]):
        if suya := hechas.get(str(k)):
            respuestas.append({c: suya[c] for c in ("header", "elegidas", "otra", "nota")})
            dicho = ", ".join([*suya["elegidas"], *([suya["otra"]] if suya["otra"] else [])])
            lineas.append(f"- {suya['header']}: {dicho} (lo contestó la persona)")
            continue
        opciones = q.get("options") or []
        indice = _indice(q)
        label = str(opciones[indice].get("label")) if indice is not None and opciones else ""
        if q.get("informativo") is True:
            label = "Visto"
        header = str(q.get("header") or "")[:HEADER_MAX]
        respuestas.append({"header": header, "elegidas": [label[:500]], "otra": "", "nota": ""})
        lineas.append(f"- {header}: {label}")
    cuanto = "1 día" if dias <= 1 else f"{dias} días"
    await n.runner.start(
        sid,
        TEXTO_VENCIDA.format(dias=cuanto, respuestas="\n".join(lineas)),
        display=i18n.t("Sin respuesta: sigue la recomendada"),
        responde_a=tool,
        respuestas=respuestas,
        origen=ORIGEN,
    )
    log.info("venció %s: se sigue la recomendada", it["key"])
    return True


async def vencer(n: Nucleo, ahora: datetime) -> bool:
    """El trabajo de cada vuelta: pone el reloj a las cartas nuevas, olvida el de las que ya no
    esperan y contesta las que vencieron."""
    store = n.store
    if not activo(store):
        for d in store.list(COLECCION):  # al volver a encender, los plazos empiezan de cero
            store.delete(COLECCION, d["id"], d["version"])
        return False
    # Sin los ganchos de las extensiones: el editor escondería (y redactaría) cartas desde aquí.
    items = bandeja.items(store, None, ahora, registro=Registro([]))
    if objetivos_momento_activo(n.cfg):  # lo que «aún no toca» no corre: la persona no lo ve
        apartadas = objetivos_momento.apartadas(store, items, ahora)
        for lista in ("preguntas", "preguntas_chat"):
            items[lista] = [c for c in items[lista] if c["key"] not in apartadas]
    cartas = [*items["preguntas"], *items["preguntas_chat"]]
    vivas = {_id(str(c["key"])) for c in cartas}
    for d in store.list(COLECCION):
        if d["id"] not in vivas:
            store.delete(COLECCION, d["id"], d["version"])
    for c in cartas:
        if store.get(COLECCION, _id(str(c["key"]))) is None:
            store.set(COLECCION, _id(str(c["key"])), {"desde": _iso(ahora)}, None)
    silenciados = mazo_preferencias.silenciados(store)
    hechas = 0
    for it in items["preguntas_chat"]:
        if hechas >= POR_VUELTA:
            break
        que, cuanto = plazo(it)
        desde = _desde(store, str(it["key"]))
        if not cuanto or not desde or ahora < desde + cuanto:
            continue
        if _silenciada(store, it, silenciados):
            continue
        try:
            if que == "visto" and not _comentada(store, str(it["id"])):
                bandeja.registrar(
                    store,
                    it["key"],
                    sesion=it["session"],
                    respuesta="visto",
                    titulo=str(it.get("title") or ""),
                    ahora=ahora,
                )
                sesiones.cerrar_pregunta(store, str(it["session"]), str(it["id"]))
                hechas += 1
            elif await _seguir(n, it, cuanto.days):
                hechas += 1
        except Exception:
            log.exception("no se pudo vencer %s", it["key"])
    return hechas > 0


def rutas(n: Nucleo) -> list[BaseRoute]:
    assert n.protegido and n.leer_json and n.version
    protegido, leer_json, version, store = n.protegido, n.leer_json, n.version, n.store

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(leer(store))

    @protegido(True)
    async def poner(request: Request) -> Response:
        body = await leer_json(request)
        if not isinstance(body.get("activo"), bool):
            raise ValueError(i18n.t("falta activo"))
        doc = store.get(CONFIG, DOC)
        actual = doc["version"] if doc else 0
        if version(body) != actual:
            raise VersionConflict(CONFIG, DOC, actual)
        store.set(CONFIG, DOC, {"activo": body["activo"]}, doc["version"] if doc else None)
        return JSONResponse(leer(store))

    return [
        Route("/api/vencimientos", ver),
        Route("/api/vencimientos", poner, methods=["PUT"]),
    ]


def enganchar(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Suma el vencimiento a la extensión que da `fabrica` (el Mazo), sin pisar lo que traiga."""

    def con(cfg: Config) -> Extension:
        base = fabrica(cfg)
        rutas_base, editar_base = base.rutas, base.editar_bandeja

        def rutas_todas(n: Nucleo) -> Sequence[BaseRoute]:
            return [*(rutas_base(n) if rutas_base else ()), *rutas(n)]

        def editar_todo(store: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
            if editar_base:
                items = editar_base(store, items, ahora)
            return editar(store, items, ahora)

        return replace(
            base,
            rutas=rutas_todas,
            editar_bandeja=editar_todo,
            trabajos=(*base.trabajos, Trabajo("vencer-cartas", vencer)),
            privadas=(*base.privadas, COLECCION),
            protegidos=(*base.protegidos, (CONFIG, DOC)),
        )

    return con
