"""Lo que una extensión añade a la llamada de voz.

La llamada del paquete trae lo que cualquiera necesita (encargar un trabajo, cambiar de vista,
anotar una mejora, el Mazo por voz, conversaciones). Lo que es de una instalación concreta (leer
los recursos del equipo, valorar un resultado, avisos propios) entra por **un solo campo de
`Extension`**, `llamada`, una función `Nucleo -> AporteLlamada`. `Registro.llamada(nucleo)` junta lo
de todas las extensiones y lo valida; el paquete no importa nada de quien lo usa.

Por qué un campo y no registros globales (como `mazo_voz.registrar_*`): el campo pasa por
`Registro`, que valida los nombres y no deja estado compartido entre tests ni entre instancias.

Reglas que importan al prompt de la llamada:
- **Lo que añaden las extensiones va al final**: sus herramientas, detrás de las del paquete en las
  `functionDeclarations`, y sus acciones del Mazo, detrás de las del paquete en el `enum` de la
  herramienta `mazo`, en el orden de las extensiones. Así, quien no usa extensiones obtiene el mismo
  prompt, byte a byte, que antes de partir la llamada.
- **El nombre de la persona** (cómo la llama la voz) no viaja aquí: tiene una sola fuente,
  `mazo_preferencias.registrar_usuario`.

Este módulo no importa `bandeja.extensiones` más que para los tipos (el ciclo se rompe con
`TYPE_CHECKING`).
"""

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from bandeja.extensiones import Nucleo
    from bandeja.mazo_voz import Carta
    from bandeja.store import Store

log = logging.getLogger("bandeja.llamada")

FUENTE_VOZ_POR_DEFECTO = "usuario:voz"
# `source` de las tareas encargadas por voz: «<quién>:voz» (minúsculas, cifras, «-» y «_»).
_FUENTE = re.compile(r"[a-z0-9_-]+:[a-z0-9_-]+")
# Nombre de una herramienta o de una acción: es un identificador de función de Gemini y, en las
# herramientas, el último trozo de `POST /api/llamada/live/<nombre>`.
_NOMBRE = re.compile(r"[a-z][a-z0-9_]{0,47}")
NIVELES = (0, 1, 2, 3)

# Los nombres que el paquete ya usa y una extensión no puede quitar. Primero, las rutas de
# `/api/llamada/live/*` (la herramienta `x` es `POST …/live/x`; cada motor abre `WS …/live/<id>`)…
RUTAS_LLAMADA = frozenset(
    {
        "token",
        "eventos",
        "eventos-store",
        "permiso",
        "audio",
        "mejora",
        "fin",
        "encargo",
        "voz-tiempo",
        "consulta",
        "mazo",
        "tarea",
        "conversacion",
        "conversaciones",
        "integraciones",
        "preferencia",
        "gemini",
        "qwen",
        "openrouter",
        "falso",
    }
)
# …y las herramientas con las que sale la llamada del paquete (no son rutas, pero repetir el nombre
# declararía dos funciones iguales).
HERRAMIENTAS_PAQUETE = frozenset(
    {"encargar", "cambiar_vista", "anotar_mejora", "consultar", "abrir_conversacion"}
)
RESERVADOS = RUTAS_LLAMADA | HERRAMIENTAS_PAQUETE
# Lo que `consultar` ya sabe leer en el paquete, y las acciones de `mazo` con las que sale.
CONSULTAS_PAQUETE = frozenset({"mazo", "conversaciones", "proyecto", "suscripcion", "tarea"})
ACCIONES_PAQUETE = frozenset(
    {
        "siguiente",
        "anterior",
        "mostrar",
        "aceptar",
        "descartar",
        "mas_tarde",
        "elegir",
        "decide_equipo",
        "responder",
        "confirmar",
        "deshacer",
        "volver",
        "repetir",
    }
)

# Las propiedades con las que sale la herramienta `mazo` (una extensión no las puede redefinir).
PARAMETROS_MAZO_PAQUETE = frozenset(
    {
        "accion",
        "posicion",
        "ref",
        "opcion",
        "texto",
        "tema",
        "cuando",
        "proyecto",
        "tipo",
        "estado",
    }
)

Resultado = Mapping[str, Any]


