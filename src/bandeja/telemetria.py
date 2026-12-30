"""Telemetría opt-in de la bandeja.

**Apagada de serie.** No sale nada hasta que la persona la activa con un sí explícito (tarjeta de la
primera vez o Ajustes → Privacidad) y, aun así, solo si esta copia de la bandeja trae los datos de
quien responde del tratamiento (`telemetria_responsable.json`: nombre, contacto, servidor y
encargado). Sin ellos la función no existe: la web no pregunta y `activar()` falla.

Qué se manda lo decide una **lista cerrada** (`EVENTOS`): cada evento tiene sus campos y, de cada
campo, los valores posibles. Un evento o un campo que no está, o un valor que no encaja, se rechaza
antes de guardarse: no hay forma de colar texto libre, rutas, nombres ni claves. Lo que hay en la
lista:

- `init_paso`  paso de `bandeja init` (python, uv, claude, config, usuario, servicio, web, login) y si
  salió ok, con aviso o falló.
- `init_fin`   `bandeja init` terminó: ok o falla.
- `primer_chat`  el primer chat respondido: minutos desde que `init` terminó.
- `actualizacion`  versión de antes y de ahora.
- `activo`  la bandeja estuvo en marcha ese día (como mucho uno por día).
- `vistas_dia`  cuántas veces se abrió cada vista del núcleo ese día (una vista de extensión cuenta
  como «extension»: su nombre es tuyo).
- `uso_dia`  qué se usó ese día, solo con contadores: chats, tokens por familia de modelo, veces
  que se usó cada skill y herramienta **de una lista cerrada** (lo demás cuenta como «otra») y el
  tamaño del contexto con que arranca cada chat, en tramos. Sin una palabra de lo que se escribe.
- `errores_dia`  qué falló ese día: pares (módulo o pantalla propia, tipo de error) y cuántas veces.
  Listas cerradas (`errores.py`); nunca el mensaje, la traza, la línea, rutas ni URL.
- `respuestas_dia`  cuántas veces Claude, Codex u otro motor no contestó ese día y por qué (no
  arrancó, se cortó, sin instalar, límite…), de listas cerradas. Nunca el mensaje ni el modelo.

Cada envío lleva además: un identificador aleatorio (`uuid4`, creado al activar, sin relación con el
equipo, la cuenta ni el usuario), la versión de la bandeja, el sistema (linux, macos o wsl) y la
versión menor de Python. Nunca: texto de chats, nombres de proyectos o vistas propias, rutas,
claves, usuario ni nombre del equipo. La IP no se guarda con los datos.

Antes de decidir, solo se apuntan **en este equipo** los cuatro eventos de la instalación
(`init_paso`, `init_fin`, `primer_chat`, `actualizacion`); se envían si activas y se borran si no.
«Ver lo que enviaré» (`cuerpo_siguiente`) da exactamente el JSON del próximo envío.

Todo vive en `<data_dir>/telemetria.json` (0600), fuera del store para que ni el respaldo ni
`bandeja tablero` lo vean. Al desactivar, los identificadores usados se quedan ahí solo para poder
pedir su borrado («Borrar mis datos»): con ellos no se envía nada.
"""

# ruff: noqa: E501  (los textos del aviso son de cara a la persona: se leen mejor enteros)
from __future__ import annotations

import contextlib
import fcntl
import http.client
import json
import logging
import os
import re
import sys
import tempfile
import urllib.request
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from bandeja import __version__, errores, i18n

log = logging.getLogger("bandeja.telemetria")

ESQUEMA = 1
AVISO_VERSION = 5  # sube si cambia lo que se manda o para qué: obliga a volver a preguntar
ARCHIVO = "telemetria.json"
RESPONSABLE = Path(__file__).with_name("telemetria_responsable.json")

MAX_PENDIENTES = 500
MAX_ENVIADOS = 100
MAX_POR_ENVIO = 200
CADUCA_SIN_DECIDIR = timedelta(days=30)  # lo apuntado antes de decidir no se guarda para siempre
TIMEOUT_S = 10.0
CUERPO_MAX = 32_768
# Lo que puede lanzar el transporte: red (`URLError` es un `OSError`), respuesta a medias o mal
# formada (`HTTPException`) y contenido que no se entiende.
_FALLOS_RED = (OSError, ValueError, http.client.HTTPException)
# Los identificadores son uuid4; es lo único que admite el servidor (`validar.js`).
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")

SISTEMAS = ("linux", "macos", "wsl")
VISTAS = ("bandeja", "chat", "ajustes", "directo", "todas", "extension")
PASOS_INIT = ("python", "uv", "claude", "config", "usuario", "servicio", "web", "login", "otro")
RESULTADOS = ("ok", "aviso", "falla")
FAMILIAS = ("opus", "sonnet", "haiku", "otro")
# Herramientas de Claude Code por su nombre; las de un servidor MCP cuentan como «mcp».
HERRAMIENTAS = (
    "Bash", "Read", "Edit", "Write", "Agent", "Skill", "WebSearch", "WebFetch", "ToolSearch",
    "Monitor", "SendMessage", "mcp", "otra",
)  # fmt: skip


# Nombres de skills que se cuentan: solo los públicos. El paquete los lee de
# `telemetria_responsable.json` (clave `skills`; de serie, ninguno) y una extensión de la instancia
# puede sumar los suyos con `registrar_skills`. El nombre de cualquier otra skill es de quien la
# escribió y no sale de su equipo: cuenta como «otra».
_NOMBRE_SKILL = re.compile(r"[a-z0-9-]{1,40}")


def _cargar_skills(ruta: Path = RESPONSABLE) -> tuple[str, ...]:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        lista = datos.get("skills") if isinstance(datos, dict) else None
    except (OSError, ValueError):
        lista = None
    nombres = [s for s in lista or [] if isinstance(s, str) and _NOMBRE_SKILL.fullmatch(s)]
    return (*dict.fromkeys(nombres), "otra")


SKILLS: tuple[str, ...] = _cargar_skills()


