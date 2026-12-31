"""Una web estática en un Worker de Cloudflare que ya existe (`publicar_destinos`, tipo `workers`).

Sin terminal, `wrangler deploy` sustituye sin preguntar el Worker que tenga ese nombre. Por eso
antes de subir se pregunta a Cloudflare: que exista, que sea solo una web (assets y ni una línea de
código) y que la dirección sea suya. Ante la duda no sale nada.

Los ajustes los genera la app, sin `routes`: así wrangler no toca los dominios ni el DNS.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from bandeja import i18n

API = "https://api.cloudflare.com/client/v4"
FECHA = "2025-01-01"  # si el Worker no dice su `compatibility_date`; sin código no cambia nada
# Ajustes de los ficheros que wrangler pondría de serie si no van: los del Worker no se pueden leer.
OPCIONES = {
    "html_handling": (
        "auto-trailing-slash",
        "force-trailing-slash",
        "drop-trailing-slash",
        "none",
    ),
    "not_found_handling": ("none", "404-page", "single-page-application"),
}


class NoEsSuWeb(Exception):
    """Por qué no se sube a ese Worker, en llano."""


def _en_workers_dev(url: str) -> bool:
    return (urlsplit(url).hostname or "").endswith(".workers.dev")


def validar_direccion(nombre: str, url: str) -> None:
    anfitrion = urlsplit(url).hostname or ""
    if _en_workers_dev(url) and not anfitrion.startswith(f"{nombre}."):
        raise ValueError(
            i18n.t("esa dirección de workers.dev no es la del Worker «{0}»").format(nombre)
        )


def _pedir(ruta: str, clave: str) -> list[dict[str, Any]]:
    peticion = urllib.request.Request(
        f"{API}{ruta}", headers={"Authorization": f"Bearer {clave}", "User-Agent": "bandeja"}
    )
    try:
        with urllib.request.urlopen(peticion, timeout=30) as r:
            resultado = json.load(r)["result"]
        return [x for x in resultado if isinstance(x, dict)]
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise NoEsSuWeb(i18n.t("Cloudflare no ha aceptado la clave.")) from None
        motivo = f"HTTP {exc.code}"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        motivo = type(exc).__name__  # sin el texto: que no arrastre la clave
    raise NoEsSuWeb(i18n.t("no pude preguntar a Cloudflare por el Worker ({0}).").format(motivo))


def ajustes(destino: Mapping[str, str], copia: Path, clave: str) -> dict[str, Any]:
    """Comprueba el Worker y devuelve con qué ajustes se sube. `NoEsSuWeb` si no se debe."""
    nombre, url = destino["proyecto"], destino["url"]
    cuenta = f"/accounts/{destino['cuenta']}/workers"
    suyo = next((w for w in _pedir(f"{cuenta}/scripts", clave) if w.get("id") == nombre), None)
    if suyo is None:
        raise NoEsSuWeb(
            i18n.t("no existe el Worker «{0}» en esa cuenta, y la app no crea ninguno.").format(
                nombre
            )
        )
    if (
        suyo.get("has_assets") is not True
        or suyo.get("has_modules") is not False
        or suyo.get("handlers")
        or suyo.get("named_handlers")
    ):
        raise NoEsSuWeb(
            i18n.t(
                "el Worker «{0}» tiene código, o Cloudflare no confirma que sea solo una web: "
                "subir encima lo borraría."
            ).format(nombre)
        )
    propio = not _en_workers_dev(url)
    if propio:
        anfitrion = urlsplit(url).hostname
        dominios = _pedir(f"{cuenta}/domains?service={quote(nombre)}", clave)
        if not any(d.get("hostname") == anfitrion and d.get("service") == nombre for d in dominios):
            raise NoEsSuWeb(
                i18n.t("«{0}» no es un dominio del Worker «{1}».").format(anfitrion, nombre)
            )
    fecha = str(suyo.get("compatibility_date") or "")
    salida: dict[str, Any] = {
        "name": nombre,
        "compatibility_date": fecha if re.fullmatch(r"\d{4}-\d\d-\d\d", fecha) else FECHA,
        "workers_dev": not propio,
        "assets": {
            "directory": str(copia.resolve()),
            **{k: destino[k] for k in OPCIONES if k in destino},
        },
    }
    if propio:
        salida["preview_urls"] = False
    return salida
