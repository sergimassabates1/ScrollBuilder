"""La herramienta MCP `cola`: dejar un commit para publicar, revisarlo y ver cómo va. Quién es el
autor y quién el revisor sale de la conversación (`BANDEJA_SESSION`), no de lo que diga el modelo.
**No enciende la cola**: eso lo hace la persona en la app."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from bandeja import i18n

HERRAMIENTA = "cola"
NOMBRE_COMPLETO = f"mcp__bandeja__{HERRAMIENTA}"
ACCIONES = ("pedir", "revisar", "estado", "avisos")

DEFINICION: dict[str, Any] = {
    "name": HERRAMIENTA,
    "description": (
        "La cola de publicación del proyecto. Con la cola encendida no subas ramas, no abras PR y "
        "no escribas en `main`: haz commit en tu worktree y llama a `pedir` con su `carpeta`. La "
        "cola lo prueba en este equipo, lo instala y lo guarda en `main`. La batería completa la "
        "pasa ella: ni antes de `pedir` ni al revisar se corre entera, solo los tests de lo que "
        "toca el cambio. `revisar`: la revisión independiente de un commit exacto (`sha` completo, "
        "`aprueba`, `nota`); la hace otra conversación, nadie aprueba lo suyo. `estado`: qué "
        "espera, qué entró y qué se apartó. "
        "`avisos`: enciende o apaga los recordatorios del Feed cuando algo se aparta o "
        "tarda (`activo`)."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "accion": {"type": "string", "enum": list(ACCIONES)},
            "proyecto": {"type": "string"},
            "carpeta": {"type": "string", "description": "Tu worktree, con el commit hecho."},
            "titulo": {"type": "string", "maxLength": 200},
            "tarea": {"type": "string", "maxLength": 40},
            "sha": {"type": "string"},
            "aprueba": {"type": "boolean"},
            "nota": {"type": "string", "maxLength": 600},
            "activo": {"type": "boolean"},
        },
        "required": ["accion"],
    },
}


def disponibles() -> list[dict[str, Any]]:
    """Solo se ofrece si la persona ha encendido la cola en algún proyecto."""
    from bandeja import cola, mcp_bandeja

    n = mcp_bandeja._nucleo()
    if n is None or not (cola.carpeta_cola(n.cfg) / "cola.db").is_file():
        return []
    if not cola.Cola(n.cfg, n.store).encendidos():
        return []
    return [DEFINICION]


def llamar(argumentos: Any) -> dict[str, Any]:
    from bandeja import cola

    args = argumentos if isinstance(argumentos, dict) else {}
    try:
        texto, error = _hacer(args), False
    except (ValueError, KeyError, cola.ErrorCola, OSError) as exc:
        texto, error = f"{HERRAMIENTA}: {exc.args[0] if exc.args else exc}", True
    return {"content": [{"type": "text", "text": texto}], "isError": error}


def _hacer(args: dict[str, Any]) -> str:
    from bandeja import cola, mcp_bandeja

    n = mcp_bandeja._nucleo()
    if n is None:
        raise ValueError(i18n.t("la bandeja no está disponible desde aquí"))
    accion = args.get("accion")
    if accion not in ACCIONES:
        raise ValueError(i18n.t("`accion` es una de: {0}").format(", ".join(ACCIONES)))
    c = cola.Cola(n.cfg, n.store)
    # La pone el runner en este servidor: el modelo no la elige.
    sesion = os.environ.get(mcp_bandeja.ENV_SESION) or ""
    doc = n.store.get("sessions", sesion) if sesion else None
    pid = str(args.get("proyecto") or (doc["data"].get("scope") if doc else "") or "")
    if not pid:
        raise ValueError(i18n.t("di qué `proyecto`: {0}").format(", ".join(n.cfg.scopes)))
    if accion == "pedir":
        hecho = c.pedir(
            pid,
            Path(str(args.get("carpeta") or "")).expanduser().resolve(),
            sesion,
            str(args.get("titulo") or ""),
            str(args.get("tarea") or ""),
        )
        texto = i18n.t("En la cola: {0} ({1}).").format(hecho["sha"], hecho["titulo"])
        if c.ajustes(pid)["revision"]:
            texto += " " + i18n.t("Falta que otra conversación lo revise con `revisar`.")
        return texto
    if accion == "revisar":
        if not sesion:
            raise ValueError(i18n.t("sin conversación no se sabe quién revisa"))
        aprueba = args.get("aprueba")
        if not isinstance(aprueba, bool):
            raise ValueError(i18n.t("falta `aprueba` (true o false)"))
        sha, nota = str(args.get("sha") or ""), str(args.get("nota") or "")
        return c.revisar(pid, sha, sesion, aprueba, nota)
    if accion == "avisos":
        activo = args.get("activo")
        if not isinstance(activo, bool):
            raise ValueError(i18n.t("falta `activo` (true o false)"))
        c.poner(pid, avisos=activo)
        return i18n.t("Avisos de la cola: {0}.").format(
            i18n.t("encendidos") if activo else i18n.t("apagados")
        )
    e = c.estado(pid)
    si, no = i18n.t("la cola está encendida"), i18n.t("la cola está apagada")
    lineas = [si if e["encendida"] else no]
    if e["aviso"]:
        lineas.append(e["aviso"])
    for x in e["cambios"]:
        lineas.append(f"{x['sha']} · {x['estado']} · {x['titulo']} {x['motivo']}".rstrip())
    return "\n".join(lineas)
