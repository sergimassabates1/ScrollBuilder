"""Bandeja del usuario: qué le toca decidir y qué pasa al responder.

Entra lo que solo el usuario puede resolver: preguntas `to: yo` sin responder, y aparte (plegadas)
sus acciones físicas o de cuenta. Responder escribe la respuesta con su rastro (qlog, timeline,
lastAction) y retoma la sesión de la tarea con `claude -p`. No se piden minutos al usuario: su
espera sale del `timeline`.
"""

from __future__ import annotations

import copy
import hashlib
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, NotRequired, Protocol, TypedDict

from bandeja import cancelar, i18n, pausas, piezas, proyectos, recordatorios
from bandeja.adjuntos import IMAGENES, Adjuntos
from bandeja.automaticas import PREGUNTA as PREGUNTA_DE_TOPE
from bandeja.bloqueo_pc import es_bloqueo
from bandeja.esperas import (
    esperando_del_store,
    ids_pendientes,
    origen_de,
    paso_de_pregunta,
    pregunta_viva,
    run_de_bandeja,
)
from bandeja.linea import anadir, entrada
from bandeja.store import DELETE, Doc, Store, VersionConflict
from bandeja.tareas import KIND_RECORDATORIO

if TYPE_CHECKING:
    from bandeja.extensiones import Registro

DELEGADA = "Decide tú con tu criterio y apúntalo en qlog."
MAZO = "mazo"  # colección propia de la bandeja: lo que el usuario apartó del mazo
# Una letra de prefijo: `t` (tarea), `c` (conversación), `v` (imagen) y las que añada una extensión
# para sus propias tarjetas (`a:`, `o:`…).
_CLAVE = re.compile(r"^[a-z]:[A-Za-z0-9_\-.~:@+]{1,190}$")
POSPUESTA_MAX = timedelta(days=366)
EN_MARCHA_VENTANA = timedelta(hours=24)
_LETRA = re.compile(r"^\s*([A-Z])\s*[\):.\-·]")
_MARCA = re.compile(r"\(\s*(?:recomendad[ao]|recommended)\s*\)", re.IGNORECASE)
# Lo que separa la opción del motivo, y lo que separa su arranque del resto (no el punto de «1.5»).
_SIGUE = re.compile(r"\s*(?:$|[,:;(\u2014\u2013]|\.(?!\d)| - | porque | because )")
_CORTE = re.compile(r"[,:;(\u2014\u2013]|\.(?!\d)| - ")
# «Opción 2: …» o «La primera: …», ya sin tildes; «La primera vez…» no es un puesto.
_ORDINALES = {
    **{"primera": 1, "segunda": 2, "tercera": 3, "cuarta": 4},
    **{"first": 1, "second": 2, "third": 3, "fourth": 4},
}
_PUESTO = re.compile(
    r"(?:(?:la )?(?:opcion|option) ([1-4])|(?:la|the) "
    r"(primera|segunda|tercera|cuarta|first|second|third|fourth)(?: opcion| one| option)?)"
    r"\s*(?:$|[,:;(.\u2014\u2013])"
)
# Los visuales que van con la pregunta de una tarea (sus ids, en `question.visuales`).
VISUALES_MAX = 6
_ID_VISUAL = re.compile(r"^[0-9a-f]{32}$")
_CLAVES_VISUAL = ("clase", "titulo", "nota", "id", "vista", "nombre", "url", "recorrido")
_CLASES_VISUALES = ("imagen", "video", "html", "pdf", "url")
# Cómo se llama cada clase en lo que lee la conversación.
NOMBRE_CLASE = {"imagen": "imagen", "video": "vídeo", "html": "HTML", "pdf": "PDF", "url": "enlace"}


class RunnerLike(Protocol):
    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str: ...

    async def start(
        self,
        session_id: str,
        prompt: str,
        display: str | None = None,
        adjuntos: list[dict[str, Any]] | None = None,
        responde_a: str | None = None,
        respuestas: list[dict[str, Any]] | None = None,
        origen: str | None = None,
        *,
        deja_pendientes: bool = False,
    ) -> str: ...


class Item(TypedDict):
    id: str
    scope: str
    title: str
    text: str
    options: list[str]
    recommended: int | None
    since: str
    version: int
    key: str  # clave en el mazo (`t:<id>@<desde>`): una pregunta nueva de la tarea es otra tarjeta
    due: str | None
    hasta: str | None  # `snoozeUntil`: hasta cuándo está pospuesta
    status: str
    calidad: NotRequired[dict[str, Any]]
    visuales: list[dict[str, Any]]  # los de `question.visuales`
    deTope: bool  # la hizo la app al llegar a un tope (`es_de_tope`)
    colgadas: NotRequired[
        list[dict[str, str]]
    ]  # tareas que esperan esta respuesta (la carta las nombra)
    colgadasTotal: NotRequired[int]


class PreguntaChat(TypedDict):
    """Una pregunta con botones que Claude dejó en una conversación y el usuario aún no contestó."""

    id: str  # el tool_use_id: es lo que lleva `respondeA` al contestar
    session: str
    run: str
    scope: str
    title: str  # el de la conversación
    since: str
    questions: list[dict[str, Any]]
    task: str | None  # la tarea de la conversación, si tiene
    conImagen: bool  # alguna opción lleva imagen: elegir concepto
    bloqueoPc: bool  # «Acción en tu PC»: algo que solo puede hacer el usuario en su PC
    visuales: list[dict[str, Any]]  # lo que se enseñó en el mismo turno que la pregunta
    diasEsperando: int  # días enteros desde la pregunta
    colgadas: list[dict[str, str]]  # tareas que esperan esta respuesta, del tablero
    colgadasTotal: int  # cuántas son de verdad: `colgadas` se recorta a `COLGADAS_MAX`
    key: str  # `c:<tool_use_id>`
    calidad: dict[str, Any]  # ¿se entiende sin el contexto general?
    devolucion: str  # lo que se manda a la conversación al «Devolver al equipo»
    descarte: str  # y al «Descartar»
    eleccion: NotRequired[bool]  # imágenes para elegir una (`_eleccion`), no un `preguntar`


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instante(valor: str) -> datetime:
    dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _hora_en_orden(at: str, orden: int, varias: bool) -> str:
    """`at` más `orden` milisegundos: las tarjetas de una misma conversación llevan la
    misma hora, y el Mazo desempata por clave; así salen en el orden en que se hicieron. Con
    varias, todas en milisegundos para que también se ordenen como texto."""
    if not varias or not at:
        return at
    try:
        dt = _instante(at) + timedelta(milliseconds=orden)
    except ValueError:
        return at
    return dt.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _llano(texto: str) -> str:
    """Sin la marca «(Recomendada)», sin tildes ni mayúsculas y con los espacios juntos."""
    plano = unicodedata.normalize("NFKD", _MARCA.sub(" ", texto).casefold())
    return " ".join("".join(c for c in plano if not unicodedata.combining(c)).split())


def recomendada(options: list[str], recommendation: str | None) -> int | None:
    """Índice de la opción recomendada. `recommendation` debería ser el texto de la opción, pero a
    menudo es una frase: vale la que empieza por la opción, por su letra o su puesto («La primera:»)
    o por el mismo arranque («Sí:»). Si podrían ser dos, ninguna. Sin nada que case, la única opción
    que lleve la marca escrita."""
    marcadas = [i for i, op in enumerate(options) if _MARCA.search(op)]
    marcada = marcadas[0] if len(marcadas) == 1 else None
    if not recommendation:
        return marcada
    frase = _llano(recommendation)
    textos = [_llano(op).rstrip(" .,;:") for op in options]
    # La opción entera y detrás el motivo; si caben dos («Publicar», «Publicar: ya»), la más larga.
    enteras = [
        (len(t), i)
        for i, t in enumerate(textos)
        if t and frase.startswith(t) and _SIGUE.match(frase[len(t) :])
    ]
    if enteras:
        largo, indice = max(enteras)
        return indice if [n for n, _ in enteras].count(largo) == 1 else marcada
    letra = _LETRA.match(recommendation)
    if letra:
        for i, op in enumerate(options):
            m = _LETRA.match(op)
            if m and m.group(1) == letra.group(1):
                return i
    puesto = _PUESTO.match(frase)
    if puesto:
        dicho = puesto.group(1) or puesto.group(2)
        n = int(dicho) if dicho.isdigit() else _ORDINALES[dicho]
        if 0 < n <= len(options):
            return n - 1
    arranque = _CORTE.split(frase, maxsplit=1)[0].strip()
    mismas = [i for i, t in enumerate(textos) if _CORTE.split(t, maxsplit=1)[0].strip() == arranque]
    return mismas[0] if arranque and len(mismas) == 1 else marcada


def _desde(t: dict[str, Any]) -> str:
    q = t.get("question") or {}
    if q.get("at"):
        return str(q["at"])
    for e in reversed(t.get("timeline") or []):
        if e.get("status") == t.get("status"):
            return str(e["at"])
    return str(t.get("updatedAt") or t.get("createdAt") or "")


def _item(doc: Doc, ficha_de: Callable[[str], dict[str, Any] | None] | None = None) -> Item:
    t = doc["data"]
    q = t.get("question") or {}
    options = [str(o) for o in q.get("options") or []]
    return {
        "id": doc["id"],
        "scope": str(t.get("scope") or ""),
        "title": str(t.get("title") or doc["id"]),
        "text": str(q.get("text") or ""),
        "options": options,
        "recommended": recomendada(options, q.get("recommendation")),
        "since": _desde(t),
        "version": doc["version"],
        "key": f"t:{doc['id']}@{_desde(t)}"[:200],
        "due": str(t["due"]) if t.get("due") else None,
        "hasta": str(t["snoozeUntil"]) if t.get("snoozeUntil") else None,
        "status": str(t.get("status") or ""),
        "visuales": visuales_de_pregunta(q, ficha_de),
        "deTope": es_de_tope(q),
    }


def es_de_tope(q: dict[str, Any]) -> bool:
    """¿La hizo la app al llegar a un tope de las tareas automáticas? Su texto es el mismo en todas
    las tareas: la tarjeta tiene que llevar de titular el de la tarea."""
    return str(q.get("id") or "").startswith(PREGUNTA_DE_TOPE)


def pregunta_de_tarea(
    store: Store,
    task_id: str,
    ficha_de: Callable[[str], dict[str, Any] | None] | None = None,
) -> Item:
    """La pregunta abierta para el usuario de una tarea, como la enseña la Bandeja y esté o no en
    ella (p. ej. pospuesta): con ella se contesta desde la ficha."""
    doc = store.get("tasks", task_id)
    if doc is None:
        raise KeyError(task_id)
    t = doc["data"]
    q = t.get("question") or {}
    if t.get("status") != "blocked-question" or q.get("to") != "yo" or q.get("answer"):
        raise ValueError(i18n.t("{0} no tiene una pregunta abierta").format(task_id))
    return _item(doc, ficha_de)


