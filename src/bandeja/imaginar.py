"""Herramienta `imaginar`: su esquema, su validación y cómo se pinta en el chat.

La generación la hace un proveedor de la capacidad `imagen` (registro de extensiones);
el núcleo no trae ninguno. Aquí solo está lo que necesita la web para pintar una
tarjeta por imagen cuando una sesión la usa (`hilo.py`): validar la entrada, sus fichas y títulos.
"""

from __future__ import annotations

import re
import unicodedata
from typing import TYPE_CHECKING, Any

from bandeja import i18n
from bandeja.preguntas import SERVIDOR

if TYPE_CHECKING:
    pass

HERRAMIENTA = "imaginar"
NOMBRE_COMPLETO = f"mcp__{SERVIDOR}__{HERRAMIENTA}"  # como la ve Claude Code y el stream-json
# dónde escribe los PNG; por defecto, /tmp/bandeja-imagen/<día>
ENV_SALIDA = "BANDEJA_IMAGEN_SALIDA"
N_MAX = 4
TITULO_MAX = 72  # + « (2/4)» cabe en el título de una tarjeta (80)
PROMPT_MAX = 4000
REFERENCIAS_MAX = 8
_EMPRESA = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

_DESCRIPCION = (
    "Genera imágenes concepto (cómo debería verse una pantalla, una demo, una figura…) con el "
    "proveedor de imagen que el usuario activó en Integraciones, y se las enseña en la bandeja "
    "como tarjetas. Úsala para validar visualmente una dirección antes de construirla: el prompt "
    "lleva la marca del proyecto y evita los tics de diseño genéricos (degradados morados, "
    "cristal, tarjetas flotantes). Para 3 direcciones, una sola llamada con `prompts` (una "
    "lista de 1 a {0} prompts distintos): se generan a la vez y tardan lo que la más lenta. "
    "`prompt` con `n` (1 a {0}) da variantes del mismo prompt. La calidad por defecto es el "
    "borrador rápido; «alta» solo para la versión casi final. Para corregir una imagen, vuelve a "
    "llamarla con su ruta en `referencias` y pide solo el cambio: es una edición, no empieza de "
    "cero. Varias en una llamada le salen juntas en una sola publicación para que elija A, B, C o "
    "D: pide así las alternativas de una decisión, y cada tema en su llamada. Si cada opción "
    "necesita explicarse, pásalas como `image` de cada opción de `preguntar`. No sigas con el "
    "brief ni el código hasta que conteste. "
    "Cuesta dinero: hay un tope mensual y, si se alcanza, falla sin gastar."
)
DESCRIPCION = i18n.t(_DESCRIPCION).format(N_MAX)


def descripcion() -> str:
    """`DESCRIPCION` en el idioma de la app."""
    return i18n.t(_DESCRIPCION).format(N_MAX)


ESQUEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "prompt": {
            "type": "string",
            "maxLength": PROMPT_MAX,
            "description": i18n.t(
                "Qué imagen generar (o qué cambiar en la referencia), concreto. "
                "Usa `prompt` o `prompts`, no los dos."
            ),
        },
        "prompts": {
            "type": "array",
            "minItems": 1,
            "maxItems": N_MAX,
            "items": {"type": "string", "maxLength": PROMPT_MAX},
            "description": i18n.t(
                "Varias direcciones distintas a la vez, una imagen por prompt y en su "
                "orden (p. ej. 3 para que el usuario elija). "
                "Más rápido que una llamada por dirección."
            ),
        },
        "referencias": {
            "type": "array",
            "maxItems": REFERENCIAS_MAX,
            "items": {"type": "string"},
            "description": i18n.t(
                "Opcional: rutas de imágenes (png, jpg, webp) que editar o seguir."
            ),
        },
        "n": {
            "type": "integer",
            "minimum": 1,
            "maximum": N_MAX,
            "default": 1,
            "description": i18n.t("Variantes de `prompt` (con `prompts`, una por prompt)."),
        },
        "calidad": {
            "type": "string",
            "enum": ["media", "alta"],
            "default": "media",
            "description": i18n.t(
                "«media», el borrador rápido (por defecto). «alta» tarda y cuesta más: "
                "solo para la versión casi final, si se pide."
            ),
        },
        "tamano": {
            "type": "string",
            "default": "1024x1024",
            "description": i18n.t(
                "ANCHOxALTO en múltiplos de 16 (p. ej. 1536x1024 para una pantalla)."
            ),
        },
        "titulo": {
            "type": "string",
            "maxLength": TITULO_MAX,
            "description": i18n.t("Título corto de la tarjeta, una línea."),
        },
        "empresa": {
            "type": "string",
            "description": i18n.t("Opcional: id del proyecto (scope), para el gasto."),
        },
    },
    "required": ["titulo"],  # y `prompt` o `prompts`: lo comprueba `validar`
}


