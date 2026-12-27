"""Idioma de la app (ADR-045): el español es la fuente y la clave; `en.json` es el catálogo.

El código se sigue escribiendo en español. Con `idioma = "en"`, los literales de la web se cambian
al servir cada fichero y el texto del servidor pasa por `t()`. Con `es` (lo de serie) no se toca
nada: los ficheros salen byte a byte como están en disco.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from functools import lru_cache
from pathlib import Path

from .detectar import es_texto
from .js import Literal, literales

IDIOMAS = ("es", "en")
CATALOGO = Path(__file__).with_name("en.json")
_LOCALES = frozenset({"es-ES"})  # no son texto, pero cambian con el idioma
_HUECO = re.compile(r"\{(\d+)\}")
# Los procesos que lanza la app (servidores MCP, el adaptador de OpenCode) lo heredan del entorno.
_ENTORNO = "BANDEJA_IDIOMA"
_idioma = "en" if os.environ.get(_ENTORNO) == "en" else "es"


def fijar(idioma: str) -> None:
    global _idioma
    _idioma = idioma if idioma in IDIOMAS else "es"
    os.environ[_ENTORNO] = _idioma


def idioma() -> str:
    return _idioma


@lru_cache(maxsize=1)
def catalogo() -> dict[str, str | None]:
    """Español → inglés. `null`: parece texto pero no se traduce (nombre propio, identificador)."""
    datos: dict[str, str | None] = json.loads(CATALOGO.read_text(encoding="utf-8"))
    return datos


def t(texto: str) -> str:
    """El texto en el idioma de la app; sin traducción, tal cual."""
    return (catalogo().get(texto) or texto) if _idioma != "es" else texto


@lru_cache(maxsize=1)
def _sello_catalogo() -> str:
    aqui = Path(__file__).parent
    h = hashlib.sha256()
    for f in ("en.json", "js.py", "detectar.py", "__init__.py"):
        h.update((aqui / f).read_bytes())
    return h.hexdigest()[:8]


def sello() -> str:
    """Se suma a la huella de la web: otro idioma u otro catálogo cambian la URL de cada fichero.
    En español va vacío y las huellas son las de siempre."""
    return "" if _idioma == "es" else f"{_idioma}:{_sello_catalogo()}"


def _plantilla(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")


def variantes(texto: str) -> tuple[str, ...]:
    """El texto en todos los idiomas: para reconocer lo que se guardó con la app en otro."""
    en = catalogo().get(texto)
    return (texto, en) if en and en != texto else (texto,)


def prefijos(plantilla: str) -> tuple[str, ...]:
    """Lo que va antes del primer `{…}` de una plantilla, en todos los idiomas."""
    return tuple(v.partition("{")[0] for v in variantes(plantilla))


# El catálogo propio de un plugin, junto a su página: sus textos no cambian los de la app.
CATALOGO_PLUGIN = "textos.en.json"


def catalogo_de(carpeta: Path) -> dict[str, str | None]:
    """El de la app más el del plugin de `carpeta`, que manda en sus textos."""
    propio = carpeta / CATALOGO_PLUGIN
    if not propio.is_file():
        return catalogo()
    datos: dict[str, str | None] = json.loads(propio.read_text(encoding="utf-8"))
    return {**catalogo(), **datos}


def traducir_js(
    src: str, cat: dict[str, str | None] | None = None, *, solo_marcado: bool = False
) -> str:
    """`src` con cada literal del catálogo en inglés. Los `${…}` se conservan (y se pueden
    reordenar); lo que se usa como identificador se deja como está. Con `solo_marcado`, solo
    cambia lo marcado `/*tr*/`: lo demás queda como está aunque parezca texto."""
    cat = catalogo() if cat is None else cat
    lits = literales(src)

    def trozo(inicio: int, fin: int, desde: int) -> str:
        out, pos, k = [], inicio, desde
        while k < len(lits) and lits[k].inicio < fin:
            lit = lits[k]
            if lit.inicio >= pos:  # los de dentro de otro literal ya los trata él
                out.append(src[pos : lit.inicio])
                out.append(uno(lit, k))
                pos = lit.fin
            k += 1
        out.append(src[pos:fin])
        return "".join(out)

    def uno(lit: Literal, k: int) -> str:
        en = cat.get(lit.texto)
        if solo_marcado:
            vale = lit.antes.endswith("/*tr*/")
        else:
            vale = lit.texto in _LOCALES or es_texto(lit)
        if en == lit.texto or not vale:
            en = None
        if not lit.plantilla:
            return src[lit.inicio : lit.fin] if en is None else json.dumps(en, ensure_ascii=False)
        codigo = [trozo(a, b, k + 1) for a, b in lit.huecos]
        if en is None:
            partes, pos = [], lit.inicio
            for (a, b), nuevo in zip(lit.huecos, codigo, strict=True):
                partes += [src[pos:a], nuevo]
                pos = b
            return "".join(partes) + src[pos : lit.fin]
        trozos = _HUECO.split(en)
        return (
            "`"
            + "".join(
                _plantilla(p) if i % 2 == 0 else "${" + codigo[int(p)] + "}"
                for i, p in enumerate(trozos)
            )
            + "`"
        )

    return trozo(0, len(src), 0)


_ATRIBUTO = re.compile(r'\b(aria-label|title|alt|placeholder|content)="([^"<>]+)"')
_NODO = re.compile(r">(\s*)([^<>]+?)(\s*)<")


def traducir_html(src: str, cat: dict[str, str | None] | None = None) -> str:
    cat = catalogo() if cat is None else cat

    def valor(x: str) -> str:
        return cat.get(x) or x

    src = src.replace('<html lang="es"', '<html lang="en"')
    src = _ATRIBUTO.sub(lambda m: f'{m[1]}="{valor(m[2])}"', src)
    return _NODO.sub(lambda m: f">{m[1]}{valor(m[2])}{m[3]}<", src)


def traducir(fichero: Path) -> str:
    src = fichero.read_text(encoding="utf-8")
    return traducir_html(src) if fichero.suffix == ".html" else traducir_js(src)
