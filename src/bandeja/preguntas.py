"""Preguntas con botones del chat de la bandeja.

En `claude -p` nadie contesta `AskUserQuestion`, así que el núcleo ofrece su propia herramienta,
`mcp__bandeja__preguntar` (servidor `mcp_bandeja.py`), con el mismo esquema: de 1 a 4 preguntas,
cada una con su etiqueta corta, de 2 a 4 opciones y, si se quiere, selección múltiple. Aquí vive el
esquema y su validación, que comparten el servidor MCP (que rechaza lo inválido) y `hilo.py` (que
solo pinta como tarjeta lo que es válido).

Cada pregunta lleva, en lenguaje llano, el contexto de quien decide: por qué es del usuario
y no del equipo (`por_que`), qué desbloquea (`desbloquea`) y qué pasa si no contesta (`si_no`), y si
ayuda un adjunto (`visual`: imagen o HTML). El servidor MCP los exige (`validar(...,
exigir_contexto=True)`); `hilo.py` pinta también las preguntas antiguas sin contexto.
"""

from __future__ import annotations

import contextlib
import copy
import re
import unicodedata
from typing import Any

from bandeja import i18n

SERVIDOR = "bandeja"  # nombre del servidor en `--mcp-config`: fija el de la herramienta
HERRAMIENTA = "preguntar"
NOMBRE_COMPLETO = f"mcp__{SERVIDOR}__{HERRAMIENTA}"  # como la ve Claude Code y el stream-json

PREGUNTAS_MIN, PREGUNTAS_MAX = 1, 4
OPCIONES_MIN, OPCIONES_MAX = 2, 4
HEADER_MAX = 12
PREGUNTA_MAX = 600
LABEL_MAX = 120
NOVEDAD_MAX = 300  # `novedad`: una frase
# Un proceso va dentro de la tarjeta (`pasos`), no en un HTML aparte: se lee y se copia ahí mismo.
PASOS_N_MAX = 8
PASO_TEXTO_MAX = 600
COMANDO_MAX = 600
VALOR_MAX = 4000  # un correo o un formulario entero, con sus saltos de línea
DESCRIPCION_MAX = 500
IMAGEN_RUTA_MAX = 4096
# Límites de la tarjeta con contexto (caben en la hoja del móvil).
TITULO_MAX = 140  # `question` cuando se exige contexto: una frase de decisión, no una historia
CONTEXTO_MAX = 120  # `por_que.texto`, `desbloquea`, `si_no` y la descripción de la recomendada
TIPOS_POR_QUE = ("legal", "irreversible", "estrategia", "gusto")
# Lo que se hizo (`hicimos`, una frase) y dónde probarlo (`prueba`, una URL en vivo).
HICIMOS_MAX = 160
PRUEBA_MAX = 2048
PRUEBA_URL = re.compile(r"^https?://\S+$")
# Un hecho, no una amenaza: sin urgencia que no exista.
URGENCIA = re.compile(
    r"urgen|cuanto antes|lo antes posible|inmediat|ya mismo|última oportunidad|"
    r"\basap\b|as soon as possible|immediately|right away|right now|last chance",
    re.I,
)
# El adjunto: lo que `mostrar` sabe enseñar y cabe en una tarjeta (imagen o HTML autocontenido).
VISUAL_EXT = ("png", "jpg", "jpeg", "webp", "svg", "html", "htm")
# Una imagen por opción en las preguntas de gusto: las que anuncia la descripción (y que
# genera `imaginar`). El servidor MCP lo comprueba también en el destino real de la ruta.
IMAGEN_EXT = ("png", "jpg", "jpeg", "webp")
# Lo que añade el servidor MCP a su respuesta: `[pregunta.opción] (visual <id>)`, desde 1.
REC = re.compile(r"\s*\((?:recomendada|recommended)\)\s*$", re.I)
# La única opción de una pregunta informativa (un aviso para leer): se acepta o se comenta.
OPCION_INFORMATIVA = {"label": "Entendido", "description": ""}
IMAGEN_EN_RESPUESTA = re.compile(r"\[(\d)\.(\d)\] \(visual ([0-9a-f]{32})\)")
# Y el del adjunto de la pregunta: `[pregunta.adjunto] (visual <id>)`.
# Una línea por imagen con su origen: «origen <id>: generada openai/gpt-image-2.5-flare».
# Aparte de «(visual <id>)» a propósito: las regex de los ids no la cuentan dos veces.
ORIGEN_EN_RESPUESTA = re.compile(
    r"^origen ([0-9a-f]{32}): (generada|captura|dibujo)(?: (\S{1,80}))?$", re.MULTILINE
)
ADJUNTO_EN_RESPUESTA = re.compile(r"\[(\d)\.adjunto\] \(visual ([0-9a-f]{32})\)")

