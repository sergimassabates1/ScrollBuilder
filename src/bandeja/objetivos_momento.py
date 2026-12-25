"""«Aún no toca»: la persona aparta una carta del Feed porque antes va otra cosa. Nada se aparta
solo: vuelve a los `AUN_NO_DIAS` días, con «Verla ya» o, si su tarea tiene fecha, 72 horas antes de
ella. Por código y sin modelo: no gasta suscripción.

El botón no se ofrece en una carta legal (la pregunta lo declara o su tarea es del área legal), un
permiso, una acción en su equipo, un aviso para leer ni con la fecha límite a menos de 72 horas.

- `POST /api/mazo/aun-no` `{key, nota?}`, `/api/mazo/aun-no/deshacer` `{key}` y
  `/api/mazo/ya` `{key}`.

Lo apartado va en `para_despues` de `/api/bandeja`. Quien trae su propio editor de cartas usa solo
el cálculo (`primeros`, `del_arbol`, `a_mano`, `motivo_fijo`), y puede apartar por el árbol.
"""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import bandeja, i18n
from bandeja.extensiones import Registro
from bandeja.objetivos_arbol import Arbol
from bandeja.store import Store

Handler = Callable[[Request], Awaitable[Response]]
Momento = dict[str, Any]

COLECCION = "aun_no"  # una marca por carta que la persona apartó o pidió ver ya
ESPERAS_MAX = 3
NOMBRE_MAX = 60
NOTA_MAX = 300
AUN_NO_DIAS = 14
NO_APARTAR_SI_LLEGA_LA_FECHA = timedelta(hours=72)
LISTAS = ("preguntas", "preguntas_chat")


def _nombre(goal: dict[str, Any], ident: str) -> str:
    texto = " ".join(str(goal.get("short") or goal.get("title") or ident).split())
    return texto if len(texto) <= NOMBRE_MAX else texto[: NOMBRE_MAX - 1].rstrip() + "…"


def primeros(arbol: Arbol, objetivo: str) -> list[str]:
    """Los objetivos que hay que acabar antes que `objetivo`: los de su cadena de esperas que ya
    están libres (los que aún esperan a otros no son «lo primero»). Por orden de rango; si por un
    ciclo mal guardado no hay ninguno libre, sus esperas directas."""
    directas = arbol.bloqueado_por(objetivo)
    visto: set[str] = set()
    libres: list[str] = []
    pendientes = list(directas)
    while pendientes:
        actual = pendientes.pop(0)
        if actual in visto or actual not in arbol.goals:
            continue
        visto.add(actual)
        previas = arbol.bloqueado_por(actual)
        if previas:
            pendientes.extend(previas)
        else:
            libres.append(actual)
    elegidos = libres or directas
    return sorted(set(elegidos), key=lambda i: (arbol.efectivo(i), i))[:ESPERAS_MAX]


def del_arbol(arbol: Arbol, tarea: dict[str, Any] | None) -> Momento | None:
    """`{"aunNo": True, "origen": "arbol", "objetivo", "espera": [{"id", "titulo"}]}` si el
    objetivo de la tarea está activo y espera a otro; `None` si está libre, no tiene objetivo
    activo (va al final de la cola, pero no se sabe que «aún no toque») o no hay tarea."""
    if not tarea:
        return None
    grupo, _ = arbol.grupo(tarea)
    objetivo = str(tarea.get("goal") or "")
    if grupo != 1 or objetivo not in arbol.goals:
        return None
    return {
        "aunNo": True,
        "origen": "arbol",
        "objetivo": objetivo,
        "espera": [
            {"id": i, "titulo": _nombre(arbol.goals[i], i)} for i in primeros(arbol, objetivo)
        ],
    }


def _fecha(valor: Any) -> datetime | None:
    if not isinstance(valor, str):
        return None
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None


def _iso(valor: datetime) -> str:
    return valor.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _preguntas(item: dict[str, Any]) -> list[dict[str, Any]]:
    preguntas = item.get("questions")
    return [p for p in preguntas if isinstance(p, dict)] if isinstance(preguntas, list) else []