class ImaginarInvalido(ValueError):
    """La entrada de `imaginar` no vale; el mensaje dice qué corregir."""


def _una_linea(valor: Any, donde: str, maximo: int) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise ImaginarInvalido(i18n.t("`{0}` debe ser un texto no vacío").format(donde))
    limpio = valor.strip()
    if len(limpio) > maximo:
        demasiado = i18n.t("`{0}` supera {1} caracteres ({2})")
        raise ImaginarInvalido(demasiado.format(donde, maximo, len(limpio)))
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in limpio):
        raise ImaginarInvalido(
            i18n.t("`{0}` no puede llevar saltos de línea ni caracteres de control").format(donde)
        )
    return limpio


def _prompt(valor: Any, donde: str) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise ImaginarInvalido(i18n.t("`{0}` debe ser un texto no vacío").format(donde))
    if len(valor) > PROMPT_MAX:
        raise ImaginarInvalido(i18n.t("`{0}` supera {1} caracteres").format(donde, PROMPT_MAX))
    return valor.strip()


def validar(entrada: Any) -> dict[str, Any]:
    """La entrada normalizada o `ImaginarInvalido`. `prompts` queda siempre como lista (con
    `prompt`, de uno) y `n` son las imágenes de cada prompt. Lo que no mira aquí (tamaño, que
    existan las referencias) lo valida el proveedor al generar."""
    if not isinstance(entrada, dict):
        raise ImaginarInvalido(i18n.t("los argumentos deben ser un objeto con `prompt` y `titulo`"))
    varios = entrada.get("prompts")
    if varios is not None and entrada.get("prompt") is not None:
        raise ImaginarInvalido(i18n.t("usa `prompt` o `prompts`, no los dos"))
    if varios is not None:
        if not isinstance(varios, list) or not 1 <= len(varios) <= N_MAX:
            raise ImaginarInvalido(
                i18n.t("`prompts` debe ser una lista de 1 a {0} textos").format(N_MAX)
            )
        prompts = [_prompt(x, f"prompts[{i}]") for i, x in enumerate(varios)]
    else:
        prompts = [_prompt(entrada.get("prompt"), "prompt")]
    refs = entrada.get("referencias", [])
    if refs is None:
        refs = []
    if not isinstance(refs, list) or not all(isinstance(r, str) and r.strip() for r in refs):
        raise ImaginarInvalido(i18n.t("`referencias` debe ser una lista de rutas"))
    if len(refs) > REFERENCIAS_MAX:
        raise ImaginarInvalido(i18n.t("`referencias`: como mucho {0}").format(REFERENCIAS_MAX))
    n = entrada.get("n", 1)
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= N_MAX:
        raise ImaginarInvalido(i18n.t("`n` debe ser un entero de 1 a {0}").format(N_MAX))
    if varios is not None and n != 1:
        raise ImaginarInvalido(i18n.t("con `prompts`, `n` es 1: una imagen por prompt"))
    calidad = entrada.get("calidad", "media")
    if calidad not in ("media", "alta"):
        raise ImaginarInvalido(i18n.t("`calidad` debe ser media o alta"))
    tamano = entrada.get("tamano", "1024x1024")
    if not isinstance(tamano, str):
        raise ImaginarInvalido(i18n.t("`tamano` debe ser ANCHOxALTO"))
    empresa = entrada.get("empresa")
    if empresa is not None and (not isinstance(empresa, str) or not _EMPRESA.match(empresa)):
        raise ImaginarInvalido(
            i18n.t("`empresa` debe ser el id de un scope (minúsculas y guiones)")
        )
    return {
        "prompts": prompts,
        "referencias": [r.strip() for r in refs],
        "n": n,
        "calidad": calidad,
        "tamano": tamano.strip(),
        "titulo": _una_linea(entrada.get("titulo"), "titulo", TITULO_MAX),
        "empresa": empresa,
    }


def pedidas(validado: dict[str, Any]) -> int:
    return len(validado["prompts"]) * int(validado["n"])


def titulo_de(titulo: str, i: int, n: int) -> str:
    return titulo if n == 1 else f"{titulo} ({i}/{n})"


def fichas(validado: dict[str, Any]) -> list[dict[str, str]]:
    """Lo que `hilo.py` sabe de cada tarjeta antes del resultado (sin id todavía)."""
    n = pedidas(validado)
    return [
        {"clase": "imagen", "titulo": titulo_de(validado["titulo"], i, n), "nota": ""}
        for i in range(1, n + 1)
    ]


def nota(segundos: float) -> str:
    """Lo que dice cada tarjeta: cuánto tardó su imagen («En 12 s»)."""
    return i18n.t("En {0} s").format(f"{segundos:.0f}")