RESPUESTA_AL_MODELO = i18n.t(
    "Pregunta enviada al usuario en la bandeja; su respuesta llegará como el "
    "siguiente mensaje. Si lo que te queda depende de ella, termina tu turno "
    "ahora, sin más herramientas; si no, sigue con lo demás y cuéntalo. Si eres "
    "un subagente, el usuario no la ve: pon la pregunta en tu informe a quien te "
    "lanzó."
)

DESCRIPCION = i18n.t(
    "Pregunta al usuario con opciones (botones en la bandeja), como "
    "AskUserQuestion en Claude Code. Solo para lo que es suyo: legal, "
    "irreversible, estrategia o un gusto que le toca decidir. Una sola vez; "
    "antes, haz todo lo reversible que no dependa de la respuesta. No la uses "
    "para pedir aprobación de planes o diseños. De 1 a 4 preguntas, cada una con "
    "una etiqueta corta (`header`, máximo {0} caracteres, sin saltos de línea) y "
    "de 2 a 4 opciones con `label` breve y `description`. Pon la recomendada la "
    "primera y termina su label con « (Recomendada)». «Otra…» con texto libre se "
    "añade sola: no la incluyas. Solo la usa el hilo principal: un subagente no "
    "tiene botones y debe poner la pregunta en su informe. Después de llamarla, "
    "termina el turno solo si lo que queda depende de la respuesta. Los límites "
    "de longitud no se rechazan por poco: si te pasas hasta la mitad del límite, "
    "la herramienta acorta el texto y te lo dice; si te pasas más, la rechaza. "
    "En preguntas de gusto o de diseño, pon una imagen en cada opción (`image`): "
    "la ruta de un png, jpg o webp de tus carpetas de trabajo (genérala antes "
    "con `imaginar`); el usuario elige mirando, no leyendo. Cada pregunta con "
    "opciones lleva su contexto de decisión (obligatorio salvo en las "
    "`informativo`), en lenguaje llano y sin jerga ni códigos sin explicar: "
    "`question` es la decisión en una frase (máximo {1} caracteres; mejor en "
    "90), con lo que cambia la decisión dentro (cuánto cuesta, si no se puede "
    "deshacer): se lee en el móvil como un post corto, y el `label` de cada "
    "opción, en una línea (unos 30 caracteres); `por_que` dice por qué es del "
    "usuario y no del equipo (`tipo`: {2}; si no encaja en ninguno, no es una "
    "pregunta para el usuario: decídelo tú; `texto`, máximo {3} caracteres); "
    "`desbloquea` es lo concreto que arranca o se acaba con su respuesta (las "
    "tareas que cuelgan las cuenta el código: no pongas cifras de tareas); "
    "`si_no` es qué pasa si no contesta, un hecho y no una amenaza («Nada se "
    "rompe: …» si no pasa nada; sin «urgente» ni plazos que no existan). "
    "`desbloquea` y `si_no`, máximo {4} caracteres. La `description` de la "
    "opción recomendada empieza por el porqué (máximo {5}). Si hay un proceso "
    "(pasos a seguir, texto para copiar y pegar), va entero en `pasos`, dentro "
    "de la tarjeta: nunca en un HTML ni en otro adjunto. Si una imagen o un "
    "boceto de diseño ayuda a decidir, pon su ruta en `visual` (png, jpg, webp o "
    "svg); nunca decorativo. Una decisión se pregunta "
    "una vez y por un solo canal: si la tarea ya espera su respuesta (en el "
    "tablero o en otra tarjeta) y no hay nada nuevo, la herramienta no la envía; "
    "con un dato nuevo, explícalo en `novedad`. `informativo: true` es para "
    "avisar de algo que solo hay que leer: se acepta («Entendido») o se comenta; "
    "no lleva `options` ni `multiSelect`, y `question` es el aviso en una frase. "
    "No sirve para pedir una decisión. Si pides valorar o continuar algo hecho, "
    "di qué se hizo en `hicimos` y dónde probarlo en `prueba` (una URL en vivo; "
    "una PR no vale)."
).format(HEADER_MAX, TITULO_MAX, ", ".join(TIPOS_POR_QUE), CONTEXTO_MAX, CONTEXTO_MAX, CONTEXTO_MAX)

ESQUEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "minItems": PREGUNTAS_MIN,
            "maxItems": PREGUNTAS_MAX,
            "description": i18n.t("Las preguntas, de 1 a 4."),
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": i18n.t("La pregunta completa.")},
                    "header": {
                        "type": "string",
                        "maxLength": HEADER_MAX,
                        "description": i18n.t("Etiqueta muy corta (máximo {0} caracteres).").format(
                            HEADER_MAX
                        ),
                    },
                    "por_que": {
                        "type": "object",
                        "description": (
                            i18n.t(
                                "Obligatorio salvo si `informativo`. Por qué es del usuario y no "
                                "del equipo."
                            )
                        ),
                        "properties": {
                            "tipo": {"type": "string", "enum": list(TIPOS_POR_QUE)},
                            "texto": {"type": "string", "maxLength": CONTEXTO_MAX},
                        },
                        "required": ["tipo", "texto"],
                    },
                    "desbloquea": {
                        "type": "string",
                        "maxLength": CONTEXTO_MAX,
                        "description": (
                            i18n.t(
                                "Obligatorio salvo si `informativo`. Lo concreto que arranca o "
                                "se acaba con "
                                "su respuesta."
                            )
                        ),
                    },
                    "si_no": {
                        "type": "string",
                        "maxLength": CONTEXTO_MAX,
                        "description": (
                            i18n.t(
                                "Obligatorio salvo si `informativo`. Qué pasa si no contesta: un "
                                "hecho, no "
                                "una amenaza."
                            )
                        ),
                    },
                    "pasos": {
                        "type": "array",
                        "maxItems": PASOS_N_MAX,
                        "description": i18n.t(
                            "Opcional: el proceso, paso a paso y en orden, dentro de la tarjeta. "
                            "Todo lo que haya que leer o pegar va aquí, no en un HTML."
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
                                    "description": i18n.t(
                                        "El comando de terminal, tal cual y en una línea."
                                    ),
                                },
                                "valor": {
                                    "type": "string",
                                    "maxLength": VALOR_MAX,
                                    "description": i18n.t(
                                        "El texto entero para copiar y pegar (un correo, un "
                                        "formulario), con sus saltos de línea."
                                    ),
                                },
                            },
                        },
                    },
                    "visual": {
                        "type": "string",
                        "description": (
                            i18n.t(
                                "Opcional: ruta de una imagen o boceto (png, jpg, webp, svg) que "
                                "ayuda a decidir. Un proceso o un texto para copiar va en `pasos`."
                            )
                        ),
                    },
                    "visual_origen": {
                        "type": "string",
                        "enum": ["captura", "dibujo"],
                        "description": (
                            i18n.t(
                                "Obligatorio si `visual` es una imagen que no generó `imaginar`: "
                                "«captura» "
                                "(de un programa o web real) o «dibujo» (boceto o render hecho "
                                "con código)."
                            )
                        ),
                    },
                    "hicimos": {
                        "type": "string",
                        "maxLength": HICIMOS_MAX,
                        "description": (
                            i18n.t(
                                "Opcional: qué se hizo que esta respuesta valida o continúa, en "
                                "una frase "
                                "(máximo {0})."
                            ).format(HICIMOS_MAX)
                        ),
                    },
                    "prueba": {
                        "type": "string",
                        "maxLength": PRUEBA_MAX,
                        "description": (
                            i18n.t(
                                "Opcional: la URL en vivo donde el usuario puede abrir y probar "
                                "lo hecho. "
                                "Una PR, un commit o una rama no son una prueba. Una captura va "
                                "en `visual`."
                            )
                        ),
                    },
                    "reversible": {
                        "type": "boolean",
                        "default": False,
                        "description": (
                            "true solo si seguir la recomendada se deshace sin coste ni efectos: "
                            "sin dinero, sin borrar, sin publicar ni enviar nada fuera. Sin "
                            "respuesta, puede seguirse sola."
                        ),
                    },
                    "objetivos": {
                        "type": "boolean",
                        "default": False,
                        "description": i18n.t(
                            "true si la pregunta (o el aviso) es sobre los objetivos de los "
                            "proyectos, como una revisión semanal: la tarjeta enseña sola la "
                            "foto de cómo están ahora y qué cambió, sin lo que propongas. "
                            "No la repitas."
                        ),
                    },
                    "multiSelect": {
                        "type": "boolean",
                        "default": False,
                        "description": i18n.t("true si se pueden elegir varias opciones."),
                    },
                    "informativo": {
                        "type": "boolean",
                        "default": False,
                        "description": (
                            i18n.t(
                                "true si es un aviso para leer: se acepta o se comenta. Sin "
                                "`options`."
                            )
                        ),
                    },
                    "options": {
                        "type": "array",
                        "minItems": OPCIONES_MIN,
                        "maxItems": OPCIONES_MAX,
                        "description": i18n.t("De 2 a 4; se omiten solo si `informativo` es true."),
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {
                                    "type": "string",
                                    "description": i18n.t("Texto del botón."),
                                },
                                "description": {
                                    "type": "string",
                                    "description": i18n.t("Qué implica elegirla."),
                                },
                                "image": {
                                    "type": "string",
                                    "description": (
                                        i18n.t(
                                            "Opcional: ruta de una imagen (png, jpg, webp) que "
                                            "enseña la opción; sale "
                                            "como miniatura encima del botón."
                                        )
                                    ),
                                },
                                "image_origen": {
                                    "type": "string",
                                    "enum": ["captura", "dibujo"],
                                    "description": (
                                        i18n.t(
                                            "Obligatorio si la imagen no la generó `imaginar`: "
                                            "«captura» (de un programa "
                                            "o web real) o «dibujo» (boceto o render hecho con "
                                            "código). Las generadas "
                                            "salen solas como «generada»."
                                        )
                                    ),
                                },
                            },
                            "required": ["label", "description"],
                        },
                    },
                },
                # `por_que`, `desbloquea` y `si_no` no van aquí: una `informativo` no los lleva.
                # El servidor los exige en todas las demás (`_contexto`) y el error dice cuál falta.
                "required": ["question", "header", "multiSelect"],
            },
        },
        "novedad": {
            "type": "string",
            "maxLength": NOVEDAD_MAX,
            "description": (
                i18n.t(
                    "Opcional: solo si la tarea ya espera la respuesta del usuario sobre esto; "
                    "qué información nueva trae esta pregunta (una frase)."
                )
            ),
        },
    },
    "required": ["questions"],
}


