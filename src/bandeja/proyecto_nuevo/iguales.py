"""Cuándo dos objetivos son el mismo dicho de otra manera: mayúsculas, tildes, puntuación o las
cifras con letra. Nada más: ante la duda son dos y se guardan los dos."""

from __future__ import annotations

import re
import unicodedata

from bandeja import i18n

# Sin tildes: se comparan después de quitarlas. «Un», «uno» y «one» no: casi siempre son un
# artículo, y solo cuentan dentro de un número («treinta y uno»).
_UNIDADES = {
    "es": "dos tres cuatro cinco seis siete ocho nueve",
    "en": "two three four five six seven eight nine",
}
_HASTA_VEINTE = {
    "es": "diez once doce trece catorce quince dieciseis diecisiete dieciocho diecinueve "
    "veinte veintiuno veintidos veintitres veinticuatro veinticinco veintiseis veintisiete "
    "veintiocho veintinueve",
    "en": "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty",
}
_DECENAS = {
    "es": "treinta cuarenta cincuenta sesenta setenta ochenta noventa",
    "en": "thirty forty fifty sixty seventy eighty ninety",
}


def _tabla(idioma: str) -> dict[str, int]:
    tabla = {p: n for n, p in enumerate(_UNIDADES[idioma].split(), 2)}
    tabla |= {p: n for n, p in enumerate(_HASTA_VEINTE[idioma].split(), 10)}
    tabla |= {p: n * 10 for n, p in enumerate(_DECENAS[idioma].split(), 3)}
    if idioma == "es":
        cientos = "doscientos trescientos cuatrocientos quinientos seiscientos setecientos"
        for n, palabra in enumerate(f"{cientos} ochocientos novecientos".split(), 2):
            tabla[palabra] = tabla[f"{palabra[:-2]}as"] = n * 100
        tabla |= {"cien": 100, "ciento": 100, "mil": 1000}
    else:
        tabla |= {"hundred": 100, "thousand": 1000}
    return tabla


_TABLAS = {idioma: _tabla(idioma) for idioma in ("es", "en")}
_UNO = {"es": ("uno", "un", "una"), "en": ("one",)}
# Corta también los números («mil, dos mil» son dos). El punto de «.5» es decimal y se queda.
_PUNTUACION = re.compile(r"[.,](?!\d)|(?<!\d)[:/]|[:/](?!\d)|[;!?¡¿\"'«»“”\u2018\u2019()\[\]…]")


def _sin_tildes(texto: str) -> str:
    """La ñ se queda: «año» no es «ano»."""
    partes = unicodedata.normalize("NFD", texto.casefold())
    partes = "".join(c for c in partes if c == "\u0303" or not unicodedata.combining(c))
    return unicodedata.normalize("NFC", partes)


def _en_cifras(palabras: list[str], idioma: str) -> list[str]:
    tabla, y = _TABLAS[idioma], "y" if idioma == "es" else "and"
    salen: list[str] = []
    total = grupo = 0
    hay = False

    def cerrar() -> None:
        nonlocal total, grupo, hay
        if hay:
            salen.append(str(total + grupo))
        total = grupo = 0
        hay = False

    for i, p in enumerate(palabras):
        n = tabla.get(p)
        antes = palabras[i - 1] if i else ""
        despues = palabras[i + 1] if i + 1 < len(palabras) else ""
        if hay and p in _UNO[idioma] and (antes == y or idioma == "en") and grupo % 10 == 0:
            n = 1
        if p == "one" and idioma == "en" and despues in ("hundred", "thousand"):
            n = 1
        if n == 1000:
            total += (grupo or 1) * 1000
            grupo, hay = 0, True
        elif n == 100 and idioma == "en":
            grupo, hay = (grupo or 1) * 100, True
        elif n is not None:
            # Solo se suma lo que cabe en el hueco: «veinte treinta» son dos números.
            hueco = 1000 if not grupo else 100 if grupo % 100 == 0 else 10 if grupo >= 20 else 0
            if hay and (n >= hueco or (grupo % 10 and grupo % 100)):
                cerrar()
            grupo, hay = grupo + n, True
        elif (
            p == y
            and hay
            and grupo % 100 >= 30
            and grupo % 10 == 0
            and (despues in _UNO[idioma] or 0 < tabla.get(despues, 0) < 10)
        ):
            continue
        else:
            cerrar()
            salen.append(p)
    cerrar()
    return salen


def clave(texto: str) -> str:
    """Igual en dos textos que dicen lo mismo."""
    idioma = "en" if i18n.idioma() == "en" else "es"
    miles = "," if idioma == "en" else r"\."
    limpio = re.sub(rf"(?<=\d){miles}(?=\d{{3}}\b)", "", _sin_tildes(texto))
    trozos = _PUNTUACION.split(re.sub(r"(?<=[a-z])-(?=[a-z])", " ", limpio))
    return " ".join(p for trozo in trozos for p in _en_cifras(trozo.split(), idioma))
