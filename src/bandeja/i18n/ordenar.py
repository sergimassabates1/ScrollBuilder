"""Deja `en.json` con las claves en orden: así dos PR que añaden textos no tocan las mismas líneas.

`python -m bandeja.i18n.ordenar` lo ordena. Si git lo dejó en conflicto, une las dos versiones clave
a clave; solo para si las dos cambiaron el mismo texto de forma distinta.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

from . import CATALOGO

_FALTA = object()


def formatear(datos: dict[str, str | None]) -> str:
    return json.dumps(datos, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def unir(
    base: dict[str, str | None], mia: dict[str, str | None], suya: dict[str, str | None]
) -> tuple[dict[str, str | None], list[str]]:
    """Unión a tres bandas: (catálogo, claves que las dos cambiaron distinto)."""
    fin: dict[str, str | None] = {}
    chocan = []
    for clave in {*base, *mia, *suya}:
        b: Any = base.get(clave, _FALTA)
        m: Any = mia.get(clave, _FALTA)
        s: Any = suya.get(clave, _FALTA)
        if m != s and m != b and s != b:
            chocan.append(clave)
            continue
        valor = s if m == b else m
        if valor is not _FALTA:
            fin[clave] = valor
    return fin, sorted(chocan)


def _version(etapa: int) -> dict[str, str | None] | None:
    """La versión de git en conflicto: 1 la común, 2 la de la rama, 3 la que entra."""
    r = subprocess.run(
        ["git", "show", f":{etapa}:./{CATALOGO.name}"],
        cwd=CATALOGO.parent,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if r.returncode:
        return None
    datos: dict[str, str | None] = json.loads(r.stdout)
    return datos


def main() -> int:
    mia, suya = _version(2), _version(3)
    if mia is not None and suya is not None:
        datos, chocan = unir(_version(1) or {}, mia, suya)
        if chocan:
            print("Las dos ramas cambiaron estos textos; resuélvelos a mano:", *chocan, sep="\n  ")
            return 1
    else:
        datos = json.loads(CATALOGO.read_text(encoding="utf-8"))
    CATALOGO.write_text(formatear(datos), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
