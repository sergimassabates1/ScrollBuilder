"""Los proveedores de imágenes como integraciones: OpenRouter, fal y OpenAI.

Cada uno es una `Integracion` del paquete (`bandeja.integraciones`): con sus modelos, su tope
mensual en euros, su gasto del mes (el registro de `bandeja.imagen.registro`) y su «Probar» (el
adaptador de verdad). Los declara la extensión `bandeja.imagen_ext` con `Extension.integraciones`;
quien lee las claves fuera del servidor (el generador, el servidor MCP) usa `desde_entorno`.

`CATALOGO` dice cómo se ve cada uno en la web: su grupo, su logo (SVG de
`integraciones_web/logos/`), qué aporta y los pasos del alta con su enlace. Comprobados el
2026-11-25.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from bandeja import i18n
from bandeja import integraciones as base
from bandeja.imagen import local
from bandeja.imagen import registro as registro_imagen
from bandeja.imagen.generador import USD_A_EUR
from bandeja.imagen.proveedores import (
    MODELOS,
    NOMBRES,
    ErrorProveedor,
    crear,
    modelo_por_defecto,
)
from bandeja.integraciones import ErrorIntegracion, Integracion

# El tope mensual de serie de cada proveedor de imágenes; se cambia en Integraciones.
TOPE_DEFECTO_EUR = 30.0

CATALOGO: dict[str, dict[str, Any]] = {
    "openrouter": {
        "categoria": "Imágenes",
        "logo": "openrouter.svg",
        "color": None,
        "descripcion": "Imágenes concepto",
        "alta": [
            {
                "texto": "Crea la cuenta y recarga créditos.",
                "enlace": "https://openrouter.ai/credits",
            },
            {
                "texto": "Crea una clave con un límite de crédito de 30 $: es el tope real si se "
                "filtra.",
                "enlace": "https://openrouter.ai/settings/keys",
            },
            {"texto": "Pégala aquí y guarda.", "enlace": None},
        ],
    },
    "fal": {
        "categoria": "Imágenes",
        "logo": "fal.svg",
        "color": None,
        "descripcion": "Imágenes concepto (alternativa)",
        "alta": [
            {
                "texto": "Crea la cuenta y añade saldo.",
                "enlace": "https://fal.ai/dashboard/billing",
            },
            {"texto": "Crea una clave de API.", "enlace": "https://fal.ai/dashboard/keys"},
            {"texto": "Pégala aquí y guarda.", "enlace": None},
        ],
    },
    "openai": {
        "categoria": "Imágenes",
        "logo": "openai.svg",
        "color": None,
        "descripcion": "Imágenes concepto (alternativa)",
        "alta": [
            {
                "texto": "Crea la cuenta, añade saldo y pon un límite de gasto al proyecto.",
                "enlace": "https://platform.openai.com/settings/organization/billing/overview",
            },
            {"texto": "Crea una clave de API.", "enlace": "https://platform.openai.com/api-keys"},
            {"texto": "Pégala aquí y guarda.", "enlace": None},
        ],
    },
}

# «En este equipo» (`imagen.local`): tu servidor, sin clave obligatoria, sin coste ni tope.
FICHA_LOCAL: dict[str, Any] = {
    "categoria": "Imágenes",
    "logo": "local.svg",
    "color": None,
    "descripcion": "Tu GPU: gratis y sin salir de tu red",
    "alta": [
        {
            "texto": "Instala stable-diffusion.cpp y descarga un modelo abierto.",
            "enlace": "https://github.com/leejet/stable-diffusion.cpp",
        },
        {"texto": "Arranca sd-server con ese modelo (escucha en el puerto 1234).", "enlace": None},
        {"texto": "Guarda aquí su dirección y pulsa «Probar».", "enlace": None},
    ],
}

# `probar(nombre, clave, modelo)` → el crédito de la clave o None. Solo para sustituir el
# adaptador de verdad (los tests de quien integra el paquete).
ProbarImagen = Callable[[str, str, str], Mapping[str, Any] | None]


def integraciones_imagen(
    registro_dir: Path | None = None, probar_imagen: ProbarImagen | None = None
) -> list[Integracion]:
    """Los proveedores de imágenes como `Integracion`. Sin `registro_dir`, no miden gasto; sin
    `probar_imagen`, se prueban con el adaptador de verdad (`bandeja.imagen.proveedores`)."""

    def _probar(nombre: str) -> Callable[[Mapping[str, Any]], base.Prueba]:
        def probar(conf: Mapping[str, Any]) -> base.Prueba:
            clave, modelo = str(conf["clave"]), str(conf.get("modelo") or "")
            try:
                if probar_imagen is not None:
                    credito = probar_imagen(nombre, clave, modelo)
                else:
                    credito = crear(nombre, clave, modelo or None).probar()
            except ErrorProveedor as exc:
                raise ErrorIntegracion(str(exc)) from exc
            return i18n.t("Conectado."), credito

        return probar

    def _gasto(nombre: str) -> Callable[[datetime], Mapping[str, Any]]:
        def gasto(ahora: datetime) -> Mapping[str, Any]:
            g = (registro_imagen.gasto_mes(registro_dir, ahora) if registro_dir else {}).get(
                nombre
            ) or {}
            return {"eur": float(g.get("usd") or 0.0) * USD_A_EUR, "llamadas": g.get("llamadas")}

        return gasto

    def _probar_local(conf: Mapping[str, Any]) -> base.Prueba:
        try:
            servidor = local.Local(conf.get("urlBase"), conf.get("clave"), conf.get("modelo"))
            servidor.probar()
        except (ErrorProveedor, ValueError) as exc:
            raise ErrorIntegracion(str(exc)) from exc
        return i18n.t("Conectado. El servidor responde en {0}.").format(servidor.url_base), None

    en_tu_equipo = Integracion(
        id=local.NOMBRE,
        nombre="En este equipo",
        tipo="imagen",
        ficha=FICHA_LOCAL,
        logos=base.LOGOS,
        activable=True,
        url_defecto=local.URL_DEFECTO,
        validar_url=local.url_local,
        probar=_probar_local,
    )
    return [
        Integracion(
            id=nombre,
            nombre=NOMBRES[nombre],
            tipo="imagen",
            ficha=CATALOGO[nombre],
            logos=base.LOGOS,
            modelos={m: i18n.t(f.nombre) for m, f in modelos.items()},
            modelo_defecto=modelo_por_defecto(nombre),
            tope_defecto_eur=TOPE_DEFECTO_EUR,
            activable=True,
            gasto=_gasto(nombre),
            probar=_probar(nombre),
        )
        for nombre, modelos in MODELOS.items()
    ] + [en_tu_equipo]


def integraciones(ruta: Path, registro_dir: Path | None = None) -> base.Integraciones:
    """Las claves de `ruta` con los proveedores de imágenes: para quien las lee fuera del
    servidor (el generador, el servidor MCP)."""
    return base.Integraciones(ruta, catalogo=integraciones_imagen(registro_dir))


def desde_entorno() -> base.Integraciones:
    """La de `BANDEJA_INTEGRACIONES` (o la de la config del run, o la de por defecto)."""
    return integraciones(base.ruta_de_entorno(), registro_imagen.carpeta_por_defecto())


__all__ = [
    "CATALOGO",
    "TOPE_DEFECTO_EUR",
    "ProbarImagen",
    "desde_entorno",
    "integraciones",
    "integraciones_imagen",
]
