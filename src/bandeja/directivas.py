"""Directivas: lo que la persona dice sobre un proyecto cambia qué tarea se arranca.

Cada orden es un documento `directivas/<id>`:

- `foco`: los objetivos (`objetivos`, ids de `goals`) en los que se trabaja. Sin modo relleno, solo
  arrancan las tareas que cuelgan de ellos (o de sus hijos) y las que los desbloquean.
- `veto`: áreas que no se tocan (`areas`, o `palabras` y `roles`). Duro: ni con modo relleno.
- `pausa`: objetivos parados (`objetivos`); sus tareas y las de sus hijos no arrancan. Duro.

Campos: `{id, scope, tipo, estado: vigente|retirada, objetivos?, areas?, palabras?, roles?, cita,
fuente, by, at, caduca?, discusion?, lastAction}`. `cita` son las palabras de la persona. Una
directiva con `caduca` pasada deja de valer sola.

Reglas que no se ven a simple vista:

- Gana el objetivo más cercano a la tarea: si uno está en foco y cuelga de otro en pausa, sus
  tareas sí arrancan y las que cuelgan directamente del padre, no.
- Dentro del foco (y en lo que lo desbloquea), un veto solo mira el rol y el área de la tarea, no
  las palabras. Fuera del foco miran también las palabras.
- Un objetivo `abandonado` o `sustituido` para sus tareas y las de sus hijos sin que haga falta
  directiva, también si un foco viejo lo sigue nombrando. Uno `propuesto` no para nada de serie:
  las sesiones de Claude los crean así y hay tareas que ya cuelgan de ellos.

El modo relleno (`config/relleno`, `{activo, hasta?, at, by}`) deja arrancar, tras el foco, tareas
fuera de él (nunca las vetadas ni las de un objetivo en pausa).

Lo que depende de cada instalación (su catálogo de áreas, cómo saca el área y el rol de una tarea,
qué estados de objetivo paran sus tareas y cómo se dicen los motivos) entra por `Reglas`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from bandeja import areas, i18n
from bandeja.linea import iso
from bandeja.store import DELETE, Doc, Store, VersionConflict
from bandeja.tareas import es_ia

COLECCION = "directivas"
TIPOS = ("foco", "veto", "pausa")
ESTADOS = ("vigente", "retirada")
RELLENO_COLL = "config"
RELLENO_DOC = "relleno"
# Lo que puede fallar al compilar un patrón escrito por una persona
ILEGIBLE = (re.error, OverflowError, RecursionError)
ABIERTAS = ("pending", "frontier", "blocked-question")
# De serie, los estados de objetivo que paran sus tareas: {0} es su id y {1}, su título
GOALS_PARADOS = {
    "abandonado": "el objetivo «{1}» está abandonado",
    "sustituido": "el objetivo «{1}» se sustituyó por otro",
}
CERRADOS_SIN_LOGRAR = ("abandonado", "sustituido")  # si paran, ni el foco los levanta
PROFUNDIDAD_DESBLOQUEO = (
    4  # cuántos saltos de `blockedBy` hacia atrás cuentan como «desbloquea el foco»
)


@dataclass(frozen=True)
class Textos:
    """Los motivos que se enseñan. Cada instalación elige qué huecos usa: `objetivo_pausa` recibe
    id del objetivo, id de la directiva y título; `vetada`, la etiqueta (con su id) y las áreas."""

    fuera_de_foco: str = "fuera del foco"
    objetivo_pausa: str = "«{2}» está parado"
    vetada: str = "no se toca el área {1}"
    vetada_sin_area: str = "está marcada como «no tocar»"
    falta_cita: str = "falta cita"
    desaparcada: str = "Desaparcada: se retiró la directiva {0}"
    de_otro_proyecto: str = "el objetivo {0} es de otro proyecto"


def rol_del_responsable(task: Mapping[str, Any]) -> set[str]:
    """`web-cto` → `{"cto"}`; vacío sin responsable."""
    owner = str(task.get("owner") or "").lower()
    return {owner.rsplit("-", 1)[-1]} if owner else set()


@dataclass(frozen=True)
class Reglas:
    """Lo propio de cada instalación; lo de serie, lo del paquete."""

    # área → {"roles": [...], "palabras": [regex], "titulo": [regex que solo valen en el título]}
    catalogo: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # El área de la tarea: un veto de esa área la frena aunque no salga ninguna palabra
    area_de: Callable[[Mapping[str, Any]], str] = areas.area_de
    roles_de: Callable[[Mapping[str, Any]], set[str]] = rol_del_responsable
    solo_titulo: re.Pattern[str] | None = None  # tareas de las que solo cuenta el título
    es_ia: Callable[[Mapping[str, Any]], bool] = es_ia
    # estado del objetivo → motivo: sus tareas no arrancan aunque no haya directiva
    # El motivo puede usar {0} y {1}; sin ellos se le añade «: <id del objetivo>»
    goals_parados: Mapping[str, str] = field(default_factory=lambda: dict(GOALS_PARADOS))
    textos: Textos = field(default_factory=Textos)


REGLAS = Reglas()


def decir(causa: Mapping[str, Any], t: Callable[[str], str] = i18n.t) -> str:
    """El motivo de una `causa` (lo que da `Vista.causa`) en el idioma de la app; con `t=str`, tal
    como se escribió en el código. Un argumento que es una lista son nombres que también se
    traducen; uno suelto (un id, el título de un objetivo) va como está."""
    args = [", ".join(map(t, a)) if isinstance(a, list) else a for a in causa["args"]]
    return t(causa["plantilla"]).format(*args)


def _ahora() -> datetime:
    return datetime.now(UTC)


def _instante(v: Any) -> datetime | None:
    if not isinstance(v, str) or not v:
        return None
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _lista(v: Any) -> list[str]:
    return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []


@dataclass(frozen=True)
class Directiva:
    id: str
    scope: str
    tipo: str
    objetivos: frozenset[str] = frozenset()
    areas: tuple[str, ...] = ()
    roles: frozenset[str] = frozenset()
    palabras: re.Pattern[str] | None = None
    titulo: re.Pattern[str] | None = None  # palabras sueltas: solo valen en el título
    cita: str = ""
    solo_titulo: re.Pattern[str] | None = None

    def etiqueta(self) -> str:
        if self.tipo == "veto":
            return f"{', '.join(self.areas) or 'veto'} ({self.id})"
        return f"{self.tipo} ({self.id})"

    def casa(self, task: Mapping[str, Any]) -> bool:
        """Las palabras de la directiva salen en la tarea (título, o título y descripción)."""
        titulo = str(task.get("title") or "")
        recopila = self.solo_titulo is not None and self.solo_titulo.match(titulo) is not None
        texto = titulo if recopila else f"{titulo}\n{task.get('desc') or ''}"
        if self.palabras is not None and self.palabras.search(texto):
            return True
        return self.titulo is not None and self.titulo.search(titulo) is not None


def _compilar(palabras: Iterable[str]) -> re.Pattern[str] | None:
    lista = [p for p in palabras if p]
    if not lista:
        return None
    return re.compile(r"(?<!\w)(" + "|".join(lista) + r")(?!\w)", re.IGNORECASE)


def desde_doc(
    i: str, d: Mapping[str, Any], ahora: datetime | None = None, reglas: Reglas = REGLAS
) -> Directiva | None:
    """La directiva si vale ahora (vigente, de un tipo conocido y sin caducar); None si no."""
    if not isinstance(d, Mapping) or d.get("estado", "vigente") != "vigente":
        return None
    tipo, scope = d.get("tipo"), d.get("scope")
    if tipo not in TIPOS or not isinstance(scope, str) or not scope:
        return None
    caduca = _instante(d.get("caduca"))
    if caduca is not None and caduca <= (ahora or _ahora()):
        return None
    nombres = tuple(_lista(d.get("areas")))
    roles = set(_lista(d.get("roles")))
    palabras = list(_lista(d.get("palabras")))
    titulo: list[str] = []
    for a in nombres:
        conocida = reglas.catalogo.get(a, {})
        roles |= set(conocida.get("roles", []))
        palabras += conocida.get("palabras", [])
        titulo += conocida.get("titulo", [])
    return Directiva(
        id=str(d.get("id") or i),
        scope=scope,
        tipo=str(tipo),
        objetivos=frozenset(_lista(d.get("objetivos"))),
        areas=nombres,
        roles=frozenset(r.lower() for r in roles),
        palabras=_compilar(palabras),
        titulo=_compilar(titulo),
        cita=str(d.get("cita") or ""),
        solo_titulo=reglas.solo_titulo,
    )


def vigentes(
    docs: Iterable[tuple[str, Any]], ahora: datetime | None = None, reglas: Reglas = REGLAS
) -> list[Directiva]:
    out = []
    for i, d in docs:
        x = desde_doc(i, d, ahora, reglas) if isinstance(d, Mapping) else None
        if x is not None:
            out.append(x)
    return out


def leer(store: Store, ahora: datetime | None = None, reglas: Reglas = REGLAS) -> list[Directiva]:
    return vigentes(((d["id"], d["data"]) for d in store.list(COLECCION)), ahora, reglas)


def leer_con_ilegibles(
    store: Store, ahora: datetime | None = None, reglas: Reglas = REGLAS
) -> tuple[list[Directiva], list[Doc]]:
    """Como `leer`, pero una directiva mal escrita no tumba a las demás: la segunda lista son los
    documentos que deberían valer y no se entienden, para enseñarlos y que se puedan quitar."""
    validas: list[Directiva] = []
    ilegibles: list[Doc] = []
    for doc in store.list(COLECCION):
        d = doc["data"]
        caduca = _instante(d.get("caduca"))
        if d.get("estado") == "retirada" or (caduca and caduca <= (ahora or _ahora())):
            continue
        try:
            x = desde_doc(doc["id"], d, ahora, reglas)
        except ILEGIBLE:
            x = None
        if x is None or not _hace_algo(x):
            ilegibles.append(doc)
        else:
            validas.append(replace(x, id=doc["id"]))  # se quita por el id del documento
    return validas, ilegibles


def _hace_algo(d: Directiva) -> bool:
    if d.tipo != "veto":
        return bool(d.objetivos)
    return bool(d.roles or d.palabras or d.titulo or set(d.areas) & set(areas.AREAS))


# --- a qué afecta ---------------------------------------------------------------------------


def _cadena(goal: str | None, goals: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """El objetivo de la tarea y sus padres, del más cercano al más lejano (sin ciclos)."""
    out: list[str] = []
    g = goal
    while isinstance(g, str) and g and g not in out:
        out.append(g)
        doc = goals.get(g)
        g = doc.get("parent") if isinstance(doc, Mapping) else None
    return out


@dataclass
class Vista:
    """Las directivas vigentes de los proyectos, listas para preguntar por una tarea."""

    directivas: list[Directiva] = field(default_factory=list)
    goals: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    tasks: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    reglas: Reglas = field(default_factory=Reglas)
    _desbloquean: dict[str, set[str]] = field(default_factory=dict)

    def de(self, scope: str, tipo: str | None = None) -> list[Directiva]:
        return [d for d in self.directivas if d.scope == scope and (tipo is None or d.tipo == tipo)]

    def titulo(self, goal: str) -> str:
        g = self.goals.get(goal) or {}
        return str(g.get("short") or g.get("title") or goal)

    def foco(self, scope: str) -> set[str]:
        return {g for d in self.de(scope, "foco") for g in d.objetivos}

    def _objetivo(self, task: Mapping[str, Any]) -> str | None:
        """El suyo o, sin él, el de la tarea de la que cuelga o salió."""
        vistas: set[str] = set()
        t: Mapping[str, Any] | None = task
        while t is not None:
            if isinstance(g := t.get("goal"), str) and g:
                return g
            madre = str(t.get("epic") or t.get("from") or "")
            if not madre or madre in vistas:
                return None
            vistas.add(madre)
            t = self.tasks.get(madre)
        return None

    def _en_foco_directo(self, task: Mapping[str, Any]) -> bool:
        foco = self.foco(str(task.get("scope") or ""))
        return bool(foco & set(_cadena(self._objetivo(task), self.goals)))

    def bloqueo(self, task: Mapping[str, Any]) -> str | None:
        """`causa` dicha en el idioma de la app."""
        causa = self.causa(task)
        return None if causa is None else decir(causa)

    def causa(self, task: Mapping[str, Any]) -> dict[str, Any] | None:
        """Por qué una directiva (o el estado de su objetivo) no deja arrancar la tarea nunca, ni
        con modo relleno; None si ninguna lo impide. Es lo duro: pausa, veto y objetivos parados."""
        scope = str(task.get("scope") or "")
        cadena = _cadena(self._objetivo(task), self.goals)
        foco = self.foco(scope)
        pausados = {g: d for d in self.de(scope, "pausa") for g in d.objetivos}
        for g in cadena:  # gana el más cercano
            estado = (self.goals.get(g) or {}).get("status")
            motivo = self.reglas.goals_parados.get(estado) if isinstance(estado, str) else None
            if g in foco and not (motivo and estado in CERRADOS_SIN_LOGRAR):
                break
            if g in pausados:
                return {
                    "plantilla": self.reglas.textos.objetivo_pausa,
                    "args": [g, pausados[g].id, self.titulo(g)],
                }
            if motivo:
                if "{" in motivo:
                    return {"plantilla": motivo, "args": [g, self.titulo(g)]}
                return {"plantilla": "{0}: {1}", "args": [[motivo], g]}
        # Lo que desbloquea el foco también es foco (`en_foco`): las palabras no lo vetan, o una
        # «entrega» o un «precio» en la tarea que espera el foco lo dejaría parado para siempre.
        en_foco = any(g in foco for g in cadena) or (
            bool(foco) and str(task.get("id") or "") in self._calcular_desbloqueo(scope)
        )
        roles = self.reglas.roles_de(task)
        area = self.reglas.area_de(task)
        for d in self.de(scope, "veto"):
            if roles & d.roles or area in d.areas or (not en_foco and d.casa(task)):
                textos = self.reglas.textos
                nombres = [areas.AREAS.get(a, a) for a in d.areas]
                plantilla = textos.vetada if nombres else textos.vetada_sin_area
                return {"plantilla": plantilla, "args": [d.etiqueta(), nombres]}
        return None

    def _calcular_desbloqueo(self, scope: str) -> set[str]:
        """Ids que alguna tarea abierta del foco espera (directa o en cadena): desbloquean el
        foco aunque cuelguen de otro objetivo."""
        if scope in self._desbloquean:
            return self._desbloquean[scope]
        frontera = {
            i
            for i, t in self.tasks.items()
            if t.get("scope") == scope
            and t.get("status") in (*ABIERTAS, "running")
            and self._en_foco_directo(t)
        }
        vistos: set[str] = set()
        for _ in range(PROFUNDIDAD_DESBLOQUEO):
            siguientes = set()
            for i in frontera:
                for b in _lista((self.tasks.get(i) or {}).get("blockedBy")):
                    if b not in vistos:
                        siguientes.add(b)
            vistos |= siguientes
            frontera = siguientes
            if not frontera:
                break
        self._desbloquean[scope] = vistos
        return vistos

    def foco_parado(self, scope: str | None = None) -> list[dict[str, Any]]:
        """Tareas del foco que no pueden avanzar porque esperan (`blockedBy`, hasta
        `PROFUNDIDAD_DESBLOQUEO` saltos) a otra IA que una directiva frena: de un objetivo en
        pausa, de un rol vetado o de un objetivo sin hablar. Sin este aviso el foco se queda
        parado y nadie lo ve: `bloqueo` aparca la que desbloquea y la del foco sigue «esperando».
        Cada fila es `{scope, tarea, espera, motivo}`, ordenada; la misma bloqueadora sale una vez
        por cada tarea del foco que frena."""
        scopes = (
            [scope] if scope else sorted({d.scope for d in self.directivas if d.tipo == "foco"})
        )
        out: list[dict[str, Any]] = []
        for sc in scopes:
            if not self.foco(sc):
                continue
            for tid, task in sorted(self.tasks.items()):
                if (
                    task.get("scope") != sc
                    or task.get("status") not in (*ABIERTAS, "running")
                    or not self._en_foco_directo(task)
                    or self.bloqueo(task) is not None  # esa ya sale como frenada por sí misma
                ):
                    continue
                vistos = {tid}
                frontera = [tid]
                for _ in range(PROFUNDIDAD_DESBLOQUEO):
                    siguientes: list[str] = []
                    for i in frontera:
                        for b in _lista((self.tasks.get(i) or {}).get("blockedBy")):
                            otra = self.tasks.get(b)
                            if b in vistos or otra is None:
                                continue
                            vistos.add(b)
                            if otra.get("status") not in (
                                *ABIERTAS,
                                "running",
                            ) or not self.reglas.es_ia(otra):
                                continue  # hecha, cancelada o de la persona
                            motivo = self.bloqueo(otra)
                            if motivo is not None:
                                out.append(
                                    {"scope": sc, "tarea": tid, "espera": b, "motivo": motivo}
                                )
                            else:
                                siguientes.append(b)
                    frontera = siguientes
                    if not frontera:
                        break
        return out

    def en_foco(self, task: Mapping[str, Any]) -> bool:
        """La tarea es del foco de su proyecto: cuelga de un objetivo en foco, desbloquea una que
        sí, o el proyecto no tiene directiva de foco (entonces todo es foco, como antes). Un encargo
        de la persona (`pedida`, lo pone el código) sin objetivo también: lo pidió ella."""
        scope = str(task.get("scope") or "")
        if not self.foco(scope):
            return True
        if self._en_foco_directo(task) or (task.get("pedida") and self._objetivo(task) is None):
            return True
        return str(task.get("id") or "") in self._calcular_desbloqueo(scope)


def vista(
    directivas: list[Directiva],
    goals: Mapping[str, Mapping[str, Any]],
    tasks: Mapping[str, Mapping[str, Any]],
    reglas: Reglas = REGLAS,
) -> Vista:
    return Vista(directivas=directivas, goals=goals, tasks=tasks, reglas=reglas)


# --- modo relleno ---------------------------------------------------------------------------


def relleno(store: Store, ahora: datetime | None = None) -> dict[str, Any]:
    """`{activo, hasta, at, by}` del modo relleno. Un `hasta` pasado lo apaga solo."""
    doc = store.get(RELLENO_COLL, RELLENO_DOC)
    d = doc["data"] if doc and isinstance(doc.get("data"), dict) else {}
    hasta = _instante(d.get("hasta"))
    activo = d.get("activo") is True and (hasta is None or hasta > (ahora or _ahora()))
    return {"activo": activo, "hasta": d.get("hasta"), "at": d.get("at"), "by": d.get("by")}


def guardar_relleno(store: Store, cambios: Mapping[str, Any], ahora: datetime, by: str) -> Doc:
    """Enciende o apaga el modo relleno (`{activo: bool, hasta?: ISO}`). `ValueError` si no vale."""
    if not isinstance(cambios, Mapping) or not isinstance(cambios.get("activo"), bool):
        raise ValueError(i18n.t("Hay que indicar `activo` (verdadero o falso)"))
    hasta = cambios.get("hasta")
    if hasta is not None and _instante(hasta) is None:
        raise ValueError(i18n.t("`hasta` no es una fecha ISO: {0}").format(repr(hasta)))
    activo = bool(cambios["activo"])
    datos = {
        "activo": activo,
        "hasta": hasta if activo else None,
        "at": iso(ahora),
        "by": by,
        "lastAction": {
            "at": iso(ahora),
            "by": by,
            "summary": i18n.t("modo relleno encendido")
            if activo
            else i18n.t("modo relleno apagado"),
        },
    }
    for intento in (1, 2):
        previo = store.get(RELLENO_COLL, RELLENO_DOC)
        try:
            if previo is None:
                return store.set(RELLENO_COLL, RELLENO_DOC, datos, None)
            return store.update(RELLENO_COLL, RELLENO_DOC, datos, previo["version"])
        except VersionConflict:
            if intento == 2:
                raise
    raise AssertionError("inalcanzable")


# --- escribir directivas y aplicarlas -------------------------------------------------------


def _siguiente_id(store: Store, scope: str) -> str:
    n = 0
    for d in store.list(COLECCION):
        m = re.fullmatch(rf"dir-{re.escape(scope)}-(\d+)", d["id"])
        if m:
            n = max(n, int(m.group(1)))
    return f"dir-{scope}-{n + 1}"


def crear(
    store: Store, datos: Mapping[str, Any], ahora: datetime, by: str, reglas: Reglas = REGLAS
) -> Doc:
    """Escribe una directiva nueva (vigente). `ValueError` si le falta algo o no vale."""
    tipo, scope = datos.get("tipo"), datos.get("scope")
    if tipo not in TIPOS:
        raise ValueError(i18n.t("tipo tiene que ser uno de {0}").format(", ".join(TIPOS)))
    if not isinstance(scope, str) or not scope:
        raise ValueError(i18n.t("falta scope"))
    if not str(datos.get("cita") or "").strip():
        raise ValueError(i18n.t(reglas.textos.falta_cita))
    if tipo in ("foco", "pausa") and not _lista(datos.get("objetivos")):
        raise ValueError(i18n.t("una directiva de {0} necesita objetivos").format(tipo))
    if tipo == "veto" and not (_lista(datos.get("areas")) or _lista(datos.get("palabras"))):
        raise ValueError(i18n.t("un veto necesita areas o palabras"))
    goals = {d["id"]: d["data"] for d in store.list("goals")}
    for g in _lista(datos.get("objetivos")):
        if g not in goals:
            raise ValueError(i18n.t("objetivo desconocido: {0}").format(g))
        if goals[g].get("scope") != scope:
            raise ValueError(i18n.t(reglas.textos.de_otro_proyecto).format(g))
    for p in _lista(datos.get("palabras")):
        try:
            patron = re.compile(p)
        except ILEGIBLE as exc:
            raise ValueError(i18n.t("palabra no válida {0}: {1}").format(repr(p), exc)) from exc
        if patron.fullmatch(""):  # «x|» o «.*» casarían con cualquier texto: vetaría todo
            raise ValueError(
                i18n.t("palabra no válida {0}: casa con el texto vacío").format(repr(p))
            )
    if datos.get("caduca") is not None and _instante(datos.get("caduca")) is None:
        raise ValueError(i18n.t("caduca tiene que ser una fecha ISO"))
    i = str(datos.get("id") or _siguiente_id(store, scope))
    doc = {
        **{k: v for k, v in datos.items() if v is not None},
        "id": i,
        "estado": "vigente",
        "at": iso(ahora),
        "by": by,
        "lastAction": {
            "at": iso(ahora),
            "by": by,
            "summary": i18n.t("Directiva de {0} creada").format(tipo),
        },
    }
    try:  # cada palabra vale sola, pero juntas forman un solo patrón: también tiene que valer
        desde_doc(i, {**doc, "caduca": None}, ahora, reglas)
    except ILEGIBLE as exc:
        aviso = i18n.t("estas palabras no se pueden usar juntas: {0}")
        raise ValueError(aviso.format(exc)) from exc
    return store.set(COLECCION, i, doc, None)


def retirar(
    store: Store, i: str, motivo: str, ahora: datetime, by: str, reglas: Reglas = REGLAS
) -> list[str]:
    """Retira la directiva y desaparca las tareas que aparcó ella. Devuelve las desaparcadas."""
    doc = store.get(COLECCION, i)
    if doc is None:
        raise KeyError(i)
    store.update(
        COLECCION,
        i,
        {
            "estado": "retirada",
            "retiradaAt": iso(ahora),
            "lastAction": {"at": iso(ahora), "by": by, "summary": f"Retirada: {motivo}"},
        },
        doc["version"],
    )
    sueltas = []
    for t in store.list("tasks"):
        ap = t["data"].get("aparcada")
        if isinstance(ap, dict) and ap.get("directiva") == i and t["data"].get("later") is True:
            try:
                store.update(
                    "tasks",
                    t["id"],
                    {
                        "later": False,
                        "aparcada": {DELETE: True},
                        "lastAction": {
                            "at": iso(ahora),
                            "by": by,
                            "summary": i18n.t(reglas.textos.desaparcada).format(i),
                        },
                    },
                    t["version"],
                )
            except VersionConflict:
                continue
            sueltas.append(t["id"])
    return sueltas
