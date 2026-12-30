"""Las tareas automáticas: Claude trabaja solo las tareas listas y otra conversación revisa cada
entrega. Apagadas de serie; el usuario las enciende proyecto a proyecto en «En directo».

El planificador llama a `pasada`, que junta piezas que ya existen (`bandeja.tareas`, `ciclo` y
`revision`) y les pone los frenos:

- **Nunca dos lanzadores:** si una extensión cargada declara `lanza_tareas`, aquí no se hace nada.
- **Reparto entre proyectos:** con dos o más encendidos, el siguiente hueco es del que va más
  atrasado respecto a su parte (`bandeja.cuotas`, `config/reparto`); sin nada elegido, a partes
  iguales. Lo que uno no puede gastar lo aprovechan los demás; a 0 %, nada.
- **Apagado:** sin proyectos encendidos ni nada a medias, solo se leen sus dos documentos.
- **A la vez:** de 1 a 3, o más si la persona pone un máximo propio (`config/concurrencia`),
  contando las revisiones y lo que ya corre (`ciclo.en_marcha`).
- **Equipo:** por encima de 3, o con un tope de RAM o de GPU puesto, no arranca lo que no cabe.
- **Apagado total** (`bandeja.apagado`): además de no arrancar, para lo que corre y no revisa.
- **Solo la carpeta del proyecto** (`solo_carpeta`): encendido no arranca, revisa ni reanuda nada,
  porque sin terminal cada intento fallaría.
- **Uso:** no arranca nada al llegar al límite semanal elegido, con la ventana de 5 h agotada ni
  sin un dato de uso reciente. Solo se lanza con Claude, que es de quien se mide el uso.
- **Repartir en la semana** (apagado de serie): encendido, tampoco arranca nada con el uso semanal
  por encima de la parte del límite que toca a esa altura de la semana (`parte_que_toca`).
- **Veto u objetivo parado puesto a mitad:** lo automático que corre se corta y queda en pausa,
  con el motivo. No se reanuda mientras la orden siga puesta.
- **Intentos:** 3 por tarea y 3 revisiones por trabajo; al llegar, una pregunta al usuario, y su
  respuesta abre una cuenta nueva. Cuenta toda conversación que llegó a trabajar, falle por lo que
  falle. La que no llegó no gasta intento: sin sesión de Claude no tiene tope; por otra cosa, a la
  décima se pregunta. Se cuentan por las conversaciones, que `bandeja tablero` no puede escribir.
- **Esperas:** tras un fallo de la instalación (`runner.fallo_de_instalacion`) no arranca nada
  durante 15, 30 o 60 minutos, hasta que un run acabe bien. La tarea cuyo último intento falló
  espera 10 minutos y va detrás de las demás.
- **Nada se queda en marcha:** lo lanzado aquí que sigue en `running`, sin entregar, sin nadie en
  ello y sin pregunta, a los 10 minutos vuelve a la cola (o al usuario, si es lo que quedó tras
  contestar una pregunta de tope).
- **De quién es un run** (`runs_automaticos`): solo son automáticos, en una conversación abierta
  aquí, el run que la abrió y lo que lo sigue solo. Cualquier otro, en cualquier conversación de la
  tarea, es de la persona: está en ello, 24 h desde su run sin devolver la tarea ni lanzar otra
  encima (salvo que la vuelva a dar o que haya una entrega que revisar), y no gasta intentos. Si
  para ese run, queda en pausa hasta que la vuelva a dar.
- **La ficha siempre tiene salida** (`salidas`): a la que paró la persona, o a la que quedó en
  marcha sin nadie ni entrega, se la puede volver a dar a Claude o quedársela en un toque.

Una tarea solo es de Claude si tiene `owner`: el usuario se la da o se la quita con
`cambiar_de_manos`.

Dos documentos de `config`, ambos cerrados a `bandeja tablero`: `automaticas` (lo que elige el
usuario) y `automaticas-estado` (lo que apunta el lanzador: proyectos con algo a medias y la espera
tras un fallo de la instalación).
"""

from __future__ import annotations

import asyncio
import copy
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from typing import Any

from bandeja import (
    apagado,
    areas,
    atascos,
    bloqueos,
    ciclo,
    concurrencia,
    cuotas,
    directivas,
    i18n,
    modelo_tarea,
    modelos,
    pausas,
    recursos,
    revision,
    ritmo,
    solo_carpeta,
    tareas,
    uso,
)
from bandeja.config import Config
from bandeja.esperas import esperando_del_store
from bandeja.extensiones import Nucleo, Registro
from bandeja.linea import anadir, entrada, iso
from bandeja.runner import INSTALACION, SIN_SESION, fallo_de_instalacion, llego_a_trabajar
from bandeja.store import DELETE, Doc, Store, VersionConflict, Write
from bandeja.tareas import (
    LANE_VIVO_MAX,
    es_ia,
    es_recordatorio,
    espera_al_usuario,
    estado,
    instante_o_none,
    lane_vivo,
    motivo_no_lista,
    por_revisar,
)

log = logging.getLogger(__name__)

COLECCION = "config"
DOC = "automaticas"
DOC_ESTADO = "automaticas-estado"

A_LA_VEZ = (1, 2, 3)
LIMITES = (50, 70, 90)  # % de la ventana semanal
A_LA_VEZ_DEFECTO = 1
LIMITE_DEFECTO = 70
MAX_INTENTOS = 3  # conversaciones de trabajo que llegaron a trabajar
MAX_EN_BALDE = 10  # las que no llegaron (sin contar las de sin sesión)
PREGUNTA = "automaticas-"  # el id de la pregunta de un tope empieza así
ESPERAS_MIN = (15, 30, 60)  # sin arrancar nada, tras cada fallo seguido de la instalación
ESPERA_TAREA = timedelta(minutes=10)  # la misma tarea, tras un fallo
FALLANDO = "fallando"
# Para calcular qué cabe en el equipo (prudente: un `claude` ocupa menos, sus comandos no)
GB_POR_TAREA = 1.0
RAM_LIBRE_GB = 2.0  # nunca se baja de aquí
PARTE_LIBRE = 0.2  # sin un tope de RAM propio, se deja libre esta parte de la memoria
CARGA_MAX = 1.0  # carga a 1 min por CPU

SIN_DATO = "sin_dato"
AL_LIMITE = "limite"
AGOTADA = "agotada"
RITMO = "ritmo"
SIN_FECHA = "sin_fecha"  # con reparto y sin saber cuándo se renueva la semana
SIN_REPARTO = "reparto"  # todos los proyectos encendidos a 0 %
EN_PAUSA = "en pausa"
SOLO_CARPETA = "solo_carpeta"

SEMANA = timedelta(days=7)
# Lo que se le apunta a un run que sigue vivo (aún no ha dicho cuánto gasta), en tokens ponderados:
# sin esto, un proyecto recién lanzado parecería no haber gastado nada y se llevaría todo el hueco.
# Es lo que la extensión de la que sale este lanzador espera que gaste una tarea de tamaño M (0,6
# millones), medido sobre sus runs.
TOKENS_DE_UN_RUN = 600_000.0
MARGEN_INICIAL = 1 / 7  # con reparto, el primer día cuenta entero desde el principio
VENTANA_RITMO = timedelta(hours=3)  # con reparto por horas, el ritmo real se mide aquí
MIN_RITMO = timedelta(minutes=30)
MARGEN_CORTE = 0.02  # con «parar lo que está en marcha», se para a 2 puntos del límite
TOPE_TAREA_MAX = 500  # millones de tokens
# Por qué se paró algo en marcha. Se guardan en español en la pausa y se traducen al enseñarlos.
CORTE_LIMITE = "se llegó al límite semanal"
CORTE_TAREA = "pasó del tope de gasto por tarea"
# Lo cortado por el límite sigue solo con semana nueva, con el límite subido o con este margen
# por debajo del punto de corte: una lectura que baja un punto no basta.
MARGEN_SEGUIR = 0.05
# Por tarea, lo que la persona decidió al reanudarla a mano: desde cuándo cuenta su tope
# (`desde`) y en qué semana no se la corta por el límite (`sinCortar`).
GASTO = "gasto_tarea"

_CIERRE = (
    "Sigue la skill bandeja:trabajar-tarea. Al terminar no la cierres: escribe el entregable y su "
    "comprobación y pon `lane.entregada` con la hora."
)


# Lo que se para solo lo firma el código, y al seguir se le dice a Claude lo que pasó.
_CERRADO = (
    "Al parar se cerraron tus procesos en segundo plano: vuelve a arrancar los que necesites."
)
_SOLA = pausas.Reglas(
    origen="reanudar-auto",
    por=ciclo.Textos().por,
    textos=pausas.Textos(
        mensaje="Esta tarea ({id}) se paró sola por un freno de gasto y ahora sigue sola: sigue "
        "donde lo dejaste, con las mismas reglas. " + _CERRADO,
        nota="sigue sola tras un freno de gasto",
        reanudada="Sigue sola en la misma conversación",
    ),
)
_A_MANO = pausas.Reglas(
    origen="reanudar-auto",
    textos=pausas.Textos(
        mensaje="Esta tarea ({id}) se paró sola por un freno de gasto y la persona la reanuda: "
        "sigue donde lo dejaste, con las mismas reglas. " + _CERRADO,
    ),
)

# La que volvió a la cola (devuelta en la revisión, o sin cerrar) y ya había pasado el tope: no se
# paró nada suyo, así que no se le dice que se paró.
_DE_VUELTA = pausas.Reglas(
    origen="reanudar-auto",
    textos=pausas.Textos(
        mensaje="Esta tarea ({id}) volvió a la cola y la persona la reanuda: vuelve a leer la "
        "tarea, por si te la han devuelto con algo por hacer, y sigue con las mismas reglas.",
    ),
)


# --- lo que elige el usuario ---------------------------------------------------------------------


@dataclass(frozen=True)
class Ajustes:
    proyectos: tuple[str, ...] = ()
    a_la_vez: int = A_LA_VEZ_DEFECTO
    limite: int = LIMITE_DEFECTO
    repartir: bool = False
    version: int = 0
    # Apagados de serie: `por_hora` cambia el reparto por días a uno por horas, `cortar` para lo que
    # está en marcha al llegar al límite y `tope_tarea` (millones de tokens ponderados; 0, sin
    # tope) para la tarea que gasta más.
    por_hora: bool = False
    cortar: bool = False
    tope_tarea: int = 0


def _entero(valor: Any, validos: tuple[int, ...]) -> int | None:
    return valor if type(valor) is int and valor in validos else None


def _tope_tarea(valor: Any) -> int | None:
    return valor if type(valor) is int and 0 <= valor <= TOPE_TAREA_MAX else None


def leer(store: Store) -> Ajustes:
    """Lo guardado; lo que falte o no valga, lo de serie (apagado)."""
    doc = store.get(COLECCION, DOC)
    if doc is None:
        return Ajustes()
    datos = doc["data"]
    proyectos = datos.get("proyectos")
    return Ajustes(
        proyectos=tuple(dict.fromkeys(x for x in proyectos if isinstance(x, str)))
        if isinstance(proyectos, list)
        else (),
        a_la_vez=_entero(datos.get("aLaVez"), A_LA_VEZ) or A_LA_VEZ_DEFECTO,
        limite=_entero(datos.get("limite"), LIMITES) or LIMITE_DEFECTO,
        repartir=datos.get("repartir") is True,
        version=doc["version"],
        por_hora=datos.get("porHora") is True,
        cortar=datos.get("cortar") is True,
        tope_tarea=_tope_tarea(datos.get("topeTarea")) or 0,
    )


def guardar(
    store: Store,
    *,
    proyectos: Any,
    a_la_vez: Any,
    limite: Any,
    if_version: int,
    conocidos: Mapping[str, Any],
    repartir: Any = None,
    por_hora: Any = None,
    cortar: Any = None,
    tope_tarea: Any = None,
) -> None:
    """ValueError si algo no vale; VersionConflict si otro escribió antes. Lo que no llegue de
    `repartir`, `por_hora`, `cortar` y `tope_tarea` (una pantalla abierta antes de actualizar) se
    queda como estaba."""
    escritura = _escritura(
        store,
        proyectos=proyectos,
        a_la_vez=a_la_vez,
        limite=limite,
        if_version=if_version,
        conocidos=conocidos,
        repartir=repartir,
        por_hora=por_hora,
        cortar=cortar,
        tope_tarea=tope_tarea,
    )
    store.batch([escritura, *_rebaja(store, a_la_vez)])


def _escritura(
    store: Store,
    *,
    proyectos: Any,
    a_la_vez: Any,
    limite: Any,
    if_version: int,
    conocidos: Mapping[str, Any],
    repartir: Any = None,
    por_hora: Any = None,
    cortar: Any = None,
    tope_tarea: Any = None,
) -> Write:
    """`config/automaticas` validado, sin escribirlo todavía."""
    if not isinstance(proyectos, list) or not all(isinstance(x, str) for x in proyectos):
        raise ValueError(i18n.t("proyectos debe ser una lista"))
    if desconocidos := [x for x in proyectos if x not in conocidos]:
        raise ValueError(i18n.t("proyecto desconocido: {0}").format(desconocidos[0]))
    if _entero(a_la_vez, A_LA_VEZ) is None:
        raise ValueError(i18n.t("aLaVez debe ser 1, 2 o 3"))
    if _entero(limite, LIMITES) is None:
        raise ValueError(i18n.t("limite debe ser 50, 70 o 90"))
    if repartir is not None and not isinstance(repartir, bool):
        raise ValueError("repartir: sí o no")
    if por_hora is not None and not isinstance(por_hora, bool):
        raise ValueError("porHora: sí o no")
    if cortar is not None and not isinstance(cortar, bool):
        raise ValueError("cortar: sí o no")
    if tope_tarea is not None and _tope_tarea(tope_tarea) is None:
        raise ValueError(
            i18n.t("El tope por tarea tiene que ser un número entero entre 0 y {0}").format(
                TOPE_TAREA_MAX
            )
        )
    doc = store.get(COLECCION, DOC)
    actual = doc["version"] if doc else 0
    if if_version != actual:
        raise VersionConflict(COLECCION, DOC, actual)
    antes = leer(store)
    datos = {
        "proyectos": list(dict.fromkeys(proyectos)),
        "aLaVez": a_la_vez,
        "limite": limite,
        "repartir": antes.repartir if repartir is None else repartir,
    }
    # Sin encender no se escriben: el documento de quien no los usa queda como estaba.
    for clave, nuevo, previo in (
        ("porHora", por_hora, antes.por_hora),
        ("cortar", cortar, antes.cortar),
        ("topeTarea", tope_tarea, antes.tope_tarea),
    ):
        if valor := previo if nuevo is None else nuevo:
            datos[clave] = valor
    version = doc["version"] if doc else None
    return {
        "op": "set",
        "collection": COLECCION,
        "doc_id": DOC,
        "data": datos,
        "if_version": version,
    }


def _rebaja(store: Store, a_la_vez: int) -> list[Write]:
    """Al bajar cuántas a la vez, el mínimo y la media bajan con ello; con un máximo propio en la
    franja, manda ese y no se tocan. Devuelve la escritura que haga falta, si alguna."""
    doc = store.get(concurrencia.COLECCION, concurrencia.DOC)
    minimo, media = concurrencia.objetivos(store)
    if doc is None or concurrencia.propios(store).max is not None or media <= a_la_vez:
        return []
    cambios = {"min": min(minimo, a_la_vez), "media": a_la_vez}
    return [
        {
            "op": "update",
            "collection": concurrencia.COLECCION,
            "doc_id": concurrencia.DOC,
            "data": cambios,
            "if_version": doc["version"],
        }
    ]


# --- los frenos ----------------------------------------------------------------------------------


def parte_que_toca(limite: float, resets: Any, ahora: datetime) -> float | None:
    """La parte del límite (fracción 0-1 de la ventana semanal) que se puede llevar gastada a
    estas alturas: límite por lo transcurrido de los 7 días que acaban en `resets`.

    Margen inicial: lo transcurrido nunca cuenta como menos de un día (`MARGEN_INICIAL`). Sin él,
    al renovarse la semana la parte sería 0 y no arrancaría nada hasta que pasaran horas; así el
    primer día tiene desde el principio su séptima parte (un 10 % con el límite al 70).

    None si `resets` no vale para saberlo: falta, no se lee, ya pasó o queda a más de 7 días."""
    renueva = uso.fecha(resets) if resets else None
    if renueva is None or not timedelta(0) < renueva - ahora <= SEMANA:
        return None
    return limite / 100 * max(1 - (renueva - ahora) / SEMANA, MARGEN_INICIAL)


def freno(
    store: Store,
    ahora: datetime,
    limite: float,
    modelo: str = "",
    *,
    repartir: bool = False,
    de_mas: int = 0,
) -> str | None:
    """Por qué el uso de la suscripción no deja arrancar nada; None si deja. `de_mas`: las que se
    cuentan como ya en marcha (el plan, que aún no ha lanzado ninguna)."""
    dato = uso.leer(store, ahora)
    semana = dato["windows"].get(uso.VENTANA_SEMANAL)
    # La hora del dato semanal, no la del documento (un evento puede traer solo la de 5 h)
    if semana is None or uso.viejo({"at": semana.get("at") or dato["at"]}, ahora):
        return SIN_DATO
    elegido = leer(store)
    margen = MARGEN_CORTE if elegido.cortar else 0.0  # lo que se cortaría no se arranca
    if float(semana.get("utilization") or 0) >= limite / 100 - margen:
        return AL_LIMITE
    if uso.agotado(store, modelo, ahora):
        return AGOTADA
    if repartir and elegido.por_hora:
        r = ritmo.calcular(dato, ahora, techo=limite / 100, zona=UTC)
        if r.resets_at is None:
            return SIN_FECHA
        real = uso.pendiente(store, ahora, VENTANA_RITMO, MIN_RITMO)
        if real is not None and real >= r.por_hora and not _bajo_la_media(store, de_mas):
            return RITMO
    elif repartir:
        parte = parte_que_toca(limite, semana.get("resetsAt"), ahora)
        if parte is None:
            return SIN_FECHA  # sin saber cuándo se renueva no se sabe qué toca
        # Por debajo de la media que puso la persona, el reparto en la semana no frena.
        if float(semana.get("utilization") or 0) >= parte and not _bajo_la_media(store, de_mas):
            return RITMO
    return None


