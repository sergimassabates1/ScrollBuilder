"""Errores de Scroll Builder que nadie cuenta: solo *dónde* y *de qué tipo*.

De un error salen dos palabras de listas cerradas: `donde` (un módulo propio, `web:<pantalla>`,
«extension» u «otro») y `tipo` (la clase de la excepción u «otro»). Nunca el mensaje, la traza, la
línea, la ruta ni la URL. Lo de una extensión, un plugin o código ajeno es «extension», sin nombre.

`instalar(contar)` es el único enganche del servidor: mira los registros de log de nivel error que
traen una excepción (los 500 que anota uvicorn, las tareas de fondo que asyncio da por perdidas y
los `log.exception` de las redes de seguridad del núcleo) y los hilos que mueren. Los errores
esperados (sin red, respuestas 4xx, cancelaciones) no cuentan. Contar nunca rompe nada.
"""

from __future__ import annotations

import errno
import logging
import re
import socket
import ssl
import sys
import sysconfig
import threading
import urllib.error
from collections.abc import Callable, Iterable
from pathlib import Path
from types import TracebackType

# Módulos propios. `tests/test_errores.py` falla si falta uno; el servidor de la telemetría
# (aparte, no va en este repo) lleva la misma lista y se despliega antes que la app.
# Un nombre por línea y en orden: así dos PR que añaden un módulo no chocan.
MODULOS = (
    "acceso",
    "acceso_web",
    "actualizacion",
    "actualizaciones_web",
    "actualizador",
    "acumulado",
    "adjuntos",
    "agentes",
    "ajustes_proyecto_web",
    "analisis",
    "apagado",
    "app",
    "aprendizajes",
    "aprendizajes_web",
    "areas",
    "asesor",
    "asesor_web",
    "atascos",
    "auth",
    "automaticas",
    "automaticas_web",
    "autonomia_ext",
    "avisos_feed",
    "bandeja",
    "barra",
    "bases",
    "bienvenida",
    "bienvenida_proyectos",
    "bienvenida_web",
    "bloqueo_pc",
    "bloqueos",
    "brevedad",
    "brevedad_web",
    "busqueda",
    "cancelar",
    "cancelar_web",
    "ci",
    "ci_web",
    "ciclo",
    "circulo",
    "circulo_ext",
    "circulo_historia",
    "claves",
    "cli",
    "cli_tablero",
    "codex",
    "codex_adapter",
    "cola",
    "cola_arreglo",
    "cola_lista",
    "cola_mcp",
    "cola_servicio",
    "cola_version",
    "cola_web",
    "comprobar",
    "comprobar_web",
    "concurrencia",
    "config",
    "consumo",
    "consumo_cli",
    "consumo_ext",
    "consumo_html",
    "consumo_informe",
    "consumo_semanal",
    "contexto",
    "correo",
    "correo_mcp",
    "coste",
    "cuentas",
    "cuotas",
    "cuotas_carta",
    "demos",
    "demos_ext",
    "demos_mcp",
    "desde_movil",
    "dictado_log",
    "directivas",
    "directo",
    "directo_concurrencia",
    "directo_mandos",
    "directo_semana",
    "directo_web",
    "editar_tarea",
    "editor",
    "encargos",
    "entorno",
    "entrada_viva",
    "equipo",
    "errores",
    "esperan",
    "esperan_ayuda",
    "esperas",
    "estrellas",
    "extensiones",
    "feed_visto",
    "fichas",
    "gastos_ia",
    "git_proyectos",
    "git_tareas",
    "github_estado",
    "guardas",
    "hilo",
    "hoja",
    "i18n",
    "imagen",
    "imagen_ext",
    "imaginar",
    "instalar",
    "integraciones",
    "integraciones_ext",
    "integradas",
    "juntar",
    "limpieza",
    "limpieza_web",
    "linea",
    "llamada",
    "llamada_ext",
    "llevar",
    "logo_dibujado",
    "mazo_ejecutar",
    "mazo_ext",
    "mazo_plantillas",
    "mazo_preferencias",
    "mazo_rutas",
    "mazo_tipos",
    "mazo_vistas",
    "mazo_voz",
    "mcp_bandeja",
    "modelo_tarea",
    "modelos",
    "modelos_web",
    "movil",
    "movil_cli",
    "niveles",
    "objetivos",
    "objetivos_arbol",
    "objetivos_cambiar",
    "objetivos_cli",
    "objetivos_ext",
    "objetivos_foto",
    "objetivos_modelo",
    "objetivos_momento",
    "objetivos_vista",
    "ofrecer_automaticas",
    "opencode",
    "opencode_adapter",
    "opencode_web",
    "oportunidades",
    "oportunidades_web",
    "orden_proyectos",
    "parciales",
    "pareto",
    "pausas",
    "pedir_estrella",
    "pedir_permiso",
    "permisos",
    "permisos_web",
    "pesos",
    "piezas",
    "planificador",
    "plataforma_mcp",
    "plugins",
    "plugins_cli",
    "plugins_ext",
    "plugins_mcp",
    "plugins_publicar",
    "preguntas",
    "proyecto_marca_plugin",
    "proyecto_nuevo",
    "proyecto_puertas",
    "proyectos",
    "proyectos_quitar",
    "proyectos_web",
    "prueba",
    "publicar",
    "publicar_destinos",
    "publicar_ext",
    "publicar_mcp",
    "publicar_privada",
    "publicar_revisar",
    "publicar_workers",
    "recordatorios",
    "recorrido",
    "recursos",
    "redes",
    "renovacion",
    "reparto",
    "repetidas",
    "reportes",
    "reportes_ext",
    "respaldo",
    "resueltas",
    "resultados",
    "reunion",
    "reunion_ext",
    "revision",
    "ritmo",
    "rumbo",
    "runner",
    "sesiones",
    "siguientes",
    "siguientes_web",
    "sitio",
    "skills",
    "solo_carpeta",
    "solo_carpeta_web",
    "store",
    "suscripciones",
    "tareas",
    "telemetria",
    "telemetria_web",
    "terminal",
    "titulos",
    "transcripts",
    "turno_gpu",
    "uso",
    "valoraciones",
    "vencimientos",
    "versiones",
    "versiones_web",
    "vincular",
    "vistas_uso",
    "visuales",
    "volcado",
    "voz",
    "voz_config",
    "voz_final",
    "voz_gpu",
    "voz_nube",
    "voz_oido",
    "voz_parakeet",
    "voz_prioridad",
    "voz_tinyasr",
    "voz_vocabulario",
    "voz_ws",
    "webpush",
)
PANTALLAS = (
    "bandeja", "chat", "ajustes", "silla", "directo", "empresa", "empresas", "roles", "todas",
    "cartas", "plugins", "reportes", "objetivos", "reunion", "integraciones", "demo", "circulo",
    "terminal",
)  # fmt: skip
TIPOS_PY = (
    "ArithmeticError", "AssertionError", "AttributeError", "CalledProcessError",
    "DatabaseError", "FileExistsError", "FileNotFoundError", "ImportError", "IndexError",
    "IntegrityError", "IsADirectoryError", "JSONDecodeError", "KeyError", "LookupError",
    "MemoryError", "ModuleNotFoundError", "NameError", "NotADirectoryError",
    "NotImplementedError", "OSError", "OperationalError", "OverflowError", "PermissionError",
    "RecursionError", "RuntimeError", "StopAsyncIteration", "StopIteration", "SyntaxError",
    "TypeError", "UnboundLocalError", "UnicodeDecodeError", "UnicodeEncodeError", "ValueError",
    "VersionConflict", "ZeroDivisionError",
)  # fmt: skip
TIPOS_JS = (
    "TypeError", "ReferenceError", "SyntaxError", "RangeError", "URIError", "EvalError",
    "PromesaRechazada",
)  # fmt: skip
DONDE = (*MODULOS, *(f"web:{p}" for p in PANTALLAS), "extension", "otro")
TIPOS = (*dict.fromkeys((*TIPOS_PY, *TIPOS_JS)), "otro")

