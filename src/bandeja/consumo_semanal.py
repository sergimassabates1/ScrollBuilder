"""El informe de consumo de cada lunes, sin que nadie lo lance a mano.

No gasta cuota (solo lee transcripts y el tablero y escribe ficheros). Una vez por semana; si el
intento se queda a medias se repite (hasta `MAX_INTENTOS`, con 2 h entre intentos). Su estado vive
en `config/<doc>`. Lo enciende la extensión «Consumo» con `[ext.consumo] informe_semanal = true`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, time, timedelta, tzinfo
from pathlib import Path
from typing import Any

from bandeja.store import Store, VersionConflict

log = logging.getLogger("bandeja.consumo")

DOC = "consumo-semanal"
HORA = time(7, 0)  # los lunes, desde las 07:00
MAX_INTENTOS = 3
ENTRE_INTENTOS = timedelta(hours=2)
CADUCA_EN_CURSO = timedelta(hours=3)
PUBLICADA, FALLIDA, EN_CURSO = "publicada", "fallida", "en-curso"


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instante(valor: str) -> datetime:
    dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def semana_a_publicar(ahora: datetime, zona: tzinfo | None = None) -> str | None:
    """«AAAA-Wnn» de la semana ISO ya cerrada (la anterior a la de hoy), desde el lunes a las 07:00
    de `zona` (sin ella, la del equipo). El resto de la semana sigue tocando si no se publicó."""
    local = ahora.astimezone(zona)
    if local.weekday() == 0 and local.time() < HORA:
        return None
    anterior = local.date() - timedelta(days=local.weekday() + 7)
    iso = anterior.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def toca(doc: Mapping[str, Any] | None, semana: str, ahora: datetime) -> bool:
    datos = doc["data"] if doc else {}
    previa = str(datos.get("semana", ""))
    if previa > semana:
        return False
    if previa < semana:
        return True
    estado = datos.get("estado")
    ultimo = _instante(datos["ultimo"]) if datos.get("ultimo") else None
    if estado == EN_CURSO:
        caducado = ultimo is None or ahora - ultimo >= CADUCA_EN_CURSO
        return caducado and int(datos.get("intentos") or 0) < MAX_INTENTOS
    if estado == FALLIDA:
        return int(datos.get("intentos") or 0) < MAX_INTENTOS and (
            ultimo is None or ahora - ultimo >= ENTRE_INTENTOS
        )
    return False


def marcar_en_curso(store: Store, semana: str, ahora: datetime, doc: str = DOC) -> bool:
    """Marca el intento antes de lanzarlo (la próxima ronda no lo repite). `False` si otro llegó."""
    previo = store.get("config", doc)
    intentos = (
        int(previo["data"].get("intentos") or 0)
        if previo and previo["data"].get("semana") == semana
        else 0
    )
    try:
        store.set(
            "config",
            doc,
            {"semana": semana, "estado": EN_CURSO, "intentos": intentos + 1, "ultimo": _iso(ahora)},
            previo["version"] if previo else None,
        )
    except VersionConflict:
        return False
    return True


def correr(
    store_path: Path, semana: str, generar: Callable[[], dict[str, Any]], doc: str = DOC
) -> None:
    """Genera el informe y deja el estado (`publicada` o `fallida` con su error). Va en un hilo."""
    store = Store(store_path)
    try:
        resumen = generar()
        estado: dict[str, Any] = {
            "estado": PUBLICADA,
            "resumen": {k: resumen[k] for k in ("ponderados", "cerradas", "a_la_primera", "norte")},
        }
    except Exception as exc:  # no tumba el servidor: se reintenta
        log.exception("consumo %s: fallido", semana)
        estado = {"estado": FALLIDA, "error": str(exc)[:300]}
    previo = store.get("config", doc)
    datos = dict(previo["data"]) if previo else {}
    datos.update(estado, semana=semana, ultimo=_iso(datetime.now(UTC)))
    if estado["estado"] == PUBLICADA:
        datos.pop("error", None)
    try:
        store.set("config", doc, datos, previo["version"] if previo else None)
    except VersionConflict:
        log.warning("consumo %s: el estado cambió mientras corría", semana)
