"""El Mazo, visto por la llamada.

La voz lee las mismas tarjetas que el Mazo táctil y en el mismo orden (`mazo-puro.js`: lo urgente
primero, luego lo que frena trabajo o lleva días esperando, y dentro de cada grupo por plazo y
antigüedad). Entran las siete clases de tarjeta del Mazo: preguntas de tareas, preguntas con botones
de conversaciones, imágenes por juzgar, resultados por valorar, aprendizajes y objetivos
propuestos, y recordatorios.

Solo las preguntas de tarea y las conversaciones de una sola pregunta de elegir una opción se
pueden contestar por voz. Las demás se leen con su título y una frase corta, y la voz solo permite
posponerlas, descartarlas (con confirmación) o pasar a la siguiente: nunca contesta lo que no puede
deshacer (`Carta.resoluble`).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from bandeja import bandeja, i18n, proyectos
from bandeja import mazo_plantillas as plantillas
from bandeja import mazo_preferencias as preferencias
from bandeja.mazo_tipos import Opcion, Tarjeta, limpia_opcion
from bandeja.store import Store

URGENTE_H = 48  # un plazo a menos de 48 h sube la tarjeta al principio (como el Mazo)
ESPERA_LARGA = 3  # días esperando
HEADER_MAX = 40
ZONA = ZoneInfo("Europe/Madrid")

_RECOMENDADA = re.compile(r"\((?:recomendada|recommended)\)\s*$", re.I)
# El final que comparten todas las tarjetas que la voz no puede contestar.
_SOLO_GESTOS = " Puedes decir «luego», «descártala» o «siguiente»; el detalle está en la pantalla."
_FUERA = {
    "permiso": "Hay un permiso pendiente.",
    "multiple": "Hay una pregunta de selección múltiple.",
    "varias": "Hay una pregunta de varios pasos.",
    "imagen": "Hay algo que te enseñaron por juzgar.",
    "imagen-opciones": "Hay que elegir entre varias imágenes.",
    "informativo": "Hay un aviso para leer.",
    "bloqueo": "Hay algo que hacer a mano en tu ordenador.",
    "sin-opciones": "Esta tarjeta no se puede contestar por voz.",
}


@dataclass(frozen=True)
class Carta:
    """Una tarjeta del Mazo con el dato crudo del servidor (lo que hace falta para responderla)."""

    tarjeta: Tarjeta
    # `pregunta`, `chat`, `imagen`, `resultado`, `aprendizaje`, `objetivo` o `recordatorio`
    tipo: str
    crudo: dict[str, Any] = field(compare=False)
    # Solo las preguntas de tarea y las conversaciones de una sola pregunta se contestan por voz.
    resoluble: bool = True
    # Su conversación espera también otras preguntas (`_en_grupo`): se contestan en la pantalla.
    agrupada: bool = False

    # Lo que el editor del mazo deja en la carta: sin editor, vacío.
    @property
    def tema(self) -> str:
        t = self.crudo.get("tema")
        return t if isinstance(t, str) else ""

    @property
    def alias(self) -> tuple[str, ...]:
        r = self.crudo.get("redaccion")
        a = r.get("alias") if isinstance(r, dict) else None
        return (
            tuple(x for x in a if isinstance(x, str) and x.strip()) if isinstance(a, list) else ()
        )

    @property
    def nivel(self) -> int | None:
        """El nivel de prioridad del editor (1 la más alta), o `None` si la carta no lo trae."""
        p = self.crudo.get("prioridad")
        n = p.get("nivel") if isinstance(p, dict) else None
        return n if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 3 else None

    @property
    def tipo_respuesta(self) -> str:
        t = self.crudo.get("tipoRespuesta")
        return t if isinstance(t, str) else ""

    @property
    def motivos(self) -> tuple[str, ...]:
        p = self.crudo.get("prioridad")
        m = p.get("motivos") if isinstance(p, dict) else None
        return tuple(str(x) for x in m if x) if isinstance(m, list) else ()

    @property
    def medios(self) -> tuple[str, ...]:
        """Lo que la carta lleva y el usuario no oye: `imagen`, `video` y `enlace` (en ese orden,
        sin
        repetir; solo los que hay). Como los pinta la pantalla (`cartas-puro.js`): los visuales
        de la pregunta, la imagen de una opción, la carta de una imagen, el enlace del editor y el
        de un resultado por probar."""
        it = self.crudo
        clases: list[Any] = []
        if self.tipo == "imagen":
            clases.append("imagen")
        for v in it.get("visuales") or []:
            clases.append(v.get("clase") if isinstance(v, dict) else None)
        if it.get("conImagen") is True:
            clases.append("imagen")
        for q in it.get("questions") or []:
            if not isinstance(q, dict):
                continue
            for v in (q.get("visual"), *(q.get("visuales") or [])):
                clases.append(v.get("clase") if isinstance(v, dict) else None)
            if any(isinstance(o, dict) and o.get("imagen") for o in q.get("options") or []):
                clases.append("imagen")
        r = it.get("redaccion")
        if _es_web(r.get("enlace") if isinstance(r, dict) else None) or _es_web(it.get("enlace")):
            clases.append("enlace")
        # Una página (`html`) o un documento se abren como un enlace.
        hay = {"enlace" if c in ("html", "pdf", "url", "enlace") else c for c in clases if c}
        return tuple(m for m in ("imagen", "video", "enlace") if m in hay)


def _es_web(valor: Any) -> bool:
    return isinstance(valor, str) and valor.lower().startswith(("http://", "https://"))


def _ms(valor: Any) -> float:
    """Instante en ms como `Date.parse` del Mazo: una fecha sin hora es medianoche UTC."""
    if not valor:
        return float("inf")
    texto = str(valor)
    try:
        if len(texto) <= 10:
            return datetime.fromisoformat(texto + "T00:00:00+00:00").timestamp() * 1000
        return datetime.fromisoformat(texto.replace("Z", "+00:00")).timestamp() * 1000
    except ValueError:
        return float("inf")


def _plazo(due: Any) -> float:
    """El plazo como lo mide `plazo` del Mazo: una fecha sin hora vence a las 23:59 de Madrid."""
    if not due:
        return float("nan")
    texto = str(due)
    try:
        if len(texto) <= 10:
            d = datetime.fromisoformat(texto + "T23:59:59").replace(tzinfo=ZONA)
        else:
            d = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return float("nan")
    return d.timestamp() * 1000


def nivel_cubo(
    ahora: datetime,
    *,
    due: Any = None,
    colgadas: int = 0,
    dias: int = 0,
    permiso: bool = False,
    concepto: bool = False,
    horizonte: str = "",
) -> int:
    """El `cubo` de `mazo-puro.js` para una tarjeta que no es un recordatorio."""
    d = _plazo(due)
    if d == d and d - ahora.timestamp() * 1000 < URGENTE_H * 3600e3:  # d == d: no es NaN
        return 0
    if permiso or colgadas > 0 or concepto or dias >= ESPERA_LARGA:
        return 1
    if horizonte in ("dia", "semana"):
        return 1
    return 2


def _ayuda_fuera(clase: str) -> str:
    return i18n.t(_FUERA.get(clase, _FUERA["sin-opciones"])) + i18n.t(_SOLO_GESTOS)


def tarjeta_simple(
    *,
    key: str,
    titulo: str,
    tipo: str,
    clave: str,
    proyecto: str | None,
    prioridad: str | None,
    crudo_pregunta: str | None = None,
) -> Tarjeta:
    return Tarjeta(
        key=key,
        titulo=titulo,
        contexto="",
        pregunta=crudo_pregunta or _ayuda_fuera(clave),
        opciones=(),
        proyecto=proyecto,
        prioridad=prioridad,
        tipo=tipo,
    )


def prioridad_de(nivel: int) -> str:
    return i18n.t("Urgente" if nivel == 0 else "Atención" if nivel == 1 else "Sin prisa")


def _recomendada_primero(
    ops: tuple[Opcion, ...], rec: Any
) -> tuple[tuple[Opcion, ...], int | None]:
    """Las opciones en el orden de la pantalla (`recomendadaPrimero` de `mazo-puro.js`: la
    recomendada arriba, el resto como venían): el «1» de la voz es la «A» que ve el usuario.
    `Opcion.id` sigue siendo el puesto original, que es el que entiende el servidor al responder."""
    if not (isinstance(rec, int) and not isinstance(rec, bool) and 0 <= rec < len(ops)):
        return ops, None
    return (ops[rec], *ops[:rec], *ops[rec + 1 :]), 0


def posicion_original(t: Tarjeta, opcion: int) -> int:
    """El puesto en las opciones del servidor de la opción `opcion` (índice de las que se leen)."""
    return int(t.opciones[opcion].id)


def _titulo_editado(it: dict[str, Any], defecto: str) -> str:
    """El título claro del editor si la carta lo tiene: es el que el usuario ve en
    pantalla.
    Sin redacción, el de la tarea sin su código (TAR-218…): el usuario no los entiende."""
    r = it.get("redaccion")
    t = r.get("titulo") if isinstance(r, dict) else None
    return t.strip() if isinstance(t, str) and t.strip() else plantillas.sin_codigos(defecto)


def _redactada(it: dict[str, Any], n: int) -> tuple[str, list[str]] | None:
    """La pregunta y las `n` opciones como las escribió el editor: la voz dice lo que se ve. Se
    contesta igual con la original, por su puesto."""
    r = it.get("redaccion")
    pasos = r.get("pasos") if isinstance(r, dict) else None
    if not pasos or len(pasos) != 1 or len(pasos[0]["opciones"]) != n:
        return None
    textos = []
    for o in pasos[0]["opciones"]:
        label = _RECOMENDADA.sub("", o["label"]).strip()
        textos.append(f"{label}: {o['efecto']}" if o.get("efecto") else label)
    return pasos[0]["pregunta"], textos


def _sin_codigos(c: Carta, prefijos: frozenset[str] = frozenset()) -> Carta:
    """La carta con lo que la voz dice sin códigos de tarea: título, contexto, pregunta y opciones.
    La clave y el dato crudo no cambian: con ellos se actúa, no se habla."""
    t = c.tarjeta

    def limpio(x: str) -> str:
        return plantillas.sin_codigos(x, prefijos)

    nueva = replace(
        t,
        titulo=limpio(t.titulo),
        contexto=limpio(t.contexto) if t.contexto else t.contexto,
        pregunta=limpio(t.pregunta) if t.pregunta else t.pregunta,
        opciones=tuple(replace(o, texto=limpio(o.texto)) for o in t.opciones),
    )
    return replace(c, tarjeta=nueva)


def _prefijos(store: Store) -> frozenset[str]:
    """Los prefijos de tarea de los proyectos (`prefix` de cada scope)."""
    out = {str(d["data"].get("prefix") or "") for d in store.list("scopes")}
    return frozenset(p for p in out if re.fullmatch(r"[A-Z][A-Z0-9]{1,5}", p))


def _de_tarea(it: dict[str, Any], ahora: datetime) -> tuple[Carta, int]:
    nivel = nivel_cubo(ahora, due=it.get("due"), colgadas=int(it.get("colgadasTotal") or 0))
    ops = tuple(Opcion(str(i), limpia_opcion(o)) for i, o in enumerate(it.get("options") or []))
    if not ops:
        t = tarjeta_simple(
            key=it["key"],
            titulo=_titulo_editado(it, it["title"]),
            tipo="tarea-sin-opciones",
            clave="sin-opciones",
            proyecto=it.get("scope") or None,
            prioridad=prioridad_de(nivel),
        )
        return Carta(t, "pregunta", it, resoluble=False), nivel
    red = _redactada(it, len(ops))
    if red:
        ops = tuple(Opcion(str(i), x) for i, x in enumerate(red[1]))
    ops, rec = _recomendada_primero(ops, it.get("recommended"))
    t = Tarjeta(
        key=it["key"],
        titulo=_titulo_editado(it, it["title"]),
        contexto=_titulo_editado(it, it["title"]),
        pregunta=red[0] if red else it["text"] or None,
        opciones=ops,
        proyecto=it.get("scope") or None,
        prioridad=prioridad_de(nivel),
        recomendada=rec,
        tipo="pregunta",
    )
    return Carta(t, "pregunta", it, resoluble=True), nivel


def _etiqueta(op: Any) -> tuple[str, str]:
    if not isinstance(op, dict):
        return str(op), ""
    return str(op.get("label") or "").strip(), str(op.get("description") or "").strip()


def _es_permiso(q: dict[str, Any]) -> bool:
    return bool(q.get("permiso")) or bool(
        re.fullmatch(r"(?i)\s*permiso\s*", str(q.get("header") or ""))
    )


def _en_grupo(items: list[dict[str, Any]]) -> set[str]:
    """Las preguntas que esperan junto a otras de su misma conversación. En el Feed cada una es su
    publicación; la voz no las contesta, para no cerrar una creyendo que las cierra todas."""
    grupos: dict[tuple[str, str], list[str]] = {}
    for it in items:
        qs = [q for q in it.get("questions") or [] if isinstance(q, dict)]
        if not qs or it.get("bloqueoPc"):
            continue
        if any(q.get("informativo") is True or _es_permiso(q) for q in qs):
            continue
        grupos.setdefault((str(it.get("session")), str(it.get("scope"))), []).append(it["id"])
    return {i for ids in grupos.values() if len(ids) > 1 for i in ids}


def _marcada(x: tuple[Carta, int], agrupada: bool) -> tuple[Carta, int]:
    return (replace(x[0], agrupada=True), x[1]) if agrupada else x


def _de_chat(it: dict[str, Any], ahora: datetime) -> tuple[Carta, int]:
    qs = it.get("questions") or []
    q = qs[0] if len(qs) == 1 and isinstance(qs[0], dict) else {}
    nivel = nivel_cubo(
        ahora,
        colgadas=int(it.get("colgadasTotal") or 0),
        dias=int(it.get("diasEsperando") or 0),
        permiso=_es_permiso(q),
        concepto=bool(it.get("conImagen")),
    )
    titulo = _titulo_editado(it, str(q.get("header") or it["title"]))
    if not q or it.get("conImagen") or it.get("bloqueoPc") or q.get("informativo") is True:
        clave = (
            "varias"
            if not q
            else "imagen-opciones"
            if it.get("conImagen")
            else "bloqueo"
            if it.get("bloqueoPc")
            else "informativo"
        )
        t = tarjeta_simple(
            key=it["key"],
            titulo=str(it["title"]) if not q else titulo,
            tipo="chat",
            clave=clave,
            proyecto=it.get("scope") or None,
            prioridad=prioridad_de(nivel),
        )
        return Carta(t, "chat", it, resoluble=False), nivel
    if _es_permiso(q) or q.get("multiSelect"):
        t = tarjeta_simple(
            key=it["key"],
            titulo=titulo,
            tipo="chat",
            clave="permiso" if _es_permiso(q) else "multiple",
            proyecto=it.get("scope") or None,
            prioridad=prioridad_de(nivel),
        )
        return Carta(t, "chat", it, resoluble=False), nivel
    pares = [_etiqueta(o) for o in q.get("options") or []]
    if not pares or any(not label for label, _ in pares):
        t = tarjeta_simple(
            key=it["key"],
            titulo=titulo,
            tipo="chat",
            clave="sin-opciones",
            proyecto=it.get("scope") or None,
            prioridad=prioridad_de(nivel),
        )
        return Carta(t, "chat", it, resoluble=False), nivel
    ops = tuple(
        Opcion(str(i), limpia_opcion(f"{label}: {desc}" if desc else label))
        for i, (label, desc) in enumerate(pares)
    )
    rec = next((i for i, (label, _) in enumerate(pares) if _RECOMENDADA.search(label)), None)
    red = _redactada(it, len(ops))
    if red:
        ops = tuple(Opcion(str(i), x) for i, x in enumerate(red[1]))
    ops, rec = _recomendada_primero(ops, rec)
    t = Tarjeta(
        key=it["key"],
        titulo=titulo,
        contexto=_titulo_editado(it, str(it["title"])),
        pregunta=red[0] if red else str(q.get("question") or "") or None,
        opciones=ops,
        proyecto=it.get("scope") or None,
        prioridad=prioridad_de(nivel),
        recomendada=rec,
        tipo="chat",
    )
    return Carta(t, "chat", it, resoluble=True), nivel


def _de_imagen(it: dict[str, Any], ahora: datetime) -> tuple[Carta, int]:
    nivel = nivel_cubo(ahora)
    t = tarjeta_simple(
        key=it["key"],
        titulo=str(it.get("titulo") or it.get("title") or i18n.t("Imagen")),
        tipo="imagen",
        clave="imagen",
        proyecto=it.get("scope") or None,
        prioridad=prioridad_de(nivel),
    )
    return Carta(t, "imagen", it, resoluble=False), nivel


# --- lo que las extensiones añaden al Mazo -----------------------------------------------------
# Una extensión da tarjetas de más en `bandeja.items` (`Extension.bandeja`) y dice cómo se lee cada
# clase por voz: `registrar_fuente` (de dónde salen sus tarjetas), `registrar_cartas` (clave de
# `bandeja.items` → cómo convertir cada elemento en una `Carta`) y `registrar_fuera` (la frase con
# que la voz anuncia lo que no se contesta hablando).
Fuente = Callable[[Store, datetime], Mapping[str, Any]]
Convertidor = Callable[[dict[str, Any], datetime], tuple[Carta, int]]
_FUENTES: list[Fuente] = []
_CONVERTIDORES: dict[str, Convertidor] = {}


def registrar_fuente(fuente: Fuente) -> None:
    """Una función `(store, ahora)` que da las claves extra de `bandeja.items`. Idempotente."""
    if fuente not in _FUENTES:
        _FUENTES.append(fuente)


def registrar_cartas(clave: str, convertidor: Convertidor) -> None:
    """Cómo leer por voz las tarjetas de la clave `clave` de lo que dan las fuentes: el
    convertidor devuelve la `Carta` y su cubo (el orden del Mazo)."""
    _CONVERTIDORES[clave] = convertidor


def registrar_fuera(clase: str, frase: str) -> None:
    """La frase con la que la voz anuncia una tarjeta de esa clase que no se contesta por voz."""
    _FUERA[clase] = frase


def _extension(store: Store, ahora: datetime) -> dict[str, Any]:
    """Lo que dan las extensiones registradas (vacío si no hay ninguna)."""
    out: dict[str, Any] = {}
    for fuente in _FUENTES:
        out.update(fuente(store, ahora))
    out = bandeja.sin_lo_de(out, proyectos.quitados_del_tablero(store))
    return bandeja.sin_apagados(store, out)


def fuera_de_la_voz(store: Store, ahora: datetime, en_voz: int) -> int:
    """Tarjetas del Mazo que la llamada no lee. La voz lee todas: esto queda como
    cinturón por si una tarjeta nueva del Mazo no se ha añadido aquí. Las de un tipo al que el
    usuario
    dijo «esto no me lo preguntes» tampoco están en el Mazo: no cuentan."""
    b = bandeja.items(store, None, ahora)
    ext = _extension(store, ahora)
    total = (
        len(b["preguntas"])
        + len(b["preguntas_chat"])
        + len(b["visuales_por_juzgar"])
        + sum(len(ext.get(clave) or []) for clave in _CONVERTIDORES)
    )
    todas = cartas(store, ahora, con_ocultas=True)
    ocultas = len(todas) - len(preferencias.filtrar(todas, preferencias.silenciados(store)))
    return max(0, total - en_voz - ocultas)


# El impacto que la voz le da a una carta sin prioridad del editor, según su cubo (el del Mazo).
_IMPACTO_DE_CUBO = {-1: 1, 0: 1, 1: 2}


def _impacto(c: Carta, cubo: int) -> int:
    """Lo primero que lee la voz es lo de más impacto: el nivel de prioridad que fijó
    el editor (1 la más alta) y, en lo que no lo trae, el equivalente a su cubo."""
    return c.nivel or _IMPACTO_DE_CUBO.get(cubo, 3)


def cartas(
    store: Store, ahora: datetime | None = None, *, con_ocultas: bool = False
) -> list[Carta]:
    """Las tarjetas del Mazo, en su orden (la de arriba, primera). Sin los tipos a los que el
    usuario
    dijo «esto no me lo preguntes», salvo con `con_ocultas`."""
    ahora = ahora or datetime.now(UTC)
    b = bandeja.items(store, None, ahora)
    ext = _extension(store, ahora)
    agrupadas = _en_grupo(b["preguntas_chat"])
    con_cubo: list[tuple[Carta, int]] = [
        *(_de_tarea(it, ahora) for it in b["preguntas"]),
        *(_marcada(_de_chat(it, ahora), it["id"] in agrupadas) for it in b["preguntas_chat"]),
        *(_de_imagen(it, ahora) for it in b["visuales_por_juzgar"]),
        *(
            convertir(it, ahora)
            for clave, convertir in _CONVERTIDORES.items()
            for it in ext.get(clave) or []
        ),
    ]
    con_cubo.sort(
        key=lambda x: (
            _impacto(x[0], x[1]),
            x[1],
            _ms(x[0].crudo.get("due")),
            _ms(x[0].crudo.get("since")),
            x[0].tarjeta.key,
        )
    )
    prefijos = _prefijos(store)
    todas = [_sin_codigos(c, prefijos) for c, _ in con_cubo]
    return todas if con_ocultas else preferencias.filtrar(todas, preferencias.silenciados(store))


def _palabras(texto: str) -> set[str]:
    t = unicodedata.normalize("NFD", str(texto).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return {w for w in re.sub(r"[^a-z0-9\s]", " ", t).split() if len(w) > 1}


def _raiz(palabra: str) -> str:
    """Sin el plural: plazas -> plaza, límites -> límit (plan y planta no se parecen)."""
    for fin in ("es", "s"):
        if len(palabra) > len(fin) + 3 and palabra.endswith(fin):
            return palabra[: -len(fin)]
    return palabra


def _toca(palabra: str, texto: set[str]) -> bool:
    """La palabra está en el texto, igual o en plural/singular."""
    return palabra in texto or _raiz(palabra) in {_raiz(w) for w in texto}


# Palabras inglesas que no nombran nada: sin quitarlas, «the landing» no encontraba «Landing».
_VACIAS_EN = frozenset({"the", "of", "about", "on", "for", "to", "an", "one", "with", "my"})


def coincidencias(textos: list[str], ref: str) -> list[int]:
    """Los índices de `textos` que mejor encajan con lo que el usuario nombró: los que contienen
    todas
    sus palabras (o, si ninguno, los que contienen más de la mitad). Varios a la vez = no está
    claro cuál y la voz pregunta."""
    pedidas = _palabras(ref)
    pedidas = pedidas - _VACIAS_EN or pedidas  # «the landing one»: cuentan las que nombran
    if not pedidas:
        return []
    puntuadas = [(sum(_toca(p, _palabras(t)) for p in pedidas), i) for i, t in enumerate(textos)]
    mejor = max((n for n, _ in puntuadas), default=0)
    minimo = len(pedidas) if len(pedidas) <= 2 else len(pedidas) // 2 + 1
    if mejor < minimo:
        return []
    return [i for n, i in puntuadas if n == mejor]


def _texto_tema(c: Carta) -> str:
    """El tema (`facturas-luz` → «facturas luz») y los alias con los que el usuario la
    nombraría."""
    return " ".join(x for x in (c.tema.replace("-", " "), *c.alias) if x)


def buscar(cartas: list[Carta], ref: str) -> list[Carta]:
    """Las cartas que mejor encajan con lo que el usuario nombró («lista de espera»): por su
    título
    (el claro del editor y el original), su pregunta, su proyecto, su tema y sus alias."""
    textos = [
        " ".join(
            x
            for x in (
                c.tarjeta.titulo,
                c.tarjeta.contexto,
                c.tarjeta.pregunta,
                c.tarjeta.proyecto,
                str(
                    c.crudo.get("title") or ""
                ),  # el título original, por si el usuario lo dice así
                _texto_tema(c),
            )
            if x
        )
        for c in cartas
    ]
    return [cartas[i] for i in coincidencias(textos, ref)]


def por_tema(cartas: list[Carta], tema: str) -> list[Carta]:
    """Las cartas de un tema («lo pendiente de facturas»), en el orden en que vienen. Primero por el
    tema y los alias que dejó el editor; sin ninguna, por las palabras de la carta (las cartas
    sin editor no tienen tema)."""
    hallados = coincidencias([_texto_tema(c) for c in cartas], tema)
    if hallados:
        return [cartas[i] for i in hallados if _texto_tema(cartas[i])]
    return buscar(cartas, tema)
