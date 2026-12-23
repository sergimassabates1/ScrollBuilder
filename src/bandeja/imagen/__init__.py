"""Imágenes concepto: `generar()` con proveedores intercambiables.

Para validar visualmente una solución antes de construirla: una sesión genera direcciones, el
usuario elige mirando y la elegida se itera como edición. Lo usa la herramienta `imaginar` del
servidor MCP de la bandeja (`bandeja.imagen_ext`).
"""

from bandeja.imagen.generador import (
    SALIDA_POR_DEFECTO,
    USD_A_EUR,
    ErrorImagen,
    PeticionInvalida,
    Resultado,
    SinProveedor,
    Tanda,
    TopeAlcanzado,
    generar,
    generar_tanda,
)
from bandeja.imagen.proveedores import ErrorProveedor

__all__ = [
    "SALIDA_POR_DEFECTO",
    "USD_A_EUR",
    "ErrorImagen",
    "ErrorProveedor",
    "PeticionInvalida",
    "Resultado",
    "SinProveedor",
    "Tanda",
    "TopeAlcanzado",
    "generar",
    "generar_tanda",
]
