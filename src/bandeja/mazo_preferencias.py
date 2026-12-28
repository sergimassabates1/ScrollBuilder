"""Las preferencias de comunicación del usuario con la llamada y con el Mazo.

Un solo documento versionado, `decisor_preferencias/main` (lo leen y escriben `GET|PUT
/api/mazo/preferencias`, en `mazo_rutas`): `mira_pantalla`, `detalle`, `no_preguntar` (tipos de
tarjeta que dejan de salir en el Mazo) y `presupuesto_tarjetas`. Cada cambio hecho por voz apunta
en `historial` lo que había antes, para poder deshacerlo («vuelve a preguntármelo» o «deshaz»).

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

from bandeja import aprendizajes, i18n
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
    if q.get("permiso") or re.fullmatch(
        r"(?i)\s*(?:permiso|permission)\s*", str(q.get("header") or "")
    ):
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


def anotar_regla(store: Store, regla: Doc, antes: str | None, *, ahora: datetime, que: str) -> None:
    """Apunta en el historial un aprendizaje dictado por voz, para que `deshacer` lo quite (o lo
    vuelva a pausar, si ya estaba)."""
    # los ids se reutilizan al borrar: el texto y la fecha de alta dicen cuál era
    suya = {"id": regla["id"], "antes": antes, **_señas(regla)}
    for _ in range(3):
        d = _doc(store)
        datos = dict(d["data"]) if d else {}
        paso = {"at": ahora.isoformat(timespec="seconds"), "que": que, "antes": {}, "regla": suya}
        historial = [*(datos.get("historial") or []), paso][-HISTORIAL_MAX:]
        try:
            nuevo = {**datos, "historial": historial, "at": ahora.isoformat()}
            store.set(COLECCION, ID, nuevo, d["version"] if d else None)
            return
        except VersionConflict:
            continue
    raise VersionConflict(COLECCION, ID, None)


def _señas(regla: Doc) -> dict[str, Any]:
    return {k: regla["data"].get(k) for k in ("texto", "createdAt")}


def _deshacer_regla(store: Store, regla: dict[str, Any]) -> bool:
    """¿Quitado? `False` si con ese id ya no está lo que se apuntó: entonces no se toca nada."""
    for _ in range(3):
        doc = store.get(aprendizajes.COLECCION, regla["id"])
        if doc is None or _señas(doc) != {k: regla.get(k) for k in ("texto", "createdAt")}:
            return False
        try:
            if regla["antes"] is None:
                store.delete(aprendizajes.COLECCION, doc["id"], doc["version"])
            else:
                cambio = {"estado": regla["antes"]}
                store.update(aprendizajes.COLECCION, doc["id"], cambio, doc["version"])
            return True
        except VersionConflict:
            continue
    raise VersionConflict(aprendizajes.COLECCION, regla["id"], None)


def _validas(body: dict[str, Any]) -> dict[str, Any]:
    """De lo que manda la web, lo que es una preferencia, ya comprobado."""
    out: dict[str, Any] = {}
    if "mira_pantalla" in body:
        if not isinstance(body["mira_pantalla"], bool):
            raise ValueError(i18n.t("mira_pantalla debe ser verdadero o falso"))
        out["mira_pantalla"] = body["mira_pantalla"]
    if "detalle" in body:
        if body["detalle"] not in DETALLES:
            raise ValueError(i18n.t("detalle debe ser uno de {0}").format(", ".join(DETALLES)))
        out["detalle"] = body["detalle"]
    if "no_preguntar" in body:
        lista = body["no_preguntar"]
        if (
            not isinstance(lista, list)
            or len(lista) > 40
            or not all(isinstance(x, str) and 0 < len(x) <= 60 for x in lista)
        ):
            raise ValueError(i18n.t("no_preguntar debe ser una lista de tipos (texto)"))
        out["no_preguntar"] = sorted(set(lista))
    if "presupuesto_tarjetas" in body:
        p = body["presupuesto_tarjetas"]
        if p is not None and (not isinstance(p, int) or isinstance(p, bool) or not 1 <= p <= 50):
            raise ValueError(i18n.t("presupuesto_tarjetas debe ser un número de 1 a 50 o null"))
        out["presupuesto_tarjetas"] = p
    return out


def guardar(store: Store, body: dict[str, Any], *, ahora: datetime) -> dict[str, Any]:
    """Lo cambiado desde la web: validado y sin apuntar en el historial (ese es el de la voz)."""
    cambios = _validas(body)
    if not cambios:
        raise ValueError(i18n.t("no hay ninguna preferencia que cambiar"))
    for _ in range(3):
        d = _doc(store)
        datos = {**(d["data"] if d else {}), **cambios, "at": ahora.isoformat()}
        try:
            store.set(COLECCION, ID, datos, d["version"] if d else None)
            return leer(store)
        except VersionConflict:
            continue
    raise VersionConflict(COLECCION, ID, None)


def deshacer(store: Store, *, ahora: datetime) -> tuple[dict[str, Any], str, bool] | None:
    """Vuelve atrás el último cambio por voz: `(preferencias, qué era, si se ha podido)`. `None`
    si no hay ninguno."""
    d = _doc(store)
    if d is None or not d["data"].get("historial"):
        return None
    ultimo = d["data"]["historial"][-1]
    # la regla, antes de tocar el historial: si no se puede escribir, todo queda como estaba
    hecho = _deshacer_regla(store, ultimo["regla"]) if ultimo.get("regla") else True
    for _ in range(3):
        d = _doc(store)
        datos = dict(d["data"]) if d else {}
        historial = list(datos.get("historial") or [])
        if d is None or ultimo not in historial:
            return leer(store), str(ultimo.get("que") or ""), hecho
        historial.remove(ultimo)  # ese y no «el último»: el anterior no se toca
        nuevo = {**datos, **ultimo["antes"], "historial": historial, "at": ahora.isoformat()}
        try:
            store.set(COLECCION, ID, nuevo, d["version"])
            return leer(store), str(ultimo.get("que") or ""), hecho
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
    return i18n.t(TIPOS.get(tipo, tipo))


_USUARIO: list[str] = []  # el nombre de quien usa la bandeja, si la instalación lo da


def registrar_usuario(nombre: str) -> None:
    """Cómo llama la voz a quien usa la bandeja (por defecto, «el usuario»)."""
    _USUARIO[:] = [nombre]


def nombre_usuario(*, inicio: bool = False) -> str:
    """Cómo llama la voz a quien usa la bandeja: el nombre registrado o «el usuario» («El
    usuario» si va al principio de una frase, con `inicio`)."""
    if _USUARIO:
        return _USUARIO[0]
    return i18n.t("El usuario") if inicio else i18n.t("el usuario")


def instrucciones(store: Store, *, nombre_de: Callable[[str], str] = nombre_tipo) -> str:
    """Lo que la voz recuerda de lo que el usuario ya le dijo (va al final de las instrucciones
    de la llamada). Vacío si no ha dicho nada."""
    quien = _USUARIO[0] if _USUARIO else i18n.t("El usuario")
    de_quien = i18n.t("de {0}").format(_USUARIO[0]) if _USUARIO else i18n.t("del usuario")
    p = explicitas(store)
    lineas: list[str] = []
    # `mira_pantalla` ya no entra aquí: la voz da por hecho siempre que el usuario no mira.
    if p.get("detalle") == "menos":
        lineas.append(
            i18n.t(
                "{0} quiere menos detalle: unas ocho palabras, solo lo esencial, sin listar "
                "las opciones salvo que las pida."
            ).format(quien)
        )
    elif p.get("detalle") == "mas":
        lineas.append(
            i18n.t("{0} quiere más detalle: hasta tres frases, con el porqué.").format(quien)
        )
    tipos = sorted(t for t in p.get("no_preguntar") or [] if t in TIPOS)
    if tipos:
        lineas.append(
            i18n.t("{0} pidió «esto no me lo preguntes» de: ").format(quien)
            + ", ".join(nombre_de(t) for t in tipos)
            + i18n.t(
                ". No salen en el Feed ni las menciones; si pide verlas, usa `preferencia` "
                "con `volver_a_preguntar`."
            )
        )
    if not lineas:
        return ""
    return i18n.t("\n\nPreferencias {0} (ya te las dijo; síguelas):\n").format(
        de_quien
    ) + "\n".join(f"- {x}" for x in lineas)
