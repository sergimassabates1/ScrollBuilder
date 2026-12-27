"""Lo que dice la voz de la llamada: plantillas rellenadas con lo que hay en el store.

Sin modelo de lenguaje: la voz lee solo lo que está en la tarjeta y nunca inventa. Estas funciones
son puras (texto dentro, texto fuera) para que se puedan probar sin audio.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Any

from bandeja import i18n
from bandeja.mazo_tipos import Tarjeta, limpia_opcion

CONTEXTO_MAX = 140
PREGUNTA_MAX = 300
OPCION_MAX = 110
OPCIONES_MAX = 5  # más se leen cansando: «y 3 más»

_SEPARADOR = re.compile(r"\s(?:\u2014|\u2013|-|\u2192)\s|:\s")
_MARCAS = re.compile(r"[*_`#>|]+")
_URL = re.compile(r"https?://\S+")
_ID = re.compile(r"\b([A-Z]{2,5})-(\d+)\b")
# Un código de tarea es un prefijo de proyecto y un número: «TAR-218», «PRA-398» (y, como lo lee la
# voz, «TAR 218»). Con guion vale cualquier prefijo de 2 a 5 letras salvo siglas que no son de tarea
# (UTF-8, GPT-4, COVID-19...); con espacio solo un prefijo de proyecto conocido: «IVA 21», «LO 3»,
# «TLS 1.3» o «HTML 5» no son códigos.
# Los prefijos conocidos los trae cada instalación (`registrar_prefijos`, p. ej. los de sus
# proyectos).
PREFIJOS_TAREA: set[str] = set()


def registrar_prefijos(*prefijos: str) -> None:
    """Añade prefijos de código de tarea conocidos («TAR» de «TAR 218»): una extensión los apunta
    al cargar."""
    PREFIJOS_TAREA.update(p.upper() for p in prefijos)
    _regex_codigos.cache_clear()


_NO_ES_TAREA = (
    "UTF|GPT|ISO|SHA|USB|MP|HTTP|IPV|COVID|TLS|SSL|TCP|UDP|AES|RSA|MD|WPA|IEEE|RFC|ECMA|PDF|IVA"
)


@lru_cache(maxsize=16)
def _regex_codigos(prefijos: frozenset[str]) -> tuple[re.Pattern[str], ...]:
    conocidos = "|".join(sorted(re.escape(p) for p in prefijos | PREFIJOS_TAREA))
    con_guion = rf"\b(?!(?:{_NO_ES_TAREA})-)[A-Z]{{2,5}}-\d{{1,5}}\b"
    # con espacio solo un prefijo conocido; sin ninguno, solo vale el código con guion
    con_espacio = rf"|\b(?:{conocidos}) \d{{1,5}}\b" if conocidos else ""
    codigo = f"(?:{con_guion}{con_espacio})"
    return (
        re.compile(rf"^\s*{codigo}\s*[·:|\-\u2013\u2014]*\s*"),
        re.compile(rf"\s*[\(\[]\s*{codigo}(?:\s*(?:,|y|/)\s*{codigo})*\s*[\)\]]"),
        re.compile(codigo),
    )


def sin_codigos(texto: str, prefijos: frozenset[str] = frozenset()) -> str:
    """El texto sin códigos de tarea (TAR-218, PRA-398...), que al usuario no le dicen nada: la voz
    dice el título y el tema. Un código al principio se va con su separador («TAR-533 · CLO:
    entrega» → «CLO: entrega»), uno entre paréntesis se va entero y uno suelto pasa a «otra
    tarea». Si solo era un código, «una tarea». `prefijos`: los de los proyectos, además de los de
    siempre, para el código con espacio («TAR 218»)."""
    principio, parentesis, suelto = _regex_codigos(frozenset(prefijos))
    t = principio.sub("", str(texto))
    t = parentesis.sub("", t)
    otra = i18n.t("otra tarea")
    t = suelto.sub(otra, t)
    t = re.sub(r"\s+", " ", t).strip()
    if t == otra or not t:
        return i18n.t("una tarea")
    return t


def para_voz(texto: str, maximo: int | None = None) -> str:
    """Quita lo que la voz leería mal (marcas de markdown, enlaces, «ABC-316») y recorta sin partir
    palabras."""
    t = _URL.sub(i18n.t("un enlace"), str(texto))
    t = _ID.sub(r"\1 \2", t)
    t = _MARCAS.sub("", t).replace("→", i18n.t(" a ")).replace("&", i18n.t(" y "))
    t = re.sub(r"\s+", " ", t).strip()
    if maximo and len(t) > maximo:
        t = t[:maximo].rsplit(" ", 1)[0].rstrip(" ,;:.") + "..."
    return t


_MEDIO = {"imagen": "una imagen", "video": "un vídeo", "enlace": "un enlace"}
_MIRALO = {"imagen": "mírala", "video": "míralo", "enlace": "ábrelo"}


def aviso_medios(medios: tuple[str, ...] | list[str]) -> str:
    """Lo que la voz dice cuando la carta lleva una imagen, un vídeo o un enlace: el usuario no
    mira la
    pantalla y por voz no se ve. Vacío si no lleva ninguno."""
    hay = [m for m in ("imagen", "video", "enlace") if m in medios]
    if not hay:
        return ""
    if len(hay) == 1:
        return i18n.t("Tiene {0}: desbloquea el móvil y {1} un segundo.").format(
            i18n.t(_MEDIO[hay[0]]), i18n.t(_MIRALO[hay[0]])
        )
    primeros = ", ".join(i18n.t(_MEDIO[m]) for m in hay[:-1])
    cola = i18n.t("{0} y {1}").format(primeros, i18n.t(_MEDIO[hay[-1]]))
    return i18n.t("Tiene {0}: desbloquea el móvil y échales un ojo un segundo.").format(cola)


def _plural(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


def contexto_corto(t: Tarjeta) -> str:
    base = t.contexto.strip() or t.titulo.strip()
    if t.proyecto and t.contexto.strip() == "":
        base = f"{t.proyecto}, {base}"
    return para_voz(base, CONTEXTO_MAX)


def titulo_opcion(texto: str) -> str:
    """Lo que se dice de una opción: su título, sin el efecto que va tras « - » o «: »."""
    limpio = limpia_opcion(texto)
    m = _SEPARADOR.search(limpio)
    return para_voz(limpio[: m.start()] if m else limpio, OPCION_MAX)


LETRAS = "ABCDEFGHIJ"


def opciones(t: Tarjeta, letras: bool = False) -> str:
    """«Opciones: 1, sí, esta semana. 2, no, tras la demo.» Vacío si no hay opciones.
    Con `letras` (la voz del Mazo) «A, sí, esta semana. B, no, tras la demo.»: las letras
    que la tarjeta del Mazo pone junto a cada opción."""
    if not t.opciones:
        return ""
    partes = [
        f"{LETRAS[i - 1] if letras and i <= len(LETRAS) else i}, {titulo_opcion(o.texto)}"
        for i, o in enumerate(t.opciones[:OPCIONES_MAX], 1)
    ]
    resto = len(t.opciones) - OPCIONES_MAX
    if resto > 0:
        partes.append(i18n.t("y {0}").format(_plural(resto, i18n.t("más"), i18n.t("más"))))
    return i18n.t("Opciones: ") + ". ".join(partes) + "."


ELIGE = "¿Cuál eliges?"


def tarjeta(t: Tarjeta, intro: str, letras: bool = False) -> str:
    """`intro` es «La primera» o «Siguiente»: «La primera, <contexto>: <pregunta>. Opciones…»."""
    pregunta = para_voz(t.pregunta or "", PREGUNTA_MAX)
    cabecera = f"{intro}, {contexto_corto(t)}"
    cuerpo = f"{cabecera}: {pregunta}" if pregunta else cabecera
    if cuerpo[-1] not in ".?!":
        cuerpo += "."
    ops = opciones(t, letras)
    if not ops:
        return cuerpo
    # «¿Cuál eliges?» solo en la voz de respaldo (Piper); Gemini Live (`letras`) pregunta a su modo.
    return f"{cuerpo} {ops}" if letras else f"{cuerpo} {ops} {i18n.t(ELIGE)}"


def _quedan(n: int) -> str:
    return i18n.t("Queda {0}").format(n) if n == 1 else i18n.t("Quedan {0}").format(n)


def inicio(n: int, primera: Tarjeta | None, fuera: int = 0) -> str:
    """`fuera`: tarjetas del Mazo que la voz no lee (si alguna nueva no se ha añadido): se dice
    que están en la pantalla para que «nada pendiente» no sea falso."""
    mas = i18n.t(" {0} más en la pantalla.").format(_quedan(fuera)) if fuera else ""
    if primera is None:
        if fuera:
            return i18n.t("No tengo tarjetas que leerte por voz. {0} en la pantalla.").format(
                _quedan(fuera)
            )
        return i18n.t("No tienes nada pendiente.")
    cuantas = i18n.t("una tarjeta") if n == 1 else i18n.t("{0} tarjetas").format(n)
    # Frases cortas y que van al grano: cuántas hay y por cuál empiezo.
    que_puedo = i18n.t(" que puedo leerte") if fuera else ""
    intro = i18n.t("Empiezo por la primera") if n > 1 else i18n.t("Es esta")
    return i18n.t("Tienes {0}{1}.{2} {3}").format(cuantas, que_puedo, mas, tarjeta(primera, intro))


def siguiente(t: Tarjeta | None) -> str:
    if t is None:
        return i18n.t("No te quedan más tarjetas que leerte.")
    return tarjeta(t, i18n.t("Siguiente"))


def apuntado(opcion: str) -> str:
    return i18n.t("Apuntado: {0}.").format(titulo_opcion(opcion))


def confirmar_opcion(opcion: str) -> str:
    return i18n.t("¿Entiendo que eliges «{0}»?").format(titulo_opcion(opcion))


def confirmar_descartar(t: Tarjeta) -> str:
    return i18n.t("¿La descarto? Es «{0}».").format(para_voz(t.titulo, CONTEXTO_MAX))


def confirmar_posponer(para: str | None = None) -> str:
    return i18n.t("¿La dejo para {0}?").format(para) if para else i18n.t("¿La dejo para luego?")


NO_ENTENDIDO = "No te he entendido."
NO_OIDO = "No te he oído. Repítelo."
SIN_TARJETA_AHORA = (
    "Ahora mismo no hay ninguna tarjeta que contestar. "
    "Puedo repetirte lo que hay en pantalla, o puedes decir «colgar»."
)
SOLO_GESTOS = "Puedes decir «luego», «descártala» o «siguiente»; el detalle está en la pantalla."
CHARLA = "Te leo el Feed y apunto lo que decidas. Di «siguiente» para seguir."

_SALUDOS = (
    "hola",
    "buenas",
    "buenos dias",
    "buenas tardes",
    "buenas noches",
    "que tal",
    "qué tal",
    "hey",
    "saludos",
    "como estas",
    "cómo estás",
    "hello",
    "hi",
    "good morning",
    "good afternoon",
    "good evening",
    "how are you",
    "what's up",
)
_PREGUNTA = re.compile(
    r"^(que|qué|cual|cuál|como|cómo|cuando|cuándo|donde|dónde|quien|quién|cuanto|cuánto|"
    r"por que|por qué|puedes|podrias|podrías|sabes|tienes|hay|vas|estas|estás|"
    r"what|which|how|when|where|who|why|can you|could you|do you|are you|is there)\b"
)


def parece_charla(frase: str) -> bool:
    """¿Es una pregunta o un saludo más que una orden? Solo se usa cuando no se entendió."""
    t = re.sub(r"\s+", " ", str(frase).strip().lower())
    if not t:
        return False
    if "?" in str(frase) or "¿" in str(frase):
        return True
    return any(t == s or t.startswith(s + " ") for s in _SALUDOS) or bool(_PREGUNTA.match(t))


def no_entendido(t: Tarjeta | None) -> str:
    """Lo que la voz dice cuando la frase no es una orden útil: qué hay y qué se puede decir."""
    if t is None:
        return i18n.t(SIN_TARJETA_AHORA)
    ops = opciones(t)
    if not ops:
        return f"{i18n.t(NO_ENTENDIDO)} {i18n.t(SOLO_GESTOS)}"
    return i18n.t("{0} Las opciones son: {1}").format(
        i18n.t(NO_ENTENDIDO), ops.removeprefix(i18n.t("Opciones: "))
    )


def nada(t: Tarjeta | None, frase: str = "") -> str:
    ayuda = no_entendido(t)
    return f"{i18n.t(CHARLA)} {ayuda}" if parece_charla(frase) else ayuda


ESTADO_MAX = 700  # caracteres del bloque «ESTADO DEL SISTEMA» que lee Haiku
ESTADO_POR_DEFECTO_MAX = 300  # sin palabra clave solo se mira lo que está en marcha, y corto

# Qué consulta del sistema pide cada frase (palabras sin tildes, como las del oído).
_CONSULTAS_DE_LA_FRASE: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (
        re.compile(
            r"\b(en marcha|trabajando|haciendo|ejecutando|corriendo|tareas|"
            r"running|working|doing|in progress|tasks)\b"
        ),
        ("en_marcha",),
    ),
    (
        re.compile(
            r"\b(mazo|feed|fid|tarjetas|pendientes?|esperando|por contestar|"
            r"deck|cards|pending|waiting|to answer)\b"
        ),
        ("mazo", "pendiente"),
    ),
    (
        re.compile(
            r"\b(suscripcion|cuota|cuanto (me )?queda|limite|consumo|uso|"
            r"subscription|quota|how much.{0,12} left|limit|usage)\b"
        ),
        ("suscripcion",),
    ),
    (re.compile(r"\b(conversacion(es)?|conversations?|chats?)\b"), ("conversaciones",)),
)
_ID_CHAT = re.compile(r",? id [0-9A-Za-z-]{4,}")


def _sin_tildes(texto: str) -> str:
    base = unicodedata.normalize("NFD", str(texto).lower())
    return "".join(c for c in base if unicodedata.category(c) != "Mn")


def consultas_del_estado(frase: str) -> list[str]:
    """Qué leer del sistema (`llamada_live.consultar`) para contestar esta frase libre, elegido por
    palabras clave: «en marcha» -> `en_marcha`; «mazo, feed, tarjetas, pendiente» -> `mazo` y
    `pendiente`; «suscripción, cuota, cuánto me queda» -> `suscripcion`; «conversaciones, chats»
    -> `conversaciones`. Sin ninguna palabra, solo `en_marcha`."""
    t = _sin_tildes(frase)
    quedan: list[str] = []
    for patron, consultas in _CONSULTAS_DE_LA_FRASE:
        if patron.search(t):
            quedan += [c for c in consultas if c not in quedan]
    return quedan or ["en_marcha"]


def dice_en_marcha(frase: str) -> bool:
    """¿La frase pregunta de verdad por lo que hay en marcha (y no es el valor por defecto)?"""
    return bool(_CONSULTAS_DE_LA_FRASE[0][0].search(_sin_tildes(frase)))


def bloque_estado(textos: list[str], *, por_defecto: bool = False) -> str:
    """El bloque «ESTADO DEL SISTEMA» (solo lectura) con lo que devolvieron las consultas: sin
    códigos de tarea (la voz no lee ids), de ~700 caracteres como mucho y repartido entre las
    consultas. Vacío si no hay nada que contar."""
    textos = [t for t in textos if t and t.strip()]
    if not textos:
        return ""
    tope = ESTADO_POR_DEFECTO_MAX if por_defecto else ESTADO_MAX
    cada = max(80, tope // len(textos))
    lineas = [para_voz(sin_codigos(_ID_CHAT.sub("", t)), cada) for t in textos]
    bloque = "\n".join(f"- {linea}" for linea in lineas)
    return para_voz_lineas(bloque, tope + 2 * len(lineas))


def para_voz_lineas(bloque: str, maximo: int) -> str:
    """Recorta un bloque de varias líneas sin partir palabras (la última línea acaba en «...»)."""
    if len(bloque) <= maximo:
        return bloque
    return bloque[:maximo].rsplit(" ", 1)[0].rstrip(" ,;:.-\n") + "..."


def contexto_redactor(
    t: Tarjeta | None,
    quedan: int,
    resumen: dict[str, int],
    ultimo_decir: str,
    estado: str = "",
) -> str:
    """El bloque CONTEXTO que lee Haiku para redactar una frase libre: solo lectura, con
    lo que ya hay en la pila de la llamada. Si algo no está aquí, Haiku no lo sabe."""
    if t is None:
        lineas = [i18n.t("No hay ninguna tarjeta en curso.")]
    else:
        lineas = [i18n.t("Tarjeta en curso: {0}").format(para_voz(t.titulo, CONTEXTO_MAX))]
        if t.proyecto:
            lineas.append(i18n.t("Proyecto: {0}").format(para_voz(t.proyecto, 60)))
        lineas.append(i18n.t("Contexto de la tarjeta: {0}").format(contexto_corto(t)))
        if t.pregunta:
            lineas.append(
                i18n.t("Pregunta de la tarjeta: {0}").format(para_voz(t.pregunta, PREGUNTA_MAX))
            )
        if ops := opciones(t):
            lineas.append(ops)
    lineas.append(i18n.t("Tarjetas que quedan por leer en esta llamada: {0}").format(quedan))
    hechas = [
        f"{n} {i18n.t(nombre)}"
        for clave, nombre in (
            ("resueltas", "resueltas"),
            ("pospuestas", "pospuestas"),
            ("encargos", "encargadas"),
            ("descartadas", "descartadas"),
        )
        if (n := resumen.get(clave, 0))
    ]
    contado = ", ".join(hechas) if hechas else i18n.t("aún nada contestado")
    lineas.append(i18n.t("En esta llamada: ") + contado)
    if ultimo_decir.strip():
        lineas.append(
            i18n.t("Lo último que dijiste en voz alta: {0}").format(para_voz(ultimo_decir, 300))
        )
    if estado.strip():
        lineas.append(
            i18n.t(
                "ESTADO DEL SISTEMA (solo lectura; es todo lo que sabes de lo que hay en marcha, "
                "el "
                "Feed, la suscripción y las conversaciones; si lo que preguntan no está aquí, di "
                "que "
                "no lo tienes):\n"
            )
            + estado
        )
    return "\n".join(lineas)


DESHECHO = "Deshecho."
NADA_QUE_DESHACER = "Ya no se puede deshacer."
NO_CONFIRMADO = "Vale, no hago nada."
POSPUESTA = "La dejo para luego."
DESCARTADA = "Descartada."
SALTADA = "Vale, la dejo para el final."
SIN_OPCIONES = "Esta tarjeta no tiene opciones: puedes dejarla para luego o descartarla."
YA_CONTESTADA = "Esa tarjeta ya estaba contestada."
SIN_TARJETA = "No hay ninguna tarjeta en curso."


def carta_pedida(t: Tarjeta) -> str:
    return tarjeta(t, i18n.t("Aquí la tienes"))


def carta_no_encontrada(ref: str) -> str:
    quien = i18n.t(" sobre «{0}»").format(para_voz(ref, 60)) if ref else ""
    return i18n.t("No encuentro ninguna carta{0} en el Feed.").format(quien)


def cartas_n(n: int) -> str:
    return _plural(n, i18n.t("carta"), i18n.t("cartas"))


def carta_sin_ordinal(n: int) -> str:
    if not n:
        return i18n.t(SIN_TARJETA)
    return i18n.t("El Feed solo tiene {0}.").format(cartas_n(n))


def cartas_parecidas(titulos: list[str]) -> str:
    cuales = "; ".join(para_voz(t, 50) for t in titulos[:3])
    return i18n.t(
        "Hay varias que encajan: {0}. Dime cuál, con otra palabra o por su número."
    ).format(cuales)


# --- lo que Gemini hace y la llamada local no tenía ----------------------------------
MEJORA_APUNTADA = "Apuntado."
NO_HAY_APARTADAS = "No hay nada apartado que recuperar."
NO_SE_RESPONDE = "Esa no se contesta por voz: respóndela tú desde el móvil."
SIN_TEXTO_RESPUESTA = "¿Qué respondo?"
SIN_CONVERSACION = "No encuentro esa conversación."


def confirmar_mejora(texto: str) -> str:
    return i18n.t("¿Lo apunto como mejora? «{0}». Dime sí.").format(
        para_voz(texto, 90).rstrip(" .,;:")
    )


def confirmar_respuesta(titulo: str, texto: str) -> str:
    return i18n.t(
        "Voy a responder «{0}» a «{1}». No se puede deshacer. ¿La envío? Dime sí."
    ).format(para_voz(texto, 110).rstrip(" .,;:"), para_voz(titulo, 60))


def respondida(titulo: str) -> str:
    return i18n.t("Respondida con tus palabras: {0}.").format(para_voz(titulo, 80))


def posponer_para(para: str) -> str:
    return i18n.t("La dejo para {0}.").format(para)


def sin_pendiente_de(de: str) -> str:
    return i18n.t("No tienes nada pendiente{0}.").format(de)


def conversacion_abierta(titulo: str, proyecto: str, ultimo: str = "") -> str:
    """Lo que dice la voz al abrir una conversación si Haiku no la cuenta: título y proyecto, y lo
    último que se dijo en ella."""
    quien = i18n.t(" de {0}").format(para_voz(proyecto, 40)) if proyecto else ""
    cola = i18n.t(" Lo último: {0}").format(para_voz(ultimo, 140)) if ultimo else ""
    return i18n.t("Abierta «{0}»{1}.{2}").format(para_voz(titulo, 80), quien, cola)


# --- preferencias, lista de conversaciones y doble sí --------------------------------
LISTA_VOZ_MAX = 3  # las que se dicen en voz alta de una vez; el resto, «y N más»
SIN_CONVERSACIONES = "No tienes conversaciones recientes."
PREFERENCIA_NO_ENTENDIDA = "No sé de qué tipo de tarjeta hablas: dímelo o ponme una delante."
DESHECHA_PREFERENCIA = "Deshecho: lo que te dije de cómo hablarte."
SOLO_EL_SI_FUERTE = "Para hacerlo necesito un «sí, hazlo». Cualquier otra cosa lo cancela."


def lista_conversaciones(filas: list[dict[str, Any]], total: int, de: str = "") -> str:
    """«Tienes 12 conversaciones. La 1: …, de Proyecto A, trabajando. …» Sin ids ni códigos: la voz
    dice el título y el proyecto; para abrir una, «abre la conversación 2»."""
    if not filas:
        if not de:
            return i18n.t(SIN_CONVERSACIONES)
        return i18n.t("No tienes conversaciones recientes{0}.").format(de)
    cuantas = _plural(total, i18n.t("conversación reciente"), i18n.t("conversaciones recientes"))
    dichas = filas[:LISTA_VOZ_MAX]
    partes = []
    for f in dichas:
        proy = i18n.t(" de {0}").format(para_voz(f["proyecto"], 30)) if f.get("proyecto") else ""
        trabaja = i18n.t(", trabajando") if f.get("trabajando") else ""
        dicho = sin_codigos(para_voz(f["titulo"], 60))
        partes.append(i18n.t("La {0}: {1}{2}{3}.").format(f["n"], dicho, proy, trabaja))
    resto = total - len(dichas)
    mas = i18n.t(" Y {0} más.").format(resto) if resto > 0 else ""
    return i18n.t("Tienes {0}{1}. {2}{3} Di «abre la conversación 2» y la abro.").format(
        cuantas, de, " ".join(partes), mas
    )


def confirmar_sensible(titulo: str, opcion: str) -> str:
    """Primer paso del doble sí: la voz repite la opción con su nombre, no «la primera»."""
    return i18n.t("Esta tarjeta es delicada: «{0}». ¿Entiendo que eliges «{1}»? Dime sí.").format(
        para_voz(titulo, 70), titulo_opcion(opcion)
    )


def efectos_sensible(efectos: str) -> str:
    """Segundo paso: qué efecto tiene, y el «sí» que hace falta después de oírlo."""
    return i18n.t(
        "Ojo: {0}. No tiene vuelta atrás. "
        "Si de verdad quieres hacerlo, dime «sí, hazlo»; cualquier otra cosa lo cancela."
    ).format(efectos)


def hecho_sensible(opcion: str) -> str:
    return i18n.t("Hecho: «{0}», sin vuelta atrás.").format(titulo_opcion(opcion))


def abre_pantalla(nombre: str) -> str:
    return i18n.t("Abro {0}.").format(nombre)


def error(motivo: str) -> str:
    return i18n.t("No he podido hacerlo: {0}.").format(para_voz(motivo, 120))


ENCARGO_MAX = 110  # la frase del usuario, recortada, que la voz repite al pedir confirmación
PREGUNTA_PROYECTO = "¿En qué proyecto?"
PROYECTO_NO_ENTENDIDO = "No he reconocido el proyecto, así que no encargo nada."
SIN_PROYECTOS = "No tengo ningún proyecto al que encargarlo, así que no encargo nada."
ENCARGO_DESHECHO = "Deshecho: he cancelado el encargo."


def id_dicho(tid: str) -> str:
    """«TAR-45» como lo dice la voz: las letras una a una y el número, «T A R 45»."""
    m = re.fullmatch(r"([A-Za-z]+)-(\d+)", str(tid).strip())
    if m is None:
        return para_voz(str(tid), 30)
    return f"{' '.join(m.group(1).upper())} {m.group(2)}"


def confirmar_encargo(proyecto: str, frase: str, grande: bool = False) -> str:
    """«Voy a encargar a Proyecto A: <frase>. ¿Lo hago? Dime sí.» La frase es la del usuario."""
    que = para_voz(frase, ENCARGO_MAX).rstrip(" .,;:!?")  # el oído da la frase con su punto
    if grande:
        return i18n.t(
            "Voy a encargar a {0} un primer plan de esto: {1}. ¿Lo hago? Dime sí."
        ).format(proyecto, que)
    return i18n.t("Voy a encargar a {0}: {1}. ¿Lo hago? Dime sí.").format(proyecto, que)


def encargado(titulo: str, tid: str) -> str:
    return i18n.t("Encargado: {0} ({1}).").format(para_voz(titulo, 80), id_dicho(tid))


def resumen_hablado(resueltas: int, pospuestas: int, encargos: int, descartadas: int) -> str:
    """«Hasta luego. Has resuelto 2 tarjetas, pospuesto 1 y descartado 1.»"""
    partes = []
    if resueltas:
        cuantas = _plural(resueltas, i18n.t("tarjeta"), i18n.t("tarjetas"))
        partes.append(i18n.t("resuelto {0}").format(cuantas))
    if pospuestas:
        partes.append(i18n.t("pospuesto {0}").format(pospuestas))
    if encargos:
        hechos = _plural(encargos, i18n.t("tarea"), i18n.t("tareas"))
        partes.append(i18n.t("encargado {0}").format(hechos))
    if descartadas:
        partes.append(i18n.t("descartado {0}").format(descartadas))
    if not partes:
        return i18n.t("Hasta luego. No has cambiado nada.")
    unidas = partes[0]
    if len(partes) > 1:
        unidas = i18n.t("{0} y {1}").format(", ".join(partes[:-1]), partes[-1])
    return i18n.t("Hasta luego. Has {0}.").format(unidas)
