"""A dónde se publica una web que ya existe. Todos dejan volver atrás y ninguno borra lo ajeno.

- `privada`: a ningún sitio de fuera. La sirve la app en `/w/<proyecto>/`, solo con la sesión de la
  persona (`publicar_privada`); la copia guardada es la web.
- `carpeta`: una carpeta de este equipo que ya sirve algo. `ruta` es un enlace que la app cambia.
- `servidor`: lo mismo en un servidor del usuario, por SSH (con su clave de siempre).
- `cloudflare`: un proyecto de Cloudflare Pages que ya existe, con la clave que la persona pega.
- `workers`: un Worker que ya existe y es solo una web, con la clave igual (`publicar_workers`).

En `carpeta` y `servidor`, `ruta` no puede ser una carpeta de verdad: la app no sustituye ficheros
que no puso ella.
"""

from __future__ import annotations

import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from bandeja import demos, i18n, publicar_workers

PRIVADA = "privada"
TIPOS = (PRIVADA, "carpeta", "servidor", "cloudflare", "workers")
WRANGLER = "wrangler@4.177.0"  # fijado: recibe la clave
PLAZO = 600
_NOMBRE = re.compile(r"[a-z0-9][a-z0-9-]{0,57}")
_CUENTA = re.compile(r"[a-f0-9]{32}")
# Lo que contesta Cloudflare (`wrangler`), en llano. Lo demás sale tal cual, sin colores.
_CLAVE_MALA = re.compile(
    r"Authentication error|Invalid (?:API|access) [Tt]oken|Unable to authenticate"
    r"|code: (?:10000|10001|9106|9109|6003|6111)\b"
)
_SIN_PROYECTO = re.compile(r"Project not found|code: 8000007\b")
_COLORES = re.compile(r"\x1b\[[0-9;]*m")


class ErrorDestino(Exception):
    def __init__(self, detalle: str, dudoso: bool = False) -> None:
        super().__init__(detalle)
        self.dudoso = dudoso  # se cortó a medias: puede que sí haya salido


def validar(datos: Any) -> dict[str, str]:
    if not isinstance(datos, Mapping) or datos.get("tipo") not in TIPOS:
        raise ValueError(i18n.t("`destino.tipo` es uno de: {0}").format(", ".join(TIPOS)))
    tipo = str(datos["tipo"])
    if tipo == PRIVADA:
        if set(datos) - {"tipo"}:
            raise ValueError(i18n.t("el destino «privada» no lleva nada más"))
        return {"tipo": tipo}
    campos = {
        "carpeta": ("ruta", "url"),
        "servidor": ("servidor", "ruta", "url"),
        "cloudflare": ("proyecto", "cuenta", "url"),
        "workers": ("proyecto", "cuenta", "url", *publicar_workers.OPCIONES),
    }[tipo]
    if set(datos) - {"tipo", *campos}:
        raise ValueError(i18n.t("el destino «{0}» lleva solo {1}").format(tipo, ", ".join(campos)))
    limpio = {"tipo": tipo, "url": demos.validar_url(datos.get("url"))}
    if tipo in ("cloudflare", "workers"):
        limpio["proyecto"] = str(datos.get("proyecto") or "")
        limpio["cuenta"] = str(datos.get("cuenta") or "")
        if not _NOMBRE.fullmatch(limpio["proyecto"]) or not _CUENTA.fullmatch(limpio["cuenta"]):
            raise ValueError(
                i18n.t("faltan el nombre del proyecto y el id de la cuenta de Cloudflare")
            )
        if tipo == "workers":
            publicar_workers.validar_direccion(limpio["proyecto"], limpio["url"])
            for campo, valores in publicar_workers.OPCIONES.items():
                if campo not in datos:
                    continue
                if datos[campo] not in valores:
                    raise ValueError(
                        i18n.t("`destino.{0}` es uno de: {1}").format(campo, ", ".join(valores))
                    )
                limpio[campo] = str(datos[campo])
        return limpio
    ruta = str(datos.get("ruta") or "").rstrip("/")
    if not ruta.startswith("/") or len(ruta) > 300 or not ruta.isprintable():
        raise ValueError(i18n.t("`destino.ruta` es una ruta completa, desde /"))
    limpio["ruta"] = ruta
    if tipo == "servidor":
        limpio["servidor"] = demos.validar_servidor(datos.get("servidor"))
    return limpio