@dataclass(frozen=True)
class ContextoLlamada:
    """Lo que el paquete sabe al armar el setup de una llamada, para que una extensión pueda
    añadir texto al prompt (`AporteLlamada.instrucciones`) según dónde está la persona."""

    proyectos: Sequence[Mapping[str, str]] = ()  # `{id, nombre}` de cada proyecto
    vistas: Sequence[Mapping[str, str]] = ()  # `{id, nombre}` de cada pantalla a la que se puede ir
    conversacion: Mapping[str, Any] | None = None  # la abierta: `{titulo, scope, hilo, tarea}`
    preferencias: str = ""  # lo que la persona ya dijo de cómo hablarle (ya va en el prompt)


@dataclass(frozen=True)
class HerramientaVoz:
    """Una herramienta más de la voz.

    `declaracion` es la `functionDeclaration` en el formato de Gemini (el puente de Qwen la traduce)
    y su `name` es `nombre`. `llamar(nucleo, argumentos)` devuelve la respuesta que la voz lee (un
    dict con `ok` y `texto`, como las del paquete), directa o como corrutina. `nivel`: 0 lectura ·
    1 reversible con «deshaz» · 2 pide «sí» · 3 solo pantalla (sin efecto en el servidor)."""

    nombre: str
    declaracion: Mapping[str, Any]
    llamar: Callable[[Nucleo, Mapping[str, Any]], Resultado | Awaitable[Resultado]]
    nivel: int = 0


@dataclass(frozen=True)
class ConsultaVoz:
    """Amplía `consultar` con otra cosa que leer en voz alta (p. ej. los recursos del equipo).
    `clave` es el valor de `que`; `descripcion` se suma a la de la herramienta; `leer(nucleo,
    argumentos)` devuelve el texto que se lee, ya corto y sin jerga. Con `clave` «en_marcha» no
    sustituye a la lectura del paquete: lo suyo se lee detrás (si no se pregunta por un
    proyecto)."""

    clave: str
    descripcion: str
    leer: Callable[[Nucleo, Mapping[str, Any]], str]


@dataclass(frozen=True)
class ContextoMazoVoz:
    """Lo que el paquete le da a una `AccionMazoVoz` (no tiene `Nucleo`: las acciones se ejecutan
    dentro de la llamada, con el store y la hora de la llamada).

    `cartas` son las que la voz conoce, en el orden de la pantalla; `ver(carta)` es esa carta
    contada como la cuenta la voz (`{ok, key, texto, …}`): una acción que rechaza algo la suma a
    su respuesta (`{**ctx.ver(carta), "ok": False, "texto": …}`) para que la pantalla la ponga
    arriba y la voz la tenga delante."""

    store: Store
    ahora: Callable[[], datetime]
    cartas: Sequence[Carta]
    ver: Callable[[Carta], Resultado]


