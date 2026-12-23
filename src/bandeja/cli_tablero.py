"""`bandeja tablero`: la puerta de lectura y escritura del store desde la terminal y las sesiones.

Imita a ArtifactData: cada escritura sobre un documento existente lleva `--if-version`; si la
versión no cuadra, sale con código 3 y `{"error": "version", "current": N}` por stderr.

Las extensiones pueden cerrar colecciones (`Extension.privadas`: datos que solo lee la web) y
documentos (`Extension.protegidos`: los que solo se escriben por su ruta de la API).

El núcleo cierra además a la escritura, siempre, lo que sostiene sus propios frenos: las
conversaciones y su gasto (`runs`, `sessions`: de ahí salen el límite por proyecto y las reglas
concedidas a una conversación) y `config/permisos` y `config/git`. Se leen como antes; los escribe
el servidor. No es un aislamiento: quien ejecuta código en el equipo puede abrir el store.
"""

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any

from bandeja.store import Store, VersionConflict
from bandeja.volcado import huella, importar, volcar

CONFLICTO = 3
INVALIDO = 2

SOLO_LECTURA = frozenset({"runs", "sessions"})
DOCS_DEL_NUCLEO = frozenset({("config", "permisos"), ("config", "git")})


def db_path() -> Path:
    """`BANDEJA_DB` (la ponen los runs) o el de la config. Nunca depende de la carpeta actual: un
    store por carpeta serían varias fuentes de verdad."""
    env = os.environ.get("BANDEJA_DB")
    if env:
        return Path(env)
    from bandeja.config import cargar_config

    return cargar_config().store_path


def _ruta_cerradas() -> Path:
    return db_path().with_name(db_path().name + ".cerradas.json")


def _cerradas() -> tuple[set[str], set[tuple[str, str]]]:
    """Colecciones privadas y documentos protegidos que declaran las extensiones de la config.

    Una extensión que no carga no tumba la herramienta (si la carpeta del paquete cambia
    de rama, todo `bandeja tablero` fallaba): se avisa por stderr y se siguen cerrando las
    colecciones que esa extensión cerró la última vez que cargó (guardadas junto al store). Falla
    cerrado, no abierto."""
    from bandeja.config import cargar_config
    from bandeja.extensiones import registro_de

    try:
        registro = registro_de(cargar_config(), tolerante=True)
    except FileNotFoundError as exc:
        # `BANDEJA_CONFIG` señala un fichero que no está: sin saber qué cierran las extensiones no
        # se toca nada (falla cerrado). Sin la variable, la config de serie no tiene extensiones.
        raise ValueError(f"no se puede comprobar qué está cerrado: {exc}") from exc
    privadas, protegidos = registro.privadas(), registro.protegidos()
    cache = _ruta_cerradas()
    if not registro.omitidas:
        # la caché es un respaldo: sin ella, solo se pierde ese respaldo
        with contextlib.suppress(OSError):
            cache.write_text(
                json.dumps({"privadas": sorted(privadas), "protegidos": sorted(protegidos)}),
                encoding="utf-8",
            )
        return privadas, protegidos
    for ref, motivo in registro.omitidas:
        print(f"aviso: la extensión {ref} no carga y se salta ({motivo})", file=sys.stderr)
    try:
        previo = json.loads(cache.read_text(encoding="utf-8"))
        privadas |= {str(c) for c in previo.get("privadas", [])}
        protegidos |= {(str(c), str(d)) for c, d in previo.get("protegidos", [])}
    except (OSError, ValueError, TypeError):
        print(
            "aviso: sin lista guardada de lo que cerraban; solo vale lo de las que cargan",
            file=sys.stderr,
        )
    return privadas, protegidos


def _valor(texto: str) -> Any:
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        return texto


def _datos(arg: str) -> Any:
    if arg == "-":
        return json.loads(sys.stdin.read())
    if arg.startswith("@"):
        return json.loads(Path(arg[1:]).read_text(encoding="utf-8"))
    return json.loads(arg)


def _comprobar(destinos: list[tuple[Any, Any]], escribe: bool) -> None:
    privadas, protegidos = _cerradas()
    for coll, doc_id in destinos:
        if coll in privadas:
            raise ValueError(f"la colección {coll} no se toca con bandeja tablero: solo la web")
        if escribe and coll in SOLO_LECTURA:
            raise ValueError(
                f"la colección {coll} es de solo lectura en bandeja tablero: guarda las "
                "conversaciones y su gasto, y la escribe el servidor"
            )
        if escribe and (coll, doc_id) in protegidos | DOCS_DEL_NUCLEO:
            raise ValueError(f"{coll}/{doc_id} no se escribe con bandeja tablero: va por su ruta")


