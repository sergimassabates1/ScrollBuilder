"""«Acción en tu PC»: lo que una sesión no puede hacer y el usuario sí, sentado en su PC.

Un PR que no se despliega porque falta un `sudo`, un inicio de sesión en el navegador, enchufar o
reiniciar algo, una clave que solo está en su máquina: la sesión no lo puede hacer ni pidiendo un
permiso (`pedir_permiso` abre reglas; esto lo tiene que hacer una persona). Antes se quedaba en una
línea del informe final que nadie veía. `mcp__bandeja__bloqueo_pc` (servidor `mcp_bandeja.py`) lo
deja como un tipo de aviso propio: una pregunta con botones (la misma ruta que `preguntar`:
`hilo.py` la guarda en el paso, la sesión la señala en `preguntaPendiente`, y la Bandeja, el mazo y
el push la pintan) con el sello «Acción en tu PC» y el título del aviso propio. «Hecho»
reanuda la sesión para que lo compruebe y siga con lo que quedó parado.
"""

from __future__ import annotations

import re
import shlex
import unicodedata
from collections.abc import Sequence
from typing import Any

from bandeja import i18n
from bandeja.preguntas import URGENCIA

SERVIDOR = "bandeja"
HERRAMIENTA = "bloqueo_pc"
NOMBRE_COMPLETO = f"mcp__{SERVIDOR}__{HERRAMIENTA}"

TIPO = "pc"  # el sello de «ES TUYA» (`preguntas.js` lo pinta como «Acción en tu PC»)
NOMBRE = "Acción en tu PC"  # el nombre del tipo de aviso: sello, marca y título del push
HEADER = "En tu PC"
HECHO = "Hecho"
AHORA_NO = "Ahora no"

ACCION_MAX = 140
PASOS_MAX = 400  # `pasos` en un solo texto (sesiones que aún tienen el esquema de antes)
PASOS_N_MAX = 8
PASO_TEXTO_MAX = 160
COMANDO_MAX = 600
CONTEXTO_MAX = 120  # `por_que`, `desbloquea` y `si_no`: los de `preguntas` (caben en el móvil)

RESPUESTA_AL_MODELO = i18n.t(
    "Bloqueo apuntado en la bandeja como «Acción en tu PC». Termina tu turno si "
    "lo que queda depende de él; si no, sigue con lo demás y cuéntalo. Cuando el "
    "usuario diga «Hecho», se te reanuda: comprueba que de verdad está hecho y "
    "sigue con lo que quedó parado. Si eres un subagente, el usuario no lo ve: "
    "pon el bloqueo en tu informe a quien te lanzó."
)

DESCRIPCION = i18n.t(
    "Avisa al usuario, como «{0}» en la bandeja, de algo que solo puede hacer él "
    "en su PC y que te frena (un PR que no se despliega, una tarea a medias): un "
    "`sudo`, iniciar sesión en una web o una CLI, una clave que solo está en su "
    "máquina, enchufar o reiniciar algo. Úsala solo si de verdad no hay otra vía "
    "(si es un permiso de Claude Code, es `pedir_permiso`) y una vez por "
    "bloqueo. `accion` es el título de la tarjeta: qué tiene que hacer, en "
    "lenguaje llano, empezando por el verbo y mejor en 60 caracteres («Publica "
    "el plugin en GitHub»; máximo {1}), sin los pasos; `pasos`: la lista, en "
    "orden y con una sola acción en cada uno. Lo que se pega en la terminal va "
    "en `comando` y lo que se pega en un campo de una web, en `valor`, exactos y "
    "sin nada más: salen en su bloque con un botón «Copiar»; lo que se hace a "
    "mano (abrir, pulsar, enchufar) va en `texto` (máximo {2} pasos). `por_que`: "
    "por qué no lo puedes hacer tú; `desbloquea`: qué queda parado (el PR, la "
    "tarea o el despliegue); `si_no`: qué pasa si no lo hace (un hecho; máximo "
    "{3} cada uno). Antes, deja hecho todo lo que no dependa de ello."
).format(i18n.t(NOMBRE), ACCION_MAX, PASOS_N_MAX, CONTEXTO_MAX)

ESQUEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "accion": {
            "type": "string",
            "maxLength": ACCION_MAX,
            "description": (
                i18n.t(
                    "Título de la tarjeta: qué tiene que hacer el usuario en su PC, con verbo y "
                    "mejor en 60 caracteres. Los pasos van en `pasos`."
                )
            ),
        },
        "pasos": {
            "type": "array",
            "maxItems": PASOS_N_MAX,
            "description": i18n.t(
                "Opcional: los pasos en orden, sin numerar, una acción en cada uno."
            ),
            "items": {
                "type": "object",
                "properties": {
                    "texto": {
                        "type": "string",
                        "maxLength": PASO_TEXTO_MAX,
                        "description": i18n.t(
                            "Qué hacer, en una frase. Opcional si `comando` basta."
                        ),
                    },
                    "comando": {
                        "type": "string",
                        "maxLength": COMANDO_MAX,
                        "description": i18n.t("El comando de terminal, tal cual y en una línea."),
                    },
                    "valor": {
                        "type": "string",
                        "maxLength": COMANDO_MAX,
                        "description": i18n.t("Lo que se pega en un campo (no es un comando)."),
                    },
                },
            },
        },
        "por_que": {
            "type": "string",
            "maxLength": CONTEXTO_MAX,
            "description": i18n.t("Por qué no lo puede hacer la sesión."),
        },
        "desbloquea": {
            "type": "string",
            "maxLength": CONTEXTO_MAX,
            "description": i18n.t(
                "Qué queda parado hasta que lo haga: el PR, la tarea o el despliegue."
            ),
        },
        "si_no": {
            "type": "string",
            "maxLength": CONTEXTO_MAX,
            "description": i18n.t("Qué pasa si no lo hace: un hecho, no una amenaza."),
        },
    },
    "required": ["accion", "por_que", "desbloquea", "si_no"],
}


class BloqueoInvalido(ValueError):
    """La entrada de `bloqueo_pc` no vale; el mensaje dice qué corregir."""


def _texto(valor: Any, donde: str, maximo: int) -> str:
    if not isinstance(valor, str):
        raise BloqueoInvalido(i18n.t("{0} debe ser un texto").format(donde))
    limpio = valor.strip()
    if not limpio:
        raise BloqueoInvalido(i18n.t("{0} no puede estar vacío").format(donde))
    if len(limpio) > maximo:
        raise BloqueoInvalido(
            i18n.t("{0} supera {1} caracteres ({2})").format(donde, maximo, len(limpio))
        )
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in limpio):
        raise BloqueoInvalido(
            i18n.t("{0} no puede llevar saltos de línea ni caracteres de control").format(donde)
        )
    return limpio


def _pasos(valor: Any) -> str | list[dict[str, str]]:
    if isinstance(valor, str):
        return _texto(valor, "pasos", PASOS_MAX)
    if not isinstance(valor, list):
        raise BloqueoInvalido(i18n.t("pasos debe ser una lista de {texto, comando, valor}"))
    if len(valor) > PASOS_N_MAX:
        raise BloqueoInvalido(i18n.t("pasos supera {0} ({1})").format(PASOS_N_MAX, len(valor)))
    out = []
    for i, p in enumerate(valor, 1):
        if not isinstance(p, dict):
            raise BloqueoInvalido(
                i18n.t("el paso {0} debe ser un objeto con `texto`, `comando` o `valor`").format(i)
            )
        paso = {
            k: _texto(p[k], i18n.t("{0} del paso {1}").format(k, i), maximo)
            for k, maximo in (
                ("texto", PASO_TEXTO_MAX),
                ("comando", COMANDO_MAX),
                ("valor", COMANDO_MAX),
            )
            if p.get(k) not in (None, "")
        }
        if "comando" in paso and "valor" in paso:
            raise BloqueoInvalido(
                i18n.t("el paso {0} lleva `comando` y `valor`: pártelo en dos").format(i)
            )
        if not paso:
            raise BloqueoInvalido(
                i18n.t("el paso {0} no lleva `texto`, `comando` ni `valor`").format(i)
            )
        out.append(paso)
    return out