@dataclass(frozen=True)
class AccionMazoVoz:
    """Amplía `mazo` con otra acción sobre la carta en curso (p. ej. valorar un resultado).

    Siguen las dos fases del paquete (la voz propone y la persona confirma, o «deshaz»):
    - `planear(ctx, carta, argumentos)`: comprueba que la acción procede y devuelve
      `{"ok": False, "texto": …}` si no (la voz dice el texto, y la carta sigue); o
      `{"ok": True, "texto": "Entendido: …", "compromiso": {…}}` con lo que va a hacer: el paquete
      lo lee, lo retiene unos segundos y lo manda de vuelta a `ejecutar` (el `compromiso` se suma
      a `{accion, key}` y vuelve entre los `argumentos`). Si la acción actúa sobre otra carta que la
      visible (la que la voz nombró), la devuelve en `key`; `corto` es lo que la pantalla enseña
      tras el verbo (por defecto, el título de la carta);
    - `ejecutar(ctx, carta, argumentos)`: lo hace de verdad, tras la espera o el «sí» (debe volver
      a comprobar lo que `planear` comprobó: la carta puede haber cambiado). Devuelve
      `{"ok": False, "texto": …}` si no puede (la carta sigue); `{"ok": True, "hecho": True,
      "texto": …}` si hecho y la carta sigue en el Mazo; o `{"ok": True, "texto": …, "deshacer":
      {"url": …, "body": …}}` si hecho y la carta sale (el paquete pasa a la siguiente y añade el
      «Quedan N»; `deshacer` es la ruta con la que el Mazo lo deshace, o nada).
    `argumentos` es el cuerpo que manda la voz (`actual`, `texto`, `nota`, `dicho`…).

    `palabras` son las órdenes habladas que bastan para ejecutarla sin repetirla; sin ellas, una
    orden de una o dos palabras se repite y espera su «sí» (puede ser ruido o eco).
    `exige_dicho`: si es False, no se comprueba lo que dijo la persona. `uso` es cómo se anota lo
    que la voz hace con una carta en el registro de uso del Mazo (`None`: como una respuesta).

    **Cartas sensibles:** por defecto el paquete rechaza la acción (antes de `planear`) sobre una
    carta que la voz no resuelve: la que el agente marcó legal o irreversible, la que habla de
    firmar, pagar o borrar, o la que la voz no sabe contestar (`herramientas.motivo_no_por_voz`),
    igual que con `aceptar` o `responder`. Una acción que **no contesta** la carta (apuntar una
    opinión, apartarla) o que actúa sobre otro tipo de carta (un resultado por valorar no es
    «contestable») pone `sin_filtro_sensible=True` y lo comprueba ella en `planear`."""

    nombre: str
    planear: Callable[[ContextoMazoVoz, Carta, Mapping[str, Any]], Resultado]
    ejecutar: Callable[
        [ContextoMazoVoz, Carta, Mapping[str, Any]], Resultado | Awaitable[Resultado]
    ]
    palabras: frozenset[str] = frozenset()
    exige_dicho: bool = True
    uso: str | None = None
    sin_filtro_sensible: bool = False


@dataclass(frozen=True)
class DeclaracionMazoVoz:
    """Lo que una extensión suma a la declaración de la herramienta `mazo` (lo que Gemini lee).

    `descripcion`: se suma a la descripción de la herramienta, tras lo del paquete (cada trozo
    acaba en un espacio); `parametros`: propiedades nuevas (`{nombre: declaración}`), tras `texto`
    y en este orden; `notas`: texto que se suma a la descripción de una propiedad del paquete
    (`{"texto": " Con `valorar`: …"}`), tal cual: con su espacio inicial."""

    descripcion: str = ""
    parametros: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    notas: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class AporteLlamada:
    """Lo que una extensión suma a la llamada. Todo es opcional.

    `mazo`: cómo se declaran sus `acciones_mazo` (descripción y parámetros de `mazo`).
    `fuente_voz`: el `source` de las tareas que la voz encarga (por defecto «usuario:voz»; una
    instalación con datos anteriores pone el suyo y no migra nada).
    `cierre_encargo`: lo que se añade al final de la descripción de un encargo por voz (con su
    espacio inicial): qué pasa cuando el agente lo cierra.
    `instrucciones`: texto de más al final del prompt (con sus saltos de línea).
    `es_encargo`: qué tarea cuenta como un encargo hecho por voz.
    `eventos(nucleo, ahora)`: avisos a la voz de lo que ha pasado (`{id, texto, …}`).
    `al_colgar(nucleo, llamada)`: al terminar, con el documento de la llamada (p. ej. minutos)."""

    herramientas: Sequence[HerramientaVoz] = ()
    consultas: Sequence[ConsultaVoz] = ()
    acciones_mazo: Sequence[AccionMazoVoz] = ()
    mazo: DeclaracionMazoVoz = field(default_factory=DeclaracionMazoVoz)
    fuente_voz: str = FUENTE_VOZ_POR_DEFECTO
    cierre_encargo: str = ""
    instrucciones: Callable[[Nucleo, ContextoLlamada], str] | None = None
    es_encargo: Callable[[Mapping[str, Any]], bool] | None = None
    eventos: Callable[[Nucleo, datetime], Sequence[Mapping[str, Any]]] | None = None
    al_colgar: Callable[[Nucleo, Mapping[str, Any]], None] | None = None


def _valida_nombre(nombre: str, que: str, de: str) -> None:
    if not isinstance(nombre, str) or not _NOMBRE.fullmatch(nombre):
        raise ValueError(
            f"extensión {de}: {que} {nombre!r} no vale (minúsculas, cifras y «_»; con letra)"
        )


