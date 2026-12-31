"""Web Push de la bandeja: el aviso llega con la pantalla bloqueada.

Antes el aviso solo salía con la bandeja abierta en el navegador. Aquí el núcleo mira cada
pocos segundos qué preguntas nuevas esperan al usuario (las mismas que la Bandeja: las de las tareas
y las de las conversaciones, `Elige concepto: …` incluida) y las empuja al servicio de
notificaciones de su móvil (Apple, Google o Mozilla), que despierta el service worker (`web/sw.js`)
aunque la PWA esté
cerrada.

Es el protocolo estándar, sin librerías de push (que son MPL): cifrado de contenido de RFC 8291
(`aes128gcm`), autenticación VAPID de RFC 8292 (JWT ES256) y solo `cryptography` (Apache o BSD).

Todo lo secreto vive en un JSON propio (`Config.push_path`, por defecto
`~/.config/bandeja/webpush.json`, 0600 en carpeta 0700): la clave privada VAPID, las suscripciones
(cada una es un permiso para escribir al móvil del usuario) y qué preguntas ya se avisaron. Nunca en
un repo, en el repo de datos ni en el volcado a GitHub: el constructor lo rechaza. El contenido de
cada aviso viaja cifrado de extremo a extremo: ni Apple ni Google leen el título de la pregunta.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from bandeja import avisos_feed, bandeja, feed_visto, i18n, voz_prioridad
from bandeja.avisos_feed import Carta
from bandeja.bloqueo_pc import NOMBRE as BLOQUEO_PC
from bandeja.store import Store

log = logging.getLogger("bandeja.webpush")

NOMBRE = "webpush.json"
DICTADO_MAX_S = 15  # lo que un sondeo espera a que acabe un dictado
INTERVALO_S = 10  # la meta es «menos de 30 s»: un sondeo cada 10 s lo cumple de sobra
INTENTOS_MAX = 3  # intentos seguidos de un aviso que no llegó a ningún móvil por un fallo pasajero
SUSCRIPCIONES_MAX = 10  # el usuario tiene un par de móviles y navegadores; más es un abuso
TTL_S = 3600  # un aviso que el servicio no pudo entregar en una hora ya no sirve
CUERPO_MAX = 180
# En el móvil hay un solo aviso, «3 consultas en el Feed», y va cambiando: un `tag` para todos.
# Lo que frena algo sale al momento; lo demás se mira cada minuto, suena como mucho cada media hora
# y de noche espera a las 8 (hora del equipo). Lo que se contesta o se ve baja el número sin sonar.
# El número cuenta solo lo que la persona no ha visto en el Feed (`feed_visto`).
TAG = "sb-feed"
FEED_CADA_S = 60
FEED_ESPERA_S = 30 * 60
FEED_DESDE_H, FEED_HASTA_H = 8, 23
DEL_NUCLEO = ("t:", "c:", "v:")  # las claves de las cartas que no son de extensiones
FRENO_MAX_S = 5 * 60  # con el servicio caído, lo más que se tarda en volver a probar
EXTRAS_GUARDADOS = 60  # claves de avisos de extensión que se recuerdan (las más recientes)
CLAVE_MAX = 600
# Servicios de push de los navegadores. El núcleo hace POST al `endpoint` que le dan: sin esta lista
# sería una forma de hacerle pedir cualquier URL.
SERVICIOS = (
    "web.push.apple.com",
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "push.services.mozilla.com",
    "notify.windows.com",
)

Enviar = Callable[[str, bytes, dict[str, str]], int]
Extras = Callable[[Store, datetime], Sequence[tuple[str, dict[str, Any]]]]
Feed = Callable[[Store, datetime], dict[str, Carta]]
FichaDe = Callable[[str], dict[str, Any] | None]


_QUE = {"imagen": "Imagen", "video": "Vídeo", "html": "HTML", "pdf": "PDF", "url": "Enlace"}


def b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode("ascii")


def desb64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _punto(clave: ec.EllipticCurvePublicKey) -> bytes:
    return clave.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


def cifrar(
    datos: bytes,
    p256dh: str,
    auth: str,
    *,
    efimera: ec.EllipticCurvePrivateKey | None = None,
    sal: bytes | None = None,
) -> bytes:
    """El cuerpo `aes128gcm` (RFC 8291) para la suscripción; `efimera` y `sal`, solo en pruebas."""
    ua_publica = desb64(p256dh)
    secreto_auth = desb64(auth)
    if len(ua_publica) != 65 or len(secreto_auth) != 16:
        raise ValueError(i18n.t("suscripción inválida: claves con longitud incorrecta"))
    privada = efimera or ec.generate_private_key(ec.SECP256R1())
    publica = _punto(privada.public_key())
    sal = sal or os.urandom(16)
    compartido = privada.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_publica)
    )
    ikm = HKDF(
        hashes.SHA256(), 32, secreto_auth, b"WebPush: info\x00" + ua_publica + publica
    ).derive(compartido)
    cek = HKDF(hashes.SHA256(), 16, sal, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, sal, b"Content-Encoding: nonce\x00").derive(ikm)
    registro = AESGCM(cek).encrypt(nonce, datos + b"\x02", None)  # \x02: último (y único) registro
    return sal + (4096).to_bytes(4, "big") + bytes([len(publica)]) + publica + registro


def _aud(endpoint: str) -> str:
    partes = urlsplit(endpoint)
    return f"{partes.scheme}://{partes.netloc}"


def autorizacion(
    privada: ec.EllipticCurvePrivateKey, endpoint: str, sub: str, *, ahora: float | None = None
) -> str:
    """Cabecera `Authorization` VAPID (RFC 8292): JWT ES256 firmado con la clave del núcleo."""
    cabecera = b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    exp = int((ahora if ahora is not None else time.time()) + 12 * 3600)
    cuerpo = b64(
        json.dumps({"aud": _aud(endpoint), "exp": exp, "sub": sub}, separators=(",", ":")).encode()
    )
    firmado = f"{cabecera}.{cuerpo}".encode()
    r, s = decode_dss_signature(privada.sign(firmado, ec.ECDSA(hashes.SHA256())))
    firma = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"vapid t={cabecera}.{cuerpo}.{b64(firma)}, k={b64(_punto(privada.public_key()))}"


def endpoint_valido(endpoint: Any) -> str:
    if not isinstance(endpoint, str) or len(endpoint) > 1000:
        raise ValueError(i18n.t("endpoint inválido"))
    partes = urlsplit(endpoint)
    host = (partes.hostname or "").lower()
    if partes.scheme != "https" or partes.port not in (None, 443) or partes.username:
        raise ValueError(i18n.t("endpoint inválido: solo https"))
    if not any(host == s or host.endswith("." + s) for s in SERVICIOS):
        raise ValueError(i18n.t("endpoint de un servicio de push desconocido: {0}").format(host))
    return endpoint


def _enviar_http(endpoint: str, cuerpo: bytes, cabeceras: dict[str, str]) -> int:
    peticion = urllib.request.Request(endpoint, data=cuerpo, headers=cabeceras, method="POST")
    try:
        with urllib.request.urlopen(peticion, timeout=10) as r:
            return int(r.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0


def _ahora_iso(ahora: datetime) -> str:
    return ahora.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def al_momento(it: dict[str, Any]) -> bool:
    """Si la tarjeta avisa al momento: solo lo que el editor del mazo da por prioritario
    (nivel 1, lo que bloquea). Lo de nivel 2 o 3 espera al resumen diario («Tu mazo de hoy»). Una
    tarjeta sin prioridad (sin editor, o que salió cruda por el tope de retención) avisa como
    siempre:    nunca se calla lo que no se sabe cuánto importa."""
    prioridad = it.get("prioridad")
    nivel = prioridad.get("nivel") if isinstance(prioridad, dict) else None
    if isinstance(nivel, int) and not isinstance(nivel, bool):
        return nivel <= 1
    return True


def _visible(it: dict[str, Any]) -> str:
    """El título de la carta: el del editor del Feed, si lo trae."""
    return str((it.get("redaccion") or {}).get("titulo") or it["title"])


def urgentes(store: Store, ahora: datetime, ficha_de: FichaDe | None = None) -> dict[str, str]:
    """Las cartas del Feed que avisan al momento (`al_momento`): su clave y lo que dice el aviso.

    Es lo que hay en el mazo: lo que el usuario aparta (descartar, más tarde) ya no sale aquí."""
    b = bandeja.items(store.foto(), None, ahora, ficha_de)
    out: dict[str, str] = {}
    for it in b["preguntas"]:
        if al_momento(it):
            out[it["key"]] = i18n.t("Pregunta para ti: {0}").format(_visible(it))
    for it in b["preguntas_chat"]:
        if not al_momento(it):
            continue
        if it.get("bloqueoPc"):
            out[it["key"]] = f"{BLOQUEO_PC}: {_visible(it)}"
        elif it.get("conImagen"):
            out[it["key"]] = i18n.t("Elige concepto: {0}").format(_visible(it))
        else:
            out[it["key"]] = i18n.t("Pregunta en «{0}»").format(_visible(it))
    for it in b["visuales_por_juzgar"]:
        out[it["key"]] = i18n.t("{0} por juzgar: {1}").format(
            i18n.t(_QUE.get(it["clase"], "Imagen")), it["titulo"] or it["title"]
        )
    return out


def cuantas(n: int) -> str:
    return (
        i18n.t("1 consulta en el Feed") if n == 1 else i18n.t("{0} consultas en el Feed").format(n)
    )


class Push:
    def __init__(
        self,
        ruta: Path,
        *,
        sub: str,
        prohibidas: Sequence[Path] = (),
        enviar: Enviar | None = None,
        extras: Extras | None = None,
        feed: Feed | None = None,
        ficha_de: FichaDe | None = None,
    ) -> None:
        real = ruta.expanduser().resolve()
        for p in prohibidas:
            base = Path(p).expanduser().resolve()
            if real == base or real.is_relative_to(base):
                raise ValueError(
                    i18n.t("las claves del push deben ir fuera de repos y datos: {0}").format(ruta)
                )
        self.ruta = ruta.expanduser()
        self.sub = sub
        self._enviar = enviar or _enviar_http
        self._candado = threading.Lock()
        self._intentos: dict[str, int] = {}  # por aviso suelto
        self._fallos = 0  # seguidos, del aviso del Feed
        self._fallo_at: datetime | None = None
        # Avisos de una vez de las extensiones: `(store, ahora)` → `[(clave, aviso)]`.
        self.extras = extras
        # Todo lo que enseña el Feed; sin él, lo del núcleo (sin lo que añaden las extensiones).
        self.feed: Feed = feed or (lambda s, a: avisos_feed.cartas(s, None, a, ficha_de))
        self.ficha_de = ficha_de
        self._feed_mirado: datetime | None = None
        self._urgentes: set[str] = set()  # las de entonces: si cambian, se mira ya
        self._total = 0  # cuántas cosas había en el Feed la última vez que se miró
        self._dicho: tuple[int, ...] | None = None  # lo último que se apuntó en el registro

    # --- almacén -------------------------------------------------------------------------------

    def _leer(self) -> dict[str, Any]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if not isinstance(datos, dict):
            raise ValueError(i18n.t("{0} no es un objeto JSON").format(self.ruta))
        return datos

    def _escribir(self, datos: dict[str, Any]) -> None:
        """Atómico y 0600 desde el primer byte: nunca hay un momento con la clave legible."""
        carpeta = self.ruta.parent
        carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        carpeta.chmod(0o700)
        tmp = carpeta / f".{self.ruta.name}.{uuid.uuid4().hex}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.ruta)
        finally:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()
        self.ruta.chmod(0o600)

    def _claves(self, datos: dict[str, Any]) -> ec.EllipticCurvePrivateKey:
        """La clave VAPID; si no hay, se crea y se guarda (una vez, para siempre: cambiarla invalida
        todas las suscripciones)."""
        guardada = datos.get("vapid")
        if isinstance(guardada, dict) and isinstance(guardada.get("privada"), str):
            numero = int.from_bytes(desb64(guardada["privada"]), "big")
            return ec.derive_private_key(numero, ec.SECP256R1())
        privada = ec.generate_private_key(ec.SECP256R1())
        valor = privada.private_numbers().private_value.to_bytes(32, "big")
        datos["vapid"] = {"privada": b64(valor), "publica": b64(_punto(privada.public_key()))}
        self._escribir(datos)
        return privada

    def clave_publica(self) -> str:
        """La clave que el navegador necesita para suscribirse (`applicationServerKey`)."""
        with self._candado:
            datos = self._leer()
            privada = self._claves(datos)
            return b64(_punto(privada.public_key()))

    # --- suscripciones -------------------------------------------------------------------------

    def suscribir(self, sub: Any, ahora: datetime) -> None:
        if not isinstance(sub, dict) or not isinstance(sub.get("keys"), dict):
            raise ValueError(i18n.t("suscripción inválida"))
        endpoint = endpoint_valido(sub.get("endpoint"))
        p256dh, auth = sub["keys"].get("p256dh"), sub["keys"].get("auth")
        if not isinstance(p256dh, str) or not isinstance(auth, str):
            raise ValueError(i18n.t("suscripción inválida: faltan las claves"))
        if len(p256dh) > CLAVE_MAX or len(auth) > CLAVE_MAX:
            raise ValueError(i18n.t("suscripción inválida: claves demasiado largas"))
        cifrar(b"", p256dh, auth)  # solo comprueba que las claves sirven; falla con ValueError
        with self._candado:
            datos = self._leer()
            subs = [s for s in datos.get("subs", []) if s.get("endpoint") != endpoint]
            if len(subs) >= SUSCRIPCIONES_MAX:
                raise ValueError("demasiados dispositivos suscritos")
            subs.append(
                {"endpoint": endpoint, "p256dh": p256dh, "auth": auth, "desde": _ahora_iso(ahora)}
            )
            datos["subs"] = subs
            self._claves(datos)
            self._escribir(datos)
        log.info(i18n.t("avisos: alta en %s; dispositivos: %s"), _aud(endpoint), len(subs))

    def baja(self, endpoint: Any) -> bool:
        with self._candado:
            datos = self._leer()
            subs = datos.get("subs", [])
            quedan = [s for s in subs if s.get("endpoint") != endpoint]
            if len(quedan) == len(subs):
                return False
            datos["subs"] = quedan
            self._escribir(datos)
        log.info(i18n.t("avisos: baja; dispositivos: %s"), len(quedan))
        return True

    def n_suscripciones(self) -> int:
        with self._candado:
            return len(self._leer().get("subs", []))

    # --- envío ---------------------------------------------------------------------------------

    def _empujar(self, privada: ec.EllipticCurvePrivateKey, s: dict[str, Any], carga: bytes) -> int:
        cabeceras = {
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(TTL_S),
            "Urgency": "high",
            "Authorization": autorizacion(privada, s["endpoint"], self.sub),
        }
        return self._enviar(s["endpoint"], cifrar(carga, s["p256dh"], s["auth"]), cabeceras)

    def avisar(self, aviso: dict[str, Any]) -> dict[str, int]:
        """Un aviso suelto, que no es una carta del Feed (el respaldo falla, un plugin). Ocupa el
        sitio del único aviso, así que dice también cuántas consultas hay."""
        cola = f" · {cuantas(self._total)}" if self._total else ""
        cuerpo = str(aviso.get("body", ""))[: CUERPO_MAX - len(cola)] + cola
        return self._mandar({**aviso, "body": cuerpo.removeprefix(" · "), "suelto": True})

    def _mandar(self, aviso: dict[str, Any]) -> dict[str, int]:
        """Manda el aviso a todos los móviles suscritos. Quita los que el servicio da por muertos
        (404 y 410: el usuario desinstaló la PWA o quitó el permiso). Devuelve cuántos llegaron,
        cuántos fallaron por algo pasajero y cuántos se quitaron."""
        carga = json.dumps(
            {**aviso, "tag": TAG, "body": str(aviso.get("body", ""))[:CUERPO_MAX]},
            ensure_ascii=False,
        ).encode()
        with self._candado:
            datos = self._leer()
            subs = list(datos.get("subs", []))
            privada = self._claves(datos) if subs else None
        cuenta = {"enviados": 0, "fallos": 0, "quitados": 0}
        muertos: set[str] = set()
        for s in subs:
            assert privada is not None
            codigo = self._empujar(privada, s, carga)
            # Todo envío deja rastro (solo el servicio, no la dirección del móvil): sin él no se
            # sabe si no sale nada, si llega o si el móvil se dio de baja.
            nivel = logging.INFO if 200 <= codigo < 300 else logging.WARNING
            log.log(nivel, i18n.t("push a %s: código %s"), _aud(s["endpoint"]), codigo)
            if 200 <= codigo < 300:
                cuenta["enviados"] += 1
            elif codigo in (404, 410):
                muertos.add(s["endpoint"])
            else:
                cuenta["fallos"] += 1
        if muertos:
            with self._candado:
                datos = self._leer()
                datos["subs"] = [s for s in datos.get("subs", []) if s["endpoint"] not in muertos]
                self._escribir(datos)
            cuenta["quitados"] = len(muertos)
        return cuenta

    def probar(self) -> dict[str, int]:
        return self.avisar(
            {
                "title": i18n.t("Avisos activados"),
                "body": i18n.t("Te avisaré aquí cuando el equipo te necesite."),
            }
        )

    # --- el bucle ------------------------------------------------------------------------------

    def revisar(self, store: Store, ahora: datetime) -> list[str]:
        """Un sondeo: pone al día el aviso del Feed y manda los sueltos. Devuelve lo que ha sonado.

        La primera vez (o al volver a haber un móvil suscrito) solo se anota lo que ya había: no se
        avisa de un montón de preguntas viejas al activar."""
        with self._candado:
            datos = self._leer()
        estado = datos.get("feed")
        if not datos.get("subs"):
            if self._dicho != (0,):
                self._dicho = (0,)
                log.info(i18n.t("avisos: sin dispositivos dados de alta, no se envía nada"))
            if estado is not None:
                self._guardar_feed(None)
            self._total = 0  # al volver a encenderlos no se dice un número viejo
            # Sin móviles, lo que se va del Feed («Más tarde») deja de estar visto igualmente.
            if feed_visto.leer(store) and self._toca_mirar(ahora):
                self._feed_mirado = ahora
                feed_visto.apuntar(store, [], self.feed(store, ahora))
            return []
        extras = list(self.extras(store, ahora)) if self.extras else []
        # Un recordatorio también es una carta: suena al momento, con el aviso de todas.
        al_momento = {str(a["mazo"]): str(a.get("title") or "") for _, a in extras if a.get("mazo")}
        al_momento |= urgentes(store, ahora, self.ficha_de)
        hechos = set(datos.get("extras") or [])
        if (
            self._toca_mirar(ahora)
            or al_momento.keys() != self._urgentes
            or any(k not in hechos and not a.get("mazo") for k, a in extras)
        ):
            self._feed_mirado = ahora
            try:
                cartas = self.feed(store, ahora)
                # La web no basta: manda lo suyo antes de que el PC sepa del «Más tarde».
                visto = set(feed_visto.apuntar(store, [], cartas))
            except Exception:  # una extensión rota no calla las preguntas del núcleo
                log.exception(i18n.t("sondeo de avisos push"))
                # Las de extensiones ya vistas se dan por presentes: al recuperarse no son nuevas.
                vistas = (str(k) for k in (estado or {}).get("vistas") or [])
                cartas = {k: Carta("") for k in vistas if not k.startswith(DEL_NUCLEO)}
                cartas |= avisos_feed.cartas(store, None, ahora, self.ficha_de)
                visto = set(feed_visto.leer(store))  # sin olvidar nada: la lista está incompleta
            self._total = sum(c.n for k, c in cartas.items() if k not in visto)
            self._urgentes = set(al_momento)
            sin_ver = len(cartas.keys() - visto)
            dicho = (len(datos["subs"]), len(cartas), sin_ver)
            if dicho != self._dicho:  # solo al cambiar: el sondeo es cada pocos segundos
                self._dicho = dicho
                log.info(i18n.t("avisos: dispositivos: %s, en el Feed: %s, sin ver: %s"), *dicho)
            avisados = self._revisar_feed(cartas, visto, al_momento, estado, ahora)
            sueltos = [(k, a) for k, a in extras if str(a.get("mazo") or "") not in cartas]
            return [*avisados, *self._revisar_sueltos(sueltos)]  # después: ocupan su sitio
        return []

    def _toca_mirar(self, ahora: datetime) -> bool:
        antes = self._feed_mirado
        return antes is None or not 0 <= (ahora - antes).total_seconds() < FEED_CADA_S

    def _revisar_feed(
        self,
        cartas: dict[str, Carta],
        visto: set[str],
        al_momento: dict[str, str],
        estado: Any,
        ahora: datetime,
    ) -> list[str]:
        """«3 consultas en el Feed». Suena con lo nuevo; si solo se ha contestado o visto, el
        número baja sin sonar y, sin nada pendiente, el aviso se quita. Lo que aún no toca (de
        noche, o hace poco del último) no se da por visto: entra en el siguiente."""
        if not isinstance(estado, dict):
            self._guardar_feed({"vistas": list(cartas), "n": 0, "at": None})
            return []
        vistas = [k for k in estado.get("vistas") or [] if k in cartas]
        puesto = int(estado.get("n") or 0)  # lo que dice el aviso que hay en el móvil
        sin_ver = {k: c for k, c in cartas.items() if k not in visto}
        nuevas = [k for k in sin_ver if k not in vistas]
        suenan = [k for k in nuevas if k in al_momento]
        if not suenan and self._toca_feed(estado.get("at"), ahora):
            suenan = nuevas
        # El aviso ya no dice la verdad: hay menos, o se contestó o vio la que nombra. De noche no
        # se toca hasta que no queda nada.
        dicha = estado.get("dicha")
        cambia = self._total < puesto or bool(puesto and dicha and dicha not in sin_ver)
        baja = cambia and (not self._total or self._de_dia(ahora))
        siguiente = {**estado, "vistas": vistas, "n": puesto}
        if not (suenan or baja):
            self._fallos = 0  # nada que mandar: un corte de antes ya no cuenta
        if self._frenado(ahora) or not (suenan or baja):
            self._guardar_feed(siguiente)
            return []
        ultima = max(suenan or sin_ver, key=lambda k: cartas[k].since, default="")
        titulo = cuantas(self._total) if self._total else i18n.t("Nada pendiente en el Feed")
        aviso: dict[str, Any] = {
            "title": titulo,
            "body": al_momento.get(ultima) or (cartas[ultima].titulo if ultima else ""),
            "mazo": ultima if self._total == 1 else "",  # con varias, abre el Feed
            "n": self._total,
        }
        cuenta = self._mandar(aviso if suenan else {**aviso, "mudo": True})
        if not cuenta["enviados"]:
            if cuenta["fallos"]:
                self._fallos, self._fallo_at = self._fallos + 1, ahora
                self._feed_mirado = None  # el siguiente sondeo lo reintenta
            self._guardar_feed(siguiente)  # sin darlas por vistas: se reintenta
            return []
        self._fallos = 0
        if suenan:
            siguiente = {"vistas": list(cartas), "at": _ahora_iso(ahora)}
        self._guardar_feed({**siguiente, "n": self._total, "dicha": ultima})
        return [titulo] if suenan else []

    def _frenado(self, ahora: datetime) -> bool:
        """Tras `INTENTOS_MAX` fallos seguidos se espera cada vez más: 1, 2, 4 y 5 minutos."""
        if self._fallos < INTENTOS_MAX or self._fallo_at is None:
            return False
        espera = min(60 << min(self._fallos - INTENTOS_MAX, 9), FRENO_MAX_S)
        return 0 <= (ahora - self._fallo_at).total_seconds() < espera

    def feed_mirado(self) -> None:
        """La persona acaba de ver el Feed: el próximo sondeo baja o quita sus avisos."""
        self._feed_mirado = None

    @staticmethod
    def _de_dia(ahora: datetime) -> bool:
        return FEED_DESDE_H <= ahora.astimezone().hour < FEED_HASTA_H

    @classmethod
    def _toca_feed(cls, ultimo: Any, ahora: datetime) -> bool:
        if not cls._de_dia(ahora):
            return False
        try:
            hace = ahora - datetime.fromisoformat(str(ultimo).replace("Z", "+00:00"))
        except ValueError:  # aún no salió ninguno
            return True
        return not 0 <= hace.total_seconds() < FEED_ESPERA_S

    def _guardar_feed(self, estado: dict[str, Any] | None) -> None:
        with self._candado:
            datos = self._leer()
            if datos.get("feed") == estado:
                return
            for vieja in ("avisadas", "avisados", "cerradas", "racha"):  # de un aviso por carta
                datos.pop(vieja, None)
            datos["feed"] = estado
            self._escribir(datos)

    def _revisar_sueltos(self, avisos: Sequence[tuple[str, dict[str, Any]]]) -> list[str]:
        """Los avisos de una vez de las extensiones (`Push.extras`) que no son una carta del Feed:
        cada uno trae su clave y se manda una sola vez por clave. Un fallo pasajero del servicio se
        reintenta `INTENTOS_MAX` veces y después se da por hecho. Devuelve los títulos avisados."""
        with self._candado:
            hechos = list(self._leer().get("extras") or [])
        pendientes = [(k, a) for k, a in avisos if k not in hechos]
        if not pendientes:
            return []
        avisados: list[str] = []
        for clave, aviso in pendientes:
            cuenta = self.avisar(aviso)
            if cuenta["enviados"] == 0 and cuenta["fallos"] > 0:
                self._intentos[clave] = self._intentos.get(clave, 0) + 1
                if self._intentos[clave] < INTENTOS_MAX:
                    continue  # el siguiente sondeo lo reintenta
            self._intentos.pop(clave, None)
            hechos.append(clave)
            if cuenta["enviados"]:
                avisados.append(str(aviso.get("title", "")))
        with self._candado:
            datos = self._leer()
            datos["extras"] = hechos[-EXTRAS_GUARDADOS:]
            self._escribir(datos)
        return avisados


async def bucle(push: Push, store: Store, *, cada: float = INTERVALO_S) -> None:
    """Sondea hasta que lo cancelan. Un fallo no lo mata: el siguiente sondeo lo reintenta."""
    while True:
        tope = time.monotonic() + DICTADO_MAX_S
        while voz_prioridad.activa() and time.monotonic() < tope:
            await asyncio.sleep(1)
        try:
            await asyncio.to_thread(push.revisar, store, datetime.now(UTC))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception(i18n.t("sondeo de avisos push"))
        await asyncio.sleep(cada)
