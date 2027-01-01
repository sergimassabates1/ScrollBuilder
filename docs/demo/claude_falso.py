#!/usr/bin/env python3
"""El `claude` de la demo: habla `stream-json` como Claude Code y cuenta respuestas de ejemplo.

Solo lo usa `servidor.py`, que lo pone en el PATH como `claude`. Lo demás de la demo es la bandeja
de verdad. No llama a ningún modelo ni gasta cuota.
"""

from __future__ import annotations

import json
import os
import sys
import time

SESION = next(
    (sys.argv[i + 1] for i, a in enumerate(sys.argv[:-1]) if a in ("--session-id", "--resume")), "?"
)
USO = {"five_hour": 0.24, "seven_day": 0.41}
DURACION = {"duration_ms": 48000}
# `servidor.py` siembra la historia sin esperas y deja las pausas para lo que se graba.
RITMO = float(os.environ.get("DEMO_RITMO", "1"))

# `servidor.py` pone el idioma de la grabación: la demo se graba entera en inglés y en español.
IDIOMA = os.environ.get("DEMO_IDIOMA", "en")


def _pregunta(question: str, header: str, opciones: list[tuple[str, str]]) -> dict:
    ops = [{"label": a, "description": b} for a, b in opciones]
    q = {"question": question, "header": header, "multiSelect": False, "options": ops}
    return {"questions": [q]}


# Lo que se pide y lo que Claude contesta, en cada idioma. La primera palabra de cada par de
# `piden` es la que reconoce la petición.
TEXTOS: dict = {
    "en": {
        "portada": _pregunta(
            "Which home page should I ship?",
            "Home page",
            [
                ("Big photo (Recommended)", "One image and one button"),
                ("Product grid", "Six products in view"),
            ],
        ),
        "articulo": _pregunta(
            "When do I publish the January post?",
            "Publishing",
            [
                ("Monday at 9 (Recommended)", "When most people read"),
                ("Today", "Goes out after review"),
            ],
        ),
        "iconos": _pregunta(
            "Which app icon do we keep?",
            "App icon",
            [
                ("Rounded (Recommended)", "Reads well when small"),
                ("Flat square", "Closer to the old one"),
            ],
        ),
        "dos_versiones": "Both versions are ready and pass the tests. Your call.",
        "borrador": "The draft is ready: 900 words, with title and summary.",
        "dos_iconos": "I drew two icons and checked them at every size.",
        "hecho_portada": "Done: going with the **big photo**. Publishing it now.",
        "hecho_articulo": "Great: scheduled for **Monday at 9**.",
        "oscuro_1": "On it. Checking the app colours first.\n\n",
        "oscuro_2": "Colours are already variables, so a second palette is enough:\n\n"
        "- Follows the phone setting\n- Can be changed in **Settings**\n"
        "- Text contrast passes AA\n\n",
        "oscuro_3": "All 31 tests pass. It is on the `dark-mode` branch.",
        "oscuro_fin": "Dark mode ready.",
        "pruebas": "All 14 cart tests pass. I fixed the tax rounding that broke one.",
        "fotos": "I compressed the 64 product photos: from 38 MB to 9 MB, same resolution.",
        "boletin": "Three ideas for the January newsletter:\n\n1. Best sellers of the year\n"
        "2. How to care for each material\n3. A look at the spring collection",
        "hecho": "Done. All checked, no errors.",
        "titulo_oscuro": "Dark mode",
        "sin_titulo": "Untitled",
    },
    "es": {
        "portada": _pregunta(
            "¿Qué portada dejo en la tienda?",
            "Portada",
            [
                ("Foto grande (Recomendada)", "Una imagen y un botón"),
                ("Rejilla de productos", "Seis productos a la vista"),
            ],
        ),
        "articulo": _pregunta(
            "¿Cuándo publico el artículo de enero?",
            "Publicación",
            [
                ("El lunes a las 9 (Recomendada)", "Cuando más se lee"),
                ("Hoy mismo", "Sale tras la revisión"),
            ],
        ),
        "iconos": _pregunta(
            "¿Qué icono dejamos en la app?",
            "Icono",
            [
                ("Redondeado (Recomendada)", "Se lee bien en pequeño"),
                ("Cuadrado plano", "Más parecido al anterior"),
            ],
        ),
        "dos_versiones": "Las dos versiones están listas y pasan las pruebas. Tú eliges.",
        "borrador": "El borrador está listo: 900 palabras, con título y resumen.",
        "dos_iconos": "He dibujado dos iconos y los he revisado en todos los tamaños.",
        "hecho_portada": "Hecho: dejo la **foto grande**. La publico ahora.",
        "hecho_articulo": "Perfecto: programado para el **lunes a las 9**.",
        "oscuro_1": "Voy. Miro primero los colores de la app.\n\n",
        "oscuro_2": "Los colores ya son variables, así que basta con una segunda paleta:\n\n"
        "- Sigue el ajuste del teléfono\n- Se puede cambiar desde **Ajustes**\n"
        "- El contraste del texto cumple AA\n\n",
        "oscuro_3": "Las 31 pruebas pasan. Queda en la rama `modo-oscuro`.",
        "oscuro_fin": "Modo oscuro listo.",
        "pruebas": "Las 14 pruebas del carrito pasan. Arreglé el redondeo del IVA.",
        "fotos": "Comprimí las 64 fotos de producto: de 38 MB a 9 MB, con la misma resolución.",
        "boletin": "Tres ideas para el boletín de enero:\n\n1. Lo más vendido del año\n"
        "2. Cómo cuidar cada material\n3. Adelanto de la colección de primavera",
        "hecho": "Hecho. Todo revisado y sin errores.",
        "titulo_oscuro": "Modo oscuro",
        "sin_titulo": "Sin título",
    },
}
T = TEXTOS[IDIOMA]


