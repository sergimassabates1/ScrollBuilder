"""Cuándo una tarea del tablero está lista para que la IA la arranque.

Funciones puras: solo leen. Lo que depende de cada instalación (sus vetos, quién puede escribir en
una tarea sin estar trabajándola y cómo se dicen los motivos) entra por `Reglas`.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from bandeja.areas import rol_de
from bandeja.linea import instante

LANE_VIVO_MAX = timedelta(hours=24)
ESTADOS_ANTIGUOS = {"progress": "running", "todo": "frontier", "backlog": "frontier"}
ACTIVIDAD_HORAS = 24
# Traspaso explícito: una tarea que una persona acaba de crear o de soltar a `frontier` la deja
# para que otro la tome, no la está trabajando: espera 30 min, no 24 h.
TRASPASO_MIN = 30
TRASPASO_HOLGURA = timedelta(
    minutes=5
)  # lo que tarda una persona en escribir el estado y la acción
KIND_RECORDATORIO = "recordatorio"
NEUTRALES = ("yo", "orquestador", "planificador")
# Sufijos de rol que, en el proyecto de la tarea (`<scope>-<rol>`), la coordinan o la revisan
ROLES_NEUTRALES = (rol_de("coordinacion"), "revisor", "revisor-2", "evaluador")


class Tablero(Protocol):
    """Lo que `motivo_no_lista` lee del tablero."""

    @property
    def tasks(self) -> Mapping[str, dict[str, Any]]: ...

    @property
    def esperando(self) -> Collection[str]:
        """Tareas cuya conversación espera la respuesta del usuario."""
        ...

    @property
    def pausadas(self) -> Collection[str]:
        """Tareas que el usuario pausó a medias."""
        ...

    @property
    def visuales_abiertos(self) -> Mapping[str, str]:
        """Tarea → hasta cuándo (ISO) espera a que el usuario vea su imagen."""
        ...


@dataclass(frozen=True)
class Textos:
    """Los motivos que nombran al usuario."""

    espera: str = "espera tu respuesta"
    pausada: str = "pausada"
    tuya: str = "es tuya"


def neutrales_de_serie(scope: str | None) -> Collection[str]:
    """Quien escribe en una tarea sin estar trabajándola: el usuario, el propio código y quien la
    coordina o la revisa en su proyecto."""
    return (*NEUTRALES, *(f"{scope}-{rol}" for rol in ROLES_NEUTRALES))


def _sin_veto(task: dict[str, Any], t: object) -> str | None:
    return None


def _no_consta(task: dict[str, Any], t: object) -> bool:
    return False


@dataclass(frozen=True)
class Reglas[T: Tablero]:
    """Lo propio de cada instalación. Los dos vetos devuelven el motivo o None y van en puntos
    distintos del orden: `veto_antes`, antes de mirar `later`; `veto_despues`, después."""

    veto_antes: Callable[[dict[str, Any], T], str | None] = _sin_veto
    veto_despues: Callable[[dict[str, Any], T], str | None] = _sin_veto
    neutrales: Callable[[str | None], Collection[str]] = neutrales_de_serie
    # ¿Consta que quien hizo la última anotación ya no está en ella? Entonces solo frena
    # `TRASPASO_MIN`, no `ACTIVIDAD_HORAS`. De serie no consta: quien lo sabe es cada lanzador.
    ausente: Callable[[dict[str, Any], T], bool] = _no_consta
    textos: Textos = field(default_factory=Textos)


def estado(task: Mapping[str, Any]) -> str:
    """Estado de la tarea, leyendo los estados antiguos como los actuales."""
    status = task.get("status") or ""
    return ESTADOS_ANTIGUOS.get(status, status)


def lane_vivo(task: Mapping[str, Any], ahora: datetime) -> bool:
    """Hay un lane con latido (`beatAt`) de menos de 24 h."""
    lane = task.get("lane")
    if not isinstance(lane, dict) or not lane.get("beatAt"):  # mal formado (texto) = sin lane
        return False
    try:
        latido = instante(lane["beatAt"])
    except ValueError:
        return False
    return ahora - latido < LANE_VIVO_MAX


def es_ia(task: Mapping[str, Any]) -> bool:
    """`owner` presente y distinto de "yo" (el usuario): es un rol de IA."""
    owner = task.get("owner")
    return bool(owner) and owner != "yo"


def aceptada(task: Mapping[str, Any]) -> bool:
    """La persona ya aceptó en el Feed la entrega que tiene ahora."""
    v, d = task.get("veredicto"), task.get("deliverable")
    if not isinstance(v, Mapping) or not isinstance(d, Mapping):
        return False
    return v.get("accion") == "aceptar" and v.get("entrega") == d.get("at")


def fusiones(task: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Los PRs fusionados de la tarea, y lo que subió directo a la rama principal (sin `n`), si no
    le queda PR abierto ni rama por subir; vacío en otro caso (`git_tareas` rellena `git`)."""
    git = task.get("git")
    if not isinstance(git, Mapping) or git.get("fase") not in (
        "integrado",
        "desplegado",
        "fusionado",
    ):
        return []
    prs = [p for p in git.get("prs") or [] if isinstance(p, dict)]
    if any(p.get("state") == "open" for p in prs):
        return []
    directos = [d for d in git.get("directos") or [] if isinstance(d, dict) and d.get("sha")]
    return [p for p in prs if p.get("state") == "merged" and p.get("mergeSha")] + [
        {**d, "mergeSha": d["sha"]} for d in directos
    ]