def _en_prosa(pasos: str | list[dict[str, str]]) -> str:
    """Los pasos en una línea, para lo que solo enseña texto (el push, la conversación)."""
    if isinstance(pasos, str):
        return pasos
    unos = [": ".join(p[k] for k in ("texto", "comando", "valor") if k in p) for p in pasos]
    return unos[0] if len(unos) == 1 else " ".join(f"{i}) {t}" for i, t in enumerate(unos, 1))


def validar(entrada: Any) -> dict[str, Any]:
    """El bloqueo normalizado (`accion`, `por_que`, `desbloquea`, `si_no` y, si viene, `pasos`) o
    `BloqueoInvalido`."""
    if not isinstance(entrada, dict):
        raise BloqueoInvalido(i18n.t("los argumentos deben ser un objeto"))
    si_no = _texto(entrada.get("si_no"), "si_no", CONTEXTO_MAX)
    if URGENCIA.search(si_no):
        raise BloqueoInvalido(
            i18n.t("si_no debe ser un hecho, sin urgencia ni plazos que no existan")
        )
    out: dict[str, Any] = {
        "accion": _texto(entrada.get("accion"), "accion", ACCION_MAX),
        "por_que": _texto(entrada.get("por_que"), "por_que", CONTEXTO_MAX),
        "desbloquea": _texto(entrada.get("desbloquea"), "desbloquea", CONTEXTO_MAX),
        "si_no": si_no,
    }
    if entrada.get("pasos") not in (None, "", []):
        out["pasos"] = _pasos(entrada["pasos"])
    return out


def pregunta(validado: dict[str, Any]) -> dict[str, Any]:
    """La tarjeta de un bloqueo ya validado, con la forma de las preguntas de `preguntar` y la
    marca `bloqueoPc`. Ninguna opción va recomendada: hacerlo o no es cosa del usuario."""
    pasos = validado.get("pasos")
    return {
        "question": validado["accion"]
        + (i18n.t(" · Cómo: {0}").format(_en_prosa(pasos)) if pasos else ""),
        "header": i18n.t(HEADER),
        "multiSelect": False,
        "por_que": {"tipo": TIPO, "texto": validado["por_que"]},
        "desbloquea": validado["desbloquea"],
        "si_no": validado["si_no"],
        "options": [
            {
                "label": i18n.t(HECHO),
                "description": i18n.t("Ya está hecho: la sesión lo comprueba y sigue."),
            },
            {
                "label": i18n.t(AHORA_NO),
                "description": i18n.t("Queda parado; la sesión sigue con lo demás."),
            },
        ],
        "bloqueoPc": True,
        **({"pasos": pasos} if isinstance(pasos, list) else {}),
    }


def pregunta_web(entrada: Any) -> list[dict[str, Any]]:
    """Lo que `hilo.py` guarda en el paso (`pregunta`: una lista, como las de `preguntar`)."""
    return [pregunta(validar(entrada))]


def es_bloqueo(preguntas: Sequence[Any] | Any) -> bool:
    """¿La tarjeta guardada es un «Acción en tu PC»? Lo dice la marca que puso el código."""
    return isinstance(preguntas, list) and any(
        isinstance(q, dict) and q.get("bloqueoPc") is True for q in preguntas
    )


# --- el paso que Claude dejó escrito en el texto, sin usar la herramienta -------------------------

