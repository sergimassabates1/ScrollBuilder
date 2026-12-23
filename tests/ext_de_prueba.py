"""Extensiones de prueba: se cargan por «modulo:objeto» desde la config, como las de verdad."""

from __future__ import annotations

from bandeja.config import Config
from bandeja.extensiones import Extension

cerrada = Extension(
    nombre="cerrada",
    colecciones=["secretos", "cuentas"],
    privadas=["secretos"],
    protegidos=[("cuentas", "saldo")],
)


def fabrica(cfg: Config) -> Extension:
    """Una fábrica `(cfg) -> Extension`: lee su sección `[ext.fabricada]`."""
    return Extension(
        nombre="fabricada",
        reglas=[str(cfg.ext.get("fabricada", {}).get("regla", "sin regla"))],
    )


no_es_extension = 42
