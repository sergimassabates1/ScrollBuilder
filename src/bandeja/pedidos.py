"""Qué pidió la persona y con qué prueba se le entrega.

Lo que Claude crea en una conversación de la persona es un encargo suyo si su `source` no nombra
a Claude. `from` y `epic` solo descartan cuando no hay `source`: una tarea que la persona pidió
puede salir de otra. Y un encargo no se entrega sin algo que ella pueda abrir: una captura, un
vídeo, un dibujo, una demo o un enlace en vivo.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from bandeja import i18n

# El «quién» de un `source` («ia:cto» → «ia») que no es la persona.
NO_SON_LA_PERSONA = frozenset(
    {"ia", "agente", "agent", "claude", "revision", "auditoria", "hallazgo", "triaje"}
)
_PLANES = ("epic", "plan-epic", "recordatorio")
_URL = re.compile(r"https?://[^\s<>\"'«»]+")
# Ahí está el código, no el resultado.
_NO_SON_EL_PRODUCTO = ("github.com", "gitlab.com", "bitbucket.org")


def encargo(t: dict[str, Any]) -> bool:
    """¿Es un encargo de la persona? `t`: una tarea creada en una conversación suya."""
    if t.get("owner") == "yo" or t.get("kind") in _PLANES:
        return False
    quien = str(t.get("source") or "").split(":", 1)[0].strip().lower()
    if quien:
        return quien not in NO_SON_LA_PERSONA
    # sin `source`, lo que Claude parte de otra tarea no se pidió así
    return not (t.get("from") or t.get("epic"))


def en_vivo(url: str) -> bool:
    """¿Lo puede abrir la persona desde su móvil y ver el resultado?"""
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:  # una dirección a medias («http://[::»)
        return False
    if any(host == h or host.endswith(f".{h}") for h in _NO_SON_EL_PRODUCTO):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # un nombre con su dominio: ni `localhost` ni abreviaturas como `127.1`
        dominio = host.rsplit(".", 1)[-1]
        return "." in host and not dominio.isdigit() and dominio not in ("local", "localhost")
    return not (ip.is_loopback or ip.is_unspecified)


def enlace(entrega: dict[str, Any]) -> str | None:
    """El primer enlace en vivo de la evidencia: una línea que es solo la dirección. Una URL
    citada dentro de la salida de una orden no es «pruébalo aquí»."""
    check = entrega.get("check")
    evidencia = check.get("evidence") if isinstance(check, dict) else None
    for texto in evidencia if isinstance(evidencia, list) else [evidencia]:
        if isinstance(texto, str) and _URL.fullmatch(url := texto.strip()) and en_vivo(url):
            return url
    return None


def hay_prueba(entrega: Any, meta: Callable[[str], dict[str, Any] | None]) -> bool:
    """¿La entrega lleva algo que abrir? Un concepto generado no: es lo que podría haber."""
    if not isinstance(entrega, dict):
        return False
    ids = entrega.get("visuales")
    for vid in ids if isinstance(ids, list) else []:
        m = meta(str(vid))
        if not m or m.get("origen") == "generada":
            continue
        if m.get("clase") != "url" or en_vivo(str(m.get("url") or "")):
            return True
    return enlace(entrega) is not None


def _entregada(t: dict[str, Any]) -> bool:
    lane = t.get("lane")
    if t.get("status") == "done":
        return True
    return t.get("status") == "running" and isinstance(lane, dict) and bool(lane.get("entregada"))


def motivo_sin_prueba(
    tid: str,
    antes: dict[str, Any],
    despues: dict[str, Any],
    meta: Callable[[str], dict[str, Any] | None],
) -> str | None:
    """Por qué no vale dejar así un encargo de la persona, o `None`. Se pide al entregarlo; a
    lo que ya estaba entregado (quien revisa anota su comprobación) solo se le impide perder la
    prueba que tenía."""
    if despues.get("owner") == "yo" or despues.get("kind") in _PLANES or not _entregada(despues):
        return None
    if _entregada(antes) and not hay_prueba(antes.get("deliverable"), meta):
        return None
    if hay_prueba(despues.get("deliverable"), meta):
        return None
    return i18n.t(
        "tasks/{0}: es un encargo de la persona y se entrega con algo que ella pueda abrir. "
        "Saca una captura (o un vídeo) de lo ya desplegado y enséñala con "
        "`mcp__bandeja__mostrar` (`para`: «prueba», `origen`: «captura»); si no se ve porque es "
        "algo interno, dibuja un antes → después con sus cifras en un HTML o SVG (`origen`: "
        "«dibujo»). Pon el id que te devuelve en `deliverable.visuales`, en esta misma "
        "escritura. También vale un enlace en vivo, solo en su línea de "
        "`deliverable.check.evidence` (un PR o localhost no)."
    ).format(tid)