def registrar_skills(nombres: Iterable[str]) -> None:
    """Suma a la lista cerrada las skills de una extensión de esta instancia, para que se cuenten
    por su nombre. Quien las registra responde de que el servidor que recibe los envíos las
    admita y de que el aviso las enseñe (lo hace solo: lee la misma lista)."""
    global SKILLS
    validas = [s for s in nombres if s != "otra" and _NOMBRE_SKILL.fullmatch(s)]
    SKILLS = (*dict.fromkeys([*SKILLS[:-1], *validas]), "otra")


def _frase_skills() -> str:
    if len(SKILLS) == 1:
        return i18n.t(
            "cuántas veces se usó alguna skill (sin su nombre: todas cuentan como «otra»)"
        )
    return (
        i18n.t("cada una de estas skills: ")
        + ", ".join(SKILLS[:-1])
        + i18n.t(" (las que no están cuentan como «otra»)")
    )


# Los plugins que vienen con la Bandeja: los únicos que se cuentan. El nombre de cualquier otro es de
# quien lo escribió y no sale de su equipo.
PLUGINS = ("competidores", "reunion")
# El aviso desde el que se puede mandar cada cosa: quien aceptó uno anterior vuelve a decidir.
AVISO_USO = 2
AVISO_PLUGINS = 3
AVISO_ERRORES = 4
AVISO_RESPUESTAS = 5
# Topes por día: un fallo en bucle no infla la cuenta ni el envío.
ERRORES_MAX_VECES = 100  # de un mismo par (dónde, tipo)
ERRORES_MAX_PARES = 20
# Tamaño del contexto del primer mensaje de un chat (tokens): el «peso de arranque» del prompt.
TRAMOS_CTX = ("lt20k", "20k_40k", "40k_60k", "60k_100k", "ge100k")
# Lo único que se apunta antes de que la persona decida (todo ello en este equipo).
EVENTOS_DE_INSTALACION = ("init_paso", "init_fin", "primer_chat", "actualizacion")

_VERSION = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")
_DIA = re.compile(r"^\d{4}-\d{2}-\d{2}$")

Validador = Callable[[Any], bool]


def _en(opciones: tuple[str, ...]) -> Validador:
    return lambda v: isinstance(v, str) and v in opciones


def _entero(minimo: int, maximo: int) -> Validador:
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and minimo <= v <= maximo


def _version(v: Any) -> bool:
    return isinstance(v, str) and bool(_VERSION.match(v))


def _dia(v: Any) -> bool:
    if not (isinstance(v, str) and _DIA.match(v)):
        return False
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _contadores(v: Any) -> bool:
    return (
        isinstance(v, dict)
        and 0 < len(v) <= len(VISTAS)
        and all(k in VISTAS and _entero(1, 100_000)(n) for k, n in v.items())
    )


def _mapa(opciones: tuple[str, ...], maximo: int) -> Validador:
    """`{clave de la lista cerrada: entero}`, también vacío."""
    return lambda v: (
        isinstance(v, dict)
        and len(v) <= len(opciones)
        and all(k in opciones and _entero(1, maximo)(n) for k, n in v.items())
    )


def _plugins(v: Any) -> bool:
    return (
        isinstance(v, list)
        and all(isinstance(x, str) and x in PLUGINS for x in v)
        and v == sorted(set(v))
    )


def _modelos(v: Any) -> bool:
    campos = ("input", "output", "cacheRead", "cacheWrite")
    return (
        isinstance(v, dict)
        and len(v) <= len(FAMILIAS)
        and all(
            k in FAMILIAS
            and isinstance(t, dict)
            and set(t) == set(campos)
            and all(_entero(0, 10**12)(t[c]) for c in campos)
            for k, t in v.items()
        )
    )


def _errores(v: Any) -> bool:
    """`[{donde, tipo, veces}]`, sin pares repetidos."""
    return (
        isinstance(v, list)
        and 0 < len(v) <= ERRORES_MAX_PARES
        and all(
            isinstance(x, dict)
            and set(x) == {"donde", "tipo", "veces"}
            and _en(errores.DONDE)(x["donde"])
            and _en(errores.TIPOS)(x["tipo"])
            and _entero(1, ERRORES_MAX_VECES)(x["veces"])
            for x in v
        )
        and len({(x["donde"], x["tipo"]) for x in v}) == len(v)
    )


def _respuestas(v: Any) -> bool:
    """`[{motor, motivo, veces}]`, sin pares repetidos."""
    return (
        isinstance(v, list)
        and 0 < len(v) <= len(errores.MOTORES) * len(errores.MOTIVOS)
        and all(
            isinstance(x, dict)
            and set(x) == {"motor", "motivo", "veces"}
            and _en(errores.MOTORES)(x["motor"])
            and _en(errores.MOTIVOS)(x["motivo"])
            and _entero(1, ERRORES_MAX_VECES)(x["veces"])
            for x in v
        )
        and len({(x["motor"], x["motivo"]) for x in v}) == len(v)
    )


# evento -> {campo: validador}. Todos los campos son obligatorios.
EVENTOS: dict[str, dict[str, Validador]] = {
    "init_paso": {"paso": _en(PASOS_INIT), "resultado": _en(RESULTADOS)},
    "init_fin": {"resultado": _en(("ok", "falla"))},
    "primer_chat": {"min_desde_init": _entero(0, 525_600)},
    "actualizacion": {"desde": _version, "a": _version},
    "activo": {},
    "errores_dia": {"dia": _dia, "n": _errores},
    "respuestas_dia": {"dia": _dia, "n": _respuestas},
    "plugins": {"instalados": _plugins, "favoritos": _plugins},
    "vistas_dia": {"dia": _dia, "n": _contadores},
    "uso_dia": {
        "dia": _dia,
        "runs": _entero(1, 100_000),
        "modelos": _modelos,
        "skills": lambda v: _mapa(SKILLS, 100_000)(v),  # SKILLS se lee al validar, no al importar
        "herramientas": _mapa(HERRAMIENTAS, 1_000_000),
        "ctx_inicio": _mapa(TRAMOS_CTX, 100_000),
    },
}