def por_revisar(task: Mapping[str, Any]) -> bool:
    """Tiene un cambio ya fusionado que ninguna revisión ha visto y que `bandeja.integradas` puede
    entregar: no se devuelve a la cola, que se rehacería trabajo hecho. Lo que allí no se entrega
    (lo de la persona, epics, servicios) tampoco se retiene."""
    lane, etiquetas = task.get("lane"), task.get("labels")
    if (
        not es_ia(dict(task))
        or (isinstance(lane, Mapping) and lane.get("by") == "yo")
        or task.get("kind") in ("epic", "plan-epic", KIND_RECORDATORIO)
        or (isinstance(etiquetas, list) and "servicio" in etiquetas)
    ):
        return False
    marca = task.get("integrada")
    vistos = marca.get("commits") if isinstance(marca, Mapping) else None
    vistos = vistos if isinstance(vistos, list) else []
    return any(p["mergeSha"] not in vistos for p in fusiones(task))


def es_recordatorio(task: Mapping[str, Any] | None) -> bool:
    """Una tarea del usuario que insiste hasta que decide."""
    return bool(task) and task.get("kind") == KIND_RECORDATORIO  # type: ignore[union-attr]


def bloquea_a_otras(task: Mapping[str, Any] | None) -> bool:
    """¿Puede esta tarea bloquear a otras por `blockedBy`? Un recordatorio nunca: la IA no espera
    por él."""
    return not es_recordatorio(task)


def pregunta_abierta(tarea: Mapping[str, Any]) -> dict[str, Any] | None:
    """La pregunta de la tarea si espera al usuario: `blocked-question`, `to: yo`, sin
    respuesta."""
    q = tarea.get("question")
    if (
        tarea.get("status") == "blocked-question"
        and isinstance(q, dict)
        and q.get("to") == "yo"
        and not q.get("answer")
    ):
        return q
    return None


def espera_al_usuario(tarea: Mapping[str, Any]) -> bool:
    """Tiene una pregunta abierta al usuario, esté en el estado que esté: no se relanza (otro run
    repetiría la pregunta) ni se le sustituye la pregunta por otra."""
    if tarea.get("status") == "cancelled":
        return False  # cancelada: su pregunta ya no espera a nadie
    q = tarea.get("question")
    return isinstance(q, dict) and q.get("to") == "yo" and not q.get("answer")


def _dia(valor: Any) -> date | None:
    if not isinstance(valor, str):
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        return None


def instante_o_none(valor: Any) -> datetime | None:
    if not isinstance(valor, str):
        return None
    try:
        return instante(valor)
    except ValueError:
        return None


