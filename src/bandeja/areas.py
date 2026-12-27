"""Áreas de una tarea (ADR-044): de qué va, y con ella qué skill experta la hace.

Los cargos antiguos (`<proyecto>-cto`, el rol «CTO») siguen en los datos: aquí se
traducen a su área. La web tiene la misma tabla en `web/areas.js` (un test fija que coinciden).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from bandeja import i18n

AREAS: dict[str, str] = {
    "tech": "Tech",
    "producto": "Producto",
    "marketing": "Marketing",
    "legal": "Legal",
    "finanzas": "Finanzas",
    "datos": "Datos",
    "operaciones": "Operaciones",
    "coordinacion": "Coordinación",
}
# Sufijo del responsable → área. El primero de cada área es el agente de rol que la trabaja.
AREA_DE_ROL: dict[str, str] = {
    "cto": "tech",
    "cpo": "producto",
    "disenador": "producto",
    "cmo": "marketing",
    "clo": "legal",
    "cfo": "finanzas",
    "cdo": "datos",
    "coo": "operaciones",
    "cos": "coordinacion",
}
# Nombres de rol guardados que no son su sufijo.
_OTROS_NOMBRES = {"chief of staff": "coordinacion", "diseñador": "producto"}


def area_de_rol(owner: str) -> str:
    """`web-cto` → `tech`; vacío si el responsable no es un rol conocido."""
    return AREA_DE_ROL.get(owner.rsplit("-", 1)[-1], "")


def area_explicita(tarea: Mapping[str, Any]) -> str:
    """El campo `area` si es una de las áreas. Otro valor es la zona de un proyecto: no cuenta."""
    area = tarea.get("area")
    return area if isinstance(area, str) and area in AREAS else ""


def area_de(tarea: Mapping[str, Any]) -> str:
    return area_explicita(tarea) or area_de_rol(str(tarea.get("owner") or ""))


def area_de_sesion(tarea: Mapping[str, Any], owner: str) -> str:
    """El área escrita en la tarea, solo si `owner` es quien la lleva (o es del usuario). Quien la
    revisa entra con otro responsable: ni el agente ni la skill de quien la produjo."""
    return area_explicita(tarea) if tarea.get("owner") in (owner, "yo", None) else ""


def rol_de(area: str) -> str:
    """El sufijo de rol (y nombre del agente) que trabaja el área."""
    return next((rol for rol, a in AREA_DE_ROL.items() if a == area), "")


def nombre_visible(texto: str) -> str:
    """«CTO» o «Chief of Staff» → el nombre de su área; un nombre propio, tal cual."""
    clave = texto.strip().casefold()
    area = AREA_DE_ROL.get(clave) or _OTROS_NOMBRES.get(clave)
    return i18n.t(AREAS[area]) if area else texto


def pista_skill(area: str) -> str:
    """Lo que se le dice a la sesión de una tarea con área y sin agente de rol."""
    return i18n.t(
        "La tarea de esta conversación es del área «{0}»: antes de trabajarla, usa la "
        "skill `bandeja:area-{1}`."
    ).format(i18n.t(AREAS[area]), area)