def _semana(store: Store, ahora: datetime) -> tuple[float, Any] | None:
    """Lo gastado de la semana (0-1) y cuándo se renueva; None sin un dato reciente."""
    dato = uso.leer(store, ahora)
    semana = dato["windows"].get(uso.VENTANA_SEMANAL)
    if semana is None or uso.viejo({"at": semana.get("at") or dato["at"]}, ahora):
        return None
    return float(semana.get("utilization") or 0), semana.get("resetsAt")


def _marca_de_semana(store: Store, ahora: datetime) -> dict[str, Any]:
    semana = _semana(store, ahora)
    return {"renueva": semana[1] if semana else None, "limite": limite_semanal(store)}


def _otra_semana(marca: Mapping[str, Any], renueva: Any) -> bool:
    """Si `renueva` es de una semana distinta de la de `marca` (con una hora de holgura)."""
    antes, despues = marca.get("renueva"), renueva
    if not antes or not despues:
        return False
    a, b = uso.fecha(antes), uso.fecha(despues)
    return a is not None and b is not None and abs(b - a) > timedelta(hours=1)


def _hay_aire(store: Store, ahora: datetime, marca: Mapping[str, Any]) -> bool:
    """Si lo que se cortó con `marca` puede seguir solo sin que lo vuelvan a cortar enseguida."""
    if (semana := _semana(store, ahora)) is None:
        return False
    usado, renueva = semana
    limite = limite_semanal(store)
    return (
        _otra_semana(marca, renueva)
        or limite > float(marca.get("limite") or limite)
        # redondeado: en coma flotante, 70 menos 2 menos 5 no llega a 0,63
        or usado <= round(limite / 100 - MARGEN_CORTE - MARGEN_SEGUIR, 6)
    )


def _al_corte(store: Store, ahora: datetime, tid: str) -> bool:
    """Si la tarea se cortaría ahora por el límite semanal. Una que la persona reanudó a mano no,
    hasta que se renueve la semana (salvo que después baje el límite)."""
    semana = _semana(store, ahora)
    limite = limite_semanal(store)
    if semana is None or semana[0] < limite / 100 - MARGEN_CORTE:
        return False
    doc = store.get(GASTO, tid)
    marca = doc["data"].get("sinCortar") if doc else None
    return not (
        marca and not _otra_semana(marca, semana[1]) and limite >= float(marca.get("limite") or 0)
    )


def _apuntar_gasto(store: Store, tid: str, cambios: Mapping[str, Any]) -> None:
    doc = store.get(GASTO, tid)
    datos = {**(doc["data"] if doc else {}), **cambios}
    store.set(GASTO, tid, datos, doc["version"] if doc else None)


def _nuevo_tope(store: Store, tid: str, ahora: datetime) -> None:
    _apuntar_gasto(store, tid, {"desde": iso(ahora)})


def _apuntar_permiso(
    store: Store, foto: _Foto, tid: str, pausa: Mapping[str, Any], ahora: datetime
) -> None:
    """La persona reanuda a mano: es su orden. Tras el tope por tarea tiene otro tope entero; en
    el límite semanal no se la vuelve a cortar hasta la renovación."""
    cambios: dict[str, Any] = {}
    motivo_de_pausa = pausa.get("motivo")
    if motivo_de_pausa == CORTE_TAREA or _pasada_del_tope(foto, tid):
        cambios["desde"] = iso(ahora)  # «Pausar» encima de esa parada le quita el motivo
    semana, limite = _semana(store, ahora), limite_semanal(store)
    renueva = semana[1] if semana else pausa.get("renueva")
    if (motivo_de_pausa == CORTE_LIMITE and not _otra_semana(pausa, renueva)) or (
        semana is not None and semana[0] >= limite / 100 - MARGEN_CORTE
    ):
        cambios["sinCortar"] = {"renueva": renueva, "limite": limite}
    if cambios:
        _apuntar_gasto(store, tid, cambios)


def _bajo_la_media(store: Store, de_mas: int = 0) -> bool:
    media = concurrencia.objetivos(store)[1]
    return media > 0 and ciclo.en_marcha(store) + de_mas < media


def _esperando(espera: Mapping[str, Any], ahora: datetime) -> bool:
    hasta = instante_o_none(espera.get("hasta"))
    return hasta is not None and ahora < hasta


def a_la_vez(store: Store) -> int:
    """Cuántas a la vez valen ahora: el máximo de `config/concurrencia` o, sin él, el de Ajustes."""
    propio = concurrencia.propios(store).max
    return leer(store).a_la_vez if propio is None else propio


def limite_semanal(store: Store) -> float:
    """El % de la semana al que se para: el techo de `config/concurrencia` o el de Ajustes."""
    techo = concurrencia.propios(store).techo
    return leer(store).limite if techo is None else round(techo * 100, 2)


def sitio_en_el_equipo(store: Store) -> tuple[int | None, str | None]:
    """(cuántas tareas nuevas caben, qué lo limita). (None, None) si no se mira el equipo: hasta 3 a
    la vez y sin topes puestos, o sin dato de sus recursos."""
    propio = concurrencia.propios(store)
    mirar = a_la_vez(store) > concurrencia.DE_SERIE
    if not (mirar or propio.ram_max_gb is not None or propio.gpu_max_gb is not None):
        return None, None
    lectura = recursos.leer()
    if lectura is None:
        return None, None
    if recursos.gpu_llena(lectura, propio.gpu_max_gb):
        return 0, "gpu"
    if not mirar and propio.ram_max_gb is None:
        return None, None
    total = lectura.mem_total_gb or 0.0
    cupo = recursos.cupo(
        lectura,
        por_run_gb=GB_POR_TAREA,
        reserva_gb=max(RAM_LIBRE_GB, total * PARTE_LIBRE),
        max_load=CARGA_MAX,
        ram_max_gb=propio.ram_max_gb,
        suelo_gb=RAM_LIBRE_GB,
    )
    return cupo.n, cupo.motivo.lower()


# --- lo que se lee del tablero -------------------------------------------------------------------


@dataclass
class _Tablero:
    """Lo que mira `motivo_no_lista` (`bandeja.tareas.Tablero`)."""

    tasks: dict[str, dict[str, Any]]
    esperando: set[str]
    pausadas: set[str]
    visuales_abiertos: dict[str, str]


@dataclass(frozen=True)
class _Cuenta:
    intentos: int = 0  # llegaron a trabajar
    en_balde: int = 0  # no llegaron, y no por falta de sesión

    def al_tope(self) -> bool:
        return self.intentos >= MAX_INTENTOS or self.en_balde >= MAX_EN_BALDE


