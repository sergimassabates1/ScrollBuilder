"""Servidor MCP de la bandeja: `python -m bandeja.mcp_bandeja`.

Habla MCP (JSON-RPC 2.0, un mensaje por línea) por stdio y ofrece estas herramientas:
- `preguntar`, que sustituye a `AskUserQuestion` en `claude -p`. No espera la respuesta del
  usuario: valida la pregunta y contesta al momento pidiendo al modelo que termine su turno. La
  tarjeta con botones la pinta la web a partir de la llamada (`hilo.py`), y la respuesta vuelve
  como el siguiente mensaje de la conversación. Acepta una imagen por opción y un adjunto por
  pregunta: se copian al almacén de visuales y la respuesta lleva su id. Una extensión puede
  rechazar la pregunta si es una repetición (`Extension.antes_de_preguntar`).
- `pedir_permiso`: la sesión pide UNA regla de permiso estrecha cuando una acción le
  está bloqueada. Valida la regla (nada sin acotar, nada que una `deny` cubra) y, como `preguntar`,
  deja la petición como tarjeta con botones y pide terminar el turno (`pedir_permiso.py`).
- `bloqueo_pc`: lo que solo el usuario puede hacer sentado en su PC (un `sudo`, iniciar sesión,
  una clave de su máquina) y frena un PR o una tarea. Sale como tarjeta «Acción en tu PC»
  con «Hecho» y «Ahora no», y pide terminar el turno si lo demás depende de ello (`bloqueo_pc.py`).
- `mostrar`, que copia una imagen, un vídeo, un PDF o un HTML al almacén de visuales
  (o acepta una URL) para que el usuario lo vea como tarjeta en el chat (`visuales.py`). Con
  `pedir_nota`, pide al usuario que lo valore si una extensión lo permite
  (`Extension.puede_pedir_nota`).
- `crear_proyecto`: un proyecto nuevo con su primera conversación, cuando el usuario lo pide
  (`proyecto_nuevo/desde_chat.py`). La hace la bandeja; aquí se pide y se espera.
- `quitar_proyecto`: quitar un proyecto o recuperarlo (`proyecto_nuevo/quitar_chat.py`). Deja
  siempre una tarjeta con botones, y la bandeja lo hace cuando el usuario pulsa.
- `feed`, `ensenar` y `crear_tarea`: usar Scroll Builder hablando, en cualquier chat que lleve el
  usuario (`plataforma_mcp.py`).
- `imaginar`, solo si una extensión aporta un proveedor de la capacidad `imagen`: genera
  imágenes concepto y las deja como tarjetas, igual que `mostrar` (`imaginar.py`).

Sin dependencias: el protocolo mínimo (initialize, tools/list, tools/call, ping) cabe en unas
líneas y evita añadir el SDK `mcp` a un proyecto que no lo necesita. Por stdout solo sale
protocolo.

Este servidor es otro proceso (lo lanza `claude`). Para los ganchos de las extensiones carga la
misma config que la bandeja (`BANDEJA_CONFIG`, que el runner escribe) y su registro; sin ella,
no hay extensiones y todo funciona sin ganchos.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any, TextIO

from bandeja import (
    bloqueo_pc,
    cola_mcp,
    i18n,
    imaginar,
    pedir_permiso,
    plataforma_mcp,
    preguntas,
    visuales,
)
from bandeja.extensiones import Nucleo, Proveedor, Registro
from bandeja.proyecto_nuevo import desde_chat, quitar_chat

VERSIONES = ("2025-06-18", "2025-03-26", "2024-11-05")  # de más a menos reciente
SERVIDOR = {"name": "bandeja", "version": "1.0.0"}
ENV_SESION = "BANDEJA_SESION"  # la conversación que llama: el runner se la pasa a cada run
ENV_DB = "BANDEJA_DB"  # el store (el mismo que lee `bandeja tablero`)
ENV_CONFIG = "BANDEJA_CONFIG"  # la config efectiva de la bandeja que lanzó el run
# Un chat sin proyecto solo recibe las herramientas de esta lista (nombres separados por comas).
ENV_SOLO = "BANDEJA_SOLO"
HERRAMIENTAS = [  # `preguntar`, la primera
    {
        "name": preguntas.HERRAMIENTA,
        "description": preguntas.DESCRIPCION,
        "inputSchema": preguntas.ESQUEMA,
    },
    {
        "name": visuales.HERRAMIENTA,
        "description": visuales.DESCRIPCION,
        "inputSchema": visuales.ESQUEMA,
    },
]
HERRAMIENTA_PEDIR_PERMISO = {  # Va la última, tras `imaginar` si la hay
    "name": pedir_permiso.HERRAMIENTA,
    "description": pedir_permiso.DESCRIPCION,
    "inputSchema": pedir_permiso.ESQUEMA,
}
HERRAMIENTA_BLOQUEO_PC = {  # «Acción en tu PC»: tras `pedir_permiso`, la última
    "name": bloqueo_pc.HERRAMIENTA,
    "description": bloqueo_pc.DESCRIPCION,
    "inputSchema": bloqueo_pc.ESQUEMA,
}
HERRAMIENTA_CREAR_PROYECTO = {
    "name": desde_chat.HERRAMIENTA,
    "description": desde_chat.DESCRIPCION,
    "inputSchema": desde_chat.ESQUEMA,
}
HERRAMIENTA_QUITAR_PROYECTO = {
    "name": quitar_chat.HERRAMIENTA,
    "description": quitar_chat.DESCRIPCION,
    "inputSchema": quitar_chat.ESQUEMA,
}
HERRAMIENTA_IMAGINAR = {
    "name": imaginar.HERRAMIENTA,
    "description": imaginar.DESCRIPCION,
    "inputSchema": imaginar.ESQUEMA,
}

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602

_nucleo_cache: list[
    Nucleo | None
] = []  # una sola carga por proceso (vacío = aún no se ha intentado)


def _nucleo() -> Nucleo | None:
    """La config, el store y las extensiones de la bandeja que lanzó el run; None si no hay config
    (servidor lanzado a mano) o no se pudo cargar: sin extensiones, las herramientas siguen."""
    if _nucleo_cache:
        return _nucleo_cache[0]
    nucleo: Nucleo | None = None
    ruta = os.environ.get(ENV_CONFIG)
    if ruta:
        try:
            from bandeja.config import cargar_config
            from bandeja.extensiones import registro_de
            from bandeja.store import Store

            cfg = cargar_config(Path(ruta))
            db = os.environ.get(ENV_DB)
            nucleo = Nucleo(
                store=Store(Path(db) if db else cfg.store_path),
                cfg=cfg,
                registro=registro_de(cfg),
            )
        except Exception as exc:  # una extensión rota no deja a Claude sin preguntar ni mostrar
            print(i18n.t("bandeja mcp: sin extensiones ({0})").format(exc), file=sys.stderr)
    _nucleo_cache.append(nucleo)
    return nucleo


def _registro() -> Registro | None:
    nucleo = _nucleo()
    return nucleo.registro if nucleo else None


def _proveedor_imagen() -> Proveedor | None:
    registro = _registro()
    if registro is None:
        return None
    return next((p for p in registro.proveedores("imagen") if p.disponible()), None)


def _de_extensiones() -> list[Any]:
    registro = _registro()
    return registro.herramientas_mcp() if registro else []


def _permitida(nombre: object) -> bool:
    solo = os.environ.get(ENV_SOLO)
    return solo is None or nombre in solo.split(",")


def _traducida(valor: Any) -> Any:
    """La definición de una herramienta con sus `description` en el idioma de la app. Se hace al
    listarlas, así vale para las propias y las de las extensiones."""
    if isinstance(valor, dict):
        return {
            k: i18n.t(v) if k == "description" and isinstance(v, str) else _traducida(v)
            for k, v in valor.items()
        }
    if isinstance(valor, list):
        return [_traducida(v) for v in valor]
    return valor


def _herramientas() -> list[dict[str, Any]]:
    imaginar_ = (
        [{**HERRAMIENTA_IMAGINAR, "description": imaginar.descripcion()}]
        if _proveedor_imagen()
        else []
    )
    propias = [
        *HERRAMIENTAS,
        *imaginar_,
        HERRAMIENTA_PEDIR_PERMISO,
        HERRAMIENTA_BLOQUEO_PC,
        HERRAMIENTA_CREAR_PROYECTO,
        HERRAMIENTA_QUITAR_PROYECTO,
        *plataforma_mcp.disponibles(),
        *cola_mcp.disponibles(),
    ]
    nombres = {h["name"] for h in propias}
    for objeto in _de_extensiones():
        try:
            for definicion in objeto.definiciones:
                if definicion["name"] not in nombres:
                    nombres.add(definicion["name"])
                    propias.append(definicion)
        except Exception as exc:  # una extensión rota no deja a Claude sin preguntar ni mostrar
            aviso = i18n.t("bandeja mcp: herramientas de extensión rotas ({0})")
            print(aviso.format(exc), file=sys.stderr)
    return [_traducida(h) for h in propias if _permitida(h["name"])]


def _error(id_: Any, codigo: int, mensaje: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": codigo, "message": mensaje}}


def _resultado(id_: Any, resultado: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": resultado}


def _texto(texto: str, *, error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": texto}], "isError": error}


def _pedir_nota(vis: visuales.Visuales, validado: dict[str, str]) -> tuple[str | None, str | None]:
    """La regla de «Claude pide nota»: `(motivo, None)` si la petición cumple la regla de
    la extensión; `(None, por qué no)` si no. Sin petición, `(None, None)`. Anotarla (para su
    tope) es de quien ya guardó el visual."""
    motivo = validado.get("pedir_nota")
    if not motivo:
        return None, None
    nucleo = _nucleo()
    if nucleo is None or nucleo.registro is None:
        return None, i18n.t("esta bandeja no recoge valoraciones")
    sesion = os.environ.get(ENV_SESION) or None
    clase = visuales.ficha(validado)["clase"]
    motivo_no = nucleo.registro.puede_pedir_nota(nucleo, sesion, clase, vis.peticiones())
    if motivo_no is not None:
        return None, motivo_no
    return motivo, None


def _mostrar(argumentos: Any) -> dict[str, Any]:
    try:
        vis = visuales.desde_entorno()
        validado = visuales.validar(argumentos)
        visuales.exigir_demo(validado)
        # Comprobar el tope, guardar y apuntar, de una vez: dos sesiones no pasan del tope a la vez.
        pide = validado.get("pedir_nota")
        with vis.turno_de_peticiones() if pide else contextlib.nullcontext():
            pedida, rechazo = _pedir_nota(vis, validado)
            meta = vis.guardar(argumentos, exigir_origen=True)
            if pedida:
                vis.anotar_peticion(os.environ.get(ENV_SESION) or "", pedida)
    except visuales.VisualInvalido as exc:
        return _texto(
            i18n.t("No se pudo mostrar: {0}. Corrígelo y vuelve a llamar a `mostrar`.").format(exc),
            error=True,
        )
    except OSError as exc:  # disco lleno, permisos…: que el modelo lo cuente, no que se cuelgue
        motivo = i18n.t("No se pudo mostrar: error al copiar ({0}).").format(exc.strerror or exc)
        return _texto(motivo, error=True)
    return _texto(visuales.respuesta(meta, pedida, rechazo))


def _imaginar(argumentos: Any) -> dict[str, Any]:
    proveedor = _proveedor_imagen()
    if proveedor is None:
        return _texto(
            i18n.t("No se pudo imaginar: no hay ningún proveedor de imágenes activo."), error=True
        )
    nucleo = _nucleo()
    conf = {"cfg": nucleo.cfg if nucleo else None, "ext": nucleo.cfg.ext if nucleo else {}}
    try:
        generador = proveedor.crear(conf)
        return _texto(generador.ejecutar(argumentos, visuales.desde_entorno()))
    except (imaginar.ImaginarInvalido, visuales.VisualInvalido) as exc:
        motivo = i18n.t("No se pudo imaginar: {0}. Corrígelo y vuelve a llamarla.").format(exc)
        return _texto(motivo, error=True)
    except OSError as exc:
        motivo = i18n.t("No se pudo imaginar: error de disco ({0}).").format(exc.strerror or exc)
        return _texto(motivo, error=True)
    except Exception as exc:  # el proveedor falla con sus propios errores (tope, red, sin clave…)
        return _texto(i18n.t("No se pudo imaginar: {0}").format(exc), error=True)


def _repetida(argumentos: Any, validadas: list[dict[str, Any]]) -> str | None:
    """El aviso si una extensión ve la pregunta como repetida (la tarea ya espera al
    usuario y no trae nada nuevo). Sin sesión, sin extensiones o con un fallo del filtro, no opina:
    preguntar de más cuesta menos que dejar al usuario sin una pregunta."""
    sesion = os.environ.get(ENV_SESION)
    nucleo = _nucleo()
    if not sesion or nucleo is None or nucleo.registro is None:
        return None
    novedad = argumentos.get("novedad") if isinstance(argumentos, dict) else None
    try:
        return nucleo.registro.antes_de_preguntar(
            nucleo, sesion, validadas, novedad if isinstance(novedad, str) else None
        )
    except Exception:  # un fallo del filtro no puede impedir una pregunta legítima
        return None


def _invalida(motivo: str) -> dict[str, Any]:
    return _texto(i18n.t("Pregunta inválida: {0}").format(motivo), error=True)


def _invalida_en(donde: str, exc: Exception) -> dict[str, Any]:
    return _invalida(
        i18n.t("{0}: {1}. Corrígela y vuelve a llamar a `preguntar`.").format(donde, exc)
    )


def _preguntar(argumentos: Any) -> dict[str, Any]:
    acortados: list[str] = []  # Lo que se pasa por poco se acorta y se avisa
    try:
        validadas = preguntas.validar(argumentos, exigir_contexto=True, avisos=acortados)
    except preguntas.PreguntaInvalida as exc:
        motivo = i18n.t("Pregunta inválida: {0}. Corrígela y vuelve a llamar a `preguntar`.")
        return _texto(motivo.format(exc), error=True)
    repetida = _repetida(argumentos, validadas)  # Una pregunta, un canal
    if repetida:
        return _texto(repetida, error=True)  # error: `hilo.py` no deja la tarjeta (preguntaFallida)
    # Cada imagen de una opción se copia al almacén de visuales, como con `mostrar`.
    ids: list[tuple[int, int, str]] = []
    adjuntos: list[tuple[int, str]] = []
    origenes: list[str] = []  # De dónde sale cada imagen
    vis = None
    for qi, q in enumerate(validadas):
        if "visual" in q:  # El adjunto de la pregunta (imagen, boceto o HTML)
            vis = vis or visuales.desde_entorno()
            donde = f"questions[{qi}].visual"
            try:
                real = vis.fichero(q["visual"])
                # Como con las opciones: se juzga el destino real, no el nombre del enlace.
                if real.suffix.lower().lstrip(".") not in preguntas.VISUAL_EXT:
                    permitidas = ", ".join(preguntas.VISUAL_EXT)
                    raise visuales.VisualInvalido(
                        i18n.t("el fichero real no es una imagen ni un HTML ({0})").format(
                            permitidas
                        )
                    )
                meta = vis.guardar_fichero(
                    real,
                    q["header"][:80],
                    "",
                    origen=q.get("visual_origen"),
                    exigir_origen=True,
                    campo_origen="visual_origen",
                )
            except visuales.VisualInvalido as exc:
                return _invalida_en(donde, exc)
            except OSError as exc:
                return _invalida(f"{donde}: {exc.strerror or exc}.")
            adjuntos.append((qi, meta["id"]))
            origenes.append(visuales.linea_origen(meta))
        for oi, o in enumerate(q["options"]):
            if "image" not in o:
                continue
            vis = vis or visuales.desde_entorno()
            donde = f"questions[{qi}].options[{oi}].image"
            try:
                real = vis.fichero(o["image"])
                # La extensión del texto no basta: un `x.png` puede enlazar a un html.
                if real.suffix.lower().lstrip(".") not in preguntas.IMAGEN_EXT:
                    extensiones = ", ".join(preguntas.IMAGEN_EXT)
                    raise visuales.VisualInvalido(
                        i18n.t("el fichero real no es una imagen ({0})").format(extensiones)
                    )
                meta = vis.guardar_fichero(
                    real,
                    o["label"][:80],
                    "",
                    origen=o.get("image_origen"),
                    exigir_origen=True,
                    campo_origen="image_origen",
                    reutilizar=True,
                )
            except visuales.VisualInvalido as exc:
                return _invalida_en(donde, exc)
            except OSError as exc:
                return _invalida(f"{donde}: {exc.strerror or exc}.")
            ids.append((qi, oi, meta["id"]))
            origenes.append(visuales.linea_origen(meta))
    return _texto(preguntas.respuesta_con_imagenes(ids, adjuntos, origenes, acortados))


def _reglas_del_run() -> dict[str, Any]:
    """Las reglas de permisos con las que corre este run (las mismas que el runner pasó a
    `--settings`), para saber qué se deniega y qué ya se permite. Sin config, solo las `deny`
    genéricas del paquete: mejor poco que nada."""
    from bandeja.permisos import reglas_deny, reglas_nucleo

    nucleo = _nucleo()
    if nucleo is None:
        return {"allow": [], "deny": reglas_deny()}
    sesion = os.environ.get(ENV_SESION) or None
    doc = nucleo.store.get("sessions", sesion) if sesion else None
    datos = doc["data"] if doc else {}
    repo = Path(str(datos["cwd"])) if datos.get("cwd") else None
    data = Path(os.environ.get("BANDEJA_DATA_DIR") or nucleo.cfg.data_dir)
    allow, deny = nucleo.registro.permisos() if nucleo.registro else ([], [])
    scope = str(datos.get("scope") or "") or None
    return reglas_nucleo(nucleo.cfg, data, repo, scope, nucleo.store, allow, deny, sesion=sesion)


# Reglas que este run pidió teniéndolas ya por otra más ancha. La primera vez se le dice cómo
# usarla; si aun así la pide de nuevo, llega al usuario (el servidor vive lo que el run).
_YA_AVISADAS: set[str] = set()


def _pedir_permiso(argumentos: Any) -> dict[str, Any]:
    try:
        validado = pedir_permiso.validar(argumentos)
    except pedir_permiso.PermisoInvalido as exc:
        motivo = i18n.t(
            "Petición inválida: {0}. Corrígela o busca otra vía; no insistas con la regla."
        )
        return _texto(motivo.format(exc), error=True)
    try:
        reglas = _reglas_del_run()
    except Exception as exc:  # sin reglas no se puede comprobar la deny: no se pide a ciegas
        print(i18n.t("bandeja mcp: sin reglas de permisos ({0})").format(exc), file=sys.stderr)
        return _texto(
            i18n.t("No se pudo comprobar la regla contra las denegaciones: busca otra vía."),
            error=True,
        )
    cubierta = pedir_permiso.cubierta_por_deny(validado["regla"], reglas["deny"])
    if cubierta is not None:
        return _texto(
            i18n.t(
                "Esa regla la cubre una denegación explícita de la configuración y no se puede "
                "pedir: busca otra vía o cuéntale al usuario que lo necesitas."
            ),
            error=True,
        )
    if validado["regla"] in reglas["allow"]:
        return _texto(
            i18n.t("La regla {0} ya está permitida: vuelve a intentar la acción.").format(
                validado["regla"]
            ),
            error=True,  # error: `hilo.py` no deja la tarjeta (preguntaFallida)
        )
    ancha = pedir_permiso.cubierta_por_allow(validado["regla"], reglas["allow"])
    if ancha is not None and validado["regla"] not in _YA_AVISADAS:
        _YA_AVISADAS.add(validado["regla"])
        return _texto(pedir_permiso.ya_permitida(ancha), error=True)
    return _texto(pedir_permiso.RESPUESTA_AL_MODELO)


def _bloqueo_pc(argumentos: Any) -> dict[str, Any]:
    try:
        bloqueo_pc.validar(argumentos)
    except bloqueo_pc.BloqueoInvalido as exc:
        motivo = i18n.t("Bloqueo inválido: {0}. Corrígelo y vuelve a llamar a `bloqueo_pc`.")
        return _texto(motivo.format(exc), error=True)
    return _texto(bloqueo_pc.RESPUESTA_AL_MODELO)


def _llamar(params: Any) -> dict[str, Any]:
    """`tools/call`: una entrada mal formada es un error de la herramienta (`isError`), que el
    modelo lee y corrige, no un error del protocolo."""
    if not isinstance(params, dict):
        raise ValueError(i18n.t("params debe ser un objeto"))
    nombre = params.get("name")
    if not _permitida(nombre):
        raise ValueError(i18n.t("herramienta desconocida: {0}").format(repr(nombre)))
    if nombre == visuales.HERRAMIENTA:
        return _mostrar(params.get("arguments"))
    if nombre == imaginar.HERRAMIENTA:
        return _imaginar(params.get("arguments"))
    if nombre == pedir_permiso.HERRAMIENTA:
        return _pedir_permiso(params.get("arguments"))
    if nombre == bloqueo_pc.HERRAMIENTA:
        return _bloqueo_pc(params.get("arguments"))
    if nombre == desde_chat.HERRAMIENTA:
        return desde_chat.llamar(params.get("arguments"))
    if nombre == quitar_chat.HERRAMIENTA:
        return quitar_chat.llamar(params.get("arguments"))
    if nombre == cola_mcp.HERRAMIENTA:
        return cola_mcp.llamar(params.get("arguments"))
    if nombre in plataforma_mcp.HERRAMIENTAS:
        return plataforma_mcp.llamar(str(nombre), params.get("arguments"))
    if nombre != preguntas.HERRAMIENTA:
        for objeto in _de_extensiones():
            try:
                resultado = objeto.llamar(nombre, params.get("arguments"))
            except Exception as exc:  # que el modelo lo cuente, no que se cuelgue
                motivo = i18n.t("{0}: error inesperado ({1})").format(nombre, exc)
                return _texto(motivo, error=True)
            if resultado is not None:
                return resultado  # type: ignore[no-any-return]
        raise ValueError(i18n.t("herramienta desconocida: {0}").format(repr(nombre)))
    return _preguntar(params.get("arguments"))


def responder(msg: Any) -> dict[str, Any] | None:
    """La respuesta a un mensaje JSON-RPC, o `None` si era una notificación (no se contesta)."""
    if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
        return _error(
            msg.get("id") if isinstance(msg, dict) else None,
            INVALID_REQUEST,
            i18n.t("no es una petición"),
        )
    metodo, id_ = msg["method"], msg.get("id")
    if "id" not in msg:
        return None  # notificación (p. ej. notifications/initialized)
    if metodo == "initialize":
        pedida = (
            (msg.get("params") or {}).get("protocolVersion")
            if isinstance(msg.get("params"), dict)
            else None
        )
        return _resultado(
            id_,
            {
                "protocolVersion": pedida if pedida in VERSIONES else VERSIONES[0],
                "capabilities": {"tools": {}},
                "serverInfo": SERVIDOR,
            },
        )
    if metodo == "ping":
        return _resultado(id_, {})
    if metodo == "tools/list":
        return _resultado(id_, {"tools": _herramientas()})
    if metodo == "tools/call":
        try:
            return _resultado(id_, _llamar(msg.get("params")))
        except ValueError as exc:
            return _error(id_, INVALID_PARAMS, str(exc))
    return _error(id_, METHOD_NOT_FOUND, i18n.t("método desconocido: {0}").format(metodo))


def servir(entrada: TextIO, salida: TextIO) -> None:
    """Lee un mensaje por línea hasta que se cierra la entrada (el cliente terminó)."""
    for linea in entrada:
        if not linea.strip():
            continue
        try:
            msg = json.loads(linea)
        except json.JSONDecodeError:
            respuesta: dict[str, Any] | None = _error(None, PARSE_ERROR, i18n.t("JSON inválido"))
        else:
            respuesta = responder(msg)
        if respuesta is not None:
            salida.write(json.dumps(respuesta) + "\n")  # ASCII: da igual la codificación de stdout
            salida.flush()


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    servir(sys.stdin, sys.stdout)


if __name__ == "__main__":
    main()