def _es_valido(e: Any) -> bool:
    """¿Un evento ya apuntado (`{"e", "ts", …campos}`) sigue encajando con la lista cerrada?"""
    if not isinstance(e, dict) or not isinstance(e.get("ts"), str):
        return False
    if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z$", e["ts"]):
        return False
    try:
        validar(str(e.get("e")), {k: v for k, v in e.items() if k not in ("e", "ts")})
    except EventoInvalido:
        return False
    return True


class EventoInvalido(ValueError):
    """Un evento o un valor que no está en la lista cerrada."""


def validar(evento: str, campos: Mapping[str, Any]) -> dict[str, Any]:
    """Devuelve los campos si encajan con la lista cerrada; si no, `EventoInvalido`."""
    reglas = EVENTOS.get(evento)
    if reglas is None:
        raise EventoInvalido(f"evento desconocido: {evento!r}")
    if set(campos) != set(reglas):
        raise EventoInvalido(f"{evento}: campos {sorted(campos)} (esperaba {sorted(reglas)})")
    for nombre, ok in reglas.items():
        if not ok(campos[nombre]):
            raise EventoInvalido(i18n.t("{0}.{1}: valor no permitido").format(evento, nombre))
    return dict(campos)


# --- quién responde y a dónde va ----------------------------------------------------------------


@dataclass(frozen=True)
class Responsable:
    nombre: str = ""
    contacto: str = ""
    endpoint: str = ""
    encargado: str = ""
    # Lo que solo vale para ese encargado (dónde trata los datos y la IP): viaja con él en el JSON,
    # para que una copia con otro servidor no lo herede.
    encargado_transferencia: str = ""
    encargado_ip: str = ""
    politica: str = ""

    @property
    def completo(self) -> bool:
        return bool(
            self.nombre
            and self.contacto
            and self.encargado
            and self.endpoint.startswith("https://")
            and " " not in self.endpoint
        )


def cargar_responsable(ruta: Path = RESPONSABLE) -> Responsable:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Responsable()
    if not isinstance(datos, dict):
        return Responsable()
    return Responsable(**{k: str(datos.get(k) or "").strip() for k in Responsable.__annotations__})


# --- el transporte (se sustituye en los tests) --------------------------------------------------


class Transporte(Protocol):
    def enviar(self, url: str, cuerpo: bytes) -> None: ...
    def borrar(self, url: str, id_: str) -> None: ...
    def leer(self, url: str) -> bytes: ...


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class TransporteHttps:
    """POST de un JSON a `endpoint`/v1/eventos y DELETE de `endpoint`/v1/id/<id>. Solo HTTPS, sin
    cookies, sin redirecciones y sin cabeceras que identifiquen más que «bandeja»."""

    def __init__(self) -> None:
        self._abrir = urllib.request.build_opener(_SinRedireccion).open

    def _pedir(self, req: urllib.request.Request) -> None:
        if not req.full_url.startswith("https://"):
            raise OSError(i18n.t("solo https"))
        with self._abrir(req, timeout=TIMEOUT_S) as r:
            if not 200 <= r.status < 300:
                raise OSError(i18n.t("el servidor contestó {0}").format(r.status))

    def enviar(self, url: str, cuerpo: bytes) -> None:
        self._pedir(
            urllib.request.Request(
                url.rstrip("/") + "/v1/eventos",
                data=cuerpo,
                method="POST",
                headers={"Content-Type": "application/json", "User-Agent": "bandeja-telemetria/1"},
            )
        )

    def leer(self, url: str) -> bytes:
        """Las cifras de plugins: un GET sin identificador ni nada que diga quién pregunta."""
        if not url.startswith("https://"):
            raise OSError(i18n.t("solo https"))
        req = urllib.request.Request(
            url.rstrip("/") + "/v1/plugins", headers={"User-Agent": "bandeja-telemetria/1"}
        )
        with self._abrir(req, timeout=TIMEOUT_S) as r:
            return bytes(r.read(CUERPO_MAX))

    def borrar(self, url: str, id_: str) -> None:
        self._pedir(
            urllib.request.Request(
                f"{url.rstrip('/')}/v1/id/{id_}",
                method="DELETE",
                headers={"User-Agent": "bandeja-telemetria/1"},
            )
        )


# --- el estado local ----------------------------------------------------------------------------


def _ahora() -> datetime:
    return datetime.now(UTC)


