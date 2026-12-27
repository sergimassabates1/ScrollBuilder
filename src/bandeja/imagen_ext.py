"""La extensión «Imágenes» de la bandeja: `imaginar` y sus proveedores.

`imaginar` genera imágenes concepto (cómo debería verse una pantalla, una demo, una figura…) con
el proveedor de imagen que el usuario activó en Integraciones (OpenRouter, fal u OpenAI) y deja
cada imagen como tarjeta, igual que `mostrar`: la copia va al almacén de visuales y la respuesta
lleva su id. Lleva también la ruta de cada PNG, para iterar: se pasa como referencia en la
siguiente llamada y la nueva es una edición de esa.

Rápido por defecto: `prompts` lleva de 1 a 4 direcciones distintas que se generan a la
vez (un hilo por prompt) y salen en su orden; la calidad por defecto es el borrador. Cada tarjeta
y la respuesta dicen los segundos. Las referencias pasan la misma validación que `mostrar`.

La extensión aporta tres cosas:
- el proveedor de la capacidad `imagen` (`GeneradorImagen`): el servidor MCP del paquete lista
  `imaginar` solo si hay uno, y la regla de «enseña una imagen concepto antes de construir algo
  visual» se añade sola;
- los tres proveedores en Integraciones (`Extension.integraciones`, `imagen.catalogo`), con su tope
  mensual en euros y su gasto del mes;
- los permisos: `imaginar` permitida y el registro de gasto, que las sesiones no editan (vaciarlo
  saltaría el tope mensual).

El gasto se anota en `[ext.imagen] registro` (por defecto `<datos>/imagenes`; `BANDEJA_IMAGEN_
REGISTRO` manda sobre la config). Se carga con `extensiones = ["bandeja.imagen_ext:extension"]`
junto a `bandeja.integraciones_ext:extension`, que es la vista donde se ponen las claves.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bandeja import i18n, integraciones
from bandeja.extensiones import Extension, Nucleo, Proveedor
from bandeja.imagen import (
    SALIDA_POR_DEFECTO,
    Resultado,
    generar_tanda,
    registro,
)
from bandeja.imagen.catalogo import ProbarImagen, integraciones_imagen
from bandeja.imaginar import (
    DESCRIPCION,
    ENV_SALIDA,
    ESQUEMA,
    HERRAMIENTA,
    NOMBRE_COMPLETO,
    ImaginarInvalido,
    fichas,
    nota,
    pedidas,
    titulo_de,
    validar,
)

if TYPE_CHECKING:
    from bandeja.config import Config
    from bandeja.visuales import Visuales

NOMBRE = "imagen"
VERBOS_QUE_ESCRIBEN = ("rm", "mv", "cp", "truncate", "sed -i", "tee")

__all__ = [
    "DESCRIPCION",
    "ENV_SALIDA",
    "ESQUEMA",
    "HERRAMIENTA",
    "NOMBRE",
    "NOMBRE_COMPLETO",
    "GeneradorImagen",
    "ImaginarInvalido",
    "ejecutar",
    "extension",
    "fichas",
    "nota",
    "pedidas",
    "registro_de",
    "respuesta",
    "salida",
    "titulo_de",
    "validar",
]


def registro_de(cfg: Config | None) -> Path:
    """Dónde se anota el gasto: `BANDEJA_IMAGEN_REGISTRO`, `[ext.imagen] registro` o
    `<datos>/imagenes`."""
    if os.environ.get(registro.ENV_REGISTRO):
        return registro.carpeta_por_defecto()
    if cfg is None:
        return registro.carpeta_por_defecto()
    ruta = cfg.ext.get(NOMBRE, {}).get("registro")
    return Path(str(ruta)).expanduser() if ruta else cfg.data_dir / "imagenes"


def _claves(cfg: Config | None) -> Path:
    """Las claves: la del entorno si la pasó quien lanzó el servidor MCP; si no, la de la config."""
    if os.environ.get(integraciones.ENV) or cfg is None:
        return integraciones.ruta_de_entorno()
    return integraciones.ruta_de(cfg)


def respuesta(
    resultados: list[Resultado],
    ids: list[str],
    pedidas: int | None = None,
    segundos: float | None = None,
    fallos: list[str] | None = None,
    numeros: list[int] | None = None,
    origenes: list[str] | None = None,
) -> str:
    """Corta, con cada id (`visuales.ID_EN_RESPUESTA`), la ruta para iterar sobre ella y sus
    segundos (` · 12 s`, que `hilo.py` pone en la tarjeta). `segundos` es lo que tardó la tanda
    entera; si el proveedor dio menos de las `pedidas` (`n` es un máximo), lo dice, y también
    qué direcciones fallaron."""
    r0 = resultados[0]
    coste = sum(r.coste_usd for r in resultados)
    nums = numeros or list(range(1, len(resultados) + 1))  # con `prompts`, el de la dirección
    pares = zip(nums, resultados, ids, strict=True)
    lineas = [f"{i}. (visual {vid}) {r.ruta} · {r.segundos:.0f} s" for i, r, vid in pares]
    total = segundos if segundos is not None else max(r.segundos for r in resultados)
    k = len(resultados)
    cuantas = i18n.t("{0} imagen" if k == 1 else "{0} imágenes").format(k)
    if pedidas is not None and k < pedidas:
        cuantas += i18n.t(" ({0} de {1} pedidas)").format(k, pedidas)
    cabeza = i18n.t(
        "{0} en {1} s con {2} ({3}), calidad {4}, unos {5} USD. El usuario las ve como tarjetas "
        "en la bandeja; no repitas las rutas."
    ).format(cuantas, f"{total:.0f}", r0.proveedor, r0.modelo, r0.calidad, f"{coste:.2f}")
    fallidas = [i18n.t("No salió: {0}").format(f) for f in fallos or []]
    return (
        "\n".join([cabeza, *lineas, *(origenes or []), *fallidas])
        + "\n"
        + i18n.t(
            "Para corregir una, vuelve a llamar a `imaginar` con su ruta en `referencias`; para "
            "que elija entre varias, ponlas como `image` en las opciones de `preguntar` y espera "
            "su respuesta antes de seguir con el brief o el código."
        )
    )


def salida() -> Path:
    base = os.environ.get(ENV_SALIDA)
    return (Path(base) if base else SALIDA_POR_DEFECTO) / f"{datetime.now(UTC):%Y-%m-%d}"


def ejecutar(entrada: Any, vis: Visuales, cfg: Config | None = None) -> str:
    """Valida, genera (las direcciones de `prompts`, a la vez) y guarda cada imagen como visual.
    Errores: `ImaginarInvalido`, `VisualInvalido` (una referencia), `ErrorImagen` y
    `ErrorProveedor` (este, solo si fallan todas)."""
    from bandeja.imagen.catalogo import integraciones as claves_de
    from bandeja.visuales import linea_origen

    v = validar(entrada)
    refs = [vis.fichero(r) for r in v["referencias"]]  # la misma validación que `mostrar`
    carpeta = registro_de(cfg)
    tanda = generar_tanda(
        v["prompts"],
        refs,
        n=v["n"],
        calidad=v["calidad"],
        tamano=v["tamano"],
        empresa=v["empresa"],
        salida=salida(),
        integraciones=claves_de(_claves(cfg), carpeta),
        registro_dir=carpeta,
    )
    resultados = [r for rs in tanda.resultados for r in rs]
    if len(v["prompts"]) > 1:
        # Varias direcciones: cada imagen lleva el número de la suya, aunque falle otra: si cae la
        # 2, la 3 sigue siendo la «(3/3)».
        numeros = [i for i, rs in enumerate(tanda.resultados, 1) for _ in rs]
        total = len(v["prompts"])
    else:  # `n` es un máximo para el proveedor: se numeran las reales
        numeros = list(range(1, len(resultados) + 1))
        total = len(resultados)
    metas = []
    for i, r in zip(numeros, resultados, strict=True):
        metas.append(
            vis.guardar_fichero(
                r.ruta, titulo_de(v["titulo"], i, total), nota(r.segundos), de_confianza=True
            )
        )
    ids = [m["id"] for m in metas]
    fallos = [
        i18n.t("la dirección {0} ({1})").format(i, exc)
        for i, exc in enumerate(tanda.errores, 1)
        if exc is not None
    ]
    origenes = [linea_origen(m) for m in metas]
    return respuesta(resultados, ids, pedidas(v), tanda.segundos, fallos, numeros, origenes)


class GeneradorImagen:
    """El objeto del proveedor `imagen` (`Proveedor.crear` lo devuelve): la herramienta
    `imaginar` del servidor MCP llama a `ejecutar(entrada, visuales)`. `conf` lleva la `cfg` del
    servidor si la hay (de ahí salen las claves y el registro de gasto)."""

    def __init__(self, conf: Any = None) -> None:
        self.conf = dict(conf or {})

    def ejecutar(self, entrada: Any, vis: Visuales) -> str:
        return ejecutar(entrada, vis, self.conf.get("cfg"))


def extension(cfg: Config, *, probar_imagen: ProbarImagen | None = None) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.imagen_ext:extension"]`. `probar_imagen`
    sustituye el «Probar» de verdad (para tests de quien integra el paquete)."""
    carpeta = registro_de(cfg)

    def _integraciones(n: Nucleo) -> list[integraciones.Integracion]:
        return integraciones_imagen(registro_de(n.cfg), probar_imagen)

    # El gasto lo juzga el tope mensual: las sesiones no editan el registro (vaciarlo lo saltaría).
    gasto = [f"Edit(/{carpeta}/**)"]
    gasto += [f"Bash({v} *{carpeta.parent.name}/{carpeta.name}*)" for v in VERBOS_QUE_ESCRIBEN]
    return Extension(
        nombre=NOMBRE,
        proveedores=[
            Proveedor(
                id="bandeja-imagen",
                nombre=i18n.t("OpenRouter, fal, OpenAI o tu equipo"),
                capacidad="imagen",
                crear=GeneradorImagen,
                recomendado=True,
            )
        ],
        integraciones=_integraciones,
        # El tope mensual vive en el generador (otro proceso), no en el permiso.
        permisos_allow=[NOMBRE_COMPLETO],
        permisos_deny=gasto,
    )
