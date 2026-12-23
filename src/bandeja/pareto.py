"""Calidad frente a precio de los modelos que se pueden usar: `GET /api/pareto`.

Los datos viven en `pareto_datos.json` (calidad, precio, VRAM, fecha, fuente y licencia de cada
gráfico). Aquí se calcula lo que no viene escrito:

- **La frontera** (Pareto): un modelo está en ella si ningún otro de su grupo es igual o mejor en
  las dos cosas y mejor en una. En la nube se compara calidad y precio; en local, calidad y VRAM
  (un modelo local no tiene precio por uso: nunca se compara como si costara 0). Sin dato en
  alguno de los dos ejes, no entra.
- **Qué se puede elegir en la Bandeja** (`opciones`: proveedor y modelo con que se configura). Lo
  que no tiene opciones está solo de referencia.

La pinta `web/pareto.js`.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from functools import cache
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n
from bandeja.imagen.proveedores import MODELOS as MODELOS_IMAGEN

DATOS = Path(__file__).with_name("pareto_datos.json")
Handler = Callable[[Request], Awaitable[Response]]

# Id del gráfico → con qué (proveedor, modelo) se elige en la Bandeja. `None` como modelo: el
# proveedor no lo pide (en local, lo que se carga lo decide tu servidor).
_PERFIL_25: list[tuple[str, str | None]] = [("openrouter", "openai/gpt-image-2.5")]
_PERFIL_26: list[tuple[str, str | None]] = [("openrouter", "openai/gpt-image-2.6")]
_IMAGEN: dict[str, list[tuple[str, str | None]]] = {
    "openai/gpt-image-2.5-sunburst": [
        *_PERFIL_25,
        ("openai", "gpt-image-2.5-sunburst"),
        ("fal", "openai/gpt-image-2.5/sunburst"),
    ],
    "openai/gpt-image-2.5-flare": [
        *_PERFIL_25,
        ("openai", "gpt-image-2.5-flare"),
        ("fal", "openai/gpt-image-2.5/flare"),
    ],
    "openai/gpt-image-2.6-sunburst": _PERFIL_26,
    "openai/gpt-image-2.6-flare": _PERFIL_26,
    "meta/muse-image-2": [("openrouter", "meta/muse-image-2")],
    "google/gemini-nano-banana-2.1": [
        ("openrouter", "google/gemini-nano-banana-2.1"),
        ("fal", "google/nano-banana-2.1"),
    ],
    "black-forest-labs/flux-3-1-image": [("openrouter", "black-forest-labs/flux-3-1-image")],
    # Los dos de la guía `docs/imagenes-locales.md`.
    "Tongyi-MAI/Z-Image-Turbo": [("local", None)],
    "black-forest-labs/FLUX.2-klein-4B": [("local", None)],
}
# Modelos de la lista que OpenCode Go sirve con el mismo precio (su `canonical_id`).
_EN_GO = {"openai/gpt-6-luna": "opencode-go/gpt-6-luna"}
# Claude va por nombre en Ajustes (`opus`, `sonnet`, `fable`): es el último de cada uno.
_CODIGO: dict[str, list[tuple[str, str | None]]] = {
    "anthropic/claude-opus-5.6": [("claude", "opus")],
    "anthropic/claude-sonnet-5.6": [("claude", "sonnet")],
    "anthropic/claude-fable-5.2": [("claude", "fable")],
}


@cache
def _calidades() -> dict[str, float]:
    filas = json.loads(DATOS.read_text(encoding="utf-8"))["codigo"]["modelos"]
    return {
        _EN_GO.get(str(m["id"]), str(m["id"])): float(m["calidad"])
        for m in filas
        if m["calidad"] is not None
    }


def destacados(refs: Sequence[str], cuantos: int = 4) -> list[str]:
    """Los mejores de la lista en código, de más a menos; sin medida de ninguno, los primeros."""
    con_medida = [r for r in refs if r in _calidades()]
    return sorted(con_medida, key=lambda r: -_calidades()[r])[:cuantos] or list(refs)[:cuantos]


def opciones_de(grafico: str, modelo: dict[str, Any]) -> list[dict[str, str | None]]:
    id_, proveedor = str(modelo["id"]), modelo["proveedor"]
    pares: list[tuple[str, str | None]] = []
    if grafico == "imagen":
        # Solo lo que de verdad existe en los adaptadores (o el servidor local).
        pares = [
            (p, m)
            for p, m in _IMAGEN.get(id_, [])
            if p == "local" or m in MODELOS_IMAGEN.get(p, {})
        ]
    elif grafico == "codigo":
        # OpenCode Go se elige por su referencia en «Desarrollo con OpenCode» de Ajustes.
        pares = [("opencode-go", id_)] if proveedor == "opencode-go" else _CODIGO.get(id_, [])
        if id_ in _EN_GO:
            pares = [*pares, ("opencode-go", _EN_GO[id_])]
        if id_ == "opencode-go/claude-haiku-5-5":
            pares = [*pares, ("claude", "haiku")]
    return [{"proveedor": p, "modelo": m} for p, m in pares]


def frontera(puntos: list[tuple[str, float, float]]) -> set[str]:
    """Los ids no dominados de `(id, coste, calidad)`: menos coste y más calidad es mejor."""
    return {
        i
        for i, c, q in puntos
        if not any(c2 <= c and q2 >= q and (c2 < c or q2 > q) for _, c2, q2 in puntos)
    }


@cache
def _datos() -> str:
    return DATOS.read_text("utf-8")


def _traducido(x: Any) -> Any:
    """Notas y ejes del JSON en el idioma de la app; lo que no está en el catálogo, igual."""
    if isinstance(x, dict):
        return {k: _traducido(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_traducido(v) for v in x]
    return i18n.t(x) if isinstance(x, str) and " " in x else x


def vista() -> dict[str, Any]:
    datos: dict[str, Any] = _traducido(json.loads(_datos()))
    for grafico, g in datos.items():
        signo = 1.0 if g["mejor"] == "alto" else -1.0
        en: set[tuple[bool, str]] = set()
        for local, eje in ((False, "precio"), (True, "vram_gb")):
            puntos = [
                (str(m["id"]), float(m[eje]), signo * float(m["calidad"]))
                for m in g["modelos"]
                if m["local"] is local and m["calidad"] is not None and m[eje] is not None
            ]
            en |= {(local, i) for i in frontera(puntos)}
        for m in g["modelos"]:
            # Un mismo modelo puede estar en la nube y en tu equipo con el mismo id.
            m["clave"] = f"{'local' if m['local'] else 'nube'}:{m['id']}"
            m["enFrontera"] = (m["local"], m["id"]) in en
            m["opciones"] = opciones_de(grafico, m)
    return datos


def rutas(*, protegido: Callable[[bool], Callable[[Handler], Handler]]) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(vista())

    return [Route("/api/pareto", ver)]
