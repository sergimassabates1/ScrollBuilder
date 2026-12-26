"""Eventos del store para la voz de la llamada.

`GET /api/llamada/live/eventos-store?llamada=<id>&desde=<seq>` devuelve lo que ha pasado en la
Bandeja desde la última vez que se preguntó, para que la voz se entere sin que la persona pregunte:

- `tarjeta_nueva`: una tarjeta nueva en el Mazo (las del paquete y las que una extensión anuncia
  con `AporteLlamada.eventos`, p. ej. la carta «Resultado» de un encargo);
- `pregunta_agente`: un agente pregunta algo y espera a la persona (pregunta de tarea o de
  conversación);
- `encargo_terminado` y `encargo_fallado`: un encargo por voz (lo que `es_encargo` reconoce: por
  defecto, una tarea con el `source` de la llamada) termina o falla;
- `conversacion_actividad`, `conversacion_respondio` y `conversacion_fallo`: lo que hace
  una conversación que la voz abrió o creó en esta llamada («está buscando en la web», «ya ha
  respondido», «ha fallado»), para que la persona pueda irse a otra pantalla mientras piensa y la
  voz se lo cuente igual. Solo se sigue lo que la llamada abrió (`seguir`); de la actividad sale el
  nombre de la herramienta traducido a una frase («buscando en la web»), nunca su entrada ni el
  texto.

Reutiliza el cursor de cambios del store (`changes_since`, el de `/api/cambios`): sin cambios
desde `desde`, la respuesta sale sin leer ninguna tarea. Con cambios, se compara el Mazo y los
encargos con lo que ya se conocía de esa llamada (en memoria; la primera petición es la foto de
partida y no devuelve eventos). Si el núcleo se reinicia a mitad de llamada, la siguiente petición
vuelve a ser una foto de partida: no se repite nada, pero lo ocurrido en ese hueco no se avisa.

Solo salen id, tipo, título (recortado y sin saltos de línea) y proyecto: nada de datos de
terceros ni del contenido de los mensajes. Tope por respuesta: `EVENTOS_MAX`.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from bandeja import i18n
from bandeja.llamada.ganchos import FUENTE_VOZ_POR_DEFECTO
from bandeja.store import Store

TIPOS = (
    "tarjeta_nueva",
    "pregunta_agente",
    "encargo_terminado",
    "encargo_fallado",
    "conversacion_actividad",
    "conversacion_respondio",
    "conversacion_fallo",
)
ACTIVIDAD_MIN_S = 8  # entre dos avisos de actividad de la misma conversación
SEGUIDAS_MAX = 6  # conversaciones que se siguen a la vez en una llamada
# Lo que hace una herramienta de Claude Code, dicho por voz. Las que no están no se cuentan.
ACTIVIDADES = {
    "WebSearch": "buscando en la web",
    "WebFetch": "leyendo una página web",
    "Read": "leyendo archivos",
    "Grep": "buscando en el código",
    "Glob": "buscando en el código",
    "Bash": "ejecutando un comando",
    "Edit": "escribiendo cambios",
    "Write": "escribiendo cambios",
    "NotebookEdit": "escribiendo cambios",
    "Agent": "pidiendo ayuda a otro agente",
    "Task": "pidiendo ayuda a otro agente",
    "Skill": "aplicando un método",
}
EVENTOS_MAX = 8  # por respuesta: la voz solo agrupa unos pocos en una frase
TITULO_MAX = 90
LLAMADAS_MAX = 16  # llamadas que se recuerdan a la vez (la memoria es de este proceso)
MIN_ENTRE_LECTURAS_S = 1.5  # el Mazo no se recalcula más a menudo, aunque lleguen más peticiones
# Escrituras que hace la propia llamada o que no cambian lo que la voz puede contar: no cuentan
# como «ha pasado algo» (la llamada escribe su documento cada 2 s).
IGNORADAS = frozenset({"llamadas", "mejoras_llamada", "decisor_traza", "decisor_preferencias"})
_ULTIMO = 1 << 62  # `changes_since` con esto solo devuelve el último seq


@dataclass
class _Memoria:
    """Lo que se sabía de la Bandeja en la última lectura de una llamada."""

    cartas: set[str] = field(default_factory=set)
    encargos: dict[str, str] = field(default_factory=dict)  # tarea -> estado
    visto_a: float = 0.0  # reloj monótono de la última lectura completa


@dataclass
class _Seguida:
    """Una conversación que la llamada sigue: lo último que se dijo de ella."""

    titulo: str
    trabajando: bool
    paso: str = ""  # la última actividad avisada
    avisado_a: float = -1e9  # reloj monótono del último aviso de actividad


EsEncargo = Callable[[Mapping[str, Any]], bool]
# Las tarjetas que una extensión pone en el Mazo ahora (`AporteLlamada.eventos`, ya con el núcleo
# atado): `{key, titulo, proyecto}` y, si es la entrega de un encargo, `tarea` (el id).
Avisos = Callable[[datetime], Sequence[Mapping[str, Any]]]


def es_encargo_por_defecto(fuente: str = FUENTE_VOZ_POR_DEFECTO) -> EsEncargo:
    """Sin extensión que lo diga, un encargo es una tarea con el `source` de la llamada que no se
    ha cancelado."""

    def es_encargo(tarea: Mapping[str, Any]) -> bool:
        return str(tarea.get("source") or "") == fuente and tarea.get("status") != "cancelled"

    return es_encargo


_LOCK = threading.Lock()
_MEMORIA: OrderedDict[str, _Memoria] = OrderedDict()
_SEGUIDAS: OrderedDict[str, OrderedDict[str, _Seguida]] = OrderedDict()


def olvidar(llamada: str | None = None) -> None:
    """Borra la memoria de una llamada (o de todas, en los tests)."""
    with _LOCK:
        if llamada is None:
            _MEMORIA.clear()
            _SEGUIDAS.clear()
        else:
            _MEMORIA.pop(llamada, None)
            _SEGUIDAS.pop(llamada, None)


def _titulo(valor: Any) -> str:
    t = " ".join(str(valor or "").split())
    return t if len(t) <= TITULO_MAX else t[: TITULO_MAX - 1] + "…"


def _cartas(
    store: Store, ahora: datetime, avisos: Avisos | None = None
) -> dict[str, dict[str, Any]]:
    """Las tarjetas del Mazo ahora: clave -> `{tipo, titulo, proyecto}` (y `tarea`, si una extensión
    dice de qué encargo es la entrega)."""
    from bandeja import mazo_voz  # aquí dentro: el decisor importa el módulo de la llamada

    out: dict[str, dict[str, Any]] = {}
    for c in mazo_voz.cartas(store, ahora):
        pregunta = c.tipo in ("pregunta", "chat")
        out[c.tarjeta.key] = {
            "tipo": "pregunta_agente" if pregunta else "tarjeta_nueva",
            "titulo": _titulo(c.tarjeta.titulo),
            "proyecto": c.tarjeta.proyecto,
        }
    for r in avisos(ahora) if avisos is not None else ():
        out[r["key"]] = {
            "tipo": "tarjeta_nueva",
            "titulo": _titulo(r.get("titulo")),
            "proyecto": r.get("proyecto"),
            **({"tarea": r["tarea"]} if r.get("tarea") else {}),
        }
    return out


def _encargos(store: Store, es_encargo: EsEncargo) -> dict[str, dict[str, Any]]:
    """Los encargos que no son recordatorios (esos los contesta la persona): id -> ficha corta."""
    out: dict[str, dict[str, Any]] = {}
    for d in store.list("tasks"):
        t = d["data"]
        if es_encargo(t) and t.get("kind") != "recordatorio":
            out[d["id"]] = {
                "estado": str(t.get("status") or ""),
                "titulo": _titulo(t.get("title") or d["id"]),
                "proyecto": t.get("scope"),
                # Lo que cierra la propia persona desde su pantalla no se le avisa por voz.
                "por": str((t.get("lastAction") or {}).get("by") or ""),
            }
    return out


def _foto(
    store: Store, ahora: datetime, es_encargo: EsEncargo, avisos: Avisos | None
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    return _cartas(store, ahora, avisos), _encargos(store, es_encargo)


def _recordar(llamada: str) -> _Memoria | None:
    with _LOCK:
        m = _MEMORIA.get(llamada)
        if m is not None:
            _MEMORIA.move_to_end(llamada)
        return m


def _guardar(llamada: str, m: _Memoria) -> None:
    with _LOCK:
        _MEMORIA[llamada] = m
        _MEMORIA.move_to_end(llamada)
        while len(_MEMORIA) > LLAMADAS_MAX:
            _MEMORIA.popitem(last=False)


def eventos_store(
    store: Store,
    llamada: str,
    desde: int | None,
    ahora: datetime,
    *,
    no_preguntar: Collection[str] = (),
    reloj: Callable[[], float] = time.monotonic,
    es_encargo: EsEncargo | None = None,
    avisos: Avisos | None = None,
) -> dict[str, Any]:
    """`{seq, eventos, base}`: lo nuevo desde `desde` (el `seq` que devolvió la vez anterior).

    Sin `desde`, o sin memoria de esa llamada, es la foto de partida (`base: true`, sin eventos).
    `no_preguntar`: tipos de evento que la persona pidió no oír (preferencias del decisor).
    `es_encargo` y `avisos` son lo que aporta la extensión (`AporteLlamada.es_encargo` y
    `.eventos`); sin ellos, solo cuentan las tareas con el `source` por defecto de la voz."""
    es_encargo = es_encargo or es_encargo_por_defecto()
    ultimo, cambios = store.changes_since(_ULTIMO if desde is None else desde)
    memoria = _recordar(llamada)
    if desde is None or memoria is None:
        cartas, tareas = _foto(store, ahora, es_encargo, avisos)
        _guardar(
            llamada,
            _Memoria(set(cartas), {i: f["estado"] for i, f in tareas.items()}, reloj()),
        )
        return {"seq": ultimo, "eventos": [], "base": True}
    if not any(coleccion not in IGNORADAS for coleccion, _ in cambios):
        return {"seq": ultimo, "eventos": [], "base": False}
    if reloj() - memoria.visto_a < MIN_ENTRE_LECTURAS_S:
        # No se avanza el cursor: lo que cambió se lee en la próxima petición.
        return {"seq": desde, "eventos": [], "base": False}
    cartas, tareas = _foto(store, ahora, es_encargo, avisos)
    eventos: list[dict[str, Any]] = []
    entrega_de: dict[str, str] = {}  # id del evento de una carta -> encargo del que es la entrega
    for clave, c in cartas.items():
        if clave not in memoria.cartas:
            if c.get("tarea"):
                entrega_de[f"carta:{clave}"] = c["tarea"]
            eventos.append(
                {
                    "id": f"carta:{clave}",
                    "tipo": c["tipo"],
                    "titulo": c["titulo"],
                    "proyecto": c["proyecto"],
                }
            )
    for ident, f in tareas.items():
        antes = memoria.encargos.get(ident)
        if f["estado"] == antes or f["estado"] not in ("done", "failed") or f["por"] == "yo":
            continue
        eventos.append(
            {
                "id": f"tarea:{ident}:{f['estado']}",
                "tipo": "encargo_terminado" if f["estado"] == "done" else "encargo_fallado",
                "titulo": f["titulo"],
                "proyecto": f["proyecto"],
            }
        )
    # La carta «Resultado» de un encargo que acaba de terminar no es otra noticia: va en la misma.
    terminados = {e["id"].split(":")[1]: e for e in eventos if e["tipo"] == "encargo_terminado"}
    sueltos = []
    for e in eventos:
        tarea = entrega_de.get(e["id"], "")
        if tarea in terminados:
            terminados[tarea]["resultado"] = True
        else:
            sueltos.append(e)
    eventos = sueltos
    memoria.cartas = set(cartas)
    memoria.encargos = {i: f["estado"] for i, f in tareas.items()}
    memoria.visto_a = reloj()
    callar = set(no_preguntar)
    if "encargo_terminado" in callar:  # «no me avises de encargos» incluye los que fallan
        callar.add("encargo_fallado")
    # Lo que se calla por preferencia se da por visto: no vuelve al quitar la preferencia.
    eventos = [e for e in eventos if e["tipo"] not in callar]
    return {"seq": ultimo, "eventos": eventos[:EVENTOS_MAX], "base": False}


# --- conversaciones que la llamada sigue ------------------------------------------------


def trabajando(store: Store, runner: Any, sesion: str) -> bool:
    """¿La conversación tiene un run en marcha o en cola?"""
    if runner is not None and runner.actividad(sesion) is not None:
        return True
    runs = store.query("runs", [("session", "==", sesion)], sin=("steps",))
    return any(r["data"].get("status") in ("queued", "running") for r in runs)


def seguir(
    store: Store,
    runner: Any,
    llamada: str,
    sesion: str,
    titulo: str,
    *,
    trabajando_ya: bool | None = None,
) -> None:
    """La llamada pasa a seguir la conversación: desde ahora se cuenta lo que hace y cuándo acaba.
    `trabajando_ya`: si se acaba de lanzar un run (puede no verse todavía en el store)."""
    estado = trabajando(store, runner, sesion) if trabajando_ya is None else trabajando_ya
    with _LOCK:
        seguidas = _SEGUIDAS.setdefault(llamada, OrderedDict())
        previa = seguidas.pop(sesion, None)
        seguidas[sesion] = _Seguida(
            _titulo(titulo),
            estado or bool(previa and previa.trabajando),
            previa.paso if previa else "",
        )
        while len(seguidas) > SEGUIDAS_MAX:
            seguidas.popitem(last=False)
        _SEGUIDAS.move_to_end(llamada)
        while len(_SEGUIDAS) > LLAMADAS_MAX:
            _SEGUIDAS.popitem(last=False)


def _ultimo_run(store: Store, sesion: str) -> dict[str, Any]:
    runs = [r["data"] for r in store.query("runs", [("session", "==", sesion)], sin=("steps",))]
    return max(runs, key=lambda r: str(r.get("createdAt") or ""), default={})


def eventos_conversaciones(
    store: Store,
    runner: Any,
    llamada: str,
    *,
    reloj: Callable[[], float] = time.monotonic,
) -> list[dict[str, Any]]:
    """Lo nuevo de las conversaciones que sigue la llamada desde la última vez que se preguntó.

    Lee en memoria (`runner.actividad`) y, solo si la conversación acaba de dejar de trabajar, el
    último run en el store: no necesita cambios en el store, porque lo que una conversación hace
    mientras piensa no se escribe hasta que termina."""
    with _LOCK:
        seguidas = list(_SEGUIDAS.get(llamada, {}).items())
    eventos: list[dict[str, Any]] = []
    for sesion, s in seguidas:
        actividad = runner.actividad(sesion) if runner is not None else None
        if actividad is not None:
            s.trabajando = True
            frase = i18n.t(ACTIVIDADES.get(str(actividad.get("herramienta") or ""), ""))
            if frase and frase != s.paso and reloj() - s.avisado_a >= ACTIVIDAD_MIN_S:
                s.paso, s.avisado_a = frase, reloj()
                eventos.append(
                    {
                        "id": f"conv:{sesion}:{actividad.get('pasos')}",
                        "tipo": "conversacion_actividad",
                        "titulo": s.titulo,
                        "detalle": frase,
                    }
                )
            continue
        if not s.trabajando:
            continue
        if trabajando(store, None, sesion):  # en cola o recién lanzada: aún no ha empezado
            continue
        run = _ultimo_run(store, sesion)
        if not run:  # recién lanzada y el store aún no tiene su run: no ha acabado nada
            continue
        s.trabajando, s.paso = False, ""
        fallo = run.get("status") == "failed"
        eventos.append(
            {
                "id": f"conv:{sesion}:fin:{run.get('createdAt') or ''}",
                "tipo": "conversacion_fallo" if fallo else "conversacion_respondio",
                "titulo": s.titulo,
                "sesion": sesion,
            }
        )
    return eventos


def con_conversaciones(
    respuesta: dict[str, Any],
    store: Store,
    runner: Any,
    llamada: str,
    *,
    no_preguntar: Collection[str] = (),
    reloj: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Suma a la respuesta de `eventos_store` lo de las conversaciones seguidas (no en la foto de
    partida: esa no lleva eventos y no debe gastar los de la conversación)."""
    if respuesta.get("base"):
        return respuesta
    nuevos = [
        e
        for e in eventos_conversaciones(store, runner, llamada, reloj=reloj)
        if e["tipo"] not in no_preguntar
    ]
    if nuevos:
        respuesta = {**respuesta, "eventos": [*respuesta["eventos"], *nuevos][:EVENTOS_MAX]}
    return respuesta
