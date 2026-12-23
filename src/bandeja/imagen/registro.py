"""Registro de cada llamada de imagen: `<carpeta>/YYYY-MM.jsonl`, una línea por
llamada con fecha, proveedor, modelo, segundos, coste estimado, empresa y si salió bien. Nunca la
clave ni el prompt entero (puede llevar datos de la empresa: va en el `.json` junto a cada imagen).
De aquí sale el gasto del mes que juzga el tope y que enseña Integraciones. El mes es el de UTC.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ENV_REGISTRO = "BANDEJA_IMAGEN_REGISTRO"


def carpeta_por_defecto() -> Path:
    """`BANDEJA_IMAGEN_REGISTRO` (la pasa quien lanza el servidor MCP) o `<datos>/imagenes`."""
    if env := os.environ.get(ENV_REGISTRO):
        return Path(env).expanduser()
    from bandeja.config import dir_datos

    return dir_datos() / "imagenes"


def ruta(carpeta: Path, ahora: datetime) -> Path:
    return carpeta / f"{ahora.astimezone(UTC):%Y-%m}.jsonl"


def anotar(carpeta: Path, linea: dict[str, Any], ahora: datetime) -> None:
    destino = ruta(carpeta, ahora)
    destino.parent.mkdir(parents=True, exist_ok=True)
    at = ahora.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    with destino.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": at, **linea}, ensure_ascii=False) + "\n")


def leer_mes(carpeta: Path, ahora: datetime) -> list[dict[str, Any]]:
    """Las líneas del mes de `ahora`; las rotas se saltan (un corte a medias no tumba el tope)."""
    try:
        texto = ruta(carpeta, ahora).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    out = []
    for linea in texto.splitlines():
        try:
            d = json.loads(linea)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def gasto_mes(carpeta: Path, ahora: datetime) -> dict[str, dict[str, Any]]:
    """Proveedor → {usd, llamadas} del mes (las llamadas fallidas cuentan, con coste 0)."""
    out: dict[str, dict[str, Any]] = {}
    for d in leer_mes(carpeta, ahora):
        prov = str(d.get("proveedor") or "?")
        coste = d.get("costeUsd")
        acum = out.setdefault(prov, {"usd": 0.0, "llamadas": 0})
        acum["llamadas"] += 1
        if isinstance(coste, (int, float)) and not isinstance(coste, bool) and coste > 0:
            acum["usd"] = round(acum["usd"] + float(coste), 6)
    return out