def _actividad_viva(
    task: Mapping[str, Any], ahora: datetime, ventana: timedelta | None = None
) -> bool:
    """Lane vivo, o la última acción (`lastAction.at` / `updatedAt`) de menos de 24 h (o de
    `ventana`, si se da).

    Una marca en el futuro cuenta como reciente. Evita devolver a frontier lo que se está
    trabajando sin lane (otra sesión, a mano) o con el lane de otra sesión.
    """
    if lane_vivo(task, ahora):
        return True
    ultima = _ultima_marca(task)
    limite = ventana if ventana is not None else timedelta(hours=ACTIVIDAD_HORAS)
    return ultima is not None and ahora - ultima < limite


def _ultima_marca(task: Mapping[str, Any]) -> datetime | None:
    marcas = [
        instante_o_none((task.get("lastAction") or {}).get("at")),
        instante_o_none(task.get("updatedAt")),
    ]
    return max((m for m in marcas if m is not None), default=None)


def _traspaso_explicito(task: Mapping[str, Any], ahora: datetime) -> bool:
    """La última acción de la tarea fue crearla o soltarla a `frontier`.

    Tarea en `frontier` cuyo último movimiento de estado es una entrada de `timeline` hacia
    `frontier` (soltar) o, sin historial, su creación (`createdAt`), y que desde entonces nadie
    más ha escrito en ella (más allá de `TRASPASO_HOLGURA`, lo que tarda quien suelta en dejar su
    última acción). Un comentario, una pregunta o un cambio de campos después no es un traspaso: la
    tarea sigue con sus 24 h. Sin fechas legibles, o con un movimiento en el futuro (`ahora`),
    tampoco: se queda en el caso prudente.
    """
    if estado(task) != "frontier":
        return False
    historial = task.get("timeline")
    if isinstance(historial, list) and historial:
        ultimo = historial[-1]
        if not isinstance(ultimo, dict) or ultimo.get("status") != "frontier":
            return False
        movimiento = instante_o_none(ultimo.get("at"))
    else:
        movimiento = instante_o_none(task.get("createdAt"))
    ultima = _ultima_marca(task)
    if (
        movimiento is None or ultima is None or movimiento > ahora
    ):  # una fecha futura no es un traspaso
        return False
    return ultima - movimiento <= TRASPASO_HOLGURA


def _hijas(task: Mapping[str, Any], t: Tablero) -> list[str]:
    """Ids de las tareas que cuelgan de `task`: `epic == id`, o `from == id` si no traen `epic`."""
    id_ = task.get("id")
    return sorted(
        i
        for i, h in t.tasks.items()
        if i != id_ and (h.get("epic") == id_ or (not h.get("epic") and h.get("from") == id_))
    )


def _ventana(task: Mapping[str, Any], ahora: datetime) -> timedelta | None:
    """Cuánto cuenta como reciente la última acción; None, las `ACTIVIDAD_HORAS` de siempre."""
    return timedelta(minutes=TRASPASO_MIN) if _traspaso_explicito(task, ahora) else None


def libre_desde(
    task: Mapping[str, Any], ahora: datetime, ventana: timedelta | None = None
) -> datetime | None:
    """Cuándo deja de contar como reciente la última acción de la tarea (`ventana`, si ya se
    sabe cuánto cuenta)."""
    ultima = _ultima_marca(task)
    if ultima is None:
        return None
    return ultima + (ventana or _ventana(task, ahora) or timedelta(hours=ACTIVIDAD_HORAS))


def _actor_ajeno(
    task: Mapping[str, Any], neutrales: Callable[[str | None], Collection[str]]
) -> bool:
    """Su última acción no es de nadie neutral (`neutrales` del scope de la tarea): alguien la
    está trabajando."""
    por = (task.get("lastAction") or {}).get("by")
    return por not in neutrales(task.get("scope"))


PRIORITARIA = 2  # 1 (urgente) o 2 (alta); 3, 4 o sin prioridad es secundaria
_ABIERTAS = ("pending", "frontier", "blocked-question", "running")


def es_prioritaria(task: Mapping[str, Any]) -> bool:
    p = task.get("priority")
    return type(p) is int and p <= PRIORITARIA


