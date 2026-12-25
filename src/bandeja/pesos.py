"""La escala de pesos por modelo: cuánto pesa un token de cada modelo en el límite de uso.

Es la ÚNICA escala de la bandeja: la usan Ajustes (`bandeja.modelos`) y cualquier
extensión que mida el gasto (un gráfico de uso, un reparto entre proyectos). Un test
(`tests/test_pesos.py`) impide que otro módulo escriba la suya.

Unidad: 1 = un token de Sonnet (entrada, salida o escritura de caché).

De dónde sale (medido sobre el uso real de una semana, 23-30 nov 2026). Anthropic NO publica cuánto
pesa cada modelo ni cada tipo de token en el límite de Pro/Max: su documentación dice solo que el
límite semanal es «compartido entre todos los modelos» (https://code.claude.com/docs/en/costs). Todo
lo de abajo es una ESTIMACIÓN, no un dato oficial:

* **Opus 2, Sonnet 1**: proporción de los precios de lista de la API (Opus 5.5 4/20 USD por millón
  de tokens de entrada/salida, Sonnet 5.5 2/10;
  https://platform.claude.com/docs/en/about-claude/pricing, 30-nov-2026). Que el límite siga el
  precio es una hipótesis. Los datos medidos (semana 23-30 nov) no la contradicen pero tampoco la
  confirman: Opus/Sonnet sale entre 0,5 y 2-3 (intervalo del 90 %).
* **Haiku 0,35**: MEDIDO el 17-12-2026 (ventanas controladas; rango del 90 %: 0,22 a 0,59).
  Sustituye al 0,05 del precio de lista,
  que infravaloraba a Haiku unas 7 veces. Son pocas ventanas: el peso sigue siendo una estimación.
* **Fable 4**: solo precio (Fable 5.2: 8/40 USD, cuatro veces Sonnet). Sin uso en la muestra.
* **Caché leída 0,05**: pista oficial más dato compatible. La documentación dice que Claude Code
  «re-reads that history at the cached token rate» y que una pregunta de una línea en una sesión
  larga «still draws usage for the whole conversation» (mismo enlace de costs): la caché leída
  sí cuenta, al precio de la caché leída, que es 0,05 veces la entrada en Opus y Sonnet 5.5. El
  dato medido prefiere un peso menor (el mejor ajuste es 0; R² con Opus 2 en ventanas de 3 h:
  0,89 con 0, 0,84 con 0,05, 0,80 con 0,1) y deja fuera 0,1 con intervalo del 90 % de 0 a 0,03-0,05.
  Se elige 0,05: es lo que dice la fuente y cae en el intervalo.
* **Entrada, salida y escritura de caché pesan lo mismo (1)**: SUPUESTO. El precio de lista pone
  la salida a 5 veces la entrada y la escritura de caché a 1,25; el dato no los distingue (con
  esos pesos el ajuste es parecido), así que se mantiene la simplicidad.
"""

from __future__ import annotations

# Orden = de menos a más pesado. Los alias son los de `claude --model` (`modelos.MODELOS`).
PESOS: dict[str, float] = {"haiku": 0.35, "sonnet": 1.0, "opus": 2.0, "fable": 4.0}
PESO_CACHE_READ = 0.05
PESO_DESCONOCIDO = (
    1.0  # un modelo que no es de esta lista cuenta como Sonnet: no se inventa un peso
)


def peso_modelo(modelo: str) -> float:
    """Peso de un modelo por su alias o su id (`claude-opus-5-5`)."""
    nombre = modelo.lower()
    for clave, peso in PESOS.items():
        if clave in nombre:
            return peso
    return PESO_DESCONOCIDO


def familia(modelo: str) -> str:
    """«Opus», «Sonnet», «Haiku» o «Fable» por el alias o el id del modelo; si no, «Otros»."""
    nombre = modelo.lower()
    for clave in ("opus", "sonnet", "haiku", "fable"):
        if clave in nombre:
            return clave.capitalize()
    return "Otros"


def ponderado(modelo: str, tokens: tuple[int, int, int, int]) -> float:
    """`ponderar` con los tokens en el orden (input, output, cacheRead, cacheWrite)."""
    inp, out, cr, cw = tokens
    return ponderar(modelo, input=inp, output=out, cache_write=cw, cache_read=cr)


def ponderados_por_modelo(por_modelo: dict[str, dict[str, int]]) -> float:
    """Los tokens de `bandeja coste` (`byModel`) ponderados con la misma escala."""
    total = 0.0
    for modelo, t in por_modelo.items():
        tokens = (t.get("input", 0), t.get("output", 0), t.get("cacheRead", 0))
        total += ponderado(modelo, (*tokens, t.get("cacheWrite", 0)))
    return total


def ponderar(
    modelo: str,
    *,
    input: int | float = 0,
    output: int | float = 0,
    cache_write: int | float = 0,
    cache_read: int | float = 0,
) -> float:
    """Tokens ponderados: peso del modelo · (entrada + salida + escritura de caché + PESO_CACHE_READ
    · caché leída)."""
    return peso_modelo(modelo) * (input + output + cache_write + PESO_CACHE_READ * cache_read)


def para_web() -> dict[str, float]:
    """Lo que ve la web: el peso de cada modelo y el de la caché leída."""
    return {**PESOS, "cacheRead": PESO_CACHE_READ}
