"""La herramienta MCP `publicar_web`: preparar la receta y mirar cómo va. **No publica ni aprueba**:
eso lo hace la persona en la app. Sí puede quitar: retirar una privada y borrar la clave."""

from __future__ import annotations

from typing import Any, ClassVar

from bandeja import demos_mcp, i18n, publicar

HERRAMIENTA = "publicar_web"
NOMBRE_COMPLETO = f"mcp__bandeja__{HERRAMIENTA}"
ACCIONES = ("estado", "preparar", "retirar_web", "quitar_clave")

DESCRIPCION = (
    "La publicación de la web de un proyecto. `accion`: `estado`; `retirar_web` (cierra el enlace "
    "de una web privada; las copias se guardan) y `quitar_clave` (borra la clave de Cloudflare "
    "del equipo), solo si la persona lo pide; o `preparar`, que guarda la receta: "
    "`destino` ({tipo: privada} | {tipo: carpeta, ruta, url} | {tipo: servidor, servidor, ruta, "
    "url} | {tipo: cloudflare, proyecto, cuenta, url} (Pages) | {tipo: workers, proyecto, cuenta, "
    "url} (un Worker que ya existe y es solo una web; `proyecto` es su `name`, y si su "
    "configuración de wrangler trae `html_handling` o `not_found_handling`, ponlos también o se "
    "pierden)), `carpeta` (la que sale, dentro del "
    "proyecto y ya lista: la app no construye nada; si la web se construye, hazlo tú antes, cada "
    "vez que cambie). `privada` es lo normal si la web no tiene ya dónde estar: queda en "
    "`/w/<proyecto>/` de su Scroll Builder, solo la ve ella y con el ordenador apagado no se abre; "
    "los demás destinos son webs estáticas que ya tienen dónde estar. En una privada cada página "
    "va entera y no carga nada de fuera: letras y librerías van en la carpeta, no en un CDN "
    "(tampoco "
    "funcionan `fetch` a ficheros suyos, `import` entre módulos ni formularios). No "
    "publica: la persona pulsa en la app. No publiques por otra vía ni le pidas la clave: la pega "
    "ella en la app."
)

ESQUEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "accion": {"type": "string", "enum": list(ACCIONES)},
        "proyecto": {
            "type": "string",
            "description": i18n.t("Id del proyecto. Sin él, el de esta conversación."),
        },
        "destino": {"type": "object"},
        "carpeta": {"type": "string", "maxLength": 300},
    },
    "required": ["accion"],
}


def _resumen(f: dict[str, Any]) -> str:
    if not f["receta"]:
        return i18n.t("{0}: sin preparar.").format(f["nombre"])
    lineas = [i18n.t("{0}: receta {1}").format(f["nombre"], f["receta"])]
    privada = publicar.es_privada(f["receta"]["destino"])
    lineas.append(
        i18n.t("Privada: la persona crea su enlace en la app y se abre en /w/{0}/.").format(f["id"])
        if privada
        else i18n.t("Aprobada: la persona puede publicar en la app.")
        if f["aprobada"]
        else i18n.t("Falta que la persona la apruebe en la app (solo la primera vez).")
    )
    if f["vista"] and f["vista"]["bloqueos"]:
        lineas.append(i18n.t("No saldrá: {0}").format("; ".join(f["vista"]["bloqueos"][:5])))
    if f["fallo"]:
        lineas.append(i18n.t("Problema: {0}").format(f["fallo"]))
    return "\n".join(lineas)


class Herramienta:
    definiciones: ClassVar[list[dict[str, Any]]] = [
        {"name": HERRAMIENTA, "description": i18n.t(DESCRIPCION), "inputSchema": ESQUEMA}
    ]

    def llamar(self, nombre: str, argumentos: Any) -> dict[str, Any] | None:
        if nombre != HERRAMIENTA:
            return None
        try:
            texto, error = self._hacer(argumentos if isinstance(argumentos, dict) else {}), False
        except (ValueError, KeyError, publicar.ErrorPublicar, OSError) as exc:
            texto, error = f"{HERRAMIENTA}: {exc.args[0] if exc.args else exc}", True
        return {"content": [{"type": "text", "text": texto}], "isError": error}

    @staticmethod
    def _hacer(args: dict[str, Any]) -> str:
        n = demos_mcp._nucleo()
        if n is None:
            raise ValueError(i18n.t("la bandeja no está disponible desde aquí"))
        accion = args.get("accion")
        if accion not in ACCIONES:
            raise ValueError(i18n.t("`accion` es una de: {0}").format(", ".join(ACCIONES)))
        p = publicar.Publicaciones(n.store, n.cfg)
        pid = demos_mcp._proyecto(n, args)
        if accion == "estado":
            return _resumen(p.estado(pid))
        if accion == "retirar_web":
            p.retirar_web(pid)
            return i18n.t("Web retirada: su enlace ya no se abre. Las copias se guardan.")
        if accion == "quitar_clave":
            p.poner_clave(pid, None)
            return i18n.t("Clave borrada de este equipo. Para anularla, revócala en Cloudflare.")
        campos = ("destino", "carpeta")
        return _resumen(p.preparar(pid, {k: args[k] for k in campos if args.get(k) is not None}))


HERRAMIENTAS = Herramienta()
