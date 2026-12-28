"""Acceso a la bandeja desde fuera del equipo.

Tres modos, siempre uno: `local` (por defecto, solo este equipo), `tailscale` (la bandeja ejecuta
`tailscale serve` y enseña la dirección `*.ts.net`) y `cloudflare` (un túnel creado en el panel de
Cloudflare: el usuario pega su token, la bandeja arranca `cloudflared` con él como servicio de
usuario, el usuario escribe su dirección y la bandeja la añade a la lista permitida y comprueba que
responde y pide login). La variante `temporal` (`trycloudflare.com`) prueba sin cuenta y desaparece
al reiniciar.

**Automático** (ADR-046): si la bandeja está vinculada a una cuenta y el servicio de cuentas da
túnel, `abrir_solo` pone ese mismo modo `cloudflare` sin que nadie pegue nada (descarga
`cloudflared` si falta). Queda marcado con `auto` y nunca pisa un acceso puesto a mano.

Desde fuera **siempre hay login**: esto solo decide por dónde llega la petición, nunca salta
`protegido` de `app.py`. La comprobación pide `/api/yo` sin cookie y exige un 401. Si la dirección
abre la bandeja sin pedir login, se cierra ese acceso y se avisa.

**Primero el nuevo, luego el viejo:** al pasar de un acceso a otro, el viejo sigue en marcha (y su
host permitido) hasta que el nuevo pasa la comprobación; entonces se apaga. `cancelar` deshace lo
nuevo y deja el viejo.

Dónde se guarda, junto al `auth.json` (carpeta de configuración, 0700):
- `acceso.json` (0600): el modo, los hosts permitidos y el resultado de la última comprobación.
- `secretos/cloudflare.token` (0600): el token del túnel. La web solo ve los 4 últimos caracteres;
  `cloudflared` lo lee con `--token-file`, así que no va en la línea de comandos ni en la unidad.
  Al apagar el túnel se borra: quien lo tenga puede levantarlo.
- `cloudflared.log` (0600): lo que dice `cloudflared`, para saber si el túnel conectó.

Lo que toca el sistema (`tailscale`, `cloudflared`, `systemctl`/`launchctl`, la red) va detrás de
`Sistema`; `SistemaReal` lo hace de verdad y los tests ponen uno falso.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import logging
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from bandeja import i18n

log = logging.getLogger("bandeja.acceso")

MODOS = ("local", "tailscale", "cloudflare")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_=+/.-]{20,2000}$")
HOST_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
# La dirección puede venir en una subzona (`x.z1.trycloudflare.com`). `api.` es el servidor al que
# `cloudflared` pide el túnel y sale en sus errores: no es una dirección.
URL_TEMPORAL = re.compile(r"https://(?!api\.)([a-z0-9-]+(?:\.z\d+)?\.trycloudflare\.com)")
URL_HTTPS = re.compile(r"https://[^\s\"'<>]+")
SERVICIO = "bandeja-cloudflared"
ETIQUETA_LAUNCHD = "com.bandeja.cloudflared"
ENLACES = {
    "tailscale": "https://tailscale.com/download",
    "cloudflared": (
        "https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
    ),
    "cloudflare-panel": "https://dash.cloudflare.com/",
}
COMPROBAR_REINTENTOS = 15
COMPROBAR_ESPERA_S = 3.0
TEMPORAL_ESPERA_S = 40.0
# Una dirección temporal tarda en existir en el DNS (visto: unos 15 min), y en `.z1.` el «no existe»
# queda 30 min en caché: se sigue comprobando 35 min.
TEMPORAL_REINTENTOS = 210
TEMPORAL_PAUSA_S = 10.0
LOG_LEER = 64 * 1024
CAMPOS_ACCESO = ("modo", "host", "temporal", "tailscale", "auto")
# `cloudflared` (Apache-2.0) para el túnel automático: versión fija y su huella. Se sube a mano.
CLOUDFLARED_VERSION = "2026.12.2"
CLOUDFLARED = {
    ("linux", "x86_64"): (
        "cloudflared-linux-amd64",
        "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2",
    ),
    ("linux", "aarch64"): (
        "cloudflared-linux-arm64",
        "4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947",
    ),
    ("darwin", "x86_64"): (
        "cloudflared-darwin-amd64.tgz",
        "f64432dc7b116f78f70853900cc2bb2fd8bc2d9b38acd704b23dcdce2cacfa97",
    ),
    ("darwin", "arm64"): (
        "cloudflared-darwin-arm64.tgz",
        "9a01239dc2fbdb1af4b7ea7230db612069ae2e6a2ca4466ee70e18b04b7156e3",
    ),
}


class ErrorAcceso(Exception):
    """Un fallo que se le cuenta al usuario. `codigo` deja a la web elegir el texto y el enlace."""

    def __init__(self, codigo: str, detalle: str, enlace: str | None = None) -> None:
        super().__init__(detalle)
        self.codigo = codigo
        self.detalle = detalle
        self.enlace = enlace


class Sistema(Protocol):
    """Todo lo que sale del proceso: los programas del equipo y la red."""

    def tailscale(self) -> dict[str, Any]:
        """`{instalado, conectado, dns}`; `dns` sin punto final (`pc.red.ts.net`) o None."""
        ...

    def tailscale_servir(self, puerto: int) -> None: ...
    def tailscale_quitar(self) -> None: ...
    def cloudflared_instalado(self) -> bool: ...
    def cloudflared_descargar(self) -> None: ...
    def servicio_instalar(self, token_file: Path, log: Path) -> None: ...
    def servicio_quitar(self) -> None: ...
    def servicio_activo(self) -> bool: ...
    def tunel(self, log: Path) -> dict[str, Any]:
        """`{estado: arrancando|conectado|error, codigo?, detalle?}` por lo que dijo cloudflared."""
        ...

    def temporal_lanzar(self, puerto: int) -> str:
        """Lanza un túnel sin cuenta y devuelve su host (`xxx.trycloudflare.com`)."""
        ...

    def temporal_parar(self) -> None: ...
    def responde(self, host: str) -> dict[str, Any]:
        """`{responde, login, codigo, detalle}` de `https://<host>/api/yo` sin cookie."""
        ...


def normalizar_host(texto: str) -> str:
    """`https://Bandeja.Mi-Web.com/` → `bandeja.mi-web.com`. Sin IPs, puertos ni comodines."""
    h = str(texto or "").strip().lower()
    h = re.sub(r"^[a-z][a-z0-9+.-]*://", "", h)
    h = h.split("/", 1)[0].strip().rstrip(".")
    if not HOST_RE.match(h) or h.split(".")[-1].isdigit():
        raise ErrorAcceso(
            "host-invalido", i18n.t("Escribe solo la dirección, por ejemplo bandeja.tudominio.com.")
        )
    return h


def extraer_token(texto: str) -> str:
    """El token de lo que pega el usuario: Cloudflare enseña un comando entero
    (`sudo cloudflared service install eyJ…`) y vale tanto ese como el token suelto."""
    palabras = re.split(r"[\s\"'`]+", str(texto or "").strip())
    validas = [p for p in palabras if TOKEN_RE.match(p)]
    de_cloudflare = [p for p in validas if p.startswith("eyJ")]
    elegidas = de_cloudflare or validas
    if len(elegidas) != 1:
        raise ErrorAcceso(
            "token-invalido",
            i18n.t(
                "Esto no parece un token de Cloudflare. Copia el comando que empieza por "
                "«cloudflared» o el texto largo que empieza por «eyJ»."
            ),
        )
    return elegidas[0]


def _escribir_0600(path: Path, texto: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texto)
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _ahora() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _propios(d: dict[str, Any]) -> list[str]:
    """Los hosts que trae el propio modo (sin los del acceso anterior)."""
    if d.get("modo") == "tailscale":
        dns = (d.get("tailscale") or {}).get("dns")
        return [dns] if dns else []
    if d.get("modo") == "cloudflare" and d.get("host"):
        # Al cambiar de dirección, la vieja sigue abierta hasta que la nueva pase la comprobación.
        return [d["host"], *([d["host_previo"]] if d.get("host_previo") else [])]
    return []


class Acceso:
    """El estado del acceso y los cambios de modo. Los métodos bloquean (procesos, red): desde
    una ruta async, por `asyncio.to_thread`."""

    def __init__(
        self,
        carpeta: Path,
        puerto: int,
        sistema: Sistema,
        *,
        espera: Callable[[float], None] = time.sleep,
        reintentos: int = COMPROBAR_REINTENTOS,
        pausa_s: float = COMPROBAR_ESPERA_S,
        reintentos_temporal: int = TEMPORAL_REINTENTOS,
    ) -> None:
        self.carpeta = carpeta
        self.puerto = puerto
        self.sistema = sistema
        self._espera = espera
        self._reintentos = reintentos
        self._pausa_s = pausa_s
        self._reintentos_temporal = reintentos_temporal
        self._candado = threading.RLock()
        self._hilo: threading.Thread | None = None
        self._generacion = 0  # un cambio de modo invalida la comprobación que estaba en marcha
        self._cache: tuple[int, list[str]] | None = None
        # El túnel automático mientras se prepara: `{paso}`, `{error}` o `{sinTunel}`.
        self._auto: dict[str, str] | None = None
        self._auto_hilo: threading.Thread | None = None
        self._auto_gen = 0  # desvincular o elegir otro acceso anula la apertura en marcha
        self._auto_hilo_gen = 0
        self._arrancar()

    # --- fichero -------------------------------------------------------------------------

    @property
    def _ruta(self) -> Path:
        return self.carpeta / "acceso.json"

    @property
    def _token_path(self) -> Path:
        return self.carpeta / "secretos" / "cloudflare.token"

    @property
    def _log(self) -> Path:
        return self.carpeta / "cloudflared.log"

    def _leer(self) -> dict[str, Any]:
        try:
            datos = json.loads(self._ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            datos = {}
        if not isinstance(datos, dict) or datos.get("modo") not in MODOS:
            return {"modo": "local", "hosts": []}
        return datos

    def _guardar(self, d: dict[str, Any]) -> None:
        """Escribe el estado; `hosts` (lo que lee el middleware) se recalcula siempre."""
        ant = d.get("anterior") or {}
        d["hosts"] = [*_propios(d), *_propios(ant)]
        _escribir_0600(self._ruta, json.dumps(d, ensure_ascii=False, indent=1))

    def _arrancar(self) -> None:
        """Un túnel temporal no sobrevive a un reinicio: si quedó apuntado, se descarta."""
        with self._candado:
            d = self._leer()
            ant = d.get("anterior")
            if d["modo"] == "cloudflare" and d.get("temporal"):
                self._guardar(ant if ant else {"modo": "local"})
            elif ant and ant.get("temporal"):
                d.pop("anterior")
                self._guardar(d)

    # --- lo que lee el resto de la bandeja -----------------------------------------------

    def hosts(self) -> list[str]:
        """Los hosts que el acceso activo añade a la lista permitida (con caché por fecha del
        fichero: el middleware lo llama en cada petición)."""
        try:
            m = self._ruta.stat().st_mtime_ns
        except OSError:
            return []
        if self._cache and self._cache[0] == m:
            return list(self._cache[1])
        hosts = [h for h in self._leer().get("hosts", []) if isinstance(h, str)]
        self._cache = (m, hosts)
        return list(hosts)

    def host_movil(self) -> str | None:
        """La dirección para conectar un móvil: la del acceso activo, solo si ya se comprobó que
        responde y pide contraseña."""
        with self._candado:
            d = self._leer()
        propios, c = _propios(d), d.get("comprobacion") or {}
        if propios and c.get("estado") == "ok" and c.get("host") == propios[0]:
            return str(propios[0])
        return None

    def token_fin(self) -> str | None:
        try:
            t = self._token_path.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return t[-4:] if t else None

    def estado(self) -> dict[str, Any]:
        """Lo que ve la web. Nunca el token: solo sus 4 últimos caracteres."""
        with self._candado:
            d = self._leer()
        cf = d["modo"] == "cloudflare"
        gestionado = cf and not d.get("temporal")
        ts = self.sistema.tailscale()
        ant = d.get("anterior")
        return {
            "modo": d["modo"],
            "local": {"url": f"http://127.0.0.1:{self.puerto}"},
            "tailscale": {
                "instalado": bool(ts.get("instalado")),
                "conectado": bool(ts.get("conectado")),
                "dns": (d.get("tailscale") or {}).get("dns")
                if d["modo"] == "tailscale"
                else ts.get("dns"),
                "enlace": ENLACES["tailscale"],
            },
            "cloudflare": {
                "instalado": self.sistema.cloudflared_instalado(),
                "host": d.get("host") if cf else None,
                "hostPrevio": d.get("host_previo") if cf else None,
                "temporal": bool(d.get("temporal")) if cf else False,
                "tokenFin": self.token_fin() if gestionado else None,
                "tunel": self.sistema.tunel(self._log) if gestionado else None,
                "enlace": ENLACES["cloudflared"],
                "panel": ENLACES["cloudflare-panel"],
            },
            "comprobacion": d.get("comprobacion"),
            "hostMovil": self.host_movil(),
            "anterior": (
                {"modo": ant["modo"], "host": next(iter(_propios(ant)), None)} if ant else None
            ),
            "hosts": d.get("hosts", []),
            "sistema": sys.platform,
        }

    # --- apagar lo que ya no se usa ------------------------------------------------------

    def _apagar(self, d: dict[str, Any]) -> None:
        """Quita lo que un acceso había puesto en el equipo (y, si era un túnel, su token)."""
        try:
            if d.get("modo") == "tailscale":
                self.sistema.tailscale_quitar()
            elif d.get("modo") == "cloudflare" and d.get("temporal"):
                self.sistema.temporal_parar()
            elif d.get("modo") == "cloudflare":
                self.sistema.servicio_quitar()
                with contextlib.suppress(OSError):
                    self._token_path.unlink()
        except ErrorAcceso as exc:
            log.warning(i18n.t("no pude apagar el acceso %s: %s"), d.get("modo"), exc.detalle)

    def _apagar_anterior(self, d: dict[str, Any]) -> None:
        ant = d.pop("anterior", None)
        if ant:
            self._apagar(ant)

    @staticmethod
    def _foto(d: dict[str, Any]) -> dict[str, Any] | None:
        """Lo que hace falta para apagar o recuperar un acceso (sin su comprobación)."""
        if d.get("modo") == "local":
            return None
        return {k: d[k] for k in CAMPOS_ACCESO if k in d}

    def _nuevo(self, previo: dict[str, Any], modo: dict[str, Any]) -> dict[str, Any]:
        """El estado del acceso nuevo, con el anterior vivo hasta que el nuevo pase la
        comprobación. Si ya había uno pendiente de apagar, ese se apaga ya."""
        self._apagar_anterior(previo)
        self._generacion += 1
        nuevo = dict(modo)
        foto = self._foto(previo)
        if foto:
            nuevo["anterior"] = foto
        return nuevo

    # --- cambios de modo -----------------------------------------------------------------

    def local(self) -> dict[str, Any]:
        with self._candado:
            self.anular_solo()
            previo = self._leer()
            self._generacion += 1
            self._apagar_anterior(previo)
            self._apagar(previo)
            self._guardar({"modo": "local"})
        return self.estado()

    def cancelar(self, solo_direccion: bool = False) -> dict[str, Any]:
        """Deshace el acceso a medio configurar y deja el que había antes (o «solo este equipo»).
        Con `solo_direccion`, cancela solo la dirección que se está conectando: el túnel y su
        token se quedan, y se vuelve al paso de la dirección."""
        with self._candado:
            self.anular_solo()
            d = self._leer()
            if d["modo"] == "local":
                raise ErrorAcceso("sin-acceso", i18n.t("Ahora solo se entra desde este equipo."))
            self._generacion += 1
            if (
                solo_direccion
                and d["modo"] == "cloudflare"
                and not d.get("temporal")
                and d.get("host")
                and not d.get("host_previo")
                and self.token_fin() is not None
            ):
                d.pop("host")
                d.pop("comprobacion", None)
                self._guardar(d)
                return self.estado()
            if d["modo"] == "cloudflare" and d.get("host_previo"):
                # Cambiaba de dirección: se vuelve a la vieja, el túnel no se toca.
                d["host"] = d.pop("host_previo")
                d.pop("comprobacion", None)
                self._guardar(d)
                gen, host = self._generacion, d["host"]
            else:
                ant = d.pop("anterior", None)
                self._apagar(d)
                self._guardar(ant if ant else {"modo": "local"})
                return self.estado()
        self._comprobar_en_segundo_plano(host, gen)
        return self.estado()

    def tailscale(self) -> dict[str, Any]:
        with self._candado:
            ts = self.sistema.tailscale()
            if not ts.get("instalado"):
                raise ErrorAcceso(
                    "falta-tailscale",
                    i18n.t(
                        "Tailscale no está instalado en este equipo. Instálalo, inicia sesión y "
                        "vuelve aquí."
                    ),
                    ENLACES["tailscale"],
                )
            if not ts.get("conectado") or not ts.get("dns"):
                raise ErrorAcceso(
                    "tailscale-sin-sesion",
                    i18n.t(
                        "Tailscale está instalado, pero falta iniciar sesión. Ábrelo en "
                        "este equipo, entra con tu cuenta y pulsa Comprobar."
                    ),
                    ENLACES["tailscale"],
                )
            dns = normalizar_host(ts["dns"])
            self.sistema.tailscale_servir(self.puerto)
            previo = self._leer()
            if previo["modo"] == "tailscale":
                previo.pop("comprobacion", None)
                previo["tailscale"] = {"dns": dns}
                self._generacion += 1
                nuevo = previo
            else:
                nuevo = self._nuevo(previo, {"modo": "tailscale", "tailscale": {"dns": dns}})
            self._guardar(nuevo)
            gen = self._generacion
        self._comprobar_en_segundo_plano(dns, gen)
        return self.estado()

    def _requiere_cloudflared(self) -> None:
        if not self.sistema.cloudflared_instalado():
            raise ErrorAcceso(
                "falta-cloudflared",
                i18n.t(
                    "Falta un programa pequeño de Cloudflare en este equipo (se llama "
                    "cloudflared). Instálalo y pulsa Comprobar."
                ),
                ENLACES["cloudflared"],
            )

    def cloudflare_tunel(self, token: str, auto: bool = False) -> dict[str, Any]:
        """Paso 2: guarda el token y arranca `cloudflared` como servicio. Aún sin dirección."""
        self._requiere_cloudflared()
        t = extraer_token(token)
        with self._candado:
            previo = self._leer()
            _escribir_0600(self._token_path, t)
            _escribir_0600(self._log, "")
            self.sistema.servicio_instalar(self._token_path, self._log)
            if previo["modo"] == "cloudflare" and not previo.get("temporal"):
                self._generacion += 1  # mismo túnel con otro token: se queda su dirección
                previo.pop("comprobacion", None)
                nuevo = previo
            else:
                nuevo = self._nuevo(previo, {"modo": "cloudflare", "temporal": False})
            nuevo["auto"] = auto
            self._guardar(nuevo)
            gen, host = self._generacion, nuevo.get("host")
        if host:
            self._comprobar_en_segundo_plano(host, gen)
        return self.estado()

    def cloudflare_direccion(self, host: str) -> dict[str, Any]:
        """Paso 3: la dirección del túnel ya arrancado; se añade a la lista y se comprueba."""
        h = normalizar_host(host)
        with self._candado:
            d = self._leer()
            if d["modo"] != "cloudflare" or d.get("temporal") or self.token_fin() is None:
                raise ErrorAcceso(
                    "sin-tunel", i18n.t("Primero arranca el túnel con su token (paso 2).")
                )
            self._generacion += 1
            viejo = d.get("host")
            if viejo and viejo != h:
                d["host_previo"] = viejo  # sigue abierta hasta que la nueva responda
            d["host"] = h
            d.pop("comprobacion", None)
            self._guardar(d)
            gen = self._generacion
        self._comprobar_en_segundo_plano(h, gen)
        return self.estado()

    def temporal(self) -> dict[str, Any]:
        """Un túnel sin cuenta (`trycloudflare.com`): para probar, desaparece al reiniciar."""
        self._requiere_cloudflared()
        with self._candado:
            host = self.sistema.temporal_lanzar(self.puerto)
            previo = self._leer()
            if previo["modo"] == "cloudflare" and previo.get("temporal"):
                self._generacion += 1
                previo.update({"host": host})
                previo.pop("comprobacion", None)
                nuevo = previo
            else:
                nuevo = self._nuevo(previo, {"modo": "cloudflare", "temporal": True, "host": host})
            self._guardar(nuevo)
            gen = self._generacion
        self._comprobar_en_segundo_plano(host, gen)
        return self.estado()

    def rotar_token(self, token: str) -> dict[str, Any]:
        """Cambia el token guardado por el nuevo (el viejo se invalida en el panel de Cloudflare)
        y reinicia el servicio con él."""
        t = extraer_token(token)
        with self._candado:
            d = self._leer()
            if d["modo"] != "cloudflare" or d.get("temporal"):
                raise ErrorAcceso(
                    "sin-tunel", i18n.t("No hay un túnel de Cloudflare con token que rotar.")
                )
            _escribir_0600(self._token_path, t)
            _escribir_0600(self._log, "")
            self.sistema.servicio_instalar(self._token_path, self._log)
            self._generacion += 1
            d.pop("comprobacion", None)
            d.pop("auto", None)  # el token ya es de quien lo pega
            self._guardar(d)
            gen, host = self._generacion, d.get("host")
        if host:
            self._comprobar_en_segundo_plano(host, gen)
        return self.estado()

    def comprobar(self) -> dict[str, Any]:
        """Vuelve a comprobar el acceso activo (en segundo plano: la web sondea `estado`)."""
        with self._candado:
            d = self._leer()
            hosts = _propios(d)
            if d["modo"] == "local" or not hosts:
                raise ErrorAcceso("sin-acceso", i18n.t("Ahora solo se entra desde este equipo."))
            self._generacion += 1
            gen, host = self._generacion, hosts[0]
        self._comprobar_en_segundo_plano(host, gen)
        return self.estado()

    # --- el túnel automático (ADR-046) -----------------------------------------------------

    def abrir_solo(self, pedir: Callable[[int], tuple[str, str] | None]) -> None:
        """En segundo plano: pide el túnel de la cuenta (`pedir(puerto)` da `(host, token)`, o None
        si el servicio no lo ofrece) y lo arranca. Con un acceso puesto a mano no hace nada."""
        with self._candado:
            d = self._leer()
            ocupado = (
                self._auto_hilo is not None
                and self._auto_hilo.is_alive()
                and self._auto_hilo_gen == self._auto_gen  # una anulada no cuenta
            )
            if ocupado or (d["modo"] != "local" and not d.get("auto")):
                return
            self._auto = {"paso": i18n.t("pidiendo tu dirección")}
            self._auto_hilo_gen = self._auto_gen
            self._auto_hilo = threading.Thread(
                target=self._abrir_solo, args=(pedir, self._auto_gen), daemon=True
            )
            self._auto_hilo.start()

    def anular_solo(self) -> None:
        """La apertura que estuviera en marcha ya no instala nada."""
        with self._candado:
            self._auto_gen += 1
            self._auto = None

    def _contar(self, gen: int, estado: dict[str, str] | None) -> bool:
        """Apunta por dónde va la apertura `gen`; False si la anularon."""
        with self._candado:
            if gen != self._auto_gen:
                return False
            self._auto = estado
            return True

    def _abrir_solo(self, pedir: Callable[[int], tuple[str, str] | None], gen: int) -> None:
        try:
            dado = pedir(self.puerto)
            if dado is None:
                self._contar(gen, {"sinTunel": "1"})
                return
            host, token = normalizar_host(dado[0]), dado[1]
            if not self.sistema.cloudflared_instalado():
                paso = i18n.t("descargando el programa del túnel (unos 40 MB)")
                if not self._contar(gen, {"paso": paso}):
                    return
                self.sistema.cloudflared_descargar()
            with self._candado:
                if not self._contar(gen, {"paso": i18n.t("conectando")}):
                    return
                d = self._leer()
                if d["modo"] != "local" and not d.get("auto"):
                    self._auto = None  # alguien puso otro acceso mientras tanto
                    return
                self.cloudflare_tunel(token, auto=True)
                if d.get("host") != host:  # si es el mismo, ya se vuelve a comprobar
                    self.cloudflare_direccion(host)
                self._auto = None
        except Exception as exc:
            log.warning(i18n.t("no pude abrir el acceso automático: %s"), exc)
            detalle = getattr(exc, "detalle", None)
            self._contar(
                gen, {"error": detalle or i18n.t("No he podido preparar el acceso desde fuera.")}
            )

    def esperar_solo(self, timeout: float = 10.0) -> None:
        """Para los tests."""
        if self._auto_hilo:
            self._auto_hilo.join(timeout)
        self.esperar(timeout)

    def fuera(self) -> dict[str, str] | None:
        """Cómo va el túnel automático: `{paso}`, `{error}`, `{sinTunel}`, `{url}` o None."""
        if self._auto:
            return dict(self._auto)
        with self._candado:
            d = self._leer()
        if not d.get("auto"):
            return None
        host = self.host_movil()
        if host:
            return {"url": f"https://{host}"}
        if (d.get("comprobacion") or {}).get("estado") == "error":
            return {"error": i18n.t("La dirección todavía no responde.")}
        return {"paso": i18n.t("comprobando que responde (puede tardar un minuto)")}

    def cerrar_solo(self) -> None:
        """Al desvincular: se anula la apertura en marcha y se apaga el túnel que puso la cuenta;
        uno puesto a mano se queda."""
        with self._candado:
            self.anular_solo()
            d = self._leer()
            if d.get("auto"):
                self.local()
            elif (d.get("anterior") or {}).get("auto"):  # cambiando a otro acceso, aún sin probar
                self._apagar(d.pop("anterior"))
                self._guardar(d)

    # --- comprobación --------------------------------------------------------------------

    def _apuntar(self, gen: int, comprobacion: dict[str, Any]) -> bool:
        with self._candado:
            if gen != self._generacion:
                return False  # otro cambio de modo se adelantó
            d = self._leer()
            d["comprobacion"] = comprobacion
            if comprobacion["estado"] == "ok":
                self._apagar_anterior(d)  # el nuevo funciona: el viejo ya sobra
                d.pop("host_previo", None)
            elif comprobacion.get("codigo") == "sin-login":
                # Abría la bandeja sin pedir contraseña: se cierra y queda el acceso de antes.
                ant = d.pop("anterior", None)
                self._apagar(d)
                d = ant if ant else {"modo": "local"}
                d["comprobacion"] = comprobacion
            self._guardar(d)
            return True

    def _comprobar_en_segundo_plano(self, host: str, gen: int) -> None:
        desde = _ahora()
        self._apuntar(gen, {"estado": "comprobando", "host": host, "at": desde})
        hilo = threading.Thread(target=self._comprobar, args=(host, gen, desde), daemon=True)
        self._hilo = hilo
        hilo.start()

    def esperar(self, timeout: float = 10.0) -> None:
        """Para los tests: espera a que acabe la comprobación en marcha."""
        hilo = self._hilo
        if hilo:
            hilo.join(timeout)

    def _comprobar(self, host: str, gen: int, desde: str) -> None:
        """Un túnel nuevo tarda en responder (DNS, conexión de cloudflared): se reintenta."""
        r: dict[str, Any] = {"responde": False, "login": False, "codigo": "no-responde"}
        temporal = host.endswith(".trycloudflare.com")
        reintentos = self._reintentos_temporal if temporal else self._reintentos
        pausa_s = TEMPORAL_PAUSA_S if temporal else self._pausa_s
        for i in range(reintentos):
            if gen != self._generacion:
                return
            try:
                r = self.sistema.responde(host)
            except Exception as exc:
                r = {
                    "responde": False,
                    "login": False,
                    "codigo": "no-responde",
                    "detalle": str(exc),
                }
            if r.get("codigo") != "no-responde":
                break
            if i < reintentos - 1:
                if temporal:  # la web enseña cuándo fue el último intento
                    self._apuntar(
                        gen,
                        {"estado": "comprobando", "host": host, "at": desde, "ultimo": _ahora()},
                    )
                self._espera(pausa_s)
        ok = bool(r.get("responde")) and bool(r.get("login"))
        self._apuntar(
            gen,
            {
                "estado": "ok" if ok else "error",
                "host": host,
                "responde": bool(r.get("responde")),
                "login": bool(r.get("login")),
                "codigo": None if ok else r.get("codigo") or "no-responde",
                "detalle": str(r.get("detalle") or "")[:300],
                "at": _ahora(),
            },
        )


# --- la lista de hosts permitidos, viva -------------------------------------------------------


class HostsPermitidos:
    """Como `TrustedHostMiddleware` de Starlette, pero la lista se pide en cada petición: así el
    host de un túnel recién conectado entra sin reiniciar. Admite `*.dominio` y `*`."""

    def __init__(self, app: ASGIApp, hosts: Callable[[], list[str]]) -> None:
        self.app = app
        self.hosts = hosts

    def _valido(self, host: str) -> bool:
        for p in self.hosts():
            p = p.lower()
            if p == "*" or host == p:
                return True
            if p.startswith("*.") and (host == p[2:] or host.endswith(p[1:])):
                return True
        return False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        host = Headers(scope=scope).get("host", "").split(":")[0].lower()
        if self._valido(host):
            await self.app(scope, receive, send)
            return
        await PlainTextResponse("Invalid host header", status_code=400)(scope, receive, send)


# --- el sistema de verdad ----------------------------------------------------------------------


def _ejecutar(cmd: list[str], timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ErrorAcceso(
            "comando", i18n.t("No pude ejecutar «{0}»: {1}").format(cmd[0], exc)
        ) from exc


def _texto(x: str | bytes | None) -> str:
    return x.decode(errors="replace") if isinstance(x, bytes) else (x or "")


class SistemaReal:
    def __init__(self, home: Path | None = None) -> None:
        self.home = home or Path.home()
        self._temporal: subprocess.Popen[str] | None = None

    # Tailscale
    def tailscale(self) -> dict[str, Any]:
        if shutil.which("tailscale") is None:
            return {"instalado": False, "conectado": False, "dns": None}
        try:
            p = _ejecutar(["tailscale", "status", "--json"], 8)
            datos = json.loads(p.stdout or "{}")
        except (ErrorAcceso, ValueError):
            return {"instalado": True, "conectado": False, "dns": None}
        dns = str((datos.get("Self") or {}).get("DNSName") or "").rstrip(".") or None
        return {"instalado": True, "conectado": datos.get("BackendState") == "Running", "dns": dns}

    def tailscale_servir(self, puerto: int) -> None:
        try:
            p = subprocess.run(
                ["tailscale", "serve", "--bg", str(puerto)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            salida, codigo = (p.stderr or "") + (p.stdout or ""), p.returncode
        except subprocess.TimeoutExpired as exc:
            # La primera vez, Tailscale espera a que se active HTTPS en su web y da el enlace.
            salida, codigo = _texto(exc.stderr) + _texto(exc.stdout), -1
        except OSError as exc:
            raise ErrorAcceso(
                "comando", i18n.t("No pude ejecutar «tailscale»: {0}").format(exc)
            ) from exc
        if codigo == 0:
            return
        enlace = next((u.rstrip(".,") for u in URL_HTTPS.findall(salida)), None)
        if enlace and ("enable" in salida.lower() or codigo == -1):
            raise ErrorAcceso(
                "tailscale-permiso",
                i18n.t(
                    "Tailscale necesita un permiso, solo esta vez: activar direcciones seguras "
                    "(HTTPS) en tu red."
                ),
                enlace,
            )
        if "operator" in salida.lower() or "access denied" in salida.lower():
            raise ErrorAcceso(
                "tailscale-operador",
                i18n.t(
                    "Tailscale no me deja publicar Scroll Builder. Abre una terminal "
                    "en este equipo, escribe `sudo tailscale set --operator=$USER` y "
                    "pulsa Seguir."
                ),
            )
        raise ErrorAcceso(
            "tailscale-serve",
            i18n.t("Tailscale no ha podido activar la dirección: ")
            + (salida.strip()[:300] or i18n.t("sin detalle")),
            ENLACES["tailscale"],
        )

    def tailscale_quitar(self) -> None:
        p = _ejecutar(["tailscale", "serve", "--https=443", "off"], 20)
        if p.returncode != 0:
            raise ErrorAcceso("tailscale-serve", (p.stderr or p.stdout).strip()[:300])

    # cloudflared como servicio de usuario
    def _cloudflared(self) -> str | None:
        """El del sistema, o el que descargó la bandeja."""
        propio = self.home / ".local" / "share" / "bandeja" / "bin" / "cloudflared"
        return shutil.which("cloudflared") or (str(propio) if propio.is_file() else None)

    def cloudflared_instalado(self) -> bool:
        return self._cloudflared() is not None

    def cloudflared_descargar(self) -> None:
        nombre, huella = CLOUDFLARED.get((sys.platform, platform.machine()), ("", ""))
        if not nombre:
            raise ErrorAcceso(
                "falta-cloudflared",
                i18n.t("Instala cloudflared en este equipo y vuelve a intentarlo."),
                ENLACES["cloudflared"],
            )
        url = f"https://github.com/cloudflare/cloudflared/releases/download/{CLOUDFLARED_VERSION}/{nombre}"
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                datos = r.read()
        except OSError as exc:
            raise ErrorAcceso("descarga", i18n.t("No he podido descargar cloudflared.")) from exc
        if hashlib.sha256(datos).hexdigest() != huella:
            raise ErrorAcceso("descarga", i18n.t("La descarga de cloudflared no es la esperada."))
        if nombre.endswith(".tgz"):
            with tarfile.open(fileobj=io.BytesIO(datos)) as t:
                f = t.extractfile("cloudflared")
                datos = f.read() if f else b""
        destino = self.home / ".local" / "share" / "bandeja" / "bin" / "cloudflared"
        destino.parent.mkdir(parents=True, exist_ok=True)
        # Con nombre propio: una apertura anulada puede estar descargando a la vez.
        tmp = destino.with_name(f"cloudflared.{threading.get_ident()}.tmp")
        tmp.write_bytes(datos)
        tmp.chmod(0o755)
        tmp.replace(destino)

    def _unidad(self) -> Path:
        return self.home / ".config" / "systemd" / "user" / f"{SERVICIO}.service"

    def _plist(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / f"{ETIQUETA_LAUNCHD}.plist"

    def servicio_instalar(self, token_file: Path, log: Path) -> None:
        exe = self._cloudflared()
        if exe is None:
            raise ErrorAcceso(
                "falta-cloudflared", i18n.t("Falta cloudflared."), ENLACES["cloudflared"]
            )
        orden = [exe, "tunnel", "--no-autoupdate", "run", "--token-file", str(token_file)]
        if sys.platform == "darwin":
            plist = self._plist()
            plist.parent.mkdir(parents=True, exist_ok=True)
            plist.write_bytes(
                plistlib.dumps(
                    {
                        "Label": ETIQUETA_LAUNCHD,
                        "ProgramArguments": orden,
                        "RunAtLoad": True,
                        "KeepAlive": True,
                        "StandardOutPath": str(log),
                        "StandardErrorPath": str(log),
                    }
                )
            )
            dominio = f"gui/{os.getuid()}"
            _ejecutar(["launchctl", "bootout", f"{dominio}/{ETIQUETA_LAUNCHD}"])
            p = _ejecutar(["launchctl", "bootstrap", dominio, str(plist)])
            if p.returncode != 0:
                raise ErrorAcceso(
                    "servicio", i18n.t("No pude arrancar cloudflared: ") + p.stderr.strip()[:300]
                )
            return
        unidad = self._unidad()
        unidad.parent.mkdir(parents=True, exist_ok=True)
        quoted = " ".join(f'"{a}"' if " " in a else a for a in orden)
        unidad.write_text(
            "[Unit]\n"
            "Description=Túnel de Cloudflare de Scroll Builder\n"
            "After=network-online.target\n"
            "Wants=network-online.target\n\n"
            "[Service]\n"
            f"ExecStart={quoted}\n"
            f"StandardOutput=append:{log}\n"
            f"StandardError=append:{log}\n"
            "Restart=always\nRestartSec=5\n\n"
            "[Install]\nWantedBy=default.target\n",
            encoding="utf-8",
        )
        _ejecutar(["systemctl", "--user", "daemon-reload"])
        p = _ejecutar(["systemctl", "--user", "enable", "--now", SERVICIO])
        if p.returncode != 0:
            raise ErrorAcceso(
                "servicio", i18n.t("No pude arrancar cloudflared: ") + p.stderr.strip()[:300]
            )
        _ejecutar(["systemctl", "--user", "restart", SERVICIO])  # con el token nuevo si lo hubo

    def servicio_quitar(self) -> None:
        if sys.platform == "darwin":
            _ejecutar(["launchctl", "bootout", f"gui/{os.getuid()}/{ETIQUETA_LAUNCHD}"])
            with contextlib.suppress(OSError):
                self._plist().unlink()
            return
        if self._unidad().exists():
            _ejecutar(["systemctl", "--user", "disable", "--now", SERVICIO])
            with contextlib.suppress(OSError):
                self._unidad().unlink()
            _ejecutar(["systemctl", "--user", "daemon-reload"])

    def servicio_activo(self) -> bool:
        if sys.platform == "darwin":
            r = _ejecutar(["launchctl", "print", f"gui/{os.getuid()}/{ETIQUETA_LAUNCHD}"])
            return r.returncode == 0
        return _ejecutar(["systemctl", "--user", "is-active", "--quiet", SERVICIO]).returncode == 0

    def tunel(self, log: Path) -> dict[str, Any]:
        """Lo que dice `cloudflared` en su registro: conectó, lo rechazaron o sigue intentándolo."""
        if not self.servicio_activo():
            return {
                "estado": "error",
                "codigo": "parado",
                "detalle": i18n.t("cloudflared no está en marcha"),
            }
        try:
            with log.open("rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - LOG_LEER))
                texto = f.read().decode(errors="replace")
        except OSError:
            return {"estado": "arrancando"}
        ultima_ok = texto.rfind("Registered tunnel connection")
        ultimo_mal = max(
            (texto.rfind(m) for m in ("Unauthorized", "Invalid tunnel secret", "not valid", "ERR")),
            default=-1,
        )
        if ultima_ok >= 0 and ultima_ok > ultimo_mal:
            return {"estado": "conectado"}
        recorte = texto[ultimo_mal:][:600] if ultimo_mal >= 0 else ""
        bajo = recorte.lower()
        if any(m in bajo for m in ("unauthorized", "invalid tunnel secret", "not valid", "token")):
            return {"estado": "error", "codigo": "token-rechazado", "detalle": recorte[:300]}
        if any(m in bajo for m in ("no such host", "dial tcp", "timeout", "lookup")):
            return {"estado": "error", "codigo": "sin-conexion", "detalle": recorte[:300]}
        return {"estado": "arrancando"}

    # túnel temporal
    def temporal_lanzar(self, puerto: int) -> str:
        self.temporal_parar()
        exe = self._cloudflared()
        if exe is None:
            raise ErrorAcceso(
                "falta-cloudflared", i18n.t("Falta cloudflared."), ENLACES["cloudflared"]
            )
        proc = subprocess.Popen(
            [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{puerto}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._temporal = proc
        encontrado: list[str] = []
        listo = threading.Event()

        def leer() -> None:  # sigue leyendo tras la URL: un pipe lleno pararía a cloudflared
            assert proc.stderr is not None
            for linea in proc.stderr:
                m = URL_TEMPORAL.search(linea)
                if m and not encontrado:
                    encontrado.append(m.group(1))
                    listo.set()

        threading.Thread(target=leer, daemon=True).start()
        if not listo.wait(TEMPORAL_ESPERA_S):
            self.temporal_parar()
            raise ErrorAcceso(
                "temporal",
                i18n.t("Cloudflare no dio una dirección temporal a tiempo. Inténtalo de nuevo."),
            )
        return encontrado[0]

    def temporal_parar(self) -> None:
        proc, self._temporal = self._temporal, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()

    # comprobación
    def responde(self, host: str) -> dict[str, Any]:
        req = urllib.request.Request(
            f"https://{host}/api/yo", headers={"User-Agent": "bandeja-acceso"}
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                codigo = r.status
        except urllib.error.HTTPError as exc:
            codigo = exc.code
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return {
                "responde": False,
                "login": False,
                "codigo": "no-responde",
                "detalle": i18n.t("no llega: {0}").format(exc),
            }
        if codigo == 401:
            return {"responde": True, "login": True, "detalle": i18n.t("responde y pide login")}
        if codigo == 200:
            return {
                "responde": True,
                "login": False,
                "codigo": "sin-login",
                "detalle": i18n.t("responde, pero NO pide login"),
            }
        if codigo == 404 or codigo >= 500:
            return {
                "responde": False,
                "login": False,
                "codigo": "no-responde",
                "detalle": f"responde {codigo}",
            }
        return {
            "responde": True,
            "login": False,
            "codigo": "otra-cosa",
            "detalle": i18n.t("responde {0}: no es este Scroll Builder").format(codigo),
        }
