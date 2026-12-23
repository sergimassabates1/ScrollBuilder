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

PREGUNTA_PORTADA = {
    "questions": [
        {
            "question": "¿Qué portada dejo en la tienda?",
            "header": "Portada",
            "multiSelect": False,
            "options": [
                {"label": "Foto grande (Recomendada)", "description": "Una imagen y un botón"},
                {"label": "Rejilla de productos", "description": "Seis productos a la vista"},
            ],
        }
    ]
}
PREGUNTA_BLOG = {
    "questions": [
        {
            "question": "¿Cuándo publico el artículo de enero?",
            "header": "Publicación",
            "multiSelect": False,
            "options": [
                {"label": "El lunes a las 9 (Recomendada)", "description": "Cuando más se lee"},
                {"label": "Hoy mismo", "description": "Sale en cuanto pase la revisión"},
            ],
        }
    ]
}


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
    if "portada nueva" in p:
        escribir("He preparado las dos versiones y las dos pasan las pruebas. Falta elegir.")
        herramienta("q1", "mcp__bandeja__preguntar", PREGUNTA_PORTADA, "Pregunta enviada.")
        return ""
    if "artículo de enero" in p:
        escribir("El borrador está listo: 900 palabras, con título y resumen.")
        herramienta("q2", "mcp__bandeja__preguntar", PREGUNTA_BLOG, "Pregunta enviada.")
        return ""
    if "portada: " in p:
        pausa(0.5)
        escribir("Hecho: dejo la **foto grande**. La pongo en la tienda y repaso el móvil.\n\n")
        herramienta("t1", "Edit", {"file_path": "portada.html"}, "ok", 0.9)
        herramienta("t2", "Bash", {"command": "npm test"}, "14 passed", 40)
        return "Portada publicada."
    if "publicación: " in p:
        pausa(0.4)
        escribir("Perfecto: lo programo para el **lunes a las 9** y preparo el aviso.\n\n")
        herramienta("b1", "Edit", {"file_path": "enero.md"}, "ok", 40)
        return "Programado."
    if "modo oscuro" in p:
        pausa(0.2)
        escribir("Voy. Miro primero los colores de la app.\n\n", 0.025)
        herramienta("a1", "Read", {"file_path": "src/theme.css"}, "42 líneas", 0.2)
        herramienta("a2", "Edit", {"file_path": "src/theme.css"}, "ok", 0.2)
        escribir(
            "Los colores ya son variables, así que basta con una segunda paleta:\n\n"
            "- Sigue el ajuste del teléfono\n"
            "- Se puede cambiar desde **Ajustes**\n"
            "- El contraste del texto cumple AA\n\n",
            0.022,
        )
        herramienta("a3", "Bash", {"command": "npm test"}, "31 passed", 0.3)
        escribir("Las 31 pruebas pasan. Queda en la rama `modo-oscuro`.", 0.022)
        return "Modo oscuro listo."
    if "pasar las pruebas" in p:
        herramienta("p1", "Bash", {"command": "npm test"}, "14 passed")
        escribir(
            "Las 14 pruebas del carrito pasan. Arreglé el redondeo del IVA, que fallaba en una."
        )
        return "Pruebas en verde."
    if "comprime las fotos" in p:
        herramienta("f1", "Bash", {"command": "npm run imagenes"}, "64 imágenes")
        escribir(
            "Comprimí las 64 fotos de producto:\n\n- De 38 MB a 9 MB en total\n"
            "- Misma resolución, en formato WebP\n- La tienda carga bastante antes en el móvil\n\n"
            "Los originales siguen en `fotos/originales`, por si quieres volver atrás."
        )
        return "Fotos comprimidas."
    if "boletín" in p:
        escribir(
            "Tres ideas para el boletín de enero:\n\n1. Lo más vendido del año\n"
            "2. Cómo cuidar cada material\n3. Adelanto de la colección de primavera"
        )
        return "Tres ideas."
    if "formulario" in p or "galería" in p:
        escribir("Estoy en ello: reviso el código y preparo el cambio.\n\n")
        herramienta("w1", "Read", {"file_path": "src/form.js"}, "120 líneas")
        herramienta("w2", "Bash", {"command": "npm test"}, "en marcha", 600)
        return "Listo."
    escribir("Hecho. Todo revisado y sin errores.")
    return "Hecho."


def titulo(pedido: str) -> str:
    """El título que la bandeja pide a un modelo pequeño para cada conversación nueva."""
    p = pedido.lower()
    for clave, t in (
        ("formulario", "Formulario de pedidos"),
        ("galería", "Galería de fotos"),
        ("modo oscuro", "Modo oscuro"),
    ):
        if clave in p:
            return t
    return "Sin título"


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
