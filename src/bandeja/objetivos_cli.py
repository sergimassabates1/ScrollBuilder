"""`bandeja objetivos`: ver el árbol de un proyecto, validarlo y cambiar un objetivo con su rastro.

`cambiar` aplica las reglas de `objetivos_cambiar`: sin `--by yo`, los objetivos de la persona no
cambian de meta. Una tarea automática no puede usar `--by yo` ni, con un cambio de objetivos, dejar
sin freno una tarea que la persona dejó parada o vetó.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Collection, Sequence
from datetime import UTC, datetime
from typing import Any

from bandeja import cli_tablero, i18n, objetivos, objetivos_cambiar, objetivos_modelo
from bandeja.objetivos_arbol import Arbol
from bandeja.store import Store, VersionConflict

VERSION_CONFLICTO = 3  # como `bandeja tablero`: relee y rehaz
NO_PERMITIDO = 4  # es de la persona: pregúntale


def registrar(
    sub: Any,
    *,
    ayuda: str = "Los objetivos de cada proyecto: ver el árbol y cambiarlos",
    ayuda_by: str = "yo (la persona) o el rol que escribe",
    origenes: Sequence[str] = objetivos.ORIGENES,
    scope: str = "Árbol de objetivos de un proyecto, con rango y bloqueos",
) -> Any:
    """Las órdenes comunes; devuelve el grupo por si quien lo usa añade las suyas."""
    ob = sub.add_parser("objetivos", help=i18n.t(ayuda))
    acc = ob.add_subparsers(dest="action", required=True)
    ar = acc.add_parser("arbol", help=i18n.t(scope))
    ar.add_argument("--scope", required=True)
    ar.add_argument("--todos", action="store_true", help=i18n.t("También logrados y abandonados"))
    ar.add_argument("--json", action="store_true", help=i18n.t("Salida en JSON para la vista"))
    acc.add_parser("validar", help=i18n.t("Comprueba padres, dependencias y ciclos de todos"))
    ca = acc.add_parser(
        "cambiar", help=i18n.t("Crea o cambia un objetivo y deja su entrada en log")
    )
    ca.add_argument("--id", required=True)
    ca.add_argument(
        "--data", required=True, help=i18n.t("JSON con los campos que cambian (@fichero, -)")
    )
    ca.add_argument("--by", required=True, help=i18n.t(ayuda_by))
    ca.add_argument("--motivo", required=True)
    ca.add_argument("--origen", required=True, help=", ".join(origenes))
    ca.add_argument("--if-version", type=int)
    return acc


def _json_arbol(a: Arbol, todos: bool) -> dict[str, Any]:
    salida = []
    for i in sorted(a.goals, key=lambda i: (a.efectivo(i), i)):
        g = a.goals[i]
        if not todos and objetivos_modelo.estado(g) not in objetivos_modelo.VIVOS:
            continue
        pr = a.progreso(i)
        salida.append(
            {
                "id": i,
                "title": g.get("title"),
                "short": g.get("short"),
                "horizon": objetivos_modelo.horizonte(g),
                "status": objetivos_modelo.estado(g),
                "decidedBy": g.get("decidedBy", "yo"),
                "parent": g.get("parent"),
                "dependsOn": g.get("dependsOn") or [],
                "due": g.get("due"),
                "rango": list(a.efectivo(i)),
                "bloqueadoPor": a.bloqueado_por(i),
                "hechas": pr.hechas,
                "total": pr.total,
                "pct": pr.pct,
                "abiertas": a.abiertas(i),
            }
        )
    return {"scope": a.scope, "objetivos": salida}


def _comprobar_proyecto(
    store: Store,
    goal_id: str,
    despues: dict[str, Any],
    proyectos: Callable[[Store], Collection[str]],
) -> None:
    """Solo al crear o mover: el de un proyecto que ya se quitó se puede seguir cerrando."""
    antes = store.get("goals", goal_id)
    scope = despues.get("scope")
    if antes and antes["data"].get("scope") == scope:
        return
    hay = list(proyectos(store))
    if scope not in hay:
        cuales = f"hay: {', '.join(hay)}" if hay else "no hay ninguno: añade uno primero"
        raise ValueError(f"el proyecto {scope!r} no existe ({cuales})")


def main(
    args: argparse.Namespace,
    *,
    store: Store | None = None,
    arbol_cls: type[Arbol] = Arbol,
    origenes: Sequence[str] = objetivos.ORIGENES,
    quien: str = objetivos_cambiar.QUIEN,
    proyectos: Callable[[Store], Collection[str]] | None = None,
) -> int:
    """Con `proyectos`, un objetivo solo se crea o se mueve a uno de los que devuelve."""
    store = store or Store(cli_tablero.db_path())
    if args.action in ("validar", "arbol"):
        goals = {d["id"]: d["data"] for d in store.list("goals")}
        if args.action == "validar":
            errores = objetivos_modelo.validar(goals)
            print(json.dumps({"errores": errores}, ensure_ascii=False, indent=2))
            return 1 if errores else 0
        tasks = {d["id"]: {"id": d["id"], **d["data"]} for d in store.list("tasks")}
        a = arbol_cls(goals, tasks, args.scope)
        if args.json:
            print(json.dumps(_json_arbol(a, args.todos), ensure_ascii=False, indent=2))
        else:
            print(a.texto(solo_vivos=not args.todos) or f"{args.scope} no tiene objetivos.")
        return 0
    try:
        automatica = cli_tablero._automatica(store)
        if automatica and args.by == objetivos_cambiar.PERSONA:
            raise objetivos_cambiar.NoPermitido(
                f"una tarea automática no escribe como {quien}: usa tu rol en --by"
            )
        creadas: list[tuple[str, set[str]] | None] = []

        def guardia(despues: dict[str, Any]) -> None:
            if proyectos:
                _comprobar_proyecto(store, args.id, despues, proyectos)
            if automatica:
                write = {"op": "set", "collection": "goals", "doc_id": args.id, "data": despues}
                creadas.append(cli_tablero._comprobar_manos(store, [write]))

        doc = objetivos_cambiar.cambiar(
            store,
            args.id,
            cli_tablero._datos(args.data),
            by=args.by,
            motivo=args.motivo,
            origen=args.origen,
            ahora=datetime.now(UTC),
            if_version=args.if_version,
            origenes=origenes,
            quien=quien,
            antes_de_escribir=guardia,
        )
    except VersionConflict as exc:
        print(f"error: {exc}", file=sys.stderr)
        return VERSION_CONFLICTO
    except objetivos_cambiar.NoPermitido as exc:
        print(f"no permitido: {exc}", file=sys.stderr)
        return NO_PERMITIDO
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if creadas:  # en su conversación: lo que ha propuesto lo puede rehacer
        cli_tablero._apuntar_creadas(store, creadas[0])
    print(json.dumps(doc, ensure_ascii=False, indent=2))
    return 0