# Cuando Claude, Codex u otro motor no contesta: quién y por qué, también de listas
# cerradas. Solo `NUESTROS` puede abrir una carta; el resto es de la persona o del proveedor.
MOTORES = ("claude", "codex", "otro")
NUESTROS = ("no_arranca", "cortado", "sin_respuesta")
MOTIVOS = (*NUESTROS, "saturado", "sin_instalar", "sin_sesion", "limite")

# El orden importa: primero lo de la persona, que nunca puede contar como fallo nuestro.
_SIN_SESION = re.compile(
    r"not logged in|please run (/login|claude login)|invalid api key|failed to authenticate"
    r"|authentication_error|oauth token|\b401\b"
)
_LIMITE = re.compile(
    r"usage limit|rate[- _]?limit|quota|credit balance|limit reached|spend cap"
    r"|hit your [\w' -]{0,40}limit|out of [\w ]{0,20}(usage|credits)|too many requests|\b429\b"
)
_SATURADO = re.compile(
    r"overloaded|at capacity|high demand|internal server error|\b529\b"
    r"|(api error:|status:?) 5\d\d"
)
# El proceso murió por algo que no es nuestro: la red del equipo.
_RED = re.compile(
    r"connection (error|failed|closed)|fetch failed|enotfound|etimedout|eai_again|econn"
    r"|unable to connect|socket|timed out|certificate|stream disconnected|error sending request"
)