# Muchas llamadas a `preguntar` se pasan por poco de un límite de longitud y el modelo las
# reintenta. Hasta esta holgura la herramienta acorta sola y lo dice; más allá rechaza (acortar
# tanto cambia lo que se pregunta, y eso lo decide quien pregunta).
HOLGURA_ACORTAR = 0.5


def esta_recomendada(label: str) -> bool:
    return bool(REC.search(label))


class PreguntaInvalida(ValueError):
    """La entrada de `preguntar` no cumple el esquema; el mensaje dice qué corregir."""


def acortar_texto(texto: str, maximo: int, *, puntos: bool = True) -> str:
    """`texto` en `maximo` caracteres como mucho, cortado en un límite de palabra (si lo hay en la
    segunda mitad) y con «…» al final si `puntos`."""
    hueco = maximo - 1 if puntos else maximo
    corte = texto[: hueco + 1]
    espacio = corte.rfind(" ")
    base = corte[:espacio] if espacio >= maximo // 2 else texto[:hueco]
    base = base.rstrip(" ,;:.-")
    return f"{base}…" if puntos else base


def _texto(
    valor: Any,
    donde: str,
    maximo: int,
    *,
    obligatorio: bool = True,
    avisos: list[str] | None = None,
    puntos: bool = True,
) -> str:
    """Con `avisos` (una lista), un texto que se pasa por menos de `HOLGURA_ACORTAR` del límite se
    acorta y se apunta el aviso para el modelo; sin ella, o más allá, se rechaza."""
    if valor is None and not obligatorio:
        return ""
    if not isinstance(valor, str):
        raise PreguntaInvalida(i18n.t("{0} debe ser un texto").format(donde))
    limpio: str = valor.strip()
    if obligatorio and not limpio:
        raise PreguntaInvalida(i18n.t("{0} no puede estar vacío").format(donde))
    if len(limpio) > maximo:
        if avisos is None or len(limpio) - maximo > maximo * HOLGURA_ACORTAR:
            raise PreguntaInvalida(
                i18n.t("{0} supera {1} caracteres ({2})").format(donde, maximo, len(limpio))
            )
        corto = acortar_texto(limpio, maximo, puntos=puntos)
        avisos.append(
            i18n.t("{0} tenía {1} caracteres (máximo {2}): «{3}»").format(
                donde, len(limpio), maximo, corto
            )
        )
        return corto
    return limpio