def _tipo(pregunta: dict[str, Any]) -> object:
    por_que = pregunta.get("por_que")
    return por_que.get("tipo") if isinstance(por_que, dict) else None


def _limite(item: dict[str, Any], ahora: datetime) -> datetime | None:
    """Cuándo acaba el día `due` (YYYY-MM-DD) de una carta o una tarea."""
    due = item.get("due")
    if not isinstance(due, str):
        return None
    try:
        dia = date.fromisoformat(due[:10])
    except ValueError:
        return None
    return datetime.combine(dia, time(23, 59), tzinfo=ahora.tzinfo or UTC)


def _fecha_limite_cerca(item: dict[str, Any], ahora: datetime) -> bool:
    """La fecha límite está a menos de 72 horas, o ya pasó."""
    fin = _limite(item, ahora)
    return fin is not None and fin - ahora <= NO_APARTAR_SI_LLEGA_LA_FECHA


def motivo_fijo(item: dict[str, Any], ahora: datetime, *, fija: bool = False) -> str | None:
    """Por qué una carta no se aparta nunca, mirando solo lo que ella declara: `permiso` (`fija`:
    las que se publican sin redactar), `legal` o `fecha`. `None` si no hay nada que lo diga."""
    if fija:
        return "permiso"
    if any(_tipo(p) == "legal" for p in _preguntas(item)):
        return "legal"
    return "fecha" if _fecha_limite_cerca(item, ahora) else None


def motivo_no_apartable(
    item: dict[str, Any], ahora: datetime, tarea: dict[str, Any] | None = None
) -> str | None:
    """Lo de `motivo_fijo` más lo que aquí no clasifica ningún editor: permisos, acciones en el
    equipo, avisos, y el área y la fecha de su tarea (una carta de conversación no las lleva)."""
    fija = item.get("bloqueoPc") is True or any(
        p.get("permiso") is not None
        or str(p.get("header") or "").strip().lower() == "permiso"
        or p.get("bloqueoPc") is True
        or p.get("informativo") is True
        for p in _preguntas(item)
    )
    if motivo := motivo_fijo(item, ahora, fija=fija):
        return motivo
    if tarea is None:
        return None
    if str(tarea.get("area") or "").strip().lower() == "legal":
        return "legal"
    return "fecha" if _fecha_limite_cerca(tarea, ahora) else None


def a_mano(marca: object, ahora: datetime, origen: str = "persona") -> Momento | None:
    """La marca `{at, nota}` de lo apartado a mano, si sigue vigente."""
    if not isinstance(marca, dict):
        return None
    cuando = _fecha(marca.get("at"))
    if cuando is None or ahora - cuando > timedelta(days=AUN_NO_DIAS):
        return None
    return {
        "aunNo": True,
        "origen": origen,  # distinto de `arbol`: la web enseña la nota
        "nota": str(marca.get("nota") or ""),
        "espera": [],
        "hasta": _iso(cuando + timedelta(days=AUN_NO_DIAS)),
    }