def visuales_de_pregunta(
    q: dict[str, Any], ficha_de: Callable[[str], dict[str, Any] | None] | None
) -> list[dict[str, Any]]:
    """Los visuales que van con una pregunta de tarea: los ids que ella misma lleva en
    `question.visuales` (los que `mostrar` o `imaginar` devolvieron a quien pregunta), en ese
    orden, sin repetir y como mucho `VISUALES_MAX`. Se atan a la pregunta y no se deducen de lo que
    enseñó la sesión en una ventana de tiempo: una sesión enseña cosas de varias preguntas (o de
    otra tarea) y una pregunta repetida tras una respuesta seguiría llevando las suyas. Un id
    que ya no está en el almacén se salta."""
    ids = q.get("visuales")
    if ficha_de is None or not isinstance(ids, list):
        return []
    out: list[dict[str, Any]] = []
    for vid in ids:
        if (
            not isinstance(vid, str)
            or not _ID_VISUAL.match(vid)
            or any(v["id"] == vid for v in out)
        ):
            continue
        ficha = ficha_de(vid)
        if ficha is not None:
            out.append({k: ficha[k] for k in _CLAVES_VISUAL if k in ficha})
        if len(out) == VISUALES_MAX:
            break
    return out


def _pospuesta(t: dict[str, Any], ahora: datetime) -> bool:
    hasta = t.get("snoozeUntil")
    try:
        return bool(hasta) and _instante(str(hasta)) > ahora
    except ValueError:  # una fecha mala ya guardada no tumba la Bandeja: no está pospuesta
        return False


def preguntas_chat(
    store: Store,
    scope: str | None,
    ahora: datetime | None = None,
    ficha_de: Callable[[str], dict[str, Any] | None] | None = None,
) -> list[PreguntaChat]:
    """Las preguntas con botones sin contestar: la sesión señala la suya
    (`preguntaPendiente`, que el runner pone al acabar el run y borra con el siguiente mensaje del
    usuario); aquí solo se lee su tarjeta del run, con la misma regla que el triaje y el lanzador
    (`pregunta_viva`). Las de conversaciones ocultas no salen. Primero las que llevan imágenes
    (elegir concepto es lo que frena el trabajo) y, dentro de cada grupo, la más antigua
    primero. `diasEsperando`, los días enteros desde que se hizo (con `ahora`)."""
    out: list[PreguntaChat] = []
    tareas: list[Doc] | None = None  # se lee una vez, y solo si alguna pregunta tiene tarea
    for doc in store.list("sessions"):
        s = doc["data"]
        pend = s.get("preguntaPendiente")
        if not isinstance(pend, dict) or (scope and s.get("scope") != scope):
            continue
        rid = str(pend.get("run") or "")
        datos = run_de_bandeja(store, rid)
        paso = paso_de_pregunta(s, datos)
        # Oculta por el usuario, sin run o sin su tarjeta: no le reclama.
        if datos is None or paso is None or not pregunta_viva(s, datos):
            continue
        tarea = str(s["task"]) if isinstance(s.get("task"), str) else None
        if tarea and tareas is None:
            tareas = store.list("tasks")
        if tarea and any(
            d["id"] == tarea and d["data"].get("status") == "cancelled" for d in tareas or []
        ):
            continue  # la tarea se canceló: su pregunta ya no espera a nadie
        todas = _colgadas(tareas or [], tarea)
        # Una conversación puede dejar varias tarjetas sin contestar (varias llamadas a
        # `preguntar` en el mismo run): cada una es una carta suelta, en el orden de hacerse.
        ids = ids_pendientes(pend)
        for orden, tool in enumerate(ids):
            suyo, at = origen_de(pend, tool)  # puede venir de un run anterior
            del_run = datos if suyo == rid else run_de_bandeja(store, suyo)
            tarjeta = paso if tool == pend.get("tool") else paso_de_pregunta(s, del_run, tool)
            if del_run is None or tarjeta is None:
                continue
            preguntas = copy.deepcopy(tarjeta["pregunta"])  # el run se comparte: no se toca
            _poner_conteo_real(preguntas, len(todas))
            out.append(
                {
                    "id": tool,
                    "session": doc["id"],
                    "run": suyo,
                    "scope": str(s.get("scope") or ""),
                    "title": str(s.get("title") or doc["id"]),
                    "since": _hora_en_orden(at, orden, len(ids) > 1),
                    "questions": preguntas,
                    "task": str(s["task"]) if isinstance(s.get("task"), str) else None,
                    "conImagen": _con_imagen(preguntas),
                    "bloqueoPc": es_bloqueo(preguntas),
                    "visuales": _visuales_del_turno(suyo, del_run, preguntas, ficha_de),
                    "diasEsperando": _dias(at, ahora),
                    "colgadas": todas[:COLGADAS_MAX],
                    "colgadasTotal": len(todas),
                    "key": f"c:{tool}"[:200],
                    "calidad": calidad_chat(preguntas),
                    "devolucion": texto_devolucion(_cabecera(preguntas)),
                    "descarte": texto_descarte(_cabecera(preguntas)),
                }
            )
    return sorted(out, key=lambda p: (not p["conImagen"], p["since"]))


def _pregunta_algo(run: dict[str, Any]) -> bool:
    """¿El run dejó una pregunta de verdad, y no solo una «Acción en tu PC»?"""
    return any(p.get("pregunta") and not es_bloqueo(p["pregunta"]) for p in run.get("steps") or [])


def _imagenes_de_opciones(preguntas: Any) -> set[str]:
    return {
        str(o["imagen"])
        for q in (preguntas if isinstance(preguntas, list) else [])
        if isinstance(q, dict)
        for o in q.get("options") or []
        if isinstance(o, dict) and o.get("imagen")
    }


def _huella(vid: str, ficha_de: Callable[[str], dict[str, Any] | None] | None) -> int | None:
    """El tamaño de una imagen generada: su copia pesa lo mismo, y dos distintas casi nunca. Hasta
    el 2026-12-29 `preguntar` guardaba otra copia, con otro id, de la que `imaginar` ya enseñó."""
    ficha = (ficha_de(vid) if ficha_de else None) or {}
    return ficha.get("tamano") if ficha.get("origen") == "generada" else None


def _visuales_del_turno(
    run: str,
    datos: dict[str, Any],
    preguntas: Any,
    ficha_de: Callable[[str], dict[str, Any] | None] | None,
) -> list[dict[str, Any]]:
    """Lo que el run de una pregunta enseñó, salvo lo que ya va como imagen de una opción."""
    en_opciones = _imagenes_de_opciones(preguntas)
    out: dict[str, dict[str, Any]] = {}
    for f in fichas_de_run(run, datos):
        if f.get("grupo"):
            continue  # o son las opciones de esta pregunta, o van en su propia carta
        if f["id"] not in en_opciones:
            if f["clase"] == "pdf" and ficha_de:
                f = {**(ficha_de(f["id"]) or {}), **f}
            out[f["id"]] = {k: f[k] for k in (*_CLAVES_VISUAL, "origen") if k in f}
    return list(out.values())[:VISUALES_MAX]


CERRADAS = ("done", "failed", "cancelled")
COLGADAS_MAX = 20
CADENA_MAX = 10  # turnos seguidos que solo contestan a una carta
_CONTEO_TAREAS = re.compile(r"\b(\d+)\s+tareas?\b", re.I)


def _colgadas(tareas: list[Doc], tarea: str | None) -> list[dict[str, str]]:
    """Las tareas que esperan la respuesta de esta: las abiertas cuyo `blockedBy` la
    incluye, todas (quien la usa recorta a `COLGADAS_MAX` después de contarlas). Lo cuenta el código
    desde el tablero, nunca el modelo; sin tarea, no hay lista."""
    if not tarea:
        return []
    out = [
        {"id": d["id"], "title": str(d["data"].get("title") or "")}
        for d in tareas
        if tarea in (d["data"].get("blockedBy") or []) and d["data"].get("status") not in CERRADAS
    ]
    return sorted(out, key=lambda t: t["id"])


def _poner_conteo_real(preguntas: Any, n: int) -> None:
    """«3 tareas» en `desbloquea` solo se queda si es la cifra del tablero: si el modelo escribió
    otra (o no hay tareas colgadas que la respalden), se muestra sin número («tareas»)."""
    for q in preguntas if isinstance(preguntas, list) else []:
        if isinstance(q, dict) and isinstance(q.get("desbloquea"), str):
            q["desbloquea"] = _CONTEO_TAREAS.sub(
                lambda m: m.group(0) if int(m.group(1)) == n else m.group(0).split(None, 1)[1],
                q["desbloquea"],
            )


def _dias(desde: str, ahora: datetime | None) -> int:
    """Días enteros de espera (0 si no se sabe): la Bandeja marca las de 3 o más."""
    if ahora is None or not desde:
        return 0
    try:
        return max(0, (ahora - _instante(desde)).days)
    except ValueError:
        return 0


# --- ¿se entiende sin el contexto general? ------------------------------------------
# El usuario decide a ciegas lo que no se explica solo: una pregunta sin su resumen («por qué es
# tuya», `por_que`) o con opciones sin efecto está mal planteada y el mazo la devuelve al
# equipo en vez de pedirle una decisión. Es la misma regla que `preguntar` exige al crearla
# (`preguntas.validar(..., exigir_contexto=True)`); aquí se aplica también a lo que ya estaba
# pendiente y a las preguntas de las tareas, que no pasan por esa herramienta.
EFECTO_MIN = 8  # caracteres de una descripción para contar como «efecto»
TEXTO_TAREA_MIN = 20
_SEPARADOR = re.compile(r"\s(?:\u2014|\u2013|-|\u2192)\s|:\s")
_PREFIJO_LETRA = re.compile(r"^\s*[A-Za-z0-9][\)\.:]\s*")


def _texto_opcion(op: Any) -> tuple[str, str]:
    if not isinstance(op, dict):
        return "", ""
    return str(op.get("label") or "").strip(), str(op.get("description") or "").strip()