def _una_linea(valor: str, donde: str) -> str:
    """`label` y `header` acaban en el mensaje «del usuario» y en botones: sin saltos de línea ni
    caracteres de control o invisibles (Unicode Cc/Cf: bidi, ancho cero…) que pueden colar texto."""
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in valor):
        raise PreguntaInvalida(
            i18n.t("{0} no puede llevar saltos de línea ni caracteres de control").format(donde)
        )
    return valor


def _imagen(valor: Any, donde: str) -> str:
    """Solo se mira la forma: que exista y esté en una carpeta permitida lo decide el servidor
    MCP al copiarla (`visuales.Visuales.fichero`), como en `mostrar`."""
    if not isinstance(valor, str) or not valor.strip():
        raise PreguntaInvalida(i18n.t("{0} debe ser la ruta de una imagen").format(donde))
    ruta = valor.strip()
    if len(ruta) > IMAGEN_RUTA_MAX or "\x00" in ruta:
        raise PreguntaInvalida(i18n.t("{0} no es una ruta válida").format(donde))
    _, punto, ext = ruta.rsplit("/", 1)[-1].rpartition(".")
    if not punto or ext.lower() not in IMAGEN_EXT:
        raise PreguntaInvalida(
            i18n.t("{0} debe ser una imagen ({1})").format(donde, ", ".join(IMAGEN_EXT))
        )
    return ruta


def _visual(valor: Any, donde: str) -> str:
    """El adjunto de la pregunta: solo la forma (el servidor MCP comprueba el destino real)."""
    if not isinstance(valor, str) or not valor.strip():
        raise PreguntaInvalida(i18n.t("{0} debe ser la ruta de una imagen o un HTML").format(donde))
    ruta = valor.strip()
    if len(ruta) > IMAGEN_RUTA_MAX or "\x00" in ruta:
        raise PreguntaInvalida(i18n.t("{0} no es una ruta válida").format(donde))
    _, punto, ext = ruta.rsplit("/", 1)[-1].rpartition(".")
    if not punto or ext.lower() not in VISUAL_EXT:
        raise PreguntaInvalida(
            i18n.t("{0} debe ser una imagen o un HTML ({1})").format(donde, ", ".join(VISUAL_EXT))
        )
    return ruta


def _prueba(valor: Any, donde: str) -> str:
    """La URL en vivo donde probar lo hecho: http(s), sin espacios y no enorme."""
    url = valor.strip() if isinstance(valor, str) else ""
    # Es un enlace que el usuario abre: sin caracteres de control ni invisibles (bidi, ancho cero).
    _una_linea(url, donde)
    if not PRUEBA_URL.match(url) or len(url) > PRUEBA_MAX:
        raise PreguntaInvalida(
            i18n.t(
                "{0} debe ser una URL http(s) en vivo (hasta {1} caracteres), sin espacios: "
                "una ruta, una PR, un commit o una rama no son una prueba (una captura va en "
                "`visual`)"
            ).format(donde, PRUEBA_MAX)
        )
    return url


def clase_visual(ruta: str) -> str:
    """`html` o `imagen`, según la extensión del adjunto (como los visuales de `mostrar`)."""
    return "html" if ruta.rsplit(".", 1)[-1].lower() in ("html", "htm") else "imagen"


def _por_que(valor: Any, donde: str, avisos: list[str] | None = None) -> dict[str, str]:
    if not isinstance(valor, dict):
        raise PreguntaInvalida(i18n.t("{0} debe ser un objeto con tipo y texto").format(donde))
    tipo = valor.get("tipo")
    if tipo not in TIPOS_POR_QUE:
        raise PreguntaInvalida(
            i18n.t(
                "{0}.tipo debe ser uno de {1}: si no encaja en ninguno, no es una pregunta "
                "para el usuario y la decides tú"
            ).format(donde, ", ".join(TIPOS_POR_QUE))
        )
    texto = _texto(valor.get("texto"), f"{donde}.texto", CONTEXTO_MAX, avisos=avisos)
    return {"tipo": tipo, "texto": texto}


