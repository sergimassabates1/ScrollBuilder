"""Historial de estados (`timeline`) de una tarea del tablero.

Funciones puras: ninguna muta su entrada ni toca el tablero. Cada entrada es
`{at, status, by, fuente}` (más `desde`, `saltos`, `to`, `precision` si aplican).
"""

from datetime import UTC, datetime
from typing import Any

from bandeja import i18n


def instante(valor: str) -> datetime:
    dt = datetime.fromisoformat(valor)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


__all__ = [
    "ESTADOS",
    "FUENTES",
    "MAX_ENTRADAS",
    "anadir",
    "compactar",
    "entrada",
    "instante",
    "iso",
]

ESTADOS = frozenset(
    {"pending", "frontier", "running", "blocked-question", "done", "failed", "cancelled"}
)
FUENTES = ("escrito", "inferido", "reconstruido")
MAX_ENTRADAS = 40


def iso(dt: datetime) -> str:
    """Instante en UTC, con `Z` y sin microsegundos (p. ej. `2026-11-17T12:00:00Z`)."""
    return dt.astimezone(UTC).replace(microsecond=0, tzinfo=None).isoformat() + "Z"


def _con_zona(valor: str, campo: str) -> datetime:
    try:
        dt = datetime.fromisoformat(valor)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            i18n.t("`{0}` no es una fecha ISO 8601 válida: {1}").format(campo, repr(valor))
        ) from exc
    if dt.tzinfo is None:
        raise ValueError(f"`{campo}` necesita zona horaria (p. ej. Z): {valor!r}")
    return dt


def entrada(
    at: str,
    status: str,
    by: str,
    fuente: str = "escrito",
    *,
    desde: str | None = None,
    saltos: str | None = None,
    to: str | None = None,
    precision: str | None = None,
) -> dict[str, Any]:
    """Valida y normaliza una entrada del historial. `ValueError` si algo no cuadra."""
    if status not in ESTADOS:
        raise ValueError(i18n.t("estado desconocido: {0}").format(repr(status)))
    if fuente not in FUENTES:
        raise ValueError(f"fuente desconocida: {fuente!r}")
    momento = _con_zona(at, "at")
    if fuente == "inferido" and desde is None:
        raise ValueError(i18n.t("una entrada inferida necesita `desde`"))
    if fuente != "inferido" and desde is not None:
        raise ValueError(i18n.t("`desde` solo se admite en entradas inferidas"))
    resultado: dict[str, Any] = {"at": iso(momento), "status": status, "by": by, "fuente": fuente}
    if desde is not None:
        antes = _con_zona(desde, "desde")
        if antes > momento:
            raise ValueError(i18n.t("`desde` no puede ser posterior a `at`"))
        resultado["desde"] = iso(antes)
    for clave, valor in (("saltos", saltos), ("to", to), ("precision", precision)):
        if valor is not None:
            resultado[clave] = valor
    return resultado


def compactar(timeline: list[dict[str, Any]], maximo: int = MAX_ENTRADAS) -> list[dict[str, Any]]:
    """Recorta el historial a `maximo` entradas y quita estados repetidos seguidos.

    Mientras sobren entradas quita la más antigua que no esté protegida. Protegidas: la
    primera `running`, la última `done`, cada `blocked-question` y la entrada que la cierra
    (la siguiente), para no alterar las esperas. Después quita las que repiten el estado de
    la anterior. Si todas están protegidas, puede quedar por encima de `maximo`.
    """
    lista = list(timeline)
    primera_running = next((e for e in lista if e["status"] == "running"), None)
    ultima_done = next((e for e in reversed(lista) if e["status"] == "done"), None)
    protegidas = [e for e in (primera_running, ultima_done) if e is not None]
    for i, e in enumerate(lista):
        if e["status"] == "blocked-question":
            protegidas.append(e)
            if i + 1 < len(lista):
                protegidas.append(lista[i + 1])
    while len(lista) > maximo:
        quitable = next((e for e in lista if not any(e is p for p in protegidas)), None)
        if quitable is None:
            break
        lista = [e for e in lista if e is not quitable]
    resultado: list[dict[str, Any]] = []
    for e in lista:
        if not resultado or resultado[-1]["status"] != e["status"]:
            resultado.append(e)
    return resultado


def anadir(timeline: list[dict[str, Any]] | None, nueva: dict[str, Any]) -> list[dict[str, Any]]:
    """Lista nueva con `nueva` insertada por `at`; sin cambios si el último estado ya es ese.

    Excepción: si la última es `inferido` del mismo estado y `nueva` es `escrito` (la hora
    exacta), la escrita sustituye a la inferida.
    """
    lista = sorted(timeline or [], key=lambda e: instante(e["at"]))
    if lista and lista[-1]["status"] == nueva["status"]:
        if lista[-1].get("fuente") != "inferido" or nueva.get("fuente") != "escrito":
            return lista
        lista.pop()
    lista.append(nueva)
    lista.sort(key=lambda e: instante(e["at"]))
    return compactar(lista)
