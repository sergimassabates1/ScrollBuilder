"""Store SQLite de documentos versionados con la semántica de ArtifactData.

Cada documento vive en (colección, id) con un `version` que sube en cada escritura. Una
escritura sobre un documento que ya existe exige `if_version` igual a la versión actual; si no,
`VersionConflict` y no se escribe nada. Es la fuente de verdad de las tareas.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from bandeja import i18n

DELETE = "__delete__"
# Mismo alfabeto que ArtifactData; sin "." ni "..": un id nunca sale de su carpeta al volcar.
_SEGMENTO = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_\-.~:@+]{0,199}$")  # nunca empieza por "."


class Doc(TypedDict):
    id: str
    version: int
    data: dict[str, Any]


class Write(TypedDict):
    op: str  # set | update | delete
    collection: str
    doc_id: str
    data: NotRequired[dict[str, Any]]
    if_version: NotRequired[int | None]


_List = list


class VersionConflict(Exception):
    def __init__(self, coll: str, doc_id: str, current: int | None) -> None:
        super().__init__(i18n.t("{0}/{1}: versión actual {2}").format(coll, doc_id, current))
        self.coll = coll
        self.doc_id = doc_id
        self.current = current


_ESQUEMA = """
CREATE TABLE IF NOT EXISTS docs (
    coll TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL, data TEXT NOT NULL,
    updated_at TEXT NOT NULL, PRIMARY KEY (coll, id)
);
CREATE TABLE IF NOT EXISTS changes (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, coll TEXT NOT NULL, id TEXT NOT NULL, at TEXT NOT NULL
);
-- Los filtros `==` e `in` de texto sobre `status` y `session` van por índice, sin
-- recorrer ni decodificar la colección (los runs pesan 118 MB). La expresión de la consulta
-- (`_expr`) tiene que ser idéntica a la del índice para que SQLite lo use.
CREATE INDEX IF NOT EXISTS docs_coll_status ON docs (coll, json_extract(data, '$.status'));
CREATE INDEX IF NOT EXISTS docs_coll_session ON docs (coll, json_extract(data, '$.session'));
-- El `cid` con el que la web reenvía un mensaje sin duplicarlo se busca en cada envío.
CREATE INDEX IF NOT EXISTS docs_coll_cid ON docs (coll, json_extract(data, '$.cid'));
-- La respuesta que ya se dio a una acción de la web con `X-Cid` (el reintento de la cola del móvil
-- la recibe tal cual en vez de repetir la acción). No es un documento: no sale en /api/cambios.
CREATE TABLE IF NOT EXISTS acciones (
    cid TEXT PRIMARY KEY, clave TEXT NOT NULL, status INTEGER NOT NULL,
    cuerpo TEXT NOT NULL, at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS acciones_at ON acciones (at);
"""

ACCION_VIDA_S = (
    3 * 86400
)  # una acción reenviada llega en segundos o minutos; con días de margen sobra

_LOTE = 500  # variables por consulta, por debajo del límite de SQLite


def _ahora() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mezclar(base: dict[str, Any], cambios: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for clave, valor in cambios.items():
        if isinstance(valor, dict) and valor.get(DELETE) is True:
            out.pop(clave, None)
        else:
            out[clave] = valor
    return out


def _validar(coll: str, doc_id: str, if_version: Any) -> None:
    for nombre, valor in (("colección", coll), ("id", doc_id)):
        if not isinstance(valor, str) or not _SEGMENTO.match(valor):
            raise ValueError(i18n.t("{0} inválido: {1}").format(i18n.t(nombre), repr(valor)))
    if if_version is not None and (isinstance(if_version, bool) or not isinstance(if_version, int)):
        raise ValueError(i18n.t("if_version inválido: {0}").format(repr(if_version)))


def _cumple(data: dict[str, Any], campo: str, op: str, valor: Any) -> bool:
    actual = data.get(campo)
    if op in ("==", "eq"):
        return bool(actual == valor)
    if op in ("!=", "ne"):
        return bool(actual != valor)
    if op in ("in", "not-in"):
        if not isinstance(valor, (list, tuple)):
            raise ValueError(i18n.t("{0} necesita una lista, no {1}").format(op, repr(valor)))
        return (actual in valor) == (op == "in")
    raise ValueError(i18n.t("operador no soportado: {0}").format(op))


def _campo(campo: str) -> str:
    """Nombre de un campo de primer nivel apto para ir dentro de una sentencia: siempre un nombre
    fijo del código, nunca un dato de fuera."""
    if not isinstance(campo, str) or not campo.isidentifier():
        raise ValueError(i18n.t("campo no válido: {0}").format(repr(campo)))
    return campo


def _expr(campo: str) -> str:
    return f"json_extract(data, '$.{_campo(campo)}')"


def _proyeccion(sin: tuple[str, ...]) -> str:
    """Columna `data` sin los campos pesados que el lector no necesita: la quita SQLite y Python
    nunca llega a crear sus objetos."""
    if not sin:
        return "data"
    rutas = ", ".join(f"'$.{_campo(c)}'" for c in sin)
    return f"json_remove(data, {rutas})"


def _a_sql(campo: str, op: str, valor: Any) -> tuple[str, list[str]] | None:
    """El filtro empujado a SQL, o None si hay que hacerlo en Python. Solo `==` e `in` con
    valores de texto: coinciden con la comparación de Python (un campo que no sea texto, o que
    falte, no coincide con un texto)."""
    if not isinstance(campo, str) or not campo.isidentifier():
        return None
    tipo = f"json_type(data, '$.{campo}') = 'text'"
    if op in ("==", "eq") and isinstance(valor, str):
        return f"({_expr(campo)} = ? AND {tipo})", [valor]
    if (
        op == "in"
        and isinstance(valor, (list, tuple))
        and 0 < len(valor) <= _LOTE
        and all(isinstance(v, str) for v in valor)
    ):
        return f"({_expr(campo)} IN ({','.join('?' * len(valor))}) AND {tipo})", list(valor)
    return None


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.seq: int | None = None  # solo en una `Foto`: hasta qué cambio ve
        self._cache = _Cache()
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(_ESQUEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            yield con
        finally:
            con.close()

    @contextmanager
    def seguidas(self) -> Iterator[None]:
        """Para varias escrituras seguidas que alguien espera. Cada una abre y cierra su conexión, y
        cerrar la última vuelca el WAL al fichero (varios fsync por escritura, caros con el disco
        ocupado). Con esta abierta se vuelca una sola vez, al salir."""
        with self._conn() as con:
            con.execute("SELECT 1 FROM docs LIMIT 1").fetchall()  # sin leer, no cuenta como abierta
            yield

    # --- lectura ---------------------------------------------------------------

    def foto(self) -> Foto:
        """Este mismo store para una lectura larga (`/api/bandeja` lee las tareas cinco veces): lo
        ya leído no se vuelve a decodificar si no ha cambiado. Sus docs se comparten entre
        lecturas: son de solo lectura (quien quiera cambiar algo anidado, lo copia antes)."""
        return Foto(self)

    def origen(self) -> Store:
        """El store del que sale una `foto()`; uno que no lo es, él mismo."""
        return self

    def derivado(
        self, coll: str, doc_id: str, nombre: str, fn: Callable[[dict[str, Any]], Any]
    ) -> Any:
        """`fn(data)` del doc, o None si no existe. En una `foto()` se guarda (con la clave
        `nombre`) hasta que el doc cambia: para sacar poco de un doc que pesa mucho."""
        doc = self.get(coll, doc_id)
        return None if doc is None else fn(doc["data"])

    def get(self, coll: str, doc_id: str) -> Doc | None:
        with self._conn() as con:
            return self._get(con, coll, doc_id)

    def accion_hecha(self, cid: str) -> tuple[str, int, str] | None:
        """(clave, status, cuerpo) de la respuesta ya dada a la acción `cid`, o None."""
        with self._conn() as con:
            fila = con.execute(
                "SELECT clave, status, cuerpo FROM acciones WHERE cid = ?", (cid,)
            ).fetchone()
        return (str(fila[0]), int(fila[1]), str(fila[2])) if fila else None

    def accion_guardar(self, cid: str, clave: str, status: int, cuerpo: str) -> None:
        """Apunta la respuesta a la acción `cid` (la primera gana) y olvida las de hace días."""
        ahora = time.time()
        with self._conn() as con:
            con.execute("DELETE FROM acciones WHERE at < ?", (ahora - ACCION_VIDA_S,))
            con.execute(
                "INSERT OR IGNORE INTO acciones (cid, clave, status, cuerpo, at)"
                " VALUES (?, ?, ?, ?, ?)",
                (cid, clave, status, cuerpo, ahora),
            )

    @staticmethod
    def _get(con: sqlite3.Connection, coll: str, doc_id: str) -> Doc | None:
        fila = con.execute(
            "SELECT version, data FROM docs WHERE coll = ? AND id = ?", (coll, doc_id)
        ).fetchone()
        if fila is None:
            return None
        return {"id": doc_id, "version": int(fila[0]), "data": json.loads(fila[1])}

    def list(self, coll: str, sin: tuple[str, ...] = ()) -> _List[Doc]:
        """Todos los docs de la colección. `sin` quita campos de primer nivel de `data` en SQLite
        (por ejemplo `("steps",)` en los runs): para quien solo necesita las cabeceras."""
        return self._leer(coll, [], [], sin)

    def recorrer(self, coll: str) -> Iterator[Doc]:
        """Como `list`, pero de uno en uno y sin orden: en Python solo hay un doc a la vez. Es una
        sola lectura (una foto de la colección) que sigue abierta mientras se recorre."""
        with self._conn() as con:
            filas = con.execute("SELECT id, version, data FROM docs WHERE coll = ?", (coll,))
            for i, v, d in filas:
                yield {"id": i, "version": int(v), "data": json.loads(d)}

    def _leer(
        self, coll: str, filtros: _List[str], params: _List[Any], sin: tuple[str, ...]
    ) -> _List[Doc]:
        donde = "".join(f" AND {f}" for f in filtros)
        with self._conn() as con:
            # Sin ORDER BY en SQL: con él SQLite prefiere recorrer la colección entera por su clave
            # (que ya sale ordenada) y se salta los índices de `status` y `session`, leyendo y
            # decodificando todos los runs para sacar uno. Se ordena aquí, sobre lo que queda.
            filas = con.execute(
                f"SELECT id, version, {_proyeccion(sin)} FROM docs WHERE coll = ?{donde}",
                (coll, *params),
            ).fetchall()
        filas.sort(key=lambda f: f[0])
        return [{"id": i, "version": int(v), "data": json.loads(d)} for i, v, d in filas]

    def list_in(
        self, coll: str, campo: str, valores: _List[str], sin: tuple[str, ...] = ()
    ) -> _List[Doc]:
        """Los docs cuyo campo de primer nivel `campo` (texto) vale uno de `valores`, filtrados en
        SQLite: no lee ni decodifica el resto (los runs llevan `steps` enormes). `campo` es un
        nombre fijo del código, nunca un dato de fuera."""
        _campo(campo)
        out: _List[Doc] = []
        for i in range(0, len(valores), _LOTE):
            lote = valores[i : i + _LOTE]
            filtro = _a_sql(campo, "in", lote)
            assert filtro is not None  # `lote` no está vacío y son textos
            out += self._leer(coll, [filtro[0]], filtro[1], sin)
        return out

    def get_many(self, coll: str, ids: _List[str]) -> _List[Doc]:
        """Los docs con esos ids (los que existan), por id, leyendo solo esos."""
        out: _List[Doc] = []
        with self._conn() as con:
            for i in range(0, len(ids), _LOTE):
                lote = ids[i : i + _LOTE]
                marcas = ",".join("?" * len(lote))
                filas = con.execute(
                    f"SELECT id, version, data FROM docs WHERE coll = ? AND id IN ({marcas})",
                    (coll, *lote),
                ).fetchall()
                out += [{"id": f[0], "version": int(f[1]), "data": json.loads(f[2])} for f in filas]
        return sorted(out, key=lambda d: d["id"])

    def versiones(self, coll: str) -> dict[str, int]:
        """id → versión, sin leer los datos: para cachés que solo releen lo que cambió."""
        with self._conn() as con:
            filas = con.execute("SELECT id, version FROM docs WHERE coll = ?", (coll,)).fetchall()
        return {i: int(v) for i, v in filas}

    def query(
        self, coll: str, where: _List[tuple[str, str, Any]], sin: tuple[str, ...] = ()
    ) -> _List[Doc]:
        """Los docs que cumplen todos los filtros. `==` e `in` con texto se resuelven en SQLite
        (con índice en `status` y `session`); el resto, en Python sobre lo que queda. `sin`
        quita campos pesados (ver `list`): no se puede filtrar por un campo quitado."""
        filtros: _List[str] = []
        params: _List[Any] = []
        resto: _List[tuple[str, str, Any]] = []
        for w in where:
            sql = _a_sql(*w)
            if sql is None:
                if w[0] in sin:
                    raise ValueError(
                        i18n.t("no se puede filtrar por {0}: está en `sin`").format(repr(w[0]))
                    )
                resto.append(w)
            else:
                filtros.append(sql[0])
                params += sql[1]
        docs = self._leer(coll, filtros, params, sin)
        return [d for d in docs if all(_cumple(d["data"], *w) for w in resto)]

    def contar_pasos(self, coll: str, tipo: str, nombres: _List[str]) -> dict[str, int]:
        """id → cuántos elementos de `steps` son de ese `type` y de uno de esos `name` (solo los
        docs con al menos uno). Lo cuenta SQLite sin que Python cree los pasos."""
        marcas = ",".join("?" * len(nombres))
        with self._conn() as con:
            filas = con.execute(
                "SELECT id, (SELECT COUNT(*) FROM json_each(docs.data, '$.steps') AS p "
                "WHERE json_extract(docs.data, p.fullkey || '.type') = ? "
                f"AND json_extract(docs.data, p.fullkey || '.name') IN ({marcas})) AS n FROM docs "
                "WHERE coll = ? AND json_type(data, '$.steps') = 'array' AND n > 0",
                (tipo, *nombres, coll),
            ).fetchall()
        return {i: int(n) for i, n in filas}

    def collections(self) -> _List[str]:
        with self._conn() as con:
            return [c for (c,) in con.execute("SELECT DISTINCT coll FROM docs ORDER BY coll")]

    def alta_de(self, coll: str, doc_id: str) -> str:
        """Cuándo se escribió por primera vez (vacío si nunca)."""
        with self._conn() as con:
            fila = con.execute(
                "SELECT at FROM changes WHERE coll = ? AND id = ? ORDER BY seq LIMIT 1",
                (coll, doc_id),
            ).fetchone()
        return str(fila[0]) if fila else ""

    def avisar(self, coll: str, doc_id: str) -> None:
        """Un cambio que no está en el store (p. ej. en la config), para quien sondea
        `changes_since`."""
        with self._conn() as con:
            con.execute(
                "INSERT INTO changes (coll, id, at) VALUES (?, ?, ?)", (coll, doc_id, _ahora())
            )

    def changes_since(self, seq: int) -> tuple[int, _List[tuple[str, str]]]:
        """Cambios con seq > `seq` y el último seq, leídos en una sola sentencia (una foto)."""
        with self._conn() as con:
            filas = con.execute(
                "SELECT seq, coll, id FROM changes WHERE seq > ? "
                "UNION ALL SELECT COALESCE(MAX(seq), 0), NULL, NULL FROM changes",
                (seq,),
            ).fetchall()
        # La fila del máximo es la única con coll NULL; no se asume su posición.
        ultimo = next(int(f[0]) for f in filas if f[1] is None)
        cambios = sorted((f for f in filas if f[1] is not None), key=lambda f: int(f[0]))
        return int(ultimo), [(c, i) for _, c, i in cambios]

    # --- escritura -------------------------------------------------------------

    def set(self, coll: str, doc_id: str, data: dict[str, Any], if_version: int | None) -> Doc:
        return self.batch(
            [
                {
                    "op": "set",
                    "collection": coll,
                    "doc_id": doc_id,
                    "data": data,
                    "if_version": if_version,
                }
            ]
        )[0]

    def update(self, coll: str, doc_id: str, data: dict[str, Any], if_version: int | None) -> Doc:
        return self.batch(
            [
                {
                    "op": "update",
                    "collection": coll,
                    "doc_id": doc_id,
                    "data": data,
                    "if_version": if_version,
                }
            ]
        )[0]

    def delete(self, coll: str, doc_id: str, if_version: int) -> None:
        self.batch(
            [{"op": "delete", "collection": coll, "doc_id": doc_id, "if_version": if_version}]
        )

    def batch(self, writes: _List[Write]) -> _List[Doc]:
        """Aplica todas las escrituras o ninguna."""
        out: _List[Doc] = []
        with self._conn() as con:
            con.execute("BEGIN IMMEDIATE")
            try:
                for w in writes:
                    doc = self._aplicar(con, w)
                    if doc is not None:
                        out.append(doc)
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
        return out

    def _aplicar(self, con: sqlite3.Connection, w: Write) -> Doc | None:
        coll, doc_id, op = w["collection"], w["doc_id"], w["op"]
        if_version = w.get("if_version")
        _validar(coll, doc_id, if_version)
        actual = self._get(con, coll, doc_id)
        version_actual = actual["version"] if actual else None
        if op == "set":
            if actual is not None and if_version != version_actual:
                raise VersionConflict(coll, doc_id, version_actual)
            if actual is None and if_version is not None:
                raise VersionConflict(coll, doc_id, None)
            data = {k: v for k, v in w.get("data", {}).items()}
        elif op == "update":
            if actual is None or if_version != version_actual:
                raise VersionConflict(coll, doc_id, version_actual)
            data = _mezclar(actual["data"], w.get("data", {}))
        elif op == "delete":
            if actual is None or if_version != version_actual:
                raise VersionConflict(coll, doc_id, version_actual)
            con.execute("DELETE FROM docs WHERE coll = ? AND id = ?", (coll, doc_id))
            con.execute(
                "INSERT INTO changes (coll, id, at) VALUES (?, ?, ?)", (coll, doc_id, _ahora())
            )
            return None
        else:
            raise ValueError(i18n.t("operación desconocida: {0}").format(op))
        nueva = (version_actual or 0) + 1
        ahora = _ahora()
        con.execute(
            "INSERT INTO docs (coll, id, version, data, updated_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (coll, id) DO UPDATE SET version = excluded.version, "
            "data = excluded.data, updated_at = excluded.updated_at",
            (coll, doc_id, nueva, json.dumps(data, ensure_ascii=False), ahora),
        )
        con.execute("INSERT INTO changes (coll, id, at) VALUES (?, ?, ?)", (coll, doc_id, ahora))
        return {"id": doc_id, "version": nueva, "data": data}


class _Cache:
    """Lo decodificado de un store, compartido por todas sus fotos. La tabla `changes` dice qué docs
    cambiaron (los de otro proceso también): solo se releen esos."""

    def __init__(self) -> None:
        self.candado = threading.RLock()
        self.seq: int | None = None
        self.docs: dict[str, dict[str, Doc]] = {}
        self.sucios: dict[str, set[str]] = {}
        self.derivados: dict[tuple[str, str], dict[str, Any]] = {}

    def al_dia(self, store: Store) -> None:
        """Con el candado puesto. Marca como sucio lo que cambió desde la última vez."""
        if self.seq is None:
            self.seq = store.changes_since(1 << 62)[0]
            return
        seq, cambios = store.changes_since(self.seq)
        if seq < self.seq:  # otra base de datos en el mismo sitio (un respaldo restaurado)
            self.docs.clear()
            self.sucios.clear()
            self.derivados.clear()
        for coll, doc_id in cambios:
            self.derivados.pop((coll, doc_id), None)
            if coll in self.docs:
                self.sucios.setdefault(coll, set()).add(doc_id)
        self.seq = seq

    def coleccion(self, store: Store, coll: str) -> dict[str, Doc]:
        """Con el candado puesto y `al_dia` hecho."""
        docs = self.docs.get(coll)
        if docs is None:
            docs = {d["id"]: d for d in Store.list(store, coll)}
        elif self.sucios.get(coll):
            ids = self.sucios[coll]
            nuevos = {d["id"]: d for d in Store.get_many(store, coll, sorted(ids))}
            # Un dict nuevo: otra foto puede estar recorriendo el de antes.
            docs = {i: d for i, d in docs.items() if i not in ids} | nuevos
            docs = dict(sorted(docs.items()))
        self.docs[coll] = docs
        self.sucios.pop(coll, None)
        return docs


# Las que se leen enteras en cada carga de la web y pesan: se quedan decodificadas en memoria.
CACHEADAS = frozenset({"tasks", "sessions"})
_DERIVADOS_MAX = 5000


class Foto(Store):
    """Ver `Store.foto`. Vale para una lectura: cada petición pide la suya."""

    def __init__(self, store: Store) -> None:
        self.path = store.path
        self._origen = store
        self._cache = store._cache
        self._listas: dict[tuple[str, tuple[str, ...]], _List[Doc]] = {}
        self._colecciones: dict[str, dict[str, Doc]] = {}
        with self._cache.candado:
            self._cache.al_dia(self)
            # El último cambio que se vio al hacer la foto: lo posterior puede no estar en ella
            self.seq = self._cache.seq

    def foto(self) -> Foto:
        return self

    def origen(self) -> Store:
        return self._origen

    def _coleccion(self, coll: str) -> dict[str, Doc]:
        if coll not in self._colecciones:
            with self._cache.candado:
                self._colecciones[coll] = self._cache.coleccion(self, coll)
        return self._colecciones[coll]

    @staticmethod
    def _copia(d: Doc) -> Doc:
        return {"id": d["id"], "version": d["version"], "data": dict(d["data"])}

    def get(self, coll: str, doc_id: str) -> Doc | None:
        if coll not in CACHEADAS:
            return super().get(coll, doc_id)
        doc = self._coleccion(coll).get(doc_id)
        return self._copia(doc) if doc else None

    def list(self, coll: str, sin: tuple[str, ...] = ()) -> _List[Doc]:
        if coll in CACHEADAS and not sin:
            return [self._copia(d) for d in self._coleccion(coll).values()]
        if (coll, sin) not in self._listas:
            self._listas[coll, sin] = super().list(coll, sin)
        return [self._copia(d) for d in self._listas[coll, sin]]

    def derivado(
        self, coll: str, doc_id: str, nombre: str, fn: Callable[[dict[str, Any]], Any]
    ) -> Any:
        cache = self._cache
        with cache.candado:
            previo = cache.derivados.get((coll, doc_id), {})
            if nombre in previo:
                return previo[nombre]
            seq = cache.seq
        valor = super().derivado(coll, doc_id, nombre, fn)
        with cache.candado:
            # Si algo cambió mientras se leía, no se guarda: podría ser ya viejo.
            if valor is not None and cache.seq == seq:
                while len(cache.derivados) >= _DERIVADOS_MAX:
                    del cache.derivados[next(iter(cache.derivados))]
                cache.derivados.setdefault((coll, doc_id), {})[nombre] = valor
        return valor
