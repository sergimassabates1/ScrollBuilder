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
import re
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


# Sin nota propia todavía: se enseña la de la versión anterior, y se dice cuál es.
_ANTERIOR = {"anthropic/claude-sonnet-5.6": "anthropic/claude-sonnet-5.5"}


@cache
def _filas() -> dict[str, dict[str, Any]]:
    filas = json.loads(DATOS.read_text(encoding="utf-8"))["codigo"]["modelos"]
    return {str(m["id"]): m for m in filas if not m["local"]}


# Arena pone en el nombre de la fila con qué esfuerzo se midió: «Claude Opus 5.6 (high)».
_MEDIDO_CON = re.compile(r"\((none|minimal|low|medium|high|xhigh|max)\)$")


def medida(ref: str) -> dict[str, Any]:
    """`{calidad, precio, notaDe, medidoCon}` de un modelo del selector (`opus`, `codex/…`…).
    `notaDe` es el nombre de la versión anterior cuando la nota es suya. `medidoCon` es el esfuerzo
    de la medida; "" si no se sabe o la nota es de otro modelo."""
    proveedor, _, nombre = ref.rpartition("/")
    if not proveedor:
        id_ = next((i for i, ops in _CODIGO.items() if ("claude", ref) in ops), "")
        id_ = id_ or ("opencode-go/claude-haiku-5-5" if ref == "haiku" else "")
    elif proveedor == "codex":
        id_ = next((i for i in _filas() if i.rpartition("/")[2] == nombre), "")
    else:
        id_ = ref if ref in _filas() else next((i for i, r in _EN_GO.items() if r == ref), "")
    fila = _filas().get(id_)
    if fila is None:
        return {"calidad": None, "precio": None, "notaDe": "", "medidoCon": ""}
    anterior = _filas().get(_ANTERIOR.get(id_, "")) if fila["calidad"] is None else None
    return {
        "calidad": (anterior or fila)["calidad"],
        "precio": fila["precio"],
        "notaDe": str(anterior["nombre"]) if anterior else "",
        "medidoCon": con[1]
        if not anterior and (con := _MEDIDO_CON.search(str(fila["nombre"])))
        else "",
    }


def origen_de_las_notas() -> dict[str, str]:
    """De dónde sale la calidad: la licencia (CC BY) pide decirlo donde se enseñe."""
    g = json.loads(DATOS.read_text(encoding="utf-8"))["codigo"]
    return {"fuente": g["fuente"], "publicado": g["publicado"], "licencia": g["licencia"]["nombre"]}


def precio_de_sonnet() -> float:
    return float(_filas()["anthropic/claude-sonnet-5.6"]["precio"])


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
