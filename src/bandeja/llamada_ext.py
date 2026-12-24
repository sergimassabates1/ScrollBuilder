"""La extensión «Llamada» de la bandeja.

Aporta:
- los **motores** de la capacidad `llamada` (`Extension.proveedores`): Gemini Live y Qwen Omni, cada
  uno con su `MotorLlamada` (`bandeja.llamada.gemini`, `bandeja.llamada.qwen`), y el `falso` de
  las pruebas (`bandeja.llamada.falso`), que solo existe con `BANDEJA_LLAMADA_FALSA=1` o
  `[ext.llamada] falsos = true`;
- su **alta en Integraciones** (`Extension.integraciones`): la clave de cada proveedor, su tope
  mensual, su gasto estimado por tokens y «Probar». Cada uno lleva su casilla de **sí explícito**
  (`bandeja.llamada.consentimiento`): sin ella guardada, no se emite token ni ticket.

`[ext.llamada] guardar_audio` (apagado de serie) dice si se guarda el audio de las llamadas; una
llamada a un tercero no lo guarda nunca. Las rutas, la web y las herramientas llegan con las hijas
siguientes. Se carga con `extensiones = ["bandeja.llamada_ext:extension"]`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any

from bandeja import integraciones as base
from bandeja.extensiones import Extension, Nucleo, Proveedor, Trabajo
from bandeja.imagen.proveedores import ErrorProveedor
from bandeja.integraciones import ErrorIntegracion, Integracion
from bandeja.llamada import consentimiento, falso, gemini, live
from bandeja.llamada import qwen as llamada_qwen

if TYPE_CHECKING:
    from bandeja.config import Config
    from bandeja.store import Store

NOMBRE = "llamada"
TOPE_DEFECTO_VOZ_EUR = 20.0  # la facturación de Google, con su tope de 20 € al mes
# La voz de la llamada: qué proveedores hay y cómo se llaman en Integraciones. Su gasto se estima
# con los tokens de cada llamada.
VOZ = {"gemini": {"nombre": "Gemini"}, "qwen": {"nombre": "Qwen Omni"}}
GASTO_VOZ_URL = "https://aistudio.google.com/usage"
GASTO_VOZ_URLS = {
    "gemini": GASTO_VOZ_URL,
    "qwen": "https://modelstudio.console.alibabacloud.com/",
}
# Cómo se ve cada uno en Integraciones: como `bandeja.integraciones.CATALOGO`. Los logos
# están en `integraciones_web/logos/`. Enlaces comprobados el 2026-11-25.
CATALOGO: dict[str, dict[str, Any]] = {
    "qwen": {
        "categoria": "Modelos de IA",
        "logo": "qwen.svg",
        "color": None,
        "descripcion": "Voz de la llamada (Qwen Omni Realtime, de Alibaba Cloud)",
        "alta": [
            {
                "texto": (
                    "Entra en Alibaba Cloud Model Studio (región Singapur) y crea una clave de API "
                    "(DashScope)."
                ),
                "enlace": "https://modelstudio.console.alibabacloud.com/",
            },
            {"texto": "Pégala aquí y guarda.", "enlace": None},
        ],
    },
    "gemini": {
        "categoria": "Modelos de IA",
        "logo": "gemini.svg",
        "color": None,
        "descripcion": "Voz de la llamada (Gemini Live)",
        "alta": [
            {
                "texto": "Entra en Google AI Studio con tu cuenta y crea una clave de API.",
                "enlace": "https://aistudio.google.com/apikey",
            },
            {"texto": "Pégala aquí y guarda.", "enlace": None},
        ],
    },
}


def integraciones_voz(
    *,
    store: Store | None = None,
    scopes: Any = None,
    previo: bool = False,
    logos: str = "",
) -> list[Integracion]:
    """La voz de la llamada como `Integracion` (Gemini y Qwen). Sin `store`, no mide gasto.

    `previo`: la persona ya dio su sí a enviar su voz y su contexto antes de que existiera la
    casilla (la bandeja de su dueño): no se le vuelve a pedir. Para cualquier otra instalación es
    `False`: la casilla es obligatoria y sin ella no se emite token ni ticket. `logos`: URL base
    de los logos (vacía: los del paquete)."""

    def _probar_voz(nombre: str) -> Callable[[Mapping[str, Any]], base.Prueba]:
        c = consentimiento.consentimiento(nombre, previo=previo)

        def probar(conf: Mapping[str, Any]) -> base.Prueba:
            try:
                consentido = c.vigente(conf)
                if nombre == "gemini":  # emitir un token valida la clave, sin audio
                    return live.probar(
                        str(conf["clave"]), scopes=scopes, consentido=consentido
                    ), None
                consentimiento.exigir(nombre, consentido)
                return llamada_qwen.probar(str(conf["clave"])), None  # abre la conexión, sin audio
            except (ErrorProveedor, consentimiento.SinConsentimiento, gemini.ErrorGoogle) as exc:
                raise ErrorIntegracion(str(exc)) from exc

        return probar

    def _gasto_voz(nombre: str) -> Callable[[datetime], Mapping[str, Any]]:
        motores = (gemini.MODELO,) if nombre == "gemini" else llamada_qwen.MODELOS_QWEN

        def gasto(ahora: datetime) -> Mapping[str, Any]:
            return live.gasto_mes(store, ahora, motores) if store is not None else {}

        return gasto

    return [
        Integracion(
            id=nombre,
            nombre=datos["nombre"],
            tipo="modelos",
            ficha=CATALOGO[nombre],
            logos=logos,
            tope_defecto_eur=TOPE_DEFECTO_VOZ_EUR,
            estimado=True,
            gasto_url=GASTO_VOZ_URLS.get(nombre, GASTO_VOZ_URL),
            gasto=_gasto_voz(nombre),
            probar=_probar_voz(nombre),
            consentimiento=consentimiento.consentimiento(nombre, previo=previo),
        )
        for nombre, datos in VOZ.items()
    ]


def motores() -> list[Proveedor]:
    """Los motores de voz con nube: `gemini` y `qwen`, proveedores de la capacidad `llamada`."""
    from bandeja.llamada.motor import CAPACIDAD

    return [
        Proveedor(
            id=gemini.ID,
            nombre="Gemini Live",
            capacidad=CAPACIDAD,
            crear=lambda conf: gemini.MotorGemini(),
            tipo="nube",
            descripcion="La voz de Google: el navegador habla directo con ella con un token "
            "efímero.",
            necesita_clave=True,
            enlace_clave=CATALOGO["gemini"]["alta"][0]["enlace"],
            modelo=gemini.MODELO,
        ),
        Proveedor(
            id=llamada_qwen.ID,
            nombre="Qwen Omni",
            capacidad=CAPACIDAD,
            crear=llamada_qwen.MotorQwen,
            tipo="nube",
            descripcion="La voz de Alibaba Cloud: el núcleo hace de puente y la clave no sale de "
            "este equipo.",
            necesita_clave=True,
            enlace_clave=CATALOGO["qwen"]["alta"][0]["enlace"],
            modelo=llamada_qwen.MODELO,
        ),
    ]


async def _borrar_audios_caducados(n: Nucleo, ahora: datetime) -> bool:
    carpeta = n.cfg.adjuntos.parent  # la carpeta de datos locales donde se guarda el audio
    if not (carpeta / live.AUDIO_CARPETA).is_dir():
        return False
    return await asyncio.to_thread(live.limpiar_audios, carpeta, ahora) > 0


def trabajo_limpieza() -> Trabajo:
    """Borra a diario los audios de llamada de más de 30 días (lo que promete el consentimiento),
    se guarde o no otro después y esté `guardar_audio` encendido o apagado."""
    return Trabajo("borrar-audios", _borrar_audios_caducados, cada_minutos=24 * 60)


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.llamada_ext:extension"]`."""

    def integraciones(n: Nucleo) -> list[Integracion]:
        return integraciones_voz(store=n.store, scopes=n.cfg.scopes)

    return Extension(
        nombre=NOMBRE,
        proveedores=[*motores(), *([falso.proveedor()] if falso.habilitado(cfg) else [])],
        integraciones=integraciones,
        trabajos=[trabajo_limpieza()],
    )