_VALLA = re.compile(r"[ \t]{0,8}(`{3,}|~{3,})[ \t]{0,4}([\w+-]{0,20})")
_DE_TERMINAL = frozenset(
    {"", "bash", "sh", "shell", "zsh", "console", "terminal", "powershell", "ps1", "cmd"}
)
_TAPADO = "\0"  # ocupa el sitio del código y de las citas: no son lo que Claude pide
_CERCA = 200  # el bloque va justo detrás de la frase que lo pide
# Todas las repeticiones van acotadas: el mensaje entero (20.000 caracteres) se lee en milisegundos.
# «Falta un paso tuyo: subir los instaladores.», «Te toca a ti: …», «One step left for you: …». Al
# empezar una línea: en mitad de una frase o en una tabla se está contando, no pidiendo.
_PASO_TUYO = re.compile(
    r"^[ \t]{0,4}(?:#{1,6} |[-*] )?[*_]{0,3}"
    r"(?:(?:ya )?(?:solo |sólo )?(?:falta|queda)n? (?:solo |sólo )?"
    r"(?:un|una|el|este|\d{1,2})? ?(?:pasos?|cosas?|acción) tuy[oa]s?|(?:ahora )?te toca(?: a ti)?|"
    r"(?:only )?(?:one|a|1) (?:step|thing) (?:is )?(?:left )?(?:for|from) you|your turn)"
    r"[*_]{0,3}:[*_ \t]{0,8}(?:\n{1,2}[ \t]{0,4}(?:[-*] |\d{1,2}[.)] )?)?(?P<que>[^\n\0]{0,400})",
    re.IGNORECASE | re.MULTILINE,
)
_NADA = re.compile(r"(?:nada|ningun[oa]?|nothing|none|no\b)", re.IGNORECASE)
_VERBO = (
    r"(?:pega|pégal[oa]s?|copia|cópial[oa]s?|ejecuta|ejecútal[oa]s?|escribe|teclea|"
    r"paste|run|enter|type)"
)
_SITIO = (
    r"(?:terminal|consola|powershell|"
    r"(?:tu|your|el|the) (?:pc|ordenador|equipo|mac|computer|machine))"
)
# La orden de llevar algo a la terminal, al empezar una frase: «se ejecuta en la terminal» no pide
# nada.
_A_LA_TERMINAL = re.compile(
    r"(?:^|[.:;,!)][*_]{0,3}[ \t]{1,4}|"
    r"\b(?:y|and|then|luego|después|ahora|solo|sólo|please) )[*_ \t]{0,8}"
    rf"(?:{_VERBO}\b[^.\n\0]{{0,80}}?\b{_SITIO}\b|"
    rf"(?:abre|open)\b[^.\n\0]{{0,40}}?\b{_SITIO} (?:y|and) {_VERBO}\b|"
    r"(?:tienes que|necesito que|te (?:falta|queda)|(?:you|i) need (?:you )?to|you have to) "
    rf"(?:ejecut|peg|copi|run|paste)\w{{0,8}}\b[^.\n\0]{{0,80}}?\b{_SITIO}\b)",
    re.IGNORECASE | re.MULTILINE,
)
# «Ejecuta `gh auth login` en tu terminal», sin bloque aparte
_EN_LINEA = re.compile(
    rf"(?:^|[.:;,!)][*_]{{0,3}}[ \t]{{1,4}})[*_ \t]{{0,8}}{_VERBO}[ \t]`([^`\n\0]{{2,400}})`[ \t]"
    rf"(?:en|in)[^.\n\0]{{0,20}}?\b{_SITIO}\b",
    re.IGNORECASE | re.MULTILINE,
)