def _valida(de: str, aporte: AporteLlamada) -> None:
    for h in aporte.herramientas:
        _valida_nombre(h.nombre, "herramienta de voz", de)
        if h.nombre in RESERVADOS:
            raise ValueError(
                f"extensión {de}: la herramienta de voz {h.nombre!r} choca con una ruta o una "
                "herramienta de la llamada"
            )
        if h.nivel not in NIVELES:
            raise ValueError(f"extensión {de}: herramienta {h.nombre}: nivel {h.nivel!r} no vale")
        if h.declaracion.get("name") != h.nombre or not h.declaracion.get("description"):
            raise ValueError(
                f"extensión {de}: herramienta {h.nombre}: la declaración necesita `name` igual al "
                "nombre y una `description`"
            )
    for c in aporte.consultas:
        _valida_nombre(c.clave, "consulta de voz", de)
        if c.clave in CONSULTAS_PAQUETE:
            raise ValueError(f"extensión {de}: la consulta {c.clave!r} ya la lee la llamada")
    for a in aporte.acciones_mazo:
        _valida_nombre(a.nombre, "acción del Feed por voz", de)
        if a.nombre in ACCIONES_PAQUETE:
            raise ValueError(f"extensión {de}: la acción {a.nombre!r} del Feed ya existe")
    for nombre in aporte.mazo.parametros:
        _valida_nombre(nombre, "parámetro de `mazo`", de)
        if nombre in PARAMETROS_MAZO_PAQUETE:
            raise ValueError(f"extensión {de}: el parámetro {nombre!r} de `mazo` ya existe")
    for nombre in aporte.mazo.notas:
        if nombre not in PARAMETROS_MAZO_PAQUETE:
            raise ValueError(
                f"extensión {de}: `mazo` no tiene un parámetro {nombre!r} al que sumar"
            )
    if not _FUENTE.fullmatch(aporte.fuente_voz):
        raise ValueError(
            f"extensión {de}: fuente_voz {aporte.fuente_voz!r} no vale (se espera «quien:voz»)"
        )


def _sin_repetir(de: str, vistos: dict[str, str], nombre: str, que: str) -> None:
    if nombre in vistos:
        raise ValueError(f"{que} repetida: {nombre!r} (extensiones {vistos[nombre]} y {de})")
    vistos[nombre] = de


