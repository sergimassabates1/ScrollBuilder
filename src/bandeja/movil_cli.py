"""`bandeja movil`: el QR para conectar un móvil, en la terminal.

No crea el código por su cuenta: entra en la bandeja en marcha con la contraseña de la web y lo pide
como cualquier sesión. Así no hay una segunda forma de entrar (una sesión de Claude que ejecute esta
orden no sabe la contraseña), y por eso tampoco se acepta por la entrada estándar.

La contraseña solo se pide si quien escucha en el puerto es un proceso de este usuario (se mira en
`/proc/net`, Linux). Donde no se puede saber, no se pide: queda el botón de Ajustes.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import segno

from bandeja import i18n
from bandeja.config import Config, huella_instalacion

TABLAS_TCP = (Path("/proc/net/tcp"), Path("/proc/net/tcp6"))
# Direcciones de escucha que atienden a 127.0.0.1, como las escribe el núcleo de Linux.
_LOCALES = {"0100007F", "00000000", "0" * 32, "0000000000000000FFFF00000100007F"}


class _Fallo(Exception):
    pass


def _escucha_mio(puerto: int) -> bool:
    """¿Todo lo que escucha en ese puerto del loopback es de este usuario? False si no se sabe."""
    duenos: set[int] = set()
    for tabla in TABLAS_TCP:
        try:
            filas = tabla.read_text(encoding="ascii").splitlines()[1:]
        except OSError:
            continue
        for fila in filas:
            campos = fila.split()
            direccion, _, hexa = campos[1].partition(":")
            if campos[3] == "0A" and int(hexa, 16) == puerto and direccion in _LOCALES:
                duenos.add(int(campos[7]))
    return bool(duenos) and duenos == {os.getuid()}


def _pedir(
    base: str,
    ruta: str,
    cuerpo: dict[str, Any] | None = None,
    cabeceras: dict[str, str] | None = None,
) -> tuple[dict[str, Any], str]:
    """Una petición a la bandeja local, sin proxy (la contraseña no sale del equipo). Devuelve el
    JSON y la cookie que venga."""
    req = urllib.request.Request(
        base + ruta,
        data=None if cuerpo is None else json.dumps(cuerpo).encode(),
        headers={"content-type": "application/json", **(cabeceras or {})},
    )
    abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    try:
        with abrir(req, timeout=15) as r:
            cookie = str(r.headers.get("set-cookie") or "").split(";")[0]
            return json.load(r), cookie
    except urllib.error.HTTPError as exc:
        try:
            datos = json.load(exc)
        except ValueError:
            datos = {}
        raise _Fallo(datos.get("detalle") or datos.get("error") or f"error {exc.code}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        parado = i18n.t("Scroll Builder no está en marcha en {0} (arráncalo primero)")
        raise _Fallo(parado.format(base)) from exc


def main(cfg: Config, puerto: int | None = None) -> int:
    base = f"http://127.0.0.1:{puerto or cfg.port}"
    if not sys.stdin.isatty():
        aviso = i18n.t("error: `bandeja movil` pide tu contraseña: úsalo en una terminal")
        print(aviso, file=sys.stderr)
        return 2
    try:
        usuario = str(json.loads(cfg.auth_path.read_text(encoding="utf-8"))["usuario"])
    except (OSError, ValueError, KeyError):
        aviso = i18n.t("error: no hay usuario; créalo con `bandeja usuario {0}`")
        print(aviso.format("<name>" if i18n.idioma() == "en" else "<nombre>"), file=sys.stderr)
        return 2
    try:
        # Antes de pedir la contraseña: que conteste esta bandeja (no otra del mismo usuario) y que
        # el proceso sea de este usuario (la huella es pública y cualquiera puede repetirla).
        salud, _ = _pedir(base, "/api/salud")
        if salud.get("instalacion") != huella_instalacion(cfg.data_dir):
            otro = i18n.t(
                "lo que responde en {0} no es este Scroll Builder (mira --port y --config)"
            )
            raise _Fallo(otro.format(base))
        ajeno = _Fallo(
            i18n.t(
                "no puedo comprobar que lo que escucha en {0} es tuyo, así que no uso tu "
                "contraseña: usa Ajustes → Acceso → «Conectar un móvil» en la web"
            ).format(base)
        )
        if not _escucha_mio(puerto or cfg.port):
            raise ajeno
        password = getpass.getpass(i18n.t("Contraseña de {0}: ").format(usuario))
        # Otra vez antes de enviarla: mientras se tecleaba, el puerto pudo cambiar de manos.
        if not _escucha_mio(puerto or cfg.port):
            raise ajeno
        sesion, cookie = _pedir(base, "/login", {"usuario": usuario, "password": password})
        res, _ = _pedir(base, "/api/movil", {}, {"cookie": cookie, "x-csrf": sesion["csrf"]})
    except _Fallo as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    segno.make(res["url"], micro=False).terminal(compact=True, border=2)
    print(i18n.t("Escanéalo con la cámara del móvil. Abre {0}.").format(res["host"]))
    print(i18n.t("Vale una sola vez y caduca en {0} minutos.").format(res["quedan"] // 60))
    return 0