# «Si algo va mal, ejecuta…» no es un paso pendiente; «Si no quieres esperar, ejecuta…» sí: se puede
# hacer ya y solo lo puede hacer el usuario
_YA = (
    r"(?:no (?:quieres|puedes) esperar|prefieres (?:no esperar|hacerlo (?:ya|ahora))|tienes prisa|"
    r"quieres adelantarlo|l[oa]s? quieres (?:ya|ahora)|you (?:don['\u2019]t|do not) want to wait|"
    r"you (?:can['\u2019]t|cannot) wait|you(?:['\u2019]d| would) rather not wait|you want it now|"
    r"you['\u2019]re in a hurry)"
)
# «**Para volver atrás:** ejecuta…» tampoco. Solo si abre la frase: «He añadido un botón para volver
# atrás. Ejecuta…» sí pide algo
_VOLVER = (
    r"(?:"
    # «Para revertir la migración pendiente» es el trabajo que falta, no un por si acaso; con
    # «…si algo va mal» detrás, sí lo es
    r"(?:para|cómo) (?:volver atrás|"
    r"(?!revertir (?:la|las) migraci\w{2,4} pendientes?\b"
    r"(?![^.\n\0]{0,40}?\b(?:en caso de|in case of|"
    r"(?:si|if)\b[^.\n\0]{0,40}?\b(?:fall|mal\b|fail|wrong|break))))"
    r"(?:deshacer|revertir)\w{0,4})|"
    r"en caso de|in case of|"
    r"(?:cuando|por si) [^.\n\0]{0,30}\bfall\w{1,3}|(?:how )?to (?:undo|revert|roll (?:it )?back)|"
    r"(?:rollback|undo|deshacer|(?:vuelta|marcha) atrás)(?=[*_ \t]{0,4}(?:[.:,\n]|\Z)))"
)
_POR_SI_ACASO = rf"(?:^|[\n.!?:;])[-*_# \t]{{0,8}}{_VOLVER}"
_SI = rf"\b(?:si|if)\b(?![*_ ]{{1,4}}{_YA}\b)"
# En la misma línea vale cualquier frase a medias. Antes de una línea en blanco, solo un título
# («### Si algo va mal», «**Para volver atrás.**») o algo que acaba en «:»; «Para deshacerlo, pulsa
# ↶» ya está completo, y lo que sigue es otra cosa
_CONDICION = re.compile(
    rf"(?:{_SI}[^.\n\0]{{0,100}}\n?|{_POR_SI_ACASO}[^.\n\0]{{0,100}}|"
    rf"(?:{_POR_SI_ACASO}|(?:^|\n)[-*_# \t]{{0,8}}{_SI})"
    r"(?:[^.,\n\0]{0,100}|[^.\n\0]{0,100}:)(?:\.[*_]{2,3}|[*_]{0,3})[ \t]{0,4}"
    r"(?:\n[ \t]{0,4}){0,3}(?:\d{1,2})?)\Z",
    re.IGNORECASE,
)


# Un título así unas líneas antes («**Si algo va mal:**», «1. Cierra la app.», «2. Ejecuta…»)
_TITULO_POR_SI = re.compile(
    rf"(?:^|\n)(?:[ \t]{{0,4}}#{{1,6}}[ \t][^\n\0]{{0,8}}?(?:{_SI}|\b{_VOLVER})|"
    rf"[^\w\n\0]{{0,8}}(?:{_SI}|{_VOLVER})[^\n\0]{{0,100}}:[*_ \t]{{0,4}}\n)",
    re.IGNORECASE,
)


def _antes(m: re.Match[str]) -> tuple[int, int]:
    """Lo escrito justo antes de una frase, para `search(texto, desde, hasta)`."""
    return max(0, m.start() - 120), m.start()


def _partes(texto: str) -> tuple[str, list[tuple[int, str, str]]]:
    """El texto con el código y las citas tapados (mismas posiciones) y sus bloques de código:
    `(posición, lenguaje, contenido)`. Uno sin cerrar llega hasta el final."""
    prosa: list[str] = []
    bloques: list[tuple[int, str, str]] = []
    valla, lenguaje, dentro, desde, pos = "", "", [""], 0, 0
    for linea in texto.splitlines(keepends=True):
        m = _VALLA.match(linea)
        if m and m[1][0] == "`" and "`" in linea[m.end(1) :]:
            m = None  # ```código``` en una sola línea: no abre un bloque
        largo = len(linea.rstrip("\r\n"))
        tapada = _TAPADO * largo + "\n" * (len(linea) - largo)
        if valla:
            if m and m[1].startswith(valla) and not linea.strip().strip(valla[0]):
                bloques.append((desde, lenguaje, "".join(dentro)))
                valla = ""
            else:
                dentro.append(linea)
        elif m:
            valla, lenguaje, dentro, desde = m[1], m[2].lower(), [], pos
        elif not linea.lstrip().startswith(">"):
            tapada = linea
        prosa.append(tapada)
        pos += len(linea)
    if valla:
        bloques.append((desde, lenguaje, "".join(dentro)))
    return "".join(prosa), bloques


