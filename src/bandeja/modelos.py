"""Modelo por tipo de tarea: qué modelo usa cada tipo de trabajo.

El usuario lo elige en Ajustes de la bandeja y se APLICA: cada run guarda su `tipo` y se lanza
con el modelo de ese tipo; los subagentes del plugin salen con el `model` de su tipo (plugin de
ejecución, `plugin_de_ejecucion`) y la sesión principal recibe la regla para delegar por tipo
(`regla_modelos`).

La configuración vive en `config/modelos`:
`{"porDefecto": {tipo: modelo}, "proyectos": {scope: {tipo: modelo}}, "cadenas": {tipo: [ref]}}`.
`respaldo`: `{tipo: ref}`, el modelo de fuera de Claude al que pasa ese tipo cuando la suscripción
de Claude se agota (la «secundaria» de Ajustes; `orden` y `guardar_orden` hablan en principal y
secundaria).
`cadenas`: por tipo, la lista ordenada de modelos de Codex u OpenCode (`proveedor/modelo`) con la
que se ejecuta ese tipo en vez de Claude; el primero que no esté agotado. Lo que el usuario no ha
tocado usa `PROPUESTA_CADENAS`; una lista vacía guardada es «a Claude» a propósito. `historial`:
los últimos cambios (cuándo, quién, qué) para rastrear lo configurado. «proyectos» es la
sobrescritura por proyecto (pantalla de Ajustes del proyecto): `guardar_proyecto` la
escribe, `modelo_de_tipo(..., scope)` la aplica y `guardar` (el global) la conserva tal cual. Un
tipo sin sobrescritura usa el global («igual que el global»).

Cómo se sabe el tipo de un run (en este orden):
1. la sesión lo trae marcado (`tipo`, p. ej. una revisión automática es `supervision`);
2. el prompt empieza por una skill de `SKILL_TIPO` (vacío de serie: una extensión lo amplía con
   `registrar_tipos_skill`; p. ej. `/resumen-diario` → `resumen`);
3. la tarea de la sesión: etiqueta `tipo:<tipo>` y, si no, su `kind` (`KIND_TIPO`; una
   investigación de tamaño S es `investigacion_ligera` y el código de tamaño S, `codigo_ligero`);
4. sin nada de lo anterior, es una conversación con el usuario: `conversacion`.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import codex, cola_mcp, i18n, opencode, uso
from bandeja.pesos import PESOS
from bandeja.store import Doc, Store, VersionConflict

log = logging.getLogger(__name__)

COLECCION = "config"
DOC_ID = "modelos"

# Orden = el de la vista. `defecto` es la propuesta inicial (la decide el usuario en la pantalla).
TIPOS: dict[str, dict[str, str]] = {
    "codigo": {
        "nombre": "Código",
        "ayuda": "Escribir y arreglar código, tests y scripts.",
        "defecto": "sonnet",
    },
    "codigo_ligero": {
        "nombre": "Código ligero",
        "ayuda": "Código de tamaño S (tests, scripts, arreglos cortos): candidato a OpenCode Go.",
        "defecto": "sonnet",
    },
    "resumen": {
        "nombre": "Resumen de textos",
        "ayuda": "Lo mecánico: resumir, titular, dar formato (el ayudante).",
        "defecto": "haiku",
    },
    "investigacion_intensiva": {
        "nombre": "Investigación intensiva",
        "ayuda": "Buscar, contrastar y juzgar: también las rondas periódicas y los informes.",
        "defecto": "sonnet",
    },
    "investigacion_ligera": {
        "nombre": "Investigación ligera",
        "ayuda": "Consultas rápidas, datos sueltos, comprobar un hecho.",
        "defecto": "haiku",
    },
    "supervision": {
        "nombre": "Supervisión y revisión",
        "ayuda": "Revisar entregas, criticar, evaluar.",
        "defecto": "opus",
    },
    "conversacion": {
        "nombre": "Conversación",
        "ayuda": "Charlar con el asistente: la que menos inteligencia pide.",
        "defecto": "opus",
    },
}

# Alias de `claude --model` y su peso relativo en el límite (la vista pinta el grosor). La escala
# es la única del producto: `bandeja.pesos`.
MODELOS: dict[str, dict[str, Any]] = {
    "haiku": {"nombre": "Haiku", "peso": PESOS["haiku"]},
    "sonnet": {"nombre": "Sonnet", "peso": PESOS["sonnet"]},
    "opus": {"nombre": "Opus", "peso": PESOS["opus"]},
    "fable": {"nombre": "Fable", "peso": PESOS["fable"]},
}

# Cuánto piensa cada modelo en una conversación nueva si la persona no elige otra cosa. Opus en bajo
# da más que Sonnet gastando poco.
ESFUERZO_CONVERSACION: dict[str, str] = {"opus": "low"}

POR_DEFECTO: dict[str, str] = {t: str(v["defecto"]) for t, v in TIPOS.items()}

# Propuesta inicial de OpenCode por tipo: NINGUNA. Un run de OpenCode no
# tiene las skills ni las herramientas de la bandeja: mandarle tareas que dependen de ellas las deja
# «hechas» sin hacer nada. OpenCode solo corre en los tipos donde el usuario guarde una lista en
# Ajustes.
PROPUESTA_CADENAS: dict[str, list[str]] = {}
# Codex no hace commits, no sale a internet ni escribe en el tablero: solo vale donde no hace falta.
TIPOS_CODEX = ("conversacion", "resumen")
CODEX_NO = (
    "Codex no puede hacer commits, usar internet ni escribir en el tablero: no sirve para "
    "«{nombre}». Úsalo en «Conversación» o «Resumen de textos»."
)
HISTORIAL_MAX = 30
QUIEN = "Ajustes"  # `by` de lo que se guarda desde la web (un solo usuario)

# Tipo de una tarea del tablero según su `kind`. Lo no listado (kind nuevo) trabaja como código.
KIND_TIPO: dict[str, str] = {
    "build": "codigo",
    "task": "codigo",
    "loop": "codigo",
    "research": "investigacion_intensiva",
    "plan": "investigacion_intensiva",
    "plan-epic": "investigacion_intensiva",
    "review": "supervision",
    "decision": "supervision",
    "manual": "conversacion",
}
TIPO_DE_KIND_DESCONOCIDO = "codigo"
PREFIJO_ETIQUETA = "tipo:"

# Skills que fijan el tipo del run por el prompt (`/skill args`). Vacío de serie: una extensión
# registra las suyas con `registrar_tipos_skill`.
SKILL_TIPO: dict[str, str] = {}

# Tipo de cada agente del plugin (`agents/<rol>.md`) cuando corre como subagente. Vacío de serie:
# una extensión registra los suyos con `registrar_tipos_agente`.
AGENTE_TIPO: dict[str, str] = {}


def _registrar(destino: dict[str, str], tipos: Mapping[str, str]) -> None:
    for nombre, tipo in tipos.items():
        if tipo not in TIPOS:
            raise ValueError(
                i18n.t("tipo de modelo desconocido: {0} (tipos: {1})").format(
                    repr(tipo), ", ".join(TIPOS)
                )
            )
        destino[nombre] = tipo


def registrar_tipos_skill(tipos: Mapping[str, str]) -> None:
    """Añade `{skill: tipo}`: el run cuyo prompt empieza por `/skill` toma ese tipo."""
    _registrar(SKILL_TIPO, tipos)


def registrar_tipos_agente(tipos: Mapping[str, str]) -> None:
    """Añade `{agente: tipo}`: el subagente del plugin `agents/<agente>.md` toma ese tipo."""
    _registrar(AGENTE_TIPO, tipos)


# --- configuración -----------------------------------------------------------------------------


def _valido(modelo: Any) -> bool:
    return isinstance(modelo, str) and modelo in MODELOS


def _doc(store: Store) -> Doc | None:
    return store.get(COLECCION, DOC_ID)


def leer(store: Store) -> dict[str, Any]:
    """`{porDefecto, proyectos, cadenas, version…}` siempre completo: lo que falta, la propuesta.

    `cadenas` es la efectiva (lo guardado y, donde el usuario no ha tocado, la propuesta);
    `cadenasGuardadas` lo que hay escrito de verdad (los escritores parten de ahí para no fijar la
    propuesta sin querer) y `cadenasPropias` los tipos que el usuario ha tocado."""
    doc = _doc(store)
    data = doc["data"] if doc else {}
    guardado: dict[str, Any] = (
        data["porDefecto"] if isinstance(data.get("porDefecto"), dict) else {}
    )
    por_defecto = {
        t: guardado.get(t) if _valido(guardado.get(t)) else POR_DEFECTO[t] for t in TIPOS
    }
    proyectos: dict[str, Any] = data["proyectos"] if isinstance(data.get("proyectos"), dict) else {}
    guardadas = _cadenas_validas(data.get("cadenas"))
    efectivas = {t: guardadas.get(t, PROPUESTA_CADENAS.get(t, [])) for t in TIPOS}
    return {
        "porDefecto": por_defecto,
        "proyectos": proyectos,
        "cadenas": {t: c for t, c in efectivas.items() if c},
        "cadenasGuardadas": guardadas,
        "cadenasPropias": sorted(guardadas),
        "respaldo": _respaldo_valido(data.get("respaldo")),
        "historial": _historial(data.get("historial")),
        "version": doc["version"] if doc else 0,
    }


def _historial(crudo: Any) -> list[dict[str, str]]:
    if not isinstance(crudo, list):
        return []
    out = [
        {k: str(e.get(k) or "") for k in ("at", "by", "summary")}
        for e in crudo
        if isinstance(e, dict) and e.get("summary")
    ]
    return out[:HISTORIAL_MAX]


def _con_historial(previo: Mapping[str, Any], by: str, resumen: str) -> list[dict[str, str]]:
    """El historial con este cambio el primero (los más nuevos delante, hasta `HISTORIAL_MAX`)."""
    ahora = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    return [{"at": ahora, "by": by, "summary": resumen[:300]}, *previo["historial"]][:HISTORIAL_MAX]


def _nombre_modelo(m: Any) -> str:
    return str(MODELOS[m]["nombre"]) if m in MODELOS else str(m)


def _texto_cadena(cadena: list[str]) -> str:
    return " → ".join(_nombre_ref(r) for r in cadena) if cadena else "Claude"


def _nombre_ref(ref: str) -> str:
    proveedor, _, ident = ref.partition("/")
    if proveedor == codex.PROVEEDOR:
        return f"{ident} (Codex)"
    cortos = {"opencode-go": "Go", "opencode": "Zen"}
    return f"{ident} ({cortos.get(proveedor) or opencode.nombre_proveedor(proveedor)})"


def _cadenas_validas(crudo: Any) -> dict[str, list[str]]:
    """`{tipo: [ref]}` solo con tipos conocidos, refs de Codex u OpenCode y sin repetidos. Una
    lista vacía se conserva: el usuario vació a propósito la cadena de ese tipo (no vale la
    propuesta)."""
    out: dict[str, list[str]] = {}
    if not isinstance(crudo, dict):
        return out
    for tipo, lista in crudo.items():
        if tipo not in TIPOS or not isinstance(lista, list):
            continue
        out[str(tipo)] = list(
            dict.fromkeys(
                str(r)
                for r in lista
                if codex.es_externo(r) and (tipo in TIPOS_CODEX or not codex.es_codex(r))
            )
        )
    return out


def _respaldo_valido(crudo: Any) -> dict[str, str]:
    if not isinstance(crudo, dict):
        return {}
    return {
        str(t): str(r)
        for t, r in crudo.items()
        if t in TIPOS and codex.es_externo(r) and (not codex.es_codex(r) or t in TIPOS_CODEX)
    }


def orden(cfg: Mapping[str, Any]) -> dict[str, list[str | None]]:
    """`{tipo: [principal, secundaria]}` de lo que devuelve `leer`. Sin secundaria, None: con
    Claude se espera a que vuelva; un modelo local avisa y no sale del equipo."""
    out: dict[str, list[str | None]] = {}
    for t in TIPOS:
        claude = str(cfg["porDefecto"][t])
        cadena = cfg["cadenas"].get(t) or []
        if not cadena:
            out[t] = [claude, cfg["respaldo"].get(t)]
        elif len(cadena) > 1:
            out[t] = [cadena[0], cadena[1]]
        else:
            out[t] = [cadena[0], None if opencode.es_local(cadena[0]) else claude]
    return out


def respaldo_de_tipo(
    store: Store, tipo: str, scope: str | None = None, ahora: datetime | None = None
) -> str | None:
    """La secundaria del tipo, solo si su principal es Claude y Claude está agotado ahora."""
    cfg = leer(store)
    ref = cfg["respaldo"].get(tipo)
    if not ref or cfg["cadenas"].get(tipo):
        return None
    return str(ref) if uso.agotado(store, modelo_de_tipo(store, tipo, scope), ahora) else None


def cadena_de_tipo(store: Store, tipo: str) -> list[str]:
    """La cadena de OpenCode del tipo (vacía = el tipo corre en Claude)."""
    try:
        return list(leer(store)["cadenas"].get(tipo, []))
    except Exception:  # un store ilegible no puede tumbar un lanzamiento: Claude
        log.exception(i18n.t("config/modelos ilegible: sin cadenas de OpenCode"))
        return []


def modelo_de_tipo(store: Store, tipo: str, scope: str | None = None) -> str:
    """Modelo del tipo; con `scope`, la sobrescritura de ese proyecto si existe."""
    try:
        cfg = leer(store)
    except Exception:  # un store ilegible no puede tumbar un lanzamiento: la propuesta
        log.exception(i18n.t("config/modelos ilegible: se usa la propuesta"))
        return POR_DEFECTO.get(tipo, "sonnet")
    proyectos: dict[str, Any] = cfg["proyectos"]
    sobre = proyectos.get(scope) if scope else None
    if isinstance(sobre, dict) and _valido(sobre.get(tipo)):
        return str(sobre[tipo])
    return str(cfg["porDefecto"].get(tipo) or POR_DEFECTO.get(tipo, "sonnet"))


def _cambios_validos(cambios: Mapping[str, Any], *, permite_quitar: bool = False) -> None:
    if not isinstance(cambios, Mapping) or not cambios:
        raise ValueError(i18n.t("faltan los cambios ({tipo: modelo})"))
    for tipo, modelo in cambios.items():
        if tipo not in TIPOS:
            raise ValueError(
                i18n.t("tipo desconocido: {0} (los hay: {1})").format(repr(tipo), list(TIPOS))
            )
        if permite_quitar and modelo is None:
            continue
        if not _valido(modelo):
            raise ValueError(
                i18n.t("modelo no permitido para {0}: {1} (elige entre {2})").format(
                    tipo, repr(modelo), list(MODELOS)
                )
            )


def guardar(store: Store, cambios: Mapping[str, Any], if_version: int, by: str = "yo") -> Doc:
    """Cambia el modelo de uno o varios tipos (`{tipo: modelo}`). ValueError si algo no vale;
    VersionConflict si otro escribió antes. Conserva `proyectos`."""
    _cambios_validos(cambios)
    doc = _doc(store)
    actual = doc["version"] if doc else 0
    if if_version != actual:
        raise VersionConflict(COLECCION, DOC_ID, actual)
    previo = leer(store)
    qué = "; ".join(
        f"{i18n.t(TIPOS[t]['nombre'])}: "
        f"{_nombre_modelo(previo['porDefecto'][t])} → {_nombre_modelo(m)}"
        for t, m in cambios.items()
        if previo["porDefecto"][t] != m
    )
    data = {
        "porDefecto": {**previo["porDefecto"], **dict(cambios)},
        "proyectos": previo["proyectos"],
        "cadenas": previo["cadenasGuardadas"],
        "respaldo": previo["respaldo"],
        "historial": _con_historial(
            previo, by, qué or i18n.t("Modelos por tipo guardados sin cambios")
        ),
        "lastAction": {"by": by, "summary": i18n.t("Modelos por tipo cambiados en Ajustes")},
    }
    return store.set(COLECCION, DOC_ID, data, doc["version"] if doc else None)


_SCOPE_OK = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")


def guardar_proyecto(
    store: Store, scope: str, cambios: Mapping[str, Any], if_version: int, by: str = "yo"
) -> Doc:
    """Sobrescribe el modelo de varios tipos SOLO en `scope` (`{tipo: modelo}`); un `None` quita
    la sobrescritura de ese tipo («igual que el global»). Sin ninguna, el proyecto desaparece de
    `proyectos`. ValueError si algo no vale; VersionConflict si otro escribió antes."""
    if not isinstance(scope, str) or not _SCOPE_OK.match(scope):
        raise ValueError(i18n.t("proyecto no válido: {0}").format(repr(scope)))
    _cambios_validos(cambios, permite_quitar=True)
    doc = _doc(store)
    actual = doc["version"] if doc else 0
    if if_version != actual:
        raise VersionConflict(COLECCION, DOC_ID, actual)
    previo = leer(store)
    proyectos: dict[str, Any] = {k: v for k, v in previo["proyectos"].items()}
    propio: dict[str, Any] = dict(proyectos.get(scope) or {})
    for tipo, modelo in cambios.items():
        if modelo is None:
            propio.pop(tipo, None)
        else:
            propio[tipo] = modelo
    if propio:
        proyectos[scope] = propio
    else:
        proyectos.pop(scope, None)
    qué = "; ".join(
        f"{i18n.t(TIPOS[t]['nombre'])}: {_nombre_modelo(m) if m else i18n.t('igual que el global')}"
        for t, m in cambios.items()
    )
    data = {
        "porDefecto": previo["porDefecto"],
        "proyectos": proyectos,
        "cadenas": previo["cadenasGuardadas"],
        "respaldo": previo["respaldo"],
        "historial": _con_historial(previo, by, i18n.t("Proyecto {0} · {1}").format(scope, qué)),
        "lastAction": {
            "by": by,
            "summary": i18n.t("Modelos de {0} cambiados en Ajustes del proyecto").format(scope),
        },
    }
    return store.set(COLECCION, DOC_ID, data, doc["version"] if doc else None)


MAX_CADENA = 8


def guardar_cadenas(
    store: Store, cadenas: Mapping[str, Any], if_version: int, by: str = "yo"
) -> Doc:
    """Cambia la cadena de OpenCode de varios tipos (`{tipo: [ref]}`); una lista vacía la quita.
    ValueError si algo no vale; VersionConflict si otro escribió antes."""
    if not isinstance(cadenas, Mapping) or not cadenas:
        raise ValueError(i18n.t("faltan las cadenas ({tipo: [modelo]})"))
    nuevas: dict[str, list[str]] = {}
    for tipo, lista in cadenas.items():
        if tipo not in TIPOS:
            raise ValueError(
                i18n.t("tipo desconocido: {0} (los hay: {1})").format(repr(tipo), list(TIPOS))
            )
        if not isinstance(lista, list) or len(lista) > MAX_CADENA:
            raise ValueError(
                i18n.t("la cadena de {0} debe ser una lista de hasta {1}").format(tipo, MAX_CADENA)
            )
        for ref in lista:
            if codex.es_codex(ref):
                if tipo not in TIPOS_CODEX:
                    raise ValueError(i18n.t(CODEX_NO).format(nombre=i18n.t(TIPOS[tipo]["nombre"])))
            else:
                opencode.partir(str(ref))  # ValueError si no es de Codex ni de OpenCode
        nuevas[tipo] = list(dict.fromkeys(str(r) for r in lista))
    doc = _doc(store)
    actual = doc["version"] if doc else 0
    if if_version != actual:
        raise VersionConflict(COLECCION, DOC_ID, actual)
    previo = leer(store)
    antes = previo["cadenas"]  # lo efectivo (con la propuesta), para contar el cambio
    qué = "; ".join(
        i18n.t("{0}: antes {1}, ahora {2}").format(
            i18n.t(TIPOS[t]["nombre"]), _texto_cadena(antes.get(t, [])), _texto_cadena(lista)
        )
        for t, lista in nuevas.items()
        if antes.get(t, []) != lista
    )
    data = {
        "porDefecto": previo["porDefecto"],
        "proyectos": previo["proyectos"],
        "cadenas": {**previo["cadenasGuardadas"], **nuevas},  # también las vacías: «a Claude»
        "respaldo": previo["respaldo"],
        "historial": _con_historial(
            previo, by, qué or i18n.t("Cadenas de OpenCode guardadas sin cambios")
        ),
        "lastAction": {"by": by, "summary": i18n.t("Cadenas de OpenCode cambiadas en Ajustes")},
    }
    return store.set(COLECCION, DOC_ID, data, doc["version"] if doc else None)


def guardar_orden(store: Store, nuevo: Mapping[str, Any], if_version: int, by: str = "yo") -> Doc:
    """Cambia la principal y la secundaria de varios tipos (`{tipo: [principal, secundaria]}`).
    ValueError si algo no vale; VersionConflict si otro escribió antes."""
    if not isinstance(nuevo, Mapping) or not nuevo:
        raise ValueError(i18n.t("falta el orden ({tipo: [principal, secundaria]})"))
    doc = _doc(store)
    actual = doc["version"] if doc else 0
    if if_version != actual:
        raise VersionConflict(COLECCION, DOC_ID, actual)
    previo = leer(store)
    por_defecto = dict(previo["porDefecto"])
    cadenas = dict(previo["cadenasGuardadas"])
    respaldo = dict(previo["respaldo"])
    antes = orden(previo)
    cambios: list[str] = []
    for tipo, par in nuevo.items():
        if tipo not in TIPOS:
            raise ValueError(
                i18n.t("tipo desconocido: {0} (los hay: {1})").format(repr(tipo), list(TIPOS))
            )
        if not isinstance(par, list) or len(par) != 2:
            raise ValueError(i18n.t("{0}: hacen falta principal y secundaria").format(tipo))
        principal, segunda = par
        for m in (principal, *([] if segunda is None else [segunda])):
            if not _valido(m) and not codex.es_externo(m):
                raise ValueError(i18n.t("modelo no permitido para {0}: {1}").format(tipo, repr(m)))
            if codex.es_codex(m) and tipo not in TIPOS_CODEX:
                raise ValueError(i18n.t(CODEX_NO).format(nombre=i18n.t(TIPOS[tipo]["nombre"])))
        if segunda == principal:
            raise ValueError(i18n.t("{0}: la secundaria es la misma que la principal").format(tipo))
        respaldo.pop(tipo, None)
        if _valido(principal):
            if _valido(segunda):
                raise ValueError(
                    i18n.t("{0}: las dos gastan la misma suscripción de Claude").format(tipo)
                )
            por_defecto[tipo] = principal
            cadenas[tipo] = []
            if segunda is not None:
                respaldo[tipo] = segunda
        elif _valido(segunda):
            if opencode.es_local(principal):
                raise ValueError(
                    i18n.t("{0}: un modelo de tu equipo no pasa solo a Claude").format(tipo)
                )
            por_defecto[tipo] = segunda
            cadenas[tipo] = [principal]
        else:
            # Una lista más larga (de antes, o por la API) conserva lo que va detrás.
            cola = [r for r in previo["cadenas"].get(tipo, [])[2:] if r not in par]
            cadenas[tipo] = [principal] if segunda is None else [principal, segunda, *cola]
        if antes[tipo] != par:
            cambios.append(
                f"{i18n.t(TIPOS[tipo]['nombre'])}: {_texto_par(antes[tipo])} → {_texto_par(par)}"
            )
    data = {
        "porDefecto": por_defecto,
        "proyectos": previo["proyectos"],
        "cadenas": cadenas,
        "respaldo": respaldo,
        "historial": _con_historial(
            previo, by, "; ".join(cambios) or i18n.t("Modelos sin cambios")
        ),
        "lastAction": {"by": by, "summary": i18n.t("Modelos cambiados en Ajustes")},
    }
    return store.set(COLECCION, DOC_ID, data, doc["version"] if doc else None)


def _texto_par(par: list[str | None]) -> str:
    principal, segunda = (
        _nombre_ref(m) if m and "/" in m else m and _nombre_modelo(m) for m in par
    )
    return (
        i18n.t("{0} (si se agota, {1})").format(principal, segunda) if segunda else str(principal)
    )


def quitar_proyectos(store: Store, if_version: int, by: str = "yo") -> Doc:
    """Todos los proyectos vuelven a usar los modelos generales."""
    doc = _doc(store)
    actual = doc["version"] if doc else 0
    if doc is None or if_version != actual:
        raise VersionConflict(COLECCION, DOC_ID, actual)
    previo = leer(store)
    tenian = "; ".join(
        f"{p}: {', '.join(f'{t} {m}' for t, m in d.items())}"
        for p, d in previo["proyectos"].items()
    )
    data = {
        **doc["data"],
        "proyectos": {},
        "historial": _con_historial(
            previo, by, i18n.t("Sin modelos por proyecto; tenían {0}").format(tenian)
        ),
        "lastAction": {"by": by, "summary": i18n.t("Modelos por proyecto quitados en Ajustes")},
    }
    return store.set(COLECCION, DOC_ID, data, doc["version"])


def sobrescritos(store: Store, scope: str | None) -> dict[str, str]:
    """Los tipos que `scope` sobrescribe (solo los válidos); vacío si usa todos los globales."""
    if not scope:
        return {}
    sobre = leer(store)["proyectos"].get(scope)
    if not isinstance(sobre, dict):
        return {}
    return {t: str(m) for t, m in sobre.items() if t in TIPOS and _valido(m)}


# --- qué tipo es cada cosa ---------------------------------------------------------------------


def tipo_de_tarea(tarea: Mapping[str, Any], tamano: str | None = None) -> str:
    """Tipo de una tarea del tablero: etiqueta `tipo:<tipo>` o, si no, su `kind`."""
    for etiqueta in tarea.get("labels") or []:
        e = str(etiqueta).strip().lower()
        if e.startswith(PREFIJO_ETIQUETA) and e[len(PREFIJO_ETIQUETA) :] in TIPOS:
            return e[len(PREFIJO_ETIQUETA) :]
    tipo = KIND_TIPO.get(str(tarea.get("kind") or ""), TIPO_DE_KIND_DESCONOCIDO)
    if tipo == "investigacion_intensiva" and tarea.get("kind") == "research" and tamano == "S":
        return "investigacion_ligera"
    if tipo == "codigo" and tamano == "S":  # Lo pequeño puede ir a OpenCode Go
        return "codigo_ligero"
    return tipo


_SKILL = re.compile(r"^/(?:[\w-]+:)?([\w-]+)")


def tipo_de_prompt(prompt: str) -> str | None:
    """`/mi-skill 2026-11-30` → el tipo registrado para `mi-skill`; sin skill conocida, None."""
    m = _SKILL.match((prompt or "").lstrip())
    return SKILL_TIPO.get(m.group(1)) if m else None


def tipo_de_sesion(store: Store, task_id: str | None) -> str:
    """Tipo de una sesión nueva: el de su tarea; sin tarea, una conversación con el usuario."""
    if task_id:
        doc = store.get("tasks", task_id)
        if doc is not None:
            return tipo_de_tarea(doc["data"])
    return "conversacion"


def tipo_de_run(sesion: Mapping[str, Any], prompt: str) -> str:
    """El tipo del run: lo que dice su prompt, lo que trae la sesión o una conversación."""
    por_prompt = tipo_de_prompt(prompt)
    if por_prompt:
        return por_prompt
    t = sesion.get("tipo")
    return str(t) if t in TIPOS else "conversacion"


def marcar_sesion(store: Store, sid: str, tipo: str, auto: bool = True) -> None:
    """Apunta `tipo` (y si su modelo sigue a Ajustes) en la sesión; nunca rompe un lanzamiento."""
    try:
        for _ in range(5):
            doc = store.get("sessions", sid)
            if doc is None:
                return
            try:
                store.update("sessions", sid, {"tipo": tipo, "modelAuto": auto}, doc["version"])
                return
            except VersionConflict:
                continue
    except Exception:
        log.exception(i18n.t("no se pudo marcar el tipo de la sesión %s"), sid)


# --- aplicarlo ---------------------------------------------------------------------------------


def regla_modelos(store: Store, scope: str | None = None) -> str:
    """Instrucción para la sesión principal: delegar por tipo con el `model` de Ajustes (el del
    proyecto, si sobrescribe alguno)."""
    filas = "\n".join(
        f"- {i18n.t(TIPOS[t]['nombre'])} ({t}): `{modelo_de_tipo(store, t, scope)}`" for t in TIPOS
    )
    antes = i18n.t(
        "MODELOS POR TIPO (Ajustes de la bandeja; los fija el usuario). Al lanzar un agente "
        "genérico o un `claude -p`, pasa `model` según el tipo del encargo:\n"
    )
    despues = i18n.t(
        "Los agentes de un plugin ya traen el suyo: a esos no les pases `model`. No subas a uno "
        "más caro por tu cuenta: si un encargo exige más, dilo en tu entrega."
    )
    return f"{antes}{filas}\n{despues}"


# `.venv` sí se enlaza: `uv run --project <plugin>` no crea un segundo entorno.
IGNORAR = {"agents", ".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
_MODEL = re.compile(r"^model:.*$", re.MULTILINE)


def con_modelo(texto: str, modelo: str) -> str:
    """El `agents/<rol>.md` con el `model` del frontmatter cambiado (o añadido)."""
    if not texto.startswith("---\n"):
        return texto
    fin = texto.find("\n---", 4)
    if fin < 0:
        return texto
    cabecera = texto[4:fin]
    if _MODEL.search(cabecera):
        cabecera = _MODEL.sub(f"model: {modelo}", cabecera, count=1)
    else:
        cabecera = f"{cabecera}\nmodel: {modelo}"
    return f"---\n{cabecera}{texto[fin:]}"


_TOOLS = re.compile(r"^tools:[ \t]*(\S.*?)[ \t]*$", re.MULTILINE)


def con_cola(texto: str) -> str:
    """El agente que escribe código (`Bash` y `Edit` o `Write` en su lista `tools:`), con la
    herramienta `cola`: con la cola encendida es su única forma de publicar y de revisar. Sin
    lista ya las tiene todas."""
    fin = texto.find("\n---", 4) if texto.startswith("---\n") else -1
    lista = _TOOLS.search(texto, 4, fin) if fin > 0 else None
    if not lista:
        return texto
    tools = {t.strip() for t in lista[1].split(",")}
    if "Bash" not in tools or not tools & {"Edit", "Write"} or cola_mcp.NOMBRE_COMPLETO in tools:
        return texto
    return f"{texto[: lista.end(1)]}, {cola_mcp.NOMBRE_COMPLETO}{texto[lista.end(1) :]}"


def modelo_de_agente(store: Store, rol: str, scope: str | None = None) -> str | None:
    tipo = AGENTE_TIPO.get(rol)
    return modelo_de_tipo(store, tipo, scope) if tipo else None


def afecta_a_agentes(store: Store, scope: str | None) -> bool:
    """¿El proyecto sobrescribe algún tipo que lleve algún agente del plugin? (`conversacion`,
    p. ej., no: solo cambia el modelo del run)."""
    return bool(set(sobrescritos(store, scope)) & set(AGENTE_TIPO.values()))


def carpeta_plugin(store: Store, base: Path, scope: str | None) -> Path:
    """Dónde generar el plugin de un run: la carpeta común, o una propia del proyecto si
    sobrescribe el modelo de algún agente (sus subagentes salen con los suyos y no pisan a los de
    otros)."""
    if scope and _SCOPE_OK.match(scope) and afecta_a_agentes(store, scope):
        return base.with_name(f"{base.name}-{scope}")
    return base


PLUGIN_SIN_USO_S = 24 * 3600  # un run puede durar hasta `run_timeout_s`: no se poda lo reciente


def podar_plugins(store: Store, base: Path, ahora: float | None = None) -> list[str]:
    """Borra los `plugin-<scope>` de proyectos que ya no sobrescriben ningún agente y que nadie
    ha tocado en un día. Devuelve los que quitó; nunca falla."""
    import time

    quitados: list[str] = []
    try:
        for d in base.parent.glob(f"{base.name}-*"):
            scope = d.name.removeprefix(f"{base.name}-")
            if not d.is_dir() or afecta_a_agentes(store, scope):
                continue
            if (ahora or time.time()) - d.stat().st_mtime < PLUGIN_SIN_USO_S:
                continue
            shutil.rmtree(d, ignore_errors=True)
            quitados.append(d.name)
    except Exception:
        log.exception(i18n.t("no se pudieron podar los plugins sin uso"))
    return quitados


def plugin_de_ejecucion(
    harness: Path, store: Store, destino: Path, scope: str | None = None
) -> Path:
    """El plugin que se pasa a `claude --plugin-dir`: el del harness con `agents/` generado.

    Es una carpeta de enlaces a todo lo del harness (skills, hooks, org, ops, src…) salvo
    `agents/`, que se reescribe en cada lanzamiento con el `model` de Ajustes y con `cola` en los
    que escriben código. Así no se toca el
    checkout del harness (compartido por todas las sesiones) y un cambio en Ajustes vale desde el
    siguiente run. Si algo falla, se devuelve el harness tal cual (los agentes con su `model`) y
    quien llama lo apunta en el run (`pluginFallback`).
    """
    try:
        destino.mkdir(parents=True, exist_ok=True, mode=0o700)
        for hijo in harness.iterdir():
            if hijo.name in IGNORAR or hijo.name.startswith(".env"):
                continue
            enlace = destino / hijo.name
            if enlace.is_symlink() and Path(os.readlink(enlace)) == hijo:
                continue
            if enlace.is_symlink() or enlace.is_file():
                enlace.unlink()
            elif enlace.exists():
                shutil.rmtree(enlace)
            enlace.symlink_to(hijo)
        for viejo in destino.iterdir():  # un enlace a algo que el harness ya no tiene, fuera
            if viejo.name != "agents" and not (harness / viejo.name).exists():
                if viejo.is_symlink() or viejo.is_file():
                    viejo.unlink()
                else:
                    shutil.rmtree(viejo)
        agentes = destino / "agents"
        agentes.mkdir(exist_ok=True)
        vistos: set[str] = set()
        for md in sorted((harness / "agents").glob("*.md")):
            modelo = modelo_de_agente(store, md.stem, scope)
            texto = md.read_text(encoding="utf-8")
            nuevo = con_cola(con_modelo(texto, modelo) if modelo else texto)
            vistos.add(md.name)
            fuera = agentes / md.name
            if not fuera.is_file() or fuera.read_text(encoding="utf-8") != nuevo:
                tmp = fuera.with_name(f".{md.name}.{os.getpid()}.tmp")
                tmp.write_text(nuevo, encoding="utf-8")
                os.replace(tmp, fuera)  # atómico: otro run puede estar leyéndolo
        for viejo in agentes.glob("*.md"):
            if viejo.name not in vistos:
                viejo.unlink()
        os.utime(destino)  # marca de uso (la poda no toca lo reciente)
        return destino
    except Exception:
        log.exception(i18n.t("no se pudo generar el plugin de ejecución: se usa el del harness"))
        return harness
