"""Desde qué vista resuelve el usuario cada carta.

Sirve para saber qué vista se usa de verdad. Cada respuesta,
valoración, «Más tarde», descarte y deshacer deja una línea en la colección `mazo_uso` del store de
la bandeja (un documento por línea, nunca en `tasks`: no toca el modelo del tablero):

    {at, dia, vista, accion, gesto?, key?, tipo?}

- `vista`: `bandeja-mazo` (arrastrando o tocando en la Bandeja en mazo), `mazo` (la pestaña Mazo) o
  `voz` (la llamada). La Bandeja en mazo está retirada; el valor sigue aceptado
  por si una copia en caché de la web aún la emite, y el recuento lo muestra aunque sea 0.
- `accion`: `respuesta`, `valoracion`, `mas-tarde`, `descartar` o `deshacer`.
- `gesto`: `arrastre` o `toque` (en la voz no hay).
- `dia`: la fecha de Madrid, para contar por día sin hacer cuentas de horas.

Son datos de uso del usuario en su propia herramienta: ni terceros ni contenido de las cartas (solo
la
clave y el tipo, que no llevan texto de nadie). Apuntar nunca rompe lo que se estaba haciendo.
"""

from __future__ import annotations

import logging
import secrets
from collections import Counter
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from bandeja import i18n
from bandeja.store import Store

COLECCION = "mazo_uso"
VISTAS = ("bandeja-mazo", "mazo", "voz")
ACCIONES = ("respuesta", "valoracion", "mas-tarde", "descartar", "deshacer")
GESTOS = ("arrastre", "toque")
MADRID = ZoneInfo("Europe/Madrid")
_log = logging.getLogger(__name__)


def _dia(at: datetime) -> str:
    return at.astimezone(MADRID).strftime("%Y-%m-%d")


def apuntar(
    store: Store,
    *,
    vista: Any,
    accion: Any,
    gesto: Any = None,
    key: Any = None,
    tipo: Any = None,
    ahora: datetime | None = None,
) -> dict[str, Any]:
    """Guarda una línea. `ValueError` si la vista, la acción o el gesto no son de la lista."""
    if vista not in VISTAS:
        raise ValueError(i18n.t("vista debe ser una de: {0}").format(", ".join(VISTAS)))
    if accion not in ACCIONES:
        raise ValueError(i18n.t("accion debe ser una de: {0}").format(", ".join(ACCIONES)))
    if gesto not in (None, *GESTOS):
        raise ValueError(i18n.t("gesto debe ser uno de: {0}").format(", ".join(GESTOS)))
    at = (ahora or datetime.now(UTC)).astimezone(UTC)
    datos: dict[str, Any] = {
        "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dia": _dia(at),
        "vista": vista,
        "accion": accion,
    }
    if gesto:
        datos["gesto"] = gesto
    if isinstance(key, str) and key:
        datos["key"] = key[:80]
    if isinstance(tipo, str) and tipo:
        datos["tipo"] = tipo[:30]
    doc_id = f"{at.strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(3)}"
    store.set(COLECCION, doc_id, datos, None)
    return {"id": doc_id, **datos}


def apuntar_sin_romper(store: Store, **campos: Any) -> None:
    """Como `apuntar`, para lo que ya funciona: si falla, se avisa en el log y no pasa nada más."""
    try:
        apuntar(store, **campos)
    except Exception:
        _log.warning(i18n.t("mazo_uso: no se pudo apuntar %s"), campos.get("vista"), exc_info=True)


def _fecha(valor: str | None, nombre: str) -> date | None:
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError as exc:
        raise ValueError(i18n.t("{0} debe ser AAAA-MM-DD").format(nombre)) from exc


def contar(store: Store, desde: str | None = None, hasta: str | None = None) -> dict[str, Any]:
    """Cartas que el usuario resolvió en cada vista entre dos fechas de Madrid (ambas incluidas).

    `resueltas` cuenta respuestas, valoraciones, «Más tarde» y descartes; los `deshacer` van aparte
    (`deshechas`) y no restan: el % es sobre lo resuelto en cada vista. `por_dia` lo desglosa.
    """
    d0, d1 = _fecha(desde, "desde"), _fecha(hasta, "hasta")
    if d0 and d1 and d0 > d1:
        raise ValueError(i18n.t("desde no puede ser posterior a hasta"))
    resueltas: Counter[str] = Counter()
    deshechas: Counter[str] = Counter()
    gestos: dict[str, Counter[str]] = {v: Counter() for v in VISTAS}
    acciones: Counter[str] = Counter()
    por_dia: dict[str, Counter[str]] = {}
    for doc in store.list(COLECCION):
        d = doc["data"]
        dia = str(d.get("dia") or "")
        if (d0 and dia < d0.isoformat()) or (d1 and dia > d1.isoformat()):
            continue
        vista = d.get("vista")
        if vista not in VISTAS:
            continue
        if d.get("accion") == "deshacer":
            deshechas[vista] += 1
            continue
        resueltas[vista] += 1
        acciones[str(d.get("accion"))] += 1
        por_dia.setdefault(dia, Counter())[vista] += 1
        if d.get("gesto") in GESTOS:
            gestos[vista][d["gesto"]] += 1
    total = sum(resueltas.values())
    return {
        "desde": desde,
        "hasta": hasta,
        "total": total,
        "vistas": {
            v: {
                "resueltas": resueltas[v],
                "porcentaje": round(100 * resueltas[v] / total, 1) if total else None,
                "deshechas": deshechas[v],
                "arrastre": gestos[v]["arrastre"],
                "toque": gestos[v]["toque"],
            }
            for v in VISTAS
        },
        "acciones": dict(acciones),
        "por_dia": {dia: {v: c[v] for v in VISTAS} for dia, c in sorted(por_dia.items())},
    }


def tabla(res: dict[str, Any]) -> str:
    """El recuento como texto para la terminal: una fila por vista y otra por día."""
    rango = f"{res['desde'] or i18n.t('el principio')} → {res['hasta'] or i18n.t('hoy')}"
    lineas = [i18n.t("Cartas resueltas por vista ({0}): {1}").format(rango, res["total"]), ""]
    lineas.append(
        f"{'vista':<14}{'cartas':>8}{'%':>8}{'arrastre':>10}{'toque':>8}{'deshechas':>11}"
    )
    for v, f in res["vistas"].items():
        pct = "—" if f["porcentaje"] is None else f"{f['porcentaje']:.1f}"
        lineas.append(
            f"{v:<14}{f['resueltas']:>8}{pct:>8}{f['arrastre']:>10}{f['toque']:>8}{f['deshechas']:>11}"
        )
    if res["por_dia"]:
        lineas += ["", f"{i18n.t('día'):<12}" + "".join(f"{v:>14}" for v in VISTAS)]
        for dia, f in res["por_dia"].items():
            lineas.append(f"{dia:<12}" + "".join(f"{f[v]:>14}" for v in VISTAS))
    return "\n".join(lineas)