def calidad_chat(preguntas: Any) -> dict[str, Any]:
    """`{ok, motivos}` de una pregunta con botones: cada pregunta necesita su resumen y cada
    opción, su efecto (una descripción que no repita el título)."""
    motivos: list[str] = []
    for i, q in enumerate(preguntas if isinstance(preguntas, list) else [], 1):
        if not isinstance(q, dict):
            continue
        if q.get("informativo") is True:
            continue  # un aviso para leer: no pide decidir, así que no necesita resumen ni efectos
        cab = i18n.t("Pregunta {0}: ").format(i) if len(preguntas) > 1 else ""
        por_que = q.get("por_que")
        resumen = str(por_que.get("texto") or "").strip() if isinstance(por_que, dict) else ""
        if not resumen:
            motivos.append(cab + i18n.t("falta el resumen de por qué decides tú"))
        sin_efecto = []
        for k, op in enumerate(q.get("options") or []):
            label, desc = _texto_opcion(op)
            if len(desc) < EFECTO_MIN or desc.casefold() == label.casefold():
                sin_efecto.append(chr(65 + k))
        if sin_efecto:
            motivos.append(cab + i18n.t("opciones sin efecto: {0}").format(", ".join(sin_efecto)))
    if not isinstance(preguntas, list) or not preguntas:
        motivos.append(i18n.t("no trae preguntas"))
    return {"ok": not motivos, "motivos": motivos}


def calidad_tarea(item: Item) -> dict[str, Any]:
    """Lo mismo para la pregunta de una tarea (`question`: texto y opciones en prosa). Las
    opciones valen si alguna dice su efecto tras un separador («A) 9 €: más altas») o tiene
    al menos tres palabras; una lista de títulos sueltos («A) Publicar») no dice qué cambia."""
    motivos: list[str] = []
    if len(item["text"].strip()) < TEXTO_TAREA_MIN:
        motivos.append(i18n.t("falta el enunciado: la pregunta no se explica sola"))
    if len(item["options"]) >= 2:
        cuerpos = [_PREFIJO_LETRA.sub("", o) for o in item["options"]]
        if not any(_SEPARADOR.search(c) or len(c.split()) >= 3 for c in cuerpos):
            motivos.append(i18n.t("opciones sin efecto: solo títulos"))
    return {"ok": not motivos, "motivos": motivos}


# --- el mazo: lo que el usuario aparta -----------------------------------------------
# «Descartada» y «Más tarde» de lo que no es una tarea viven en la colección propia `mazo`, sin
# tocar el modelo del tablero: `mazo/<clave>` = `{estado, at, hasta?}`. Las tareas se
# posponen como siempre (`snoozeUntil`). Descartar la pregunta de una tarea no se queda en `mazo`:
# la pasa al Chief of Staff (`descartar_tarea`) para que no cuelgue a nombre del usuario; en `mazo`
# solo se descarta lo que no es una pregunta de tarea.


def clave_valida(clave: Any) -> str:
    if not isinstance(clave, str) or not _CLAVE.match(clave):
        raise ValueError(i18n.t("clave inválida"))
    return clave


def _poner_mazo(store: Store, clave: str, datos: dict[str, Any]) -> Doc:
    actual = store.get(MAZO, clave)
    return store.set(MAZO, clave, datos, actual["version"] if actual else None)


def descartar(store: Store, clave: Any, *, ahora: datetime) -> Doc:
    """La tarjeta ya no aplica: no vuelve al mazo. Idempotente."""
    return _poner_mazo(store, clave_valida(clave), {"estado": "descartada", "at": _iso(ahora)})


REGISTROS = "mazo_registros"  # lo que el usuario contesta en el mazo y no vuelve a la conversación
RESPUESTAS_REGISTRO = ("visto", "apartada")


def registrar(
    store: Store, clave: Any, *, sesion: Any, respuesta: Any, titulo: str, ahora: datetime
) -> Doc:
    """Un aviso que la conversación dejó para leer («Visto») o que el usuario aparta («No me
    importa»):
    se apunta en `mazo_registros` y la carta sale del mazo, sin mensaje a la conversación. No es una
    decisión que active algo pendiente, así que no la reactiva. Idempotente."""
    clave = clave_valida(clave)
    if not clave.startswith("c:"):
        raise ValueError(i18n.t("solo se registran los avisos de una conversación (clave c:)"))
    if respuesta not in RESPUESTAS_REGISTRO:
        raise ValueError(
            i18n.t("respuesta debe ser una de: {0}").format(", ".join(RESPUESTAS_REGISTRO))
        )
    doc = store.get("sessions", sesion) if isinstance(sesion, str) else None
    if doc is None:
        raise KeyError(str(sesion))
    if store.get(REGISTROS, clave) is None:
        pend = doc["data"].get("preguntaPendiente")
        if clave[2:] not in ids_pendientes(pend):
            raise ValueError(i18n.t("ese aviso ya no es la pregunta que espera la conversación"))
        run_id = origen_de(pend, clave[2:])[0]
        run = store.get("runs", run_id)
        paso = paso_de_pregunta(doc["data"], run["data"] if run else None, clave[2:])
        preguntas = paso["pregunta"] if paso else []
        if not preguntas or not all(
            isinstance(q, dict) and q.get("informativo") is True for q in preguntas
        ):
            raise ValueError(i18n.t("solo se registran avisos para leer, no preguntas"))
        datos = {
            "sesion": sesion,
            "run": run_id,  # sus imágenes ya se vieron con el aviso: no vuelven al mazo
            "respuesta": respuesta,
            "titulo": str(titulo or "")[:140],
            "at": _iso(ahora),
        }
        store.set(REGISTROS, clave, datos, None)
    descartar(store, clave, ahora=ahora)
    return store.get(REGISTROS, clave)  # type: ignore[return-value]


def posponer_mazo(store: Store, clave: Any, *, hasta: datetime, ahora: datetime) -> Doc:
    """«Más tarde» de una pregunta de conversación o de una imagen: vuelve sola a su hora."""
    clave = clave_valida(clave)
    if hasta <= ahora or hasta - ahora > POSPUESTA_MAX:
        raise ValueError(i18n.t("la hora tiene que ser futura y dentro de un año"))
    datos = {"estado": "pospuesta", "at": _iso(ahora), "hasta": _iso(hasta)}
    return _poner_mazo(store, clave, datos)


def restaurar(store: Store, clave: Any) -> bool:
    """Deshacer: la tarjeta vuelve al mazo. True si había algo que quitar."""
    clave = clave_valida(clave)
    actual = store.get(MAZO, clave)
    if actual is None:
        return False
    store.delete(MAZO, clave, actual["version"])
    return True


def _apartada(estado: dict[str, Any] | None, ahora: datetime) -> str | None:
    """`descartada`, `pospuesta` (aún vigente) o None."""
    if not estado:
        return None
    if estado.get("estado") == "descartada":
        return "descartada"
    if estado.get("estado") == "pospuesta":
        try:
            return "pospuesta" if _instante(str(estado.get("hasta"))) > ahora else None
        except ValueError:
            return None
    return None


def _cabecera(preguntas: Any) -> str:
    primera = preguntas[0] if isinstance(preguntas, list) and preguntas else {}
    return str(primera.get("header") or primera.get("question") or i18n.t("la pregunta"))[:80]


def texto_devolucion(cabecera: str) -> str:
    """El mensaje con el que el usuario devuelve una pregunta de conversación: cierra la tarjeta (va
    con `respondeA`) pero no decide nada."""
    return i18n.t(
        "El usuario te devuelve la pregunta «{0}» sin decidir: no se entiende sin el "
        "contexto general (o es demasiado profunda para él). No es una decisión ni una respuesta. "
        "Resuélvela tú con tu criterio y apúntalo, o reformúlala con un resumen de una frase y el "
        "efecto de cada opción, y solo entonces vuelve a preguntarle."
    ).format(cabecera)


def texto_descarte(cabecera: str) -> str:
    """El mensaje con el que El usuario descarta una pregunta de conversación: la cierra (va con
    `respondeA`) para que la conversación deje de estar «esperando», sin decidir nada."""
    return i18n.t(
        "El usuario descarta la pregunta «{0}»: ya no aplica. No es una decisión ni una "
        "respuesta, y no hace falta que contestes: apunta que quedó descartada y sigue con lo "
        "demás, o termina."
    ).format(cabecera)


RESUMEN_DEVUELTA = "Devuelta al equipo desde la bandeja: mal planteada"
RESUMEN_DESCARTADA = "Descartada por el usuario desde la bandeja: ya no aplica"


def descartar_tarea(
    store: Store,
    task_id: str,
    *,
    if_version: int,
    ahora: datetime,
    owner_de: Callable[[str], str] = lambda scope: scope,
) -> Doc:
    """«Descartar» la pregunta de una tarea: ya no aplica. Para que no quede colgada a nombre de
    el usuario (frena al lanzador y el triaje se la recordaría), pasa a su Chief of Staff como
    `devolver`, con su nota, sin respuesta ni minutos del usuario y sin tocar el modelo del
    tablero."""
    return devolver(
        store,
        task_id,
        if_version=if_version,
        ahora=ahora,
        resumen=i18n.t(RESUMEN_DESCARTADA),
        owner_de=owner_de,
    )


def devolver(
    store: Store,
    task_id: str,
    *,
    if_version: int,
    ahora: datetime,
    resumen: str | None = None,
    owner_de: Callable[[str], str] = lambda scope: scope,
) -> Doc:
    """«Devolver al equipo»: la pregunta mal planteada de una tarea pasa a su Chief of Staff, sin
    respuesta ni minutos del usuario (no cuenta como decisión)."""
    doc = store.get("tasks", task_id)
    if doc is None:
        raise KeyError(task_id)
    if doc["version"] != if_version:
        raise VersionConflict("tasks", task_id, doc["version"])
    t = doc["data"]
    q = dict(t.get("question") or {})
    if t.get("status") != "blocked-question" or q.get("to") != "yo" or q.get("answer"):
        raise ValueError(
            i18n.t("{0} no tiene una pregunta abierta para el usuario").format(task_id)
        )
    cos = _owner_que_ejecuta({**t, "owner": "yo"}, owner_de)
    at = _iso(ahora)
    q["to"] = cos
    return store.update(
        "tasks",
        task_id,
        {
            "question": q,
            "snoozeUntil": {"__delete__": True},  # ya no es suya: que no salga como «pospuesta»
            "updatedAt": at,
            "lastAction": {
                "at": at,
                "by": "yo",
                "summary": resumen or i18n.t(RESUMEN_DEVUELTA),
            },
        },
        if_version,
    )


VENTANA_POR_JUZGAR = timedelta(days=7)
POR_JUZGAR_MAX = 12
VEREDICTOS = ("esta", "ajustar", "descartar")


class VisualPorJuzgar(TypedDict):
    """Un visual (imagen, vídeo, HTML, PDF o enlace) que Claude enseñó en una conversación y el
    usuario aún no juzgó."""

    id: str  # el id del visual en el almacén
    session: str
    run: str
    scope: str
    title: str  # el de la conversación
    since: str
    clase: str  # imagen | video | html | pdf | url
    url: str | None  # solo los enlaces
    vista: bool  # un PDF con su primera página en imagen
    nombre: str
    titulo: str  # el del visual
    nota: str
    origen: str | None  # generada | captura | dibujo
    modelo: str | None
    recorrido: dict[str, Any] | None  # pasos, partes y capturas de un «recorrido»
    task: str | None
    key: str  # `v:<id del visual>`
    grupo: NotRequired[str]  # las alternativas de una misma decisión llevan el mismo
    decision: NotRequired[str]  # y qué se elige entre ellas
    opcion: NotRequired[str]  # el nombre de esta alternativa