def desbloquean_prioritaria(tasks: Mapping[str, Mapping[str, Any]]) -> set[str]:
    """Las que alguna prioritaria abierta espera (directa o en cadena): con «solo lo prioritario»
    también arrancan, o la prioritaria no empezaría nunca."""
    frontera = [i for i, t in tasks.items() if es_prioritaria(t) and estado(t) in _ABIERTAS]
    vistas: set[str] = set()
    while frontera:
        espera = tasks.get(frontera.pop(), {}).get("blockedBy")
        for b in espera if isinstance(espera, list) else []:
            if isinstance(b, str) and b not in vistas and b in tasks:
                vistas.add(b)
                frontera.append(b)
    return vistas


# En qué grupo cae una tarea que no está lista, para contarlas en una línea
ESPERA_OTRA = "espera_otra"
MAS_TARDE = "mas_tarde"
ESPERA_PERSONA = "espera_persona"
APARCADA = "aparcada"
OTRA_CAUSA = "otra"
SIN_PARTE = "sin_parte"  # su proyecto, a 0 % en el reparto
FALLO_RECIENTE = "fallo_reciente"
EN_LIMITE = "en_limite"  # su proyecto llegó a un límite


def contar_grupos(
    n: Mapping[str, int], orden: Iterable[str], textos: Mapping[str, tuple[str, str]]
) -> str:
    """«2 esperan a otra · 1 aparcada»: los grupos de `orden` que tengan tareas. `textos` da el
    singular y el plural de cada uno."""
    return " · ".join(f"{n[g]} {textos[g][n[g] != 1]}" for g in orden if n.get(g))


def motivo_no_lista[T: Tablero](
    task: dict[str, Any],
    t: T,
    ahora: datetime,
    dia: date,
    reglas: Reglas[T] | None = None,
) -> str | None:
    """Por qué la IA no arranca la tarea, o None si está lista.

    El orden de las comprobaciones importa: el texto es el primer motivo que se cumple."""
    r: Reglas[T] = reglas if reglas is not None else Reglas()
    if task.get("id") in t.esperando:  # espera la respuesta del usuario: no se relanza
        return r.textos.espera
    if task.get("id") in t.pausadas:  # pausada a medias: se reanuda a mano
        return r.textos.pausada
    if espera_al_usuario(task):  # su pregunta a `yo` sigue abierta en el tablero
        return r.textos.espera
    vence = t.visuales_abiertos.get(str(task.get("id")))
    if vence and instante(vence) > ahora:  # espera visual: como mucho 3 h, sin relanzar
        return "espera visual"
    st = estado(task)
    if st == "pending":
        if not (task.get("blockedBy") or []):
            return "pending sin bloqueo"
    elif st != "frontier":
        return f"estado {st}"
    if any(
        estado(t.tasks.get(b, {})) != "done" and bloquea_a_otras(t.tasks.get(b))
        for b in task.get("blockedBy") or []
    ):  # un recordatorio nunca bloquea a la IA
        return "bloqueada por otra tarea"
    if not es_ia(task):
        return r.textos.tuya
    # Va antes que `later`: una tarea que aparcó un veto dice el veto, no un «aparcada» sin más.
    veto = r.veto_antes(task, t)
    if veto is not None:
        return veto
    if task.get("later") is True:
        return "later (aparcada)"
    veto = r.veto_despues(task, t)
    if veto is not None:
        return veto
    if lane_vivo(task, ahora):
        return "lane vivo"
    if task.get("kind") == "plan-epic" and _hijas(task, t):
        return "plan-epic con hijas"
    ventana = timedelta(minutes=TRASPASO_MIN) if r.ausente(task, t) else _ventana(task, ahora)
    if _actor_ajeno(task, r.neutrales) and _actividad_viva(task, ahora, ventana):
        return "actividad ajena reciente"
    padre = t.tasks.get(str(task.get("epic") or ""))
    if (
        padre is not None
        and estado(padre) == "running"
        and _actividad_viva(padre, ahora)
        and _actor_ajeno(padre, r.neutrales)
    ):
        return "epic en marcha"
    start = _dia(task.get("start"))
    if start is not None and start > dia:
        return "empieza más tarde"
    return None