def _comprobar_importar(store: Store, dump_dir: Path) -> None:
    """`importar` solo crea, pero crear también cambia un freno (un run con tokens negativos, un
    permiso «siempre»): lo cerrado se restaura solo en un store sin conversaciones."""
    if not any(store.versiones(c) for c in SOLO_LECTURA):
        return
    cerrados = DOCS_DEL_NUCLEO | _cerradas()[1]
    for ruta in dump_dir.glob("*/*.json"):
        coll, doc_id = ruta.parent.name, ruta.stem
        if coll in SOLO_LECTURA or (coll, doc_id) in cerrados:
            raise ValueError(
                f"{coll}/{doc_id} solo se importa en un store sin conversaciones (restaurar un "
                "respaldo en una instalación nueva)"
            )


def _comprobar_timeline(coll: Any, data: Any) -> None:
    """`timeline` de una tarea es una lista de dicts.

    Pegar un `{"timeline": [...]}` sin desenvolver rompe lo que lee el historial.
    `{"__delete__": true}` (borrar el campo con `update`) sí se admite.
    """
    if coll != "tasks" or not isinstance(data, dict) or "timeline" not in data:
        return
    tl = data["timeline"]
    if tl == {"__delete__": True}:
        return
    if not isinstance(tl, list) or not all(isinstance(e, dict) for e in tl):
        raise ValueError(
            'timeline debe ser una lista de objetos; si pegaste un objeto con la clave "timeline", '
            'desenvuélvela: usa el valor de la clave "timeline", no el objeto entero'
        )


def registrar(sub: Any) -> None:
    tb = sub.add_parser("tablero", help="Tareas del store local (lee y escribe como ArtifactData)")
    acc = tb.add_subparsers(dest="action", required=True)
    for nombre in ("get", "list", "query", "set", "update", "delete"):
        p = acc.add_parser(nombre)
        p.add_argument("--coll", required=True)
        if nombre not in ("list", "query"):
            p.add_argument("--id", required=True)
        if nombre in ("set", "update"):
            p.add_argument("--data", required=True, help="JSON, @fichero o - (stdin)")
        if nombre in ("set", "update", "delete"):
            p.add_argument("--if-version", type=int)
        if nombre == "query":
            p.add_argument(
                "--where", nargs=3, action="append", default=[], metavar=("CAMPO", "OP", "VALOR")
            )
        if nombre in ("list", "query"):
            p.add_argument("--out-dir", type=Path)
    b = acc.add_parser("batch")
    b.add_argument("--data", required=True, help="Lista de writes: JSON, @fichero o -")
    imp = acc.add_parser("importar", help="Importa un volcado de ArtifactData (out_dir)")
    imp.add_argument("dir", type=Path)
    vol = acc.add_parser("volcar", help="Vuelca todo el store con el formato de out_dir")
    vol.add_argument("--out-dir", type=Path, required=True)
    acc.add_parser("huella", help="sha256 del contenido del store")


def _imprimir(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def main(args: argparse.Namespace) -> int:
    a = args.action
    try:
        store = Store(db_path())
        if a in ("get", "list", "query"):
            _comprobar([(args.coll, None)], escribe=False)
        if a in ("set", "update", "delete"):
            _comprobar([(args.coll, args.id)], escribe=True)
        if a == "get":
            _imprimir(store.get(args.coll, args.id))
        elif a in ("list", "query"):
            where = [(c, op, _valor(v)) for c, op, v in getattr(args, "where", [])]
            docs = store.query(args.coll, where) if where else store.list(args.coll)
            if args.out_dir:
                carpeta = args.out_dir / args.coll
                carpeta.mkdir(parents=True, exist_ok=True)
                for d in docs:
                    (carpeta / f"{d['id']}.json").write_text(
                        json.dumps(d["data"], ensure_ascii=False, indent=2), encoding="utf-8"
                    )
                _imprimir([{"id": d["id"], "version": d["version"]} for d in docs])
            else:
                _imprimir(docs)
        elif a in ("set", "update"):
            datos = _datos(args.data)
            _comprobar_timeline(args.coll, datos)
            escribir = store.set if a == "set" else store.update
            _imprimir(escribir(args.coll, args.id, datos, args.if_version))
        elif a == "delete":
            store.delete(args.coll, args.id, args.if_version)
            _imprimir({"deleted": args.id})
        elif a == "batch":
            writes = _datos(args.data)
            if isinstance(writes, list):
                _comprobar(
                    [(w.get("collection"), w.get("doc_id")) for w in writes if isinstance(w, dict)],
                    escribe=True,
                )
                for w in writes:
                    if isinstance(w, dict):
                        _comprobar_timeline(w.get("collection"), w.get("data"))
            _imprimir(store.batch(writes))
        elif a == "importar":
            _comprobar_importar(store, args.dir)
            _imprimir({"importados": importar(store, args.dir), "huella": huella(store)})
        elif a == "volcar":
            _imprimir({"volcados": volcar(store, args.out_dir), "huella": huella(store)})
        elif a == "huella":
            _imprimir({"huella": huella(store)})
    except VersionConflict as exc:
        print(json.dumps({"error": "version", "current": exc.current}), file=sys.stderr)
        return CONFLICTO
    except (ValueError, KeyError, OSError) as exc:  # JSONDecodeError es ValueError
        print(
            json.dumps({"error": "invalido", "detalle": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return INVALIDO
    return 0
