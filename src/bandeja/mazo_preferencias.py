"""Las preferencias de comunicación del usuario con la llamada y con el Mazo.

Un solo documento versionado, `decisor_preferencias/main` (el que ya leen `GET|PUT
/api/decisor/preferencias`): `mira_pantalla`, `detalle`, `no_preguntar` (tipos de tarjeta que dejan
de salir en el Mazo) y `presupuesto_tarjetas`. Cada cambio hecho por voz apunta en `historial`
lo que
había antes, para poder deshacerlo («vuelve a preguntármelo» o «deshaz»).

«Esto no me lo preguntes» sobre un tipo de tarjeta baja a 0 el presupuesto de ese tipo: sale de
`mazo_voz.cartas` (lo que lee la voz) y de la Bandeja en mazo (`mazo_prefs` en `/api/bandeja`).
No se
resuelve nada: las tarjetas siguen en la Lista, solo dejan de entrar en el Mazo. Los permisos nunca
se silencian: frenan una conversación.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from bandeja.store import Doc, Store, VersionConflict

if TYPE_CHECKING:
    from bandeja.mazo_voz import Carta

COLECCION = "decisor_preferencias"
ID = "main"
POR_DEFECTO: dict[str, Any] = {
    "mira_pantalla": False,
    "detalle": "normal",
    "no_preguntar": [],
    "presupuesto_tarjetas": None,
}
DETALLES = ("menos", "normal", "mas")
HISTORIAL_MAX = 20

# Los tipos de tarjeta del Mazo (los ids de `tipoCarta` en mazo-puro.js) y cómo se dicen en voz.
TIPOS: dict[str, str] = {
    "sino": "preguntas de sí o no",
    "opciones": "preguntas de opciones",
    "multiple": "preguntas de varias opciones",
    "informativo": "avisos para leer",
    "imagen-opciones": "elegir entre imágenes",
    "imagen": "imágenes por juzgar",
    "permiso": "permisos",
}
# Los tipos de las tarjetas que dan las extensiones (`Carta.tipo` coincide con el tipo).
_TIPOS_DE_EXTENSION: set[str] = set()


def registrar_tipo(tipo: str, nombre: str | None = None, *, con_carta: bool = True) -> None:
    """Un tipo de tarjeta de una extensión. Con `nombre` (cómo se dice en voz) se puede silenciar
    con «esto no me lo preguntes»; sin él, no. Con `con_carta`, el tipo es el de la propia `Carta`
    (`carta.tipo`); sin él, solo existe el nombre."""
    if nombre is not None:
        TIPOS[tipo] = nombre
    if con_carta:
        _TIPOS_DE_EXTENSION.add(tipo)


NO_SILENCIABLES = ("permiso",)  # frenan una conversación: no se pueden dejar de preguntar

_SI = re.compile(r"^(s[ií]|yes)(?!\w)", re.I)
_NO = re.compile(r"^no(?!\w)", re.I)
_PREFIJO = re.compile(r"^\s*[A-Za-z0-9][).:]\s+")
_RECOMENDADA = re.compile(r"\s*\((?:recomendada|recommended)\)\s*$", re.I)


def _limpia(texto: Any) -> str:
    return _RECOMENDADA.sub("", _PREFIJO.sub("", str(texto or ""))).strip()


def es_si_no(etiquetas: list[str]) -> bool:
    """Exactamente dos opciones, una que empieza por Sí y otra por No (`esSiNo` de mazo-puro.js)."""
    ls = [_limpia(e) for e in etiquetas]
    return len(ls) == 2 and (
        (bool(_SI.match(ls[0])) and bool(_NO.match(ls[1])))
        or (bool(_NO.match(ls[0])) and bool(_SI.match(ls[1])))
    )


def tipo_de_carta(carta: Carta) -> str:
    """El tipo de la tarjeta, igual que lo calcula `tipoCarta` del Mazo en el navegador."""
    if carta.tipo == "imagen" or carta.tipo in _TIPOS_DE_EXTENSION:
        return carta.tipo
    it = carta.crudo
    if carta.tipo == "pregunta":
        return "sino" if es_si_no([str(o) for o in it.get("options") or []]) else "opciones"
    qs = it.get("questions") or []
    q = qs[0] if qs and isinstance(qs[0], dict) else {}
    opciones = q.get("options") or []
    if re.fullmatch(r"(?i)\s*rumbo\s*", str(q.get("header") or "")):
        return "rumbo"
    if q.get("permiso") or re.fullmatch(r"(?i)\s*permiso\s*", str(q.get("header") or "")):
        return "permiso"
    if q.get("informativo") is True:
        return "informativo"
    if it.get("conImagen") or any(isinstance(o, dict) and "imagen" in o for o in opciones):
        return "imagen-opciones"
    if q.get("multiSelect"):
        return "multiple"
    etiquetas = [str(o.get("label") if isinstance(o, dict) else o) for o in opciones]
    return "sino" if es_si_no(etiquetas) else "opciones"


def _doc(store: Store) -> Doc | None:
    return store.get(COLECCION, ID)


def leer(store: Store) -> dict[str, Any]:
    """Las preferencias con sus valores por defecto (sin el historial)."""
    d = _doc(store)
    datos = d["data"] if d else {}
    out = {**POR_DEFECTO, **{k: v for k, v in datos.items() if k != "historial"}}
    out["no_preguntar"] = list(out["no_preguntar"] or [])
    return out


def explicitas(store: Store) -> dict[str, Any]:
    """Solo lo que el usuario ha dicho alguna vez: lo que no está, no se le aplica nada."""
    d = _doc(store)
    datos = d["data"] if d else {}
    return {k: datos[k] for k in POR_DEFECTO if k in datos}


def silenciados(store: Store) -> frozenset[str]:
    return frozenset(
        str(t)
        for t in leer(store).get("no_preguntar") or []
        if t in TIPOS and t not in NO_SILENCIABLES
    )


def cambiar(store: Store, cambios: dict[str, Any], *, ahora: datetime, que: str) -> dict[str, Any]:
    """Aplica `cambios` y apunta en el historial lo que había antes (para `deshacer`)."""
    for _ in range(3):
        d = _doc(store)
        datos = dict(d["data"]) if d else {}
        antes = {k: datos.get(k, POR_DEFECTO.get(k)) for k in cambios}
        historial = [
            *(datos.get("historial") or []),
            {"at": ahora.isoformat(timespec="seconds"), "que": que, "antes": antes},
        ][-HISTORIAL_MAX:]
        nuevo = {**datos, **cambios, "historial": historial, "at": ahora.isoformat()}
        try:
            store.set(COLECCION, ID, nuevo, d["version"] if d else None)
            return leer(store)
        except VersionConflict:
            continue
    raise VersionConflict(COLECCION, ID, None)


def deshacer(store: Store, *, ahora: datetime) -> tuple[dict[str, Any], str] | None:
    """Vuelve atrás el último cambio por voz. `None` si no hay ninguno."""
    for _ in range(3):
        d = _doc(store)
        datos = dict(d["data"]) if d else {}
        historial = list(datos.get("historial") or [])
        if not historial or d is None:
            return None
        ultimo = historial.pop()
        nuevo = {**datos, **ultimo["antes"], "historial": historial, "at": ahora.isoformat()}
        try:
            store.set(COLECCION, ID, nuevo, d["version"])
            return leer(store), str(ultimo.get("que") or "")
        except VersionConflict:
            continue
    raise VersionConflict(COLECCION, ID, None)


def filtrar(cartas: list[Carta], silenciadas: frozenset[str]) -> list[Carta]:
    """Lo que entra en el Mazo: sin los tipos a los que el usuario dijo «esto no me lo
    preguntes»."""
    if not silenciadas:
        return cartas
    return [c for c in cartas if tipo_de_carta(c) not in silenciadas]


def nombre_tipo(tipo: str) -> str:
    return TIPOS.get(tipo, tipo)


_USUARIO: list[str] = []  # el nombre de quien usa la bandeja, si la instalación lo da


def registrar_usuario(nombre: str) -> None:
    """Cómo llama la voz a quien usa la bandeja (por defecto, «el usuario»)."""
    _USUARIO[:] = [nombre]


def nombre_usuario(*, inicio: bool = False) -> str:
    """Cómo llama la voz a quien usa la bandeja: el nombre registrado o «el usuario» («El
    usuario» si va al principio de una frase, con `inicio`)."""
    if _USUARIO:
        return _USUARIO[0]
    return "El usuario" if inicio else "el usuario"


def instrucciones(store: Store, *, nombre_de: Callable[[str], str] = nombre_tipo) -> str:
    """Lo que la voz recuerda de lo que el usuario ya le dijo (va al final de las instrucciones
    de la llamada). Vacío si no ha dicho nada."""
    quien = _USUARIO[0] if _USUARIO else "El usuario"
    de_quien = f"de {_USUARIO[0]}" if _USUARIO else "del usuario"
    p = explicitas(store)
    lineas: list[str] = []
    # `mira_pantalla` ya no entra aquí: la voz da por hecho siempre que el usuario no mira.
    if p.get("detalle") == "menos":
        lineas.append(
            f"{quien} quiere menos detalle: unas ocho palabras, solo lo esencial, sin listar "
            "las opciones salvo que las pida."
        )
    elif p.get("detalle") == "mas":
        lineas.append(f"{quien} quiere más detalle: hasta tres frases, con el porqué.")
    tipos = sorted(t for t in p.get("no_preguntar") or [] if t in TIPOS)
    if tipos:
        lineas.append(
            f"{quien} pidió «esto no me lo preguntes» de: "
            + ", ".join(nombre_de(t) for t in tipos)
            + ". No salen en el Feed ni las menciones; si pide verlas, usa `preferencia` "
            "con `volver_a_preguntar`."
        )
    if not lineas:
        return ""
    return f"\n\nPreferencias {de_quien} (ya te las dijo; síguelas):\n" + "\n".join(
        f"- {x}" for x in lineas
    )