def _contexto(p: dict[str, Any], donde: str, avisos: list[str] | None = None) -> dict[str, Any]:
    """Los campos de contexto de decisión, todos obligatorios salvo el adjunto."""
    for campo in ("por_que", "desbloquea", "si_no"):
        if p.get(campo) is None:  # el esquema no los pide (por las informativas): se avisa aquí
            raise PreguntaInvalida(
                i18n.t(
                    "{0}.{1} es obligatorio en una pregunta con opciones (solo las `informativo: "
                    "true` pueden omitirlo)"
                ).format(donde, campo)
            )
    out: dict[str, Any] = {
        "por_que": _por_que(p.get("por_que"), f"{donde}.por_que", avisos),
        "desbloquea": _texto(
            p.get("desbloquea"), f"{donde}.desbloquea", CONTEXTO_MAX, avisos=avisos
        ),
        "si_no": _texto(p.get("si_no"), f"{donde}.si_no", CONTEXTO_MAX, avisos=avisos),
    }
    for campo in ("desbloquea", "si_no"):
        _una_linea(out[campo], f"{donde}.{campo}")
    _una_linea(out["por_que"]["texto"], f"{donde}.por_que.texto")
    if URGENCIA.search(out["si_no"]):
        raise PreguntaInvalida(
            i18n.t(
                "{0}.si_no debe ser un hecho, sin urgencia ni plazos que no existan: di qué "
                "pasa («Nada se rompe: …» si no pasa nada)"
            ).format(donde)
        )
    if p.get("visual") is not None:
        out["visual"] = _visual(p["visual"], f"{donde}.visual")
        if p.get("visual_origen") is not None:
            if p["visual_origen"] not in ("captura", "dibujo"):
                raise PreguntaInvalida(
                    i18n.t("{0}.visual_origen debe ser «captura» o «dibujo»").format(donde)
                )
            out["visual_origen"] = p["visual_origen"]
    return out


def _opcion(op: Any, donde: str) -> dict[str, str]:
    if not isinstance(op, dict):
        raise PreguntaInvalida(
            i18n.t("{0} debe ser un objeto con label y description").format(donde)
        )
    opcion = {
        "label": _una_linea(_texto(op.get("label"), f"{donde}.label", LABEL_MAX), f"{donde}.label"),
        "description": _texto(
            op.get("description"), f"{donde}.description", DESCRIPCION_MAX, obligatorio=False
        ),
    }
    if op.get("image") is not None:  # sin imagen, la opción es la de siempre (sin la clave)
        opcion["image"] = _imagen(op["image"], f"{donde}.image")
        if op.get("image_origen") is not None:
            if op["image_origen"] not in ("captura", "dibujo"):
                raise PreguntaInvalida(
                    i18n.t("{0}.image_origen debe ser «captura» o «dibujo»").format(donde)
                )
            opcion["image_origen"] = op["image_origen"]
    return opcion


def _opciones_informativa(p: dict[str, Any], donde: str, multi: bool) -> list[dict[str, str]]:
    """Una pregunta informativa no lleva opciones: se acepta («Entendido») o se comenta. Para que
    quien la pinta no necesite un caso aparte, sale con esa única opción ya puesta."""
    if multi:
        raise PreguntaInvalida(
            i18n.t("{0}: una pregunta informativa no puede ser multiSelect").format(donde)
        )
    if p.get("options"):
        raise PreguntaInvalida(
            i18n.t(
                "{0}.options debe ir vacío en una pregunta informativa: se acepta o se comenta"
            ).format(donde)
        )
    return [{**OPCION_INFORMATIVA, "label": i18n.t(OPCION_INFORMATIVA["label"])}]


def _pasos(valor: Any, donde: str) -> list[dict[str, str]]:
    """Los pasos de un proceso: cada uno con `texto`, `comando` y/o `valor` (lo que se pega)."""
    if not isinstance(valor, list) or len(valor) > PASOS_N_MAX:
        raise PreguntaInvalida(
            i18n.t("{0} debe ser una lista de hasta {1} pasos").format(donde, PASOS_N_MAX)
        )
    out = []
    for i, p in enumerate(valor):
        aqui = f"{donde}[{i}]"
        if not isinstance(p, dict):
            raise PreguntaInvalida(i18n.t("{0} debe ser un objeto").format(aqui))
        paso: dict[str, str] = {}
        for campo, maximo in (
            ("texto", PASO_TEXTO_MAX),
            ("comando", COMANDO_MAX),
            ("valor", VALOR_MAX),
        ):
            if p.get(campo) in (None, ""):
                continue
            texto = _texto(p[campo], f"{aqui}.{campo}", maximo)
            # Se copia y se pega: ni caracteres invisibles. Solo `valor` puede tener varias líneas.
            _una_linea(
                texto.replace("\n", " ").replace("\t", " ") if campo == "valor" else texto,
                f"{aqui}.{campo}",
            )
            paso[campo] = texto
        if not paso or ("comando" in paso and "valor" in paso):
            raise PreguntaInvalida(
                i18n.t("{0} lleva `texto`, `comando` o `valor` (no los dos últimos)").format(aqui)
            )
        out.append(paso)
    return out