def _comando(bloque: str) -> str | None:
    """El comando de un bloque, si es uno solo y se puede pegar tal cual. Con varias líneas no se
    sabe si van sueltas (lo de detrás de un `ssh` es para el servidor): se leen en el chat."""
    lineas = [x.strip() for x in bloque.splitlines() if x.strip()]
    lineas = [x for x in lineas if not x.startswith("#") or x.endswith("\\")]
    if len(lineas) != 1:
        return None
    x = lineas[0].removeprefix("$ ")
    if (
        len(x) > COMANDO_MAX
        or "<<" in x
        or x.startswith(("#", "> "))
        or x.endswith(("\\", "`", "^", "|", "&&"))
        or re.match(r"(?:PS|[A-Z]:\\)[^>]{0,200}>|[\w.-]{1,60}@[^\s]{1,200}[$#%] ", x)
        or any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in x)
    ):
        return None
    try:
        shlex.split(x)
    except ValueError:
        return None
    return x


def _limpia(frase: str, maximo: int) -> str:
    """En una línea, sin el formato de Markdown y sin tocar lo que lleve dentro («*.log»)."""
    frase = " ".join(frase.replace("**", "").replace("`", "").split())
    frase = "".join(c for c in frase if unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp"))
    frase = frase.strip().rstrip(" .:")
    frase = frase[:1].upper() + frase[1:]
    return frase if len(frase) <= maximo else frase[: maximo - 1] + "…"


_FRASE = re.compile(r"(?<=[.!?])\*{0,2}\s{1,4}(?=[*_]{0,3}[A-ZÁÉÍÓÚÑ¿¡])")
_LISTO = re.compile(
    r"[*_ \t]{0,4}(?:listo|hecho|vale|perfecto|ok|done|ready)[*_]{0,3}[.,:!]\W{0,6}", re.IGNORECASE
)


def _titulo(que: str) -> str:
    """La primera frase de lo que pide."""
    return _limpia(_FRASE.split(que, maxsplit=1)[0], ACCION_MAX)


# Una frase que dice lo que el comando rompe o cambia, esté donde esté
_CONSECUENCIA = re.compile(
    r"^\W{0,6}(?:ojo|cuidado|atención|aviso|warning|careful|heads up)\b|"
    r"\b(?:(?:borra|elimina|reinicia|corta|apaga)(?:r|n|s|rá|rás|rán)?|(?:sobre?s?cribe|detiene|cierra|"
    r"pierde)[ns]?|(?:perder|cerrar|sobrescribir|detendr)(?:á|ás|án)?|"
    r"(?:delete|remove|restart|reboot|overwrite|erase|wipe|lose|kill|stop|shut)s?)\b",
    re.IGNORECASE,
)
_SOLO_SI_FALLA = re.compile(
    rf"{_POR_SI_ACASO}|\b(?:si|if)\b[^.\n\0]{{0,40}}?\b(?:fall|mal\b|fail|wrong|break)",
    re.IGNORECASE,
)
_PARRAFO = re.compile(r"\n[ \t]{0,8}\n")
_AVISO_MAX = 600  # lo que se mira de cada párrafo vecino


def _avisos(prosa: str, m: re.Match[str], bloque: int | None) -> list[str]:
    """Lo que se avisa del comando fuera de la línea que lo pide: en el párrafo de antes y en el de
    detrás de su bloque."""
    linea = prosa.rfind("\n", 0, m.start() + len(m[0]) - len(m[0].lstrip()) + 1) + 1
    antes = _PARRAFO.split(prosa[max(0, linea - _AVISO_MAX) : linea].rstrip())[-1]
    antes = antes.rpartition(_TAPADO)[2]
    if bloque is None:
        fin = prosa.find("\n", m.end())
        fin = len(prosa) if fin < 0 else fin
    else:
        tapado = re.compile(r"[\0\r\n]*").match(prosa, bloque)
        fin = tapado.end() if tapado else bloque
    detras = _PARRAFO.split(prosa[fin : fin + _AVISO_MAX].lstrip())[0].partition(_TAPADO)[0]
    out = []
    for parrafo in (antes, detras):
        for f in _FRASE.split(" ".join(parrafo.split())):
            if _SOLO_SI_FALLA.search(f):
                break  # desde aquí se habla de si algo falla, no de lo que hace
            if _CONSECUENCIA.search(f):
                out.append(_limpia(f, _AVISO_MAX))
    return out


def _trozos(texto: str) -> list[str]:
    """Partido por palabras en pasos que caben: un aviso cortado puede perder justo lo que dice."""
    out: list[str] = []
    for palabra in texto.split():
        if out and len(out[-1]) + 1 + len(palabra) <= PASO_TEXTO_MAX:
            out[-1] += " " + palabra
        else:
            out += [palabra[i : i + PASO_TEXTO_MAX] for i in range(0, len(palabra), PASO_TEXTO_MAX)]
    return out[: PASOS_N_MAX - 1]


def _que_hace(prosa: str, m: re.Match[str], desde: int, fin: int) -> str:
    """Lo que Claude dijo del comando al pedirlo («Si no quieres esperar, … Reinicia la app»), entre
    `desde` y `fin`: quien lo pega desde el Feed debe saberlo. Vacío si solo dice que se pegue."""
    verbo = m.start() + len(m[0]) - len(m[0].lstrip(".:;,!)*_ \t"))
    linea = prosa.rfind("\n", 0, verbo) + 1
    antes = prosa[max(linea, desde, verbo - 4 * PASO_TEXTO_MAX) : verbo]
    antes = re.sub(r"^[ \t]{0,8}(?:[-*]|\d{1,2}[.)]|#{1,6})[ \t]", "", antes)
    antes = _LISTO.sub("", antes, count=1) if _LISTO.match(antes) else antes
    pide = prosa[verbo : m.end()]
    if m.re is _EN_LINEA:  # el comando ya va en su bloque
        pide = pide.replace(m[1], "…", 1)
    despues = prosa[m.end() : min(fin, m.end() + _AVISO_MAX)].partition(_TAPADO)[0]
    if not re.search(r"\w{3}", antes + " " + despues):
        return ""
    # Si no cabe todo, sobra lo más lejano: lo que hace suele ir pegado a la petición
    frases = _FRASE.split(antes)
    while (
        len(frases) > 1
        and len(" ".join(frases) + pide + despues) > PASO_TEXTO_MAX
        and not _CONSECUENCIA.search(frases[0])
    ):
        frases.pop(0)
    return _limpia(" ".join(frases) + pide + despues, _AVISO_MAX)


def _es_su_comando(
    prosa: str,
    tuyo: re.Match[str] | None,
    pedido: re.Match[str] | None,
    tras_titulo: int,
    bloque: int,
) -> bool:
    """¿El bloque es el comando de ese paso? Con un «Falta un paso tuyo: …», solo si entre él y la
    línea que lo pide no hay nada escrito: podría ser el de volver atrás o la salida de unos tests,
    y la tarjeta lo daría como el paso. En la duda, se lee en la conversación."""
    linea = prosa.rfind("\n", 0, pedido.start() + 1) + 1 if pedido is not None else bloque
    if tuyo is not None:
        return linea >= tuyo.start() and not prosa[tras_titulo:linea].strip(" \t\r\n*_:.")
    return not _TITULO_POR_SI.search(prosa[max(0, linea - 400) : linea].rpartition(_TAPADO)[2])


def desde_texto(texto: str) -> dict[str, Any] | None:
    """La entrada de `bloqueo_pc` de un mensaje que le pide al usuario un paso en su equipo solo con
    palabras, o None. Es una red: la regla es usar la herramienta, que da un título mejor. Cuenta un
    «Falta un paso tuyo: …» o un «Pega esto en tu terminal» con su comando detrás."""
    prosa, bloques = _partes(texto)
    tuyo = _PASO_TUYO.search(prosa)
    if tuyo is not None and (_NADA.match(tuyo["que"]) or "?" in tuyo["que"]):
        tuyo = None  # no queda nada, o es una pregunta: esa tiene su propia tarjeta
    de_terminal = que_hace = ""
    pedido = None
    donde: tuple[re.Match[str], int | None] | None = None  # la petición y su bloque
    tras_titulo = 0
    if tuyo is not None:
        tras_titulo = tuyo.start("que") + len(_FRASE.split(tuyo["que"], maxsplit=1)[0])
    for m in _A_LA_TERMINAL.finditer(prosa):
        cerca = [b for b in bloques if m.end() <= b[0] <= m.end() + _CERCA]
        if cerca and cerca[0][1] in _DE_TERMINAL and not _CONDICION.search(prosa, *_antes(m)):
            pedido = m
            que_hace = _que_hace(prosa, m, tras_titulo, cerca[0][0])
            break
    if tuyo is None and pedido is None:
        pedidos = [m for m in _EN_LINEA.finditer(prosa) if not _CONDICION.search(prosa, *_antes(m))]
        if not pedidos:
            return None
        # Bajo un «Si algo va mal:» de unas líneas antes, el comando se lee en la conversación
        en_linea = next((m for m in pedidos if _es_su_comando(prosa, None, m, 0, 0)), None)
        if en_linea is not None:
            de_terminal = en_linea[1]
            fin = prosa.find("\n", en_linea.end())
            que_hace = _que_hace(prosa, en_linea, 0, fin if fin >= 0 else len(prosa))
            donde = (en_linea, None)
    else:
        desde = min(m.start() for m in (tuyo, pedido) if m is not None)
        detras = [b for b in bloques if b[0] >= desde]
        if (
            len(detras) == 1
            and detras[0][1] in _DE_TERMINAL
            and _es_su_comando(prosa, tuyo, pedido, tras_titulo, detras[0][0])
        ):
            de_terminal = detras[0][2]
            peticion = pedido or tuyo
            assert peticion is not None
            donde = (peticion, detras[0][0])
    generico = i18n.t("Pega un comando en tu terminal")
    # Con varios bloques no se sabe cuáles son pasos y cuáles un ejemplo: se leen en el chat
    comando = _comando(de_terminal) if de_terminal else None
    pasos: list[dict[str, str]] = [
        {"texto": i18n.t("Abre la conversación: los pasos están en el último mensaje.")}
    ]
    if comando and donde:
        avisos = [a for a in _avisos(prosa, *donde) if a not in que_hace]
        trozos = _trozos(". ".join(x for x in (*avisos, que_hace) if x))
        pasos = [{"texto": t} for t in trozos[:-1]]
        pasos.append({"comando": comando, **({"texto": trozos[-1]} if trozos else {})})
    return validar(
        {
            "accion": (_titulo(tuyo["que"]) if tuyo is not None else "") or generico,
            "pasos": pasos,
            "por_que": i18n.t("Claude lo dejó escrito en la conversación como un paso tuyo."),
            "desbloquea": i18n.t("Lo que esta conversación deja a la espera de ese paso."),
            "si_no": i18n.t("Se queda como está; puedes hacerlo otro día."),
        }
    )
