"""Cuántas tareas a la vez y con qué topes, cambiable en caliente: `config/concurrencia`.

El documento es `{min, media, max, ramMaxGb, gpuMaxGb, techo, at, by}`: cuántas a la vez (`max`;
`min` y `media` son objetivos para un lanzador que los use), los topes de RAM y de memoria de GPU en
GB y el `techo`, la fracción de la semana de la suscripción que se deja gastar (0,3 a 1,0). Lo que
no
esté (o esté ilegible) lo pone quien llama con su `base`. `efectivos` es lo que vale ahora;
`guardar` valida y escribe con versión. Las tareas automáticas solo usan lo que la persona puso
(`propios` y `objetivos`): sin documento, todo sigue como en Ajustes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from bandeja import i18n
from bandeja.linea import iso
from bandeja.recursos import Lectura
from bandeja.store import DELETE, Doc, Store, Write

COLECCION = "config"
DOC = "concurrencia"
TOPE = 40  # ni un equipo ni una suscripción dan para más tareas a la vez que esto
CAMPOS = ("min", "media", "max", "ramMaxGb", "gpuMaxGb", "techo")
ENTEROS = ("min", "media", "max")
TECHO_MIN = 0.3  # por debajo de un 30 % de la semana no hay trabajo que valga la pena
TECHO_MAX = 1.0
EPS = 1e-9
NOMBRES = {"min": "El mínimo", "media": "La media", "max": "El máximo"}
DE_SERIE = 3  # hasta aquí no cambia nada en el equipo: ni frenos de recursos ni más runs a la vez
MARGEN_CHATS = 2  # sitio para hablar mientras las tareas automáticas ocupan lo suyo


@dataclass(frozen=True)
class Ajustes:
    """Lo que vale ahora. `ram_max_gb` None es «lo que quede libre tras la reserva» y `gpu_max_gb`
    None, «sin límite». `fuente` dice, campo a campo, si viene del `store` o de la base (`json`)."""

    min: int
    media: int
    max: int
    ram_max_gb: float | None
    gpu_max_gb: float | None
    fuente: dict[str, str] = field(default_factory=dict)
    techo: float = 0.9

    def to_dict(self) -> dict[str, Any]:
        return {
            "min": self.min,
            "media": self.media,
            "max": self.max,
            "ramMaxGb": self.ram_max_gb,
            "gpuMaxGb": self.gpu_max_gb,
            "techo": self.techo,
        }


def _entero(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return v if isinstance(v, int) and 0 <= v <= TOPE else None


def _gb(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v) or v <= 0:
        return None
    return float(v)


def _techo(v: Any) -> float | None:
    """Una fracción de la semana entre `TECHO_MIN` y `TECHO_MAX`; None si no lo es."""
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
        return None
    if v < TECHO_MIN - EPS or v > TECHO_MAX + EPS:
        return None
    return round(min(TECHO_MAX, max(TECHO_MIN, float(v))), 4)


def techo_guardado(store: Store) -> float | None:
    """El techo de `config/concurrencia`, o None si no hay uno legible."""
    doc = store.get(COLECCION, DOC)
    return _techo(doc["data"].get("techo")) if doc else None


@dataclass(frozen=True)
class Propios:
    """Solo lo que la persona puso y se lee bien; None, no lo puso."""

    max: int | None = None
    ram_max_gb: float | None = None
    gpu_max_gb: float | None = None
    techo: float | None = None


def propios(store: Store) -> Propios:
    doc = store.get(COLECCION, DOC)
    datos = doc["data"] if doc else {}
    return Propios(
        _entero(datos.get("max")),
        _gb(datos.get("ramMaxGb")),
        _gb(datos.get("gpuMaxGb")),
        _techo(datos.get("techo")),
    )


def objetivos(store: Store) -> tuple[int, int]:
    """(mínimo, media) de tareas a la vez que puso la persona; 0, sin poner. La media nunca queda
    por debajo del mínimo."""
    doc = store.get(COLECCION, DOC)
    datos = doc["data"] if doc else {}
    minimo = _entero(datos.get("min")) or 0
    return minimo, max(_entero(datos.get("media")) or 0, minimo)


def tope_de_runs(store: Store) -> int:
    """Cuántos runs a la vez hacen falta para lo que la persona puso; 0, los de la configuración."""
    n = propios(store).max
    return n + MARGEN_CHATS if n is not None and n > DE_SERIE else 0


def _mezcla(datos: dict[str, Any], base: Ajustes) -> tuple[dict[str, Any], dict[str, str]]:
    """Cada campo: el del documento si es legible y, si no, el de la base; y de dónde salió."""
    fuente = dict(base.fuente)
    valores: dict[str, Any] = {
        "min": base.min,
        "media": base.media,
        "max": base.max,
        "ramMaxGb": base.ram_max_gb,
        "gpuMaxGb": base.gpu_max_gb,
        "techo": base.techo,
    }
    for campo in CAMPOS:
        if campo in ENTEROS:
            leido: Any = _entero(datos.get(campo))
        elif campo == "techo":
            leido = _techo(datos.get(campo))
        else:
            leido = _gb(datos.get(campo))
        if leido is not None:
            valores[campo] = leido
            fuente[campo] = "store"
    return valores, fuente


def efectivos(store: Store, base: Ajustes) -> Ajustes:
    """Los del store mandan sobre los de la base, campo a campo. Un campo ilegible cae al de la
    base; si la mezcla no cuadra (mínimo por encima de la media, media por encima del máximo) se
    sube la media y el máximo antes que bajar lo que la persona puso."""
    doc = store.get(COLECCION, DOC)
    valores, fuente = _mezcla(doc["data"] if doc else {}, base)
    media = max(valores["media"], valores["min"])
    return Ajustes(
        valores["min"],
        media,
        max(valores["max"], media),
        valores["ramMaxGb"],
        valores["gpuMaxGb"],
        fuente,
        valores["techo"],
    )


def _num(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _error_entero(campo: str, v: Any) -> ValueError:
    plantilla = i18n.t("{0} tiene que ser un número entero entre 0 y {1}: {2}")
    return ValueError(plantilla.format(i18n.t(NOMBRES[campo]), TOPE, repr(v)))


def validar(
    store: Store,
    base: Ajustes,
    cambios: dict[str, Any],
    lectura: Lectura | None = None,
) -> tuple[dict[str, Any], Doc | None]:
    """Comprueba `cambios` junto a lo que ya vale, sin escribir nada: devuelve los valores ya
    normalizados y el documento previo. Lanza `ValueError` con el motivo si no cuadra."""
    if not cambios:
        raise ValueError(i18n.t("No hay nada que cambiar"))
    desconocidos = sorted(set(cambios) - set(CAMPOS))
    if desconocidos:
        raise ValueError(i18n.t("Campo desconocido: {0}").format(", ".join(desconocidos)))
    nuevos: dict[str, Any] = {}
    for campo, v in cambios.items():
        if v is None:
            continue
        if campo in ENTEROS:
            n = _entero(v)
            if n is None:
                raise _error_entero(campo, v)
            nuevos[campo] = n
        elif campo == "techo":
            t = _techo(v)
            if t is None:
                plantilla = i18n.t(
                    "El techo de la semana tiene que ser una fracción entre {0} y {1} "
                    "(30 % a 100 %): {2}"
                )
                raise ValueError(plantilla.format(f"{TECHO_MIN:g}", f"{TECHO_MAX:g}", repr(v)))
            nuevos[campo] = t
        else:
            g = _gb(v)
            if g is None:
                nombre = i18n.t("RAM" if campo == "ramMaxGb" else "memoria de GPU")
                plantilla = i18n.t("La {0} máxima tiene que ser un número de GB mayor que 0: {1}")
                raise ValueError(plantilla.format(nombre, repr(v)))
            nuevos[campo] = g
    previo = store.get(COLECCION, DOC)
    # Lo que valdría tras escribir: lo guardado y los cambios, encima de la base.
    datos = dict(previo["data"]) if previo else {}
    for campo, v in cambios.items():
        if v is None:
            datos.pop(campo, None)
        else:
            datos[campo] = nuevos[campo]
    v, _ = _mezcla(datos, base)
    if v["min"] > v["max"]:
        plantilla = i18n.t("El mínimo ({0}) no puede pasar del máximo ({1})")
        raise ValueError(plantilla.format(v["min"], v["max"]))
    if v["min"] > v["media"]:
        plantilla = i18n.t("El mínimo ({0}) no puede pasar de la media ({1})")
        raise ValueError(plantilla.format(v["min"], v["media"]))
    if v["media"] > v["max"]:
        plantilla = i18n.t("La media ({0}) no puede pasar del máximo ({1})")
        raise ValueError(plantilla.format(v["media"], v["max"]))
    if lectura is not None:
        if (
            "ramMaxGb" in nuevos
            and lectura.mem_total_gb is not None
            and nuevos["ramMaxGb"] > lectura.mem_total_gb
        ):
            plantilla = i18n.t(
                "La RAM máxima ({0} GB) no puede pasar de la memoria del PC ({1} GB)"
            )
            raise ValueError(plantilla.format(_num(nuevos["ramMaxGb"]), _num(lectura.mem_total_gb)))
        if (
            "gpuMaxGb" in nuevos
            and lectura.gpu_total_gb is not None
            and nuevos["gpuMaxGb"] > lectura.gpu_total_gb
        ):
            plantilla = i18n.t(
                "La memoria de GPU máxima ({0} GB) no puede pasar de la de la GPU ({1} GB)"
            )
            raise ValueError(plantilla.format(_num(nuevos["gpuMaxGb"]), _num(lectura.gpu_total_gb)))
    return nuevos, previo


def guardar(
    store: Store,
    base: Ajustes,
    cambios: dict[str, Any],
    ahora: datetime,
    by: str,
    lectura: Lectura | None = None,
) -> Doc:
    """Escribe lo que prepara `escritura`."""
    return store.batch([escritura(store, base, cambios, ahora, by, lectura)])[0]


def escritura(
    store: Store,
    base: Ajustes,
    cambios: dict[str, Any],
    ahora: datetime,
    by: str,
    lectura: Lectura | None = None,
) -> Write:
    """Valida `cambios` (un subconjunto de `CAMPOS`; `None` borra el campo y vuelve a la base) junto
    a lo que ya vale y devuelve la escritura de `config/concurrencia` con su `if_version`. Lanza
    `ValueError` con el motivo si no cuadra; al aplicarla, `VersionConflict` si otro escribió."""
    nuevos, previo = validar(store, base, cambios, lectura)
    datos: dict[str, Any] = {c: nuevos[c] for c, v in cambios.items() if v is not None}
    datos["at"] = iso(ahora)
    datos["by"] = by
    op = "set" if previo is None else "update"
    if previo is not None:
        datos |= {c: {DELETE: True} for c, v in cambios.items() if v is None}
    version = previo["version"] if previo else None
    return {"op": op, "collection": COLECCION, "doc_id": DOC, "data": datos, "if_version": version}