def _pregunta(
    p: Any, donde: str, exigir_contexto: bool = False, avisos: list[str] | None = None
) -> dict[str, Any]:
    if not isinstance(p, dict):
        raise PreguntaInvalida(i18n.t("{0} debe ser un objeto").format(donde))
    multi = p.get("multiSelect", False)
    if not isinstance(multi, bool):
        raise PreguntaInvalida(i18n.t("{0}.multiSelect debe ser true o false").format(donde))
    informativo = p.get("informativo", False)
    if not isinstance(informativo, bool):
        raise PreguntaInvalida(i18n.t("{0}.informativo debe ser true o false").format(donde))
    brutas = p.get("options")
    if informativo:
        opciones = _opciones_informativa(p, donde, multi)
    else:
        if not isinstance(brutas, list) or not OPCIONES_MIN <= len(brutas) <= OPCIONES_MAX:
            raise PreguntaInvalida(
                i18n.t("{0}.options debe ser una lista de {1} a {2} opciones").format(
                    donde, OPCIONES_MIN, OPCIONES_MAX
                )
            )
        opciones = [_opcion(o, f"{donde}.options[{i}]") for i, o in enumerate(brutas)]
        etiquetas = [o["label"].casefold() for o in opciones]
        if len(set(etiquetas)) != len(etiquetas):
            raise PreguntaInvalida(i18n.t("{0}.options tiene labels repetidos").format(donde))
    out: dict[str, Any] = {
        "question": _texto(
            p.get("question"),
            f"{donde}.question",
            TITULO_MAX if exigir_contexto else PREGUNTA_MAX,
            avisos=avisos,
        ),
        "header": _una_linea(
            _texto(p.get("header"), f"{donde}.header", HEADER_MAX, avisos=avisos, puntos=False),
            f"{donde}.header",
        ),
        "multiSelect": multi,
        "options": opciones,
    }
    if p.get("pasos"):
        out["pasos"] = _pasos(p["pasos"], f"{donde}.pasos")
    if informativo:
        out["informativo"] = True
    elif p.get("reversible") is True:  # solo así puede vencer sola (vencimientos.py)
        out["reversible"] = True
    if p.get("objetivos") is True:
        out["objetivos"] = True
    hicimos = _una_linea(
        _texto(p.get("hicimos"), f"{donde}.hicimos", HICIMOS_MAX, obligatorio=False, avisos=avisos),
        f"{donde}.hicimos",
    )
    if hicimos:
        out["hicimos"] = hicimos
    prueba = p.get("prueba")
    if prueba is not None and not (isinstance(prueba, str) and not prueba.strip()):  # blanco = nada
        out["prueba"] = _prueba(prueba, f"{donde}.prueba")
    if exigir_contexto and not informativo:
        out.update(_contexto(p, donde, avisos))
        for i, o in enumerate(opciones):
            largo = len(o["description"])
            if largo > CONTEXTO_MAX and esta_recomendada(o["label"]):
                if avisos is None or largo - CONTEXTO_MAX > CONTEXTO_MAX * HOLGURA_ACORTAR:
                    raise PreguntaInvalida(
                        i18n.t(
                            "{0}.options[{1}].description de la recomendada supera {2} "
                            "caracteres ({3}): "
                            "empieza por el porqué y acorta"
                        ).format(donde, i, CONTEXTO_MAX, largo)
                    )
                o["description"] = acortar_texto(o["description"], CONTEXTO_MAX)
                avisos.append(
                    i18n.t(
                        "{0}.options[{1}].description de la recomendada tenía {2} caracteres "
                        "(máximo "
                        "{3}): «{4}»"
                    ).format(donde, i, largo, CONTEXTO_MAX, o["description"])
                )
    elif any(p.get(c) is not None for c in ("por_que", "desbloquea", "si_no", "visual")):
        # Una pregunta antigua no los trae (ni una informativa, que no pide decidir); si los trae,
        # se pintan igual que con el contexto.
        with contextlib.suppress(PreguntaInvalida):
            out.update(_contexto(p, donde))
    return out