def _automaticas(sesiones: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Las sesiones que abre un lanzador: las de trabajo y las de revisión."""
    return sorted(sid for sid, s in sesiones.items() if s.get("launcher") or s.get("review"))


def _runs(store: Store, sesiones: list[str]) -> list[Doc]:
    return store.list_in("runs", "session", sesiones, sin=("steps",)) if sesiones else []


def _por_sesion(runs: Iterable[Doc]) -> dict[str, list[Doc]]:
    """Los runs de cada conversación, por orden de creación."""
    out: dict[str, list[Doc]] = {}
    for d in sorted(runs, key=lambda d: str(d["data"].get("createdAt") or "")):
        out.setdefault(str(d["data"].get("session")), []).append(d)
    return out


# Lo que sigue a un run sin que la persona escriba: un corte o el botón de un permiso
_SIGUEN = ("reinicio", "reanudar-auto", "permiso")


def runs_automaticos(sesion: Mapping[str, Any], runs: Sequence[Doc]) -> list[Doc]:
    """De los runs de una conversación (por orden), los que son del lanzador: aquel con el que la
    abrió y los que lo siguen solos (un corte, contestar con botones lo que preguntó) o contestan
    a un tope. Cualquier otro es de la persona, y lo que lo sigue también."""
    if not (sesion.get("launcher") or sesion.get("review")):
        return []
    out, automatico = [], True
    for i, run in enumerate(runs):
        d = run["data"]
        if i:
            sigue = d.get("respondeA") or d.get("continua") or d.get("origen") in _SIGUEN
            automatico = d.get("continua") == "tope" or bool(sigue and automatico)
        if automatico:
            out.append(run)
    return out


def _fin(run: Mapping[str, Any]) -> datetime | None:
    return instante_o_none(run.get("endedAt")) or instante_o_none(run.get("createdAt"))


@dataclass
class _Foto:
    store: Store
    tablero: _Tablero
    sesiones: dict[str, dict[str, Any]]
    de_tarea: dict[str, list[str]]  # tarea → sus conversaciones, la última al final
    runs: dict[str, list[Doc]]  # sesión de una tarea → sus runs, el último al final
    versiones: dict[str, int]  # tarea → la versión leída: no se escribe sobre otra
    vista: directivas.Vista  # las directivas vigentes, cruzadas con objetivos y tareas
    bloqueos: bloqueos.Bloqueos
    relleno: bool
    en_pausa: set[str]  # las que tienen un documento `pausas/<tarea>`
    ilegibles: list[Doc]  # directivas guardadas que no se entienden
    solo_prio: frozenset[str] = frozenset()  # proyectos con «solo lo prioritario»
    sin_parte: frozenset[str] = frozenset()  # encendidos a 0 % en el reparto (`_sin_parte`)
    gasto: dict[datetime, list[tuple[str, str | None, float]]] = field(default_factory=dict)

    @cached_property
    def presencia(self) -> atascos.Presencia:
        """Quién hay detrás de cada tarea, leído una vez por foto."""
        return atascos.Presencia(self.store)

    @cached_property
    def desbloqueadoras(self) -> set[str]:
        return tareas.desbloquean_prioritaria(self.tablero.tasks)

    @cached_property
    def tope_tarea(self) -> int:
        return leer(self.store).tope_tarea

    @cached_property
    def en_conversacion(self) -> dict[str, datetime]:
        """Proyecto → desde cuándo existe la más antigua de sus conversaciones que tiene algo
        corriendo ahora mismo, sea del rol que sea."""
        out: dict[str, datetime] = {}
        for run in self.store.list_in("runs", "status", list(ciclo.VIVOS), sin=("steps",)):
            s = self.sesiones.get(str(run["data"].get("session"))) or {}
            scope = str(s.get("scope"))
            # sin fecha legible no se sabe desde cuándo: cuenta como anterior a cualquier nota
            desde = instante_o_none(s.get("createdAt")) or datetime.min.replace(tzinfo=UTC)
            out[scope] = min(desde, out.get(scope, desde))
        return out

    def autor_ausente(self, task: Mapping[str, Any]) -> bool:
        """Una tarea sin reclamar (sin `lane`) cuya última anotación es de un rol de su proyecto, y
        en el proyecto no hay ningún trabajo en marcha desde antes de la nota: nadie la está
        trabajando, solo la anotó. Cuenta cualquier rol: la nota pudo escribirla otro en su
        nombre."""
        scope, ultima = str(task.get("scope")), task.get("lastAction") or {}
        por = str(ultima.get("by") or "")
        cuando = instante_o_none(ultima.get("at") or task.get("updatedAt"))
        if task.get("lane") or not por.startswith(f"{scope}-") or cuando is None:
            return False
        desde = self.en_conversacion.get(scope)
        return desde is None or desde > cuando

    def libre_desde(self, task: Mapping[str, Any], ahora: datetime) -> datetime | None:
        """Como `tareas.libre_desde`, sabiendo quién sigue en ello."""
        ausente = self.autor_ausente(task)
        return tareas.libre_desde(
            task, ahora, timedelta(minutes=tareas.TRASPASO_MIN) if ausente else None
        )

    def ultimo(self, sid: str) -> dict[str, Any]:
        runs = self.runs.get(sid)
        return runs[-1]["data"] if runs else {}

    def viva(self, sid: str) -> bool:
        return self.ultimo(sid).get("status") in ciclo.VIVOS

    def parada(self, tid: str, sid: str) -> bool:
        """La paró el usuario, y no se la ha vuelto a dar a Claude después."""
        run = self.automatico(sid)
        if not ciclo.la_paro(run):
            return False
        dada = instante_o_none((self.tablero.tasks.get(tid) or {}).get("dadaAt"))
        # La del run y no la de la conversación: una reanudada después de `dadaAt` es la misma
        creada = instante_o_none(run.get("createdAt")) or self.creada(sid)
        return dada is None or creada is None or dada <= creada

    def automaticos(self, sid: str) -> list[Doc]:
        return runs_automaticos(self.sesiones[sid], self.runs.get(sid, []))

    def automatico(self, sid: str) -> dict[str, Any]:
        """El último run de `sid` que es del lanzador."""
        runs = self.automaticos(sid)
        return runs[-1]["data"] if runs else {}

    def persona(self, tid: str) -> Mapping[str, Any] | None:
        """El último run de la persona en una conversación de la tarea, la abriera quien la
        abriera, de los que mandó después de la última vez que dio la tarea a Claude."""
        dada = instante_o_none((self.tablero.tasks.get(tid) or {}).get("dadaAt"))
        nunca = datetime.min.replace(tzinfo=UTC)
        suyos: list[dict[str, Any]] = []
        for sid in self.de_tarea.get(tid, []):
            auto = {r["id"] for r in self.automaticos(sid)}
            suyos += [
                r["data"]
                for r in self.runs.get(sid, [])
                if r["id"] not in auto
                and (dada is None or (instante_o_none(r["data"].get("createdAt")) or nunca) > dada)
            ]
        return max(suyos, key=lambda r: _fin(r) or nunca, default=None)

    def con_persona(self, tid: str, ahora: datetime) -> Mapping[str, Any] | None:
        """Ese run, si acabó hace menos de 24 h: la persona está en ello."""
        run = self.persona(tid)
        fin = _fin(run) if run else None
        return run if fin and ahora - fin < LANE_VIVO_MAX else None

    def creada(self, sid: str) -> datetime | None:
        return instante_o_none(self.sesiones[sid].get("createdAt"))

    def trabajos(self, tid: str) -> list[str]:
        return [s for s in self.de_tarea.get(tid, []) if self.sesiones[s].get("launcher")]

    def revisiones(self, tid: str) -> list[str]:
        return [
            s
            for s in self.de_tarea.get(tid, [])
            if self.sesiones[s].get("review") and not self.sesiones[s].get("cortada")
        ]

    def lanzada(self, tid: str) -> bool:
        """La ha trabajado o revisado una conversación abierta aquí."""
        return bool(self.trabajos(tid) or self.revisiones(tid))

    def contestada(self, tid: str) -> str:
        """Cuándo contestó el usuario la última pregunta de tope; "" si nunca."""
        marcas = (self.sesiones[s].get("topeContestado") for s in self.de_tarea.get(tid, []))
        return max((str(x) for x in marcas if x), default="")

    def despues(self, sids: Iterable[str], marca: datetime | None) -> list[str]:
        """Las conversaciones de `sids` abiertas después de `marca` (todas, sin ella)."""
        if marca is None:
            return list(sids)
        return [s for s in sids if (c := self.creada(s)) is None or c > marca]

    def _trabajo(self, run: Doc) -> bool:
        if llego_a_trabajar(run["data"]):
            return True
        entero = self.store.get("runs", run["id"])  # los pasos no vienen en la foto
        return entero is not None and llego_a_trabajar(entero["data"])

    def cuenta(self, sids: list[str]) -> _Cuenta:
        intentos = en_balde = 0
        for sid in sids:
            runs = self.automaticos(sid)
            if any(self._trabajo(r) for r in runs):
                intentos += 1
            elif not any(fallo_de_instalacion(r["data"]) == SIN_SESION for r in runs):
                en_balde += 1
        return _Cuenta(intentos, en_balde)

    def cuenta_trabajo(self, tid: str) -> _Cuenta:
        desde = instante_o_none(self.contestada(tid))
        return self.cuenta(self.despues(self.trabajos(tid), desde))

    def cuenta_revision(self, tid: str) -> _Cuenta:
        """Las revisiones desde el último trabajo o la última respuesta a un tope. No depende de
        `lane.session`, que quien trabaja puede reescribir."""
        marcas = [instante_o_none(self.contestada(tid))]
        if trabajos := self.trabajos(tid):
            marcas.append(self.creada(trabajos[-1]))
        desde = max((m for m in marcas if m), default=None)
        return self.cuenta(self.despues(self.revisiones(tid), desde))

    def fallo(self, sids: list[str]) -> datetime | None:
        """Cuándo falló el último intento de `sids` (o se abrió, si no llegó a arrancar)."""
        if not sids:
            return None
        run = self.automatico(sids[-1])
        if not run:
            return self.creada(sids[-1])
        return instante_o_none(run.get("endedAt")) if run.get("status") == "failed" else None


def _foto(store: Store, ahora: datetime) -> _Foto:
    sesiones = {d["id"]: d["data"] for d in store.list("sessions")}
    de_tarea: dict[str, list[str]] = {}
    for sid, s in sorted(sesiones.items(), key=lambda x: (str(x[1].get("createdAt") or ""), x[0])):
        tid = s.get("task") or s.get("review")
        if isinstance(tid, str) and tid:
            de_tarea.setdefault(tid, []).append(sid)
    runs = _por_sesion(_runs(store, sorted(x for sids in de_tarea.values() for x in sids)))
    docs = [d for d in store.list("tasks") if isinstance(d["data"].get("scope"), str)]
    tasks = {d["id"]: {**d["data"], "id": d["id"]} for d in docs}
    en_pausa = {d["id"] for d in store.list(pausas.COLECCION)}
    tablero = _Tablero(tasks, set(esperando_del_store(store)), set(en_pausa), {})
    versiones = {d["id"]: d["version"] for d in docs}
    goals = {d["id"]: d["data"] for d in store.list("goals")}
    validas, ilegibles = directivas.leer_con_ilegibles(store, ahora)
    foto = _Foto(
        store,
        tablero,
        sesiones,
        de_tarea,
        runs,
        versiones,
        directivas.vista(validas, goals, tasks),
        bloqueos.leer(store),
        directivas.relleno(store, ahora)["activo"],
        en_pausa,
        ilegibles,
        bloqueos.solo_prioritarias(store),
    )

    # Lo que paró no se relanza solo. Ni se abre otra sesión sobre una conversación viva.
    for tid, sids in de_tarea.items():
        trabajos = foto.trabajos(tid)
        if (trabajos and foto.parada(tid, trabajos[-1])) or any(foto.viva(s) for s in sids):
            tablero.pausadas.add(tid)
    return foto


# Los motivos de `bandeja.tareas` que no se entienden tal cual en la pantalla
_VISIBLES = {
    "pausada": "en pausa",
    "later (aparcada)": "está en «Algún día»",
    "lane vivo": "alguien la está trabajando",
    "actividad ajena reciente": "tiene actividad reciente",
    "plan-epic con hijas": "es un plan: se hacen sus tareas",
    "epic en marcha": "el plan del que cuelga está en marcha",
    "pending sin bloqueo": "está pendiente",
}


def _para_leer(crudo: str) -> str:
    """`motivo_no_lista` da el valor interno, en español, y con él se decide; se traduce aquí."""
    if crudo.startswith("estado "):
        return i18n.t("estado {0}").format(crudo.removeprefix("estado "))
    return i18n.t(_VISIBLES.get(crudo, crudo))


def motivo(foto: _Foto, task: dict[str, Any], ahora: datetime) -> str | None:
    """Por qué no se arranca esta tarea de un proyecto encendido; None si está lista. Es la única
    condición: la usan el lanzador y lo que enseñan las pantallas."""
    causa = _motivo_y_grupo(foto, task, ahora)
    return causa[0] if causa else None


# En qué grupo caen los motivos de `bandeja.tareas`; el resto, en «otras causas»
_GRUPO_DE = {
    tareas.Textos().pausada: tareas.APARCADA,
    "later (aparcada)": tareas.APARCADA,
    tareas.Textos().espera: tareas.ESPERA_PERSONA,
    "espera visual": tareas.ESPERA_PERSONA,
    "bloqueada por otra tarea": tareas.ESPERA_OTRA,
    "empieza más tarde": tareas.MAS_TARDE,
}


def _motivo_y_grupo(foto: _Foto, task: dict[str, Any], ahora: datetime) -> tuple[str, str] | None:
    """`motivo` y el grupo en el que se cuenta."""
    suyo = foto.persona(task["id"]) or {}
    if ciclo.la_paro(suyo):
        return i18n.t("la paraste tú"), tareas.APARCADA  # hasta que la vuelva a dar
    if foto.con_persona(task["id"], ahora):
        return i18n.t("la estás trabajando tú"), tareas.OTRA_CAUSA
    # Cortada a medias por un veto o un objetivo parado: se dice eso, no solo «en pausa»
    if task["id"] in foto.en_pausa and (por_que := foto.vista.bloqueo(task)) is not None:
        return por_que, tareas.APARCADA
    reglas: tareas.Reglas[_Tablero] = tareas.Reglas(
        veto_antes=lambda t, _: foto.vista.bloqueo(t), ausente=lambda t, _: foto.autor_ausente(t)
    )
    dia = ahora.astimezone().date()
    crudo = motivo_no_lista(task, foto.tablero, ahora, dia, reglas)
    if crudo == "bloqueada por otra tarea":
        return i18n.t("espera a {0}").format(_bloqueadoras(foto, task)), tareas.ESPERA_OTRA
    if crudo == "actividad ajena reciente" and (desde := foto.libre_desde(task, ahora)):
        local = desde.astimezone()
        texto = (
            i18n.t("tiene actividad reciente: podrá empezar desde las {0}")
            if local.date() == dia
            else i18n.t("tiene actividad reciente: podrá empezar mañana desde las {0}")
        )
        return texto.format(f"{local:%H:%M}"), tareas.OTRA_CAUSA
    if crudo is not None:
        vetada = crudo == foto.vista.bloqueo(task)
        grupo = tareas.APARCADA if vetada else _GRUPO_DE.get(crudo, tareas.OTRA_CAUSA)
        return _para_leer(crudo), grupo
    if foto.bloqueos.todo:
        return i18n.t("todo en pausa"), tareas.APARCADA
    if foto.bloqueos.bloquea(str(task.get("scope"))):
        return i18n.t("proyecto en pausa"), tareas.APARCADA
    if task.get("scope") in foto.sin_parte:
        return i18n.t("su parte del reparto es 0 %"), tareas.SIN_PARTE
    if not foto.relleno and not foto.vista.en_foco(task):
        metas = sorted(foto.vista.foco(str(task.get("scope"))))
        nombres = ", ".join(f"«{foto.vista.titulo(g)}»" for g in metas)
        return i18n.t("este proyecto está centrado en {0}").format(nombres), tareas.APARCADA
    if (
        task.get("scope") in foto.solo_prio
        and not tareas.es_prioritaria(task)
        and task["id"] not in foto.desbloqueadoras
    ):
        return i18n.t("este proyecto va solo con lo prioritario"), tareas.APARCADA
    if foto.presencia.corriendo(task):  # un chat que solo consta en su `lane`
        return i18n.t("alguien la está trabajando"), tareas.OTRA_CAUSA
    if foto.presencia.con_chat(task):  # sin nada corriendo: falta la respuesta de la persona
        return i18n.t("espera tu respuesta"), tareas.ESPERA_PERSONA
    return None


def _sin_su_pausa(foto: _Foto, tid: str) -> _Foto:
    """La foto como si la tarea no estuviera cortada: ni su pausa ni el run que se paró al
    cortarla la frenan. Un run vivo, o uno que paró la persona, sí."""
    if any(foto.viva(sid) for sid in foto.de_tarea.get(tid, [])):
        return foto
    tablero = replace(foto.tablero, pausadas=foto.tablero.pausadas - {tid})
    return replace(foto, tablero=tablero, en_pausa=foto.en_pausa - {tid})


def _sesion_que_sigue(
    foto: _Foto, tid: str, pausa: Mapping[str, Any], ahora: datetime
) -> str | None:
    """La conversación con la que seguiría sola esa cortada por el límite, si nada de la tarea lo
    impide; el hueco, la cuota y el margen los mira quien llama. La usan el lanzador y el plan."""
    task = foto.tablero.tasks.get(tid)
    if (
        task is None
        or pausa.get("motivo") != CORTE_LIMITE
        or estado(task) != "frontier"
        or _esperando(pausa, ahora)
    ):
        return None
    sid = pausas.sesion_a_reanudar(foto.store, list(pausa.get("sessions") or []))
    if sid is None or motivo(_sin_su_pausa(foto, tid), task, ahora) is not None:
        return None
    return sid


def _recien_fallada(foto: _Foto, sids: list[str], ahora: datetime) -> bool:
    fin = foto.fallo(sids)
    return fin is not None and ahora - fin < ESPERA_TAREA


def _gastado_en(foto: _Foto, tid: str, en_vivo: Any = None) -> float:
    """Tokens ponderados de todo lo automático de la tarea (intentos, cortes y revisiones), desde
    la última vez que la persona le dio otro tope. `en_vivo`: lo que lleva un run sin acabar."""
    doc = foto.store.get(GASTO, tid)
    desde = instante_o_none(doc["data"].get("desde")) if doc else None
    total = 0.0
    for sid in foto.de_tarea.get(tid, []):
        for run in foto.automaticos(sid):
            creado = instante_o_none(run["data"].get("createdAt"))
            if desde is None or (creado is not None and creado >= desde):
                total += cuotas.tokens_de_run(run["data"])
        if callable(en_vivo) and foto.viva(sid) and isinstance(t := en_vivo(sid), dict):
            total += cuotas.ponderados(t)
    return total


def _pasada_del_tope(foto: _Foto, tid: str, en_vivo: Any = None) -> bool:
    tope = foto.tope_tarea
    return bool(tope) and _gastado_en(foto, tid, en_vivo) > tope * 1e6


def _causa(
    foto: _Foto, task: dict[str, Any], registro: Registro, ahora: datetime
) -> tuple[str, str] | None:
    """Por qué la siguiente pasada no puede coger esta tarea, y su grupo; None si está lista. Suma
    a `motivo` lo demás que el lanzador mira antes de elegir: es lo que enseñan las pantallas."""
    if causa := _motivo_y_grupo(foto, task, ahora):
        return causa
    if foto.cuenta_trabajo(task["id"]).al_tope():
        return i18n.t("ha llegado al tope de intentos"), tareas.OTRA_CAUSA
    if _pasada_del_tope(foto, task["id"]):
        return i18n.t(CORTE_TAREA), tareas.EN_LIMITE
    if _recien_fallada(foto, foto.trabajos(task["id"]), ahora):
        return i18n.t("falló hace poco: la reintento en unos minutos"), tareas.FALLO_RECIENTE
    if registro.frena_run(foto.store, {"scope": task["scope"]}) is not None:
        return i18n.t("su proyecto ha llegado a un límite"), tareas.EN_LIMITE
    return None


def _disponibles(
    foto: _Foto, scopes: set[str], registro: Registro, ahora: datetime
) -> list[dict[str, Any]]:
    """Las listas que la siguiente pasada puede coger (las que cuentan las pantallas)."""
    out = []
    for task in _listas(foto, scopes, ahora):
        try:
            if _causa(foto, task, registro, ahora) is None:
                out.append(task)
        except Exception:  # una tarea mal escrita no para a las demás
            log.exception("%s: no se pudo mirar si está lista", task.get("id"))
    return out


def _bloqueadoras(foto: _Foto, task: Mapping[str, Any]) -> str:
    """Las tareas sin hacer que espera, con su título."""
    out = []
    for b in task.get("blockedBy") or []:
        otra = foto.tablero.tasks.get(b)
        if estado(otra or {}) != "done" and tareas.bloquea_a_otras(otra):
            titulo = str((otra or {}).get("title") or "")
            out.append(f"{b} «{titulo}»" if titulo else str(b))
    return ", ".join(out)


def _listas(foto: _Foto, scopes: set[str], ahora: datetime) -> list[dict[str, Any]]:
    """Las tareas de esos proyectos que se pueden arrancar, tengan o no intentos."""
    out = []
    for task in foto.tablero.tasks.values():
        if task.get("scope") not in scopes:
            continue
        try:
            if motivo(foto, task, ahora) is None:
                out.append(task)
        except Exception:  # una tarea mal escrita no para a las demás
            log.exception(i18n.t("%s: no se pudo mirar si está lista"), task.get("id"))
    return out


def _limite_de(task: Mapping[str, Any]) -> str:
    """La fecha límite como `AAAA-MM-DD`; lo que no se entienda cuenta como sin fecha (detrás)."""
    try:
        return date.fromisoformat(task["due"][:10]).isoformat()
    except (KeyError, TypeError, ValueError):
        return "9999"


def _orden(task: Mapping[str, Any]) -> tuple[int, str, str, str]:
    """Por prioridad (1 la más alta; sin ella, la última), la fecha límite más cercana (sin ella,
    detrás) y la más antigua."""
    prioridad = _entero(task.get("priority"), (1, 2, 3)) or 4
    creada = str(task.get("createdAt") or task.get("updatedAt") or "")
    return prioridad, _limite_de(task), creada, str(task["id"])


def foto_del_tablero(store: Store, ahora: datetime) -> _Foto:
    """Una lectura para `siguientes` y `plan`, que miran lo mismo."""
    return _foto(store, ahora)


def siguientes(
    store: Store, cfg: Config, registro: Registro, ahora: datetime, foto: _Foto | None = None
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], bool, list[dict[str, Any]]]:
    """(la tarea que cogería Claude ahora, las demás listas de su proyecto, si hay algún proyecto
    encendido, todas las listas). Con las automáticas apagadas, la primera de la cola entre todos
    los proyectos."""
    activos = {x for x in leer(store).proyectos if x in cfg.scopes}
    foto = foto or _foto(store, ahora)
    foto.sin_parte = _sin_parte(store, activos)
    listas = [
        t
        for t in _disponibles(foto, activos or set(cfg.scopes), registro, ahora)
        if foto.fallo(foto.trabajos(t["id"])) is None  # las que fallaron van detrás de todas
    ]
    if activos:
        primera = _la_que_toca(store, foto, activos, listas, ahora) if listas else None
    else:
        primera = min(listas, key=_orden, default=None)
    if primera is None:
        return None, [], bool(activos), listas
    otras = [t for t in listas if t["scope"] == primera["scope"] and t["id"] != primera["id"]]
    return primera, sorted(otras, key=_orden), bool(activos), listas


def plan(
    store: Store,
    cfg: Config,
    registro: Registro,
    ahora: datetime,
    ver: int = 3,
    foto: _Foto | None = None,
) -> dict[str, Any] | None:
    """Lo que hará el lanzador con lo de ahora, sin lanzar nada: cuántas a la vez, cuáles entran y
    en qué orden (elegidas con `_la_que_toca`, como él), las `ver` siguientes, cuántas esperan
    hueco, los huecos sin trabajo y por qué no arranca el resto. None sin tareas automáticas."""
    a = leer(store)
    activos = {x for x in a.proyectos if x in cfg.scopes}
    if not activos or registro.lanza_tareas():
        return None
    foto = foto or _foto(store, ahora)
    foto.sin_parte = _sin_parte(store, activos)
    limite, en_marcha = limite_semanal(store), ciclo.en_marcha(store)
    parada = _parada(store, cfg, activos, ahora)
    hueco = max(0, a_la_vez(store) - en_marcha)
    if (sitio := sitio_en_el_equipo(store)[0]) is not None:
        hueco = min(hueco, sitio)

    # Antes que nada, como el lanzador: lo cortado por el límite que sigue solo
    siguen, esperan = _plan_de_cortadas(
        store, foto, activos, registro, ahora, hueco, parada["parado"]
    )
    hueco -= len(siguen)
    cortadas = {str(t["id"]) for t in [*siguen, *esperan]}

    # Las revisiones van antes: ocupan sitio y gastan de la parte de su proyecto
    revisan: list[dict[str, Any]] = []
    estado_doc = store.get(COLECCION, DOC_ESTADO)
    vigilar = {str(x) for x in (estado_doc["data"].get("vigilar") if estado_doc else None) or []}
    pendientes = revision.pendientes(store).entregas if parada["parado"] is None else []
    for e in _orden_de_revision(foto, pendientes):
        if len(revisan) >= hueco:
            break
        try:
            if _que_revision(store, cfg, foto, e, activos, vigilar, ahora) != LANZAR:
                continue
            modelo = modelos.modelo_de_tipo(store, revision.TIPO, e.scope)
            if registro.frena_run(store, {"scope": e.scope}) is not None or freno(
                store, ahora, limite, modelo, repartir=a.repartir, de_mas=len(siguen) + len(revisan)
            ):
                continue
        except Exception:  # como el lanzador: una mal escrita no tapa a las demás
            log.exception("%s: no se pudo mirar su revisión", e.task)
            continue
        revisan.append({"scope": e.scope, "id": e.task})
    hueco -= len(revisan)

    # Solo para las tareas nuevas: las revisiones siguen
    if parada["parado"] is None:
        if activos <= foto.sin_parte:
            parada["parado"] = SIN_REPARTO
        elif all(foto.bloqueos.todo or foto.bloqueos.bloquea(x) for x in activos):
            parada["parado"] = EN_PAUSA

    quedan = _disponibles(foto, activos, registro, ahora)
    orden: list[dict[str, Any]] = []
    entran, sin_cuota, ritmo = 0, 0, None
    while quedan and len(orden) < hueco + ver:
        task = _la_que_toca(store, foto, activos, quedan, ahora, [*siguen, *revisan, *orden])
        if task is None:
            break
        quedan = [t for t in quedan if t["id"] != task["id"]]
        try:
            modelo = _modelo_de(foto, task, ahora)[1]
        except Exception:  # como el lanzador: esa no arranca y las demás sí
            log.exception("%s: no se pudo mirar con qué modelo iría", task["id"])
            continue
        if parada["parado"] is None and uso.agotado(store, modelo, ahora):
            sin_cuota += 1
            continue
        orden.append(task)
        if parada["parado"] is None and len(orden) <= hueco and ritmo is None:
            # El reparto en la semana puede parar a media tanda, al llegar a la media pedida
            delante = len(siguen) + len(revisan) + len(orden) - 1
            ritmo = freno(store, ahora, limite, repartir=a.repartir, de_mas=delante)
            entran += ritmo is None
    if ritmo == RITMO and a.por_hora:
        parada = {"parado": RITMO, "porHora": True}
    elif ritmo == RITMO:
        semana = uso.leer(store, ahora)["windows"][uso.VENTANA_SEMANAL]
        toca = parte_que_toca(limite, semana.get("resetsAt"), ahora) or 0
        parada = {"parado": RITMO, "toca": round(toca * 100)}

    def corta(t: Mapping[str, Any]) -> dict[str, Any]:
        scope = str(t["scope"])
        titulo = str(t.get("title") or t["id"])
        return {"id": t["id"], "titulo": titulo, "proyecto": cfg.scopes[scope].name}

    frenadas = [
        f
        for f in _mandos(store, cfg, foto, activos, registro, ahora)["frenadas"]
        if f["id"] not in cortadas
    ]
    despues = [*esperan, *orden[entran:]]
    return {
        "pedidas": a_la_vez(store),
        "enMarcha": en_marcha,
        "parado": _frase_del_freno(parada, limite),
        "entran": [corta(t) for t in [*siguen, *orden[:entran]]],
        "despues": [corta(t) for t in despues[:ver]],
        "enCola": len(despues) + len(quedan),
        "libres": hueco - entran if parada["parado"] is None else 0,
        "sinCuota": sin_cuota,
        "revisiones": len(revisan),
        "noArrancan": _por_grupos(frenadas, claros=True),
    }


def _plan_de_cortadas(
    store: Store,
    foto: _Foto,
    activos: set[str],
    registro: Registro,
    ahora: datetime,
    hueco: int,
    parado: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(las cortadas por el límite que seguirán ya, las que seguirán primero cuando se pueda), en
    el orden en que el lanzador las sigue. Sin margen y sin nada que pare a las nuevas, estas
    van por delante: no se cuentan."""
    siguen: list[dict[str, Any]] = []
    esperan: list[dict[str, Any]] = []
    if apagado.modo(store) != "encendido":
        return siguen, esperan
    if parado in (SIN_SESION, FALLANDO, SOLO_CARPETA):
        hueco = 0  # el lanzador no arranca nada mientras dura esa espera
    limite, repartir = limite_semanal(store), leer(store).repartir
    for doc in store.list(pausas.COLECCION):
        tid, pausa = str(doc["id"]), doc["data"]
        try:
            sid = _sesion_que_sigue(foto, tid, pausa, ahora)
            if sid is None or _pasada_del_tope(foto, tid):
                continue
            task = foto.tablero.tasks[tid]
            if (
                task["scope"] not in activos
                or registro.frena_run(store, {"scope": task["scope"]}) is not None
                or foto.presencia.de(task, foto.tablero, ahora) == atascos.VIVO
            ):
                continue
            aire = _hay_aire(store, ahora, pausa)
            modelo = str(foto.sesiones[sid].get("model") or "")
            if (
                aire
                and len(siguen) < hueco
                and freno(store, ahora, limite, modelo, repartir=repartir, de_mas=len(siguen))
                is None
            ):
                siguen.append(task)
            elif aire or parado == AL_LIMITE:
                esperan.append(task)
        except Exception:  # una tarea mal escrita no para a las demás
            log.exception("%s: no se pudo mirar si seguirá sola", tid)
    return siguen, esperan


# --- el reparto entre proyectos ------------------------------------------------------------------


def partes(store: Store, activos: Iterable[str]) -> dict[str, float]:
    """La parte (0-1) de cada proyecto encendido: la elegida o, sin ella, a partes iguales."""
    return cuotas.efectivas(_elegido(store), sorted(activos))


def _elegido(store: Store) -> dict[str, float]:
    try:
        return cuotas.vigente(store)
    except (AttributeError, TypeError, ValueError):
        log.warning("automáticas: el reparto guardado no se entiende; a partes iguales")
        return {}


def _sin_parte(store: Store, activos: set[str]) -> frozenset[str]:
    return frozenset(s for s, p in partes(store, activos).items() if p <= 0)


def inicio_de_semana(store: Store, ahora: datetime) -> datetime:
    """Desde cuándo se cuenta lo gastado: la semana de la suscripción o, sin su fecha de
    renovación, los últimos 7 días."""
    semana = uso.leer(store, ahora)["windows"].get(uso.VENTANA_SEMANAL) or {}
    renueva = uso.fecha(semana["resetsAt"]) if semana.get("resetsAt") else None
    if renueva is None or not timedelta(0) < renueva - ahora <= SEMANA:
        return ahora - SEMANA
    return renueva - SEMANA


def _gastado(
    foto: _Foto, desde: datetime, de_mas: Iterable[tuple[str, str | None, float]] = ()
) -> dict[str, cuotas.Gasto]:
    """Lo que han gastado las tareas automáticas (trabajo y revisiones) de cada proyecto desde
    `desde`. Lo que la persona conversa a mano no cuenta."""
    if (runs := foto.gasto.get(desde)) is not None:  # la foto no cambia: se suma una vez
        return cuotas.sumar([*runs, *de_mas])
    runs = foto.gasto[desde] = []
    for sid, sesion in foto.sesiones.items():
        if sid not in foto.runs:
            continue
        scope = str(sesion.get("scope") or "")
        for doc in foto.automaticos(sid):
            run = doc["data"]
            creado = instante_o_none(run.get("createdAt"))
            if creado is None or creado < desde:
                continue
            tokens = cuotas.tokens_de_run(run)
            if run.get("status") in ciclo.VIVOS:
                tokens = max(tokens, TOKENS_DE_UN_RUN)
            tarea = sesion.get("task") or sesion.get("review")
            runs.append((scope, str(tarea) if tarea else None, tokens))
    return cuotas.sumar([*runs, *de_mas])


class RepartoCambiado(ValueError):
    """Los proyectos encendidos ya no son los que la persona tenía delante."""


def guardar_reparto(store: Store, cfg: Config, cambios: Mapping[str, Any], ahora: datetime) -> None:
    """Lo que la persona elige del reparto: `pct` (`{proyecto: %}` de los encendidos, que suman
    100; None, a partes iguales) y `cartaSemanal` (preguntárselo cada semana en el Feed).
    ValueError si algo no vale."""
    if desconocidos := sorted(set(cambios) - {"pct", "cartaSemanal"}):
        raise ValueError(i18n.t("Campo desconocido: {0}").format(", ".join(desconocidos)))
    activos = {x for x in leer(store).proyectos if x in cfg.scopes}
    carta = cambios.get("cartaSemanal")
    if carta is not None and not isinstance(carta, bool):
        raise ValueError(i18n.t("cartaSemanal: sí o no"))
    fracciones: dict[str, float] | None = None
    pct = cambios.get("pct")
    if pct is not None:
        if not isinstance(pct, dict) or set(pct) != activos:
            raise RepartoCambiado(i18n.t("Los proyectos encendidos han cambiado: vuelve a mirar."))
        if not all(type(v) in (int, float) and 0 <= v <= 100 for v in pct.values()):
            raise ValueError(i18n.t("Cada porcentaje va de 0 a 100."))
        if abs(sum(pct.values()) - 100) > 0.1:
            raise ValueError(i18n.t("Los porcentajes tienen que sumar 100."))
        total = sum(pct.values())
        fracciones = {s: v / total for s, v in pct.items()}
        cuotas.fijar(store, fracciones, ahora=ahora, conocidos=cfg.scopes, semana=semana_de(ahora))

    iguales = "pct" in cambios and pct is None

    def cambiar(data: dict[str, Any]) -> None:
        if iguales:
            if data.get("vigente"):
                data["historial"] = [*cuotas.historial(data), data["vigente"]]
            data["vigente"] = None
        if carta is not None:
            data["cartaSemanal"] = carta

    if iguales or carta is not None:
        cuotas.escribir(store, cambiar)


def semana_de(ahora: datetime) -> str:
    """La semana del calendario («2026-W52»): la carta sale como mucho una vez en cada una."""
    año, semana, _ = ahora.astimezone().isocalendar()
    return f"{año}-W{semana:02d}"


def _enteros(pct: Mapping[str, float]) -> dict[str, int]:
    """A porcentajes enteros que siguen sumando lo mismo (restos mayores)."""
    exactos = {s: p * 100 for s, p in pct.items()}
    out = {s: int(v + 1e-9) for s, v in exactos.items()}
    faltan = round(sum(exactos.values())) - sum(out.values())
    for s in sorted(out, key=lambda s: (-(exactos[s] - out[s]), s))[: max(faltan, 0)]:
        out[s] += 1
    return out


def estado_del_reparto(store: Store, activos: set[str]) -> dict[str, Any] | None:
    """Lo que enseñan Ajustes y la carta; None con menos de dos proyectos encendidos."""
    if len(activos) < 2:
        return None
    datos, _ = cuotas.leer(store)
    return {
        "pct": _enteros(partes(store, activos)),
        "elegido": bool(_elegido(store)),
        "cartaSemanal": datos.get("cartaSemanal") is True,
    }


def _la_que_toca(
    store: Store,
    foto: _Foto,
    activos: set[str],
    candidatas: list[dict[str, Any]],
    ahora: datetime,
    lanzadas: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any] | None:
    """Primero el proyecto (el más atrasado respecto a su parte) y luego su tarea. Las que
    fallaron la última vez van detrás de todas, sean del proyecto que sean; con el modo relleno,
    el foco va delante. `lanzadas`: las que van delante en un plan, contadas como recién
    arrancadas."""
    sanas = [t for t in candidatas if foto.fallo(foto.trabajos(t["id"])) is None] or candidatas
    de_foco = [t for t in sanas if foto.vista.en_foco(t)] or sanas
    nunca = datetime.min.replace(tzinfo=UTC)
    primeras: dict[str, dict[str, Any]] = {}  # la primera de cada proyecto
    for t in sorted(
        de_foco, key=lambda t: (foto.fallo(foto.trabajos(t["id"])) or nunca, _orden(t))
    ):
        primeras.setdefault(str(t["scope"]), t)
    scope = cuotas.elegir(
        partes(store, activos),
        _gastado(
            foto,
            inicio_de_semana(store, ahora),
            [(str(t["scope"]), str(t["id"]), TOKENS_DE_UN_RUN) for t in lanzadas],
        ),
        set(primeras),
        desempate=lambda s: _orden(primeras[s]),  # a la par, la más urgente
    )
    return primeras.get(scope) if scope else None


# Con estos errores el run trabajó hasta agotar lo que tenía y no acabó. Cualquier otro (un límite
# de uso, un 529, un reinicio) no dice nada de la tarea.
_SIN_MARGEN = ("error_max_turns", "error_max_budget_usd")


def _fallo_de_verdad(foto: _Foto, task: Mapping[str, Any]) -> bool:
    """¿El último intento que llegó a trabajar acabó mal o lo devolvió la revisión? Lo que paró la
    persona, lo que se quedó esperando su respuesta y lo que reabrió ya hecho no cuentan."""
    tid = str(task["id"])
    trabajos = [s for s in foto.trabajos(tid) if foto.cuenta([s]).intentos]
    if not trabajos:
        return False
    desde = foto.creada(trabajos[-1])
    entregable = task.get("deliverable")
    entregable = entregable if isinstance(entregable, dict) else {}
    if foto.despues(foto.revisiones(tid), desde):
        comprobado = entregable.get("check")
        return isinstance(comprobado, dict) and comprobado.get("result") == "no-pasa"
    run = foto.automatico(trabajos[-1])
    if run.get("status") == "failed":
        return str(run.get("errorOriginal") or run.get("error")) in _SIN_MARGEN
    lane = task.get("lane")
    if run.get("status") != "done" or (isinstance(lane, dict) and lane.get("entregada")):
        return False
    if foto.sesiones[trabajos[-1]].get("sinFallo"):
        return False
    for b in task.get("blockedBy") or []:  # la dejó esperando a otra: no falló
        tocada = instante_o_none((foto.tablero.tasks.get(b) or {}).get("updatedAt"))
        if tocada is not None and desde is not None and tocada >= desde:
            return False
    preguntas = [task.get("question"), *(task.get("qlog") or [])]
    pregunto = any(
        isinstance(q, dict)
        and not str(q.get("id")).startswith(PREGUNTA)
        and (at := instante_o_none(q.get("at"))) is not None
        and (desde is None or at >= desde)
        for q in preguntas
    )
    return not pregunto and entregable.get("verdict") != "cumple"


def _modelo_de(foto: _Foto, task: Mapping[str, Any], ahora: datetime) -> tuple[str, str, bool]:
    """`(tipo, modelo, subida)` con el que se lanzaría ahora (`bandeja.modelo_tarea`)."""
    desde = inicio_de_semana(foto.store, ahora)
    gastadas = {  # las subidas que llegaron a gastar, o están en ello
        sid
        for sid, s in foto.sesiones.items()
        if s.get("subida") and (foto.viva(sid) or foto.cuenta([sid]).intentos)
    }
    return modelo_tarea.para(
        foto.store,
        task,
        fallo=_fallo_de_verdad(foto, task),
        ya_subio=not gastadas.isdisjoint(foto.de_tarea.get(str(task["id"]), [])),
        subidas=sum((c := foto.creada(sid)) is not None and c >= desde for sid in gastadas),
        ahora=ahora,
    )


# --- de quién es la tarea -------------------------------------------------------------------------


class NoSePuede(Exception):
    """La tarea no puede cambiar de manos; el texto dice por qué."""


def _personal(store: Store, scope: str) -> bool:
    doc = store.get("scopes", scope)
    return doc is not None and doc["data"].get("type") == "personal"


def _pregunta_abierta(task: Mapping[str, Any]) -> bool:
    q = task.get("question")
    return isinstance(q, dict) and bool(q.get("text")) and not q.get("answer")


def _quieta(store: Store, cfg: Config, task: Mapping[str, Any]) -> str | None:
    """Por qué la tarea no puede cambiar de manos; None si puede."""
    scope = str(task.get("scope") or "")
    if scope not in cfg.scopes or _personal(store, scope):
        return i18n.t("Las tareas personales son solo tuyas.")
    if es_recordatorio(task):
        return i18n.t("Un recordatorio es solo tuyo.")
    if estado(task) in ("done", "cancelled"):
        return i18n.t("Está cerrada.")
    if estado(task) == "running":
        return i18n.t("Está en marcha.")
    if _pregunta_abierta(task):
        return i18n.t("Tiene una pregunta sin responder.")
    return None


def puede_darse(store: Store, cfg: Config, task: Mapping[str, Any]) -> bool:
    """Si una tarea de la persona se le puede dar a Claude tal como está."""
    return not es_ia(dict(task)) and _quieta(store, cfg, task) is None


def _sin_revisor(
    store: Store,
    cfg: Config,
    foto: _Foto,
    tid: str,
    scope: str,
    activos: set[str],
    vigilar: set[str],
) -> str | None:
    """Por qué nadie puede revisar sola esta entrega; None si se puede. Lo usan el lanzador y la
    ficha. Un proyecto apagado solo se revisa si la tarea se lanzó aquí y aún se vigila."""
    if apagado.modo(store) == "total":
        return i18n.t("Está todo parado.")
    if scope not in cfg.scopes:
        return i18n.t("Su proyecto no está configurado.")
    if not (scope in activos or (scope in vigilar and foto.lanzada(tid))):
        return i18n.t("Las tareas automáticas están apagadas en este proyecto.")
    return None


def _sin_entregar(foto: _Foto, tid: str, entregada: Any) -> Mapping[str, Any] | None:
    """El último run de la persona en la tarea, si es posterior a la entrega y no la ha rehecho."""
    run = foto.persona(tid)
    if run is None:
        return None
    # Si su run (o algo posterior) dejó una entrega, está terminada
    cuando, desde = instante_o_none(entregada), instante_o_none(run.get("createdAt"))
    return None if cuando and desde and cuando >= desde else run


LANZAR, AL_USUARIO, PREGUNTAR = "lanzar", "al usuario", "preguntar"


def _orden_de_revision(foto: _Foto, entregas: Iterable[revision.Entrega]) -> list[revision.Entrega]:
    """La que falló la última vez, detrás de las demás."""
    nunca = datetime.min.replace(tzinfo=UTC)
    return sorted(entregas, key=lambda e: foto.fallo(foto.revisiones(e.task)) or nunca)


def _que_revision(
    store: Store,
    cfg: Config,
    foto: _Foto,
    e: revision.Entrega,
    activos: set[str],
    vigilar: set[str],
    ahora: datetime,
) -> str | None:
    """Qué hace el lanzador con esta entrega, sin contar frenos ni hueco: lanzar su revisión,
    dejársela a la persona, preguntarle (al tope) o nada. No escribe: lo usan él y el plan."""
    if _sin_revisor(store, cfg, foto, e.task, e.scope, activos, vigilar):
        return None
    if e.task in foto.tablero.esperando or espera_al_usuario(e.data):
        return None
    lane = e.data.get("lane") or {}
    sids = [*foto.de_tarea.get(e.task, [])]
    if escribio := str(lane.get("bandejaSession") or ""):
        sids.append(escribio)
    ultimos = ciclo.ultimos_runs(store, sids)
    if any(run.get("status") in ciclo.VIVOS for run in ultimos.values()):
        return None  # alguien sigue en ello
    if run := _sin_entregar(foto, e.task, e.entregada):
        if foto.con_persona(e.task, ahora):
            return None  # sigue en ello
        if ciclo.la_paro(run):
            return AL_USUARIO
    if foto.cuenta_revision(e.task).al_tope():
        return PREGUNTAR
    if _recien_fallada(foto, foto.revisiones(e.task), ahora):
        return None
    revisiones, trabajos = foto.revisiones(e.task), foto.trabajos(e.task)
    if (
        revisiones
        and foto.automatico(revisiones[-1]).get("status") == "stopped"
        and not (trabajos and foto.despues(trabajos[-1:], foto.creada(revisiones[-1])))
    ):
        fin = instante_o_none(foto.automatico(revisiones[-1]).get("endedAt"))
        # La paró el usuario: decide él
        return AL_USUARIO if fin is None or ahora - fin >= ciclo.GRACIA_HUERFANA else None
    anteriores = [s for s in foto.de_tarea.get(e.task, []) if foto.sesiones[s].get("review")]
    corte = foto.sesiones[anteriores[-1]].get("cortada") if anteriores else None
    # Con `limite` la cortó el límite, y no «apagar todo»
    if isinstance(corte, dict) and "limite" in corte and not _hay_aire(store, ahora, corte):
        return None
    return LANZAR


def _sin_revisar(
    store: Store,
    cfg: Config,
    foto: _Foto,
    task: Mapping[str, Any],
    registro: Registro,
    ahora: datetime,
) -> str | None:
    """Por qué la entrega de `task` no se está revisando ni se va a revisar en seguida; None si se
    revisa ya, espera hueco o espera a la persona (que ya se ve)."""
    tid, scope = str(task["id"]), str(task["scope"])
    activos = {x for x in leer(store).proyectos if x in cfg.scopes}
    doc = store.get(COLECCION, DOC_ESTADO)
    vigilar = {str(x) for x in (doc["data"].get("vigilar") if doc else None) or []}
    if por_que := _sin_revisor(store, cfg, foto, tid, scope, activos, vigilar):
        return por_que
    if tid in foto.tablero.esperando or espera_al_usuario(task):
        return None
    lane = task.get("lane") or {}
    sids = [*foto.de_tarea.get(tid, [])]
    if escribio := str(lane.get("bandejaSession") or ""):
        sids.append(escribio)
    ultimos = ciclo.ultimos_runs(store, sids)
    if any(run.get("status") in ciclo.VIVOS for run in ultimos.values()):
        return None
    if _sin_entregar(foto, tid, lane.get("entregada")) and foto.con_persona(tid, ahora):
        return i18n.t("La estás trabajando tú.")
    if foto.cuenta_revision(tid).al_tope():
        return i18n.t("Ha llegado al tope de revisiones.")
    revisiones, trabajos = foto.revisiones(tid), foto.trabajos(tid)
    if (
        revisiones
        and foto.automatico(revisiones[-1]).get("status") == "stopped"
        and not (trabajos and foto.despues(trabajos[-1:], foto.creada(revisiones[-1])))
    ):
        return i18n.t("Paraste su revisión: en unos minutos te la devuelvo.")
    if _recien_fallada(foto, foto.revisiones(tid), ahora):
        return i18n.t("Su revisión falló hace poco: la repito en unos minutos.")
    if registro.frena_run(store, {"scope": scope}) is not None:
        return i18n.t("Su proyecto ha llegado a un límite.")
    tope = _concurrencia(store)["techo"]
    limite = leer(store).limite if tope is None else tope
    modelo = modelos.modelo_de_tipo(store, revision.TIPO, scope)
    return _frase_del_freno(_parada(store, cfg, {scope}, ahora, modelo), limite)


def salidas(store: Store, cfg: Config, tid: str, ahora: datetime) -> dict[str, bool]:
    """Lo que la ficha de una tarea no sabe por sí sola: `pausa` (la paró la persona y Claude no
    la sigue hasta que se la vuelva a dar) y `suelta` (en marcha, sin nadie y sin entrega). Con
    cualquiera de las dos se puede cambiar de manos aunque figure en marcha."""
    return _salidas(store, cfg, tid, _foto(store, ahora))


def _salidas(store: Store, cfg: Config, tid: str, foto: _Foto) -> dict[str, bool]:
    nada = {"pausa": False, "suelta": False}
    task = foto.tablero.tasks.get(tid)
    if task is None or not es_ia(task) or tid in foto.tablero.esperando:
        return nada
    motivo = _quieta(store, cfg, task)
    en_marcha = estado(task) == "running"
    if motivo and not (en_marcha and _quieta(store, cfg, {**task, "status": "frontier"}) is None):
        return nada
    lane = task.get("lane")
    lane = lane if isinstance(lane, dict) else {}
    del_lane = [str(x) for k in ("session", "bandejaSession") if (x := lane.get(k))]
    sids = [*foto.de_tarea.get(tid, []), *del_lane]
    ultimos = ciclo.ultimos_runs(store, sids)
    if any(run.get("status") in ciclo.VIVOS for run in ultimos.values()):
        return nada
    # En marcha solo se suelta lo que dejó una conversación de aquí, no lo de otro (un terminal)
    suelta = (
        en_marcha
        and not lane.get("entregada")
        and bool(sids)
        and all(x in foto.sesiones for x in del_lane)
    )
    if en_marcha and not suelta:
        return nada
    trabajos = foto.trabajos(tid)
    suyo = foto.persona(tid) or {}
    pausa = ciclo.la_paro(suyo) or bool(trabajos and foto.parada(tid, trabajos[-1]))
    if tid in foto.en_pausa:  # con un veto o su objetivo parado, «Que siga Claude» no vale
        pausa = foto.vista.bloqueo(task) is None
    return {"pausa": pausa, "suelta": suelta}


def cambiar_de_manos(
    store: Store,
    cfg: Config,
    tid: str,
    *,
    claude: bool,
    if_version: int,
    ahora: datetime,
) -> Doc:
    """El usuario da una tarea suya a Claude (`claude` True) o se la queda. KeyError si no existe,
    `NoSePuede` y VersionConflict."""
    doc = store.get("tasks", tid)
    if doc is None:
        raise KeyError(tid)
    task = doc["data"]
    libre = salidas(store, cfg, tid, ahora)
    soltar = libre["suelta"]
    seguir = claude and (libre["pausa"] or soltar)  # «Que siga Claude»
    quieta = {**task, "status": "frontier"} if soltar else task
    if motivo := _quieta(store, cfg, quieta):
        raise NoSePuede(motivo)
    if es_ia(task) == claude and not seguir:
        raise NoSePuede(
            i18n.t("Claude ya la tiene.") if claude else i18n.t("Esta tarea ya es tuya.")
        )
    at = iso(ahora)
    cambios: dict[str, Any] = {
        "owner": "yo",
        "updatedAt": at,
        "lastAction": {"at": at, "by": "yo", "summary": i18n.t("La haces tú")},
    }
    if claude:
        cambios["owner"] = cfg.owner_de(str(task["scope"]))
        # Con milisegundos, como los runs: lo escrito en este mismo segundo queda antes
        dada = ahora.astimezone(UTC).isoformat(timespec="milliseconds")
        cambios["dadaAt"] = dada.replace("+00:00", "Z")  # si la paró, vuelve a poder cogerla
        cambios["lane"] = {DELETE: True}
        cambios["lastAction"]["summary"] = i18n.t("Se la has dado a Claude")
    if soltar:
        cambios["status"] = "frontier"
        cambios["lane"] = {DELETE: True}
        cambios["timeline"] = anadir(task.get("timeline"), entrada(at, "frontier", "yo"))
    hecha = store.update("tasks", tid, cambios, if_version)
    if claude and leer(store).tope_tarea:  # dársela es una orden: tiene otro tope entero
        _nuevo_tope(store, tid, ahora)
    if (pausa := store.get(pausas.COLECCION, tid)) is not None:  # la pausa ya no manda
        pausas.quitar(store, tid, pausa)
    return hecha


# --- pausar una tarea a medias -------------------------------------------------------------------

PAUSA = pausas.Reglas(origen="reanudar-auto")  # lo que siga es del lanzador, no de la persona


def _parar_scope(nucleo: Nucleo) -> pausas.PararScope | None:
    return pausas.parar_scope_systemd if getattr(nucleo.runner, "systemd", False) else None


def ficha(
    store: Store, cfg: Config, tid: str, ahora: datetime, registro: Registro | None = None
) -> dict[str, Any]:
    """Lo que la ficha de una tarea de Claude no sabe por sí sola: `salidas`, si se puede pausar
    (`pausable`), si está pausada a medias (`reanudable`), por qué no arranca (`motivo`, lo suyo;
    `espera`, sin nada suyo, la frase de lo que para a todas o del cupo lleno) y por qué no se
    revisa su entrega (`sinRevisar`)."""
    foto = _foto(store, ahora)
    activos = {x for x in leer(store).proyectos if x in cfg.scopes}
    foto.sin_parte = _sin_parte(store, activos)
    out: dict[str, Any] = dict(_salidas(store, cfg, tid, foto))
    task = foto.tablero.tasks.get(tid)
    if task is None or not es_ia(task):
        return out
    if tid in foto.en_pausa:
        if (por_que := foto.vista.bloqueo(task)) is None:
            out["reanudable"] = True
            pausa = store.get(pausas.COLECCION, tid)
            corte = pausa["data"].get("motivo") if pausa else None
            if corte == CORTE_LIMITE:
                out["pausadaPor"] = i18n.t("En pausa: {0}").format(i18n.t(corte))
            elif corte == CORTE_TAREA:
                out["pausadaPor"] = i18n.t(
                    "En pausa: pasó del tope de gasto por tarea. Si la reanudas tiene otro tope "
                    "entero."
                )
        else:
            out["motivo"] = por_que
    lane = task.get("lane")
    entregada = isinstance(lane, dict) and lane.get("entregada")
    if estado(task) == "running" and not entregada:
        if any(foto.viva(sid) for sid in foto.trabajos(tid)):
            out["pausable"] = True
    elif estado(task) == "running":
        if por_que := _sin_revisar(store, cfg, foto, task, registro or Registro(), ahora):
            out["sinRevisar"] = por_que
    elif estado(task) in ("frontier", "pending") and tid not in foto.en_pausa:
        activo = task["scope"] in activos
        apagado = i18n.t("las tareas automáticas están apagadas en este proyecto")
        causa = _causa(foto, task, registro or Registro(), ahora) if activo else None
        por_que = (causa[0] if causa else None) if activo else apagado
        if activo and not por_que:
            modelo = _modelo_de(foto, task, ahora)[1]
            if uso.agotado(store, modelo, ahora) and not uso.agotado(store, "", ahora):
                por_que = i18n.t("el modelo {0} está sin cuota: espera a que se renueve").format(
                    modelo.capitalize()
                )
        if por_que:
            out["motivo"] = por_que
        elif general := _espera_general(store, cfg, activos, ahora):
            out["espera"] = general
    return out


def quien_retoma(
    store: Store, cfg: Config, registro: Registro, ahora: datetime
) -> Callable[[str], bool]:
    """Para una entrega que se manda rehacer: ¿la coge Claude sola? Mira la tarea como quedaría
    con lo mismo que el lanzador (proyecto encendido, frenos que paran a todas, pausas, topes y
    cuota de su modelo). El cupo de «a la vez» lleno no cuenta: entra cuando haya sitio."""
    activos = {x for x in leer(store).proyectos if x in cfg.scopes}
    if not activos or _parada(store, cfg, activos, ahora)["parado"] is not None:
        return lambda _tid: False
    foto = _foto(store, ahora)
    foto.sin_parte = _sin_parte(store, activos)

    def retoma(tid: str) -> bool:
        task = foto.tablero.tasks.get(tid)
        if task is None or task.get("scope") not in activos or tid in foto.en_pausa:
            return False
        sobra = ("lane", "deliverable", "doneOn", "doneAt")
        vuelve = {k: v for k, v in task.items() if k not in sobra}
        vuelve |= {"status": "frontier", "dadaAt": iso(ahora)}
        if not es_ia(vuelve):
            return False
        tareas_ = {**foto.tablero.tasks, tid: vuelve}
        sin_ella = foto.tablero.pausadas - {tid}
        luego = replace(foto, tablero=replace(foto.tablero, tasks=tareas_, pausadas=sin_ella))
        # «la paraste tú» se mira con el `dadaAt` nuevo, como hará el lanzador
        trabajos = luego.trabajos(tid)
        if (trabajos and luego.parada(tid, trabajos[-1])) or any(
            luego.viva(s) for s in luego.de_tarea.get(tid, [])
        ):
            luego.tablero.pausadas.add(tid)
        return _causa(luego, vuelve, registro, ahora) is None and not uso.agotado(
            store, _modelo_de(luego, vuelve, ahora)[1], ahora
        )

    return retoma


def modelo_en_ficha(store: Store, tid: str, ahora: datetime) -> dict[str, Any]:
    """`{modelo: {elegido, serie, sube}}` de una tarea de Claude; `{}` si no lo es. `serie` es el de
    Ajustes y `sube`, si el próximo lanzamiento iría con Opus porque no quedó cerrada."""
    foto = _foto(store, ahora)
    task = foto.tablero.tasks.get(tid)
    if task is None or not es_ia(task):
        return {}
    modelo = {
        "elegido": modelo_tarea.leer(store).tareas.get(tid),
        "serie": modelo_tarea.de_serie(store, task)[1],
        "sube": _modelo_de(foto, task, ahora)[2],
    }
    return {"modelo": modelo}


async def pausar(nucleo: Nucleo, tid: str, ahora: datetime) -> None:
    """KeyError si no existe; ValueError si no se puede."""
    doc = nucleo.store.get("tasks", tid)
    if doc is not None and not es_ia(doc["data"]):
        raise ValueError(i18n.t("Solo se pausan las tareas de Claude."))
    scope = _parar_scope(nucleo)
    await pausas.pausar(nucleo.store, nucleo.runner, tid, ahora, parar_scope=scope, reglas=PAUSA)


async def reanudar(nucleo: Nucleo, tid: str, ahora: datetime) -> bool:
    """Si la conversación volvió a arrancar; False si solo se quitó la pausa. ValueError si un
    veto, un objetivo parado o «Solo la carpeta del proyecto» la siguen frenando."""
    store = nucleo.store
    if solo_carpeta.activo(nucleo.cfg):  # sigue en pausa: se reanuda al apagar el ajuste
        raise ValueError(i18n.t(solo_carpeta.SIN_AUTOMATICAS))
    doc = store.get("tasks", tid)
    reglas = PAUSA
    if (pausa := store.get(pausas.COLECCION, tid)) is not None:
        foto = await asyncio.to_thread(_foto, store, ahora)
        task = foto.tablero.tasks.get(tid)
        if task and (por_que := foto.vista.bloqueo(task)) is not None:
            raise ValueError(i18n.t("No se puede reanudar: {0}").format(por_que))
    if doc is not None:  # aunque el proyecto esté apagado, su entrega se revisa
        _vigilar(store, str(doc["data"].get("scope")))
    if pausa is not None:  # antes de arrancar: una pasada no debe cortarla entretanto
        if pausa["data"].get("motivo") in (CORTE_LIMITE, CORTE_TAREA):
            reglas = _DE_VUELTA if pausa["data"].get("sinEmpezar") else _A_MANO
        _apuntar_permiso(store, foto, tid, pausa["data"], ahora)
    hecho = await pausas.reanudar(store, nucleo.runner, tid, ahora, reglas=reglas)
    return bool(hecho["reanudada"])


async def apagar(nucleo: Nucleo, modo: Any, ahora: datetime) -> dict[str, Any]:
    """`bandeja.apagado.poner` para las tareas automáticas; espera a la pasada en curso."""
    store = nucleo.store
    async with nucleo.extra.setdefault("automaticas_candado", asyncio.Lock()):
        for _, scope in apagado.paradas(store):  # lo reanudado se vuelve a vigilar
            if modo != "total" and scope:
                _vigilar(store, scope)
        systemd = getattr(nucleo.runner, "systemd", False)
        return await apagado.poner(
            store,
            nucleo.runner,
            modo,
            ahora,
            "yo",
            sorted({*nucleo.cfg.scopes, *bloqueos.leer(store).scopes}),
            parar_scope=pausas.parar_scope_systemd if systemd else None,
            reglas=apagado.Reglas(pausa=PAUSA),
        )


def ajustar(store: Store, cambios: Mapping[str, Any], ahora: datetime) -> None:
    """Cuántas a la vez y sus topes: `min`, `media`, `max`, `ramMaxGb`, `gpuMaxGb` y `techo` (None
    lo quita).
    `aLaVez` y `limite` son las opciones de serie de Ajustes: ponerlas quita el `max` o el `techo`
    propios. `ValueError` si algo no vale."""
    escritura, serie = _ajuste(store, cambios, ahora)
    if escritura:
        store.batch([escritura])
    if serie:
        a = leer(store)
        guardar(
            store,
            proyectos=list(a.proyectos),
            a_la_vez=serie.get("aLaVez", a.a_la_vez),
            limite=serie.get("limite", a.limite),
            if_version=a.version,
            conocidos=dict.fromkeys(a.proyectos),
        )


def _ajuste(
    store: Store, cambios: Mapping[str, Any], ahora: datetime
) -> tuple[Write | None, dict[str, int]]:
    """La escritura de `config/concurrencia` que piden `cambios`, y las opciones de serie."""
    pedidos = dict(cambios)
    serie: dict[str, int] = {}
    for campo, propio, validos in (("aLaVez", "max", A_LA_VEZ), ("limite", "techo", LIMITES)):
        if campo in pedidos:
            if _entero(pedidos[campo], validos) is None:
                raise ValueError(i18n.t("Campo desconocido: {0}").format(campo))
            serie[campo] = pedidos.pop(campo)
            pedidos[propio] = None
    if desconocidos := sorted(set(pedidos) - set(concurrencia.CAMPOS)):
        raise ValueError(i18n.t("Campo desconocido: {0}").format(", ".join(desconocidos)))
    a = leer(store)
    # Al bajar cuántas a la vez, el mínimo y la media bajan con ello: no impiden el cambio.
    if "max" in pedidos and not {"min", "media"} & set(pedidos):
        tope = pedidos["max"] if pedidos["max"] is not None else serie.get("aLaVez", a.a_la_vez)
        minimo, media = concurrencia.objetivos(store)
        if isinstance(tope, int) and media > tope:
            pedidos["min"], pedidos["media"] = min(minimo, tope), tope
    base = concurrencia.Ajustes(0, 0, a.a_la_vez, None, None, techo=a.limite / 100)
    hay = store.get(concurrencia.COLECCION, concurrencia.DOC) is not None
    if not hay and all(v is None for v in pedidos.values()):  # sin nada puesto no se crea
        return None, serie
    return concurrencia.escritura(store, base, pedidos, ahora, "yo", recursos.leer()), serie


def encender(
    store: Store, *, proyectos: Any, if_version: int, conocidos: Mapping[str, Any]
) -> None:
    """En qué proyectos. Lo demás se queda como estaba; `VersionConflict` si ya no es lo que la
    persona veía."""
    a = leer(store)
    guardar(
        store,
        proyectos=proyectos,
        a_la_vez=a.a_la_vez,
        limite=a.limite,
        if_version=if_version,
        conocidos=conocidos,
    )


def _vigilar(store: Store, scope: str) -> None:
    doc = store.get(COLECCION, DOC_ESTADO)
    datos = dict(doc["data"]) if doc else {}
    vigilar = sorted({*(datos.get("vigilar") or []), scope})
    if vigilar != datos.get("vigilar"):
        store.set(
            COLECCION, DOC_ESTADO, {**datos, "vigilar": vigilar}, doc["version"] if doc else None
        )


# --- preguntar al llegar al tope -----------------------------------------------------------------


def _pregunta(clase: str, en_balde: bool) -> tuple[str, list[str], str]:
    """Texto, opciones (la primera, la recomendada) y resumen de la pregunta de cada tope.
    Contestarla, con la que sea, deja la tarea para el usuario."""
    if clase == "trabajo":
        texto = i18n.t(
            "Claude ha intentado esta tarea 3 veces él solo y ninguna ha quedado entregada. "
            "No lo intentará más. ¿Qué hago?"
        )
        opciones = [
            i18n.t("Mira qué ha fallado y dímelo antes de tocar nada"),
            i18n.t("La hago yo"),
            i18n.t("Cancelar la tarea"),
        ]
        resumen = i18n.t("3 intentos sin entrega: te pregunta")
    else:
        texto = i18n.t(
            "La entrega de esta tarea se ha revisado 3 veces y sigue sin cerrarse. No se revisará "
            "más sola. ¿Qué hago?"
        )
        opciones = [
            i18n.t("Resúmeme lo entregado y lo que falta, y decido yo"),
            i18n.t("Darla por hecha"),
            i18n.t("Cancelar la tarea"),
        ]
        resumen = i18n.t("3 revisiones sin cerrarla: te pregunta")
    if en_balde:
        texto = i18n.t(
            "Lo he intentado 10 veces y Claude no ha llegado a ponerse con esta tarea: algo falla. "
            "¿Qué hago?"
        )
        resumen = i18n.t("10 veces sin llegar a empezar: te pregunta")
    return texto, opciones, resumen


# --- la pasada -----------------------------------------------------------------------------------


class _Pasada:
    def __init__(self, nucleo: Nucleo, ahora: datetime) -> None:
        self.nucleo, self.ahora, self.at = nucleo, ahora, iso(ahora)
        self.store, self.cfg, self.runner = nucleo.store, nucleo.cfg, nucleo.runner
        self.registro = nucleo.registro or Registro()
        doc = self.store.get(COLECCION, DOC_ESTADO)
        datos = doc["data"] if doc else {}
        self.version = doc["version"] if doc else None
        self.vigilar = {str(x) for x in datos.get("vigilar") or [] if x in self.cfg.scopes}
        self.espera: dict[str, Any] = dict(datos.get("espera") or {})
        self.visto = str(datos.get("visto") or "")  # el último run ya mirado, por su final
        self.guardado = self._datos()
        self.reglas = ciclo.Reglas(
            textos=ciclo.Textos(cierre=i18n.t(_CIERRE)),
            es_servicio=lambda t: t.get("scope") not in self._activos(),
        )
        self.hecho = False
        self._sitio: int | None = None  # tareas nuevas que caben en el equipo, leído una vez
        self._sitio_leido = False

    def _datos(self) -> dict[str, Any]:
        return copy.deepcopy(
            {
                "vigilar": sorted(self.vigilar),
                "espera": self.espera,
                "visto": self.visto,
            }
        )

    def _apuntar(self) -> None:
        datos = self._datos()
        if datos == self.guardado:
            return
        try:
            doc = self.store.set(COLECCION, DOC_ESTADO, datos, self.version)
        except VersionConflict:
            log.warning(i18n.t("automáticas: el estado cambió a la vez"))
            return
        self.version, self.guardado = doc["version"], datos

    def _activos(self) -> set[str]:
        """Los encendidos ahora mismo: se relee antes de cada arranque."""
        return {x for x in leer(self.store).proyectos if x in self.cfg.scopes}

    def _hueco(self) -> int:
        return a_la_vez(self.store) - ciclo.en_marcha(self.store)

    def _frenado(self, tipo_modelo: str) -> bool:
        if solo_carpeta.activo(self.cfg):  # se puede encender a media pasada
            return True
        if _esperando(self.espera, self.ahora):
            return True
        if not self._sitio_leido:
            self._sitio, self._sitio_leido = sitio_en_el_equipo(self.store)[0], True
        if self._sitio is not None and self._sitio <= 0:
            return True
        limite, repartir = limite_semanal(self.store), leer(self.store).repartir
        motivo = freno(self.store, self.ahora, limite, tipo_modelo, repartir=repartir)
        if (
            motivo in (SIN_DATO, SIN_FECHA)
            and (pedir := self.nucleo.extra.get("sondeo_uso")) is not None
        ):
            pedir()  # llega en segundo plano: se arranca en una pasada posterior
        return motivo is not None

    def _frena_proyecto(self, scope: str) -> bool:
        """Un límite de una extensión: lanzar igual solo gastaría intentos."""
        return self.registro.frena_run(self.store, {"scope": scope}) is not None

    async def correr(self) -> bool:
        activos = self._activos()
        if not activos and not self.vigilar:
            return False
        self.nucleo.extra.setdefault("automaticas_arranque", self.ahora)
        await self._paso(self._observar)
        await self._paso(self._cortar)
        await self._paso(self._seguir_cortadas)
        # Primero lo barato: sin nada en marcha no hay qué devolver ni revisar, y sin hueco o con
        # el gasto frenado no hace falta leer el tablero para arrancar.
        if self.store.query("tasks", [("status", "==", "running")]):
            await self._paso(self._devolver)
            await self._paso(self._revisar)
        limite, repartir = limite_semanal(self.store), leer(self.store).repartir
        if (
            not solo_carpeta.activo(self.cfg)  # ni intentos gastados ni preguntas de tope
            and self._hueco() > 0
            and not _esperando(self.espera, self.ahora)
            and freno(self.store, self.ahora, limite, repartir=repartir)
            in (None, SIN_DATO, SIN_FECHA)
        ):
            await self._paso(self._arrancar)
        await self._paso(self._limpiar_vigilados)
        self._apuntar()
        return self.hecho

    async def _paso(self, paso: Callable[[], Awaitable[None]]) -> None:
        try:
            await paso()
        except Exception:
            log.exception(i18n.t("automáticas: falló %s"), getattr(paso, "__name__", paso))

    async def _mirar(self) -> _Foto:
        foto = await asyncio.to_thread(_foto, self.store, self.ahora)  # sin parar el servidor
        foto.sin_parte = _sin_parte(self.store, self._activos())
        return foto

    # --- 0. mirar cómo han acabado los runs ---

    async def _observar(self) -> None:
        def leer_runs() -> list[tuple[str, str, dict[str, Any]]]:
            sesiones = {d["id"]: d["data"] for d in self.store.list("sessions")}
            out = []
            for sid, runs in _por_sesion(_runs(self.store, _automaticas(sesiones))).items():
                auto = {r["id"] for r in runs_automaticos(sesiones[sid], runs)}
                out += [
                    (str(d["data"].get("endedAt") or ""), d["id"], d["data"])
                    for d in runs
                    # que algo acabe bien vale sea de quien sea; un fallo, solo de los suyos
                    if d["data"].get("status") == "done"
                    or (d["data"].get("status") == "failed" and d["id"] in auto)
                ]
            return sorted(out, key=lambda x: x[:2])

        acabados = await asyncio.to_thread(leer_runs)
        for fin, _, run in acabados:
            if fin <= self.visto:
                continue
            self.visto = fin
            if run.get("status") == "done":
                self.espera = {}
                self._apuntar_sin_fallo(str(run.get("session")))
            elif motivo := fallo_de_instalacion(run):
                self._esperar(motivo, fin, str(run.get("createdAt") or ""))

    def _apuntar_sin_fallo(self, sid: str) -> None:
        """Si al acabar su trabajo la tarea está cerrada, cancelada o esperando a otra, se apunta:
        luego la persona puede reabrirla o quitar la dependencia, y eso no la vuelve un fallo."""
        sesion = self.store.get("sessions", sid)
        if sesion is None or not sesion["data"].get("launcher") or sesion["data"].get("sinFallo"):
            return
        doc = self.store.get("tasks", str(sesion["data"].get("task")))
        task = doc["data"] if doc else {}
        esperadas = [self.store.get("tasks", str(b)) for b in task.get("blockedBy") or []]
        if estado(task) in ("done", "cancelled") or any(
            d is not None and estado(d["data"]) != "done" for d in esperadas
        ):
            self.store.update("sessions", sid, {"sinFallo": True}, sesion["version"])

    def _esperar(self, motivo: str, desde: str, lanzado: str) -> None:
        """Apunta un fallo de la instalación. La espera solo crece con uno lanzado después del
        anterior: varios a la vez son el mismo corte."""
        veces = int(self.espera.get("veces") or 0)
        previo = str(self.espera.get("desde") or "")
        if veces and lanzado <= previo:
            self.espera = {**self.espera, "motivo": motivo}
            return
        cuando = instante_o_none(desde) or self.ahora
        veces = min(veces + 1, len(ESPERAS_MIN))
        self.espera = {
            "veces": veces,
            "motivo": motivo,
            "desde": desde,
            "hasta": iso(cuando + timedelta(minutes=ESPERAS_MIN[veces - 1])),
        }

    # --- cortar lo que la persona acaba de vetar o parar, o lo que gasta de más ---

    async def _cortar(self) -> None:
        """Para lo automático que corre sobre una tarea que un veto o un objetivo parado ya no
        dejaría arrancar y, si la persona lo encendió, al llegar al límite semanal o al tope por
        tarea: queda en pausa, con el motivo, y al reanudarla sigue la misma conversación. Lo
        entregado no se corta (queda revisarlo), ni una tarea en la que la persona tiene un run en
        marcha."""
        ordenes, _ = directivas.leer_con_ilegibles(self.store, self.ahora)
        elegido = leer(self.store)
        ordenado = any(d.tipo in ("veto", "pausa") for d in ordenes)
        if not (ordenado or elegido.cortar or elegido.tope_tarea):
            return
        if not self.store.list_in("runs", "status", list(ciclo.VIVOS), sin=("steps",)):
            return
        foto = await self._mirar()
        for tid in list(foto.tablero.tasks):
            try:
                if self._por_cortar(tid, foto) is not None:
                    await self._cortar_una(tid)
            except Exception:  # una tarea mal escrita no para a las demás
                log.exception("%s: no se pudo cortar", tid)

    def _por_cortar(self, tid: str, foto: _Foto) -> tuple[str, list[str]] | None:
        """Por qué hay que cortar `tid` y qué conversaciones tiene vivas; None si no toca."""
        task = foto.tablero.tasks.get(tid)
        vivas = [sid for sid in foto.de_tarea.get(tid, []) if foto.viva(sid)]
        if (
            task is None
            or not vivas
            or any(foto.runs[sid][-1] not in foto.automaticos(sid) for sid in vivas)
        ):
            return None
        if all(foto.sesiones[sid].get("review") for sid in vivas):
            # Una revisión solo se corta por el límite: su tarea ya está entregada
            corta = leer(self.store).cortar and _al_corte(self.store, self.ahora, tid)
            return (CORTE_LIMITE, vivas) if corta else None
        lane = task.get("lane")
        if (
            not any(foto.sesiones[sid].get("launcher") for sid in vivas)
            or (isinstance(lane, dict) and lane.get("entregada"))
            or (por_que := foto.vista.bloqueo(task) or self._gasta_de_mas(tid, foto)) is None
        ):
            return None
        return por_que, vivas

    def _gasta_de_mas(self, tid: str, foto: _Foto) -> str | None:
        """El motivo para cortar por gasto, si la persona lo encendió; None si no toca. Primero el
        tope por tarea: lo cortado por el límite sigue solo y esto no debe."""
        elegido = leer(self.store)
        if _pasada_del_tope(foto, tid, getattr(self.runner, "tokens_en_vivo", None)):
            return CORTE_TAREA
        if elegido.cortar and _al_corte(self.store, self.ahora, tid):
            return CORTE_LIMITE
        return None

    async def _cortar_una(self, tid: str) -> None:
        # Parar una tarea tarda hasta ~20 s, y en ese rato la persona puede escribir en otra: se
        # decide con lo que hay ahora, sin ningún `await` entre mirar y parar.
        foto = _foto(self.store, self.ahora)
        if (toca := self._por_cortar(tid, foto)) is None:
            return
        por_que, vivas = toca
        task = foto.tablero.tasks[tid]
        scope = _parar_scope(self.nucleo)
        marca = _marca_de_semana(self.store, self.ahora)
        if all(foto.sesiones[sid].get("review") for sid in vivas):
            await pausas.parar_runs(self.store, self.runner, tid, scope, vivas=vivas)
            for sid in vivas:  # no cuenta como intento ni como parada por la persona
                corte = {"at": self.at, "by": self.reglas.textos.por, **marca}
                apagado.marcar_cortada(self.store, sid, corte)
        elif tid in foto.en_pausa or estado(task) in ("done", "cancelled"):
            parados: list[str] = []
            await pausas.parar_runs(
                self.store, self.runner, tid, scope, vivas=vivas, detenidos=parados
            )
            pausas.sumar(self.store, tid, vivas, parados)  # tampoco la paró la persona
        else:
            motivo = por_que
            # Un veto o un objetivo parado: `por_que` ya va traducido; se guarda para rehacerlo
            if por_que not in (CORTE_LIMITE, CORTE_TAREA) and (causa := foto.vista.causa(task)):
                motivo = directivas.decir(causa, str)
                marca = {**marca, "porQue": causa}
            await pausas.pausar(
                self.store,
                self.runner,
                tid,
                self.ahora,
                motivo=motivo,
                parar_scope=scope,
                # apuntada antes de parar: si el servidor muere entretanto, no se pierde
                reglas=replace(_SOLA, apuntar=lambda *_: marca, antes_de_parar=True),
                resumen=i18n.t("En pausa: {0}").format(i18n.t(por_que)),
            )
        self.hecho = True

    async def _seguir_cortadas(self) -> None:
        """Lo que se paró por el límite semanal sigue solo cuando vuelve a haber margen, si
        pasa lo mismo que se le pide a una tarea para arrancar. Lo que pasó del tope por tarea
        espera a la persona."""
        for doc in self.store.list(pausas.COLECCION):
            if doc["data"].get("motivo") not in (CORTE_LIMITE, CORTE_TAREA):
                continue
            try:
                await self._seguir_una(doc)
            except Exception:  # una que no sigue no frena a las demás
                log.exception("%s: no pudo seguir", doc["id"])

    async def _seguir_una(self, doc: Doc) -> None:
        tid, pausa, version = str(doc["id"]), doc["data"], int(doc["version"])
        foto = await self._mirar()
        task = foto.tablero.tasks.get(tid)
        if task is None or apagado.modo(self.store) != "encendido":
            return
        if estado(task) in ("done", "cancelled"):
            pausas.quitar(self.store, tid, doc)
            return
        if estado(task) == "running":
            self._recoger_a_medias(tid, task, pausa, foto)
            return
        if pausa.get("motivo") != CORTE_LIMITE:
            return  # lo del tope espera a la persona
        if solo_carpeta.activo(self.cfg):
            return
        if _pasada_del_tope(
            foto, tid, getattr(self.runner, "tokens_en_vivo", None)
        ):  # seguirla sería cortarla al minuto
            self.store.update(pausas.COLECCION, tid, {"motivo": CORTE_TAREA}, version)
            return
        sid = _sesion_que_sigue(foto, tid, pausa, self.ahora)
        if (
            sid is None
            # el modelo de la conversación que sigue, no el que tocaría a una nueva
            or not self._cabe(foto, task, str(foto.sesiones[sid].get("model") or ""))
            or not _hay_aire(self.store, self.ahora, pausa)
        ):
            return
        self.vigilar.add(str(task["scope"]))
        self._apuntar()
        self._ocupar()
        try:
            await pausas.reanudar(self.store, self.runner, tid, self.ahora, reglas=_SOLA)
        except VersionConflict:
            return
        except Exception:
            self._aplazar(tid)
            raise
        self.hecho = True

    def _aplazar(self, tid: str) -> None:
        """No arrancó: la próxima vez, cada vez más tarde."""
        doc = self.store.get(pausas.COLECCION, tid)
        if doc is None:
            return
        veces = min(int(doc["data"].get("veces") or 0) + 1, len(ESPERAS_MIN))
        hasta = iso(self.ahora + timedelta(minutes=ESPERAS_MIN[veces - 1]))
        datos = {**doc["data"], "veces": veces, "hasta": hasta}
        self.store.set(pausas.COLECCION, tid, datos, doc["version"])

    def _recoger_a_medias(
        self, tid: str, task: Mapping[str, Any], pausa: Mapping[str, Any], foto: _Foto
    ) -> None:
        """En marcha, con su pausa apuntada y sin nadie: el servidor murió al cortarla (entre parar
        la conversación y soltar la tarea) o al seguirla (antes de arrancar). Vuelve a la cola. Si
        murió antes de parar y ya vuelve a haber margen, sigue viva: se quita la pausa."""
        lane = task.get("lane")
        lane = lane if isinstance(lane, dict) else {}
        notas = {i18n.t(_SOLA.textos.nota), i18n.t(_A_MANO.textos.nota)}
        if any(foto.viva(sid) for sid in foto.de_tarea.get(tid, [])):
            if (
                pausa.get("motivo") == CORTE_LIMITE
                and lane.get("note") not in notas  # la está reanudando alguien: la quita él
                and _hay_aire(self.store, self.ahora, pausa)
                and (doc := self.store.get(pausas.COLECCION, tid)) is not None
            ):
                pausas.quitar(self.store, tid, doc)
                self.hecho = True
            return
        if lane.get("note") in notas:  # reanudándose: puede estar aún arrancando
            desde = instante_o_none(lane.get("beatAt"))
            if desde is None or self.ahora - desde < ciclo.GRACIA_HUERFANA:
                return
            for sid in foto.de_tarea.get(tid, []):
                for run in foto.runs.get(sid, []):
                    creado = instante_o_none(run["data"].get("createdAt"))
                    if creado is not None and creado >= desde:
                        return
            resumen = i18n.t(_SOLA.textos.fallo)
        else:
            cortadas = [str(x) for x in pausa.get("sessions") or []]
            if not cortadas or any(foto.ultimo(s).get("status") != "stopped" for s in cortadas):
                return
            resumen = i18n.t("En pausa: {0}").format(i18n.t(str(pausa.get("motivo"))))
        pausas.a_la_cola(self.store, tid, self.at, resumen, _SOLA)
        self.hecho = True

    # --- 1. devolver lo que quedó sin nadie ---

    async def _devolver(self) -> None:
        arranque = self.nucleo.extra["automaticas_arranque"]
        huerfanas = ciclo.devolver_huerfanas(self.store, self.ahora, arranque, reglas=self.reglas)
        self.hecho = self.hecho or any(d.fallo is None for d in huerfanas)
        foto = await self._mirar()
        mirados = self._activos() | self.vigilar
        for tid, task in foto.tablero.tasks.items():
            if estado(task) != "running" or task["scope"] not in mirados:
                continue
            try:
                self._soltar_si_nadie(tid, task, foto, arranque)
            except Exception:  # una tarea mal escrita no para a las demás
                log.exception(i18n.t("%s: no se pudo devolver"), tid)

    def _soltar_si_nadie(
        self, tid: str, task: Mapping[str, Any], foto: _Foto, arranque: datetime
    ) -> None:
        lane = task.get("lane")
        lane = lane if isinstance(lane, dict) else {}
        nota = self.reglas.textos.nota
        if lane.get("entregada"):
            return
        suyas = [*foto.de_tarea.get(tid, [])]
        suyas += [str(x) for k in ("session", "bandejaSession") if (x := lane.get(k))]
        parada = ciclo.parada_al_final(r["data"] for s in suyas for r in foto.runs.get(s, []))
        if por_revisar(task) and not parada:  # ya fusionado: lo entrega `integradas`
            return
        if not (foto.lanzada(tid) or lane.get("note") == nota):
            self._retomar_ajena(tid, task, lane, foto)
            return
        sids = [*foto.de_tarea.get(tid, [])]
        sids += [str(x) for k in ("session", "bandejaSession") if (x := lane.get(k))]
        ultimos = ciclo.ultimos_runs(self.store, sids)
        contestada = foto.contestada(tid)
        abiertas = foto.trabajos(tid) + foto.revisiones(tid)
        # Cuándo acabó lo automático
        automatico = [instante_o_none(contestada)]
        automatico += [_fin(foto.automatico(x)) or foto.creada(x) for x in abiertas]
        # La tarea del usuario solo se toca si la dejó así una conversación abierta aquí (la
        # persona escribió en ella) o la respuesta a un tope, y nada ha pasado después
        if not es_ia(task):
            escrita = any(len(foto.runs.get(x, [])) > len(foto.automaticos(x)) for x in abiertas)
            todo = [
                _fin(r["data"]) for x in foto.de_tarea.get(tid, []) for r in foto.runs.get(x, [])
            ]
            if not (contestada or escrita) or self._despues(task, automatico + todo):
                return
        if tid in foto.tablero.esperando or espera_al_usuario(task):
            return
        if any(run.get("status") in ciclo.VIVOS for run in ultimos.values()):
            return
        if foto.con_persona(tid, self.ahora):
            return  # la persona está en ello: 24 h desde su run
        # Otro la retomó después: valen las 24 h de su latido (sin latido legible, 10 min)
        if (
            self._despues(task, automatico)
            and instante_o_none(lane.get("beatAt"))
            and lane_vivo(task, self.ahora)
        ):
            return
        vistos = [run.get("endedAt") for run in ultimos.values()]
        vistos += [task.get("updatedAt"), lane.get("beatAt")]
        desde = max([arranque, *(x for v in vistos if (x := instante_o_none(v)))])
        if self.ahora - desde < ciclo.GRACIA_HUERFANA:
            return
        marca = instante_o_none(contestada)
        if marca and not foto.despues(foto.trabajos(tid) + foto.revisiones(tid), marca):
            self._al_usuario(tid, foto)  # contestó, y la conversación la dejó como estaba
            return
        motivo = i18n.t("no quedó nadie trabajándola")
        sid = (foto.trabajos(tid) or [""])[-1]
        if ciclo.soltar_con_parcial(
            self.store,
            tid,
            sid,
            self.ahora,
            motivo,
            [motivo],
            reglas=self.reglas,
            version=foto.versiones[tid],
        ):
            self.hecho = True

    def _retomar_ajena(
        self, tid: str, task: Mapping[str, Any], lane: Mapping[str, Any], foto: _Foto
    ) -> None:
        """Una tarea de Claude que no salió de aquí y se quedó sin nadie detrás vuelve a la
        cola, solo en un proyecto encendido y sin pausas ni vetos. Al volver a `frontier` deja de
        estar en marcha: no puede entrar en bucle, y sus intentos cuentan como los de cualquiera."""
        if (
            task["scope"] not in self._activos()
            or apagado.modo(self.store) != "encendido"
            or foto.bloqueos.bloquea(str(task["scope"]))
            or foto.vista.bloqueo(dict(task)) is not None
            or not es_ia(task)
            or lane.get("by") == "yo"
            or atascos.es_servicio(task)
            or task.get("kind") == "plan-epic"
            or task.get("later") is True
            or tid in foto.en_pausa
            or espera_al_usuario(task)
            or foto.con_persona(tid, self.ahora)
        ):
            return
        quien = foto.presencia.de(task, foto.tablero, self.ahora)
        if quien != atascos.NADIE:
            return
        por = self.reglas.textos.por
        motivo = i18n.t("no quedó nadie trabajándola")
        cambios = atascos.de_vuelta(
            task, self.at, por, self.reglas.textos.cortado.format(motivo=motivo)
        )
        try:
            self.store.update("tasks", tid, cambios, foto.versiones[tid])
        except VersionConflict:
            return
        self.hecho = True

    def _despues(self, task: Mapping[str, Any], fines: Iterable[datetime | None]) -> bool:
        """Algo pasó en la tarea después de todos esos finales. Lo que firma el lanzador no
        cuenta."""
        fin = max((x for x in fines if x), default=None)
        if fin is None:
            return False
        lane, historial = task.get("lane"), task.get("timeline")
        huellas = [task.get("lastAction"), historial[-1] if isinstance(historial, list) else None]
        horas = [lane.get("beatAt") if isinstance(lane, dict) else None]
        horas += [
            h.get("at")
            for h in huellas
            if isinstance(h, dict) and h.get("by") != self.reglas.textos.por
        ]
        return any((x := instante_o_none(h)) is not None and x > fin for h in horas)

    def _al_usuario(self, tid: str, foto: _Foto) -> None:
        """Vuelve a la cola como tarea suya: no se relanza sola y puede volver a darla."""
        doc = self.store.get("tasks", tid)
        if doc is None or doc["version"] != foto.versiones.get(tid):
            return  # ya no es lo que se miró
        por = self.reglas.textos.por
        cambios: dict[str, Any] = {
            "status": "frontier",
            "owner": "yo",
            "lane": {DELETE: True},
            "timeline": anadir(doc["data"].get("timeline"), entrada(self.at, "frontier", por)),
            "updatedAt": self.at,
            "lastAction": {"at": self.at, "by": por, "summary": i18n.t("Te la devuelve")},
        }
        try:
            self.store.update("tasks", tid, cambios, doc["version"])
        except VersionConflict:
            return
        self.hecho = True

    # --- 2. revisar las entregas ---

    async def _revisar(self) -> None:
        foto = await self._mirar()
        entregas = (await asyncio.to_thread(revision.pendientes, self.store)).entregas
        # La que falló la última vez, detrás de las demás
        for e in _orden_de_revision(foto, entregas):
            try:
                if await self._revisar_una(e, foto):
                    foto = await self._mirar()
            except Exception:
                log.exception(i18n.t("%s: no se pudo revisar"), e.task)

    async def _revisar_una(self, e: revision.Entrega, foto: _Foto) -> bool:
        """True si lanzó (o intentó lanzar) su revisión."""
        toca = _que_revision(
            self.store, self.cfg, foto, e, self._activos(), self.vigilar, self.ahora
        )
        if toca == AL_USUARIO:
            self._al_usuario(e.task, foto)  # la paró: decide la persona
        elif toca == PREGUNTAR:
            cuenta = foto.cuenta_revision(e.task)
            self._preguntar(e.task, "revision", cuenta, e.entregada)
        if toca != LANZAR:
            return False
        modelo = modelos.modelo_de_tipo(self.store, revision.TIPO, e.scope)
        if self._frena_proyecto(e.scope) or self._hueco() <= 0 or self._frenado(modelo):
            return False
        self.vigilar.add(e.scope)
        self._apuntar()
        self._ocupar()
        fallo = await revision.lanzar(
            self.store,
            self.runner,
            e.scope,
            e.task,
            e.entregada,
            self.ahora,
            reglas=revision.Reglas(modelo_fijo=True),
        )
        if fallo is None:
            self.hecho = True
        # `revision` puede darlo en el idioma de la app
        elif fallo.startswith(i18n.prefijos("no se pudo lanzar: {0}")):
            self._esperar(INSTALACION, self.at, self.at)
        return True

    def _ocupar(self) -> None:
        """Lo recién lanzado aún no gasta memoria: se descuenta a mano."""
        if self._sitio is not None:
            self._sitio -= 1

    def _cabe(self, foto: _Foto, task: Mapping[str, Any], modelo: str) -> bool:
        """Lo que se mira justo antes de poner a trabajar una tarea lista, nueva o cortada:
        proyecto encendido y sin límite de una extensión, hueco, ningún chat detrás, cuota de su
        modelo y sitio en el equipo (contando lo ya soltado en esta pasada)."""
        scope = str(task["scope"])
        return (
            scope in self._activos()
            and self._hueco() > 0
            and not self._frena_proyecto(scope)
            and atascos.Presencia(self.store).de(task, foto.tablero, self.ahora) != atascos.VIVO
            and not self._frenado(modelo)
        )

    def _preguntar(self, tid: str, clase: str, cuenta: _Cuenta, entregada: Any = None) -> None:
        """La tarea llegó a un tope: pasa a preguntar al usuario."""
        doc = self.store.get("tasks", tid)
        if doc is None:
            return
        previo = doc["data"]
        if espera_al_usuario(previo) or (
            entregada is not None and revision.entregada_en(previo) != entregada
        ):
            return
        texto, opciones, resumen = _pregunta(clase, cuenta.intentos < MAX_INTENTOS)
        por = self.reglas.textos.por
        try:
            timeline = anadir(previo.get("timeline"), entrada(self.at, "blocked-question", por))
        except (KeyError, TypeError, ValueError):
            log.exception("%s: timeline ilegible", tid)
            return
        cambios: dict[str, Any] = {
            "status": "blocked-question",
            "question": {
                "id": PREGUNTA + clase,
                "at": self.at,
                "to": "yo",
                "text": texto,
                "options": opciones,
                "recommendation": opciones[0],
            },
            "lane": {DELETE: True},
            "timeline": timeline,
            "updatedAt": self.at,
            "lastAction": {"at": self.at, "by": por, "summary": resumen},
        }
        antes = previo.get("question")
        qlog = list(previo.get("qlog") or [])
        if isinstance(antes, dict) and antes not in qlog:  # la anterior no se pierde
            cambios["qlog"] = [*qlog, antes]
        try:
            self.store.update("tasks", tid, cambios, doc["version"])
        except VersionConflict:
            return  # la siguiente pasada lo reintenta
        self.hecho = True

    # --- 3. arrancar las tareas listas ---

    async def _arrancar(self) -> None:
        vistas: set[str] = set()  # las que ya se intentaron en esta pasada
        while self._hueco() > 0:
            foto = await self._mirar()
            candidatas = []
            for task in await asyncio.to_thread(_listas, foto, self._activos(), self.ahora):
                tid = str(task["id"])
                cuenta = foto.cuenta_trabajo(tid)
                if cuenta.al_tope():
                    self._preguntar(tid, "trabajo", cuenta)
                elif _pasada_del_tope(foto, tid):
                    # Volvió a la cola ya pasada: queda en pausa en vez de cortarse al minuto
                    await pausas.pausar(
                        self.store,
                        self.runner,
                        tid,
                        self.ahora,
                        motivo=CORTE_TAREA,
                        reglas=replace(_SOLA, apuntar=lambda *_: {"sinEmpezar": True}),
                        resumen=i18n.t("En pausa: {0}").format(i18n.t(CORTE_TAREA)),
                    )
                    self.hecho = True
                elif tid not in vistas and _causa(foto, task, self.registro, self.ahora) is None:
                    candidatas.append(task)
            if not candidatas:
                return
            elegida = _la_que_toca(self.store, foto, self._activos(), candidatas, self.ahora)
            if elegida is None:
                return
            task = elegida
            tid, scope = str(task["id"]), str(task["scope"])
            vistas.add(tid)
            if atascos.Presencia(self.store).con_chat(task):  # entró tras la foto
                continue
            try:
                tipo, modelo, subida = _modelo_de(foto, task, self.ahora)
                if not self._cabe(foto, task, modelo):
                    if self._frenado(""):
                        return
                    continue  # solo ella (su modelo sin cuota, un chat detrás): la siguiente
                self._ocupar()
                await self._lanzar(tid, scope, tipo, modelo, subida)
            except Exception:  # una tarea mal escrita no para a las demás
                log.exception(i18n.t("%s: no se pudo arrancar"), tid)

    async def _lanzar(self, tid: str, scope: str, tipo: str, modelo: str, subida: bool) -> None:
        doc = self.store.get("tasks", tid)
        if doc is None or not es_ia(doc["data"]):
            return
        previo = doc["data"]
        owner = str(previo["owner"])
        # Antes de reclamar: si el proceso muere aquí, se sabe que hay algo a medias.
        self.vigilar.add(scope)
        self._apuntar()
        if ciclo.reclamar(self.store, tid, doc, self.at, owner, reglas=self.reglas) is not None:
            return
        titulo = str(previo.get("title") or tid)
        try:
            sid = ciclo.abrir_sesion(
                self.store,
                self.runner,
                tid,
                scope=scope,
                titulo=titulo,
                owner=owner,
                modelo=modelo,
                tipo=tipo,
                auto=False,  # solo Claude: es de quien se mide el uso
                mas={"subida": True} if subida else None,
            )
            prompt = ciclo.prompt_de({**previo, "id": tid}, reglas=self.reglas)
            await self.runner.start(sid, prompt, display=f"{tid} · {titulo}")
        except Exception:
            log.exception(i18n.t("%s: no se pudo arrancar"), tid)
            ciclo.deshacer_reclamo(self.store, tid, previo, self.at, reglas=self.reglas)
            self._esperar(INSTALACION, self.at, self.at)
            return
        self.hecho = True

    async def _limpiar_vigilados(self) -> None:
        """Un proyecto apagado se deja de mirar cuando no le queda nada lanzado sin cerrar (en
        marcha o con la pregunta de un tope sin contestar)."""
        abiertas = [
            d
            for d in self.store.list_in("tasks", "status", ["running", "blocked-question"])
            if str(d["data"].get("scope")) in self.vigilar
        ]
        if not abiertas:
            self.vigilar = set()
            return
        foto = await self._mirar()
        nota = self.reglas.textos.nota
        quedan: set[str] = set()
        for d in abiertas:
            task, q, lane = d["data"], d["data"].get("question"), d["data"].get("lane")
            suya = foto.lanzada(d["id"]) or (isinstance(lane, dict) and lane.get("note") == nota)
            sin_contestar = (
                isinstance(q, dict)
                and str(q.get("id")).startswith(PREGUNTA)
                and not q.get("answer")
            )
            if suya and (estado(task) == "running" or sin_contestar):
                quedan.add(str(task.get("scope")))
        self.vigilar = quedan


async def pasada(nucleo: Nucleo, ahora: datetime) -> bool:
    """Una vuelta del lanzador; True si devolvió, revisó, preguntó o arrancó algo."""
    registro = nucleo.registro or Registro()
    if registro.lanza_tareas():  # en cada pasada, no solo al arrancar
        return False
    candado = nucleo.extra.setdefault("automaticas_candado", asyncio.Lock())
    if candado.locked():
        return False
    async with candado:
        return await _Pasada(nucleo, ahora).correr()


# --- lo que enseña Ajustes -----------------------------------------------------------------------


# --- por qué no arranca nada ----------------------------------------------------------------------


def _parada(
    store: Store, cfg: Config, activos: set[str], ahora: datetime, modelo: str = ""
) -> dict[str, Any]:
    """El freno que para a las tareas automáticas ahora (`parado`, None si ninguno), con
    `reintento` si vuelve solo y `toca` (el % que se puede llevar gastado) con el reparto
    semanal. Con `modelo`, también su ventana propia (`modelo` en la respuesta si es esa)."""
    if solo_carpeta.activo(cfg):  # manda sobre todo lo demás, y aun sin proyectos encendidos
        return {"parado": SOLO_CARPETA}
    a = leer(store)
    doc = store.get(COLECCION, DOC_ESTADO)
    espera = (doc["data"].get("espera") if doc else None) or {}
    limite = limite_semanal(store)
    parado = freno(store, ahora, limite, modelo, repartir=a.repartir) if activos else None
    del_modelo = parado == AGOTADA and not uso.agotado(store, "", ahora)
    if activos and parado is None:
        sitio, de_que = sitio_en_el_equipo(store)
        parado = de_que if sitio is not None and sitio <= 0 else None
    usado = None
    if parado == AL_LIMITE and a.cortar and (semana_de_uso := _semana(store, ahora)):
        usado = int(semana_de_uso[0] * 100 + 1e-9)
    toca = None
    if parado == RITMO and not a.por_hora:
        semana = uso.leer(store, ahora)["windows"][uso.VENTANA_SEMANAL]
        toca = round((parte_que_toca(limite, semana.get("resetsAt"), ahora) or 0) * 100)
    reintento = None
    if activos and _esperando(espera, ahora):
        parado = SIN_SESION if espera.get("motivo") == SIN_SESION else FALLANDO
        reintento = espera.get("hasta")
    elif parado in (SIN_DATO, SIN_FECHA) and espera.get("motivo") == SIN_SESION:
        parado = SIN_SESION  # sin sesión tampoco hay dato de uso: se dice la causa
    sin_dato = parado in (SIN_DATO, SIN_FECHA)
    con_clave = sin_dato and uso.con_clave()
    sin_lectura = sin_dato and uso.lectura_apagada(store)
    return {
        "parado": parado,
        **({"conClave": True} if con_clave else {}),
        **({"sinLectura": True} if sin_lectura else {}),
        **({"reintento": reintento} if reintento else {}),
        **({} if parado != RITMO else {"porHora": True} if a.por_hora else {"toca": toca}),
        **({"modelo": modelo} if del_modelo and parado == AGOTADA else {}),
        **({} if usado is None or parado != AL_LIMITE else {"usado": usado}),
    }


def _modelo_agotado(
    store: Store, cfg: Config, foto: _Foto, activos: set[str], registro: Registro, ahora: datetime
) -> str | None:
    """El modelo sin cuota que deja esperando a la siguiente pasada: con todas las listas sin
    cuota, el de la que tocaría; sin ninguna lista, el de una entrega por revisar. None si no."""
    entregas = revision.pendientes(store).entregas
    if candidatas := _disponibles(foto, activos, registro, ahora):
        # Una tarea con su modelo sin cuota no para a las demás: solo si no queda ninguna con cuota
        if any(not uso.agotado(store, _modelo_de(foto, t, ahora)[1], ahora) for t in candidatas):
            return None
        task = _la_que_toca(store, foto, activos, candidatas, ahora)
        return _modelo_de(foto, task, ahora)[1] if task else None
    doc = store.get(COLECCION, DOC_ESTADO)
    vigilar = {str(x) for x in (doc["data"].get("vigilar") if doc else None) or []}
    for e in entregas:
        if _sin_revisor(store, cfg, foto, e.task, e.scope, activos, vigilar):
            continue
        modelo = modelos.modelo_de_tipo(store, revision.TIPO, e.scope)
        if e.task not in foto.tablero.esperando and uso.agotado(store, modelo, ahora):
            return modelo
    return None


def _frase_del_freno(parada: Mapping[str, Any], limite: int | float) -> str | None:
    """La frase de `parada["parado"]`, la misma en todas las pantallas; None sin freno."""
    parado = parada.get("parado")
    if parada.get("conClave"):
        return i18n.t(
            "Hay una clave de API de Anthropic («ANTHROPIC_API_KEY»): con ella Claude no dice "
            "cuánta cuota queda, así que no arranco nada. Para usar tu suscripción, pon "
            "«quitar_claves_api = true» en config.toml, encima de la primera línea que empiece "
            "por «[» (o quita la clave), y reinicia Scroll Builder."
        )
    if parada.get("sinLectura"):
        return i18n.t(
            "La lectura de cuota está apagada («leer_cuota = false») y no hay un dato reciente: "
            "tus límites no se pueden comprobar, así que no arranco nada. El dato llega cuando "
            "hablas con Claude."
        )
    if parado == AL_LIMITE and parada.get("usado") is not None:
        return i18n.t(
            "Llevas gastado el {0} % de tu semana y tu límite es el {1} %: paro 2 puntos antes, "
            "así que no arranco nada más hasta que se renueve."
        ).format(parada["usado"], limite)
    if parado == AL_LIMITE:
        return i18n.t(
            "Has llegado al {0} %: no arranco nada más hasta que se renueve tu semana."
        ).format(limite)
    if parado == RITMO and parada.get("porHora"):
        return i18n.t(
            "Vas más deprisa de lo que aguanta tu semana hasta que se renueve: arranco cuando "
            "baje el ritmo."
        )
    if parado == RITMO:
        return i18n.t(
            "Reparto tu límite en la semana: a estas alturas toca hasta el {0} % y ya está "
            "gastado. Arranco cuando pase más semana."
        ).format(parada.get("toca"))
    if parado == AGOTADA and parada.get("modelo"):
        return i18n.t("Tu límite de {0} está agotado: espero a que se renueve.").format(
            str(parada["modelo"]).capitalize()
        )
    textos = {
        SOLO_CARPETA: i18n.t(solo_carpeta.SIN_AUTOMATICAS),
        EN_PAUSA: i18n.t("Está en pausa: no empiezo tareas nuevas hasta que lo reanudes."),
        AGOTADA: i18n.t("Tu suscripción está agotada por ahora: espero a que se renueve."),
        SIN_SESION: i18n.t("Parado: Claude no tiene la sesión iniciada"),
        FALLANDO: i18n.t("Parado: Claude está fallando, lo reintento dentro de un rato."),
        SIN_FECHA: i18n.t(
            "No sé cuándo se renueva tu semana: con «Repartir el límite en la semana» encendido "
            "no arranco nada hasta saberlo."
        ),
        SIN_DATO: i18n.t("Sin dato de uso: no arranco nada hasta tener uno reciente."),
        SIN_REPARTO: i18n.t("Todos los proyectos encendidos están a 0 % en el reparto."),
        "ram": i18n.t("Sin memoria libre en el equipo: arranco cuando quede sitio."),
        "cpu": i18n.t("El equipo está muy cargado: arranco cuando baje."),
        "gpu": i18n.t("La memoria de la GPU ha llegado a tu tope: arranco cuando baje."),
    }
    return textos.get(str(parado))


def _limite_dicho(store: Store) -> int:
    """El límite semanal tal como se dice en las frases: el techo propio o el de Ajustes."""
    techo = concurrencia.propios(store).techo
    return leer(store).limite if techo is None else round(techo * 100)


def _espera_general(store: Store, cfg: Config, activos: set[str], ahora: datetime) -> str | None:
    """Por qué una tarea sin motivo propio no arranca ya: el freno que las para a todas o, sin
    él, el cupo de «a la vez» lleno. None si puede entrar en la siguiente pasada."""
    if frase := _frase_del_freno(_parada(store, cfg, activos, ahora), _limite_dicho(store)):
        return frase
    van, caben = ciclo.en_marcha(store), a_la_vez(store)
    if van < caben:
        return None
    if van > caben:
        return i18n.t("Espera sitio: hay {0} en marcha y tu máximo es {1}").format(van, caben)
    return i18n.t("Espera sitio: van {0} de {1} a la vez").format(van, caben)


def _por_grupos(frenadas: Iterable[Mapping[str, Any]], claros: bool = False) -> str:
    """«2 esperan a otra · 1 aparcada»: cuántas de las frenadas hay de cada causa. `claros`: sin
    las palabras del tablero, para la carta."""
    textos = {
        tareas.ESPERA_OTRA: (i18n.t("espera a otra"), i18n.t("esperan a otra")),
        tareas.MAS_TARDE: (i18n.t("con inicio más adelante"), i18n.t("con inicio más adelante")),
        tareas.ESPERA_PERSONA: (i18n.t("pendiente de ti"), i18n.t("pendientes de ti")),
        tareas.APARCADA: (i18n.t("aparcada"), i18n.t("aparcadas")),
        tareas.SIN_PARTE: (
            i18n.t("en un proyecto a 0 % del reparto"),
            i18n.t("en proyectos a 0 % del reparto"),
        ),
        tareas.FALLO_RECIENTE: (i18n.t("falló hace poco"), i18n.t("fallaron hace poco")),
        tareas.EN_LIMITE: (
            i18n.t("en un proyecto en su límite"),
            i18n.t("en proyectos en su límite"),
        ),
        tareas.OTRA_CAUSA: (i18n.t("por otra causa"), i18n.t("por otras causas")),
    }
    if claros:
        textos[tareas.APARCADA] = (
            i18n.t("en pausa o dejada para más adelante"),
            i18n.t("en pausa o dejadas para más adelante"),
        )
    return tareas.contar_grupos(Counter(x["grupo"] for x in frenadas), textos, textos)


def _frase_sin_listas(d: Mapping[str, Any]) -> str | None:
    """Sin ninguna tarea lista en los encendidos, cuántas hay de cada causa."""
    if any(p["listas"] for p in d["proyectos"] if p["activo"]):
        return None
    cuenta = _por_grupos(d["frenadas"])
    return i18n.t("No hay tareas listas: {0}.").format(cuenta) if cuenta else None


def frase_de_parada(d: Mapping[str, Any]) -> str | None:
    """De `resumen`, por qué no arranca nada; None si no hay nada que explicar."""
    if d.get("pausa", {}).get("todo"):
        if d.get("apagado") == "total":
            return i18n.t("Todo parado: lo que estaba a medias sigue cuando reanudes.")
        return i18n.t("Todo en pausa: no empiezo tareas nuevas.")
    if not any(p.get("activo") for p in d.get("proyectos", [])):
        return None  # sin encender las tareas automáticas no hay nada parado
    return d.get("paradoFrase") or _frase_sin_listas(d)


def resumen(nucleo: Nucleo, ahora: datetime) -> dict[str, Any]:
    """Los ajustes, las tareas listas de cada proyecto (y las del usuario que podría darle), lo
    que hay en marcha y por qué no arranca nada (`parado`, y `reintento` si vuelve solo)."""
    store, cfg = nucleo.store, nucleo.cfg
    a = leer(store)
    activos = {x for x in a.proyectos if x in cfg.scopes}
    foto = _foto(store, ahora)
    foto.sin_parte = _sin_parte(store, activos)
    registro = nucleo.registro or Registro()
    reparto = estado_del_reparto(store, activos)
    if reparto is not None:
        gastos = _gastado(foto, inicio_de_semana(store, ahora))
        total = sum(g.tokens for s, g in gastos.items() if s in activos)
        reparto["gastado"] = _enteros(
            {s: (gastos[s].tokens / total if total and s in gastos else 0.0) for s in activos}
        )
    listas: dict[str, int] = {}
    for task in _disponibles(foto, set(cfg.scopes), registro, ahora):
        listas[task["scope"]] = listas.get(task["scope"], 0) + 1

    tuyas: dict[str, int] = {}
    for task in foto.tablero.tasks.values():
        if (
            not es_ia(task)
            and estado(task) in ("frontier", "pending")
            and _quieta(store, cfg, task) is None
        ):
            tuyas[task["scope"]] = tuyas.get(task["scope"], 0) + 1

    def vivas(campo: str) -> int:
        return sum(
            foto.automatico(sid).get("status") in ciclo.VIVOS
            for sid, s in foto.sesiones.items()
            if s.get(campo) and sid in foto.runs
        )

    parada = _parada(store, cfg, activos, ahora)
    if activos and parada["parado"] is None and activos <= foto.sin_parte:
        parada["parado"] = SIN_REPARTO
    elif (
        activos
        and parada["parado"] is None
        and (modelo := _modelo_agotado(store, cfg, foto, activos, registro, ahora))
    ):
        parada = {"parado": AGOTADA, "modelo": modelo}
    parada["paradoFrase"] = _frase_del_freno(parada, _limite_dicho(store))
    colores = {d["id"]: d["data"].get("color") for d in store.list("scopes")}
    return {
        **_mandos(store, cfg, foto, activos, registro, ahora),
        "disponible": True,
        "lecturaApagada": uso.lectura_apagada(store),
        "conClave": uso.con_clave(),
        "proyectos": [
            {
                "id": sid,
                "nombre": s.name,
                "color": colores.get(sid),
                "activo": sid in activos,
                "listas": listas.get(sid, 0),
                "tuyas": tuyas.get(sid, 0),
                "soloPrioritario": sid in foto.solo_prio,
            }
            for sid, s in cfg.scopes.items()
        ],
        "aLaVez": a.a_la_vez,
        "limite": a.limite,
        "repartir": a.repartir,
        "porHora": a.por_hora,
        "cortar": a.cortar,
        "topeTarea": a.tope_tarea,
        "subir": modelo_tarea.leer(store).veces,
        "reparto": reparto,
        "version": a.version,
        "opciones": {"aLaVez": list(A_LA_VEZ), "limite": list(LIMITES)},
        "concurrencia": _concurrencia(store),
        "apagado": apagado.modo(store),
        "trabajando": vivas("launcher"),
        "revisando": vivas("review"),
        **parada,
    }


def _concurrencia(store: Store) -> dict[str, Any]:
    """Lo propio de `config/concurrencia` y lo que tiene el equipo, para Ajustes."""
    propio = concurrencia.propios(store)
    minimo, media = concurrencia.objetivos(store)
    lectura = recursos.leer()
    return {
        "max": propio.max,
        "min": minimo,
        "media": media,
        "ramMaxGb": propio.ram_max_gb,
        "gpuMaxGb": propio.gpu_max_gb,
        "techo": None if propio.techo is None else round(propio.techo * 100),
        "tope": concurrencia.TOPE,
        "ramTotalGb": lectura.mem_total_gb if lectura else None,
        "gpuTotalGb": lectura.gpu_total_gb if lectura else None,
    }


def _ilegible(doc: Doc) -> dict[str, str]:
    d = doc["data"]
    campos = {"proyecto": "scope", "tipo": "tipo", "cita": "cita"}
    return {"id": doc["id"], **{k: str(d.get(v) or "") for k, v in campos.items()}}


def _mandos(
    store: Store,
    cfg: Config,
    foto: _Foto,
    activos: set[str],
    registro: Registro,
    ahora: datetime,
) -> dict[str, Any]:
    """La pausa, las directivas vigentes, los objetivos que se pueden señalar y por qué no arranca
    cada tarea de Claude por empezar en los proyectos encendidos."""
    goals = foto.vista.goals
    paradas = []
    for tid, task in sorted(foto.tablero.tasks.items()):
        if (
            task.get("scope") not in activos
            or not es_ia(task)
            or estado(task) not in ("frontier", "pending")
        ):
            continue
        try:
            causa = _causa(foto, task, registro, ahora)
        except Exception:  # una tarea mal escrita no tapa a las demás
            log.exception("%s: no se pudo mirar por qué no arranca", tid)
            continue
        if causa is not None:
            titulo = str(task.get("title") or tid)
            paradas.append(
                {
                    "id": tid,
                    "proyecto": task["scope"],
                    "titulo": titulo,
                    "motivo": causa[0],
                    "grupo": causa[1],
                }
            )

    def nombre(gid: str) -> str:
        g = goals.get(gid) or {}
        return str(g.get("short") or g.get("title") or gid)

    return {
        "pausa": foto.bloqueos.to_dict(),
        "relleno": foto.relleno,
        "directivas": [
            {
                "id": d.id,
                "proyecto": d.scope,
                "tipo": d.tipo,
                "que": [nombre(g) for g in sorted(d.objetivos)]
                + [i18n.t(areas.AREAS.get(a, a)) for a in d.areas],
            }
            for d in foto.vista.directivas
            if d.scope in cfg.scopes
        ],
        "ilegibles": [_ilegible(d) for d in foto.ilegibles],
        "objetivos": [
            {"id": gid, "proyecto": g.get("scope"), "titulo": nombre(gid)}
            for gid, g in sorted(goals.items())
            if g.get("scope") in cfg.scopes
            and g.get("type", "goal") == "goal"
            and g.get("status") in (None, "activo")
        ],
        "areas": [{"id": a, "nombre": i18n.t(n)} for a, n in areas.AREAS.items()],
        "frenadas": paradas,
    }
