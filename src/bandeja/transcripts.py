"""Los tokens de cada mensaje de los transcripts de Claude Code, con un índice incremental.

La misma lectura que `bandeja.coste` (el `usage` del asistente, el último de cada id de mensaje),
pero de todas las sesiones a la vez: es lo que usa quien mide una semana entera
(`bandeja.consumo`). Se leen `<proyectos>/<carpeta>/<sesión>.jsonl` y los de sus subagentes.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja.coste import FIELDS, PROYECTOS_CLAUDE

SEMANAS = 4  # las que se pueden mirar atrás (la actual y tres): los transcripts duran ~30 días
SEMANA_S = 7 * 86400


# --- lectura de transcripts, con caché por fichero --------------------------------------------


@dataclass(frozen=True)
class Msg:
    ts: float  # epoch s
    modelo: str
    tokens: tuple[int, int, int, int]  # input, output, cacheRead, cacheWrite
    sub: bool  # sale del transcript de un subagente


@dataclass
class _Fichero:
    sid: str
    sub: bool
    proyecto: str
    tamano: int = 0
    offset: int = 0
    entrypoint: str | None = None
    msgs: dict[str, Msg] = field(default_factory=dict)


def epoch(valor: Any) -> float | None:
    if not isinstance(valor, str):
        return None
    try:
        dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).timestamp()


def _n(valor: Any) -> int:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0


class Indice:
    """Los mensajes con `usage` de los transcripts, leídos una sola vez: un fichero que crece se
    sigue desde donde se quedó. Un fichero sin tocar desde antes de `desde` no se abre."""

    def __init__(self, raiz: Path = PROYECTOS_CLAUDE) -> None:
        self.raiz = raiz
        self._f: dict[Path, _Fichero] = {}
        self._por_sid: dict[str, list[_Fichero]] = {}
        self._lock = threading.Lock()
        self.hechos = 0
        self.total = 0

    def _rutas(self, desde: float) -> list[tuple[Path, str, bool, str]]:
        out: list[tuple[Path, str, bool, str]] = []
        if not self.raiz.is_dir():
            return out
        for carpeta in sorted(d for d in self.raiz.iterdir() if d.is_dir()):
            for p in carpeta.glob("*.jsonl"):
                out.append((p, p.stem, False, carpeta.name))
            for p in carpeta.glob("*/subagents/*.jsonl"):
                out.append((p, p.parent.parent.name, True, carpeta.name))
        vivas = []
        for p, sid, sub, proj in out:
            try:
                if p.stat().st_mtime >= desde:
                    vivas.append((p, sid, sub, proj))
            except OSError:
                continue
        return vivas

    def refrescar(self, desde: datetime) -> None:
        """Lee lo nuevo de los transcripts tocados desde `desde`. Un hilo a la vez."""
        with self._lock:
            rutas = self._rutas(desde.timestamp())
            self.total = len(rutas)
            self.hechos = 0
            for p, sid, sub, proj in rutas:
                self._leer(p, _Fichero(sid, sub, proj))
                self.hechos += 1
            self._podar()

    def _podar(self) -> None:
        """Olvida los transcripts borrados o más viejos que las semanas del selector (más una de
        tendencia): sin esto el índice solo crecería mientras el núcleo esté en marcha."""
        limite = time.time() - (SEMANAS + 2) * SEMANA_S
        for p in list(self._f):
            try:
                viejo = p.stat().st_mtime < limite
            except OSError:
                viejo = True
            if viejo:
                f = self._f.pop(p)
                lista = self._por_sid.get(f.sid, [])
                if f in lista:
                    lista.remove(f)
                if not lista:
                    self._por_sid.pop(f.sid, None)

    def _leer(self, path: Path, nuevo: _Fichero) -> None:
        f = self._f.get(path)
        if f is None:
            f = self._f[path] = nuevo
            self._por_sid.setdefault(nuevo.sid, []).append(nuevo)
        try:
            tamano = path.stat().st_size
        except OSError:
            return
        if tamano < f.offset:  # el fichero se reescribió: se vuelve a leer entero
            f.offset, f.msgs, f.entrypoint = 0, {}, None
        if tamano == f.offset:
            return
        try:
            with path.open("rb") as fh:
                fh.seek(f.offset)
                for linea in fh:
                    if not linea.endswith(b"\n"):
                        break  # línea a medio escribir: se lee la próxima vez
                    f.offset += len(linea)
                    if b'"usage"' not in linea:
                        continue
                    _anotar(f, linea)
        except OSError:
            return
        f.tamano = tamano

    def sesiones(self) -> dict[str, dict[str, Msg]]:
        """Por sesión, sus mensajes sin repetir (como `bandeja.coste`: ante un id repetido, el
        último), juntando el transcript principal y los de sus subagentes."""
        with self._lock:
            por_sid: dict[str, dict[str, Msg]] = defaultdict(dict)
            for sid, ficheros in self._por_sid.items():
                for f in ficheros:
                    por_sid[sid].update(f.msgs)
            return dict(por_sid)

    def info(self, sid: str) -> tuple[str | None, str]:
        """(entrypoint, carpeta del proyecto) del transcript principal de la sesión."""
        with self._lock:
            ep: str | None = None
            proyecto = ""
            for f in self._por_sid.get(sid, []):
                proyecto = proyecto or f.proyecto
                if not f.sub and f.entrypoint:
                    ep = f.entrypoint
                ep = ep or f.entrypoint
            return ep, proyecto


def _anotar(f: _Fichero, linea: bytes) -> None:
    try:
        row = json.loads(linea)
    except json.JSONDecodeError:
        return
    if not isinstance(row, dict) or row.get("type") != "assistant":
        return
    msg = row.get("message")
    if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
        return
    ts = epoch(row.get("timestamp"))
    mid = msg.get("id")
    if ts is None or not isinstance(mid, str) or msg.get("model") == "<synthetic>":
        return
    if f.entrypoint is None and isinstance(row.get("entrypoint"), str):
        f.entrypoint = row["entrypoint"]
    u = msg["usage"]
    modelo = msg["model"] if isinstance(msg.get("model"), str) else "desconocido"
    tokens = tuple(_n(u.get(FIELDS[k])) for k in ("input", "output", "cacheRead", "cacheWrite"))
    f.msgs[mid] = Msg(ts, modelo, tokens, f.sub)  # type: ignore[arg-type]


# --- carpetas ----------------------------------------------------------------------------------


def codificar(ruta: Path) -> str:
    """Cómo nombra Claude Code la carpeta de un proyecto: todo lo que no es alfanumérico, a «-»."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(ruta))
