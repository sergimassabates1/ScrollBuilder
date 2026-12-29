"""Importar y volcar el store con el formato de `ArtifactData out_dir`.

Formato: `<dir>/<colección>/<id>.json`, un documento por fichero, solo con sus datos. Es lo que
que cualquier herramienta puede leer: sirve igual sobre el volcado del store.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from bandeja import fichas, i18n
from bandeja.store import Store

MARCA = ".bandeja-volcado"  # sin ella, volcar se niega a tocar la carpeta (podría ser un repo)
# También vale la marca de un volcado de una versión anterior: sin ella, el respaldo de una
# instalación antigua fallaría.
MARCAS = (MARCA, ".sb-volcado")
# Lo que no sale del PC: los pasos del chat (entradas y resultados de herramientas) pueden llevar
# secretos o datos personales, y el volcado se sube a GitHub. Viven solo en el SQLite local. Los
# nombres de los adjuntos y lo que enseña un turno en marcha, igual.
PRIVADO = {"runs": ("steps", "adjuntos", "ensenado")}
# Colecciones que no salen del store local ni enteras (datos personales de terceros): no entran
# en el volcado, su huella ni la copia a GitHub.
# Las de demos llevan comandos, el servidor del usuario y la salida de los fallos.
LOCAL = frozenset(
    {"personas", "personas_bloqueadas", "demos", "demos_config", "publicaciones", "publicar_fusion"}
)


def _publico(coll: str, data: dict[str, Any]) -> dict[str, Any]:
    campos = PRIVADO.get(coll)
    return {k: v for k, v in data.items() if k not in campos} if campos else data


def _ficheros(dump_dir: Path) -> list[tuple[str, str, Path]]:
    out = []
    for ruta in sorted(dump_dir.glob("*/*.json")):
        if ruta.parent.name in LOCAL:
            continue
        out.append((ruta.parent.name, ruta.stem, ruta))
    return out


def importar(store: Store, dump_dir: Path) -> dict[str, int]:
    """Crea cada documento del volcado (versión 1); falla si alguno ya existe en el store (salvo
    una ficha de proyecto puesta desde la config, que se sustituye)."""
    if not dump_dir.is_dir() or not _ficheros(dump_dir):
        raise ValueError(i18n.t("volcado vacío o inexistente: {0}").format(dump_dir))
    writes: list[Any] = []
    cuenta: dict[str, int] = {}
    intactas = fichas.intactas(store)
    for coll, doc_id, ruta in _ficheros(dump_dir):
        data = json.loads(ruta.read_text(encoding="utf-8"))
        version = intactas.get(doc_id) if coll == "scopes" else None
        writes.append(
            {"op": "set", "collection": coll, "doc_id": doc_id, "data": data, "if_version": version}
        )
        cuenta[coll] = cuenta.get(coll, 0) + 1
    store.batch(writes)
    return dict(sorted(cuenta.items()))


def volcar(store: Store, out_dir: Path) -> dict[str, int]:
    """Escribe todo el store en `out_dir` y borra los ficheros de documentos que ya no existen."""
    existente = next((m for m in MARCAS if (out_dir / m).is_file()), None)
    if out_dir.is_dir() and any(out_dir.iterdir()) and existente is None:
        raise ValueError(
            i18n.t("{0} no es una carpeta de volcado (falta {1}); no la toco").format(
                out_dir, MARCA
            )
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    if existente is None:  # si ya tiene una marca, se respeta: no se añade la otra
        (out_dir / MARCA).write_text(
            i18n.t("Volcado del store (bandeja tablero volcar). No editar a mano.\n")
        )
    cuenta: dict[str, int] = {}
    vivos: set[Path] = set()
    for coll in store.collections():
        if coll in LOCAL:
            continue
        carpeta = out_dir / coll
        carpeta.mkdir(parents=True, exist_ok=True)
        for doc in store.list(coll, sin=PRIVADO.get(coll, ())):
            ruta = carpeta / f"{doc['id']}.json"
            datos = _publico(coll, doc["data"])
            texto = json.dumps(datos, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            if not ruta.is_file() or ruta.read_text(encoding="utf-8") != texto:
                ruta.write_text(texto, encoding="utf-8")
            vivos.add(ruta)
            cuenta[coll] = cuenta.get(coll, 0) + 1
    if out_dir.is_dir():
        for ruta in sorted(out_dir.glob("*/*.json")):  # también lo local que hubiera de antes
            if ruta not in vivos:
                ruta.unlink()
    return dict(sorted(cuenta.items()))


def _canon(docs: list[tuple[str, str, Any]]) -> str:
    h = hashlib.sha256()
    for coll, doc_id, data in sorted(docs, key=lambda d: (d[0], d[1])):
        h.update(f"{coll}/{doc_id}\n".encode())
        h.update(json.dumps(data, ensure_ascii=False, sort_keys=True).encode())
        h.update(b"\n")
    return h.hexdigest()


def huella(origen: Path | Store) -> str:
    """sha256 del contenido canónico (sin versiones) de un volcado o de un store."""
    if isinstance(origen, Store):
        docs = [
            (c, d["id"], _publico(c, d["data"]))
            for c in origen.collections()
            if c not in LOCAL
            for d in origen.list(c, sin=PRIVADO.get(c, ()))
        ]
    else:
        docs = [(c, i, json.loads(r.read_text(encoding="utf-8"))) for c, i, r in _ficheros(origen)]
    return _canon(docs)