def _en_carpeta(ruta: Path, copia: Path, version: str) -> None:
    if ruta.exists() and not ruta.is_symlink():
        raise ErrorDestino(
            i18n.t("«{0}» ya es una carpeta con ficheros: la app no la sustituye.").format(ruta)
        )
    almacen = ruta.with_name(ruta.name + ".versiones")
    nueva = almacen / version
    if not nueva.exists():
        shutil.copytree(copia, nueva)
        # La lee un servidor web, que suele ser otro usuario.
        for p in (almacen, nueva, *nueva.rglob("*")):
            p.chmod(0o755 if p.is_dir() else 0o644)
    cambio = ruta.with_name(f".{ruta.name}.cambio")
    cambio.unlink(missing_ok=True)
    cambio.symlink_to(nueva)
    os.replace(cambio, ruta)  # de golpe: nunca se ve a medias


def _legible(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.mode = 0o755 if info.isdir() else 0o644
    return info


def _empaquetar(copia: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(copia, arcname=".", filter=_legible)
    return buf.getvalue()


def _por_ssh(destino: Mapping[str, str], copia: Path, version: str) -> None:
    ruta = shlex.quote(destino["ruta"])
    nueva = f"{destino['ruta']}.versiones/{version}"
    guion = (
        f"set -eu; [ ! -e {ruta} ] || [ -L {ruta} ] || "
        f"{{ echo real-folder >&2; exit 3; }}; "
        f"mkdir -p {shlex.quote(nueva)}; tar -xzf - -C {shlex.quote(nueva)}; "
        f"ln -sfn {shlex.quote(nueva)} {ruta}.cambio; mv -Tf {ruta}.cambio {ruta}"
    )
    argv = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "--"]
    _correr([*argv, destino["servidor"], guion], entrada=_empaquetar(copia))


def _correr(
    argv: Sequence[str],
    *,
    entrada: bytes | None = None,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
    secreto: str = "",
) -> None:
    try:
        r = subprocess.run(
            list(argv),
            input=entrada,
            capture_output=True,
            env=dict(env) if env is not None else None,
            cwd=cwd,
            timeout=PLAZO,
            check=False,
        )
    except FileNotFoundError:
        raise ErrorDestino(i18n.t("no está instalado: {0}").format(argv[0])) from None
    except subprocess.TimeoutExpired:
        raise ErrorDestino(i18n.t("tardó demasiado"), dudoso=True) from None
    if r.returncode != 0:
        salida = (r.stderr or r.stdout).decode("utf-8", "replace").strip()
        if secreto:
            salida = salida.replace(secreto, "…")
        raise ErrorDestino(_COLORES.sub("", salida)[-500:] or i18n.t("sin detalle"))


def _cloudflare(destino: Mapping[str, str], copia: Path, clave: str, datos: Path) -> None:
    env = demos._entorno(0)
    env.pop("PORT")
    env["CLOUDFLARE_API_TOKEN"] = clave
    env["CLOUDFLARE_ACCOUNT_ID"] = destino["cuenta"]
    # `npx` busca paquetes en las carpetas de arriba: nunca desde `/tmp`, donde escribe cualquiera.
    with tempfile.TemporaryDirectory(dir=datos) as vacia:
        Path(vacia, "package.json").write_text("{}", encoding="utf-8")
        if destino["tipo"] == "workers":
            try:
                ajustes = publicar_workers.ajustes(destino, copia, clave)
            except publicar_workers.NoEsSuWeb as exc:
                raise ErrorDestino(str(exc)) from None
            Path(vacia, "wrangler.json").write_text(json.dumps(ajustes), encoding="utf-8")
            orden: tuple[str, ...] = ("deploy", "--config", "wrangler.json")
        else:
            orden = (
                *("pages", "deploy", str(copia)),
                *("--project-name", destino["proyecto"], "--branch", "main"),
            )
        try:
            _correr(["npx", "--yes", WRANGLER, *orden], env=env, cwd=vacia, secreto=clave)
        except ErrorDestino as exc:
            if _CLAVE_MALA.search(str(exc)):
                raise ErrorDestino(i18n.t("Cloudflare no ha aceptado la clave.")) from exc
            if _SIN_PROYECTO.search(str(exc)):
                raise ErrorDestino(
                    i18n.t("no encuentro «{0}» en esa cuenta de Cloudflare.").format(
                        destino["proyecto"]
                    )
                ) from exc
            raise


def publicar(
    destino: Mapping[str, str], copia: Path, version: str, clave: str | None, datos: Path
) -> None:
    tipo = destino["tipo"]
    if tipo == PRIVADA:
        return  # la copia ya está en el equipo, que es donde se sirve
    try:
        if tipo == "carpeta":
            _en_carpeta(Path(destino["ruta"]), copia, version)
        elif tipo == "servidor":
            _por_ssh(destino, copia, version)
        else:
            if not clave:
                raise ErrorDestino(i18n.t("Falta la clave de Cloudflare: pégala en la app."))
            _cloudflare(destino, copia, clave, datos)
    except OSError as exc:
        raise ErrorDestino(str(exc)[:300]) from exc
