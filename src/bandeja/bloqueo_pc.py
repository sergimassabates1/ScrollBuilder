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

_VALLA = re.compile(r"^```([\w+-]*)[^\n]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
_DE_TERMINAL = frozenset(
    {"", "bash", "sh", "shell", "zsh", "console", "terminal", "powershell", "ps1", "cmd"}
)
# «Falta un paso tuyo: subir los instaladores.», «Te toca a ti: …», «One step left for you: …». Al
# empezar una línea: en mitad de una frase o en una tabla se está contando, no pidiendo.
_PASO_TUYO = re.compile(
    r"^[ \t]*(?:#+ )?[*_]*(?:(?:ya )?(?:solo |sólo )?(?:falta|queda)n? (?:solo |sólo )?"
    r"(?:un|una|el|este|\d+)? ?(?:pasos?|cosas?|acción) tuy[oa]s?|(?:ahora )?te toca(?: a ti)?|"
    r"(?:only )?(?:one|a|1) (?:step|thing) (?:is )?(?:left )?(?:for|from) you|your turn)"
    r"[*_]*:[*_ \t]*(?P<que>[^\n]+)",
    re.IGNORECASE | re.MULTILINE,
)
# La orden de llevar algo a la terminal, al empezar una frase: «se ejecuta en la terminal» no pide
# nada.
_A_LA_TERMINAL = re.compile(
    r"(?:^|[.:;,!)]\s+|\b(?:y|and|then|luego|después|ahora|solo|sólo|please)\s+)[*_ \t]*"
    r"(?:pega|pégal[oa]s?|copia|cópial[oa]s?|ejecuta|ejecútal[oa]s?|escribe|teclea|lanza|"
    r"paste|run|enter|type)\b[^.\n]{0,80}?\b(?:terminal|consola|"
    r"(?:tu|your|el|the) (?:pc|ordenador|equipo|mac|computer|machine))\b",
    re.IGNORECASE | re.MULTILINE,
)


def _comandos(bloque: str) -> list[str]:
    """Los comandos de un bloque, uno por línea, o ninguno si partirlo cambiaría lo que hace (un
    `if`, un heredoc, unas comillas que siguen en otra línea) o no cabe en la tarjeta."""
    lineas = [x.strip() for x in re.sub(r"\\\n\s*", " ", bloque).splitlines()]
    lineas = [x.removeprefix("$ ") for x in lineas if x and not x.startswith("#")]
    if len(lineas) > PASOS_N_MAX:
        return []
    for x in lineas:
        if (
            len(x) > COMANDO_MAX
            or "<<" in x
            or re.match(
                r"(?:if|for|while|until|case|function|do|then|else|fi|done|esac|[{}()])\b", x
            )
            or re.search(r"(?:\{|\(|\||&&|\bdo|\bthen)$", x)
        ):
            return []
        try:
            shlex.split(x)
        except ValueError:
            return []
    return lineas


def desde_texto(texto: str) -> dict[str, Any] | None:
    """La entrada de `bloqueo_pc` de un mensaje que le pide al usuario un paso en su equipo solo con
    palabras, o None. Es una red: la regla es usar la herramienta, que da un título mejor. Cuenta un
    «Falta un paso tuyo: …» o un «Pega esto en tu terminal» con su bloque de código detrás."""
    # Sin código ni citas, pero con las mismas posiciones
    prosa = _VALLA.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), texto)
    prosa = re.sub(r"^[ \t]*>[^\n]*", lambda m: " " * len(m[0]), prosa, flags=re.MULTILINE)
    tuyo, terminal = _PASO_TUYO.search(prosa), _A_LA_TERMINAL.search(prosa)
    if tuyo is None and terminal is None:
        return None
    desde = min(m.start() for m in (tuyo, terminal) if m is not None)
    bloques = [m[2] for m in _VALLA.finditer(texto, desde) if m[1].lower() in _DE_TERMINAL]
    if tuyo is None and not bloques:
        return None
    accion = i18n.t("Pega un comando en tu terminal")
    if tuyo is not None:
        frase = re.split(r"(?<=[.!?])[*_]*\s", tuyo["que"])[0]
        frase = " ".join(re.sub(r"[*_`]", "", frase).split()).rstrip(" .:")
        if frase:
            accion = frase[0].upper() + frase[1:]
            if len(accion) > ACCION_MAX:
                accion = accion[: ACCION_MAX - 1] + "…"
    comandos = _comandos(bloques[0]) if len(bloques) == 1 else []
    entrada = {
        "accion": accion,
        # Con varios bloques no se sabe cuáles son pasos y cuáles un ejemplo: se leen en el chat
        "pasos": [{"comando": c} for c in comandos]
        or [{"texto": i18n.t("Abre la conversación: los pasos están en el último mensaje.")}],
        "por_que": i18n.t("Claude lo dejó escrito en la conversación como un paso tuyo."),
        "desbloquea": i18n.t("Lo que esta conversación deja a la espera de ese paso."),
        "si_no": i18n.t("Se queda como está; puedes hacerlo otro día."),
    }
    try:
        return validar(entrada)
    except BloqueoInvalido:
        return None
