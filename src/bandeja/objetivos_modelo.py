"""Modelo de un objetivo de la colección `goals` y su validación.

Un objetivo sin `horizon` se lee como `mes`, sin `status` como `activo` y sin `decidedBy` como de la
persona (`yo`): los objetivos de antes del árbol siguen valiendo. Los hitos (`type: milestone`) no
forman parte del árbol.
"""

from typing import Any

HORIZONTES = ("destino", "mes", "semana", "dia")
ESTADOS = ("propuesto", "activo", "logrado", "abandonado", "sustituido")
VIVOS = ("propuesto", "activo")
LOG_MAX = 30
ORIGENES = ("persona", "revision-diaria", "revision-semanal", "resultado:", "noticia:", "puerta:")
CAMPOS_EXPERIMENTO = ("hipotesis", "metrica", "umbral", "plazo", "abandono")
# Lo que Claude puede tocar en un objetivo de la persona sin preguntarle: su registro y sus fechas.
LIBRES_EN_LOS_DE_LA_PERSONA = frozenset({"log", "reviewAt", "due"})


def es_objetivo(goal: dict[str, Any]) -> bool:
    return bool(goal.get("type", "goal") == "goal")


def horizonte(goal: dict[str, Any]) -> str:
    h = goal.get("horizon")
    return h if h in HORIZONTES else "mes"


def estado(goal: dict[str, Any]) -> str:
    s = goal.get("status")
    return s if s in ESTADOS else "activo"


def de_la_persona(goal: dict[str, Any]) -> bool:
    return bool(goal.get("decidedBy", "yo") == "yo")


def orden(goal: dict[str, Any]) -> int:
    o = goal.get("order")
    return o if isinstance(o, int) and not isinstance(o, bool) else 99


def _lista(valor: Any) -> list[Any]:
    return valor if isinstance(valor, list) else []


def padre(goal: dict[str, Any]) -> str | None:
    p = goal.get("parent")
    return p if isinstance(p, str) else None


def dependencias(goal: dict[str, Any]) -> list[str]:
    """`dependsOn` tolerante: lo que no sea una lista de ids se ignora (lo marca `validar`)."""
    return [d for d in _lista(goal.get("dependsOn")) if isinstance(d, str)]


def validar(goals: dict[str, dict[str, Any]]) -> list[str]:
    """Errores del conjunto de objetivos (vacío = válido). Se comprueba todo a la vez porque
    `parent` y `dependsOn` cruzan documentos."""
    errores: list[str] = []
    arbol = {i: g for i, g in goals.items() if es_objetivo(g)}
    for i, g in sorted(arbol.items()):
        if not g.get("scope") or not g.get("title"):
            errores.append(f"{i}: falta scope o title")
        if "horizon" in g and g["horizon"] not in HORIZONTES:
            errores.append(f"{i}: horizon {g['horizon']!r} no es uno de {', '.join(HORIZONTES)}")
        if "status" in g and g["status"] not in ESTADOS:
            errores.append(f"{i}: status {g['status']!r} no es uno de {', '.join(ESTADOS)}")
        padre = g.get("parent")
        if padre is not None and not isinstance(padre, str):
            errores.append(f"{i}: parent tiene que ser el id de un objetivo")
            padre = None
        deps = g.get("dependsOn")
        if deps is not None and (
            not isinstance(deps, list) or not all(isinstance(d, str) for d in deps)
        ):
            errores.append(f"{i}: dependsOn tiene que ser una lista de ids")
        if padre is not None:
            p = arbol.get(padre)
            if p is None:
                errores.append(f"{i}: parent {padre} no existe")
            elif p.get("scope") != g.get("scope"):
                errores.append(f"{i}: parent {padre} es de otro proyecto")
            elif HORIZONTES.index(horizonte(p)) >= HORIZONTES.index(horizonte(g)):
                errores.append(
                    f"{i}: su parent {padre} ({horizonte(p)}) no tiene un horizonte más largo "
                    f"que {horizonte(g)}"
                )
        for d in dependencias(g):
            if d == i:
                errores.append(f"{i}: depende de sí mismo")
            elif d not in arbol:
                errores.append(f"{i}: dependsOn {d} no existe")
            elif arbol[d].get("scope") != g.get("scope"):
                errores.append(f"{i}: dependsOn {d} es de otro proyecto")
        exp = g.get("experiment")
        if exp is not None and (
            not isinstance(exp, dict) or any(not exp.get(k) for k in CAMPOS_EXPERIMENTO)
        ):
            errores.append(f"{i}: experiment necesita {', '.join(CAMPOS_EXPERIMENTO)}")
        for n, e in enumerate(_lista(g.get("log"))):
            if not isinstance(e, dict) or any(not e.get(k) for k in ("at", "by", "cambio")):
                errores.append(f"{i}: log[{n}] necesita at, by y cambio")
        if len(_lista(g.get("log"))) > LOG_MAX:
            errores.append(f"{i}: log tiene más de {LOG_MAX} entradas")
    errores += _ciclos(arbol, "parent")
    errores += _ciclos(arbol, "dependsOn")
    return errores


def _ciclos(arbol: dict[str, dict[str, Any]], campo: str) -> list[str]:
    def siguientes(i: str) -> list[str]:
        v = arbol[i].get(campo)
        return [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str) and x in arbol]

    errores: list[str] = []
    color: dict[str, int] = {}  # 1 = visitando, 2 = hecho

    def visitar(i: str, camino: list[str]) -> None:
        color[i] = 1
        for s in siguientes(i):
            if color.get(s) == 1:
                ciclo = [*camino[camino.index(s) :], s]
                errores.append(f"ciclo en {campo}: {' → '.join(ciclo)}")
            elif s not in color:
                visitar(s, [*camino, s])
        color[i] = 2

    for i in sorted(arbol):
        if i not in color:
            visitar(i, [i])
    return errores