def juntar(aportes: Sequence[tuple[str, AporteLlamada]]) -> AporteLlamada:
    """Une lo que aportan las extensiones (`(nombre de la extensión, aporte)`, en su orden).

    Rechaza con `ValueError` un nombre mal formado, uno que el paquete ya usa (`RESERVADOS`,
    `CONSULTAS_PAQUETE`, `ACCIONES_PAQUETE`), uno repetido entre extensiones, y dos `fuente_voz`
    distintas. Los ganchos de función se combinan: los de texto se concatenan y los de aviso se
    llaman todos; el fallo de uno no calla a los demás."""
    herramientas: dict[str, str] = {}
    consultas: dict[str, str] = {}
    acciones: dict[str, str] = {}
    parametros_mazo: dict[str, str] = {}
    fuentes: dict[str, str] = {}
    hs: list[HerramientaVoz] = []
    cs: list[ConsultaVoz] = []
    acs: list[AccionMazoVoz] = []
    descripcion_mazo: list[str] = []
    cierres: list[str] = []
    props_mazo: dict[str, Mapping[str, Any]] = {}
    notas_mazo: dict[str, str] = {}
    instrucciones: list[tuple[str, Callable[[Nucleo, ContextoLlamada], str]]] = []
    es_encargo: list[tuple[str, Callable[[Mapping[str, Any]], bool]]] = []
    eventos: list[tuple[str, Callable[[Nucleo, datetime], Sequence[Mapping[str, Any]]]]] = []
    al_colgar: list[tuple[str, Callable[[Nucleo, Mapping[str, Any]], None]]] = []
    for de, aporte in aportes:
        if not isinstance(aporte, AporteLlamada):
            raise TypeError(f"extensión {de}: `llamada` debe devolver un AporteLlamada")
        _valida(de, aporte)
        for h in aporte.herramientas:
            _sin_repetir(de, herramientas, h.nombre, "herramienta de voz")
            hs.append(h)
        for c in aporte.consultas:
            _sin_repetir(de, consultas, c.clave, "consulta de voz")
            cs.append(c)
        for a in aporte.acciones_mazo:
            _sin_repetir(de, acciones, a.nombre, "acción del Feed por voz")
            acs.append(a)
        descripcion_mazo.append(aporte.mazo.descripcion)
        cierres.append(aporte.cierre_encargo)
        for nombre, decl in aporte.mazo.parametros.items():
            _sin_repetir(de, parametros_mazo, nombre, "parámetro de `mazo`")
            props_mazo[nombre] = decl
        for nombre, nota in aporte.mazo.notas.items():
            notas_mazo[nombre] = notas_mazo.get(nombre, "") + nota
        if aporte.fuente_voz != FUENTE_VOZ_POR_DEFECTO:
            fuentes.setdefault(aporte.fuente_voz, de)
        if aporte.instrucciones is not None:
            instrucciones.append((de, aporte.instrucciones))
        if aporte.es_encargo is not None:
            es_encargo.append((de, aporte.es_encargo))
        if aporte.eventos is not None:
            eventos.append((de, aporte.eventos))
        if aporte.al_colgar is not None:
            al_colgar.append((de, aporte.al_colgar))
    if len(fuentes) > 1:
        raise ValueError(
            "fuente_voz distinta en varias extensiones: "
            + ", ".join(f"{f!r} ({de})" for f, de in fuentes.items())
        )
    return AporteLlamada(
        herramientas=tuple(hs),
        consultas=tuple(cs),
        acciones_mazo=tuple(acs),
        mazo=DeclaracionMazoVoz("".join(descripcion_mazo), props_mazo, notas_mazo),
        fuente_voz=next(iter(fuentes), FUENTE_VOZ_POR_DEFECTO),
        cierre_encargo="".join(cierres),
        instrucciones=_texto(instrucciones) if instrucciones else None,
        es_encargo=_alguna(es_encargo) if es_encargo else None,
        eventos=_avisos(eventos) if eventos else None,
        al_colgar=_todas(al_colgar) if al_colgar else None,
    )


def _texto(
    fns: list[tuple[str, Callable[[Nucleo, ContextoLlamada], str]]],
) -> Callable[[Nucleo, ContextoLlamada], str]:
    def unido(nucleo: Nucleo, ctx: ContextoLlamada) -> str:
        partes: list[str] = []
        for de, fn in fns:
            try:
                partes.append(str(fn(nucleo, ctx) or ""))
            except Exception:
                log.exception("extensión %s: instrucciones de la llamada", de)
        return "".join(partes)

    return unido


def _alguna(
    fns: list[tuple[str, Callable[[Mapping[str, Any]], bool]]],
) -> Callable[[Mapping[str, Any]], bool]:
    def alguna(tarea: Mapping[str, Any]) -> bool:
        for de, fn in fns:
            try:
                if fn(tarea):
                    return True
            except Exception:
                log.exception("extensión %s: es_encargo", de)
        return False

    return alguna


def _avisos(
    fns: list[tuple[str, Callable[[Nucleo, datetime], Sequence[Mapping[str, Any]]]]],
) -> Callable[[Nucleo, datetime], Sequence[Mapping[str, Any]]]:
    def avisos(nucleo: Nucleo, ahora: datetime) -> Sequence[Mapping[str, Any]]:
        out: list[Mapping[str, Any]] = []
        for de, fn in fns:
            try:
                out.extend(fn(nucleo, ahora))
            except Exception:
                log.exception("extensión %s: eventos de la llamada", de)
        return out

    return avisos


def _todas(
    fns: list[tuple[str, Callable[[Nucleo, Mapping[str, Any]], None]]],
) -> Callable[[Nucleo, Mapping[str, Any]], None]:
    def todas(nucleo: Nucleo, llamada: Mapping[str, Any]) -> None:
        for de, fn in fns:
            try:
                fn(nucleo, llamada)
            except Exception:
                log.exception("extensión %s: al colgar la llamada", de)

    return todas


async def resolver(valor: Resultado | Awaitable[Resultado]) -> Resultado:
    """La respuesta de una herramienta, sea directa o una corrutina."""
    if inspect.isawaitable(valor):
        return await valor
    return valor
