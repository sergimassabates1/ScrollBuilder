"""Las tareas que esperan algo de la persona, en el Feed: las que son suyas (`owner: "yo"`) y se
pueden hacer ya. Sus preguntas, recordatorios y resultados tienen cada uno su carta; esto es el
resto, que antes solo se veía en «En directo». La que puede hacer Claude no sale nunca: se le pasa
sola (`pasar_a_claude`), sin pedir permiso para empezarla.

Cada tarea es una carta, y a la vez salen como mucho `A_LA_VEZ`: primero las que solo puede hacer la
persona, luego lo que más frena o antes vence, y al resolver una entra la siguiente. Llegan ya
preparadas (`esperan_ayuda`): el correo escrito, las opciones o los pasos.

- `POST /api/esperan/{id}/responder` `{if_version, texto}`: la decisión o el comentario de la
  persona; queda en la tarea y Claude la sigue con ello.
- `POST /api/esperan/{id}/correo` `{if_version, para, asunto, texto}`: envía ese correo desde su
  Gmail, tal como lo ve, y da la tarea por hecha. Solo desde la web, con su botón.

Se engancha a la extensión del Mazo con `@esperan.enganchar`. Todo local, sin modelos.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import (
    automaticas,
    bandeja,
    correo,
    directo,
    i18n,
    integraciones,
    juntar,
    mazo_voz,
    pausas,
)
from bandeja.editar_tarea import editar
from bandeja.esperan_ayuda import COLECCION as AYUDAS
from bandeja.esperan_ayuda import Ayudante
from bandeja.extensiones import Nucleo
from bandeja.linea import iso
from bandeja.store import DELETE, Store, VersionConflict
from bandeja.tareas import es_recordatorio, espera_al_usuario

if TYPE_CHECKING:
    from bandeja.config import Config
    from bandeja.extensiones import Extension

CLAVE = "esperan"  # la de `/api/bandeja`
A_LA_VEZ = 5  # cartas a la vez, entre todos los proyectos
PRONTO = timedelta(days=3)  # una que vence antes va delante
TEXTO_RESPUESTA_MAX = 8000
RESUMEN_MAX = 220
DETALLE_MAX = 12_000  # tras «Ver más», la tarea entera: solo así se le da a Claude desde aquí
FRASE_VOZ = "Hay tareas que esperan algo tuyo."
NOTA = (
    "Es una tarea suya que te pasa con esta respuesta. Haz todo lo que ya se pueda hacer con ella. "
    "Si con eso queda terminada, ciérrala. Si aún falta algo que solo puede hacer la persona, "
    'déjala en `frontier` con `owner: "yo"` y la descripción al día, con todo preparado: a quién '
    "escribir (la dirección exacta) y el correo entero, las opciones o los pasos con sus enlaces."
)


# El markdown que se quita es el que lo es sin duda: un comando o una ruta (`./app_*.deb`,
# `src/**/*.py`, «Red > Wi-Fi») se copia tal cual de la tarjeta.
_CERCA = re.compile(r"^ {0,3}(?:```|~~~)")
_CODIGO = re.compile(r"`([^`\n]+)`")
_ENLACE = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")
_NEGRITA = re.compile(r"(?<![\w*/.\\])\*\*(?![\s*/.])(.+?)(?<![\s*/\\])\*\*(?![\w*/])")
_TITULO_O_CITA = re.compile(r"^ {0,3}(?:(?:#{1,6}|>)(?:[ \t]+|$))+")
_VINETA = re.compile(r"^([ \t]*)\*(?=[ \t])")


def _sin_marcas(linea: str) -> str:
    """Una línea de markdown sin sus marcas. Lo que va entre acentos graves no se toca."""
    codigo: list[str] = []

    def guardar(m: re.Match[str]) -> str:
        codigo.append(m[1])
        return f"\0{len(codigo) - 1}\0"

    linea = _CODIGO.sub(guardar, linea.replace("\0", ""))
    linea = _VINETA.sub(r"\1-", _TITULO_O_CITA.sub("", linea))
    linea = _NEGRITA.sub(r"\1", _ENLACE.sub(r"\1 (\2)", linea))
    return re.sub("\0(\\d+)\0", lambda m: codigo[int(m[1])], linea).rstrip()


def _lineas(texto: str) -> str:
    """El markdown de una descripción, con sus líneas y sangrías: unos pasos o un correo se copian
    enteros."""
    lineas, en_bloque = [], False
    for linea in texto.split("\n"):
        if _CERCA.match(linea):
            en_bloque = not en_bloque
        else:
            lineas.append(linea.rstrip() if en_bloque else _sin_marcas(linea))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip("\n")


def _plano(texto: str) -> str:
    """Como `_lineas`, como texto corrido."""
    return " ".join(_lineas(texto).split())


def _corto(texto: str, tope: int) -> str:
    return texto if len(texto) <= tope else texto[: tope - 1].rsplit(" ", 1)[0] + "…"


def _entera(t: dict[str, Any]) -> str:
    """Todo lo que Claude recibiría de la tarea: la descripción y, si lo hay, su encargo aparte."""
    encargo = _lineas(str(t.get("prompt") or ""))
    partes = [
        _lineas(str(t.get("desc") or "")),
        *([i18n.t("Encargo: {0}").format(encargo)] * bool(encargo)),
    ]
    return "\n\n".join(p for p in partes if p)


def _se_ve_entera(t: dict[str, Any]) -> bool:
    """Si la carta enseña todo lo que Claude recibiría, sin cortar nada ni perder un enlace. Si no,
    antes de dársela hay que abrir la tarea."""
    entera = _entera(t)
    original = f"{t.get('desc') or ''}\n{t.get('prompt') or ''}"
    return len(entera) <= DETALLE_MAX and all(
        u in entera for u in re.findall(r"https?://[^\s)\]>]+", original)
    )


def _vence_pronto(t: dict[str, Any], ahora: datetime) -> bool:
    due = str(t.get("due") or "")[:10]
    return bool(due) and due <= (ahora + PRONTO).date().isoformat()


def _esperando(store: Store, cfg: Config, ahora: datetime) -> list[tuple[dict[str, Any], Any]]:
    """(fila de `directo.humanas`, tarea) de lo que ya se puede hacer, en su orden. Cuentan los
    proyectos del foco y los de las tareas automáticas: en ellos Claude trabaja y puede quedarse
    esperando."""
    activos = set(automaticas.leer(store).proyectos)
    filas = directo.humanas(store, ahora, tambien=activos)["t"]
    tareas = {d["id"]: d for d in store.list("tasks")}
    fichas = {d["id"]: d["data"] for d in store.list("scopes")}
    con_run = directo.tareas_con_run(store)
    out = []
    for fila in filas:
        doc = tareas.get(fila["id"])
        if doc is None or fila["pregunta"]:
            continue  # las preguntas ya tienen su carta
        t = doc["data"]
        ficha = fichas.get(fila["s"]) or {}
        if ficha.get("type") == "personal" or (ficha.get("fuera") and "quitado" in ficha):
            continue
        if fila["s"] not in cfg.scopes or es_recordatorio(t) or espera_al_usuario(t):
            continue
        lane: dict[str, Any] = t["lane"] if isinstance(t.get("lane"), dict) else {}
        en_otras_manos = t.get("status") == "running" and lane.get("by") not in (None, "", "yo")
        # Recién contestada y sin ser expresamente suya: la tiene Claude, ya no la persona.
        q = t.get("question")
        contestada = isinstance(q, dict) and bool(q.get("answer")) and t.get("owner") != "yo"
        if t.get("status") == "blocked-question" or fila["id"] in con_run or en_otras_manos:
            continue
        if contestada and t.get("status") == "running":
            continue
        out.append((fila, doc))
    return out


def tarjetas(store: Store, cfg: Config, scope: str | None, ahora: datetime) -> list[dict[str, Any]]:
    """Las cartas, una por tarea. Una que se está preparando espera a estar lista."""
    apartadas = {d["id"]: d["data"] for d in store.list(bandeja.MAZO)}
    titulos = {d["id"]: str(d["data"].get("title") or d["id"]) for d in store.list("tasks")}
    frena: dict[str, list[str]] = {}
    for d in store.list("tasks"):
        if d["data"].get("status") not in ("done", "cancelled"):
            for x in d["data"].get("blockedBy") or []:
                frena.setdefault(str(x), []).append(titulos[d["id"]])
    juntadas = juntar.ocultas(store)  # van dentro de la prueba conjunta
    filas = [
        (fila, doc)
        for fila, doc in _esperando(store, cfg, ahora)
        if (scope is None or fila["s"] == scope)
        and not bandeja._apartada(apartadas.get(_key(fila)), ahora)
        and _key(fila) not in juntadas
    ]
    filas.sort(key=lambda x: not (x[0]["bloquea"] > 0 or _vence_pronto(x[1]["data"], ahora)))
    listas = []
    for fila, doc in filas:
        haciendo, ayuda = _AYUDANTE[-1].de(fila["id"], doc["data"], frena.get(fila["id"], []))
        if haciendo:
            continue
        if ayuda and ayuda["quien"] == "claude":
            # No espera nada de la persona. Aquí también, y no solo al prepararla: una que vuelve a
            # su nombre con el mismo texto ya tiene la ayuda hecha.
            if pasar := _AYUDANTE[-1].pasar:
                pasar(fila["id"])
            continue
        listas.append((ayuda is None, fila, doc, ayuda))
    listas.sort(key=lambda x: x[0])
    return [
        {**_carta(store, cfg, f, d, a), "esperan": len(frena.get(f["id"], []))}
        for _, f, d, a in listas[:A_LA_VEZ]
    ]


def _key(fila: dict[str, Any]) -> str:
    return f"y:{fila['id']}@{fila['desde']}"[:200]


def _carta(
    store: Store, cfg: Config, fila: dict[str, Any], doc: Any, ayuda: dict[str, Any] | None
) -> dict[str, Any]:
    t = doc["data"]
    desc = str(t.get("desc") or "")
    primero = _plano(next((p for p in desc.split("\n\n") if _plano(p)), ""))
    entero = _entera(t)
    # Con ayuda, el texto original va entero en el detalle: se ve de dónde sale lo que se propone.
    corto = not ayuda and len(entero) <= len(primero[:RESUMEN_MAX])
    if ayuda and ayuda.get("correo"):
        ayuda = {**ayuda, "gmail": _cuenta(cfg) is not None}
    return {
        "key": _key(fila),
        "id": fila["id"],
        "scope": fila["s"],
        "title": ayuda["titulo"] if ayuda else fila["titulo"],
        "original": fila["titulo"],
        "texto": ayuda["porque"] if ayuda else _corto(primero, RESUMEN_MAX),
        "detalle": "" if corto else _corto(entero, DETALLE_MAX),
        "since": fila["desde"],
        "due": str(t["due"]) if t.get("due") else None,
        "bloquea": fila["bloquea"],
        "version": doc["version"],
        "claude": _se_ve_entera(t) and automaticas.puede_darse(store, cfg, t),
        "ayuda": ayuda,
    }


def _cuenta(cfg: Config) -> tuple[str, str] | None:
    """El Gmail de la persona, si lo conectó en Integraciones."""
    try:
        conf = integraciones.Integraciones(integraciones.ruta_de(cfg)).proveedor("gmail")
    except (OSError, ValueError):
        return None
    email, clave = conf.get("email"), conf.get("clave")
    return (str(email), str(clave)) if email and clave else None


def _suya(store: Store, cfg: Config, tid: str) -> dict[str, Any]:
    """La tarea, si es de la persona y nadie la está haciendo."""
    doc = store.get("tasks", tid)
    if doc is None:
        raise KeyError(tid)
    if not automaticas.puede_darse(store, cfg, doc["data"]):
        raise ValueError(i18n.t("Esta tarea ya no espera nada de ti."))
    return doc["data"]


def _retenida(t: dict[str, Any]) -> bool:
    """Si se quedó con la persona: la cogió («La hago yo»), Claude se la devolvió porque ella lo
    paró, o contestó la pregunta de un tope. Solo vuelve a Claude si ella se la da."""
    ultima = t.get("lastAction")
    # El resumen reconoce las que se quedó antes de que existiera `laHagoYo`
    devueltas = (i18n.t("La haces tú"), i18n.t("Te la devuelve"))
    if t.get("laHagoYo") or (isinstance(ultima, dict) and ultima.get("summary") in devueltas):
        return True
    dada = str(t.get("dadaAt") or "")
    return any(
        isinstance(q, dict) and bandeja.es_de_tope(q) and str(q.get("answeredAt") or "") > dada
        for q in t.get("qlog") or []
    )


def pasar_a_claude(store: Store, cfg: Config, tid: str, ahora: datetime) -> bool:
    """Le deja a Claude una tarea a nombre de la persona que puede hacer él, la apuntara quien la
    apuntara: ella no tiene por qué verla. No la que se quedó (`_retenida`) ni la pausada. La que
    Claude ya intentó también vuelve: no entra en bucle porque no se escribe `dadaAt` y sus
    intentos siguen contando (`automaticas.MAX_INTENTOS`)."""
    doc = store.get("tasks", tid)
    if doc is None:
        return False
    t = doc["data"]
    if (
        _retenida(t)
        or t.get("scope") not in automaticas.leer(store).proyectos
        or not automaticas.puede_darse(store, cfg, t)
        or store.get(pausas.COLECCION, tid) is not None
    ):
        return False
    at, owner = iso(ahora), cfg.owner_de(str(t["scope"]))
    accion = {"at": at, "by": owner, "summary": i18n.t("La hace Claude: no hace falta la persona")}
    try:
        store.update(
            "tasks", tid, {"owner": owner, "updatedAt": at, "lastAction": accion}, doc["version"]
        )
    except VersionConflict:  # alguien la ha tocado a la vez: manda lo suyo
        return False
    return True


async def responder(
    store: Store, cfg: Config, runner: Any, tid: str, texto: str, if_version: int, ahora: datetime
) -> str | None:
    """Apunta su respuesta como la de una pregunta (queda en `qlog`) y Claude sigue."""
    texto = texto.strip()
    if not texto or len(texto) > TEXTO_RESPUESTA_MAX:
        raise ValueError(i18n.t("hace falta una opción o un texto"))
    t = _suya(store, cfg, tid)
    at = iso(ahora)
    pregunta = {
        "id": f"espera-{ahora:%Y%m%d%H%M%S}",
        "at": at,
        "to": "yo",
        "text": str(t.get("title") or tid),
    }
    cambios = {
        "status": "blocked-question",
        "question": pregunta,
        "owner": cfg.owner_de(str(t["scope"])),  # desde aquí la lleva Claude: no vuelve a salirle
        "updatedAt": at,
    }
    puesta = store.update("tasks", tid, cambios, if_version)
    try:
        return await bandeja.responder(
            store,
            runner,
            tid,
            if_version=puesta["version"],
            option=None,
            texto=texto,
            ahora=ahora,
            owner_de=cfg.owner_de,
            nota=f"{i18n.t(NOTA)} {i18n.t(bandeja.NOTA_TABLERO)}",
        )
    except Exception:
        doc = store.get("tasks", tid)
        if doc and doc["version"] == puesta["version"]:  # no llegó a contestarse: como estaba
            antes = {k: t.get(k, {DELETE: True}) for k in cambios}
            store.update("tasks", tid, antes, doc["version"])
        raise


async def enviar_correo(
    store: Store, cfg: Config, tid: str, cuerpo: dict[str, Any], if_version: int, ahora: datetime
) -> dict[str, Any]:
    """Envía el correo que la persona ve y cierra la tarea. Primero se apunta en la tarea: un
    reintento de la web llega con la versión vieja y no lo envía dos veces."""
    t = _suya(store, cfg, tid)
    try:
        borrador = correo.validar_borrador({k: cuerpo.get(k) for k in ("para", "asunto", "texto")})
    except correo.ErrorCorreo as exc:
        raise ValueError(str(exc)) from None
    cuenta = _cuenta(cfg)
    if cuenta is None:
        raise ValueError(
            i18n.t("Gmail no está conectado: guarda el correo y la contraseña de aplicación")
        )
    enviado = {"at": iso(ahora), "para": borrador["para"], "asunto": borrador["asunto"]}
    puesta = store.update("tasks", tid, {"correoEnviado": enviado}, if_version)
    try:
        await asyncio.to_thread(correo.enviar, *cuenta, borrador)
    except correo.ErrorCorreo as exc:
        previo = t.get("correoEnviado", {DELETE: True})
        store.update("tasks", tid, {"correoEnviado": previo}, puesta["version"])
        # Un 400: con un 502 la web creería que el PC no contesta y lo dejaría en su cola.
        raise ValueError(i18n.t("El correo no ha salido: {0}").format(exc)) from None
    actual = store.get("tasks", tid)
    assert actual is not None
    return dict(
        editar(
            store,
            tid,
            if_version=actual["version"],
            cambios={"status": "done"},
            ahora=ahora,
        )
    )


def rutas(n: Nucleo) -> list[BaseRoute]:
    assert n.protegido and n.leer_json and n.version and n.ahora
    store, cfg, protegido, leer_json = n.store, n.cfg, n.protegido, n.leer_json
    version, ahora = n.version, n.ahora

    @protegido(True)
    async def contestar(request: Request) -> Response:
        b = await leer_json(request)
        texto = str(b.get("texto") or "")
        tid = request.path_params["id"]
        await responder(store, cfg, n.runner, tid, texto, version(b), ahora())
        return JSONResponse({"ok": True})

    @protegido(True)
    async def mandar(request: Request) -> Response:
        b = await leer_json(request)
        tid = request.path_params["id"]
        doc = await enviar_correo(store, cfg, tid, b, version(b), ahora())
        return JSONResponse({"ok": True, "version": doc["version"]})

    return [
        Route("/api/esperan/{id}/responder", contestar, methods=["POST"]),
        Route("/api/esperan/{id}/correo", mandar, methods=["POST"]),
    ]


_AYUDANTE: list[Ayudante] = [Ayudante()]  # el del servidor; sin arrancar no prepara nada
_CFG: list[Config] = []  # la de la instalación, para la voz


def _voz_fuente(store: Store, ahora: datetime) -> dict[str, Any]:
    return {CLAVE: tarjetas(store, _CFG[-1], None, ahora)}


def _voz_carta(it: dict[str, Any], ahora: datetime) -> tuple[mazo_voz.Carta, int]:
    nivel = mazo_voz.nivel_cubo(ahora)
    t = mazo_voz.tarjeta_simple(
        key=it["key"],
        titulo=it["title"],
        tipo="esperan",
        clave="esperan",
        proyecto=it["scope"] or None,
        prioridad=mazo_voz.prioridad_de(nivel),
    )
    return mazo_voz.Carta(t, "esperan", it, resoluble=False), nivel


def enganchar(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Suma estas cartas a la extensión que da `fabrica`, sin pisar lo que ya traiga."""

    def con(cfg: Config) -> Extension:
        e = fabrica(cfg)
        items_e = e.bandeja
        ayudante = Ayudante()
        _CFG[:] = [cfg]
        _AYUDANTE[:] = [ayudante]
        mazo_voz.registrar_fuente(_voz_fuente)
        mazo_voz.registrar_cartas(CLAVE, _voz_carta)
        mazo_voz.registrar_fuera("esperan", i18n.t(FRASE_VOZ))

        def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
            previos = items_e(store, scope, ahora) if items_e else {}
            return {**previos, CLAVE: tarjetas(store, cfg, scope, ahora)}

        def todas(n: Nucleo) -> Sequence[BaseRoute]:
            return [*(e.rutas(n) if e.rutas else ()), *rutas(n)]

        async def al_arrancar(n: Nucleo) -> None:
            if e.al_arrancar and (r := e.al_arrancar(n)) is not None:
                await r
            ahora = n.ahora or (lambda: datetime.now(UTC))
            ayudante.pasar = lambda tid: pasar_a_claude(n.store, cfg, tid, ahora())
            await ayudante.al_arrancar(n)

        async def al_parar(n: Nucleo) -> None:
            await ayudante.al_parar(n)
            if e.al_parar and (r := e.al_parar(n)) is not None:
                await r

        return replace(
            e,
            bandeja=items,
            rutas=todas,
            al_arrancar=al_arrancar,
            al_parar=al_parar,
            privadas=(*e.privadas, AYUDAS),
        )

    return con
