"""La historia del círculo de «En directo»: sus fotos cada 2 h y lo que se ha movido desde la última
visita (lógica, sin web).

- La foto (`guardar_foto`) es el reparto sin títulos (~70 B por tarea: unos 18 KB con 260 abiertas)
  en la colección `directo-fotos`, una por franja de 2 h UTC, con 14 días de historia: como mucho
  169 fotos (la de hace justo 14 días aún no se poda).
- `vista` es el círculo ahora o el de una foto; `movimientos`, las tareas terminadas y empezadas
  desde un instante.

El reparto lo calcula quien llama (`calcular(store, ahora)`, sobre `circulo.repartir`). Todo es
cuenta sobre el tablero: no lanza ningún run.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja import circulo, directo, i18n
from bandeja.store import Store, VersionConflict

COLECCION = "directo-fotos"
CADA_HORAS = 2
DIAS = 14
TOPE_MOVIMIENTOS = 7  # días
_ID = re.compile(r"^f-\d{8}T\d{4}$")

Calculo = Callable[[Store, datetime], list[dict[str, Any]]]


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def cuentas(items: list[dict[str, Any]]) -> dict[str, int]:
    n = {"r": 0, "a": 0, "n": 0, "b": 0}
    for x in items:
        n[x["e"]] += 1
    return n


def _franja(ahora: datetime) -> str:
    dt = ahora.astimezone(UTC)
    return f"f-{dt:%Y%m%d}T{dt.hour // CADA_HORAS * CADA_HORAS:02d}00"


def guardar_foto(store: Store, ahora: datetime, calcular: Calculo) -> bool:
    """Guarda la foto de la franja de 2 h en curso si aún no hay; poda las de más de 14 días.
    Devuelve si guardó una nueva."""
    id_ = _franja(ahora)
    nueva = False
    if store.get(COLECCION, id_) is None:
        items = calcular(store, ahora)
        with contextlib.suppress(VersionConflict):  # otra pasada la guardó a la vez
            store.set(COLECCION, id_, {"at": _iso(ahora), "n": cuentas(items), "t": items}, None)
            nueva = True
    limite = _franja(ahora - timedelta(days=DIAS))
    for id_viejo, version in store.versiones(COLECCION).items():  # sin leer los datos
        if _ID.match(id_viejo) and id_viejo < limite:
            with contextlib.suppress(VersionConflict):
                store.delete(COLECCION, id_viejo, version)
    return nueva


def indice(store: Store) -> list[dict[str, Any]]:
    """Las fotos guardadas, de la más antigua a la más reciente, solo con su hora y sus cuentas."""
    return [
        {"id": d["id"], "at": d["data"].get("at"), "n": d["data"].get("n")}
        for d in store.list(COLECCION)
        if _ID.match(d["id"])
    ]


def foto(store: Store, id_: str) -> dict[str, Any] | None:
    if not _ID.match(id_):
        return None
    doc = store.get(COLECCION, id_)
    return doc["data"] if doc else None


def vista(
    store: Store,
    cual: str,
    ahora: datetime,
    calcular: Calculo,
    visible: Callable[[dict[str, Any]], bool] = lambda _: True,
) -> dict[str, Any]:
    """El círculo de `cual`: `ahora` (calculado al momento) o el id de una foto, de la que solo
    salen las entradas `visible`."""
    store = store.foto()
    if cual == "ahora":
        items, at, vivo = calcular(store, ahora), _iso(ahora), True
    else:
        f = foto(store, cual)
        if f is None:
            raise KeyError(i18n.t("no hay foto {0}").format(cual))
        items = [x for x in f.get("t") or [] if visible(x)]
        at, vivo = str(f.get("at") or ""), False
    return {
        "id": "ahora" if vivo else cual,
        "at": at,
        "vivo": vivo,
        "n": cuentas(items),
        "t": circulo.con_titulos(store, items),
    }


# --- movimiento desde la última visita ------------------------------------------------------------
def _hora(s: Any) -> datetime | None:
    if not isinstance(s, str) or not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _entrada(t: dict[str, Any], estado: str) -> datetime | None:
    """La última vez que la tarea entró en `estado`, según su `timeline`."""
    tl = t.get("timeline")
    for x in reversed(tl if isinstance(tl, list) else []):
        if isinstance(x, dict) and x.get("status") == estado:
            return _hora(x.get("at"))
    return None


def movimientos(
    store: Store,
    desde: str | None,
    ahora: datetime,
    calcular: Calculo,
    cuenta: Callable[[dict[str, Any]], bool] = lambda _: True,
) -> dict[str, Any]:
    """Lo que ha cambiado en el círculo desde `desde` (sin él, 24 h; tope de 7 días): las tareas
    terminadas que `cuenta` (`p`: consta en producción) y las empezadas que siguen en curso, por
    orden de hora. Terminada no es desplegada."""
    store = store.foto()
    d = _hora(desde) or ahora - timedelta(hours=24)
    d = min(max(d, ahora - timedelta(days=TOPE_MOVIMIENTOS)), ahora)
    en_curso = {x["i"] for x in calcular(store, ahora) if x["e"] == "r"}
    terminadas: list[tuple[datetime, dict[str, Any]]] = []
    empezadas: list[tuple[datetime, dict[str, Any]]] = []
    for doc in store.list("tasks"):
        id_, t = doc["id"], doc["data"]
        scope = str(t.get("scope") or "")
        if directo.estado(t) == "done":
            at = _entrada(t, "done")
            if at and at > d and cuenta(t):
                git = t.get("git")
                prod = isinstance(git, dict) and git.get("fase") == "desplegado"
                terminadas.append((at, {"i": id_, "s": scope, "p": prod}))
        elif id_ in en_curso:
            at = _entrada(t, "running")
            if at and at > d:
                empezadas.append((at, {"i": id_, "s": scope}))
    for lista in (terminadas, empezadas):
        lista.sort(key=lambda x: (x[0], directo.natural(x[1]["i"])))
    return {
        "desde": _iso(d),
        "hasta": _iso(ahora),
        "terminadas": [x for _, x in terminadas],
        "empezadas": [x for _, x in empezadas],
    }