def motivo_sin_respuesta(
    texto: str, *, contesto: bool = False, sin_salida: bool = False
) -> str | None:
    """El motivo de un turno fallido a partir de lo que dijo el motor. El texto se mira aquí y no
    sale de esta función. `contesto`: el motor devolvió un error como respuesta; solo cuenta si
    dice que es de la persona o del proveedor, nunca como fallo nuestro (un mensaje que no se
    conoce abriría una carta falsa). `sin_salida`: el proceso no llegó a escribir ni una línea."""
    t = texto.lower()
    # Un freno pasajero del servicio que dice «not your usage limit»: no es el cupo de la persona.
    if "not your usage limit" in t:
        return "saturado"
    for motivo, patron in (("sin_sesion", _SIN_SESION), ("limite", _LIMITE),
                           ("saturado", _SATURADO)):  # fmt: skip
        if patron.search(t):
            return motivo
    if contesto or _RED.search(t):
        return None
    return "no_arranca" if sin_salida else "cortado"


PAQUETE = Path(__file__).resolve().parent
_LIBRERIAS = tuple(
    {str(Path(sysconfig.get_paths()[k]).resolve()) for k in ("stdlib", "platstdlib", "purelib")}
)
# De dónde puede venir una clase para contarse por su nombre: una clase ajena que se llame igual que
# una de la lista cuenta como «otro».
_ORIGENES = ("builtins", "json.decoder", "sqlite3", "subprocess", "bandeja.store")
_SIN_RED = (ConnectionError, TimeoutError, socket.gaierror, socket.herror, ssl.SSLError,
            urllib.error.URLError)  # fmt: skip
# Por nombre, para no importar aquí lo que quizá no esté: respuestas 4xx y cortes de red.
_ESPERADAS = ("HTTPException", "ErrorHttp", "ClientDisconnect", "WebSocketDisconnect",
              "ConnectionClosed", "TransportError", "CancelledError",
              "IncompleteReadError")  # fmt: skip
_ERRNO_SIN_RED = (errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH)


def esperado(exc: BaseException) -> bool:
    """Sin red, un 4xx o una cancelación: no son fallos de Scroll Builder."""
    if not isinstance(exc, Exception) or isinstance(exc, _SIN_RED):
        return True
    if any(c.__name__ in _ESPERADAS for c in type(exc).__mro__):
        return True
    if isinstance(exc, OSError) and exc.errno in _ERRNO_SIN_RED:
        return True
    if isinstance(exc, BaseExceptionGroup):  # solo si todo lo que lleva es esperado
        return all(esperado(e) for e in exc.exceptions)
    return exc.__cause__ is not None and esperado(exc.__cause__)


