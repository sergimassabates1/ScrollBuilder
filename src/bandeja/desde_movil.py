"""Lo que la persona dejó preparado en el móvil antes de tener Scroll Builder en el ordenador.

La página `/start` de la web pública guarda las respuestas en el propio teléfono y las mete en
un código (JSON en base64url) que viaja en la orden de instalar: `init --desde-movil <código>`.
La orden de instalar lleva el código; si la persona lo guarda con su cuenta, el servicio de
cuentas lo conserva 30 días. El código nunca lleva contraseñas ni claves. Cualquiera puede
fabricar uno: aquí se valida todo y al instalar solo se aplica un nombre de usuario, el idioma y,
si un enlace antiguo los trae, hasta tres nombres de proyecto y una frase sobre el primero. El
campo `m` (preferencia de IA) viaja para la cuenta y aquí se ignora; el `/start` nuevo
no manda proyectos.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bandeja import i18n, proyectos
from bandeja.config import Config

CODIGO_MAX = 2000
PROYECTOS_MAX = 3
NOMBRE_MAX = 40
IDEA_MAX = 280
CARPETA = "scrollbuilder"  # dentro de la carpeta personal
_CODIGO = re.compile(r"[A-Za-z0-9_-]+")
_USUARIO = re.compile(r"[a-z0-9][a-z0-9._-]{0,31}")
NO_VALE = "el código del móvil no vale: cópialo otra vez entero, o instala sin él"


@dataclass(frozen=True)
class Preparado:
    usuario: str | None = None
    idioma: str | None = None
    proyectos: tuple[str, ...] = ()
    idea: str = ""  # qué quiere del primer proyecto


def _limpio(valor: Any, tope: int) -> str:
    """Una línea imprimible: sin saltos, controles ni marcas invisibles (sale por la terminal),
    salvo la que une los emojis compuestos."""
    if not isinstance(valor, str):
        return ""
    texto = "".join(c if c.isprintable() or c == "\u200d" else " " for c in valor)
    return " ".join(texto.split())[:tope].strip()


def leer(codigo: str) -> Preparado:
    """Lo que trae el código. `ValueError` si no es uno; un campo que no vale se ignora."""
    if len(codigo) > CODIGO_MAX or not _CODIGO.fullmatch(codigo):
        raise ValueError(i18n.t(NO_VALE))
    try:
        crudo = base64.urlsafe_b64decode(codigo + "=" * (-len(codigo) % 4))
        datos = json.loads(crudo)
    except (binascii.Error, ValueError, RecursionError):
        raise ValueError(i18n.t(NO_VALE)) from None
    if not isinstance(datos, dict) or datos.get("v") != 1:
        raise ValueError(i18n.t(NO_VALE))
    usuario = datos.get("u")
    lista = datos.get("p")
    nombres = [_limpio(p, NOMBRE_MAX) for p in lista] if isinstance(lista, list) else []
    return Preparado(
        usuario=usuario if isinstance(usuario, str) and _USUARIO.fullmatch(usuario) else None,
        idioma=datos.get("l") if datos.get("l") in ("en", "es") else None,
        proyectos=tuple(dict.fromkeys(n for n in nombres if n))[:PROYECTOS_MAX],
        idea=_limpio(datos.get("i"), IDEA_MAX),
    )


def crear_proyectos(
    cfg: Config, config_ruta: Path, prep: Preparado, ejec: Callable[[list[str]], Any]
) -> list[str]:
    """Una carpeta nueva por proyecto en `~/scrollbuilder` y su alta en la config. Devuelve las
    líneas que contar. Una carpeta que ya tiene algo no se toca ni se añade: Claude podría cambiar
    lo de dentro y la persona no la eligió aquí."""
    lineas = []
    usados: set[str] = set()  # «Blog» y «blog!» darían la misma carpeta
    for i, nombre in enumerate(prep.proyectos):
        slug = proyectos._slug(nombre, usados)
        usados.add(slug)
        carpeta = Path.home() / CARPETA / slug
        try:
            if carpeta.is_symlink() or (carpeta.exists() and any(carpeta.iterdir())):
                aviso = i18n.t("! {0}: {1} ya tiene ficheros; añádelo desde la web")
                lineas.append(aviso.format(nombre, carpeta))
                continue
            carpeta.mkdir(parents=True, exist_ok=True)
            proyectos.anadir(cfg, config_ruta, str(carpeta), nombre)
            if i == 0 and prep.idea:
                (carpeta / "README.md").write_text(f"# {nombre}\n\n{prep.idea}\n", encoding="utf-8")
            ejec(["git", "init", "-q", str(carpeta)])
        except (OSError, ValueError) as e:
            lineas.append(f"! {nombre}: {e}")
            continue
        lineas.append(f"✓ {nombre}: {carpeta}")
    return lineas
