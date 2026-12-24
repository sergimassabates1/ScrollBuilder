"""Una pregunta, una sola vez: el gancho `antes_de_preguntar` del paquete. Todo local, sin modelos.

Antes de enviar una pregunta (con `preguntar`, o al escribir una tarea en `blocked-question`) se
compara con las que ya esperan a la persona en el mismo proyecto: las de tareas, las de
conversaciones y las enviadas en un run que aún no ha acabado. En la misma tarea o conversación
basta con que se parezca; entre distintas tiene que ser casi igual. También frena repetir lo que la
persona ya contestó en la tarea hace poco. Con `novedad` pasa siempre.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from bandeja import bandeja, i18n, piezas
from bandeja.store import Store, VersionConflict
from bandeja.tareas import pregunta_abierta

if TYPE_CHECKING:
    from bandeja.config import Config
    from bandeja.extensiones import Extension, Nucleo

log = logging.getLogger("bandeja.repetidas")

VIVAS = "tarjetas_vivas"  # una marca por conversación: solo huellas de palabras, sin el texto
MARCAS_MAX = 5
RESPUESTA_DIAS = 7
PARECIDO = 0.5  # misma tarea o conversación: palabras de la más corta que ya estaban
CASI_IGUAL = 0.8  # entre distintas: palabras comunes sobre todas las de las dos
MIN_PALABRAS = 3
_CIFRA = re.compile(r"\d+(?:[.,]\d+)*")
_RELLENO = """
como cual cuales cuando donde quieres quiere hacemos hacer ahora antes despues tiene puede debe
para pero esta este estas estos sobre entre desde hasta porque pregunta tarea opcion recomendada
what which when where should would could want this that with from have does will about task
question option recommended
"""
RELLENO = frozenset(_RELLENO.split())

AVISO = (
    "No se ha enviado: esa pregunta ya espera a la persona en {0}: «{1}». No la repitas: sigue con "
    "lo que no dependa de la respuesta. Si hay un dato nuevo que cambia la decisión, vuelve a "
    "intentarlo con `novedad` (una frase: qué es nuevo)."
)
AVISO_CONTESTADA = (
    "No se ha enviado: la persona ya contestó esa pregunta en {0}: «{1}». Aplica esa respuesta. Si "
    "hay un dato nuevo que cambia la decisión, vuelve a intentarlo con `novedad` (una frase)."
)


@dataclass(frozen=True)
class Huella:
    todas: frozenset[str]  # las palabras del enunciado y de las opciones
    contenido: frozenset[str]  # las que distinguen una decisión de otra
    cifras: frozenset[str] = frozenset()  # con otras cifras es otra pregunta
    orden: tuple[str, ...] = ()  # las del enunciado: «de 9 a 12» no es «de 12 a 9»


def _h(palabra: str) -> str:
    return hashlib.sha1(palabra.encode()).hexdigest()[:12]


def _plano(texto: str) -> str:
    plano = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in plano if not unicodedata.combining(c))


def huella(pregunta: dict[str, Any]) -> Huella:
    """De una pregunta de tarjeta (`question`, opciones con `label`) o de tarea (`text`, opciones
    de texto). La marca de «recomendada» y la letra de la opción no cuentan."""
    opciones = [
        str(o.get("label", "")) if isinstance(o, dict) else str(o)
        for o in pregunta.get("options") or []
    ]
    limpias = [
        re.sub(r"^\s*[A-Da-d]\)\s*|\((recomendad[ao]|recommended)\)", "", o, flags=re.I)
        for o in opciones
    ]
    enunciado = str(pregunta.get("question") or pregunta.get("text") or "")
    plano = _plano(" ".join([enunciado, *limpias]))
    palabras = re.findall(r"\w+", plano)
    return Huella(
        frozenset(map(_h, palabras)),
        frozenset(_h(p) for p in palabras if len(p) >= 4 and p not in RELLENO),
        frozenset(map(_h, _CIFRA.findall(plano))),
        tuple(dict.fromkeys(map(_h, _CIFRA.findall(_plano(enunciado))))),
    )


def iguales(a: Huella, b: Huella, *, cerca: bool) -> bool:
    """`cerca`: de la misma tarea o conversación."""
    # «¿a 9 €?» y «¿a 12 €?», «PR 12» y «PR 15», «0.5» y «0.6»; repetir una cifra o cambiar el orden
    # de las opciones no la hace otra.
    if a.cifras != b.cifras or (a.orden and b.orden and a.orden != b.orden):
        return False
    if a.todas and a.todas == b.todas:
        return True
    x, y = a.contenido, b.contenido
    if min(len(x), len(y)) < MIN_PALABRAS:
        return False
    if cerca:
        return len(x & y) / min(len(x), len(y)) >= PARECIDO
    return len(x & y) / len(x | y) >= CASI_IGUAL


@dataclass(frozen=True)
class Abierta:
    huella: Huella
    scope: str
    tarea: str
    sesion: str
    donde: str
    texto: str


def _fecha(valor: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _abiertas(store: Store, salvo_tarea: str) -> Iterator[Abierta]:
    for d in store.list("tasks"):
        q = pregunta_abierta(d["data"])
        if q is not None and d["id"] != salvo_tarea:
            donde = i18n.t("la tarea {0}").format(d["id"])
            scope = str(d["data"].get("scope") or "")
            yield Abierta(huella(q), scope, d["id"], "", donde, str(q.get("text") or ""))
    for p in bandeja.preguntas_chat(store, None):
        donde = i18n.t("la conversación «{0}»").format(p["title"])
        for q in p["questions"]:
            texto = str(q.get("question") or "")
            yield Abierta(huella(q), p["scope"], p["task"] or "", p["session"], donde, texto)
    yield from _en_vuelo(store)


def _en_vuelo(store: Store) -> Iterator[Abierta]:
    """Las tarjetas enviadas en un run que sigue en marcha: hasta que acaba, la conversación no
    las señala como pendientes."""
    for marca in store.list(VIVAS):
        sid = marca["id"]
        sesion = store.get("sessions", sid)
        if sesion is None or sesion["data"].get("hiddenAt"):
            continue
        runs = [d["data"] for d in store.query("runs", [("session", "==", sid)], sin=("steps",))]
        ultimo = max(runs, key=lambda r: str(r.get("createdAt") or ""), default=None)
        if ultimo is None or ultimo.get("status") not in ("queued", "running"):
            continue
        empezo = _fecha(ultimo.get("createdAt"))
        s = sesion["data"]
        donde = i18n.t("la conversación «{0}»").format(s.get("title") or sid)
        for m in marca["data"].get("preguntas") or []:
            enviada = _fecha(m.get("at"))
            if enviada is None or (empezo and empezo > enviada):
                continue  # es de un run anterior
            h = Huella(
                frozenset(m.get("todas") or []),
                frozenset(m.get("contenido") or []),
                frozenset(m.get("cifras") or []),
                tuple(m.get("orden") or []),
            )
            scope, tarea = str(s.get("scope") or ""), str(s.get("task") or "")
            yield Abierta(h, scope, tarea, sid, donde, "")


def _contestada(store: Store, tarea: str, h: Huella, ahora: datetime) -> str | None:
    doc = store.get("tasks", tarea) if tarea else None
    if doc is None:
        return None
    for q in [*(doc["data"].get("qlog") or []), doc["data"].get("question")]:
        if not isinstance(q, dict) or q.get("to") != "yo" or not q.get("answer"):
            continue
        cuando = _fecha(q.get("answeredAt"))
        if cuando and ahora - cuando > timedelta(days=RESPUESTA_DIAS):
            continue
        if iguales(h, huella(q), cerca=True):
            return i18n.t(AVISO_CONTESTADA).format(
                i18n.t("la tarea {0}").format(tarea), str(q["answer"])[:120]
            )
    return None


def _marcar(store: Store, sesion: str, huellas: list[Huella], ahora: datetime) -> None:
    at = ahora.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    nuevas = [
        {
            "at": at,
            "todas": sorted(h.todas),
            "contenido": sorted(h.contenido),
            "cifras": sorted(h.cifras),
            "orden": list(h.orden),
        }
        for h in huellas
    ]
    for _ in range(2):
        doc = store.get(VIVAS, sesion)
        previas = list((doc["data"].get("preguntas") if doc else None) or [])
        try:
            data = {"preguntas": [*previas, *nuevas][-MARCAS_MAX:]}
            store.set(VIVAS, sesion, data, doc["version"] if doc else None)
            return
        except VersionConflict:
            continue


def antes_de_preguntar(
    nucleo: Nucleo, sesion: str, preguntas: list[dict[str, Any]], novedad: str | None
) -> str | None:
    """El aviso si alguna pregunta ya espera (o está contestada); None si puede enviarse. Una
    pregunta con `tarea` es una escritura en el tablero: esa tarea no se compara consigo misma."""
    store, ahora = nucleo.store, datetime.now(UTC)
    escrita = str(preguntas[0].get("tarea") or "") if preguntas else ""
    doc = store.get("sessions", sesion) if sesion else None
    s = doc["data"] if doc else {}
    tarea = escrita or str(s.get("task") or "")
    scope = str((preguntas[0].get("scope") if escrita else s.get("scope")) or "")
    huellas = [huella(q) for q in preguntas]
    if not (novedad and novedad.strip()):
        abiertas = list(_abiertas(store, escrita))
        for h in huellas:
            for a in abiertas:
                cerca = bool((tarea and a.tarea == tarea) or (sesion and a.sesion == sesion))
                if (cerca or a.scope == scope) and iguales(h, a.huella, cerca=cerca):
                    texto = a.texto or str(preguntas[huellas.index(h)].get("question") or "")
                    return i18n.t(AVISO).format(a.donde, texto[:120])
            if not escrita and (aviso := _contestada(store, tarea, h, ahora)):
                return aviso
    # Con imagen o adjunto el envío aún puede fallar: sin marca, para no frenar su reintento.
    con_fichero = any(
        q.get("visual") or any(isinstance(o, dict) and o.get("image") for o in q.get("options", []))
        for q in preguntas
    )
    if not escrita and doc and not con_fichero:
        _marcar(store, sesion, huellas, ahora)
    return None


def comprobar_escritura(store: Store, writes: list[Any]) -> None:
    """Lo que `bandeja tablero` comprueba antes de abrir una pregunta en una tarea: `ValueError`
    con el aviso si ya espera. Un fallo del filtro no impide escribir."""
    if not piezas.activas(store):
        return
    for w in writes:
        if not isinstance(w, dict) or w.get("collection") != "tasks":
            continue
        datos = w.get("data")
        if w.get("op") == "delete" or not isinstance(datos, dict):
            continue
        tid = str(w.get("doc_id"))
        previo = store.get("tasks", tid)
        antes = previo["data"] if previo else {}
        despues = datos if w.get("op") == "set" else {**antes, **datos}
        q = pregunta_abierta(despues)
        if q is None or (pregunta_abierta(antes) or {}).get("text") == q.get("text"):
            continue
        try:
            aviso = _por_los_ganchos(store, tid, despues, q)
        except Exception:
            log.exception("repetidas: no se pudo comprobar %s", tid)
            continue
        if aviso:
            raise ValueError(aviso)


def _por_los_ganchos(
    store: Store, tid: str, tarea: dict[str, Any], q: dict[str, Any]
) -> str | None:
    from bandeja.config import cargar_config
    from bandeja.extensiones import Nucleo, registro_de

    cfg = cargar_config()
    registro = registro_de(cfg, tolerante=True)
    pregunta = {
        "question": q.get("text"),
        "options": q.get("options") or [],
        "tarea": tid,
        "scope": tarea.get("scope"),
    }
    nucleo = Nucleo(store=store, cfg=cfg, registro=registro)
    sesion = os.environ.get("BANDEJA_SESSION") or ""
    novedad = q.get("novedad")
    return registro.antes_de_preguntar(
        nucleo, sesion, [pregunta], novedad if isinstance(novedad, str) else None
    )


def enganchar(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Pone el gancho en la extensión que da `fabrica` (si ya trae uno, va primero el suyo)."""

    def con(cfg: Config) -> Extension:
        e = fabrica(cfg)
        previo = e.antes_de_preguntar

        def gancho(
            n: Nucleo, sesion: str, preguntas: list[dict[str, Any]], novedad: str | None
        ) -> str | None:
            aviso = previo(n, sesion, preguntas, novedad) if previo else None
            return aviso or antes_de_preguntar(n, sesion, preguntas, novedad)

        return replace(e, antes_de_preguntar=gancho, privadas=(*e.privadas, VIVAS))

    return con