def emitir(obj: dict) -> None:
    print(json.dumps({**obj, "session_id": SESION}), flush=True)


def pausa(s: float) -> None:
    time.sleep(s * RITMO)


def escribir(texto: str, ritmo: float = 0.04) -> None:
    palabras = texto.split(" ")
    for i, p in enumerate(palabras):
        delta = p if i == len(palabras) - 1 else p + " "
        emitir(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": delta},
                },
            }
        )
        pausa(ritmo)


def herramienta(n: str, nombre: str, entrada: dict, salida: str, tarda: float = 0.3) -> None:
    emitir(
        {
            "type": "assistant",
            "parent_tool_use_id": None,
            "message": {
                "content": [{"type": "tool_use", "id": n, "name": nombre, "input": entrada}]
            },
        }
    )
    pausa(tarda)
    emitir(
        {
            "type": "user",
            "parent_tool_use_id": None,
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": n,
                        "content": [{"type": "text", "text": salida}],
                        "is_error": False,
                    }
                ],
            },
        }
    )


def turno(prompt: str) -> str:
    """El guion de cada petición de la demo. Devuelve el texto final del turno."""
    p = prompt.lower()

    def es(*claves: str) -> bool:
        return any(c in p for c in claves)

    # Las respuestas que llegan desde el Feed («<cabecera>: <opción>»).
    if es("home page: ", "portada: "):
        pausa(0.4)
        escribir(T["hecho_portada"] + "\n\n")
        herramienta("t2", "Bash", {"command": "npm test"}, "14 passed", 600)
        return T["hecho"]
    if es("publishing: ", "publicación: "):
        pausa(0.4)
        escribir(T["hecho_articulo"] + "\n\n")
        herramienta("b1", "Edit", {"file_path": "january.md"}, "ok", 600)
        return T["hecho"]
    for pista, texto, pregunta in (
        (("new home page", "portada nueva"), "dos_versiones", "portada"),
        (("january post", "artículo de enero"), "borrador", "articulo"),
        (("app icon", "icono"), "dos_iconos", "iconos"),
    ):
        if es(*pista):
            escribir(T[texto])
            herramienta(f"q-{pregunta}", "mcp__bandeja__preguntar", T[pregunta], "ok")
            return ""
    if es("dark mode", "modo oscuro"):
        pausa(0.3)
        escribir(T["oscuro_1"], 0.08)
        herramienta("a1", "Read", {"file_path": "src/theme.css"}, "42", 1.2)
        herramienta("a2", "Edit", {"file_path": "src/theme.css"}, "ok", 1.2)
        escribir(T["oscuro_2"], 0.08)
        herramienta("a3", "Bash", {"command": "npm test"}, "31 passed", 1.2)
        escribir(T["oscuro_3"], 0.08)
        return T["oscuro_fin"]
    for pista, texto in (
        (("cart tests", "pruebas del carrito"), "pruebas"),
        (("product photos", "fotos de producto"), "fotos"),
        (("newsletter", "boletín"), "boletin"),
    ):
        if es(*pista):
            escribir(T[texto])
            return T[texto]
    escribir(T["hecho"])
    return T["hecho"]


def titulo(pedido: str) -> str:
    """El título que la bandeja pide a un modelo pequeño para cada conversación nueva."""
    p = pedido.lower()
    oscuro = "dark mode" in p or "modo oscuro" in p
    return T["titulo_oscuro" if oscuro else "sin_titulo"]


def atender(linea: str) -> None:
    m = json.loads(linea)
    c = (m.get("message") or {}).get("content")
    if isinstance(c, list):
        c = "".join(str(b.get("text") or "") for b in c if isinstance(b, dict))
    texto = str(c or "")
    emitir({"type": "system", "subtype": "init", "model": "claude-sonnet-5-6"})
    emitir(
        {
            "type": "user",
            "message": {"role": "user", "content": texto},
            "parent_tool_use_id": None,
            "uuid": m.get("uuid"),
            "isReplay": True,
        }
    )
    emitir(
        {
            "type": "rate_limit_event",
            "rate_limit_info": {
                "status": "allowed",
                "rateLimitType": "five_hour",
                "unifiedWindows": {
                    k: {
                        "utilization": u,
                        "resetsAt": int(time.time()) + (8100 if k == "five_hour" else 3 * 86400),
                    }
                    for k, u in USO.items()
                },
            },
        }
    )
    final = turno(texto.strip())
    emitir({"type": "result", "subtype": "success", "is_error": False, "result": final, **DURACION})


if "--input-format" in sys.argv:
    for linea in sys.stdin:
        if linea.strip():
            atender(linea)
else:  # sondeos y títulos: una respuesta corta
    t = titulo(sys.stdin.read())
    emitir({"type": "result", "subtype": "success", "is_error": False, "result": t})
