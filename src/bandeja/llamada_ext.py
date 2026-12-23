"""La extensión «Llamada» de la bandeja.

Por ahora aporta lo que hace falta para probar la llamada sin clave: el proveedor `falso` de la
capacidad `llamada` (`bandeja.llamada.falso`), que solo existe con `BANDEJA_LLAMADA_FALSA=1` o
`[ext.llamada] falsos = true`. Las rutas, la web y los motores Gemini y Qwen llegan con las hijas
siguientes. Se carga con `extensiones = ["bandeja.llamada_ext:extension"]`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from bandeja.extensiones import Extension
from bandeja.llamada import falso

if TYPE_CHECKING:
    from bandeja.config import Config

NOMBRE = "llamada"


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.llamada_ext:extension"]`."""
    return Extension(
        nombre=NOMBRE, proveedores=[falso.proveedor()] if falso.habilitado(cfg) else []
    )
