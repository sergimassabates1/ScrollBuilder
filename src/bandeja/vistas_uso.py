"""Uso de cada vista de la bandeja: cuántas veces se abre, desde dónde y cuánto rato.

Lo apunta `POST /api/vistas/uso`.

Para decidir qué merece un
sitio en la barra inferior del móvil y qué se queda en «Más», la propia web apunta cada visita a una
vista: al salir de ella (o al ocultarse la app) manda una línea a la colección `vistas_uso` del
store local (nunca en `tasks`: no toca el modelo del tablero):

    {at, dia, vista, origen, dur_s}

- `vista`: el id de la vista (`cartas`, `chat`, `directo`, `autonomia`, `terminal`…), sin más. Es un
  id de pantalla de la propia herramienta: ni terceros ni contenido de nadie.
- `origen`: desde dónde se abrió: `barra` (uno de los cuatro destinos de la barra inferior o una
  pestaña del escritorio), `mas` (la hoja «Más»), `arranque` (al abrir la app), `retorno` (la app
  volvió a primer plano en esa misma vista), `interno` (un botón o enlace de otra pantalla), `alias`
  (una vista antigua que hoy recoge otra), `aviso` (una notificación) o `atras` (el botón atrás
  del móvil o del navegador).
- `dur_s`: segundos que la vista estuvo a la vista (pestaña visible), sin contar el tiempo con la
  app oculta. Es aproximado.
- `dia`: la fecha de Madrid, para contar por día sin hacer cuentas de horas.

Apuntar nunca rompe lo que se estaba haciendo.
"""

from __future__ import annotations

import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bandeja import i18n
from bandeja.store import Store

COLECCION = "vistas_uso"
ORIGENES = ("barra", "mas", "arranque", "retorno", "interno", "alias", "aviso", "atras")
ID_VISTA = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
DUR_MAX_S = 6 * 3600  # una visita más larga es una app olvidada abierta: se recorta, no se descarta
LOTE_MAX = 50
MADRID = ZoneInfo("Europe/Madrid")
_log = logging.getLogger(__name__)


def _dia(at: datetime) -> str:
    return at.astimezone(MADRID).strftime("%Y-%m-%d")


def _momento(valor: Any, ahora: datetime) -> datetime:
    """La hora de la web si es creíble (últimos 7 días, no del futuro); si no, la del servidor."""
    if isinstance(valor, str):
        try:
            dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        except ValueError:
            return ahora
        dt = dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        dt = dt.astimezone(UTC)
        if ahora - timedelta(days=7) <= dt <= ahora + timedelta(minutes=5):
            return dt
    return ahora


def apuntar(
    store: Store,
    *,
    vista: Any,
    origen: Any,
    dur_s: Any = 0,
    at: Any = None,
    ahora: datetime | None = None,
) -> dict[str, Any]:
    """Guarda una visita. `ValueError` si el id de vista o el origen no son válidos."""
    if not isinstance(vista, str) or not ID_VISTA.match(vista):
        raise ValueError(i18n.t("vista debe ser el id de una vista (minúsculas, números, - y _)"))
    if origen not in ORIGENES:
        raise ValueError(i18n.t("origen debe ser uno de: {0}").format(", ".join(ORIGENES)))
    if isinstance(dur_s, bool) or not isinstance(dur_s, int | float) or dur_s != dur_s or dur_s < 0:
        raise ValueError(i18n.t("dur_s debe ser un número de segundos, 0 o más"))
    ahora = (ahora or datetime.now(UTC)).astimezone(UTC)
    momento = _momento(at, ahora)
    datos: dict[str, Any] = {
        "at": momento.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dia": _dia(momento),
        "vista": vista,
        "origen": origen,
        "dur_s": int(min(dur_s, DUR_MAX_S)),
    }
    doc_id = f"{momento.strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(3)}"
    store.set(COLECCION, doc_id, datos, None)
    return {"id": doc_id, **datos}


def apuntar_lote(store: Store, eventos: Any, *, ahora: datetime | None = None) -> dict[str, int]:
    """Guarda las visitas válidas de un lote (la web manda varias al ocultarse); cuenta el resto."""
    if not isinstance(eventos, list):
        raise ValueError(i18n.t("eventos debe ser una lista"))
    if len(eventos) > LOTE_MAX:
        raise ValueError(i18n.t("como máximo {0} eventos por petición").format(LOTE_MAX))
    guardados = descartados = 0
    for e in eventos:
        try:
            if not isinstance(e, dict):
                raise ValueError("evento")
            apuntar(
                store,
                vista=e.get("vista"),
                origen=e.get("origen"),
                dur_s=e.get("dur_s", 0),
                at=e.get("at"),
                ahora=ahora,
            )
            guardados += 1
        except ValueError:
            descartados += 1
    return {"guardados": guardados, "descartados": descartados}
