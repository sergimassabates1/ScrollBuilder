"""Lo que falta por traducir, en `pendientes.json`: por fichero, la huella de cada texto.

`python -m bandeja.i18n.pendientes` quita lo ya traducido o borrado. Nunca añade: un texto nuevo se
traduce en `en.json` (ADR-045).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import catalogo, catalogo_de
from .detectar import textos

RAIZ = Path(__file__).resolve().parents[1]
FICHERO = Path(__file__).with_name("pendientes.json")


def huella(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()[:10]


def ficheros() -> list[Path]:
    """Los ficheros propios con texto: sin librerías de terceros ni el propio mecanismo."""
    return [
        f
        for f in sorted(RAIZ.rglob("*"))
        if f.suffix in (".js", ".html", ".py")
        and "i18n" not in f.parts
        and not f.name.startswith(("xterm", "addon-"))
    ]


def sin_traducir() -> dict[str, list[str]]:
    todo = {}
    for f in ficheros():
        cat = catalogo_de(f.parent) if f.suffix == ".html" else catalogo()
        todo[f.relative_to(RAIZ).as_posix()] = sorted({x for x in textos(f) if x not in cat})
    return {f: faltan for f, faltan in todo.items() if faltan}


def leer() -> dict[str, list[str]]:
    datos: dict[str, list[str]] = json.loads(FICHERO.read_text(encoding="utf-8"))
    return datos


def escribir(datos: dict[str, list[str]]) -> None:
    FICHERO.write_text(json.dumps(datos, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def encoger() -> int:
    antes, ahora = leer(), sin_traducir()
    nuevo = {f: sorted(set(v) & {huella(x) for x in ahora.get(f, [])}) for f, v in antes.items()}
    escribir({f: v for f, v in nuevo.items() if v})
    return sum(map(len, antes.values())) - sum(map(len, nuevo.values()))


if __name__ == "__main__":
    print(f"{encoger()} textos fuera de la lista")
