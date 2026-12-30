"""El usuario edita sus tareas desde la web: estado, fechas, prioridad, título y texto.

Solo las suyas (ámbito personal o responsable «yo»): las de los agentes las mueven sus lanes con
`bandeja tablero`, y tocarlas desde la web les quitaría el estado por debajo. El área y la prioridad
sí se cambian en todas: la prioridad que pone la persona lleva `priorityBy: "yo"` y una tarea
automática ya no la cambia (`cli_tablero`). Cada cambio lleva
`if_version`, `updatedAt`, `lastAction` y, si cambia el estado, su entrada en el `timeline`.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from bandeja import i18n
from bandeja.areas import AREAS, area_explicita
from bandeja.linea import ESTADOS, anadir, entrada
from bandeja.store import DELETE, Doc, Store

MADRID = ZoneInfo("Europe/Madrid")  # `doneOn` es un día de Madrid, como en los reportes
CAMPOS = frozenset(
    {"title", "desc", "status", "priority", "start", "due", "labels", "later", "area"}
)
TITULO_MAX = 200
DESC_MAX = 20_000
ETIQUETAS_MAX = 20
ETIQUETA_MAX = 40
_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_QUE = {
    "title": "título",
    "desc": "descripción",
    "priority": "prioridad",
    "start": "fechas",
    "due": "fechas",
    "labels": "etiquetas",
    "later": "algún día",
    "area": "área",
}


class NoEsTuya(Exception):
    """La tarea es de un agente: desde la web no se cambia."""


def es_tuya(store: Store, t: dict[str, Any]) -> bool:
    if not t.get("owner") or t.get("owner") == "yo":
        return True
    sc = store.get("scopes", str(t.get("scope") or ""))
    return sc is not None and sc["data"].get("type") == "personal"


def _fecha(v: Any, campo: str) -> str | None:
    if v is None or v == "":
        return None
    if not isinstance(v, str) or not _FECHA.match(v):
        raise ValueError(f"{campo}: fecha AAAA-MM-DD")
    datetime.strptime(v, "%Y-%m-%d")  # 2026-02-30 no es una fecha
    return v


def _validar(cambios: dict[str, Any], t: dict[str, Any]) -> dict[str, Any]:
    if not cambios:
        raise ValueError(i18n.t("no hay cambios"))
    sobran = set(cambios) - CAMPOS
    if sobran:
        raise ValueError(i18n.t("campos no editables: {0}").format(", ".join(sorted(sobran))))
    out: dict[str, Any] = {}
    for k, v in cambios.items():
        if k == "title":
            if not isinstance(v, str) or not v.strip():
                raise ValueError(i18n.t("el título no puede quedar vacío"))
            out[k] = " ".join(v.split())[:TITULO_MAX]  # un pegado no cuela saltos de línea
        elif k == "desc":
            if not isinstance(v, str):
                raise ValueError("desc: texto")
            out[k] = v[:DESC_MAX]
        elif k == "status":
            if v not in ESTADOS:
                raise ValueError(i18n.t("estado desconocido: {0}").format(repr(v)))
            if v == "cancelled":
                raise ValueError(i18n.t("cancelar tiene su propio botón"))
            out[k] = v
        elif k == "priority":
            if v is not None and (type(v) is not int or v not in (1, 2, 3, 4)):
                raise ValueError("prioridad: 1 a 4")
            out[k] = v
        elif k in ("start", "due"):
            out[k] = _fecha(v, k)
        elif k == "labels":
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise ValueError(i18n.t("labels: lista de textos"))
            etiquetas = [x.strip()[:ETIQUETA_MAX] for x in v if x.strip()]
            if len(etiquetas) > ETIQUETAS_MAX:
                raise ValueError(i18n.t("como mucho {0} etiquetas").format(ETIQUETAS_MAX))
            out[k] = etiquetas
        elif k == "later":
            if not isinstance(v, bool):
                raise ValueError(i18n.t("later: sí o no"))
            out[k] = v
        elif k == "area":
            if v is not None and v not in AREAS:
                raise ValueError(i18n.t("área desconocida: {0}").format(repr(v)))
            if t.get("area") and not area_explicita(t):
                raise ValueError(
                    i18n.t("esta tarea usa `area` como zona del proyecto: no se cambia")
                )
            out[k] = v
    inicio = out["start"] if "start" in out else t.get("start")
    fin = out["due"] if "due" in out else t.get("due")
    if inicio and fin and inicio > fin:
        raise ValueError(i18n.t("el inicio va después del fin"))
    return out


def _espera_respuesta(t: dict[str, Any]) -> bool:
    """Tiene una pregunta abierta al usuario («yo»), salvo que la tarea esté cancelada."""
    if t.get("status") == "cancelled":
        return False
    q = t.get("question")
    return isinstance(q, dict) and q.get("to") == "yo" and not q.get("answer")


def editar(
    store: Store, task_id: str, *, if_version: int, cambios: dict[str, Any], ahora: datetime
) -> Doc:
    doc = store.get("tasks", task_id)
    if doc is None:
        raise KeyError(task_id)
    t = doc["data"]
    # La prioridad y el área son de la persona en cualquier tarea: no tocan el estado que lleva su
    # lane. Se comprueba antes de validar: un PATCH inválido a una tarea ajena sigue dando NoEsTuya.
    ajena_vale = bool(cambios) and set(cambios) <= {"area", "priority"}
    if not es_tuya(store, t) and not ajena_vale:
        raise NoEsTuya(task_id)
    if t.get("status") == "cancelled":
        raise ValueError(i18n.t("está cancelada: se reabre antes de editarla"))
    limpio = _validar(cambios, t)
    at = ahora.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
    patch: dict[str, Any] = {k: ({DELETE: True} if v is None else v) for k, v in limpio.items()}
    if "priority" in limpio:
        patch["priorityBy"] = "yo" if limpio["priority"] is not None else {DELETE: True}
    que: list[str] = []
    nuevo = limpio.get("status")
    if nuevo is not None and nuevo != t.get("status"):
        patch["timeline"] = anadir(t.get("timeline"), entrada(at, nuevo, "yo"))
        if nuevo == "running" and not t.get("startedAt"):  # la primera vez que arrancó
            patch["startedAt"] = at
        if nuevo == "done":
            patch["doneAt"] = at
            patch["doneOn"] = ahora.astimezone(MADRID).date().isoformat()
        elif t.get("status") == "done":
            patch["doneAt"] = {DELETE: True}
            patch["doneOn"] = {DELETE: True}
        que.append(i18n.t("estado → {0}").format(nuevo))
    for k in limpio:
        if k in _QUE and i18n.t(_QUE[k]) not in que:
            que.append(i18n.t(_QUE[k]))
    patch["updatedAt"] = at
    patch["lastAction"] = {
        "at": at,
        "by": "yo",
        "summary": i18n.t("Editada desde la bandeja: ") + (", ".join(que) or i18n.t("sin cambios")),
    }
    return store.update("tasks", task_id, patch, if_version)
