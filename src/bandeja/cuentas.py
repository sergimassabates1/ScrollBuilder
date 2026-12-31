"""Entrar en la bandeja con una cuenta (Google, GitHub o un código por correo).

Una bandeja es de una persona: aquí no hay varios usuarios. La cuenta sirve para dos cosas: que su
dueño entre sin teclear la contraseña y que encuentre sus equipos desde cualquier dispositivo. Los
proyectos, las conversaciones y la configuración no salen de este equipo.

Quién hace qué:
- El **servicio de cuentas** (`Config.cuentas_url`; vacío = apagado) comprueba quién eres.
- **Esta bandeja** decide si abre: compara la cuenta que vuelve con la que la vinculó. Se vincula
  desde Ajustes → Cuenta, con la sesión abierta.
- En un **dispositivo nuevo** puede pedir además la contraseña una vez (`pedirPassword`, apagado de
  serie). Quien entra aquí ejecuta órdenes en el equipo: encendido, ni un correo robado ni un fallo
  del servicio bastan para entrar. Quien vinculó cuando venía encendido lo conserva,
  también si quita el equipo y lo vincula otra vez.

Al vincular (ADR-046), si el servicio ofrece túnel, la bandeja queda además accesible desde fuera
sin montar nada: `pedir_tunel` trae la dirección y `Acceso.abrir_solo` la arranca.

La ida y la vuelta van como en OAuth: la bandeja abre la entrada con su llave y un reto PKCE, el
navegador vuelve a `/cuenta/vuelta#codigo=…&estado=…` (el fragmento no llega a ningún servidor) y la
página lo canjea aquí. El intento queda atado al navegador que lo empezó por una cookie `Strict`.

Junto al `auth.json`, `cuenta.json` (0600) guarda la cuenta, el equipo y su llave.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import platform
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n
from bandeja.acceso import Acceso
from bandeja.auth import clave_ip, ip_cliente
from bandeja.extensiones import ErrorHttp

log = logging.getLogger("bandeja.cuentas")

Handler = Callable[[Request], Awaitable[Response]]
# (método, dirección, cuerpo, llave) -> (estado, respuesta)
Pedir = Callable[[str, str, dict[str, Any] | None, str | None], tuple[int, dict[str, Any]]]

COOKIE_INTENTO = "bandeja_cuenta"
CADUCA_S = 600
# `/cuenta/entrar` no pide sesión: que nadie llene la memoria ni deje sin sitio al dueño.
PENDIENTES_MAX = 200
PENDIENTES_POR_IP = 10
LOCALES = ("127.0.0.1", clave_ip("::1"))
CUERPO_MAX = 4096
PASSWORD_MIN = 12
SIN_RASTRO = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
SIN_SERVICIO = "No llego al servicio de cuentas. Entra con tu usuario y contraseña."


class ErrorCuenta(Exception):
    def __init__(self, status: int, detalle: str) -> None:
        super().__init__(detalle)
        self.status = status
        self.detalle = detalle


def pedir_http(
    metodo: str, url: str, cuerpo: dict[str, Any] | None, llave: str | None
) -> tuple[int, dict[str, Any]]:
    cabeceras = {"content-type": "application/json", "User-Agent": "bandeja-cuentas/1"}
    if llave:
        cabeceras["authorization"] = f"Bearer {llave}"
    req = urllib.request.Request(
        url,
        data=None if cuerpo is None else json.dumps(cuerpo).encode(),
        headers=cabeceras,
        method=metodo,
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            estado, crudo = r.status, r.read(CUERPO_MAX)
    except urllib.error.HTTPError as exc:
        estado, crudo = exc.code, exc.read(CUERPO_MAX)
    except (OSError, ValueError) as exc:
        raise ErrorCuenta(502, i18n.t(SIN_SERVICIO)) from exc
    try:
        datos = json.loads(crudo) if crudo else {}
    except ValueError:
        datos = {}
    return estado, datos if isinstance(datos, dict) else {}


def _reto(verificador: str) -> str:
    huella = hashlib.sha256(verificador.encode()).digest()
    return base64.urlsafe_b64encode(huella).rstrip(b"=").decode()


class Cuentas:
    """La vinculación de esta bandeja y las entradas a medias. Los métodos que hablan con el
    servicio bloquean: desde una ruta async, por `asyncio.to_thread`."""

    def __init__(
        self,
        carpeta: Path,
        servicio: str,
        *,
        pedir: Pedir = pedir_http,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.ruta = carpeta / "cuenta.json"
        self.servicio = servicio.rstrip("/")
        self._pedir = pedir
        self._clock = clock
        self._candado = threading.Lock()
        # estado -> {tipo, verificador, navegador, caduca}
        self._intentos: dict[str, dict[str, Any]] = {}
        # navegador -> caduca: ya se sabe quién es, falta la contraseña
        self._por_confirmar: dict[str, float] = {}

    # --- fichero ---------------------------------------------------------------------------

    def _leer(self) -> dict[str, Any]:
        try:
            d = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        # Una vinculación con otro servicio no vale en este.
        ok = isinstance(d, dict) and d.get("servicio") == self.servicio and d.get("llave")
        return d if ok else {}

    def _guardar(self, d: dict[str, Any]) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.ruta.with_name(self.ruta.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        tmp.replace(self.ruta)

    @property
    def activas(self) -> bool:
        return bool(self.servicio)

    @property
    def vinculada(self) -> bool:
        return self.activas and bool(self._leer())

    @property
    def salir_de(self) -> str | None:
        """Dónde cerrar también la sesión de la cuenta: sin eso, un clic volvería a entrar."""
        return f"{self.servicio}/salir" if self.vinculada else None

    @property
    def pide_password(self) -> bool:
        """Lo elegido, aunque se vinculara con otro servicio o ya no esté vinculada: vincular otra
        vez no quita una protección. Si nunca se vinculó, apagado."""
        try:
            d = json.loads(self.ruta.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return False
        except (OSError, ValueError):
            return True
        return not isinstance(d, dict) or d.get("pedirPassword", True) is not False

    def estado(self) -> dict[str, Any]:
        """Lo que ve la web con sesión. Nunca la llave."""
        d = self._leer()
        return {
            "activas": self.activas,
            "servicio": self.servicio,
            "vinculada": bool(d),
            "correo": d.get("correo"),
            "equipo": d.get("nombre"),
            "pedirPassword": self.pide_password,
            "sinPassword": bool(d.get("sinPassword")),
        }

    def marcar(self, **cambios: bool) -> None:
        """Las marcas de la vinculación (`sinPassword`: la cuenta es la única forma de entrar;
        `abrirFuera`: falta abrir el acceso desde fuera). Sin vinculación no hace nada."""
        with self._candado:
            d = self._leer()
            if d:
                self._guardar({**d, **cambios})

    def pendiente_abrir(self) -> bool:
        return bool(self._leer().get("abrirFuera"))

    # --- con el servicio ---------------------------------------------------------------------

    def _llamar(
        self, metodo: str, ruta: str, cuerpo: dict[str, Any] | None, llave: str | None
    ) -> dict[str, Any]:
        estado, datos = self._pedir(metodo, self.servicio + ruta, cuerpo, llave)
        if 200 <= estado < 300:
            return datos
        log.warning(i18n.t("el servicio de cuentas responde %s en %s"), estado, ruta)
        if estado == 401:
            raise ErrorCuenta(
                409,
                i18n.t(
                    "Este equipo ya no está en tu cuenta. Entra con tu contraseña y "
                    "vincúlalo otra vez en Ajustes → Cuenta."
                ),
            )
        if estado == 429:
            raise ErrorCuenta(429, i18n.t("Demasiados intentos. Prueba dentro de una hora."))
        if estado == 409:
            raise ErrorCuenta(
                409, i18n.t("Tu cuenta ya tiene el máximo de equipos. Quita uno antes.")
            )
        if estado >= 500:
            raise ErrorCuenta(502, i18n.t(SIN_SERVICIO))
        raise ErrorCuenta(400, i18n.t("Esta entrada ha caducado. Prueba otra vez."))

    def iniciar(
        self, tipo: str, origen: str, nombre: str, direccion: str, ip: str = ""
    ) -> tuple[str, str]:
        """Abre una entrada (`entrar`) o una vinculación (`vincular`). Devuelve la dirección a la
        que va el navegador y el secreto que lo identifica a la vuelta."""
        if not self.activas:
            raise ErrorCuenta(404, i18n.t("Las cuentas no están activadas en este Scroll Builder."))
        d = self._leer()
        if tipo == "entrar" and not d:
            raise ErrorCuenta(
                409, i18n.t("Este Scroll Builder no está vinculado a ninguna cuenta.")
            )
        verificador, estado = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        navegador = secrets.token_urlsafe(32)
        with self._candado:
            ahora = self._clock()
            self._intentos = {k: v for k, v in self._intentos.items() if v["caduca"] > ahora}
            otros = [i for i in self._intentos.values() if i["tipo"] == "entrar"]
            suyos = sum(i["ip"] == clave_ip(ip) for i in otros)
            # Tras un proxy local (tailscale serve) todos son 127.0.0.1: solo el tope general.
            if clave_ip(ip) in LOCALES:
                suyos = 0
            # Vincular pide la sesión abierta: no cuenta en el tope de los de fuera.
            if tipo == "entrar" and (len(otros) >= PENDIENTES_MAX or suyos >= PENDIENTES_POR_IP):
                raise ErrorCuenta(
                    429, i18n.t("Hay demasiadas entradas a medias. Prueba en 10 minutos.")
                )
            self._intentos[estado] = {
                "tipo": tipo,
                "verificador": verificador,
                "navegador": navegador,
                "ip": clave_ip(ip),
                "caduca": ahora + CADUCA_S,
            }
        try:
            r = self._llamar(
                "POST",
                "/v1/flujos",
                {
                    "tipo": tipo,
                    "origen": origen,
                    "reto": _reto(verificador),
                    "estado": estado,
                    "nombre": nombre,
                    "direccion": direccion,
                },
                d.get("llave") if tipo == "entrar" else None,
            )
            url = str(r.get("url") or "")
            if not url.startswith(self.servicio + "/"):
                raise ErrorCuenta(502, i18n.t(SIN_SERVICIO))
        except ErrorCuenta:
            with self._candado:
                self._intentos.pop(estado, None)
            raise
        return url, navegador

    def tomar(self, estado: str, navegador: str) -> dict[str, Any]:
        """El intento de ese `estado`, solo para el navegador que lo empezó y una sola vez."""
        with self._candado:
            i = self._intentos.get(estado)
            if (
                i is None
                or i["caduca"] <= self._clock()
                or not hmac.compare_digest(i["navegador"].encode(), navegador.encode())
            ):
                raise ErrorCuenta(400, i18n.t("Esta entrada ha caducado. Prueba otra vez."))
            return self._intentos.pop(estado)

    def canjear(self, intento: dict[str, Any], codigo: str, nombre: str) -> None:
        """Pregunta al servicio quién ha entrado. Si vinculaba, lo guarda; si entraba, exige que sea
        la cuenta de esta bandeja."""
        previa = self._leer()
        r = self._llamar(
            "POST",
            "/v1/canje",
            {"codigo": codigo, "verificador": intento["verificador"]},
            previa.get("llave") if intento["tipo"] == "entrar" else None,
        )
        if r.get("tipo") != intento["tipo"] or not r.get("cuenta"):
            raise ErrorCuenta(502, i18n.t(SIN_SERVICIO))
        if intento["tipo"] == "entrar":
            if not previa or r["cuenta"] != previa.get("cuenta"):
                raise ErrorCuenta(403, i18n.t("Esa cuenta no es la de este Scroll Builder."))
            return
        if not r.get("llave"):
            raise ErrorCuenta(502, i18n.t(SIN_SERVICIO))
        self._guardar(
            {
                "servicio": self.servicio,
                "cuenta": r["cuenta"],
                "correo": r.get("correo"),
                "equipo": r.get("equipo"),
                "nombre": nombre,
                "llave": r["llave"],
                "pedirPassword": self.pide_password,
                # Vincular otra vez no crea una contraseña.
                **({"sinPassword": True} if previa.get("sinPassword") else {}),
            }
        )
        if previa:  # se vinculó otra vez: la entrada vieja sobra en la lista de equipos
            with contextlib.suppress(ErrorCuenta):
                self._llamar("DELETE", "/v1/equipo", None, previa["llave"])

    def desvincular(self) -> bool:
        """Olvida la cuenta aquí siempre; queda solo si se pide la contraseña, para cuando se
        vincule otra vez. Devuelve si el servicio también se enteró."""
        d = self._leer()
        if d.get("sinPassword"):
            raise ErrorCuenta(409, i18n.t("Pon antes una contraseña: sin ella no podrías entrar."))
        if self.ruta.exists():
            self._guardar({"pedirPassword": self.pide_password})
        if not d:
            return True
        try:
            self._llamar("DELETE", "/v1/equipo", None, d["llave"])
        except ErrorCuenta as exc:
            return exc.status == 409  # ya lo habían quitado desde la cuenta
        return True

    def pedir_tunel(self, puerto: int) -> tuple[str, str] | None:
        """La dirección y el token del túnel de este equipo, o None si el servicio no lo da."""
        d = self._leer()
        if not d:
            return None
        try:
            estado, r = self._pedir(
                "POST", f"{self.servicio}/v1/tunel", {"puerto": puerto}, d["llave"]
            )
        except ErrorCuenta:
            estado, r = 502, {}
        if estado == 404:
            return None
        if estado != 200 or not r.get("host") or not r.get("token"):
            raise ErrorCuenta(
                502, i18n.t("El servicio de cuentas no ha podido preparar tu dirección.")
            )
        return str(r["host"]), str(r["token"])

    def consumo(self) -> dict[str, Any] | None:
        """Las peticiones de hoy del acceso por la web del servicio, o None si no es para esta
        cuenta (responde 404: a casi todas)."""
        d = self._leer()
        if not d:
            return None
        estado, r = self._pedir("GET", f"{self.servicio}/v1/consumo", None, d["llave"])
        if estado == 404:
            return None
        if estado != 200:
            raise ErrorCuenta(502, i18n.t(SIN_SERVICIO))
        return r

    def avisar_consumo(self, avisar: Callable[[dict[str, Any]], dict[str, int]]) -> bool:
        """Un aviso al día si el acceso por la web del servicio se acerca a su tope gratuito.
        Devuelve False si el servicio no lleva esa cuenta a este equipo. El día avisado se apunta
        aparte: reescribir `cuenta.json` tras la red podría deshacer una desvinculación."""
        r = self.consumo()
        if r is None:
            return not self.vinculada
        dia = str(r.get("dia") or "")
        marca = self.ruta.with_name("aviso-consumo")
        try:
            avisado = marca.read_text(encoding="utf-8")
        except OSError:
            avisado = ""
        if self._leer() and r.get("aviso") is True and avisado != dia:
            llegado = avisar(
                {
                    "title": i18n.t("Cerca del tope diario"),
                    "body": i18n.t(
                        "El acceso por app.scrollbuilder.dev lleva {hoy} de {tope} peticiones hoy. "
                        "Si se agotan, sigue abriendo por la dirección de tu equipo."
                    ).format(hoy=int(r.get("hoy") or 0), tope=int(r.get("tope") or 0)),
                }
            )
            if llegado.get("enviados"):  # sin móvil suscrito o con el push caído, a la siguiente
                marca.write_text(dia, encoding="utf-8")
        return True

    def ajustar(self, pedir_password: bool) -> None:
        d = self._leer()
        if not d:
            raise ErrorCuenta(
                409, i18n.t("Este Scroll Builder no está vinculado a ninguna cuenta.")
            )
        if pedir_password and d.get("sinPassword"):
            raise ErrorCuenta(409, i18n.t("Pon antes una contraseña: sin ella no podrías entrar."))
        self._guardar({**d, "pedirPassword": pedir_password})

    # --- la contraseña, una vez por dispositivo -------------------------------------------------

    def esperar_password(self, navegador: str) -> None:
        with self._candado:
            ahora = self._clock()
            self._por_confirmar = {k: c for k, c in self._por_confirmar.items() if c > ahora}
            self._por_confirmar[navegador] = ahora + CADUCA_S

    def espera_password(self, navegador: str) -> bool:
        with self._candado:
            return self._por_confirmar.get(navegador, 0) > self._clock()

    def confirmado(self, navegador: str) -> None:
        with self._candado:
            self._por_confirmar.pop(navegador, None)


def nombre_equipo() -> str:
    return platform.node().split(".")[0][:60] or "PC"


def rutas(
    cuentas: Cuentas,
    *,
    pagina: Path,
    direccion: Callable[[], str],
    segura: Callable[[Request], bool],
    con_sesion: Callable[[Request], bool],
    de_confianza: Callable[[Request], bool],
    abrir_sesion: Callable[[Request, bool], Response],
    comprobar_password: Callable[[Request, str], Awaitable[int]],
    poner_password: Callable[[str], None],
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    acceso: Acceso,
    cookie_intento: str = COOKIE_INTENTO,
) -> list[Route]:
    """- `direccion`: por dónde se entra desde fuera (`https://…`) o `""`.
    - `acceso`: el túnel automático se arranca al vincular y se apaga al desvincular.
    - `segura`: ¿la cookie va con `Secure`? (también dice si el navegador está en https).
    - `abrir_sesion(request, confiar)`: `confiar` apunta el dispositivo como conocido.
    - `comprobar_password`: 200, 401 o 429, con el mismo bloqueo que el login."""

    # Hilos propios: si el servicio se cuelga, no ocupa los del login con contraseña.
    hilos = ThreadPoolExecutor(max_workers=4, thread_name_prefix="cuentas")

    async def _fuera[T](fn: Callable[..., T], *args: Any) -> T:
        return await asyncio.get_running_loop().run_in_executor(hilos, fn, *args)

    def _no(exc: ErrorCuenta) -> Response:
        return JSONResponse({"error": exc.detalle}, status_code=exc.status, headers=SIN_RASTRO)

    async def _cuerpo(request: Request) -> dict[str, Any]:
        """El JSON de una ruta sin sesión: con tope y solo `application/json` (un formulario de otra
        web no puede mandarlo sin permiso)."""
        malo = ErrorCuenta(400, i18n.t("Petición inválida."))
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise malo
        crudo = bytearray()
        async for trozo in request.stream():
            crudo += trozo
            if len(crudo) > CUERPO_MAX:
                raise malo
        try:
            datos = json.loads(crudo or b"{}")
        except (ValueError, RecursionError) as exc:
            raise malo from exc
        if not isinstance(datos, dict):
            raise malo
        return datos

    async def _iniciar(request: Request, tipo: str) -> Response:
        # El Host ya pasó la lista permitida (`HostsPermitidos`): no lo elige quien llama.
        origen = f"{'https' if segura(request) else 'http'}://{request.url.netloc}"
        ip = ip_cliente(request.headers, request.client.host if request.client else "?")
        url, navegador = await _fuera(
            cuentas.iniciar, tipo, origen, nombre_equipo(), await _fuera(direccion), ip
        )
        resp = JSONResponse({"url": url}, headers=SIN_RASTRO)
        resp.set_cookie(
            cookie_intento,
            navegador,
            max_age=CADUCA_S,
            path="/cuenta",
            httponly=True,
            secure=segura(request),
            samesite="strict",
        )
        return resp

    async def _abrir_fuera() -> None:
        # Quien ya entra desde fuera (Tailscale, su túnel, un host en la config) no recibe otro.
        sin_direccion = not await _fuera(direccion)
        if sin_direccion or await _fuera(acceso.fuera) is not None:
            await _fuera(acceso.abrir_solo, cuentas.pedir_tunel)

    async def ver_pagina(request: Request) -> Response:
        return FileResponse(pagina, media_type="text/html", headers=SIN_RASTRO)

    async def disponible(request: Request) -> Response:
        """Sin sesión: solo si la pantalla de entrada enseña el botón."""
        return JSONResponse({"vinculada": cuentas.vinculada}, headers=SIN_RASTRO)

    async def entrar(request: Request) -> Response:
        try:
            await _cuerpo(request)
            return await _iniciar(request, "entrar")
        except ErrorCuenta as exc:
            return _no(exc)

    async def canje(request: Request) -> Response:
        try:
            datos = await _cuerpo(request)
            navegador = request.cookies.get(cookie_intento, "")
            intento = cuentas.tomar(str(datos.get("estado") or ""), navegador)
            # Vincular decide quién manda aquí: solo con la sesión abierta.
            if intento["tipo"] == "vincular" and not con_sesion(request):
                raise ErrorCuenta(401, i18n.t("Tu sesión se ha cerrado. Entra y vincula otra vez."))
            await _fuera(cuentas.canjear, intento, str(datos.get("codigo") or ""), nombre_equipo())
        except ErrorCuenta as exc:
            return _no(exc)
        if intento["tipo"] == "vincular":
            log.info(i18n.t("bandeja vinculada a una cuenta"))
            await _fuera(acceso.anular_solo)  # una apertura a medias era del equipo anterior
            await _abrir_fuera()
            resp = abrir_sesion(request, True)
        elif cuentas.pide_password and not de_confianza(request):
            cuentas.esperar_password(navegador)
            return JSONResponse({"falta": "password"}, headers=SIN_RASTRO)
        else:
            log.info(i18n.t("entrada con la cuenta"))
            if cuentas.pendiente_abrir():  # se vinculó desde el instalador, sin servidor en marcha
                cuentas.marcar(abrirFuera=False)
                await _abrir_fuera()
            resp = abrir_sesion(request, False)
        return _cerrar(resp)

    def _cerrar(resp: Response) -> Response:
        resp.delete_cookie(cookie_intento, path="/cuenta", httponly=True, samesite="strict")
        resp.headers.update(SIN_RASTRO)
        return resp

    async def confirmar(request: Request) -> Response:
        navegador = request.cookies.get(cookie_intento, "")
        try:
            datos = await _cuerpo(request)
            if not cuentas.espera_password(navegador):
                raise ErrorCuenta(400, i18n.t("Esta entrada ha caducado. Prueba otra vez."))
            estado = await comprobar_password(request, str(datos.get("password") or ""))
            if estado == 429:
                raise ErrorCuenta(429, i18n.t("Demasiados intentos. Prueba en 15 minutos."))
            if estado != 200:
                raise ErrorCuenta(401, i18n.t("Esa no es la contraseña de este Scroll Builder."))
        except ErrorCuenta as exc:
            return _no(exc)
        cuentas.confirmado(navegador)
        log.info(i18n.t("dispositivo nuevo confirmado con la contraseña"))
        return _cerrar(abrir_sesion(request, True))

    @protegido(False)
    async def ver(request: Request) -> Response:
        fuera = await _fuera(acceso.fuera)
        donde = await _fuera(direccion)
        return JSONResponse({**cuentas.estado(), "direccion": donde, "fuera": fuera})

    @protegido(True)
    async def vincular(request: Request) -> Response:
        try:
            return await _iniciar(request, "vincular")
        except ErrorCuenta as exc:
            raise ErrorHttp(exc.status, {"error": exc.detalle}) from exc

    @protegido(True)
    async def desvincular(request: Request) -> Response:
        try:
            avisado = await _fuera(cuentas.desvincular)
        except ErrorCuenta as exc:
            raise ErrorHttp(exc.status, {"error": exc.detalle}) from exc
        await _fuera(acceso.cerrar_solo)
        return JSONResponse({**cuentas.estado(), "avisado": avisado})

    @protegido(True)
    async def password(request: Request) -> Response:
        """La primera contraseña de quien creó su cuenta entrando con Google: no hay una anterior
        que pedir. Solo vale mientras no la tenga."""
        nueva = (await leer_json(request)).get("password")
        if not cuentas.estado()["sinPassword"]:
            raise ErrorHttp(409, {"error": i18n.t("Este Scroll Builder ya tiene contraseña.")})
        if not isinstance(nueva, str) or not PASSWORD_MIN <= len(nueva) <= 1024:
            raise ValueError(i18n.t("La contraseña necesita 12 caracteres o más."))
        await _fuera(poner_password, nueva)
        cuentas.marcar(sinPassword=False)
        return JSONResponse(cuentas.estado())

    @protegido(True)
    async def abrir(request: Request) -> Response:
        """Para quien vinculó antes de que hubiera túnel, o para reintentar."""
        if not cuentas.vinculada:
            raise ErrorHttp(409, {"error": i18n.t("Vincula antes este equipo a tu cuenta.")})
        await _abrir_fuera()
        return JSONResponse({"fuera": await _fuera(acceso.fuera)})

    @protegido(True)
    async def ajustar(request: Request) -> Response:
        valor = (await leer_json(request)).get("pedirPassword")
        if not isinstance(valor, bool):
            raise ValueError(i18n.t("pedirPassword debe ser sí o no"))
        try:
            cuentas.ajustar(valor)
        except ErrorCuenta as exc:
            raise ErrorHttp(exc.status, {"error": exc.detalle}) from exc
        return JSONResponse(cuentas.estado())

    return [
        Route("/cuenta", disponible),
        Route("/cuenta/vuelta", ver_pagina),
        Route("/cuenta/entrar", entrar, methods=["POST"]),
        Route("/cuenta/canje", canje, methods=["POST"]),
        Route("/cuenta/confirmar", confirmar, methods=["POST"]),
        Route("/api/cuenta", ver),
        Route("/api/cuenta", ajustar, methods=["PATCH"]),
        Route("/api/cuenta/vincular", vincular, methods=["POST"]),
        Route("/api/cuenta/password", password, methods=["POST"]),
        Route("/api/cuenta/acceso", abrir, methods=["POST"]),
        Route("/api/cuenta/desvincular", desvincular, methods=["POST"]),
    ]


def direccion_publica(host_movil: str | None, hosts: list[str]) -> str:
    """Por dónde se abre desde otro dispositivo: el acceso comprobado o el primer host público."""
    locales = ("127.0.0.1", "localhost", "::1")
    publicos = (h for h in hosts if h not in locales and "." in h and "*" not in h)
    host = host_movil or next(publicos, None)
    return f"https://{host}" if host else ""
