"""La herramienta MCP `demo_proyecto`: preparar, encender y apagar la demo de un proyecto.

`preparar` guarda la receta y nada más: un comando nuevo no corre hasta que el usuario lo ve y pulsa
«Activar» (ver `demos.py`). Una vez aprobado, `encender` y `apagar` van solos."""

from __future__ import annotations

import os
from typing import Any, ClassVar

from bandeja import demos
from bandeja.extensiones import Nucleo

HERRAMIENTA = "demo_proyecto"
NOMBRE_COMPLETO = f"mcp__bandeja__{HERRAMIENTA}"
ACCIONES = ("estado", "preparar", "encender", "apagar")
ESPERA_S = 20.0  # mientras, las demás herramientas de la conversación esperan

DESCRIPCION = (
    "La demo de un proyecto del usuario, la misma que enciende en Demos. `accion`: `estado` (dónde "
    "corre, si está encendida y su dirección); `preparar` (guarda cómo se enciende; los campos "
    "dependen del sitio que eligió el usuario, que tú no cambias: en `local`, `comando` y "
    "`puerto`; en `servidor`, `comando`, `puerto`, `carpeta` en el servidor y `url`; en `externo`, "
    "solo `url`); `encender` (`horas`, 1 a 24; se apaga sola al vencer) y `apagar`. El comando se "
    "queda en primer plano, escucha en el puerto dado (también lo recibe en `PORT`) y corre en la "
    "carpeta del proyecto; en `local`, que escuche solo en 127.0.0.1. "
    "La primera vez, o si lo cambias, el usuario tiene que verlo y pulsar "
    "«Activar»: no busques otra forma de ejecutarlo, díselo. No dejes tú un servidor de fondo: usa "
    "esto."
)

ESQUEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "accion": {"type": "string", "enum": list(ACCIONES)},
        "proyecto": {
            "type": "string",
            "description": "Id del proyecto. Sin él, el de esta conversación.",
        },
        "comando": {"type": "string", "maxLength": demos.COMANDO_MAX},
        "puerto": {"type": "integer", "minimum": 1024, "maximum": 65535},
        "carpeta": {"type": "string", "maxLength": 300},
        "url": {"type": "string", "maxLength": demos.URL_MAX},
        "horas": {"type": "integer", "minimum": 1, "maximum": demos.HORAS_MAX},
    },
    "required": ["accion"],
}


def _nucleo() -> Nucleo | None:
    from bandeja import mcp_bandeja

    return mcp_bandeja._nucleo()


def _proyecto(n: Nucleo, args: dict[str, Any]) -> str:
    if args.get("proyecto"):
        return str(args["proyecto"])
    sesion = n.store.get("sessions", os.environ.get("BANDEJA_SESION") or "")
    pid = str(sesion["data"].get("scope") or "") if sesion else ""
    if not pid:
        raise ValueError(f"di qué `proyecto`: {', '.join(n.cfg.scopes)}")
    return pid


def _resumen(f: dict[str, Any]) -> str:
    lineas = [f"Demo de {f['nombre']} ({f['id']}): {f['estado']}. Corre en: {f['sitio']}."]
    if f.get("url"):
        lineas.append(f"Dirección: {f['url']}")
    if f.get("until"):
        lineas.append(f"Se apaga sola: {f['until']}")
    if f.get("receta"):
        lineas.append(f"Receta: {f['receta']}")
        if f["sitio"] != "externo" and not f.get("aprobada"):
            lineas.append(
                "Falta que el usuario la vea y pulse «Activar» en Demos (solo esta primera vez)."
            )
    if f.get("nota"):
        lineas.append(str(f["nota"]))
    if f.get("fallo"):
        lineas.append(f"Problema: {f['fallo']}")
    if f.get("log"):
        lineas.append(f"Últimas líneas de su salida:\n{f['log']}")
    return "\n".join(lineas)


class Herramienta:
    definiciones: ClassVar[list[dict[str, Any]]] = [
        {"name": HERRAMIENTA, "description": DESCRIPCION, "inputSchema": ESQUEMA}
    ]

    def llamar(self, nombre: str, argumentos: Any) -> dict[str, Any] | None:
        if nombre != HERRAMIENTA:
            return None
        try:
            texto, error = self._hacer(argumentos if isinstance(argumentos, dict) else {}), False
        except (ValueError, KeyError, demos.ErrorDemo, OSError) as exc:
            texto, error = f"demo_proyecto: {exc.args[0] if exc.args else exc}", True
        return {"content": [{"type": "text", "text": texto}], "isError": error}

    @staticmethod
    def _hacer(args: dict[str, Any]) -> str:
        n = _nucleo()
        if n is None:
            raise ValueError("la bandeja no está disponible desde aquí")
        accion = args.get("accion")
        if accion not in ACCIONES:
            raise ValueError(f"`accion` es una de: {', '.join(ACCIONES)}")
        d = demos.de(n)
        pid = _proyecto(n, args)
        fila = d.estado(pid)
        if accion == "estado":
            return _resumen(fila)
        if fila.get("propia"):
            raise ValueError(
                "esta demo tiene su propia puerta e invitaciones: usa la herramienta `demo`"
            )
        if accion == "preparar":
            campos = ("comando", "puerto", "carpeta", "url")
            return "Guardada.\n" + _resumen(
                d.guardar_receta(pid, {k: args[k] for k in campos if args.get(k) is not None})
            )
        if accion == "apagar":
            return _resumen(d.apagar(pid))
        d.encender(pid, horas=args.get("horas"))
        return _resumen(d.esperar(pid, ESPERA_S))


HERRAMIENTAS = Herramienta()