def _vencido(fin: Any, ahora: datetime) -> bool:
    """¿Acabó hace más que la ventana de «por juzgar»? Sin fecha o mal formada, no se sabe: no."""
    if not isinstance(fin, str) or not fin:
        return False
    try:
        return ahora - _instante(fin) > VENTANA_POR_JUZGAR
    except ValueError:
        return False


def id_de_enlace(run: str, url: str) -> str:
    """Un enlace no se guarda en el almacén: su id sale del turno y la dirección. Con la dirección
    sola, una demo ya juzgada no volvería a pedir juicio al enseñarla corregida."""
    return hashlib.sha256(f"{run}|{url}".encode()).hexdigest()[:32]


def fichas_de_run(run: str, datos: dict[str, Any]) -> list[dict[str, Any]]:
    """Lo que un run enseñó (`mostrar` e `imaginar`), en orden, con id y sin repetidos; lo que
    falló, fuera. Uno en marcha aún no tiene `steps`: lo enseñado hasta ahora está en `ensenado`."""
    out: dict[str, dict[str, Any]] = {}
    pasos = datos.get("steps") or (datos.get("ensenado") or {}).get("pasos") or []
    for paso in pasos:
        if paso.get("isError"):
            continue  # una llamada rechazada no enseñó nada
        fichas = [paso["visual"]] if isinstance(paso.get("visual"), dict) else []
        fichas += [f for f in paso.get("visuales") or [] if isinstance(f, dict)]
        for f in fichas:
            clase, vid = f.get("clase"), f.get("id")
            if clase == "url" and isinstance(f.get("url"), str):
                vid = id_de_enlace(run, f["url"])
            if clase in _CLASES_VISUALES and isinstance(vid, str):
                out[vid] = {**f, "id": vid}
    lista = list(out.values())
    _agrupar_opciones(pasos, lista)
    return lista


# --- alternativas de una misma decisión --------------------------------------------------------
# Varias imágenes entre las que se elige una son UNA carta con sus opciones (A, B, C…), no una por
# imagen: elegir una ya descarta las demás. Son alternativas las de una llamada a `imaginar` y las
# que `mostrar` enseña con la misma `opcion_de`. Lo demás, aunque vaya junto, es otra carta.
ELIGE = "elige-"  # + el id de su primera imagen: lo que lleva `respondeA` al contestar
_RECOMENDADA = re.compile(r"\s*\((?:recomendada|recommended)\)\s*$", re.I)
_NUMERADA = re.compile(r" \(\d+/\d+\)$")  # «Logo (2/4)», de `imaginar.titulo_de`


def _agrupar_opciones(pasos: list[dict[str, Any]], fichas: list[dict[str, Any]]) -> None:
    """Pone `grupo`, `decision` y `opcion` en las fichas que son alternativas de lo mismo."""
    por_id = {f["id"]: f for f in fichas}
    grupos: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for i, paso in enumerate(pasos):
        for v in paso.get("visuales") or []:  # las de una llamada a `imaginar`
            if isinstance(v, dict) and v.get("id") in por_id:
                grupos.setdefault(("imaginar", str(i)), []).append(por_id[v["id"]])
    for f in fichas:
        if f.get("opcion_de") and f["clase"] == "imagen":
            grupos.setdefault(("mostrar", str(f["opcion_de"]).casefold()), []).append(f)
    for (de, _), suyas in grupos.items():
        if len(suyas) < 2:
            continue
        usados: set[str] = set()
        for n, f in enumerate(suyas, 1):
            titulo = str(f.get("titulo") or "")
            if de == "imaginar":
                nombre = i18n.t("Opción {0}").format(chr(64 + n))
                que = _NUMERADA.sub("", titulo)
                decision = i18n.t("{0}: ¿cuál eliges?").format(que) if que else ""
            else:
                # sin la marca: la web la quita de lo que contesta y pone esa opción la primera
                nombre, decision = _RECOMENDADA.sub("", titulo), str(f["opcion_de"])
            if not nombre or nombre in usados:
                nombre = f"{nombre} ({n})".strip()
            usados.add(nombre)
            f["grupo"] = f"{ELIGE}{suyas[0]['id']}"
            f["decision"] = decision or i18n.t("¿Cuál eliges?")
            f["opcion"] = nombre


def _eleccion(vs: list[VisualPorJuzgar], ahora: datetime) -> PreguntaChat:
    """Las alternativas de una decisión, como una pregunta con una imagen en cada opción: sale y se
    contesta igual que las de `preguntar` (carrusel, letra, comentario)."""
    v = vs[0]
    preguntas = [
        {
            "header": i18n.t("Elección"),
            "question": v["decision"],
            "multiSelect": False,
            "options": [
                {
                    "label": x["opcion"],
                    # la nota de `imaginar` solo dice cuánto tardó
                    "description": "" if x["origen"] == "generada" else x["nota"],
                    "imagen": x["id"],
                    "origen": x["origen"],
                }
                for x in vs
            ],
        }
    ]
    return {
        "id": v["grupo"],
        "session": v["session"],
        "run": v["run"],
        "scope": v["scope"],
        "title": v["title"],
        "since": v["since"],
        "questions": preguntas,
        "task": v["task"],
        "conImagen": True,
        "bloqueoPc": False,
        "visuales": [],
        "diasEsperando": _dias(v["since"], ahora),
        "colgadas": [],
        "colgadasTotal": 0,
        "key": f"c:{v['grupo']}",
        "calidad": {"ok": True, "motivos": []},
        "devolucion": texto_devolucion(v["decision"][:80]),
        "descarte": texto_descarte(v["decision"][:80]),
        "eleccion": True,
    }


def repartir_opciones(
    vs: list[VisualPorJuzgar], ahora: datetime
) -> tuple[list[VisualPorJuzgar], list[PreguntaChat]]:
    """Lo que va suelto (una carta cada uno) y las elecciones. Si de un grupo solo queda una por
    juzgar, ya no hay nada que elegir: va suelta."""
    grupos: dict[tuple[str, str], list[VisualPorJuzgar]] = {}
    for v in vs:
        if v.get("grupo"):
            grupos.setdefault((v["session"], v["grupo"]), []).append(v)
    juntas = {k: g for k, g in grupos.items() if len(g) > 1}
    sueltas = [v for v in vs if (v["session"], v.get("grupo")) not in juntas]
    return sueltas, [_eleccion(g, ahora) for g in juntas.values()]


def opciones_de(store: Store, sesion: str, grupo: str) -> list[dict[str, Any]]:
    """Las alternativas del grupo que enseñó la conversación `sesion`, en su orden."""
    for doc in store.query("runs", [("session", "==", sesion)]):
        if suyas := [f for f in fichas_de_run(doc["id"], doc["data"]) if f.get("grupo") == grupo]:
            return suyas
    return []


def texto_eleccion(
    opciones: list[dict[str, Any]], elegida: dict[str, Any] | None, dicho: str
) -> str:
    """Lo que recibe la conversación: lo que contestó la persona y de qué imágenes habla, con su
    id, para que Claude siga desde la elegida sin preguntar otra vez."""
    # Con la letra que vio: un comentario puede decir solo «la B, más clara»
    lista = "; ".join(
        f"{chr(65 + k)}: {f['opcion']} (visual {f['id']})" for k, f in enumerate(opciones)
    )
    texto = i18n.t("{0}\n\nLas opciones de «{1}» eran: {2}.").format(
        dicho, opciones[0]["decision"], lista
    )
    if elegida is None:
        return texto
    return texto + i18n.t(
        " Elegida: {0} (visual {1}). Sigue desde ella; las demás quedan descartadas."
    ).format(elegida["opcion"], elegida["id"])


def apuntar_eleccion(
    store: Store,
    sesion: str,
    opciones: list[dict[str, Any]],
    elegida: dict[str, Any] | None,
    ahora: datetime,
) -> None:
    """Elegir una juzga todas: las demás quedan descartadas sin pedir nada por cada una."""
    if elegida is None:
        return
    for f in opciones:
        if store.get("veredictos", f["id"]) is None:
            datos = {
                "session": sesion,
                "tipo": "esta" if f["id"] == elegida["id"] else "descartar",
                "comentario": "",
                "titulo": str(f.get("titulo") or ""),
                "origen": f.get("origen"),
                "at": _iso(ahora),
            }
            store.set("veredictos", f["id"], datos, None)