# Carpetas (o ficheros) de las extensiones de esta instancia: aunque estén instaladas entre las
# librerías, lo que falla ahí es «extension».
_AJENOS: set[Path] = set()


def marcar_extensiones(extensiones: Iterable[object]) -> None:
    """Apunta de qué paquetes sale el código de cada extensión cargada."""
    for extension in extensiones:
        for valor in getattr(extension, "__dict__", {}).values():
            for x in valor if isinstance(valor, (list, tuple)) else [valor]:
                fn = getattr(x, "fn", x)
                if not callable(fn):
                    continue
                raiz = str(getattr(fn, "__module__", "")).partition(".")[0]
                modulo = sys.modules.get(raiz)
                if modulo is None or raiz in ("bandeja", "builtins", *sys.stdlib_module_names):
                    continue
                rutas = getattr(modulo, "__path__", None) or [getattr(modulo, "__file__", None)]
                _AJENOS.update(Path(r).resolve() for r in rutas if r)


def tipo_de(exc: BaseException) -> str:
    clase = type(exc)
    ok = clase.__name__ in TIPOS_PY and clase.__module__ in _ORIGENES
    return clase.__name__ if ok else "otro"


def donde_de(traza: TracebackType | None) -> str:
    """El módulo propio más cercano al fallo; «extension» si antes aparece código ajeno (ni del
    paquete ni de una librería); «otro» si no se sabe."""
    ficheros = []
    while traza is not None:
        ficheros.append(traza.tb_frame.f_code.co_filename)
        traza = traza.tb_next
    for f in reversed(ficheros):
        if f.startswith("<"):  # `<frozen importlib>`, `<string>`
            continue
        ruta = Path(f).resolve()
        if ruta.is_relative_to(PAQUETE):
            nombre = Path(ruta.relative_to(PAQUETE).parts[0]).stem
            return nombre if nombre in MODULOS else "otro"
        if any(ruta.is_relative_to(a) for a in _AJENOS):
            return "extension"
        if not str(ruta).startswith(_LIBRERIAS):
            return "extension"
    return "otro"


Contar = Callable[[str, str], object]  # lo que devuelva se ignora
_dentro = threading.local()


def anotar(contar: Contar, exc: BaseException | None) -> None:
    """Cuenta una excepción, si no es de las esperadas. Nunca lanza ni se llama a sí misma."""
    if exc is None or getattr(_dentro, "si", False):
        return
    _dentro.si = True
    try:
        if not esperado(exc):
            contar(donde_de(exc.__traceback__), tipo_de(exc))
    except Exception:
        pass  # contar un fallo no puede provocar otro
    finally:
        _dentro.si = False


class _Capturador(logging.Handler):
    def __init__(self, contar: Contar) -> None:
        super().__init__(level=logging.ERROR)
        self.contar = contar
        self.marca = f"_contado_{id(self)}"

    def handle(self, record: logging.LogRecord) -> bool:
        # Sin el candado del handler: `contar` bloquea un fichero y no debe sumar otro cerrojo.
        if record.exc_info and not getattr(record, self.marca, False):
            setattr(record, self.marca, True)  # un registro que pasa por dos loggers cuenta una vez
            if not getattr(record, "esperado", False):
                anotar(self.contar, record.exc_info[1])
        return True


def instalar(contar: Contar) -> Callable[[], None]:
    """Engancha el recuento y devuelve cómo quitarlo. Se llama con el servidor ya arrancado: uvicorn
    configura su logging antes, y su logger no propaga al raíz."""
    capturador = _Capturador(contar)
    registros = [logging.getLogger(), logging.getLogger("uvicorn")]
    for r in registros:
        r.addHandler(capturador)
    anterior = threading.excepthook

    def en_hilo(args: threading.ExceptHookArgs) -> None:
        anotar(contar, args.exc_value)
        anterior(args)

    threading.excepthook = en_hilo

    def quitar() -> None:
        for r in registros:
            r.removeHandler(capturador)
        if threading.excepthook is en_hilo:
            threading.excepthook = anterior

    return quitar
