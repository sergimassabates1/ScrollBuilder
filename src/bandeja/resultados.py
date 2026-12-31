"""La carta «Resultado» del Feed: lo que la persona pidió y Claude ya entregó, para aceptarlo o
mandarlo rehacer con un pulgar.

Sale la entrega (`deliverable`) de una tarea que pidió la persona: la que creó Claude en una
conversación suya (`pedida`), la de un encargo por voz o la que ella le volvió a dar (`dadaAt`). No
salen las que Claude se crea solo ni nada entregado antes de tener esta carta. Con las tareas
automáticas encendidas en el proyecto, sale cuando ya está revisada (`done`); sin ellas, al
entregarla. Una entrega cuyas imágenes ya valoró una a una no sale: sería contestar lo mismo dos
veces. Y las de una que sí sale no salen además sueltas (`imagenes_en_resultado`).

- `POST /api/resultados/{id}/cerrar` `{accion, entrega, comentario?}`: `comentar` (solo guarda
  el texto en `comentarioEntrega`: la tarea no cambia y la carta sigue esperando; vacío lo borra.
  La respuesta que no traiga `comentario` lleva ese), `aceptar` (👍; la que
  seguía sin revisar queda `done`; con su cambio sin publicar, se acepta igual y se cierra sola
  al publicarse), `rehacer` (👎, la tarea vuelve a `frontier` con el
  comentario) o `abandonar` (la que seguía abierta se cancela). 409 si la entrega ya no es la
  que espera respuesta. El pulgar se guarda como cualquier otra valoración.

Qué es un encargo suyo (`encargo`): lo que Claude crea en una conversación de la persona y su
`source` no nombra a Claude. `from` y `epic` solo descartan cuando no hay `source`: una tarea que
la persona pidió puede salir de otra. Y un encargo no se entrega sin algo que ella pueda abrir
(`motivo_sin_prueba`): una captura, un vídeo, un dibujo, una demo o un enlace en vivo.

Se engancha a la extensión del Mazo con `@resultados.enganchar`. Todo local, sin modelos.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from starlette.responses import JSONResponse
from starlette.routing import Route

from bandeja import automaticas, cancelar, git_tareas, i18n, piezas, valoraciones
from bandeja.linea import anadir, entrada
from bandeja.store import Doc, Store, VersionConflict
from bandeja.tareas import es_recordatorio
from bandeja.visuales import Visuales

if TYPE_CHECKING:
    from starlette.requests import Request

    from bandeja.config import Config
    from bandeja.extensiones import Extension, Nucleo

CONFIG, DOC = "config", "feed_resultados"  # desde cuándo salen
ACCIONES = ("comentar", "aceptar", "rehacer", "abandonar")
LOG_ENTREGAS = 5
# Sin esto, lo que se pide en un chat y no se acaba allí no queda en ningún sitio (SB-685)
REGLA = (
    "Antes de acabar tu turno, mira si algo de lo que te ha pedido la persona queda sin hacer: "
    "sigue de fondo, es para después, lo dejas a medias o espera algo suyo. Si queda y no tiene ya "
    "una tarea ni una pregunta en su Feed, apúntalo (skill bandeja:trabajar-tarea) con `source: "
    '"usuario"` y `pedido` con sus palabras: `running` con su `lane` si lo estás haciendo, '
    "`frontier` si queda por hacer. Una `frontier` de Claude se puede lanzar sola: si te ha dicho "
    "que aún no, ponle `start` (AAAA-MM-DD, el primer día en que puede empezar) o `later: true` si "
    "no hay fecha; si espera algo suyo, no la dejes `frontier`: `blocked-question` con su "
    "`question`. Sin apuntarlo no vuelve a su Feed. Lo que lances de fondo, apúntalo al lanzarlo. "
    "Lo que terminas o contestas en este turno no necesita tarea."
)
CONTESTADA = "contestadaAt"  # en `deliverableLog`: la que la persona mandó rehacer
_DEVUELTA = ("frontier", "pending")  # el estado en que la persona deja lo que devuelve
_A_MEDIAS = ("parcial", "falla")  # `deliverable.verdict`
MEDIOS_MAX = 3  # las imágenes que enseña la carta
_QUIEN = "usuario"  # el `source` de un encargo por voz empieza así


# El «quién» de un `source` («ia:cto» → «ia») que no es la persona.
NO_SON_LA_PERSONA = frozenset(
    {"ia", "agente", "agent", "claude", "revision", "auditoria", "hallazgo", "triaje"}
)
_PLANES = ("epic", "plan-epic", "recordatorio")
_URL = re.compile(r"https?://[^\s<>\"'«»]+")
# Ahí está el código, no el resultado.
_NO_SON_EL_PRODUCTO = ("github.com", "gitlab.com", "bitbucket.org")


def encargo(t: dict[str, Any]) -> bool:
    """¿Es un encargo de la persona? `t`: una tarea creada en una conversación suya."""
    if t.get("owner") == "yo" or t.get("kind") in _PLANES:
        return False
    quien = str(t.get("source") or "").split(":", 1)[0].strip().lower()
    if quien:
        return quien not in NO_SON_LA_PERSONA
    # sin `source`, lo que Claude parte de otra tarea no se pidió así
    return not (t.get("from") or t.get("epic"))


def en_vivo(url: str) -> bool:
    """¿Lo puede abrir la persona desde su móvil y ver el resultado?"""
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:  # una dirección a medias («http://[::»)
        return False
    if any(host == h or host.endswith(f".{h}") for h in _NO_SON_EL_PRODUCTO):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # un nombre con su dominio: ni `localhost` ni abreviaturas como `127.1`
        dominio = host.rsplit(".", 1)[-1]
        return "." in host and not dominio.isdigit() and dominio not in ("local", "localhost")
    return not (ip.is_loopback or ip.is_unspecified)


def enlace_de(entrega: dict[str, Any]) -> str | None:
    """El primer enlace en vivo de la evidencia: una línea que es solo la dirección. Una URL
    citada dentro de la salida de una orden no es «pruébalo aquí»."""
    check = entrega.get("check")
    evidencia = check.get("evidence") if isinstance(check, dict) else None
    for texto in evidencia if isinstance(evidencia, list) else [evidencia]:
        for linea in texto.splitlines() if isinstance(texto, str) else []:
            if _URL.fullmatch(url := linea.strip()) and en_vivo(url):
                return url
    return None


def hay_prueba(entrega: Any, meta: Callable[[str], dict[str, Any] | None]) -> bool:
    """¿La entrega lleva algo que abrir? Un concepto generado no: es lo que podría haber."""
    if not isinstance(entrega, dict):
        return False
    ids = entrega.get("visuales")
    for vid in ids if isinstance(ids, list) else []:
        m = meta(str(vid))
        if not m or m.get("origen") == "generada":
            continue
        if m.get("clase") != "url" or en_vivo(str(m.get("url") or "")):
            return True
    return enlace_de(entrega) is not None


def _entregada(t: dict[str, Any]) -> bool:
    lane = t.get("lane")
    if t.get("status") == "done":
        return True
    return t.get("status") == "running" and isinstance(lane, dict) and bool(lane.get("entregada"))


def motivo_sin_prueba(
    tid: str,
    antes: dict[str, Any],
    despues: dict[str, Any],
    meta: Callable[[str], dict[str, Any] | None],
) -> str | None:
    """Por qué no vale dejar así un encargo de la persona, o `None`. Se pide al entregarlo; a
    lo que ya estaba entregado (quien revisa anota su comprobación) solo se le impide perder la
    prueba que tenía."""
    if despues.get("owner") == "yo" or despues.get("kind") in _PLANES or not _entregada(despues):
        return None
    if _entregada(antes) and not hay_prueba(antes.get("deliverable"), meta):
        return None
    if hay_prueba(despues.get("deliverable"), meta):
        return None
    return i18n.t(
        "tasks/{0}: es un encargo de la persona y se entrega con algo que ella pueda abrir. "
        "Saca una captura (o un vídeo) de lo ya desplegado y enséñala con "
        "`mcp__bandeja__mostrar` (`para`: «prueba», `origen`: «captura»); si no se ve porque es "
        "algo interno, dibuja un antes → después con sus cifras en un HTML o SVG (`origen`: "
        "«dibujo»). Pon el id que te devuelve en `deliverable.visuales`, en esta misma "
        "escritura. También vale un enlace en vivo, solo en su línea de "
        "`deliverable.check.evidence` (un PR o localhost no)."
    ).format(tid)


class EntregaCambiada(LookupError):
    """La entrega que se contesta ya no es la que espera respuesta."""


def _iso(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instante(valor: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else None


def marcar_desde(store: Store, ahora: datetime) -> None:
    """La primera vez que arranca con esta carta: lo entregado antes no sale."""
    if store.get(CONFIG, DOC) is None:
        store.set(CONFIG, DOC, {"desde": _iso(ahora)}, None)


def recuperar(store: Store, ahora: datetime) -> list[str]:
    """Una sola vez: marca como pedido lo que la persona ya había pedido, sigue sin salir y no
    llevaba la marca. Sin `source` no se sabe de quién salió, así que se deja."""
    marca = store.get(CONFIG, DOC)
    if marca is None or marca["data"].get("recuperado") or not piezas.activas(store):
        return []
    desde = _instante(marca["data"].get("desde"))
    marcadas = []
    for doc in store.list("tasks"):
        t = doc["data"]
        d = t.get("deliverable")
        at = _instante(d.get("at")) if isinstance(d, dict) else None
        ya_entregada = t.get("status") == "done" and not (at and desde and at >= desde)
        if pedida(t) or ya_entregada or t.get("status") == "cancelled":
            continue
        if not t.get("source") or not encargo(t):
            continue
        try:
            store.update("tasks", doc["id"], {"pedida": _iso(ahora)}, doc["version"])
        except VersionConflict:
            continue
        marcadas.append(doc["id"])
    store.update(CONFIG, DOC, {"recuperado": _iso(ahora)}, marca["version"])
    return marcadas


def pedida(t: dict[str, Any]) -> bool:
    return bool(t.get("pedida") or t.get("dadaAt")) or str(t.get("source") or "").startswith(_QUIEN)


def _entrega(t: dict[str, Any], revisada: bool) -> dict[str, Any] | None:
    """La entrega que se puede enseñar, o `None`. `revisada`: hace falta que ya esté en `done`."""
    d, lane = t.get("deliverable"), t.get("lane")
    if not isinstance(d, dict) or _instante(d.get("at")) is None:
        return None
    entregada = isinstance(lane, dict) and lane.get("entregada")
    if t.get("status") == "done" or (entregada and not revisada):
        return d
    return None


def pendiente(t: dict[str, Any], desde: datetime, revisada: bool) -> dict[str, Any] | None:
    """La entrega de `t` que espera a la persona, o `None`."""
    plan = t.get("kind") in ("epic", "plan-epic")
    if not pedida(t) or es_recordatorio(t) or plan or t.get("owner") == "yo":
        return None
    d = _entrega(t, revisada)
    if d is None or t.get("status") == "cancelled":
        return None
    at = _instante(d["at"])
    veredicto = t.get("veredicto")
    if at is None or at < desde:
        return None
    # aceptar y abandonar son definitivos; rehacer, hasta que haya otra entrega, y también lo
    # aceptado que no llegó a cerrarse (esperaba publicarse y la revisión lo devolvió)
    if isinstance(veredicto, dict):
        accion = veredicto.get("accion")
        reabrible = accion == "rehacer" or (accion == "aceptar" and t.get("status") != "done")
        if not reabrible or veredicto.get("entrega") == d["at"]:
            return None
    return d


def _comentario_de(t: dict[str, Any], entrega: str) -> str:
    """Lo que la persona comentó de esa entrega sin contestarla todavía."""
    c = t.get("comentarioEntrega")
    return str(c.get("texto") or "") if isinstance(c, dict) and c.get("entrega") == entrega else ""


def _textos(valor: Any, maximo: int = 3) -> list[str]:
    valores = valor if isinstance(valor, list) else [valor]
    return [str(x)[:200] for x in valores if isinstance(x, str) and x.strip()][:maximo]


def _medios(
    d: dict[str, Any], ficha_de: Callable[[str], dict[str, Any] | None]
) -> list[dict[str, Any]]:
    """Las imágenes de una entrega que enseña su carta, en orden."""
    ids = d.get("visuales")
    medios = [
        {**f, "id": str(v)}
        for v in (ids if isinstance(ids, list) else [])
        if (f := ficha_de(str(v)))
    ]
    # La entrega guarda el concepto y la captura; con la captura, el concepto ya no se enseña.
    if any(m.get("origen") == "captura" for m in medios):
        medios = [m for m in medios if m.get("origen") != "generada"]
    return medios


def _devuelta(t: dict[str, Any]) -> datetime | None:
    """Cuándo la persona devolvió la tarea por última vez (la mandó rehacer, la reabrió o se la
    volvió a dar a Claude): lo que valoró antes ya no contesta a la entrega siguiente."""
    linea = t.get("timeline")
    fechas = [t.get("dadaAt")]
    fechas += [
        e.get("at")
        for e in (linea if isinstance(linea, list) else [])
        if isinstance(e, dict) and e.get("by") == "yo" and e.get("status") in _DEVUELTA
    ]
    veredicto = t.get("veredicto")
    if isinstance(veredicto, dict) and veredicto.get("accion") == "rehacer":
        fechas.append(veredicto.get("at"))
    return max((f for x in fechas if (f := _instante(x))), default=None)


def _ya_contestada(
    t: dict[str, Any],
    d: dict[str, Any],
    ficha_de: Callable[[str], dict[str, Any] | None],
    veredictos: dict[str, dict[str, Any]],
) -> bool:
    """¿La persona ya valoró, una a una, todas las imágenes de esta entrega? Volver a enseñárselas
    es preguntarle lo mismo. Ante la duda, no: peor es que no vea algo. Así que sale si aún no está
    revisada (aceptarla la cierra), si pidió cambiar una, si falta la ficha de alguna, si solo hay
    bocetos (no son lo construido), si devolvió la tarea después de valorarlas o si las valoró a
    mitad del trabajo y la entrega trae algo más (`_trae_algo_mas`)."""
    ids = d.get("visuales")
    if t.get("status") != "done" or not isinstance(ids, list):
        return False
    medios = _medios(d, ficha_de)
    if not all(ficha_de(str(v)) for v in ids) or all(
        m.get("origen") in ("generada", "dibujo") for m in medios
    ):
        return False
    valoradas = []
    for m in medios:
        v = veredictos.get(m["id"]) or {}
        at = _instante(v.get("at"))
        if v.get("tipo") != "esta" or at is None:
            return False
        valoradas.append(at)
    primera, devuelta = min(valoradas), _devuelta(t)
    if devuelta and primera <= devuelta:
        return False
    entregada = _instante(d.get("at"))
    return bool(entregada and primera >= entregada) or not _trae_algo_mas(t, d, primera)


def _trae_algo_mas(t: dict[str, Any], d: dict[str, Any], visto: datetime) -> bool:
    """¿Hay en la entrega algo que no estaba cuando valoró su imagen (`visto`)? Un enlace en vivo
    que probar, algo sin terminar u otra entrega por medio: aquel 👍 era de una versión anterior."""
    previas = t.get("deliverableLog")
    return (
        enlace_de(d) is not None
        or str(d.get("verdict") or "cumple").lower() in _A_MEDIAS
        or any(
            isinstance(x, dict) and (at := _instante(x.get("at"))) and at > visto
            for x in (previas if isinstance(previas, list) else [])
        )
    )


def imagenes_en_resultado(
    store: Store,
    ficha_de: Callable[[str], dict[str, Any] | None] | None,
    candidatas: set[str],
    scope: str | None,
    fuera: set[str],
) -> set[str]:
    """De `candidatas` (imágenes que saldrían sueltas), las que ya se ven o ya se contestaron en
    una carta «Resultado». `fuera`: los proyectos quitados, cuyas cartas no se ven. Solo se leen
    fichas de una entrega con más imágenes de las que caben: esto corre en cada sondeo."""
    marca = store.get(CONFIG, DOC) if candidatas else None
    desde = _instante(marca["data"].get("desde")) if marca else None
    if desde is None or not piezas.activas(store):
        return set()

    def ficha(vid: str) -> dict[str, Any] | None:
        try:
            return ficha_de(vid) if ficha_de else None
        except (OSError, ValueError, KeyError):  # una ficha ilegible no tumba el Feed
            return None

    revisados = set(automaticas.leer(store).proyectos)
    out: set[str] = set()
    for doc in store.list("tasks"):
        t = doc["data"]
        previas = t.get("deliverableLog")
        entregas = [t.get("deliverable"), *(previas if isinstance(previas, list) else [])]
        suyas = [
            d
            for d in entregas
            if isinstance(d, dict)
            and isinstance(d.get("visuales"), list)
            and not candidatas.isdisjoint(map(str, d["visuales"]))
        ]
        if not suyas or t.get("scope") in fuera:
            continue
        veredicto = t.get("veredicto")
        hasta = _instante(veredicto.get("entrega")) if isinstance(veredicto, dict) else None
        # La última contestada y las que mandó rehacer; no las que devolvió otro sin que las viera
        vistas = [
            d for d in suyas if d.get(CONTESTADA) or (hasta and _instante(d.get("at")) == hasta)
        ]
        # La que espera respuesta solo tapa la imagen donde se ve su carta
        if scope is None or t.get("scope") == scope:
            pide = pendiente(t, desde, t.get("scope") in revisados)
            vistas += [d for d in suyas if d is pide]
        for d in vistas:
            ids = [str(v) for v in d["visuales"]]
            if len(ids) > MEDIOS_MAX:
                medios = _medios(d, ficha)
                sin_sitio = {m["id"] for m in medios[MEDIOS_MAX:]} if medios else ids[MEDIOS_MAX:]
                ids = [v for v in ids if v not in sin_sitio]
            out.update(ids)
    return out & candidatas


def tarjetas(
    store: Store,
    scope: str | None,
    ahora: datetime,
    ficha_de: Callable[[str], dict[str, Any] | None],
    retoma: Callable[[], Callable[[str], bool]],
) -> list[dict[str, Any]]:
    """Las cartas «Resultado» que esperan respuesta, la más antigua primero."""
    marca = store.get(CONFIG, DOC)
    desde = _instante(marca["data"].get("desde")) if marca else None
    if desde is None:
        return []
    revisados = set(automaticas.leer(store).proyectos)
    pospuestas = {
        d["id"]: _instante(d["data"].get("hasta"))
        for d in store.list("mazo")
        if d["data"].get("estado") == "pospuesta"
    }
    veredictos = {d["id"]: d["data"] for d in store.list("veredictos")}
    out: list[dict[str, Any]] = []
    cogera: Callable[[str], bool] | None = None  # solo se calcula si hay alguna carta
    for doc in store.list("tasks"):
        t = doc["data"]
        if scope and t.get("scope") != scope:
            continue
        d = pendiente(t, desde, t.get("scope") in revisados)
        if d is None:
            continue
        clave = f"e:{doc['id']}@{d['at']}"[:200]
        hasta = pospuestas.get(clave)
        if hasta is not None and hasta > ahora:
            continue
        medios = _medios(d, ficha_de)
        if _ya_contestada(t, d, ficha_de, veredictos):
            continue
        hecho = _textos(d.get("done"))
        previas = t.get("deliverableLog")
        impacto = t.get("impacto")
        metricas = impacto.get("metricas") if isinstance(impacto, dict) else None
        cogera = cogera or retoma()
        out.append(
            {
                "key": clave,
                "id": doc["id"],
                "scope": str(t.get("scope") or ""),
                "title": str(t.get("title") or doc["id"]),
                "pedido": str(t.get("pedido") or "")[:600],
                "resumen": hecho[0] if hecho else "",
                "hecho": hecho[1:],
                "enlace": enlace_de(d)
                or next((m["url"] for m in medios if en_vivo(m.get("url") or "")), None),
                "visuales": medios[:MEDIOS_MAX],
                "cifras": [m for m in (metricas or []) if isinstance(m, dict)][:3],
                "ronda": (len(previas) if isinstance(previas, list) else 0) + 1,
                # si se manda rehacer, ¿Claude la coge sola? El aviso no promete lo que no pasa
                "retoma": cogera(doc["id"]),
                "entrega": d["at"],
                "comentario": _comentario_de(t, d["at"]),
                "since": d["at"],
                "version": doc["version"],
            }
        )
    return sorted(out, key=lambda c: (c["since"], c["id"]))


def por_contestar(store: Store, tid: str, entrega: Any) -> Doc:
    """La tarea cuya entrega `entrega` sigue esperando respuesta; si no, `EntregaCambiada`."""
    doc = store.get("tasks", tid)
    if doc is None:
        raise KeyError(tid)
    marca = store.get(CONFIG, DOC)
    desde = _instante(marca["data"].get("desde")) if marca else None
    revisada = doc["data"].get("scope") in set(automaticas.leer(store).proyectos)
    d = pendiente(doc["data"], desde, revisada) if desde else None
    if d is None:
        raise EntregaCambiada(i18n.t("Esta entrega ya no espera respuesta"))
    if d["at"] != entrega:
        raise EntregaCambiada(i18n.t("Hay una entrega más nueva"))
    return doc


def cerrar(
    store: Store,
    tid: str,
    cuerpo: dict[str, Any],
    *,
    ahora: datetime,
    retoma: Callable[[str], bool] = lambda _tid: False,
    cancelada: bool = False,
    publicando: bool = False,
) -> dict[str, Any]:
    """Guarda la respuesta a una entrega. Aceptar cierra la que seguía sin revisar: la revisión es
    la de la persona. `cancelada`: el abandono ya la canceló y falta apuntar el veredicto.
    `publicando`: su cambio aún no está publicado; lo aceptado queda apuntado y la cierra
    `git_tareas.cerrar_aceptadas` cuando lo esté."""
    accion = cuerpo.get("accion")
    if accion not in ACCIONES:
        raise ValueError(f"accion: {', '.join(ACCIONES)}")
    comentario = " ".join(str(cuerpo.get("comentario") or "").split())
    entrega = cuerpo.get("entrega")
    cogera = accion == "rehacer" and retoma(tid)
    for _ in range(3):
        if cancelada:
            doc = store.get("tasks", tid)
            if doc is None:
                raise KeyError(tid)
            d = doc["data"].get("deliverable") or {}
        else:
            doc = por_contestar(store, tid, entrega)
            d = doc["data"]["deliverable"]
        t = doc["data"]
        at = _iso(ahora)
        if accion == "comentar":
            borrar = {"__delete__": True}
            guardado = {"entrega": d["at"], "texto": comentario, "at": at}
            quedan = i18n.t("Comentario: «{0}»").format(comentario) if comentario else ""
            apunte: dict[str, Any] = {
                "comentarioEntrega": guardado if comentario else borrar,
                "lastAction": {
                    "at": at,
                    "by": "yo",
                    "summary": (quedan or i18n.t("Comentario borrado"))[:400],
                },
                "updatedAt": at,
            }
            try:
                return {"version": store.update("tasks", tid, apunte, doc["version"])["version"]}
            except VersionConflict:
                continue
        dicho = comentario if "comentario" in cuerpo else _comentario_de(t, d["at"])
        cambios: dict[str, Any] = {
            "veredicto": {"accion": accion, "entrega": d["at"], "at": at},
            "comentarioEntrega": {"__delete__": True},
            "updatedAt": at,
        }
        resumen = {
            "aceptar": i18n.t("Entrega aceptada"),
            "abandonar": i18n.t("Encargo abandonado"),
            "rehacer": i18n.t("A rehacer"),
        }[accion]
        if dicho:
            cambios["veredicto"]["comentario"] = dicho  # entero: `ciclo.prompt_de` lo lee
            resumen = f"{resumen}: «{dicho}»"
        cambios["lastAction"] = {"at": at, "by": "yo", "summary": resumen[:400]}
        if accion == "aceptar" and publicando and t.get("status") != "done":
            cambios["lastAction"]["summary"] = i18n.t("Entrega aceptada: se cierra al publicarse")
        elif accion == "aceptar" and t.get("status") != "done":
            cambios |= {
                "status": "done",
                "doneOn": ahora.astimezone().date().isoformat(),
                "lane": {"__delete__": True},
                "timeline": anadir(t.get("timeline"), entrada(at, "done", "yo")),
            }
        if accion == "rehacer":
            previas = [x for x in t.get("deliverableLog") or [] if isinstance(x, dict)]
            cambios |= {
                "status": "frontier",
                "deliverable": {"__delete__": True},
                "deliverableLog": [*previas, {**d, CONTESTADA: at}][-LOG_ENTREGAS:],
                "doneOn": {"__delete__": True},
                "doneAt": {"__delete__": True},
                "lane": {"__delete__": True},
                "dadaAt": at,  # se la vuelve a dar: los intentos empiezan de cero
                "timeline": anadir(t.get("timeline"), entrada(at, "frontier", "yo")),
            }
        try:
            nuevo: Doc = store.update("tasks", tid, cambios, doc["version"])
        except VersionConflict:
            continue
        if accion != "abandonar":
            valoraciones.apuntar(
                store,
                {
                    "que": {"tipo": "carta", "id": f"e:{tid}@{d['at']}"[:200]},
                    "voto": "like" if accion == "aceptar" else "dislike",
                    "comentario": dicho,
                    "titulo": str(t.get("title") or tid),
                    "clase": "resultado",
                    "proyecto": t.get("scope"),
                },
                ahora=ahora,
            )
        return {"version": nuevo["version"], "retoma": cogera}
    raise VersionConflict("tasks", tid, None)


def _quien_retoma(n: Nucleo, ahora: datetime) -> Callable[[str], bool]:
    from bandeja.extensiones import Registro  # aquí: `extensiones` importa medio núcleo

    return automaticas.quien_retoma(n.store, n.cfg, n.registro or Registro(), ahora)


async def _falta_publicar(n: Nucleo, tid: str, entrega: Any) -> bool:
    """Aceptar la que seguía sin revisar la dejaría `done`: con su cambio sin publicar todavía no
    puede, así que se acepta igual y se cierra después."""
    from bandeja.extensiones import Registro

    antes = por_contestar(n.store, tid, entrega)["data"]
    if antes.get("status") == "done" or (n.registro or Registro()).sigue_git():
        return False
    despues = {**antes, "status": "done"}
    motivo = await asyncio.to_thread(git_tareas.motivo_no_cerrar, n.cfg, tid, antes, despues)
    return motivo is not None


async def _abandonar(n: Nucleo, tid: str, entrega: Any, ahora: datetime) -> bool:
    """Cancela por el camino de siempre (se deshace reabriéndola) la que aún no estaba cerrada.
    True si la canceló."""
    from bandeja.extensiones import Registro

    doc = por_contestar(n.store, tid, entrega)
    if doc["data"].get("status") == "done":
        return False
    registro = n.registro or Registro()
    await cancelar.cancelar(
        n.store,
        n.runner,
        tid,
        ahora,
        if_version=doc["version"],
        motivo=i18n.t("Encargo abandonado"),
        nombre=registro.directo().yo,
        reglas=registro.al_cancelar(),
    )
    return True


def rutas(n: Nucleo) -> list[Route]:
    assert n.protegido and n.leer_json and n.ahora  # los pone el servidor
    leer, ahora = n.leer_json, n.ahora

    async def responder(request: Request) -> JSONResponse:
        cuerpo = await leer(request)
        tid, cuando = request.path_params["id"], ahora()
        try:
            publicando = cuerpo.get("accion") == "aceptar" and await _falta_publicar(
                n, tid, cuerpo.get("entrega")
            )
            cancelada = cuerpo.get("accion") == "abandonar" and await _abandonar(
                n, tid, cuerpo.get("entrega"), cuando
            )
            coge = _quien_retoma(n, cuando)
            return JSONResponse(
                cerrar(
                    n.store,
                    tid,
                    cuerpo,
                    ahora=cuando,
                    retoma=coge,
                    cancelada=cancelada,
                    publicando=publicando,
                )
            )
        except EntregaCambiada as exc:
            return JSONResponse({"error": "entrega", "detalle": str(exc)}, status_code=409)

    return [Route("/api/resultados/{id}/cerrar", n.protegido(True)(responder), methods=["POST"])]


def regla(store: Store, sesion: Mapping[str, Any]) -> str | None:
    """Solo en una conversación de la persona: la de una tarea ya la tiene, en una automática en
    la que no ha escrito no pide nada y sin proyecto no se puede escribir en el tablero."""
    suya = sesion.get("usuarioAt") or not sesion.get("auto")  # una automática en la que escribe
    de_la_persona = sesion.get("scope") and not sesion.get("task") and suya
    return i18n.t(REGLA) if de_la_persona and piezas.activas(store) else None


def enganchar(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Suma la carta «Resultado» a la extensión que da `fabrica`, sin pisar lo que ya traiga."""

    def con(cfg: Config) -> Extension:
        e = fabrica(cfg)
        rutas_e, items_e, arrancar_e = e.rutas, e.bandeja, e.al_arrancar
        visuales = Visuales(cfg.visuales, ())

        def ficha_de(vid: str) -> dict[str, Any] | None:
            try:
                meta = visuales.meta(vid)
            except (OSError, ValueError, KeyError):
                return None
            if not meta:
                return None
            claves = ("id", "clase", "titulo", "origen", "url", "vista", "nombre", "recorrido")
            return {k: meta[k] for k in claves if k in meta}

        nucleo: list[Nucleo] = []  # el del servidor, para saber si Claude la retomará

        def rutas_todas(n: Nucleo) -> list[Any]:
            nucleo.append(n)
            return [*(rutas_e(n) if rutas_e else ()), *rutas(n)]

        def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
            previos = items_e(store, scope, ahora) if items_e else {}

            def retoma() -> Callable[[str], bool]:
                return _quien_retoma(nucleo[-1], ahora) if nucleo else lambda _tid: False

            return {**previos, "resultados": tarjetas(store, scope, ahora, ficha_de, retoma)}

        def al_arrancar(n: Nucleo) -> Any:
            cuando = n.ahora() if n.ahora else datetime.now(UTC)
            marcar_desde(n.store, cuando)
            resto = arrancar_e(n) if arrancar_e else None  # deja marcadas las piezas del Feed
            recuperar(n.store, cuando)
            return resto

        otra = e.regla_siempre

        def reglas(store: Store, sesion: Mapping[str, Any]) -> str | None:
            suyas = (otra(store, sesion) if otra else None, regla(store, sesion))
            return "\n\n".join(x for x in suyas if x) or None

        return replace(
            e, rutas=rutas_todas, bandeja=items, al_arrancar=al_arrancar, regla_siempre=reglas
        )

    return con
