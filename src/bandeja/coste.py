"""Coste en tokens por modelo de una sesión de Claude Code dentro de una ventana de tiempo.

Es también `bandeja coste <sesión> --desde <ISO> [--hasta <ISO>] [--compartir N]`.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import i18n

# Solo se leen los transcripts (`<carpeta>/<sesión>.jsonl`); nada más de esa carpeta.
PROYECTOS_CLAUDE = Path.home() / ".claude" / "projects"

FIELDS = {
    "input": "input_tokens",
    "output": "output_tokens",
    "cacheRead": "cache_read_input_tokens",
    "cacheWrite": "cache_creation_input_tokens",
}


def find_transcripts(session_id: str, projects_root: Path) -> list[Path]:
    """El .jsonl principal de la sesión y los de sus subagentes, en todos los proyectos."""
    found: list[Path] = []
    if not projects_root.is_dir():
        return found
    for proj in sorted(p for p in projects_root.iterdir() if p.is_dir()):
        main = proj / f"{session_id}.jsonl"
        if main.is_file():
            found.append(main)
        subs = proj / session_id / "subagents"
        if subs.is_dir():
            found.extend(sorted(subs.glob("*.jsonl")))
    return found


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        ts = datetime.fromisoformat(value)
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def _iso(ts: datetime) -> str:
    return ts.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _collect(path: Path, by_id: dict[str, dict[str, Any]]) -> None:
    """Acumula en `by_id` los mensajes del asistente con usage (ante un id repetido, el último)."""
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(row, dict) or row.get("type") != "assistant":
                continue
            msg = row.get("message")
            if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
                continue
            ts = _parse_ts(row.get("timestamp"))
            msg_id = msg.get("id")
            if ts is None or not isinstance(msg_id, str):
                continue
            if msg.get("model") == "<synthetic>":
                continue
            by_id[msg_id] = {"ts": ts, "model": msg.get("model"), "usage": msg["usage"]}


def _copiada_de(path: Path) -> list[str]:
    """Las sesiones de las que este registro es una copia (fila `derived-from`, al principio)."""
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if '"derived-from"' in line:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict) and row.get("type") == "derived-from":
                    return [s["id"] for s in row.get("sessions", []) if s.get("via") == "fork"]
            elif '"type":"assistant"' in line:
                break
    return []


def measure(
    session_id: str, since: datetime, until: datetime, projects_root: Path, share: int = 1
) -> dict[str, Any]:
    """Tokens por modelo de una sesión (y sus subagentes) con mensajes en [since, until]."""
    by_model: dict[str, dict[str, int]] = {}
    files = find_transcripts(session_id, projects_root)
    seen: dict[str, dict[str, Any]] = {}
    for path in files:
        _collect(path, seen)
    # Una copia (`--fork-session`) trae en su registro los mensajes de la sesión base.
    for path in files:
        for origen in _copiada_de(path):
            heredados: dict[str, dict[str, Any]] = {}
            for base in find_transcripts(origen, projects_root):
                _collect(base, heredados)
            for msg_id in heredados:
                seen.pop(msg_id, None)
    for msg in seen.values():
        if not since <= msg["ts"] <= until:
            continue
        model = msg["model"] if isinstance(msg["model"], str) else "desconocido"
        acc = by_model.setdefault(model, dict.fromkeys(FIELDS, 0))
        for key, src in FIELDS.items():
            value = msg["usage"].get(src, 0)
            acc[key] += value if isinstance(value, int) else 0
    share = max(share, 1)
    for acc in by_model.values():
        for key in acc:
            acc[key] //= share
    total = {key: sum(acc[key] for acc in by_model.values()) for key in FIELDS}
    cost: dict[str, Any] = {
        "naturaleza": "medido" if by_model else "supuesto",
        "byModel": by_model,
        "total": total,
        "wallSeconds": int((until - since).total_seconds()),
        "sessions": [
            {
                "id": session_id,
                "from": _iso(since),
                "to": _iso(until),
                "source": "transcript",
                "shared": share > 1,
            }
        ],
    }
    if not by_model:
        cost["reason"] = (
            i18n.t("sin mensajes en la ventana") if files else i18n.t("sin registro de la sesión")
        )
    return cost


# --- la orden ---------------------------------------------------------------------------------


def registrar(sub: Any) -> None:
    co = sub.add_parser(
        "coste", help=i18n.t("Tokens por modelo de una sesión de Claude Code en una ventana")
    )
    co.add_argument("sesion", help=i18n.t("Id de la sesión"))
    co.add_argument(
        "--desde", required=True, help=i18n.t("Inicio de la ventana, ISO 8601 (p. ej. ...Z)")
    )
    co.add_argument(
        "--hasta", help=i18n.t("Fin de la ventana, ISO 8601 (por defecto, ahora en UTC)")
    )
    co.add_argument(
        "--compartir", type=int, default=1, help=i18n.t("Reparte el coste entre N tareas")
    )
    co.add_argument(
        "--projects",
        type=Path,
        default=PROYECTOS_CLAUDE,
        help=i18n.t("Carpeta de proyectos de Claude Code"),
    )


def _error(texto: str) -> int:
    print(f"error: {texto}", file=sys.stderr)
    return 1


def main(args: argparse.Namespace) -> int:
    try:
        desde = datetime.fromisoformat(args.desde)
        hasta = datetime.fromisoformat(args.hasta) if args.hasta else datetime.now(UTC)
    except ValueError as exc:
        return _error(i18n.t("fecha ISO 8601 no válida ({0})").format(exc))
    if desde.tzinfo is None or hasta.tzinfo is None:
        return _error(i18n.t("--desde y --hasta necesitan zona horaria (p. ej. Z)"))
    if desde > hasta:
        return _error(i18n.t("--desde es posterior a --hasta"))
    if args.compartir < 1:
        return _error(i18n.t("--compartir debe ser 1 o más"))
    print(json.dumps(measure(args.sesion, desde, hasta, args.projects, args.compartir)))
    return 0
