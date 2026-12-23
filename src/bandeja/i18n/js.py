"""Literales de texto de un fichero JavaScript: dónde están y en qué contexto (ADR-045).

No es un analizador de JavaScript: solo separa comentarios, expresiones regulares, cadenas y
plantillas, que es lo que hace falta para cambiar un texto sin tocar el código que lo rodea.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PALABRA = re.compile(r"[\w$]+")
# Tras estas palabras, una «/» abre una expresión regular y no divide.
_ANTES_DE_REGEX = {"return", "typeof", "case", "do", "else", "in", "of", "delete", "void", "throw"}
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
_ESCAPE = re.compile(r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|\r?\n|.)", re.DOTALL)


@dataclass
class Literal:
    inicio: int
    fin: int
    texto: str  # sin comillas y sin escapes; en una plantilla, cada `${…}` es `{0}`, `{1}`…
    huecos: list[tuple[int, int]]  # el código de cada `${…}` (vacío en una cadena normal)
    antes: str  # el código que lo precede (hasta 60 caracteres, sin comentarios)
    despues: str
    plantilla: bool = False


def _sin_escapes(s: str) -> str:
    def uno(m: re.Match[str]) -> str:
        e = m.group(1)
        if e[0] in "ux" and len(e) > 1:
            return chr(int(e[1:].strip("{}"), 16))
        return "" if e[0] in "\r\n" else _ESCAPES.get(e, e)

    return _ESCAPE.sub(uno, s)


def literales(src: str) -> list[Literal]:
    """Todos los literales de `src`, también los de dentro de `${…}`, en orden de aparición."""
    out: list[Literal] = []
    _codigo(src, 0, out, en_plantilla=False)
    out.sort(key=lambda x: x.inicio)
    for lit in out:
        lit.antes = src[max(0, lit.inicio - 60) : lit.inicio].rstrip()
        lit.despues = src[lit.fin : lit.fin + 40].lstrip()
    return out


def _codigo(src: str, i: int, out: list[Literal], *, en_plantilla: bool) -> int:
    """Avanza por código desde `i`. Dentro de un `${…}` para en la llave que lo cierra."""
    n, llaves = len(src), 0
    previo = ""  # el último símbolo o palabra, para distinguir una regex de una división
    while i < n:
        c = src[i]
        if c in " \t\r\n":
            i += 1
        elif src.startswith("//", i):
            fin = src.find("\n", i)
            i = n if fin < 0 else fin
        elif src.startswith("/*", i):
            fin = src.find("*/", i + 2)
            i = n if fin < 0 else fin + 2
        elif c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            out.append(Literal(i, j + 1, _sin_escapes(src[i + 1 : j]), [], "", ""))
            i, previo = j + 1, "x"
        elif c == "`":
            i, previo = _plantilla(src, i, out), "x"
        elif c == "/" and (
            not previo or previo in _ANTES_DE_REGEX or previo[-1] in "(,=:[!&|?{};+-*%<>~^"
        ):
            j, clase = i + 1, False
            while j < n and src[j] != "\n" and (clase or src[j] != "/"):
                if src[j] == "\\":
                    j += 1
                elif src[j] in "[]":
                    clase = src[j] == "["
                j += 1
            i, previo = j + 1, "x"
        else:
            m = _PALABRA.match(src, i)
            if m:
                i, previo = m.end(), m.group()
                continue
            if c == "{":
                llaves += 1
            elif c == "}":
                if en_plantilla and not llaves:
                    return i
                llaves -= 1
            i, previo = i + 1, c
    return i


def _plantilla(src: str, inicio: int, out: list[Literal]) -> int:
    i, n = inicio + 1, len(src)
    trozos: list[str] = []
    huecos: list[tuple[int, int]] = []
    crudo = i
    while i < n and src[i] != "`":
        if src[i] == "\\":
            i += 2
        elif src.startswith("${", i):
            trozos.append(_sin_escapes(src[crudo:i]) + f"{{{len(huecos)}}}")
            fin = _codigo(src, i + 2, out, en_plantilla=True)
            huecos.append((i + 2, fin))
            i = crudo = fin + 1
        else:
            i += 1
    trozos.append(_sin_escapes(src[crudo:i]))
    out.append(Literal(inicio, i + 1, "".join(trozos), huecos, "", "", plantilla=True))
    return i + 1
