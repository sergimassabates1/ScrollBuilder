"""Qué hay en una carpeta antes de publicarla: tipos de fichero, claves y datos personales.

Los **bloqueos** no se publican nunca (`.env`, una clave, código de servidor). Los
**hallazgos** (un correo, un DNI, un IBAN…) paran la publicación hasta que la persona los ve
y vuelve a aprobar. Es una red, no una garantía: no lee dentro de imágenes, PDF ni comprimidos
(por eso un tipo nuevo también para).
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from bandeja import i18n

MAX_FICHEROS = 2000
MAX_BYTES = 100 * 1024 * 1024
FUERA = {".git", "node_modules", "__pycache__", ".venv"}  # ni se copian ni se miran
VERSION = "version-publicada.txt"  # lo pone la app: con él se sabe qué versión responde

_PRIVADOS = (".pem", ".key", ".p12", ".pfx", ".sqlite", ".sqlite3", ".db")
_SERVIDOR = {"_worker.js", "functions"}
_CLAVES = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----|\bAKIA[0-9A-Z]{16}\b|\bsk-[A-Za-z0-9_-]{20,}"
    rb"|\bsk_live_[A-Za-z0-9]{16,}|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}"
    rb"|\bxox[abp]-[A-Za-z0-9-]{20,}|\bglpat-[A-Za-z0-9_-]{20,}|\bnpm_[A-Za-z0-9]{36}"
    rb"|\brk_live_[A-Za-z0-9]{16,}|\bGOCSPX-[A-Za-z0-9_-]{20,}"
    rb"|(?i:aws_secret_access_key)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+=]{40}"
)
_JWT = re.compile(rb"\beyJ[A-Za-z0-9_-]{8,}\.(eyJ[A-Za-z0-9_-]{8,})\.")
_CORREO = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_DNI = re.compile(r"\b([XYZ]\d{7}|\d{8})-?([A-HJ-NP-TV-Z])\b")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")
_TELEFONO = re.compile(
    r"(?:tel:|(?:\+|(?<![\d.])00)34[ .-]?)[6789](?:[ .-]?\d){8}\b"
    # Un punto o una coma detrás solo descartan si sigue otra cifra (un decimal o una versión).
    r"|(?<![\w/-])(?<![^A-Za-z]\.)[67]\d{2}(?:([ .-]?)\d{3}\1\d{3}|([ .-])\d{2}\2\d{2}\2\d{2})"
    r"(?![\w/-])(?![.,]\d)"
    # «(612) 345 678»: entre paréntesis también los fijos, que así solo se escribe un teléfono.
    r"|(?:(?<!\w)|(?<=\+34)|(?<=0034))\([6789]\d{2}\)[ .-]?\d{3}[ .-]?\d{3}(?![\w/-])(?![.,]\d)"
)
# Tras una coma, solo si es el final de la línea o sigue texto: así es un CSV, y no la lista de
# constantes de una librería minificada (MD5, SHA), que también tiene cifras de nueve dígitos.
_ENTRE_CIFRAS = re.compile(r"[^A-Za-z],$")  # «Ana,612345678» sí es un teléfono
_TRAS_COMA = re.compile(r"[ \t\r]*(?:$|\n|,[ \t]*[\"'A-Za-z])")
# La clave «pública» de Google va en muchas webs: se enseña y se acepta, no bloquea.
_GOOGLE = re.compile(r"\bAIza[0-9A-Za-z_-]{35}")
_NO_CORREO = ("example.com", "example.org", "ejemplo.com", ".png", ".jpg", ".webp", ".svg")


@dataclass
class Informe:
    ficheros: int = 0
    bytes: int = 0
    tipos: list[str] = field(default_factory=list)
    hallazgos: list[dict[str, str]] = field(default_factory=list)  # {id, que, fichero, muestra}
    bloqueos: list[str] = field(default_factory=list)  # en llano, con el fichero


def recorrer(carpeta: Path) -> Iterator[tuple[str, Path]]:
    """`(ruta relativa, ruta)` de lo que se publicaría. Los ocultos se quedan (salvo
    `.well-known`), pero los `.env` salen para poder bloquearlos."""
    for raiz, dirs, nombres in os.walk(carpeta):
        dirs[:] = sorted(
            d for d in dirs if d not in FUERA and (not d.startswith(".") or d == ".well-known")
        )
        enlaces = [d for d in dirs if Path(raiz, d).is_symlink()]
        for n in sorted([*nombres, *enlaces]):
            if n.startswith(".") and not n.startswith(".env"):
                continue
            ruta = Path(raiz, n)
            yield ruta.relative_to(carpeta).as_posix(), ruta


def _letra_dni(numero: str) -> str:
    return "TRWAGMYFPDXBNJZSQVHLCKE"[int(numero.translate(str.maketrans("XYZ", "012"))) % 23]


def _iban(texto: str) -> tuple[str, int] | None:
    """El IBAN del principio del texto y cuánto ocupa: detrás puede venir el BIC u otro IBAN."""
    grupos = texto.split(" ")
    while grupos:
        s = "".join(grupos)
        if 15 <= len(s) <= 34 and int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1:
            return s, len(" ".join(grupos))
        grupos.pop()
    return None


def _ibanes(texto: str) -> Iterator[str]:
    desde = 0
    while m := _IBAN.search(texto, desde):
        iban = _iban(m[0])
        desde = m.start() + (iban[1] if iban else 1)
        if iban:
            yield iban[0]


def _clave_de_servidor(crudo: bytes) -> bool:
    """Un JWT que dice `service_role` (Supabase): manda sobre toda la base de datos."""
    for m in _JWT.finditer(crudo):
        try:
            cuerpo = base64.urlsafe_b64decode(m[1] + b"=" * (-len(m[1]) % 4))
        except ValueError:
            continue
        if b"service_role" in cuerpo:
            return True
    return False


def _datos(texto: str) -> Iterator[tuple[str, str]]:
    for m in _CORREO.finditer(texto):
        if not m[0].lower().endswith(_NO_CORREO):
            yield "correo", m[0].lower()
    for m in _DNI.finditer(texto):
        if _letra_dni(m[1]) == m[2]:
            yield "DNI", m[0]
    for iban in _ibanes(texto):
        yield "IBAN", iban
    for m in _TELEFONO.finditer(texto):
        antes = texto[max(0, m.start() - 2) : m.start()]
        if _ENTRE_CIFRAS.search(antes) and not _TRAS_COMA.match(texto, m.end()):
            continue
        yield "telefono", re.sub(r"\D", "", m[0])[-9:]
    for m in _GOOGLE.finditer(texto):
        yield "google", m[0]


def _nombre(que: str) -> str:
    if que == "telefono":
        return i18n.t("teléfono")
    return i18n.t("clave de Google") if que == "google" else que


def _tapar(valor: str) -> str:
    return f"{valor[:2]}…{valor[-4:]}" if len(valor) > 8 else "…"


def revisar(carpeta: Path, secretos: Sequence[str] = ()) -> Informe:
    """`secretos`: claves que la app conoce; si alguna aparece tal cual, bloquea."""
    inf = Informe()
    tipos: set[str] = set()
    vistos: set[str] = set()
    propios = [s.encode() for s in secretos if len(s) >= 8]
    if not carpeta.is_dir():
        return inf
    for rel, ruta in recorrer(carpeta):
        if ruta.is_symlink():
            inf.bloqueos.append(i18n.t("{0}: es un enlace a otro sitio").format(rel))
            continue
        if rel == VERSION:
            continue
        if rel.startswith(f"{VERSION}/"):
            inf.bloqueos.append(i18n.t("{0}: ese nombre lo usa la app").format(rel))
            continue
        nombre = ruta.name.lower()
        if (
            nombre.startswith((".env", "id_rsa"))
            or nombre.endswith((".env", *_PRIVADOS))
            or ".env." in nombre
        ):
            inf.bloqueos.append(i18n.t("{0}: fichero privado, no se publica").format(rel))
            continue
        if rel.split("/")[0] in _SERVIDOR:
            inf.bloqueos.append(i18n.t("{0}: código de servidor, aquí solo webs").format(rel))
            continue
        inf.ficheros += 1
        inf.bytes += ruta.stat().st_size
        if inf.ficheros > MAX_FICHEROS or inf.bytes > MAX_BYTES:
            inf.bloqueos.append(
                i18n.t("La carpeta pasa de {0} ficheros o de {1} MB.").format(
                    MAX_FICHEROS, MAX_BYTES // 1024 // 1024
                )
            )
            break
        tipos.add(ruta.suffix.lower() or i18n.t("(sin extensión)"))
        crudo = ruta.read_bytes()
        if crudo.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16, como exporta una hoja
            crudo = crudo.decode("utf-16", "replace").encode()
        if _CLAVES.search(crudo) or _clave_de_servidor(crudo) or any(s in crudo for s in propios):
            inf.bloqueos.append(i18n.t("{0}: lleva dentro una clave").format(rel))
            continue
        if b"\x00" in crudo[:4096]:
            continue
        for que, valor in _datos(crudo.decode("utf-8", "replace")):
            id_ = hashlib.sha256(f"{que}:{valor}".encode()).hexdigest()[:16]
            if id_ not in vistos:
                vistos.add(id_)
                inf.hallazgos.append(
                    {"id": id_, "que": _nombre(que), "fichero": rel, "muestra": _tapar(valor)}
                )
    inf.tipos = sorted(tipos)
    return inf
