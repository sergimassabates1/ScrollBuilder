"""Visuales que Claude enseña al usuario en la bandeja.

El usuario tiene que ver y juzgar lo que produce Claude (una demo, una captura, un HTML, un
PDF o un vídeo) sin ir al PC. El servidor MCP del núcleo (`mcp_bandeja.py`) ofrece `mostrar`:
valida la ruta o la URL, copia el fichero a un almacén propio del núcleo (`<carpeta>/<id>.<ext>`,
con sus datos en `<id>.meta.json`, como los adjuntos del chat) y la web lo pinta en el hilo como
una tarjeta (`hilo.py` lo saca del paso de la herramienta). La copia hace que el visual siga igual
aunque el fichero cambie o se borre después.

Solo se copian ficheros de las carpetas de trabajo de la bandeja (datos, repos, worktrees y
`/tmp`), ya resueltos los enlaces simbólicos, y solo con extensiones de imagen, vídeo, PDF o HTML:
nada de servir `~/.ssh` ni un `.env` aunque Claude lo pida.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import resource
import shutil
import stat
import subprocess
import time
import unicodedata
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from bandeja import hoja, i18n
from bandeja.config import dir_datos
from bandeja.preguntas import ORIGEN_EN_RESPUESTA, SERVIDOR

if TYPE_CHECKING:
    from bandeja.config import Config

HERRAMIENTA = "mostrar"
NOMBRE_COMPLETO = f"mcp__{SERVIDOR}__{HERRAMIENTA}"  # como la ve Claude Code y el stream-json

# Fuera de los repos y del volcado que va a GitHub, junto a los adjuntos.
CARPETA_POR_DEFECTO = dir_datos() / "visuales"
# El servidor MCP es otro proceso (lo lanza `claude`): el runner le pasa la carpeta y las raíces.
ENV_DIR = "BANDEJA_VISUALES_DIR"
ENV_SALIDA_IMAGEN = "BANDEJA_IMAGEN_SALIDA"  # donde el generador deja sus PNG y su registro
ENV_RAICES = "BANDEJA_VISUALES_RAICES"  # lista JSON: las rutas pueden llevar espacios y tildes
PETICIONES_LOCK = "peticiones-nota.lock"
PETICIONES = "peticiones-nota.jsonl"  # las notas que Claude ha pedido, para su tope

TAMANO_MAX = 25 * 1024 * 1024  # por visual; el túnel de Cloudflare admite hasta 100 MB
CUOTA_MAX = 2 * 1024 * 1024 * 1024  # toda la carpeta: mostrar sin parar no llena el disco
# Al llenarse el almacén se borran los visuales más viejos, pero nunca los de las últimas 24 h
# (el usuario puede estar mirándolos); si ni así cabe, `mostrar` avisa de que está lleno.
EDAD_MIN_PURGA_S = 24 * 3600
PARCIAL_MAX_S = 3600  # una copia a medias de hace más de una hora es un resto de un run caído
TITULO_MAX = 80
MOTIVO_NOTA_MAX = 90  # de `pedir_nota`
DECISION_MAX = 90  # de `opcion_de`
NOTA_MAX = 300
# Para qué se enseña: `mirar`, el usuario tiene que verlo y sale en el Feed como carta por juzgar;
# `prueba`, es la evidencia de que algo funciona y se queda en el hilo de su conversación.
PARA = ("mirar", "prueba")
# Los topes de lo nuevo; `TITULO_MAX` y `NOTA_MAX` siguen valiendo para releer lo ya enseñado.
TITULO_CORTO_MAX = 60
NOTA_CORTA_MAX = 140
# Lo que un título no lleva: ids de tarea o de PR, revisiones y página («r2», «p12») y medidas.
_CODIGO = re.compile(
    r"\b(?!(?:GPT|UTF|SHA|ISO|COVID|MP|GTX|RTX)-)[A-Z]{2,6}-\d+\b"
    r"|\bPR ?#?\d+\b|(?<![\w&])#\d+\b|\b[rp]\d{1,3}\b"
)
_MEDIDA = re.compile(r"\d{3,} ?[\u00d7x] ?\d{3,}|\d ?(?:%|(?:ms|px|fps|MB|GB)\b)|\d ?→ ?\d")
RUTA_MAX = 4096
URL_MAX = 2000
NOMBRE_MAX = 120
VISTA_ANCHO = 1200  # px de la vista previa de un PDF (primera página)
VISTA_TIMEOUT_S = 20
PAGINA_LADO = 2200  # px del lado largo de cada página de un PDF en el visor: nítida al ampliar
PAGINAS_MAX = 300  # las que se pueden ver en el visor; el resto, abriendo el PDF aparte
_TAMANO_PAGINA = re.compile(r"^Page\s+(\d+) (size|rot):\s+([\d.]+)(?: x ([\d.]+))?", re.MULTILINE)
# extensión → (tipo MIME con el que se sirve, clase con la que la web lo pinta)
TIPOS: dict[str, tuple[str, str]] = {
    "png": ("image/png", "imagen"),
    "jpg": ("image/jpeg", "imagen"),
    "jpeg": ("image/jpeg", "imagen"),
    "gif": ("image/gif", "imagen"),
    "webp": ("image/webp", "imagen"),
    "svg": ("image/svg+xml", "imagen"),
    "mp4": ("video/mp4", "video"),
    "webm": ("video/webm", "video"),
    "pdf": ("application/pdf", "pdf"),
    "html": ("text/html", "html"),
    "htm": ("text/html", "html"),
}
CLASES = ("imagen", "video", "pdf", "html", "url")
# De dónde sale una imagen: lo que el usuario necesita saber para juzgarla. `generada`
# solo la pone el núcleo (la hizo `imaginar`, con su modelo); las otras dos las declara quien la
# enseña.
ORIGENES_DECLARABLES = ("captura", "dibujo")
ORIGEN_GENERADA = "generada"
MODELO_MAX = 80
_ID = re.compile(r"^[0-9a-f]{32}$")
# Lo que devuelve la herramienta: `hilo.py` saca de aquí el id del visual guardado.
ID_EN_RESPUESTA = re.compile(r"\(visual ([0-9a-f]{32})\)")
_PERMITIDAS = ", ".join(sorted(TIPOS))
# La línea de la respuesta de `mostrar` cuando la petición de nota cumple la regla.
# La línea «recorrido <id>: …» de la respuesta: lo que la carta necesita para pintar su portada.
RECORRIDO_EN_RESPUESTA = re.compile(
    r"^recorrido ([0-9a-f]{32}): pasos=(\d+) partes=(\d+) capturas=([0-9a-f,]+)$", re.MULTILINE
)
PIDE_NOTA_EN_RESPUESTA = re.compile(
    r"^(?:Nota pedida al usuario|Rating requested from the user): (.{1,90})$", re.MULTILINE
)

RESPUESTA_URL = i18n.t(
    "Enlace enviado al usuario en la bandeja: lo ve como una tarjeta en el chat. "
    "No hace falta repetir la URL en tu respuesta."
)

DESCRIPCION = i18n.t(
    "Enseña al usuario en la bandeja (su chat del móvil y del ordenador) algo "
    "que debe ver: una imagen o captura (png, jpg, gif, webp, svg), un vídeo "
    "(mp4, webm), un PDF o un HTML autocontenido, o una URL (http/https). Le "
    "sale como una tarjeta en el chat, que puede abrir a pantalla completa. "
    "Úsala al terminar algo visual en vez de dar solo la ruta: para una web o "
    "una demo, haz una captura y enséñala; un HTML autocontenido se enseña tal "
    "cual (se abre aislado y no carga nada de internet). Si ese HTML lo escribes tú "
    "(informe, resumen, antes y después), hazlo sin `<style>` ni CSS: la app le pone su diseño, "
    "claro y oscuro, a las etiquetas normales, a `<progress>` y a `.cifras` "
    "(`<div><b>37</b>reservas</div>` por cifra), `.comparar` (un `<div>` por lado) y `.nota`; en "
    "un SVG, `currentColor` en vez de negro. La firma la añade ella. Pasa solo una: `ruta` (un "
    "fichero de tus carpetas de trabajo, hasta {0} MB), `url` o `recorrido`. Al "
    "terminar un proceso de varias pantallas o pasos, la entrega es un `recorrido` "
    "con una captura real de cada paso, de principio a fin y muy corto; para una "
    "sola pantalla basta una captura. Pasa también `para`: "
    "«mirar» solo si el usuario tiene que verlo para juzgar o decidir algo (le "
    "sale en el Feed); «prueba» si es la evidencia de que algo funciona (antes y "
    "después, otro tamaño, un test): se queda en esta conversación y no le "
    "interrumpe. El `titulo` nombra lo que se ve en palabras de persona (hasta "
    "{1} caracteres), sin códigos de tarea ni medidas, y la `nota`, si ayuda, es "
    "una frase (hasta {2}) con qué mirar y qué esperas del usuario, no cómo lo "
    "hiciste. Una imagen lleva siempre su `origen`: `captura` (captura de "
    "pantalla de un programa o de una web) o `dibujo` (boceto, diagrama o render "
    "hecho con código); las que generó `imaginar` salen solas como «generada». "
    "El usuario lo ve en una etiqueta y juzga distinto una captura (lo que hay) "
    "que un concepto (lo que podría haber). Se guarda una copia: si cambias el "
    "fichero, vuelve a llamarla. También vale desde un subagente. Cada llamada es una "
    "publicación de su Feed: una por tema, aunque estén relacionados. Pero si son "
    "alternativas de una misma decisión (cuatro logos, tres portadas), pon en todas la "
    "misma `opcion_de`: salen juntas en una sola y elige A, B, C o D."
).format(TAMANO_MAX // (1024 * 1024), TITULO_CORTO_MAX, NOTA_CORTA_MAX)

ESQUEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ruta": {
            "type": "string",
            "description": i18n.t("Fichero, absoluto o desde el cwd. Extensiones: {0}.").format(
                _PERMITIDAS
            ),
        },
        "url": {"type": "string", "description": i18n.t("URL http o https (en vez de `ruta`).")},
        "recorrido": {
            "type": "object",
            "description": i18n.t(
                "Un proceso entero con sus capturas (en vez de `ruta` o `url`): 1 a 6 partes, 1 a "
                "12 pasos por parte y 30 en total. Textos de una línea. `resumen` (tabla de 2 a 4 "
                "columnas, hasta 8 filas) y `cierre` (hasta 5 puntos) son opcionales."
            ),
            "properties": {
                "resumen": {
                    "type": "object",
                    "properties": {
                        "columnas": {"type": "array", "items": {"type": "string"}},
                        "filas": {
                            "type": "array",
                            "items": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                    "required": ["columnas", "filas"],
                },
                "partes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "titulo": {"type": "string"},
                            "nota": {"type": "string"},
                            "pasos": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "imagen": {"type": "string"},
                                        "titulo": {"type": "string"},
                                        "nota": {"type": "string"},
                                    },
                                    "required": ["imagen", "titulo"],
                                },
                            },
                        },
                        "required": ["titulo", "pasos"],
                    },
                },
                "cierre": {
                    "type": "object",
                    "properties": {
                        "titulo": {"type": "string"},
                        "puntos": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["titulo", "puntos"],
                },
            },
            "required": ["partes"],
        },
        "titulo": {
            "type": "string",
            "maxLength": TITULO_CORTO_MAX,
            "description": i18n.t("Qué se ve, en una línea, sin códigos de tarea ni medidas."),
        },
        "para": {
            "type": "string",
            "enum": list(PARA),
            "description": (
                i18n.t(
                    "«mirar»: el usuario tiene que juzgarlo (sale en su Feed). «prueba»: "
                    "evidencia de que funciona (solo en esta conversación)."
                )
            ),
        },
        "origen": {
            "type": "string",
            "enum": list(ORIGENES_DECLARABLES),
            "description": (
                i18n.t(
                    "Obligatorio en una imagen que no generó `imaginar`: «captura» (captura de "
                    "pantalla de un programa o web real) o «dibujo» (boceto, diagrama o render "
                    "hecho con código). No hace falta en vídeo, PDF, HTML ni URL."
                )
            ),
        },
        "nota": {
            "type": "string",
            "maxLength": NOTA_CORTA_MAX,
            "description": i18n.t("Opcional: una línea con qué debe mirar el usuario."),
        },
        "opcion_de": {
            "type": "string",
            "maxLength": DECISION_MAX,
            "description": i18n.t(
                "Solo si esta imagen es una de varias alternativas entre las que el usuario elige "
                "una: la decisión, en una pregunta corta e idéntica en todas («¿Qué logo "
                "usamos?»). El `titulo` es el nombre de esta opción."
            ),
        },
        "pedir_nota": {
            "type": "string",
            "maxLength": MOTIVO_NOTA_MAX,
            "description": (
                i18n.t(
                    "Opcional: pide al usuario que valore (👍 o 👎) esto, y por qué te sirve su "
                    "nota para decidir algo concreto (máximo {0} caracteres). Solo si es la "
                    "primera vez que usas este formato o enfoque, o una elección de gusto que "
                    "cambiaría tu siguiente entrega. Sin motivo no se pide. Hay un tope de "
                    "peticiones y ninguna si el usuario ya valoró algo parecido hace poco: si no "
                    "se cumple, se enseña igual sin pedir la nota."
                ).format(MOTIVO_NOTA_MAX)
            ),
        },
    },
    "required": ["titulo", "para"],
}


def _tope_pdftoppm() -> None:
    """En el hijo, antes de `pdftoppm`: 1 GB de memoria y 20 s de CPU como mucho."""
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (VISTA_TIMEOUT_S, VISTA_TIMEOUT_S))


class VisualInvalido(ValueError):
    """La entrada de `mostrar` no vale; el mensaje dice qué corregir."""


def _una_linea(valor: Any, donde: str, maximo: int, *, obligatorio: bool) -> str:
    """Título y nota se pintan en la tarjeta: texto de una línea, sin caracteres de control ni
    invisibles (Unicode Cc/Cf: bidi, ancho cero…)."""
    if valor is None and not obligatorio:
        return ""
    if not isinstance(valor, str):
        raise VisualInvalido(i18n.t("`{0}` debe ser un texto").format(donde))
    limpio = valor.strip()
    if obligatorio and not limpio:
        raise VisualInvalido(i18n.t("`{0}` no puede estar vacío").format(donde))
    if len(limpio) > maximo:
        raise VisualInvalido(
            i18n.t("`{0}` supera {1} caracteres ({2})").format(donde, maximo, len(limpio))
        )
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in limpio):
        raise VisualInvalido(
            i18n.t("`{0}` no puede llevar saltos de línea ni caracteres de control").format(donde)
        )
    return limpio


def _ext(nombre: str) -> str:
    _, punto, ext = nombre.rpartition(".")
    return ext.lower() if punto else ""


def _url(valor: Any) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise VisualInvalido(i18n.t("`url` debe ser un texto no vacío"))
    url = valor.strip()
    if len(url) > URL_MAX:
        raise VisualInvalido(i18n.t("`url` supera {0} caracteres").format(URL_MAX))
    if any(c.isspace() or unicodedata.category(c) in ("Cc", "Cf") for c in url):
        raise VisualInvalido(i18n.t("`url` no puede llevar espacios ni caracteres de control"))
    partes = urlsplit(url)
    if partes.scheme.lower() not in ("http", "https") or not partes.hostname:
        raise VisualInvalido(
            i18n.t("`url` debe empezar por http:// o https:// y llevar un dominio")
        )
    return url


def _ruta(valor: Any) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise VisualInvalido(i18n.t("`ruta` debe ser un texto no vacío"))
    ruta = valor.strip()
    if len(ruta) > RUTA_MAX or "\x00" in ruta:
        raise VisualInvalido(i18n.t("`ruta` inválida"))
    if _ext(ruta.rsplit("/", 1)[-1]) not in TIPOS:
        raise VisualInvalido(i18n.t("extensión no permitida; vale: {0}").format(_PERMITIDAS))
    return ruta


def validar(entrada: Any) -> dict[str, Any]:
    """La entrada normalizada (`ruta`, `url` o `recorrido`, `titulo`, `nota` y `para`) o
    `VisualInvalido`.
    Aquí `para` es opcional y valen los topes largos: también relee lo enseñado antes de ellos.
    Lo que se exige a una llamada nueva está en `exigir_demo`."""
    if not isinstance(entrada, dict):
        raise VisualInvalido(
            i18n.t("los argumentos deben ser un objeto con `ruta` o `url` y `titulo`")
        )
    fuentes = [k for k in ("ruta", "url", "recorrido") if entrada.get(k) is not None]
    if len(fuentes) != 1:
        raise VisualInvalido(i18n.t("pasa ruta o url o recorrido (solo una de las tres)"))
    fuente: dict[str, Any]
    if fuentes == ["ruta"]:
        fuente = {"ruta": _ruta(entrada["ruta"])}
    elif fuentes == ["url"]:
        fuente = {"url": _url(entrada["url"])}
    else:
        from bandeja import recorrido  # aquí: `recorrido` usa este módulo

        fuente = {"recorrido": recorrido.validar(entrada["recorrido"])}
    pide = _una_linea(entrada.get("pedir_nota"), "pedir_nota", MOTIVO_NOTA_MAX, obligatorio=False)
    decision = _una_linea(entrada.get("opcion_de"), "opcion_de", DECISION_MAX, obligatorio=False)
    if decision and TIPOS[_ext(str(fuente.get("ruta") or "x.html"))][1] != "imagen":
        raise VisualInvalido(
            i18n.t("`opcion_de` solo va con una imagen: de lo demás, enseña una captura")
        )
    origen = origen_declarado(entrada.get("origen"), "origen")
    para = entrada.get("para")
    if para is not None and para not in PARA:
        raise VisualInvalido(i18n.t("`para` debe ser una de: {0}").format(", ".join(PARA)))
    return {
        **fuente,
        "titulo": _una_linea(entrada.get("titulo"), "titulo", TITULO_MAX, obligatorio=True),
        "nota": _una_linea(entrada.get("nota"), "nota", NOTA_MAX, obligatorio=False),
        **({"origen": origen} if origen else {}),
        **({"para": para} if para else {}),
        **({"pedir_nota": pide} if pide else {}),
        **({"opcion_de": decision} if decision else {}),
    }


def exigir_demo(validado: dict[str, Any]) -> None:
    """Lo que se exige a una llamada nueva a `mostrar`: decir si el usuario tiene que mirarlo y
    un título y una nota que se entiendan sin conocer el trabajo."""
    if "para" not in validado:
        raise VisualInvalido(
            i18n.t(
                "falta `para`: «mirar» (el usuario tiene que juzgarlo y sale en su Feed) o "
                "«prueba» (evidencia de que funciona, solo en esta conversación)"
            )
        )
    if validado.get("pedir_nota") and validado["para"] != "mirar":
        raise VisualInvalido(i18n.t("`pedir_nota` solo va con `para`: «mirar»"))
    if validado.get("opcion_de") and validado["para"] != "mirar":
        raise VisualInvalido(i18n.t("`opcion_de` solo va con `para`: «mirar»"))
    if validado.get("opcion_de") and validado.get("pedir_nota"):
        raise VisualInvalido(i18n.t("con `opcion_de` no se pide nota: elegir ya es la respuesta"))
    titulo, nota = validado["titulo"], validado["nota"]
    if len(titulo) > TITULO_CORTO_MAX:
        raise VisualInvalido(
            i18n.t("`titulo` supera {0} caracteres ({1})").format(TITULO_CORTO_MAX, len(titulo))
        )
    if len(nota) > NOTA_CORTA_MAX:
        raise VisualInvalido(
            i18n.t("`nota` supera {0} caracteres ({1})").format(NOTA_CORTA_MAX, len(nota))
        )
    if hallado := _CODIGO.search(titulo) or _MEDIDA.search(titulo):
        raise VisualInvalido(
            i18n.t(
                "`titulo` lleva un código o una medida («{0}»): nombra lo que se ve en "
                "palabras de persona; si el dato importa, va en `nota`"
            ).format(hallado.group(0))
        )


def origen_declarado(valor: Any, donde: str) -> str | None:
    """El origen que declara quien enseña una imagen (`captura` o `dibujo`), o None si no lo da.
    `generada` no se declara: la pone el núcleo."""
    if valor is None:
        return None
    if valor not in ORIGENES_DECLARABLES:
        raise VisualInvalido(
            i18n.t("`{0}` debe ser una de: {1} («generada» la pone `imaginar` sola)").format(
                donde, ", ".join(ORIGENES_DECLARABLES)
            )
        )
    return str(valor)


# Marca de lo que generó `imaginar`: un fichero al lado de la imagen y, para las copias y recortes,
# el sha256 del contenido en un registro. Lo escribe quien genera (`marcar_generada`).
SUFIJO_ORIGEN = ".origen.json"
REGISTRO_ORIGEN = "generadas.jsonl"
SALIDA_POR_DEFECTO = Path("/tmp/bandeja-imagen")
_REGISTRO_LINEAS = 5000  # las últimas que se leen


def registro_origen() -> Path:
    """El registro de lo generado: junto a las imágenes del generador (`BANDEJA_IMAGEN_SALIDA`)."""
    return Path(os.environ.get(ENV_SALIDA_IMAGEN) or SALIDA_POR_DEFECTO) / REGISTRO_ORIGEN


def marcar_generada(ruta: Path, modelo: str, datos: bytes) -> None:
    """Deja constancia de que `datos` (el PNG de `ruta`) lo generó `modelo`: lo hace el generador
    de imágenes al guardar cada resultado."""
    modelo = modelo[:MODELO_MAX]
    marca = ruta.with_name(ruta.name + SUFIJO_ORIGEN)
    fd = os.open(marca, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(json.dumps({"origen": ORIGEN_GENERADA, "modelo": modelo}).encode())
    destino = registro_origen()
    destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with destino.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"sha256": hashlib.sha256(datos).hexdigest(), "modelo": modelo}) + "\n")


def modelo_por_huella(sha256: str) -> str | None:
    """El modelo que generó un contenido con ese sha256, o None si no lo generamos."""
    try:
        lineas = registro_origen().read_text("utf-8").splitlines()[-_REGISTRO_LINEAS:]
    except OSError:
        return None
    for linea in reversed(lineas):
        try:
            dato = json.loads(linea)
        except json.JSONDecodeError:
            continue
        if isinstance(dato, dict) and dato.get("sha256") == sha256:
            modelo = dato.get("modelo")
            return modelo if isinstance(modelo, str) and modelo else "?"
    return None


def escribir_origen_generada(ruta: Path, modelo: str) -> None:
    """`marcar_generada` sobre una imagen que ya está en disco (lo usan los tests)."""
    marcar_generada(ruta, modelo, ruta.read_bytes())


def _origen_generada(real: Path) -> str | None:
    """El modelo (o «?») si `real` lo generó el generador de imágenes; None si no lo generó.
    Primero el fichero de al lado y, si no está (una copia o un recorte), el sha256 del contenido
    contra el registro del generador. Quien tenga acceso a esas carpetas puede falsearlo: es
    una etiqueta honesta, no una barrera contra un modelo que manipule ficheros."""
    modelo: Any = None
    try:
        dato = json.loads(real.with_name(real.name + SUFIJO_ORIGEN).read_text("utf-8"))
        if isinstance(dato, dict) and dato.get("origen") == ORIGEN_GENERADA:
            modelo = dato.get("modelo")
            if not isinstance(modelo, str):
                modelo = "?"
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        pass
    if modelo is None:
        try:
            if real.stat().st_size > TAMANO_MAX:
                return None
            modelo = modelo_por_huella(hashlib.sha256(real.read_bytes()).hexdigest())
        except OSError:
            return None
    if modelo is None:
        return None
    limpio = "".join(c for c in modelo if c.isprintable() and not c.isspace())
    return limpio[:MODELO_MAX] or "?"


def origenes_de(texto: str) -> dict[str, tuple[str, str | None]]:
    """`{id: (origen, modelo)}` de las líneas «origen <id>: …» de una respuesta."""
    return {vid: (o, m or None) for vid, o, m in ORIGEN_EN_RESPUESTA.findall(texto)}


def linea_origen(meta: dict[str, Any]) -> str:
    """La línea «origen <id>: …» de un visual guardado, o «» si no lleva origen."""
    if not meta.get("origen"):
        return ""
    modelo = f" {meta['modelo']}" if meta.get("modelo") else ""
    return f"origen {meta['id']}: {meta['origen']}{modelo}"


def ficha(validado: dict[str, Any]) -> dict[str, str]:
    """Lo que `hilo.py` sabe del visual antes de su resultado: clase, título, nota, para qué se
    enseña y la URL."""
    claves = ("titulo", "nota", "para", "opcion_de")
    datos: dict[str, str] = {k: validado[k] for k in claves if k in validado}
    if "url" in validado:
        return {"clase": "url", **datos, "url": validado["url"]}
    if "recorrido" in validado:
        return {"clase": "html", **datos}
    clase = TIPOS[_ext(validado["ruta"].rsplit("/", 1)[-1])][1]
    return {"clase": clase, **datos}


def respuesta(meta: dict[str, Any], pedida: str | None = None, rechazo: str | None = None) -> str:
    """El texto que recibe Claude: corto, y con el id que `hilo.py` lee (ID_EN_RESPUESTA).
    `pedida`: el motivo de la nota que aceptó la regla de las notas (`hilo.py` lo lee en
    PIDE_NOTA_EN_RESPUESTA); `rechazo`: por qué no se pidió (se enseña igual)."""
    if meta["clase"] == "url":
        texto = RESPUESTA_URL
    else:
        texto = i18n.t(
            "Mostrado al usuario en la bandeja (visual {0}): lo ve como una tarjeta en "
            "el chat. No hace falta repetir la ruta en tu respuesta. Si cambias el "
            "fichero, vuelve a mostrarlo. Si va con la pregunta de una tarea, pon este "
            "id en `question.visuales` (lista de ids): el usuario contesta en la Bandeja "
            "y solo ahí lo verá junto a la pregunta."
        ).format(meta["id"])
    if linea := linea_origen(meta):
        texto += f"\n{linea}"
    if r := meta.get("recorrido"):
        texto += (
            f"\nrecorrido {meta['id']}: pasos={r['pasos']} partes={r['partes']} "
            f"capturas={','.join(r['capturas'])}"
        )
    if pedida:
        texto += i18n.t("\nNota pedida al usuario: {0}").format(pedida)
    elif rechazo:
        texto += i18n.t("\nNo se pidió la nota: {0}. Se ha enseñado igual.").format(rechazo)
    return texto


def _ahora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _abrir(real: Path, raices: Sequence[Path] | None = None) -> int:
    """Abre `real` para leerlo sin fiarse de lo que se miró antes: sin seguir un enlace
    simbólico en el último tramo (`O_NOFOLLOW`) y sin quedarse colgado en una tubería
    (`O_NONBLOCK`). Con el descriptor ya abierto exige un fichero normal (`S_ISREG`) con un solo
    nombre (`st_nlink == 1`: un enlace duro dentro de las carpetas apunta a algo de fuera) y, si
    hay `raices`, que lo que el núcleo realmente abrió (`/proc/self/fd`) siga dentro de ellas:
    lo que se intercambie después de comprobar la ruta ya no cuela."""
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        raise VisualInvalido(
            i18n.t("no se puede abrir como fichero: {0}").format(real.name)
        ) from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise VisualInvalido(i18n.t("no es un fichero: {0}").format(real.name))
        if info.st_nlink != 1:
            raise VisualInvalido(
                i18n.t("el fichero tiene enlaces duros, no se enseña: {0}").format(real.name)
            )
        if raices is not None:
            try:
                abierto = Path(os.readlink(f"/proc/self/fd/{fd}"))
            except OSError:  # sin /proc no se puede comprobar: se rechaza
                raise VisualInvalido(i18n.t("no se puede comprobar el fichero abierto")) from None
            if not any(abierto == r or abierto.is_relative_to(r) for r in raices):
                raise VisualInvalido(
                    i18n.t(
                        "fuera de las carpetas permitidas (repos, worktrees, datos y /tmp): {0}"
                    ).format(real.name)
                )
        return fd
    except BaseException:
        os.close(fd)
        raise


class Visuales:
    def __init__(self, carpeta: Path, raices: Sequence[Path]) -> None:
        self.carpeta = carpeta
        self.raices = tuple(Path(r).resolve() for r in raices)

    def _permitida(self, real: Path) -> bool:
        return any(real == r or real.is_relative_to(r) for r in self.raices)

    def guardar(
        self, entrada: Any, cwd: Path | None = None, *, exigir_origen: bool = False
    ) -> dict[str, Any]:
        """Valida y guarda una copia; devuelve lo que ve la web (sin rutas del PC). Con
        `exigir_origen` (el servidor MCP), una imagen sin origen declarado ni generada por
        `imaginar` se rechaza: el usuario tiene que saber de dónde sale lo que juzga."""
        v = validar(entrada)
        if "url" in v:
            return ficha(v)
        if "recorrido" in v:
            from bandeja import recorrido

            return recorrido.guardar(self, v, cwd)
        real = self.fichero(v["ruta"], cwd)
        return self.guardar_fichero(
            real, v["titulo"], v["nota"], origen=v.get("origen"), exigir_origen=exigir_origen
        )

    def fichero(self, valor: Any, cwd: Path | None = None) -> Path:
        """La ruta real de un fichero que se puede enseñar: dentro de las carpetas permitidas (ya
        resueltos los enlaces), con extensión de visual, que existe y cabe. La usan también las
        referencias de `imaginar` y las imágenes de `preguntar`."""
        texto = _ruta(valor)
        ruta = Path(texto).expanduser()
        if not ruta.is_absolute():
            ruta = (cwd or Path.cwd()) / ruta
        try:
            real = ruta.resolve()  # sigue los enlaces: se juzga el destino real
        except (OSError, RuntimeError):
            raise VisualInvalido(i18n.t("no existe: {0}").format(texto)) from None
        # Antes que mirar si existe: de lo que está fuera de las carpetas, ni eso se cuenta.
        if not self._permitida(real):
            raise VisualInvalido(
                i18n.t(
                    "fuera de las carpetas permitidas (repos, worktrees, datos y /tmp): {0}"
                ).format(texto)
            )
        if not real.exists():
            raise VisualInvalido(i18n.t("no existe: {0}").format(texto))
        if _ext(real.name) not in TIPOS:
            raise VisualInvalido(i18n.t("extensión no permitida; vale: {0}").format(_PERMITIDAS))
        if not real.is_file():
            raise VisualInvalido(i18n.t("no es un fichero: {0}").format(texto))
        fd = _abrir(real, self.raices)  # enlace duro, intercambio o tubería: antes de copiar nada
        try:
            tamano = os.fstat(fd).st_size
        finally:
            os.close(fd)
        if tamano > TAMANO_MAX:
            raise VisualInvalido(
                i18n.t("el fichero supera {0} MB").format(TAMANO_MAX // (1024 * 1024))
            )
        if tamano == 0:
            raise VisualInvalido(i18n.t("fichero vacío"))
        return real

    def guardar_fichero(
        self,
        real: Path,
        titulo: str,
        nota: str,
        *,
        de_confianza: bool = False,
        origen: str | None = None,
        exigir_origen: bool = False,
        campo_origen: str = "origen",
        reutilizar: bool = False,
        generada_por: str | None = None,
    ) -> dict[str, Any]:
        """Copia al almacén un fichero ya validado (`fichero`) o que generó el propio núcleo (las
        imágenes de `imaginar`) y devuelve lo que ve la web. Salvo `de_confianza` (lo
        generó el núcleo, y puede estar fuera de las carpetas), al copiarlo se vuelve a comprobar
        que sigue dentro de las carpetas permitidas. Con `reutilizar`, una imagen que ya se
        enseñó conserva su id: así se sabe que es la misma y no sale dos veces en el Feed.
        `generada_por` es el modelo de una imagen que hizo otro motor (Codex)."""
        ext = _ext(real.name)
        if ext not in TIPOS:
            raise VisualInvalido(i18n.t("extensión no permitida; vale: {0}").format(_PERMITIDAS))
        modelo = None
        if TIPOS[ext][1] == "imagen":
            modelo = generada_por or _origen_generada(real)
        if modelo is not None:  # la hizo `imaginar`: manda eso, no lo que declare quien la enseña
            origen = ORIGEN_GENERADA
        elif exigir_origen and TIPOS[ext][1] == "imagen" and origen is None:
            raise VisualInvalido(
                i18n.t(
                    "falta `{0}`: «captura» (de un programa o web real) o «dibujo» (boceto o "
                    "render hecho con código)"
                ).format(campo_origen)
            )
        fd = _abrir(real, None if de_confianza else self.raices)
        try:
            tamano = os.fstat(fd).st_size
            if tamano > TAMANO_MAX:
                raise VisualInvalido(
                    i18n.t("el fichero supera {0} MB").format(TAMANO_MAX // (1024 * 1024))
                )
            self.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._hacer_sitio(tamano)
            vid = uuid.uuid4().hex
            destino = self.carpeta / f"{vid}.{ext}"
            self._copiar(fd, destino)
        finally:
            os.close(fd)
        tipo, clase = TIPOS[ext]
        if clase == "html":  # la copia, nunca el fichero de quien lo enseña
            destino.write_bytes(hoja.vestir(destino.read_bytes()))
        if reutilizar and (previa := self._ya_guardada(destino, origen)) is not None:
            destino.unlink(missing_ok=True)
            return previa
        meta: dict[str, Any] = {
            "id": vid,
            "clase": clase,
            "tipo": tipo,
            "titulo": titulo,
            "nota": nota,
            "nombre": "".join(c for c in real.name if c.isprintable())[:NOMBRE_MAX],
            "tamano": destino.stat().st_size,
            "huella": hashlib.sha256(destino.read_bytes()).hexdigest(),
            "fichero": destino.name,
            "creadoAt": _ahora(),
        }
        if clase == "imagen" and origen:
            meta["origen"] = origen
            if modelo:
                meta["modelo"] = modelo
        if clase == "pdf":
            meta["vista"] = self._vista_pdf(destino, vid)
        self._ruta_meta(vid).write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
        return self.publico(meta)

    def _ya_guardada(self, copia: Path, origen: str | None) -> dict[str, Any] | None:
        """El visual de las últimas 24 h con la misma imagen y el mismo origen que `copia`."""
        reciente = time.time() - EDAD_MIN_PURGA_S
        datos = copia.read_bytes()
        for f in self.carpeta.glob(f"*{copia.suffix}"):
            try:
                info = f.stat()
                if (
                    f == copia
                    or not _ID.match(f.stem)
                    or info.st_size != len(datos)
                    or info.st_mtime < reciente
                    or f.read_bytes() != datos
                ):
                    continue
                meta = json.loads(self._ruta_meta(f.stem).read_text("utf-8"))
                if meta.get("origen") != origen:
                    continue
                os.utime(f)  # vuelve a estar a la vista: la purga no se la lleva
                return self.publico(meta)
            except (OSError, ValueError):  # a medias o sin ficha: no sirve para reutilizar
                continue
        return None

    def anotar(self, vid: str, datos: dict[str, Any]) -> dict[str, Any]:
        """Suma datos a la ficha de un visual ya guardado y devuelve lo que ve la web."""
        ruta = self._ruta_meta(vid)
        meta = {**json.loads(ruta.read_text("utf-8")), **datos}
        ruta.write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
        return self.publico(meta)

    def _juntar_recorridos(self, grupos: dict[str, list[tuple[Path, int, float]]]) -> None:
        """Las capturas de portada de un recorrido se cuentan con él: la purga se las lleva o las
        deja juntas."""
        for clave in list(grupos):
            if clave not in grupos:
                continue
            try:
                meta = json.loads(self._ruta_meta(clave).read_text("utf-8"))
                capturas = meta["recorrido"]["capturas"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            for captura in capturas:
                if captura != clave:
                    grupos[clave] += grupos.pop(captura, [])

    def _hacer_sitio(self, necesario: int) -> None:
        """Si `necesario` no cabe en la cuota, borra los visuales más viejos, nunca los de
        las últimas 24 h. Si ni así cabe: «almacén lleno». Los restos `.parcial` de más de una hora
        (un run que murió copiando) se borran siempre."""
        ahora = time.time()
        grupos: dict[str, list[tuple[Path, int, float]]] = {}
        for f in self.carpeta.iterdir():
            try:
                info = f.stat()
            except OSError:  # otro servidor MCP lo acaba de borrar
                continue
            if not stat.S_ISREG(info.st_mode) or f.name in (PETICIONES, PETICIONES_LOCK):
                continue
            if f.name.endswith(".parcial") and ahora - info.st_mtime > PARCIAL_MAX_S:
                f.unlink(missing_ok=True)
                continue
            clave = f.name.split(".", 1)[0]
            grupos.setdefault(clave, []).append((f, info.st_size, info.st_mtime))
        ocupado = sum(t for g in grupos.values() for _, t, _ in g)
        if ocupado + necesario <= CUOTA_MAX:
            return
        self._juntar_recorridos(grupos)
        viejos = sorted(
            (min(m for _, _, m in g), clave)
            for clave, g in grupos.items()
            if ahora - max(m for _, _, m in g) > EDAD_MIN_PURGA_S
        )
        for _, clave in viejos:
            for f, tam, _ in grupos[clave]:
                f.unlink(missing_ok=True)
                ocupado -= tam
            if ocupado + necesario <= CUOTA_MAX:
                return
        raise VisualInvalido(i18n.t("el almacén de visuales está lleno: avisa al usuario"))

    def _copiar(self, origen: int, destino: Path) -> None:
        """Copia desde el descriptor ya comprobado (`_abrir`), con tope: si el fichero crece
        mientras se copia, no pasa de TAMANO_MAX."""
        parcial = destino.with_suffix(destino.suffix + ".parcial")
        total = 0
        try:
            fd = os.open(parcial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as g:
                while trozo := os.read(origen, 1024 * 1024):
                    total += len(trozo)
                    if total > TAMANO_MAX:
                        raise VisualInvalido(
                            i18n.t("el fichero supera {0} MB").format(TAMANO_MAX // (1024 * 1024))
                        )
                    g.write(trozo)
            parcial.rename(destino)
        finally:
            parcial.unlink(missing_ok=True)

    def _vista_pdf(self, pdf: Path, vid: str) -> bool:
        """La primera página en PNG: los móviles no pintan un PDF dentro de la página."""
        pdftoppm = shutil.which("pdftoppm")
        if pdftoppm is None:
            return False
        base = self.carpeta / f"{vid}.vista"
        try:
            subprocess.run(
                [
                    pdftoppm,
                    *("-png", "-f", "1", "-l", "1", "-singlefile"),
                    *("-scale-to", str(VISTA_ANCHO), str(pdf), str(base)),
                ],
                capture_output=True,
                timeout=VISTA_TIMEOUT_S,
                preexec_fn=_tope_pdftoppm,  # un PDF hostil no se come la RAM del PC
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            with contextlib.suppress(OSError):
                self._ruta_vista(vid).unlink(missing_ok=True)
            return False
        vista = self._ruta_vista(vid)
        if not vista.is_file():
            return False
        vista.chmod(0o600)  # como la copia: solo el usuario del núcleo
        return True

    def meta(self, vid: str) -> dict[str, Any]:
        """Los datos de un visual con su `ruta` absoluta; KeyError si no existe."""
        if not isinstance(vid, str) or not _ID.match(vid):
            raise KeyError(i18n.t("visual desconocido: {0}").format(vid))
        try:
            meta = json.loads(self._ruta_meta(vid).read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            raise KeyError(i18n.t("visual desconocido: {0}").format(vid)) from None
        ruta = self.carpeta / str(meta.get("fichero") or "")
        ext = _ext(ruta.name)
        if (
            ruta.parent != self.carpeta
            or ext not in TIPOS
            or not ruta.name.startswith(vid)
            or not ruta.is_file()
        ):
            raise KeyError(i18n.t("visual desconocido: {0}").format(vid))
        tipo, clase = TIPOS[ext]  # el tipo con que se sirve sale de la extensión, no del meta
        return {**self.publico(meta), "tipo": tipo, "clase": clase, "ruta": str(ruta)}

    def vista(self, vid: str) -> Path:
        """La vista previa (PNG) de un PDF; KeyError si no la hay."""
        if self.meta(vid)["clase"] != "pdf" or not self._ruta_vista(vid).is_file():
            raise KeyError(i18n.t("sin vista previa: {0}").format(vid))
        return self._ruta_vista(vid)

    def paginas(self, vid: str) -> dict[str, Any]:
        """Cuántas páginas tiene un PDF y lo que mide cada una (`[ancho, alto]` en puntos, ya
        girada), para que el visor les guarde el sitio; KeyError si no se puede leer."""
        meta = self.meta(vid)
        pdfinfo = shutil.which("pdfinfo")
        if meta["clase"] != "pdf" or pdfinfo is None:
            raise KeyError(i18n.t("sin páginas: {0}").format(vid))
        try:
            salida = subprocess.run(
                [pdfinfo, "-f", "1", "-l", str(PAGINAS_MAX), meta["ruta"]],
                capture_output=True,
                timeout=VISTA_TIMEOUT_S,
                preexec_fn=_tope_pdftoppm,
                check=True,
            ).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            raise KeyError(i18n.t("sin páginas: {0}").format(vid)) from None
        total = re.search(r"^Pages:\s+(\d+)", salida, re.MULTILINE)
        tamanos: dict[int, list[float]] = {}
        for n, dato, a, b in _TAMANO_PAGINA.findall(salida):
            if dato == "size" and b:
                tamanos[int(n)] = [float(a), float(b)]
            elif dato == "rot" and float(a) % 180 == 90 and int(n) in tamanos:
                tamanos[int(n)].reverse()
        lista = [t for _, t in sorted(tamanos.items()) if min(t) > 0]
        if total is None or not lista or len(lista) != len(tamanos):
            raise KeyError(i18n.t("sin páginas: {0}").format(vid))
        return {"total": int(total[1]), "paginas": lista}

    def pagina(self, vid: str, n: int) -> Path:
        """La página `n` (desde 1) de un PDF en JPEG. Se pinta la primera vez que se pide y se
        guarda junto al visual (se borra con él); KeyError si no existe."""
        meta = self.meta(vid)
        if meta["clase"] != "pdf" or not 1 <= n <= PAGINAS_MAX:
            raise KeyError(i18n.t("sin página {0}: {1}").format(n, vid))
        destino = self.carpeta / f"{vid}.p{n}.jpg"
        pdftoppm = shutil.which("pdftoppm")
        if destino.is_file():
            return destino
        if pdftoppm is None:
            raise KeyError(i18n.t("sin página {0}: {1}").format(n, vid))
        # Nombre propio por petición: dos a la vez no se pisan y nadie lee una a medias.
        base = self.carpeta / f"{vid}.p{n}-{uuid.uuid4().hex}"
        parcial = base.with_name(base.name + ".jpg")
        try:
            subprocess.run(
                [
                    pdftoppm,
                    # `-cropbox`: la página recortada, la misma que mide `pdfinfo`.
                    *("-jpeg", "-jpegopt", "quality=85", "-singlefile", "-cropbox"),
                    *("-f", str(n), "-l", str(n), "-scale-to", str(PAGINA_LADO)),
                    *(meta["ruta"], str(base)),
                ],
                capture_output=True,
                timeout=VISTA_TIMEOUT_S,
                preexec_fn=_tope_pdftoppm,
                check=True,
            )
            parcial.chmod(0o600)
            parcial.rename(destino)
        except (OSError, subprocess.SubprocessError):
            raise KeyError(i18n.t("sin página {0}: {1}").format(n, vid)) from None
        finally:
            parcial.unlink(missing_ok=True)
        return destino

    @contextlib.contextmanager
    def turno_de_peticiones(self) -> Iterator[None]:
        """Un solo servidor MCP a la vez comprueba y apunta una petición de nota: sin esto, dos
        sesiones a la vez pasarían del tope de 3 al día."""
        self.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.carpeta / PETICIONES_LOCK).open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)

    def peticiones(self) -> list[dict[str, Any]]:
        """Las notas que Claude ha pedido (`{at, sesion, motivo}`), para aplicar su tope."""
        try:
            lineas = (self.carpeta / PETICIONES).read_text("utf-8").splitlines()
        except OSError:
            return []
        out = []
        for linea in lineas[-200:]:
            with contextlib.suppress(json.JSONDecodeError):
                dato = json.loads(linea)
                if isinstance(dato, dict):
                    out.append(dato)
        return out

    def anotar_peticion(self, sesion: str, motivo: str) -> None:
        self.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        dato = {"at": _ahora(), "sesion": sesion, "motivo": motivo}
        with (self.carpeta / PETICIONES).open("a", encoding="utf-8") as f:
            f.write(json.dumps(dato, ensure_ascii=False) + "\n")

    def _ruta_meta(self, vid: str) -> Path:
        return self.carpeta / f"{vid}.meta.json"

    def _ruta_vista(self, vid: str) -> Path:
        return self.carpeta / f"{vid}.vista.png"

    def ficha(self, vid: str) -> dict[str, Any] | None:
        """La ficha pública de un visual, o None si ya no está."""
        try:
            return self.publico(self.meta(vid))
        except KeyError:
            return None

    @staticmethod
    def publico(meta: dict[str, Any]) -> dict[str, Any]:
        """Lo que ve la web: sin la ruta del PC."""
        claves = (
            *("id", "clase", "tipo", "titulo", "nota", "nombre", "tamano", "vista"),
            *("origen", "modelo", "recorrido", "huella"),
        )
        return {k: meta[k] for k in claves if k in meta}


def desde_entorno() -> Visuales:
    """El almacén del servidor MCP, con lo que le pasa el runner (`entorno`). Sin entorno (lanzado
    a mano), solo /tmp."""
    carpeta = Path(os.environ.get(ENV_DIR) or CARPETA_POR_DEFECTO)
    raices: list[Path] = [Path("/tmp")]
    with contextlib.suppress(json.JSONDecodeError, TypeError):
        lista = json.loads(os.environ.get(ENV_RAICES) or "null")
        if isinstance(lista, list) and all(isinstance(r, str) and r for r in lista):
            raices = [Path(r) for r in lista]
    return Visuales(carpeta, raices)


def entorno(cfg: Config, data: Path, repo: Path | None) -> dict[str, str]:
    """Variables del servidor MCP de un run: dónde guardar y de qué carpetas puede copiar (las
    mismas en las que la bandeja puede escribir)."""
    from bandeja.permisos import carpetas_escribibles  # aquí: el servidor MCP no lo necesita

    # `/tmp` entero se puede leer (capturas, imágenes del generador) aunque solo el scratch sea
    # escribible: copiar una imagen al almacén no escribe fuera de él
    raices = [str(p) for p in (*carpetas_escribibles(cfg, data, repo), Path("/tmp"))]
    return {ENV_DIR: str(cfg.visuales), ENV_RAICES: json.dumps(raices, ensure_ascii=False)}