def validar(
    entrada: Any, *, exigir_contexto: bool = False, avisos: list[str] | None = None
) -> list[dict[str, Any]]:
    """Las preguntas normalizadas (textos sin espacios en los bordes) o `PreguntaInvalida`.
    `exigir_contexto` (lo pide el servidor MCP) rechaza la pregunta sin `por_que`,
    `desbloquea` o `si_no`, con título y textos dentro de los límites de la tarjeta.
    `avisos`: una lista vacía hace que lo que se pasa de un límite por poco se acorte en
    vez de rechazarse; cada acortado se añade a la lista, para decírselo al modelo."""
    if not isinstance(entrada, dict):
        raise PreguntaInvalida(i18n.t("los argumentos deben ser un objeto con `questions`"))
    brutas = entrada.get("questions")
    if not isinstance(brutas, list) or not PREGUNTAS_MIN <= len(brutas) <= PREGUNTAS_MAX:
        raise PreguntaInvalida(
            i18n.t("`questions` debe ser una lista de {0} a {1} preguntas").format(
                PREGUNTAS_MIN, PREGUNTAS_MAX
            )
        )
    return [_pregunta(p, f"questions[{i}]", exigir_contexto, avisos) for i, p in enumerate(brutas)]


def para_web(validadas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Lo que pinta la web: sin la ruta del PC; `imagen` queda en None hasta que el
    servidor MCP devuelve el id de su copia en el almacén de visuales."""
    out = copy.deepcopy(validadas)
    for q in out:
        if "visual" in q:  # El adjunto; su id llega igual que el de las imágenes
            q["visual"] = {"id": None, "clase": clase_visual(q["visual"])}
        q.pop("visual_origen", None)
        for o in q["options"]:
            o.pop("image_origen", None)  # el origen llega con el id de la imagen copiada
            if o.pop("image", None) is not None:
                o["imagen"] = None
    return out


def respuesta_con_imagenes(
    ids: list[tuple[int, int, str]],
    adjuntos: list[tuple[int, str]] | None = None,
    origenes: list[str] | None = None,
    avisos: list[str] | None = None,
) -> str:
    """El texto para el modelo con el id de cada imagen copiada y de cada adjunto (`hilo.py`
    los lee) y, si la herramienta acortó algo, qué y cómo quedó."""
    if avisos:
        extra = (
            i18n.t("\nAviso: se envió con textos acortados automáticamente (no vuelvas a llamar): ")
            + "; ".join(avisos)
            + "."
        )
        return respuesta_con_imagenes(ids, adjuntos, origenes) + extra
    if not ids and not adjuntos:
        return RESPUESTA_AL_MODELO
    lista = [f"[{q + 1}.{o + 1}] (visual {vid})" for q, o, vid in ids]
    lista += [f"[{q + 1}.adjunto] (visual {vid})" for q, vid in adjuntos or []]
    texto = i18n.t("{0} Imágenes ya en la bandeja: {1}.").format(
        RESPUESTA_AL_MODELO, "; ".join(lista)
    )
    return "\n".join([texto, *(o for o in origenes or [] if o)])


def poner_imagenes(preguntas: list[dict[str, Any]], texto: str) -> bool:
    """Pone en cada opción con imagen el id que trae la respuesta; True si puso alguno."""
    puesto = False
    origenes = {vid: (o, m or None) for vid, o, m in ORIGEN_EN_RESPUESTA.findall(texto)}
    for q, o, vid in IMAGEN_EN_RESPUESTA.findall(texto):
        qi, oi = int(q) - 1, int(o) - 1
        if 0 <= qi < len(preguntas) and 0 <= oi < len(preguntas[qi]["options"]):
            opcion = preguntas[qi]["options"][oi]
            if "imagen" in opcion:
                opcion["imagen"] = vid
                puesto = True
                if vid in origenes:
                    opcion["origen"], modelo = origenes[vid]
                    if modelo:
                        opcion["modelo"] = modelo
    for q, vid in ADJUNTO_EN_RESPUESTA.findall(texto):
        qi = int(q) - 1
        if 0 <= qi < len(preguntas) and isinstance(preguntas[qi].get("visual"), dict):
            preguntas[qi]["visual"]["id"] = vid
            puesto = True
            if vid in origenes:
                preguntas[qi]["visual"]["origen"] = origenes[vid][0]
    return puesto
