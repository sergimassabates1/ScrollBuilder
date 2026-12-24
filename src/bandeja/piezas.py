"""Las piezas del Feed (redactar, valorar, recordatorios, repetidas y aprendizajes), o ninguna.

Quien monta una bandeja con una extensión que ya trae las suyas no las quiere dos veces: la
extensión lo dice con `TRAE_SU_FEED = True` en el módulo que nombra la config (o se apagan con
`[ext.mazo] piezas = false`). Lo que corre fuera del servidor (`bandeja tablero`) no ve las
extensiones: lee la marca que el servidor deja en el store al arrancar.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bandeja.config import Config
    from bandeja.store import Store

CONFIG, DOC = "config", "feed_piezas"


def propias(cfg: Config) -> bool:
    """¿Las pone el Feed? No si la config las apaga u otra extensión trae las suyas."""
    if cfg.ext.get("mazo", {}).get("piezas") is False:
        return False
    for ref in cfg.extensiones:
        modulo = ref.partition(":")[0]
        if modulo.startswith("bandeja."):
            continue
        try:
            if getattr(importlib.import_module(modulo), "TRAE_SU_FEED", False):
                return False
        except ImportError:  # una extensión que no carga no trae nada
            continue
    return True


def marcar(store: Store, activas: bool) -> None:
    doc = store.get(CONFIG, DOC)
    if doc is None:
        if activas:
            store.set(CONFIG, DOC, {"activas": True}, None)
    elif doc["data"].get("activas") is not activas:
        store.set(CONFIG, DOC, {"activas": activas}, doc["version"])


def activas(store: Store) -> bool:
    doc = store.get(CONFIG, DOC)
    return bool(doc and doc["data"].get("activas"))