def _iso_min(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")


def sistema() -> str:
    """linux, macos o wsl (lo único del equipo que se manda)."""
    if sys.platform == "darwin":
        return "macos"
    try:
        if "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower():
            return "wsl"
    except OSError:
        pass
    return "linux"


def _estado_nuevo() -> dict[str, Any]:
    return {
        "estado": "sin_decidir",
        "id": None,
        "decidida": None,
        "aviso": None,
        "pendientes": [],
        "enviados": [],
        "vistas": {},
        "uso": {},
        "errores": {},
        "respuestas": {},
        "plugins": None,
        "plugins_enviado": None,
        "ultimo_activo": None,
        "version_vista": None,
        "init_fin_ok": None,
        "primer_chat": False,
        "ids_anteriores": [],  # de antes de desactivar: solo para poder pedir su borrado
        "borrado_pendiente": [],  # borrados pedidos que el servidor aún no ha confirmado
    }


def _ids(*valores: Any) -> list[str]:
    """Junta identificadores sin repetir. Admite un texto suelto o `None`: así guardaban
    `borrado_pendiente` las versiones anteriores. Lo que no es un uuid4 (fichero tocado a mano o
    roto) se descarta: el servidor no puede tener nada suyo."""
    juntos: list[str] = []
    for valor in valores:
        juntos += valor if isinstance(valor, list) else [valor]
    return list(dict.fromkeys(i for i in juntos if isinstance(i, str) and _UUID.match(i)))


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _uso_vacio() -> dict[str, Any]:
    return {"runs": 0, "modelos": {}, "skills": {}, "herramientas": {}, "ctx_inicio": {}}


def _sumar(destino: dict[str, int], clave: str, n: Any, tope: int) -> None:
    destino[clave] = min(destino.get(clave, 0) + max(0, _int(n)), tope)
    if destino[clave] <= 0:
        del destino[clave]


def familia(modelo: str) -> str:
    m = str(modelo).lower()
    return next((f for f in ("opus", "sonnet", "haiku") if f in m), "otro")


def clave_herramienta(nombre: str) -> str:
    n = str(nombre)
    if n.startswith("mcp__"):
        return "mcp"
    return n if n in HERRAMIENTAS and n not in ("mcp", "otra") else "otra"


def clave_skill(nombre: str) -> str:
    """`plugin:mi-skill` y `mi-skill` cuentan igual; lo que no esté en la
    lista cerrada (una skill propia) cuenta como «otra»."""
    n = str(nombre).rsplit(":", 1)[-1]
    return n if n in SKILLS and n != "otra" else "otra"


def tramo_ctx(tokens: int) -> str:
    for tope, nombre in (
        (20_000, "lt20k"),
        (40_000, "20k_40k"),
        (60_000, "40k_60k"),
        (100_000, "60k_100k"),
    ):
        if tokens < tope:
            return nombre
    return "ge100k"


class Telemetria:
    def __init__(
        self,
        data_dir: Path,
        *,
        responsable: Responsable | None = None,
        transporte: Transporte | None = None,
        ahora: Callable[[], datetime] = _ahora,
    ) -> None:
        self.ruta = Path(data_dir) / ARCHIVO
        self.responsable = responsable if responsable is not None else cargar_responsable()
        self.transporte: Transporte = transporte or TransporteHttps()
        self.ahora = ahora

    # -- fichero --

    @contextlib.contextmanager
    def _abierto(self, *, esperar: bool = True) -> Iterator[dict[str, Any]]:
        """Lee el estado con el fichero bloqueado (`bandeja init` y el servidor pueden coincidir)
        y lo escribe entero al salir, con un renombrado atómico y permisos 0600. Con
        `esperar=False`, si otro lo tiene lanza `BlockingIOError` en vez de esperar."""
        self.ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.ruta.with_suffix(".lock"), "a+") as cerrojo:
            fcntl.flock(cerrojo, fcntl.LOCK_EX | (0 if esperar else fcntl.LOCK_NB))
            try:
                datos = _estado_nuevo()
                with contextlib.suppress(OSError, ValueError):
                    leidos = json.loads(self.ruta.read_text(encoding="utf-8"))
                    if isinstance(leidos, dict):
                        datos.update({k: v for k, v in leidos.items() if k in datos})
                yield datos
                fd, tmp = tempfile.mkstemp(dir=self.ruta.parent, prefix=".telemetria-")
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        json.dump(datos, f, ensure_ascii=False, indent=1)
                    os.chmod(tmp, 0o600)
                    os.replace(tmp, self.ruta)
                except BaseException:
                    with contextlib.suppress(OSError):
                        os.unlink(tmp)
                    raise
            finally:
                fcntl.flock(cerrojo, fcntl.LOCK_UN)

    @contextlib.contextmanager
    def _red(self) -> Iterator[None]:
        """Un envío o un borrado a la vez, también entre procesos. Así un DELETE nunca adelanta a un
        POST en camino: «Borrar mis datos» espera a que el envío acabe y borra después. Va aparte del
        cerrojo del estado para que retirar el consentimiento no espere a la red. No se anida."""
        self.ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.ruta.with_suffix(".red.lock"), "a+") as cerrojo:
            fcntl.flock(cerrojo, fcntl.LOCK_EX)  # se suelta al cerrar el fichero
            yield

    def _leer(self) -> dict[str, Any]:
        datos = _estado_nuevo()
        with contextlib.suppress(OSError, ValueError):
            leidos = json.loads(self.ruta.read_text(encoding="utf-8"))
            if isinstance(leidos, dict):
                datos.update({k: v for k, v in leidos.items() if k in datos})
        return datos

    # -- estado --

    @property
    def disponible(self) -> bool:
        return self.responsable.completo

    def estado(self) -> str:
        return str(self._leer()["estado"])

    def pregunta(self) -> bool:
        """¿Hay que enseñar la tarjeta de la primera vez? Solo si hay a quién mandar y no ha decidido
        (o el aviso cambió desde que dijo que sí)."""
        d = self._leer()
        if not self.disponible:
            return False
        if d["estado"] == "sin_decidir":
            return True
        return bool(d["estado"] == "activada" and d["aviso"] != AVISO_VERSION)

    def resumen(self) -> dict[str, Any]:
        d = self._leer()
        return {
            "estado": d["estado"],
            "disponible": self.disponible,
            "pregunta": self.pregunta(),
            "pendientes": len(d["pendientes"]),
            "enviados": len(d["enviados"]),
            "aviso": aviso(self.responsable),
        }

    # -- apuntar --

    def registrar(self, evento: str, **campos: Any) -> bool:
        """Apunta un evento (tras validarlo). `False` si no se apunta: rechazada, o es de uso y aún no
        decidió. Un evento que no está en la lista cerrada lanza `EventoInvalido`."""
        campos = validar(evento, campos)
        with self._abierto() as d:
            if d["estado"] == "rechazada":
                return False
            if d["estado"] == "sin_decidir" and evento not in EVENTOS_DE_INSTALACION:
                return False
            self._apuntar(d, evento, campos)
        return True

    def _apuntar(self, d: dict[str, Any], evento: str, campos: dict[str, Any]) -> None:
        d["pendientes"].append({"e": evento, "ts": _iso_min(self.ahora()), **campos})
        del d["pendientes"][:-MAX_PENDIENTES]

    def vista(self, nombre: str) -> None:
        """Cuenta una vista abierta (solo con la telemetría activada). Lo que no es del núcleo cuenta
        como «extension»: el nombre de una vista propia no sale de este equipo."""
        clave = nombre if nombre in VISTAS and nombre != "extension" else "extension"
        with self._abierto() as d:
            if d["estado"] != "activada":
                return
            hoy = self.ahora().strftime("%Y-%m-%d")
            dia = d["vistas"].setdefault(hoy, {})
            dia[clave] = min(int(dia.get(clave, 0)) + 1, 100_000)
            for viejo in sorted(d["vistas"])[:-30]:  # nunca más de 30 días acumulados
                del d["vistas"][viejo]

    def uso_run(
        self,
        tokens: Mapping[str, Mapping[str, int]] | None,
        herramientas: Mapping[str, int] | None,
        skills: Mapping[str, int] | None,
        ctx_inicio: int | None,
    ) -> None:
        """Suma un chat terminado al día de hoy (solo con la telemetría activada). Los nombres que no
        están en las listas cerradas se pasan a «otra»/«mcp»/«otro» aquí, antes de guardarse."""
        with self._abierto() as d:
            if d["estado"] != "activada" or (d["aviso"] or 0) < AVISO_USO:
                return  # el uso es de la finalidad del aviso 2: sin su sí no se cuenta
            hoy = self.ahora().strftime("%Y-%m-%d")
            dia = d["uso"].setdefault(hoy, _uso_vacio())
            dia["runs"] = min(int(dia["runs"]) + 1, 100_000)
            for modelo, t in (tokens or {}).items():
                acum = dia["modelos"].setdefault(
                    familia(modelo), {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
                )
                for c in acum:
                    acum[c] = min(acum[c] + max(0, _int(t.get(c))), 10**12)
            for nombre, n in (herramientas or {}).items():
                _sumar(dia["herramientas"], clave_herramienta(nombre), n, 1_000_000)
            for nombre, n in (skills or {}).items():
                _sumar(dia["skills"], clave_skill(nombre), n, 100_000)
            if ctx_inicio is not None and ctx_inicio > 0:
                _sumar(dia["ctx_inicio"], tramo_ctx(ctx_inicio), 1, 100_000)
            for viejo in sorted(d["uso"])[:-30]:  # nunca más de 30 días acumulados
                del d["uso"][viejo]

    def _cuenta_errores(self, d: Mapping[str, Any]) -> bool:
        return d["estado"] == "activada" and (d["aviso"] or 0) >= AVISO_ERRORES

    def error(self, donde: str, tipo: str) -> bool:
        """Suma un fallo al día de hoy (solo con el sí al aviso de los errores). Lo que no esté en las
        listas cerradas pasa a «otro» aquí, antes de guardarse. `False` si el fichero estaba ocupado
        y la cuenta no se ha apuntado."""
        donde = donde if donde in errores.DONDE else "otro"
        tipo = tipo if tipo in errores.TIPOS else "otro"
        hoy = self.ahora().strftime("%Y-%m-%d")

        def cabe(d: Mapping[str, Any]) -> bool:
            dia = d["errores"].get(hoy, {})
            n = dia.get(f"{donde} {tipo}")
            return self._cuenta_errores(d) and (
                len(dia) < ERRORES_MAX_PARES if n is None else _int(n) < ERRORES_MAX_VECES
            )

        if not cabe(self._leer()):  # en un bucle de fallos no se reescribe el fichero
            return True
        # Sin esperar: un fallo puede anotarse con este mismo hilo ya dentro del cerrojo (asyncio lo
        # hace desde el recolector de basura) y se esperaría a sí mismo. Ocupado, esa cuenta se pierde.
        try:
            with self._abierto(esperar=False) as d:
                if cabe(d):
                    par = f"{donde} {tipo}"
                    _sumar(d["errores"].setdefault(hoy, {}), par, 1, ERRORES_MAX_VECES)
                    for viejo in sorted(d["errores"])[:-30]:  # nunca más de 30 días acumulados
                        del d["errores"][viejo]
        except BlockingIOError:
            return False
        return True

    def _cuenta_respuestas(self, d: Mapping[str, Any]) -> bool:
        return d["estado"] == "activada" and (d["aviso"] or 0) >= AVISO_RESPUESTAS

    def sin_respuesta(self, motor: str, motivo: str) -> None:
        """Suma a hoy una vez que un motor no contestó (solo con el sí al aviso 5). Un motivo fuera
        de la lista no se apunta."""
        if motivo not in errores.MOTIVOS or not self._cuenta_respuestas(self._leer()):
            return
        par = f"{motor if motor in errores.MOTORES else 'otro'} {motivo}"
        with self._abierto() as d:
            if not self._cuenta_respuestas(d):
                return
            hoy = self.ahora().strftime("%Y-%m-%d")
            _sumar(d["respuestas"].setdefault(hoy, {}), par, 1, ERRORES_MAX_VECES)
            for viejo in sorted(d["respuestas"])[:-30]:  # nunca más de 30 días acumulados
                del d["respuestas"][viejo]

    def _cuenta_plugins(self, d: Mapping[str, Any]) -> bool:
        return d["estado"] == "activada" and (d["aviso"] or 0) >= AVISO_PLUGINS

    def plugins_estado(self, instalados: Iterable[str], favoritos: Iterable[str]) -> None:
        """Cuáles de los que vienen con la Bandeja tiene puestos y en favoritos. Los demás se
        descartan aquí, antes de guardarse."""
        estado = {
            "instalados": sorted(set(instalados) & set(PLUGINS)),
            "favoritos": sorted(set(favoritos) & set(PLUGINS)),
        }
        antes = self._leer()
        if not self._cuenta_plugins(antes) or antes["plugins"] == estado:
            return
        with self._abierto() as d:
            if self._cuenta_plugins(d):
                d["plugins"] = estado

    def cifras_plugins(self) -> dict[str, dict[str, int]]:
        """Cuántas instalaciones tienen cada plugin. Solo lo pide quien aporta a la cuenta."""
        if not self.disponible or not self._cuenta_plugins(self._leer()):
            return {}
        try:
            datos = json.loads(self.transporte.leer(self.responsable.endpoint))["plugins"]
            return {
                p: {k: int(datos[p][k]) for k in ("instalaciones", "favoritos")}
                for p in PLUGINS
                if p in datos
            }
        except (*_FALLOS_RED, KeyError, TypeError) as e:
            log.info(i18n.t("telemetria: sin cifras de plugins (%s)"), type(e).__name__)
            return {}

    def init_paso(self, nombre: str, resultado: str) -> None:
        paso = nombre if nombre in PASOS_INIT else "otro"
        self.registrar("init_paso", paso=paso, resultado=resultado)

    def init_fin(self, ok: bool) -> None:
        self.registrar("init_fin", resultado="ok" if ok else "falla")
        if ok:
            with self._abierto() as d:
                if d["estado"] != "rechazada":
                    d["init_fin_ok"] = _iso_min(self.ahora())

    def primer_chat(self) -> None:
        """El primer run que acaba bien. Se apunta una sola vez en la vida de esta instalación."""
        with self._abierto() as d:
            if d["estado"] == "rechazada" or d["primer_chat"]:
                return
            d["primer_chat"] = True
            desde = d["init_fin_ok"]
            if not desde:
                return
            try:
                t0 = datetime.strptime(desde, "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC)
            except ValueError:
                return
            minutos = max(0, int((self.ahora() - t0).total_seconds() // 60))
            self._apuntar(d, "primer_chat", {"min_desde_init": min(minutos, 525_600)})

    def al_arrancar(self) -> None:
        """Compara la versión con la de la última vez: si cambió, apunta la actualización."""
        with self._abierto() as d:
            antes = d["version_vista"]
            d["version_vista"] = __version__
            if (
                d["estado"] != "rechazada"
                and antes
                and antes != __version__
                and _version(antes)
                and _version(__version__)
            ):
                self._apuntar(d, "actualizacion", {"desde": antes, "a": __version__})

    # -- decidir --

    def activar(self) -> None:
        if not self.disponible:
            raise ValueError(
                i18n.t("esta copia de Scroll Builder no trae a dónde enviar: no se puede activar")
            )
        with self._abierto() as d:
            d["estado"] = "activada"
            d["id"] = d["id"] or str(uuid.uuid4())
            d["decidida"] = _iso_min(self.ahora())
            d["aviso"] = AVISO_VERSION

    def rechazar(self) -> None:
        """No, gracias (o retirar el consentimiento sin pedir el borrado en el servidor): queda la
        decisión y, si la hubo activada, los identificadores usados, solo para poder pedir su
        borrado más adelante."""
        with self._abierto() as d:
            self._retirar(d)

    def _retirar(self, d: dict[str, Any]) -> None:
        anteriores = _ids(d["ids_anteriores"], d["id"])
        pendientes = _ids(d["borrado_pendiente"])
        d.clear()
        d.update(_estado_nuevo())
        d["estado"] = "rechazada"
        d["decidida"] = _iso_min(self.ahora())
        d["ids_anteriores"] = anteriores
        d["borrado_pendiente"] = pendientes

    def borrar(self) -> bool | None:
        """Retira el consentimiento y pide al servidor que borre todo lo de cada identificador
        guardado. `True` si lo confirmó todo; `False` si queda alguno por reintentar; `None` si en
        este equipo no hay ningún identificador y por tanto no se ha pedido nada."""
        with self._abierto() as d:
            self._retirar(d)
            pedir = _ids(d["borrado_pendiente"], d["ids_anteriores"])
            d["borrado_pendiente"] = pedir
            d["ids_anteriores"] = []
        if not pedir:
            return None
        return self.reintentar_borrado()

    def reintentar_borrado(self) -> bool:
        """Pide los borrados pendientes; cada identificador se olvida cuando el servidor confirma."""
        confirmados = True
        with self._red():
            for id_ in _ids(self._leer()["borrado_pendiente"]):
                try:
                    self.transporte.borrar(self.responsable.endpoint, id_)
                except _FALLOS_RED as e:
                    log.info(
                        i18n.t("telemetria: no se pudo pedir el borrado (%s); se reintenta"),
                        type(e).__name__,
                    )
                    confirmados = False
                    continue
                with self._abierto() as d:
                    d["borrado_pendiente"] = [i for i in _ids(d["borrado_pendiente"]) if i != id_]
        return confirmados

    # -- enviar --

    def _preparar(self, d: dict[str, Any]) -> list[dict[str, Any]]:
        """Los eventos del próximo envío: lo apuntado más lo que sale de resumir (`activo` de hoy y
        las vistas de los días ya cerrados). No cambia `d`."""
        eventos = [e for e in d["pendientes"] if _es_valido(e)]  # un fichero tocado a mano no cuela
        if d["estado"] != "activada":
            return eventos[:MAX_POR_ENVIO]
        ahora = self.ahora()
        hoy = ahora.strftime("%Y-%m-%d")
        if d["ultimo_activo"] != hoy:
            eventos.append({"e": "activo", "ts": _iso_min(ahora)})
        estado = d["plugins"] if self._cuenta_plugins(d) else None
        if estado and d["plugins_enviado"] != {"mes": hoy[:7], **estado}:
            ev = {"e": "plugins", "ts": _iso_min(ahora), **estado}
            if _es_valido(ev):  # un fichero tocado a mano no cuela
                eventos.append(ev)
        for dia in sorted(d["vistas"]):
            if dia < hoy and d["vistas"][dia]:
                eventos.append(
                    {"e": "vistas_dia", "ts": _iso_min(ahora), "dia": dia, "n": d["vistas"][dia]}
                )
        # El uso solo sale con el sí al aviso actual; la hora es la del cierre del día, así que un
        # reenvío (si la respuesta se perdió) es idéntico y el servidor no lo duplica.
        base = eventos[:MAX_POR_ENVIO]
        uso = []
        for dia in sorted(d["uso"]) if (d["aviso"] or 0) >= AVISO_USO else []:
            u = d["uso"][dia]
            ev = {"e": "uso_dia", "ts": f"{dia}T23:59Z", "dia": dia, **u}
            if dia < hoy and u.get("runs") and _es_valido(ev):  # un fichero tocado a mano no cuela
                uso.append(ev)
        for dia in sorted(d["errores"]) if self._cuenta_errores(d) else []:
            n = [
                dict(zip(("donde", "tipo"), par.split(" ", 1), strict=False), veces=veces)
                for par, veces in sorted(d["errores"][dia].items())
            ]
            ev = {"e": "errores_dia", "ts": f"{dia}T23:59Z", "dia": dia, "n": n}
            if dia < hoy and _es_valido(ev):  # un fichero tocado a mano no cuela
                uso.append(ev)
        for dia in sorted(d["respuestas"]) if self._cuenta_respuestas(d) else []:
            n = [
                dict(zip(("motor", "motivo"), par.split(" ", 1), strict=False), veces=veces)
                for par, veces in sorted(d["respuestas"][dia].items())
            ]
            ev = {"e": "respuestas_dia", "ts": f"{dia}T23:59Z", "dia": dia, "n": n}
            if dia < hoy and _es_valido(ev):  # un fichero tocado a mano no cuela
                uso.append(ev)
        # Sin red durante semanas el envío crece: sale lo que cabe y el resto, en la vuelta siguiente.
        tamano = len(json.dumps(base, separators=(",", ":"), ensure_ascii=False)) + 400
        for ev in uso[: MAX_POR_ENVIO - len(base)]:
            tamano += len(json.dumps(ev, separators=(",", ":"), ensure_ascii=False)) + 1
            if tamano > CUERPO_MAX:
                break
            base.append(ev)
        return base

    def cuerpo_siguiente(self) -> dict[str, Any]:
        """Exactamente lo que se enviaría ahora («ver lo que enviaré»)."""
        d = self._leer()
        return {
            "esquema": ESQUEMA,
            "id": d["id"],
            "version": __version__,
            "so": sistema(),
            "py": f"{sys.version_info.major}.{sys.version_info.minor}",
            "eventos": self._preparar(d),
        }

    def ya_enviado(self) -> list[dict[str, Any]]:
        return list(self._leer()["enviados"])

    def enviar(self) -> int:
        """Manda lo que haya (si está activada y hay a dónde). Devuelve cuántos eventos salieron;
        un fallo de red no pierde nada: se reintenta en la próxima vuelta."""
        if not self.disponible:
            return 0
        self.reintentar_borrado()
        with self._red():  # el estado se lee ya dentro: si se retiró mientras esperaba, no sale
            return self._enviar_lo_pendiente()

    def _enviar_lo_pendiente(self) -> int:
        d = self._leer()
        if d["estado"] != "activada" or not d["id"]:
            self._caducar()
            return 0
        cuerpo = self.cuerpo_siguiente()
        if not cuerpo["eventos"]:
            return 0
        datos = json.dumps(cuerpo, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(datos) > CUERPO_MAX:  # no debería pasar con la lista cerrada; si pasa, no sale
            log.warning(i18n.t("telemetria: el envío pesa %d bytes; no se manda"), len(datos))
            return 0
        try:
            self.transporte.enviar(self.responsable.endpoint, datos)
        except _FALLOS_RED as e:
            log.info(i18n.t("telemetria: no se pudo enviar (%s); se reintenta"), type(e).__name__)
            return 0
        enviados = cuerpo["eventos"]
        with self._abierto() as d2:
            if d2["estado"] != "activada" or d2["id"] != cuerpo["id"]:
                return 0  # la persona la retiró mientras viajaba: no se apunta nada
            hoy = self.ahora().strftime("%Y-%m-%d")
            if any(e["e"] == "activo" for e in enviados):
                d2["ultimo_activo"] = hoy
            for ev in enviados:
                if ev["e"] == "vistas_dia":
                    d2["vistas"].pop(ev["dia"], None)
                if ev["e"] == "uso_dia":
                    d2["uso"].pop(ev["dia"], None)
                if ev["e"] == "errores_dia":
                    d2["errores"].pop(ev["dia"], None)
                if ev["e"] == "respuestas_dia":
                    d2["respuestas"].pop(ev["dia"], None)
                if ev["e"] == "plugins":
                    estado = {k: ev[k] for k in ("instalados", "favoritos")}
                    d2["plugins_enviado"] = {"mes": hoy[:7], **estado}
            resumidos = (
                "activo",
                "plugins",
                "vistas_dia",
                "uso_dia",
                "errores_dia",
                "respuestas_dia",
            )
            n_pend = sum(1 for e in enviados if e["e"] not in resumidos)
            validos = [
                e for e in d2["pendientes"] if _es_valido(e)
            ]  # y a la basura lo tocado a mano
            d2["pendientes"] = validos[n_pend:]
            d2["enviados"] = (d2["enviados"] + enviados)[-MAX_ENVIADOS:]
        return len(enviados)

    def _caducar(self) -> None:
        """Lo apuntado antes de decidir no se guarda para siempre."""
        limite = _iso_min(self.ahora() - CADUCA_SIN_DECIDIR)
        with self._abierto() as d:
            if d["estado"] == "sin_decidir":
                d["pendientes"] = [e for e in d["pendientes"] if e["ts"] >= limite]


# --- el aviso (una sola fuente: la web lo pinta tal cual) ---------------------------------------


def aviso(r: Responsable) -> dict[str, Any]:
    """El texto que ve la persona antes de decidir (RGPD art. 13, por capas). Lo aprueba quien
    responde del tratamiento; si cambia lo que se manda, sube `AVISO_VERSION`."""
    return {
        "version": AVISO_VERSION,
        "titulo": i18n.t("¿Me ayudas a mejorar Scroll Builder?"),
        "resumen": (
            i18n.t(
                "Scroll Builder mejora cada semana y queremos saber con datos, no "
                "a ojo, si cada cambio te lo pone más fácil. Si dices que sí, "
                "cuenta unas pocas cosas sin contenido: si se instaló bien, cuánto "
                "se usa, qué skills y herramientas se usan más, cuántos tokens "
                "cuesta cada conversación, si una actualización mejora o empeora "
                "el uso, qué plugins de Scroll Builder se usan y cuántas veces falla "
                "cada parte o no te responde Claude o Codex, para arreglarlo. Nada de lo que "
                "escribes. Está apagada hasta que digas que sí y la quitas cuando "
                "quieras."
            )
        ),
        "se_manda": [
            i18n.t(
                "Un identificador aleatorio que se crea al activar (no es tu "
                "usuario, tu cuenta ni tu equipo)."
            ),
            i18n.t(
                "La versión de Scroll Builder, tu sistema (Linux, Mac o WSL) y la "
                "versión de Python."
            ),
            i18n.t(
                "Qué pasos de la instalación salieron bien o mal (python, uv, "
                "claude, config, usuario, servicio, web, login), sin mensajes. En «claude» "
                "cuenta si está instalado y si tiene la sesión iniciada."
            ),
            i18n.t("Los minutos entre terminar la instalación y tu primer chat respondido."),
            i18n.t("Las actualizaciones (versión de antes y de ahora)."),
            i18n.t(
                "Que Scroll Builder estuvo en marcha cada día y cuántas veces "
                "abriste sus pantallas: Bandeja, Chat, Ajustes, En directo y "
                "Tareas, por su nombre; el Feed, los plugins y cualquier otra, "
                "juntas como «extension», sin su nombre."
            ),
            i18n.t(
                "Cada día, solo con números: cuántas respuestas de Claude "
                "recibiste, cuántos tokens gastaste por familia de modelo (Opus, "
                "Sonnet, Haiku), cuántas veces se usó cada herramienta de Claude "
                "Code y "
            )
            + _frase_skills()
            + i18n.t(
                " y lo grande que era el contexto al empezar una conversación nueva, en tramos."
            ),
            i18n.t(
                "Cuáles de los plugins que vienen con Scroll Builder tienes "
                "instalados o con tu estrella (ninguno más)."
            ),
            i18n.t(
                "Cada día, los fallos de Scroll Builder: en qué módulo o pantalla "
                "propia, de qué tipo (por ejemplo, TypeError) y cuántas veces. Lo de "
                "una extensión o un plugin cuenta como «extension», sin su nombre."
            ),
            i18n.t(
                "Cada día, cuántas veces Claude, Codex u otro motor no te respondió y "
                "por qué, de una lista cerrada: no arrancó, se cortó, tardó demasiado, "
                "el servicio estaba saturado, no está instalado, no has iniciado sesión "
                "o llegaste a tu límite de uso."
            ),
        ],
        "nunca": [
            i18n.t(
                "Lo que escribes o te contesta Claude, ni los nombres de tus "
                "proyectos, conversaciones, skills, plugins o pantallas propias."
            ),
            i18n.t(
                "Rutas de tu equipo, claves, tu usuario ni el nombre de tu equipo. "
                "Tu IP no se guarda con los datos"
            )
            + (f" ({i18n.t(r.encargado_ip)})" if r.encargado_ip else "")
            + ".",
            i18n.t(
                "Nada que identifique tu cuenta de Anthropic u OpenAI (correo, plan, "
                "claves), ni lo que hay dentro de tus sesiones de Claude Code o Codex."
            ),
            i18n.t(
                "De un fallo, ni su mensaje ni su traza, la línea, la ruta, la URL o "
                "cualquier texto."
            ),
        ],
        "para_que": (
            i18n.t(
                "Para detectar y arreglar fallos, ver qué te impide recibir respuesta, "
                "medir si Scroll Builder se instala "
                "y se actualiza sin "
                "ayuda, cuánta gente lo usa, si cada versión nueva mejora el uso "
                "respecto a la anterior y qué se usa más y cuánto pesa cada "
                "conversación, para afinar las instrucciones y las skills de "
                "Scroll Builder, y para enseñar en cada plugin cuántas "
                "instalaciones lo tienen y cuántas le han dado su estrella (esos "
                "totales son públicos). No se usa para publicidad, ni se vende ni "
                "se cede, ni se junta con otros datos."
            )
        ),
        "base": i18n.t(
            "Tu consentimiento (RGPD art. 6.1.a). Lo retiras cuando quieras y "
            "es tan fácil como darlo."
        ),
        "responsable": {"nombre": r.nombre, "contacto": r.contacto},
        "encargado": (
            i18n.t(
                "{0} recibe y guarda los datos por cuenta del responsable "
                "(encargado del tratamiento, con contrato de encargo)."
            ).format(i18n.t(r.encargado))
            + (f" {i18n.t(r.encargado_transferencia)}" if r.encargado_transferencia else "")
            if r.encargado
            else ""
        ),
        "plazo": i18n.t(
            "Los eventos se borran del servidor a los 12 meses. Los recuentos "
            "sin identificador pueden quedar más tiempo."
        ),
        "derechos": (
            i18n.t(
                "Puedes ver lo que se enviaría («Ver lo que enviaré»), pedir que "
                "se borre todo lo tuyo («Borrar mis datos»: se retira el "
                "consentimiento y se borra en el servidor), acceder, rectificar o "
                "limitar escribiendo al contacto, y reclamar ante la Agencia "
                "Española de Protección de Datos (aepd.es)."
            )
        ),
        "politica": r.politica,
        "menores": i18n.t("Si tienes menos de 14 años, no la actives."),
    }


# --- uso desde el resto de la bandeja: nunca rompe nada -----------------------------------------


def apuntar(data_dir: Path, accion: str, *args: Any) -> None:
    """Llama a `Telemetria.<accion>(*args)` y se traga cualquier fallo: la telemetría no puede
    romper `bandeja init`, un chat ni el arranque."""
    try:
        getattr(Telemetria(data_dir), accion)(*args)
    except Exception as e:
        log.debug(i18n.t("telemetria: %s falló (%s)"), accion, type(e).__name__)