def _id(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def _marca(store: Store, key: str) -> dict[str, Any]:
    doc = store.get(COLECCION, _id(key))
    return dict(doc["data"]) if doc else {}


def _guardar(store: Store, key: str, datos: dict[str, Any]) -> None:
    doc = store.get(COLECCION, _id(key))
    store.set(COLECCION, _id(key), {"key": key, **datos}, doc["version"] if doc else None)


class _Tablero:
    """Lo que hace falta leer del store para una pasada, leído una vez."""

    def __init__(self, store: Store) -> None:
        self.tasks = {d["id"]: d["data"] for d in store.list("tasks")}
        self.marcas = {d["data"].get("key"): d["data"] for d in store.list(COLECCION)}

    def tarea(self, lista: str, item: dict[str, Any]) -> dict[str, Any] | None:
        return self.tasks.get(str(item.get("id" if lista == "preguntas" else "task") or ""))

    def momento(self, lista: str, item: dict[str, Any], ahora: datetime) -> Momento | None:
        """`None` si la carta toca verla ya: solo se esconde lo que la persona apartó."""
        marca = self.marcas.get(item.get("key")) or {}
        mano = a_mano(marca.get("aunNo"), ahora)
        tarea = self.tarea(lista, item)
        if mano is None or motivo_no_apartable(item, ahora, tarea) is not None:
            return None
        fin = _limite(tarea or {}, ahora)
        if fin is not None:  # vuelve antes de su fecha, no cuando se cumplan los días
            mano["hasta"] = min(mano["hasta"], _iso(fin - NO_APARTAR_SI_LLEGA_LA_FECHA))
        return mano


def apartar(store: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
    """`Extension.editar_bandeja`: lo que la persona apartó va a `para_despues`, y con objetivos
    activos en el proyecto las demás llevan `puedeApartar` si se pueden apartar."""
    t = _Tablero(store)
    activos = {
        str(d["data"].get("scope") or "")
        for d in store.list("goals")
        if d["data"].get("type", "goal") == "goal" and d["data"].get("status", "activo") == "activo"
    }
    despues = list(items.get("para_despues") or [])
    for lista in LISTAS:
        quedan = []
        for item in items.get(lista) or []:
            momento = t.momento(lista, item, ahora)
            if momento is not None:
                despues.append({**item, "momento": momento})
                continue
            apartable = motivo_no_apartable(item, ahora, t.tarea(lista, item)) is None
            if apartable and str(item.get("scope") or "") in activos:
                item = {**item, "puedeApartar": True}
            quedan.append(item)
        if lista in items:
            items[lista] = quedan
    items["para_despues"] = despues
    return items


def apartadas(store: Store, items: dict[str, Any], ahora: datetime) -> set[str]:
    """Las claves de `items` que ahora no se enseñan (para que nada las venza por su cuenta)."""
    t = _Tablero(store)
    return {
        str(item.get("key"))
        for lista in LISTAS
        for item in items.get(lista) or []
        if t.momento(lista, item, ahora) is not None
    }


def rutas(
    store: Store,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    ahora: Callable[[], datetime],
) -> Sequence[BaseRoute]:
    def viva(key: str) -> tuple[str, dict[str, Any]] | None:
        items = bandeja.items(store, None, ahora(), registro=Registro([]))
        for lista in LISTAS:
            for item in items.get(lista) or []:
                if item.get("key") == key:
                    return lista, item
        return None

    async def cuerpo_y_clave(request: Request) -> tuple[dict[str, Any], str]:
        cuerpo = await leer_json(request)
        return cuerpo, bandeja.clave_valida(cuerpo.get("key"))

    def falta(texto: str, estado: int) -> Response:
        return JSONResponse({"error": i18n.t(texto)}, status_code=estado)

    @protegido(True)
    async def aun_no(request: Request) -> Response:
        cuerpo, key = await cuerpo_y_clave(request)
        carta = viva(key)
        if carta is None:
            return falta("esa carta ya no está", 404)
        if motivo_no_apartable(carta[1], ahora(), _Tablero(store).tarea(*carta)):
            return falta("esta carta no se puede apartar", 409)
        nota = " ".join(str(cuerpo.get("nota") or "").split())[:NOTA_MAX]
        previo = {"aunNo": _marca(store, key).get("aunNo")}
        marca = {"aunNo": {"nota": nota, "at": _iso(ahora())}, "previo": previo}
        _guardar(store, key, marca)
        return JSONResponse({"ok": True, "tarea": None})

    @protegido(True)
    async def deshacer(request: Request) -> Response:
        _, key = await cuerpo_y_clave(request)
        previo = _marca(store, key).get("previo")
        if not isinstance(previo, dict):
            return falta("no hay nada que deshacer", 404)
        _guardar(store, key, previo)
        return JSONResponse({"ok": True, "tarea_cancelada": None})

    @protegido(True)
    async def ya(request: Request) -> Response:
        _, key = await cuerpo_y_clave(request)
        if viva(key) is None:
            return falta("esa carta ya no está", 404)
        _guardar(store, key, {})
        return JSONResponse({"ok": True})

    return [
        Route("/api/mazo/aun-no", aun_no, methods=["POST"]),
        Route("/api/mazo/aun-no/deshacer", deshacer, methods=["POST"]),
        Route("/api/mazo/ya", ya, methods=["POST"]),
    ]