def sin_conceptos_superados(fichas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sin las imágenes generadas que van antes de una captura: un concepto sirve para corregir la
    idea antes de construirla, y con la captura de lo construido ya no hay nada que decidir en él.
    Uno enseñado después de la última captura (el siguiente cambio) sí se queda."""
    ultima = max((i for i, f in enumerate(fichas) if f.get("origen") == "captura"), default=-1)
    return [f for i, f in enumerate(fichas) if i > ultima or f.get("origen") != "generada"]


def versiones_viejas(fichas: list[dict[str, Any]], de_run: dict[str, str]) -> set[str]:
    """Los ids de lo que otro turno posterior de la misma conversación volvió a enseñar: mismo
    título, misma clase y mismo origen. Solo cuenta lo último, que sale arriba. También si lo último
    ya se juzgó: la versión de antes no vuelve. Dos con el mismo título en un mismo turno son dos
    cosas: si el último trae menos de las que había, no se sabe a cuál sustituye y siguen todas. Ni
    las pruebas (no salen en el Feed) ni las alternativas de una elección."""
    iguales: dict[tuple[Any, ...], list[str]] = {}
    for f in fichas:
        titulo = " ".join(str(f.get("titulo") or "").casefold().split())
        if titulo and not f.get("grupo") and f.get("para") != "prueba" and f["id"] in de_run:
            clave = (titulo, f.get("clase"), f.get("origen"))
            iguales.setdefault(clave, []).append(f["id"])
    viejas: set[str] = set()
    for ids in iguales.values():
        cuantas = Counter(de_run[v] for v in ids)
        ultimo = de_run[ids[-1]]
        viejas |= {v for v in ids if de_run[v] != ultimo and cuantas[de_run[v]] <= cuantas[ultimo]}
    return viejas


def ya_construida(
    tarea: dict[str, Any],
    concepto_at: Any,
    ficha_de: Callable[[str], dict[str, Any] | None] | None,
) -> bool:
    """¿La tarea se entregó, con la captura de lo construido, después de enseñar el concepto? Uno
    posterior a la entrega es el siguiente cambio, y si la tarea se reabre vuelve a estar por
    construir. Ante un dato que falta o está mal formado, no."""
    lane, entrega = tarea.get("lane"), tarea.get("deliverable")
    if tarea.get("status") != "done" and not (isinstance(lane, dict) and lane.get("entregada")):
        return False
    if ficha_de is None or not isinstance(entrega, dict):
        return False
    try:
        if _instante(str(concepto_at)) > _instante(str(entrega.get("at"))):
            return False
    except (ValueError, TypeError):
        return False
    ids = entrega.get("visuales")
    return any(
        (ficha_de(v) or {}).get("origen") == "captura"
        for v in (ids if isinstance(ids, list) else [])
        if isinstance(v, str) and _ID_VISUAL.match(v)
    )


def enlace_de(store: Store, sesion: str, vid: str) -> dict[str, Any] | None:
    """El enlace `vid` que enseñó la conversación `sesion`, siga o no en la lista de por juzgar."""
    for doc in store.query("runs", [("session", "==", sesion)]):
        for f in fichas_de_run(doc["id"], doc["data"]):
            if f["id"] == vid and f["clase"] == "url":
                return f
    return None


def visuales_por_juzgar(
    store: Store,
    scope: str | None,
    ahora: datetime | None = None,
    ficha_de: Callable[[str], dict[str, Any] | None] | None = None,
) -> list[VisualPorJuzgar]:
    """Lo enseñado que se juzga por separado, sin las alternativas de una misma decisión."""
    ahora = ahora or datetime.now(UTC)
    todas = ensenado_por_juzgar(store, scope, ahora, ficha_de)
    return repartir_opciones(todas, ahora)[0][:POR_JUZGAR_MAX]


def _imagenes_de_preguntas(preguntas: list[Any]) -> list[dict[str, Any]]:
    """Lo que ya se ve dentro de una pregunta: la imagen de cada opción y su adjunto."""
    out: list[dict[str, Any]] = []
    for q in preguntas:
        if not isinstance(q, dict):
            continue
        for o in q.get("options") or []:
            if isinstance(o, dict) and o.get("imagen"):
                out.append({"id": str(o["imagen"]), "origen": o.get("origen")})
        adjunto = q.get("visual")
        if isinstance(adjunto, dict) and adjunto.get("id"):
            out.append({"id": str(adjunto["id"]), "origen": adjunto.get("origen")})
    return out


def _hora_del_turno(run: dict[str, Any], si_falta: str) -> str:
    """Cuándo se enseñó lo de un turno: cada imagen lleva la suya, no la del último."""
    hora = str(
        run.get("endedAt") or (run.get("ensenado") or {}).get("at") or run.get("createdAt") or ""
    )
    try:
        _instante(hora)
    except ValueError:
        return si_falta
    return hora


def ensenado_por_juzgar(
    store: Store,
    scope: str | None,
    ahora: datetime | None = None,
    ficha_de: Callable[[str], dict[str, Any] | None] | None = None,
) -> list[VisualPorJuzgar]:
    """Lo que Claude enseñó (`mostrar` o `imaginar`) en el último run de cada
    conversación, también si sigue en marcha, sin que el usuario las haya juzgado
    (`veredictos`) ni la conversación haya seguido
    sin ellas (un mensaje suyo ya las dejó atrás; contestar otra carta, no), de los últimos 7 días.
    Las imágenes de una pregunta con botones no salen aquí: esa pregunta ya está en la bandeja
    (`preguntas_chat`). Con una «Acción en tu PC» sí: son dos cartas. Ni las
    pruebas (`para`: «prueba»), que se quedan en el hilo de su conversación. Tampoco un
    concepto generado si ya hay captura de lo construido, en el mismo turno o en la entrega de su
    tarea. Las más nuevas, primero."""
    ahora = ahora or datetime.now(UTC)
    veredictos = store.list("veredictos")
    juzgados = {d["id"]: d["data"].get("tipo") for d in veredictos}
    # Los runs de un aviso ya registrado: sus imágenes se vieron con él (no vuelven como cartas).
    registrados = {str(d["data"].get("run")) for d in store.list(REGISTROS) if d["data"].get("run")}
    out: list[VisualPorJuzgar] = []
    # Antes de cortar la lista: lo oculto no ocupa sitio
    fuera = proyectos.quitados_del_tablero(store)
    sesiones = store.list("sessions")
    de_proyecto = {d["id"]: str(d["data"].get("scope") or "") for d in sesiones}
    for doc in sesiones:
        s = doc["data"]
        if s.get("scope") in fuera:
            continue
        ultimo = s.get("lastRun")
        if (
            not isinstance(ultimo, dict)
            or s.get("hiddenAt")
            or str(ultimo.get("id") or "") in registrados
            or (s.get("auto") and not s.get("usuarioAt"))  # las automáticas el chat las oculta
            or (scope and s.get("scope") != scope)
        ):
            continue
        if _vencido(ultimo.get("endedAt"), ahora):
            continue  # sin leer su run (con sus pasos): la sesión ya dice cuándo acabó
        rid = str(ultimo.get("id") or "")
        run = run_de_bandeja(store, rid)
        if run is None:
            continue
        # En marcha, desde que lo enseñó: el turno pudo empezar horas antes
        en_marcha = (run.get("ensenado") or {}).get("at")
        desde = str(run.get("endedAt") or en_marcha or run.get("createdAt") or "")
        try:
            if not desde or ahora - _instante(desde) > VENTANA_POR_JUZGAR:
                continue
        except ValueError:  # una fecha mal formada no tumba la bandeja entera
            continue
        # El último turno y los de antes, mientras cada uno solo contestara a una carta. Lo que
        # enseñó uno que pregunta va dentro de su pregunta, no aparte, salvo las alternativas de
        # otra decisión: son su propia carta.
        cadena = [(rid, run)]
        while (previo := str(cadena[0][1].get("tras") or "")) and len(cadena) < CADENA_MAX:
            anterior = run_de_bandeja(store, previo)
            if anterior is None or previo in registrados:
                break
            cadena.insert(0, (previo, anterior))
        de_run: dict[str, str] = {}
        hora: dict[str, str] = {}
        ensenadas: dict[str, dict[str, Any]] = {}  # todo, también lo que va en una pregunta
        en_cartas: set[str] = set()  # lo que se vio por última vez dentro de una pregunta
        de_marcha: dict[str, bool] = {}
        todas: dict[str, dict[str, Any]] = {}
        en_preguntas: set[str] = set()  # los grupos que ya son las opciones de una pregunta
        # De toda la cadena: pudo enseñarlas un turno y preguntar por ellas el siguiente
        preguntadas = {
            r: _imagenes_de_preguntas(
                [q for p in d.get("steps") or [] for q in p.get("pregunta") or []]
            )
            for r, d in cadena
        }
        opciones = {o["id"] for suyas in preguntadas.values() for o in suyas}
        huellas = {_huella(vid, ficha_de) for vid in opciones} - {None}
        for r, d in cadena:
            suelto = not _pregunta_algo(d) or (r == rid and not s.get("preguntaPendiente"))
            suyas, en_su_pregunta = fichas_de_run(r, d), {o["id"] for o in preguntadas[r]}
            # La captura que va en una pregunta deja atrás los conceptos de antes, no las
            # alternativas de otra decisión enseñadas en su mismo turno: cuenta al empezarlo
            if any(o["origen"] == "captura" for o in preguntadas[r]) or (
                not suelto and any(f.get("origen") == "captura" for f in suyas)
            ):
                ensenadas[f"pregunta:{r}"] = {"id": f"pregunta:{r}", "origen": "captura"}
            en_cartas |= en_su_pregunta
            for f in suyas:
                # Copias antiguas solo las hay de `imaginar`: con `opcion_de` es otra decisión, que
                # puede volver a enseñar la de antes junto a una nueva
                de_antes = huellas and not f.get("opcion_de")
                if f.get("grupo") and (
                    f["id"] in opciones or (de_antes and _huella(f["id"], ficha_de) in huellas)
                ):
                    en_preguntas.add(f["grupo"])
                vid = f["id"]
                if suelto or f.get("grupo"):
                    ensenadas.pop(vid, None)  # vuelta a enseñar, cuenta desde ahora
                    ensenadas[vid] = f
                    if vid not in en_su_pregunta:
                        en_cartas.discard(vid)  # enseñada otra vez después de contestar
                    todas[vid], de_run[vid] = f, r
                    hora[vid] = _hora_del_turno(d, desde)
                    de_marcha[vid] = "ensenado" in d
                    if de_antes and _huella(vid, ficha_de) in huellas:
                        en_cartas.add(vid)
                else:
                    todas.pop(vid, None)  # ahora va dentro de su pregunta
        # Elegida una (o contestado el grupo con palabras), las demás no piden nada
        resueltos = {
            f["grupo"]
            for f in todas.values()
            if f.get("grupo") and juzgados.get(f["id"]) in ("esta", "ajustar")
        } | en_preguntas
        if any(f.get("grupo") for f in todas.values()):
            # De todos los runs: con el turno en marcha, el que contesta aún no es el último
            suyos = store.query("runs", [("session", "==", doc["id"])], sin=("steps",))
            resueltos |= {str(d["data"]["respondeA"]) for d in suyos if d["data"].get("respondeA")}
        quedan = Counter(f.get("grupo") for f in todas.values() if f["id"] not in juzgados)
        vigentes = {f["id"] for f in sin_conceptos_superados(list(ensenadas.values()))}
        # Solo entre las que siguen vigentes: una que ya no sale no puede sustituir a otra
        vigentes -= versiones_viejas([f for f in ensenadas.values() if f["id"] in vigentes], de_run)
        fichas = [
            f for f in todas.values() if f.get("grupo") not in resueltos and f["id"] in vigentes
        ]
        if isinstance(s.get("task"), str) and any(f.get("origen") == "generada" for f in fichas):
            tarea = store.get("tasks", s["task"])
            # La hora en que empezó el turno: el que entrega acaba después de `deliverable.at`.
            empezo = run.get("createdAt") or desde
            if tarea and ya_construida(tarea["data"], empezo, ficha_de):
                fichas = [f for f in fichas if f.get("origen") != "generada"]
        for f in fichas:
            vid = f["id"]
            if f.get("para") == "prueba" or (not f.get("grupo") and vid in en_cartas):
                continue
            # Con alguna descartada en el chat, la elección sigue entera: cada una con su letra
            if vid in juzgados and quedan[f.get("grupo")] < 2:
                continue
            if vid in juzgados and not f.get("grupo"):
                continue
            if f.get("opcion_de") and de_marcha.get(vid):
                continue  # las alternativas llegan de una en una: se elige con todas a la vista
            # La primera página de un PDF no viaja en el paso: la sabe el almacén.
            meta = (ficha_de(vid) if ficha_de and f["clase"] == "pdf" else None) or {}
            carta: VisualPorJuzgar = {
                "id": vid,
                "session": doc["id"],
                "run": de_run[vid],
                "scope": str(s.get("scope") or ""),
                "title": str(s.get("title") or doc["id"]),
                "since": hora[vid],
                "clase": f["clase"],
                "url": f.get("url") if f["clase"] == "url" else None,
                "vista": bool(meta.get("vista")),
                "nombre": str(meta.get("nombre") or ""),
                "titulo": str(f.get("titulo") or ""),
                "nota": str(f.get("nota") or ""),
                "origen": f.get("origen") if isinstance(f.get("origen"), str) else None,
                "modelo": f.get("modelo") if isinstance(f.get("modelo"), str) else None,
                "recorrido": f.get("recorrido"),
                "task": str(s["task"]) if isinstance(s.get("task"), str) else None,
                "key": f"v:{vid}",
            }
            if f.get("grupo"):
                carta["grupo"], carta["decision"] = f["grupo"], f["decision"]
                carta["opcion"] = f["opcion"]
            out.append(carta)
    out.sort(key=lambda v: v["since"], reverse=True)
    return _sin_superadas(store, out, veredictos, de_proyecto, ficha_de)


def _nombre_de(titulo: Any) -> str:
    return " ".join(str(titulo or "").casefold().split())


def _sin_superadas(
    store: Store,
    out: list[VisualPorJuzgar],
    veredictos: list[Doc],
    de_proyecto: dict[str, str],
    ficha_de: Callable[[str], dict[str, Any] | None] | None,
) -> list[VisualPorJuzgar]:
    """Entre conversaciones: lo que otra de su proyecto enseñó después con el mismo título, origen y
    clase lo deja atrás, también si esa ya se juzgó (si no, al valorar una salía la copia vieja en
    su sitio). Cuenta cuándo se enseñó lo juzgado, no cuándo se contestó. Y lo mismo, byte a byte,
    que algo ya juzgado sin pedir cambios no vuelve, ni deja atrás a nada. Como dentro de una
    conversación, una sola no sustituye a dos del mismo turno: no se sabe a cuál. Sin proyecto, dos
    conversaciones no tienen que ver. `out`, las más nuevas primero. Las alternativas de una
    elección no se tocan."""
    juzgado: dict[tuple[str, str, Any], list[tuple[str, str, str]]] = {}
    vistas: set[str] = set()
    for d in veredictos:
        v = d["data"]
        if v.get("huella") and v.get("tipo") != "ajustar":
            vistas.add(str(v["huella"]))
        sid = str(v.get("session") or "")
        nombre = _nombre_de(v.get("titulo"))
        if sid in de_proyecto and nombre:
            clave = (de_proyecto[sid], nombre, v.get("origen"))
            juzgado.setdefault(clave, []).append((sid, d["id"], str(v.get("at"))))
    turnos: dict[str, list[Doc]] = {}  # solo de las conversaciones que haga falta mirar

    def turnos_de(sid: str) -> list[Doc]:
        if sid not in turnos:
            turnos[sid] = store.query("runs", [("session", "==", sid)])
        return turnos[sid]

    def cuantas(carta: VisualPorJuzgar) -> int:
        """Las que enseñó su turno con su título, origen y clase, juzgadas o no."""
        turno = next((d for d in turnos_de(carta["session"]) if d["id"] == carta["run"]), None)
        return len(_iguales(turno, carta, carta["clase"])) if turno else 1

    duena: dict[tuple[str, str, Any, str], VisualPorJuzgar] = {}
    quedan: list[VisualPorJuzgar] = []
    for carta in out:
        nombre = _nombre_de(carta["titulo"])
        if carta.get("grupo") or not nombre:
            quedan.append(carta)
            continue
        ficha = (ficha_de(carta["id"]) if vistas and ficha_de else None) or {}
        if ficha.get("huella") in vistas:
            continue  # antes de ser la dueña de su título: lo que no sale no tapa
        if not carta["scope"]:
            quedan.append(carta)
            continue
        clave = (carta["scope"], nombre, carta["origen"])
        otra = duena.setdefault((*clave, carta["clase"]), carta)
        if otra["session"] != carta["session"] and cuantas(carta) <= cuantas(otra):
            continue
        superada = False
        for sid, vid, at in juzgado.get(clave, []):
            if sid == carta["session"]:
                continue
            turno, clase, hora = _ensenado_antes(turnos_de(sid), vid, at)
            if not turno or not hora or clase != carta["clase"] or _instante(carta["since"]) > hora:
                continue
            if cuantas(carta) <= max(1, len(_iguales(turno, carta, clase))):
                superada = True
                break
        if not superada:
            quedan.append(carta)
    return quedan


def _iguales(turno: Doc, carta: VisualPorJuzgar, clase: str) -> list[str]:
    """Los ids de lo que enseñó el turno con el título y origen de `carta`, y de esa clase."""
    nombre = _nombre_de(carta["titulo"])
    return [
        f["id"]
        for f in fichas_de_run(turno["id"], turno["data"])
        if f["clase"] == clase
        and f.get("origen") == carta["origen"]
        and _nombre_de(f.get("titulo")) == nombre
        and not f.get("grupo")
        and f.get("para") != "prueba"
    ]


def _ensenado_antes(
    turnos: list[Doc], vid: str, at: str
) -> tuple[Doc | None, str, datetime | None]:
    """El turno que enseñó `vid` por última vez, empezado antes de `at` (su veredicto), con su clase
    y cuándo. Sin encontrarlo no se sabe, y entonces no deja atrás nada."""
    turno, clase, hora = None, "", None
    for d in turnos:
        ficha = next((f for f in fichas_de_run(d["id"], d["data"]) if f["id"] == vid), None)
        if ficha is None:
            continue
        try:
            suya = _instante(_hora_del_turno(d["data"], ""))
            if (empezo := d["data"].get("createdAt")) and _instante(str(empezo)) > _instante(at):
                continue
        except ValueError:
            continue
        if hora is None or suya > hora:
            turno, clase, hora = d, str(ficha["clase"]), suya
    return turno, clase, hora


def imagen_suelta(store: Store, sesion: dict[str, Any], vid: str) -> bool:
    """¿La conversación espera algo y la imagen `vid` no es de una de sus preguntas?"""
    pend = sesion.get("preguntaPendiente")
    ids = ids_pendientes(pend)
    for i in ids:
        rid = origen_de(pend, i)[0]
        run = run_de_bandeja(store, rid) or {}
        if _pregunta_algo(run) and any(f["id"] == vid for f in fichas_de_run(rid, run)):
            return False
    return bool(ids)


def texto_veredicto(
    tipo: str,
    titulo: str,
    origen: str | None,
    comentario: str,
    modelo: str | None = None,
    vid: str | None = None,
    clase: str = "imagen",
) -> str:
    """El mensaje que recibe la conversación cuando el usuario juzga un visual: dice cuál
    (con su id, porque los títulos se repiten al iterar), de dónde sale y qué hacer con ella según
    eso, para que Claude siga sin preguntar otra vez."""
    de = i18n.t(
        {
            "generada": "generada por un modelo de imagen",
            "captura": "una captura de pantalla",
            "dibujo": "un dibujo hecho con código",
        }.get(origen or "", "una imagen")
    )
    if origen == "generada" and modelo:
        de += f" ({modelo})"
    quien = f" (visual {vid})" if vid else ""
    if clase == "imagen":
        sobre = i18n.t("Veredicto del usuario sobre la imagen «{0}»{1}, {2}:").format(
            titulo, quien, de
        )
    else:
        que = i18n.t(NOMBRE_CLASE.get(clase, clase))
        sobre = i18n.t("Veredicto del usuario sobre el {0} «{1}»{2}:").format(que, titulo, quien)
    extra = f" {comentario.rstrip('.')}." if comentario else ""
    if tipo == "esta":
        return i18n.t("{0} ESTA. Es la dirección elegida; sigue desde ella.{1}").format(
            sobre, extra
        )
    if tipo == "ajustar":
        como = {
            "generada": "Corrígela editando sobre ella (en `imaginar`, su ruta en `referencias`)",
            "captura": "Cambia lo que se ve en el producto, captúrala de nuevo (no la retoques)",
            "dibujo": "Cambia el código que la dibuja y renderízala de nuevo",
        }.get(origen or "", "Corrígela")
        como = i18n.t(como)
        if clase != "imagen":
            return i18n.t("{0} AJUSTAR.{1} Corrígelo y vuelve a enseñármelo.").format(sobre, extra)
        return i18n.t("{0} AJUSTAR.{1} {2} y vuelve a enseñármela.").format(sobre, extra, como)
    return i18n.t("{0} DESCARTAR. No va por aquí; propón otra dirección.{1}").format(sobre, extra)


def _con_imagen(preguntas: Any) -> bool:
    return any(
        isinstance(o, dict) and "imagen" in o
        for q in (preguntas if isinstance(preguntas, list) else [])
        if isinstance(q, dict)
        for o in q.get("options") or []
    )


_REGISTRO: Registro | None = None


def registro_defecto(registro: Registro | None) -> None:
    """El registro que usa `items` cuando quien lo llama no da uno (el push, la voz): así sus
    ganchos (`editar_bandeja`, `bandeja`) también valen ahí. `None` lo quita."""
    global _REGISTRO
    _REGISTRO = registro


def items(
    store: Store,
    scope: str | None,
    ahora: datetime,
    ficha_de: Callable[[str], dict[str, Any] | None] | None = None,
    registro: Registro | None = None,
) -> dict[str, Any]:
    """Lo que espera al usuario; las extensiones añaden sus elementos (`Extension.bandeja`).
    `ficha_de` da la ficha pública de un visual por su id; sin él, las preguntas de
    tarea no llevan visuales. Sin `registro` usa el de `registro_defecto`, pero solo para
    `editar_bandeja`: el push y la voz no calculan los items de las extensiones."""
    propios = registro is not None  # solo con registro explícito se piden los items de extensión
    registro = registro if propios else _REGISTRO
    preguntas: list[Item] = []
    acciones: list[Item] = []
    pospuestas: list[Item] = []
    en_marcha: list[Item] = []
    tareas = {d["id"]: d for d in store.list("tasks")}
    for doc in tareas.values():
        t = doc["data"]
        if scope and t.get("scope") != scope:
            continue
        q = t.get("question") or {}
        es_pregunta = (
            t.get("status") == "blocked-question" and q.get("to") == "yo" and not q.get("answer")
        )
        es_accion = (
            t.get("owner") == "yo"
            # Un recordatorio tiene su carta en el Feed. Con los del paquete, pasa por aquí cuando
            # le toca (de ahí salen sus pospuestas); con los de otra extensión, nunca.
            and (
                t.get("kind") != KIND_RECORDATORIO
                or (piezas.activas(store) and recordatorios.llegado(t, ahora))
            )
            and t.get("status") in ("frontier", "pending", "running")
            and not t.get("later")
        )
        if (es_pregunta or es_accion) and _pospuesta(t, ahora):
            pospuestas.append(_item(doc))
        elif es_pregunta:
            it = _item(doc, ficha_de)
            cuelgan = _colgadas(
                list(tareas.values()), doc["id"]
            )  # lo cuenta el código desde el tablero
            it["colgadas"], it["colgadasTotal"] = cuelgan[:COLGADAS_MAX], len(cuelgan)
            preguntas.append(it)
        elif es_accion:
            acciones.append(_item(doc))
    vistas: set[str] = set()
    sesiones = {d["id"]: d["data"] for d in store.list("sessions")}
    for run in store.query("runs", [("status", "in", ["queued", "running"])], sin=("steps",)):
        creado = run["data"].get("createdAt")
        if creado and ahora - _instante(str(creado)) > EN_MARCHA_VENTANA:
            continue
        task_id = (sesiones.get(str(run["data"].get("session"))) or {}).get("task")
        tarea = tareas.get(str(task_id)) if task_id else None
        if tarea and task_id not in vistas and (not scope or tarea["data"].get("scope") == scope):
            vistas.add(str(task_id))
            en_marcha.append(_item(tarea))
    # Tarea → conversación que espera la respuesta del usuario: la pastilla «Esperando tu
    # respuesta» del tablero. La misma regla que el triaje y el lanzador.
    esperando = {
        tid: {"session": e.session, "desde": e.desde, "dias": _dias(e.desde, ahora)}
        for tid, e in esperando_del_store(store).items()
        if tid in tareas and (not scope or tareas[tid]["data"].get("scope") == scope)
    }
    apartadas = {d["id"]: d["data"] for d in store.list(MAZO)}
    pospuestas_mazo: list[dict[str, Any]] = []

    def del_mazo(it: Any, tipo: str, titulo: str) -> bool:
        """¿Sigue en el mazo? Lo descartado no vuelve; lo pospuesto va a su lista hasta su hora."""
        estado = apartadas.get(it["key"])
        apartada = _apartada(estado, ahora)
        if apartada == "pospuesta" and estado:
            pospuestas_mazo.append(
                {
                    "key": it["key"],
                    "tipo": tipo,
                    "id": it["id"],
                    "title": titulo,
                    "scope": it["scope"],
                    "hasta": estado["hasta"],
                    "session": it.get("session"),
                    "descarte": it.get("descarte"),
                }
            )
        return apartada is None

    from bandeja import juntar  # aquí: importa medio núcleo

    # Lo que va dentro de una prueba conjunta no se repite, tampoco sin registro (la voz, el MCP)
    juntadas = juntar.ocultas(store)
    preguntas = [
        i
        for i in preguntas
        if i["key"] not in juntadas and _apartada(apartadas.get(i["key"]), ahora) is None
    ]
    for i in preguntas:
        i["calidad"] = calidad_tarea(i)
    pospuestas = [i for i in pospuestas if _apartada(apartadas.get(i["key"]), ahora) is None]
    por_juzgar, elecciones = repartir_opciones(
        ensenado_por_juzgar(store, scope, ahora, ficha_de), ahora
    )
    # Las de elegir una imagen, primero, como en `preguntas_chat`
    chat = [
        p
        for p in (*elecciones, *preguntas_chat(store, scope, ahora, ficha_de))
        if del_mazo(p, "chat", p["title"])
    ]
    veredictos = {d["id"]: str(d["data"].get("tipo")) for d in store.list("veredictos")}
    # Sin las que ya salen en una pregunta (también de otra conversación), y el tope al final: lo
    # apartado no quita sitio
    fuera = proyectos.quitados_del_tablero(store)
    from bandeja import orden_proyectos  # aquí: importa este módulo

    apagado = orden_proyectos.sin_tokens(store)
    en_chat = {
        o["id"]
        for p in chat
        # Su pregunta no se ve: no tapa la imagen de otro proyecto
        if p["scope"] not in fuera and not apagado(p["scope"])
        for o in _imagenes_de_preguntas(p["questions"])
    }
    from bandeja import resultados  # aquí: importa medio núcleo

    # Ni las de una carta «Resultado»: una entrega se contesta una sola vez
    en_carta = en_chat
    if propios or ficha_de:  # la llamada no lee los «Resultado»: ahí la imagen es lo único que hay
        candidatas = {v["id"] for v in por_juzgar}
        en_carta |= resultados.imagenes_en_resultado(store, ficha_de, candidatas, scope, fuera)
    imagenes = [
        v
        for v in por_juzgar
        if v["id"] not in en_carta and del_mazo(v, "imagen", v["titulo"] or v["title"])
    ][:POR_JUZGAR_MAX]
    vistas = {v["id"] for v in imagenes} | set(veredictos)
    vistas |= {v["id"] for v in por_juzgar if v["key"] in apartadas}
    for c in chat:
        if c["bloqueoPc"]:  # una imagen con su propia carta, o ya juzgada, no se repite en esta
            c["visuales"] = [v for v in c["visuales"] if v["id"] not in vistas]
    out: dict[str, Any] = {
        "preguntas": sorted(preguntas, key=lambda i: i["since"]),  # la más antigua, primero
        "preguntas_chat": chat,
        "visuales_por_juzgar": imagenes,
        "pospuestas_mazo": sorted(pospuestas_mazo, key=lambda p: p["hasta"]),
        "veredictos": veredictos,
        "esperando": esperando,
        "acciones_tuyas": sorted(acciones, key=lambda i: i["id"]),
        "pospuestas": sorted(pospuestas, key=lambda i: i["id"]),
        "en_marcha": sorted(en_marcha, key=lambda i: i["id"]),
    }
    # Lo de un proyecto quitado espera con él: no se puede contestar hasta que se recupera.
    if registro and propios:
        out = {**out, **registro.items_bandeja(store, scope, ahora)}
    # Antes de editar: el editor no redacta lo que no se va a ver
    out = sin_apagados(store, sin_lo_de(out, fuera))
    if not registro:
        return out
    return sin_apagados(store, sin_lo_de(registro.editar_bandeja(store, out, ahora), fuera))


def sin_apagados(store: Store, items: dict[str, Any]) -> dict[str, Any]:
    """Las cartas del Feed sin las de los proyectos sin tokens (`orden_proyectos.sin_tokens`). Solo
    dejan de verse: nada se borra ni se contesta, y vuelven al darles tokens. Las demás listas
    (lo que está en marcha, lo pospuesto) no son el Feed y no cambian."""
    from bandeja import avisos_feed, orden_proyectos  # aquí: los dos importan este módulo

    apagado = orden_proyectos.sin_tokens(store)
    return items | {
        clave: [
            i for i in valor if not (isinstance(i, dict) and apagado(str(i.get("scope") or "")))
        ]
        for clave, valor in items.items()
        if clave in avisos_feed.CLAVES and isinstance(valor, list)
    }


def sin_lo_de(items: dict[str, Any], fuera: set[str]) -> dict[str, Any]:
    """Las listas de la bandeja, las del núcleo y las de las extensiones, sin lo de `fuera`."""
    if not fuera:
        return items
    return {
        clave: [i for i in valor if not (isinstance(i, dict) and str(i.get("scope")) in fuera)]
        if isinstance(valor, list)
        else valor
        for clave, valor in items.items()
    }


def _sesion_de(store: Store, task_id: str) -> str | None:
    propias = [d for d in store.list("sessions") if d["data"].get("task") == task_id]
    if not propias:
        return None
    return max(propias, key=lambda d: str(d["data"].get("createdAt") or ""))["id"]


# Lo que se dice a Claude sobre cómo leer y escribir el tablero; una extensión lo cambia
# (`Extension.prompt_tarea`) si sus sesiones usan otra herramienta o una skill propia.
NOTA_TABLERO = "Lee y escribe el tablero solo con `bandeja tablero`."


def _owner_que_ejecuta(t: dict[str, Any], owner_de: Callable[[str], str]) -> str:
    """Quien trabaja la tarea: su dueño o, si es del usuario (`yo`), quien abre los chats del
    proyecto (`Config.owner_chat`)."""
    owner = str(t.get("owner") or "yo")
    return owner_de(str(t.get("scope"))) if owner == "yo" else owner


async def _contestar(
    store: Store,
    runner: RunnerLike,
    task_id: str,
    *,
    if_version: int,
    answer: str,
    delegated: bool,
    ahora: datetime,
    owner_de: Callable[[str], str],
    nota: str,
    adjuntos: list[dict[str, Any]] | None = None,
    by: str = "yo",
    resumen: str | None = None,
    boton: bool = False,
) -> str:
    doc = store.get("tasks", task_id)
    if doc is None:
        raise KeyError(task_id)
    if doc["version"] != if_version:  # otro escribió antes: conflicto, no «pregunta cerrada»
        raise VersionConflict("tasks", task_id, doc["version"])
    t = doc["data"]
    q = dict(t.get("question") or {})
    if not q:
        raise ValueError(i18n.t("{0} no tiene pregunta").format(task_id))
    if t.get("status") != "blocked-question" or q.get("answer"):
        raise ValueError(i18n.t("{0} no tiene una pregunta abierta").format(task_id))
    cfg = getattr(runner, "cfg", None)  # antes de escribir: si no, quedaría en marcha sin nadie
    if cfg is not None and cfg.quitado(t.get("scope")):
        raise ValueError(i18n.t(proyectos.QUITADO))
    # La sesión se resuelve ANTES de escribir: si falla (scope desconocido), la pregunta sigue ahí.
    sid = _sesion_de(store, task_id)
    if sid is None:
        try:
            sid = runner.new_session(
                str(t.get("scope")),
                str(t.get("title") or task_id),
                task_id,
                _owner_que_ejecuta(t, owner_de),
            )
        except KeyError as exc:  # proyecto sin carpeta en la config: error de configuración
            raise ValueError(i18n.t("proyecto sin configurar: {0}").format(t.get("scope"))) from exc
    sesion = store.get("sessions", sid)
    # La conversación puede ser de otro proyecto que la tarea, si esta se movió.
    if cfg is not None and sesion and cfg.quitado(sesion["data"].get("scope")):
        raise ValueError(i18n.t(proyectos.QUITADO))
    # Sin arrancar (recién creada, o huérfana de un intento anterior): lleva el contexto.
    nueva = not (sesion and sesion["data"].get("started"))
    at = _iso(ahora)
    q.update({"answer": answer, "answeredAt": at})
    if delegated:
        q["delegated"] = True
    if by != "yo":  # quien contesta no es el usuario (el editor del mazo): no cuenta como suya
        q["por"] = by
    if adjuntos:  # las imágenes de «Otro» viajan con la respuesta (sin rutas del PC)
        q["adjuntos"] = [Adjuntos.publico(a) for a in adjuntos]
    cambios: dict[str, Any] = {
        "question": q,
        "qlog": [*(t.get("qlog") or []), dict(q)],
        "status": "running",
        # La siguiente pregunta de la tarea no nace pospuesta.
        "snoozeUntil": {"__delete__": True},
        "timeline": anadir(t.get("timeline"), entrada(at, "running", by)),
        "updatedAt": at,
        "lastAction": {
            "at": at,
            "by": by,
            "summary": resumen or i18n.t("Respondida desde la bandeja"),
        },
    }
    # La pregunta de un tope de las tareas automáticas: contestarla deja la tarea para el usuario
    # (no hay más intentos sin que la vuelva a dar) y abre una cuenta nueva.
    de_tope = by == "yo" and es_de_tope(q)
    if de_tope:
        cambios["owner"] = "yo"
    store.update("tasks", task_id, cambios, if_version)  # VersionConflict: no se lanza nada
    if de_tope and (marcada := store.get("sessions", sid)):
        store.update("sessions", sid, {"topeContestado": at}, marcada["version"])
    prompt = i18n.t("El usuario respondió a {0} de {1}: «{2}». {3}").format(
        q.get("id", i18n.t("la pregunta")), task_id, answer, i18n.t(nota)
    )
    if nueva:
        contexto = "\n".join(str(x) for x in (t.get("desc"), t.get("prompt")) if x)
        cabecera = i18n.t("Contexto de la tarea {0} ({1}):").format(task_id, t.get("title"))
        prompt = f"{cabecera}\n{contexto}\n\n{prompt}"
    visible = i18n.t("Tú decides") if delegated else i18n.t("Respuesta: {0}").format(answer)
    # Un `origen` lo deja fuera del `claude` en marcha: solo los mensajes del usuario entran.
    extra: dict[str, Any] = {} if by == "yo" else {"origen": by}
    if adjuntos:
        extra["adjuntos"] = adjuntos
    rid = await runner.start(sid, prompt, display=visible, **extra)
    # Para las tareas automáticas: contestar un tope, o con un botón, no es la persona tomando la
    # conversación (`automaticas.runs_automaticos`).
    continua = "tope" if de_tope else "boton" if boton or delegated or by != "yo" else None
    if continua and (run := store.get("runs", rid)):
        store.update("runs", rid, {"continua": continua}, run["version"])
    return rid


async def _cancelar_contestando(
    store: Store,
    runner: RunnerLike,
    task_id: str,
    *,
    if_version: int,
    answer: str,
    motivo: str,
    ahora: datetime,
    adjuntos: list[dict[str, Any]] | None,
) -> None:
    """«Cancelar la tarea» en la pregunta de un tope: la cancela la app, como el botón de la ficha.
    Antes se le pedía a una conversación de Claude y, si no lo hacía, la tarea seguía abierta."""
    registro = _REGISTRO
    await cancelar.cancelar(
        store,
        runner,
        task_id,
        ahora,
        if_version=if_version,
        motivo=motivo,
        parar_scope=pausas.parar_scope_systemd if getattr(runner, "systemd", False) else None,
        nombre=registro.directo().yo if registro else None,
        reglas=registro.al_cancelar() if registro else cancelar.REGLAS,
    )
    at = _iso(ahora)

    def apuntar(t: dict[str, Any]) -> dict[str, Any]:
        q = {**(t.get("question") or {}), "answer": answer, "answeredAt": at}
        if adjuntos:
            q["adjuntos"] = [Adjuntos.publico(a) for a in adjuntos]
        return {
            "question": q,
            "qlog": [*(t.get("qlog") or []), dict(q)],
            # Si la reabre, vuelve a la cola a su nombre: ni la pregunta ya contestada ni otro
            # intento automático sin que la vuelva a dar.
            "owner": "yo",
            "cancelada": {**(t.get("cancelada") or {}), "antes": "frontier"},
            "snoozeUntil": {DELETE: True},  # su siguiente pregunta no nace pospuesta
        }

    cancelar.escribir(store, task_id, apuntar, at)
    sid = _sesion_de(store, task_id)
    if sid and (sesion := store.get("sessions", sid)):  # abre una cuenta nueva de intentos
        store.update("sessions", sid, {"topeContestado": at}, sesion["version"])


async def responder(
    store: Store,
    runner: RunnerLike,
    task_id: str,
    *,
    if_version: int,
    option: int | None,
    texto: str | None,
    ahora: datetime,
    owner_de: Callable[[str], str] = lambda scope: scope,
    nota: str = NOTA_TABLERO,
    adjuntos: list[dict[str, Any]] | None = None,
    by: str = "yo",
    resumen: str | None = None,
) -> str | None:
    """Contesta y retoma la conversación de la tarea: devuelve su run. None si no hace falta
    ninguna, porque la respuesta era cancelarla y ya está cancelada."""
    doc = store.get("tasks", task_id)
    if doc is None:
        raise KeyError(task_id)
    for a in adjuntos or []:  # la respuesta lleva imágenes; otros archivos, al chat de la tarea
        if a.get("tipo") not in IMAGENES:
            raise ValueError(
                i18n.t("solo imágenes (png, jpeg, gif o webp): {0}").format(a.get("nombre"))
            )
    options = [str(o) for o in (doc["data"].get("question") or {}).get("options") or []]
    partes = []
    if option is not None:
        if not 0 <= option < len(options):
            raise ValueError(i18n.t("opción fuera de rango: {0}").format(option))
        partes.append(options[option])
    if texto and texto.strip():
        partes.append(texto.strip())
    if not partes and adjuntos:
        partes.append(i18n.t("(solo adjuntos)"))
    if not partes:
        raise ValueError(i18n.t("hace falta una opción o un texto"))
    q = doc["data"].get("question") or {}
    if (
        by == "yo"
        and option is not None
        and es_de_tope(q)
        and options[option] in i18n.variantes("Cancelar la tarea")
        and doc["data"].get("status") == "blocked-question"
        and not q.get("answer")
    ):
        await _cancelar_contestando(
            store,
            runner,
            task_id,
            if_version=if_version,
            answer=" · ".join(partes),
            motivo=(texto or "").strip(),
            ahora=ahora,
            adjuntos=adjuntos,
        )
        return None
    return await _contestar(
        store,
        runner,
        task_id,
        if_version=if_version,
        answer=" · ".join(partes),
        delegated=False,
        ahora=ahora,
        owner_de=owner_de,
        nota=nota,
        adjuntos=adjuntos,
        by=by,
        resumen=resumen,
        boton=option is not None,
    )


async def tu_decides(
    store: Store,
    runner: RunnerLike,
    task_id: str,
    *,
    if_version: int,
    ahora: datetime,
    owner_de: Callable[[str], str] = lambda scope: scope,
    nota: str = NOTA_TABLERO,
) -> str:
    return await _contestar(
        store,
        runner,
        task_id,
        if_version=if_version,
        answer=i18n.t(DELEGADA),
        delegated=True,
        ahora=ahora,
        owner_de=owner_de,
        nota=nota,
    )


async def hablar(
    store: Store,
    runner: RunnerLike,
    task_id: str,
    texto: str,
    adjuntos: list[dict[str, Any]] | None = None,
    *,
    owner_de: Callable[[str], str] = lambda scope: scope,
    nota: str = NOTA_TABLERO,
    model: str | None = None,
) -> tuple[str, str]:
    """«Hablar de esta tarea»: retoma la sesión de la tarea o, si no hay, abre la suya, con su
    dueño y su contexto. Responder luego en la bandeja retoma esa misma sesión.
    `model`: el modelo de la sesión nueva (la voz abre con Haiku, más rápido); una sesión
    que ya existe conserva el suyo.
    """
    doc = store.get("tasks", task_id)
    if doc is None:
        raise KeyError(task_id)
    t = doc["data"]
    titulo = str(t.get("title") or task_id)
    sid = _sesion_de(store, task_id)  # un doble toque no deja dos sesiones para la misma tarea
    if sid is None:
        try:
            sid = runner.new_session(
                str(t.get("scope")),
                f"{task_id} · {titulo}"[:60],
                task_id,
                _owner_que_ejecuta(t, owner_de),
                model=model,
            )
        except KeyError as exc:
            raise ValueError(i18n.t("proyecto sin configurar: {0}").format(t.get("scope"))) from exc
    sesion = store.get("sessions", sid)
    if sesion and sesion["data"].get("started"):  # ya conoce la tarea: basta con el mensaje
        return sid, await runner.start(sid, texto, display=texto, adjuntos=adjuntos)
    q = t.get("question") or {}
    partes = [str(x) for x in (t.get("desc"), t.get("prompt")) if x]
    if q.get("text") and not q.get("answer"):
        partes.append(
            i18n.t("Pregunta abierta {0} para {1}: {2}").format(
                q.get("id", ""), q.get("to", "?"), q["text"]
            )
        )
    mensaje = f"«{texto}»" if texto else i18n.t("(solo adjuntos)")
    cabecera = i18n.t("Contexto de la tarea {0} ({1}):").format(task_id, titulo)
    pide = i18n.t("El usuario te escribe desde la bandeja sobre esta tarea: {0}. {1}").format(
        mensaje, i18n.t(nota)
    )
    prompt = f"{cabecera}\n" + "\n".join(partes) + f"\n\n{pide}"
    return sid, await runner.start(sid, prompt, display=texto, adjuntos=adjuntos)


def posponer(
    store: Store, task_id: str, *, if_version: int, hasta: datetime | None, ahora: datetime
) -> Doc:
    """`hasta` None: deja de estar pospuesta (el «deshaz»). Una fecha, solo futura."""
    if hasta is not None and (hasta <= ahora or hasta - ahora > POSPUESTA_MAX):
        raise ValueError(i18n.t("la hora tiene que ser futura y dentro de un año"))
    at = _iso(ahora)
    return store.update(
        "tasks",
        task_id,
        {
            "snoozeUntil": {"__delete__": True} if hasta is None else _iso(hasta),
            "updatedAt": at,
            "lastAction": {
                "at": at,
                "by": "yo",
                "summary": i18n.t("Ya no está pospuesta")
                if hasta is None
                else i18n.t("Pospuesta hasta {0}").format(_iso(hasta)),
            },
        },
        if_version,
    )


def algun_dia(store: Store, task_id: str, *, if_version: int, ahora: datetime) -> Doc:
    at = _iso(ahora)
    return store.update(
        "tasks",
        task_id,
        {
            "later": True,
            "updatedAt": at,
            "lastAction": {
                "at": at,
                "by": "yo",
                "summary": i18n.t("Algún día (sale de la bandeja)"),
            },
        },
        if_version,
    )
