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

from bandeja import bandeja, feed_visto, i18n, voz_prioridad
from bandeja.avisos_feed import Carta
from bandeja.bloqueo_pc import NOMBRE as BLOQUEO_PC
from bandeja.store import Store

log = logging.getLogger("bandeja.webpush")

NOMBRE = "webpush.json"
DICTADO_MAX_S = 15  # lo que un sondeo espera a que acabe un dictado
INTERVALO_S = 10  # la meta es «menos de 30 s»: un sondeo cada 10 s lo cumple de sobra
_CLAVE_CIERRE = "\0cierre"  # clave de `_intentos` del cierre de avisos (no choca con una carta)
INTENTOS_MAX = 3  # reintentos de un aviso que no llegó a ningún móvil por un fallo pasajero
SUSCRIPCIONES_MAX = 10  # el usuario tiene un par de móviles y navegadores; más es un abuso
TTL_S = 3600  # un aviso que el servicio no pudo entregar en una hora ya no sirve
CUERPO_MAX = 180
# El mismo para todos: un aviso nuevo sustituye al anterior en el móvil.
TAG = "bandeja-mazo"
RACHA_S = 120  # avisos seguidos (menos de 2 min entre uno y otro) se agrupan en uno
# «Tienes 3 cosas nuevas en el Feed»: lo que no es urgente se junta en un aviso. Se mira cada
# minuto, sale como mucho cada media hora y solo si hay algo nuevo; de noche espera a las 8 (hora
# del equipo).
TAG_FEED = "sb-feed"
FEED_CADA_S = 60
FEED_ESPERA_S = 30 * 60
FEED_DESDE_H, FEED_HASTA_H = 8, 23
FEED_CLAVES = 40  # las claves viajan en el aviso, que no puede pasar de 4 KB
EXTRAS_GUARDADOS = 60  # claves de avisos de extensión que se recuerdan (las más recientes)
CLAVE_MAX = 600
# Lo que ya no espera al usuario se cierra en su móvil: `tag` del push silencioso que se
# lo dice al service worker, y cuántas tarjetas avisadas se recuerdan para saber cuándo cerrarlas.
TAG_CIERRE = "sb-cierre"
AVISADOS_GUARDADOS = 60
CERRADAS_GUARDADAS = 60  # cartas ya cerradas que se recuerdan para cerrar un agrupado entero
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


def _visible(it: dict[str, Any], titulo: Any, texto: Any) -> tuple[str, str]:
    """Lo que dice la notificación: la redacción del editor del Feed, si la tarjeta la trae."""
    r = it.get("redaccion") or {}
    pasos = r.get("pasos") or [{}]
    return str(r.get("titulo") or titulo), str(pasos[0].get("pregunta") or texto or "")


def avisos_pendientes(
    store: Store, ahora: datetime, ficha_de: FichaDe | None = None
) -> dict[str, dict[str, Any]]:
    """Lo que espera al usuario ahora, con la clave de cada aviso y lo que dice la notificación.

    Mismas claves y mismos textos que `notificar` de `web/app.js`: una pregunta de tarea cambia de
    clave si cambia su texto; una de conversación, si es otra herramienta de Claude. Es lo que
    hay en el mazo: lo que el usuario aparta (descartar, más tarde) ya no sale aquí.
    `mazo` es la clave de la tarjeta, para abrir el mazo en ella al tocar el aviso. Solo avisa al
    momento lo prioritario (`al_momento`); el resto va en el resumen diario de la extensión."""
    b = bandeja.items(store.foto(), None, ahora, ficha_de)
    out: dict[str, dict[str, Any]] = {}
    for it in b["preguntas"]:
        if not al_momento(it):
            continue
        titulo, texto = _visible(it, it["title"], it.get("text"))
        out[f"t:{it['id']}|{it.get('text') or ''}"] = {
            "title": i18n.t("Pregunta para ti: {0}").format(titulo),
            "body": texto,
            "tag": TAG,
            "tarea": it["id"],
            "mazo": it["key"],
            "imagen": False,
        }
    for it in b["preguntas_chat"]:
        if not al_momento(it):
            continue
        primera = (it.get("questions") or [{}])[0]
        con_imagen = bool(it.get("conImagen"))
        visible, texto = _visible(it, it["title"], primera.get("question"))
        if it.get("bloqueoPc"):
            titulo = f"{BLOQUEO_PC}: {visible}"
        elif con_imagen:
            titulo = i18n.t("Elige concepto: {0}").format(visible)
        else:
            titulo = i18n.t("Pregunta en «{0}»").format(visible)
        out[f"c:{it['id']}"] = {
            "title": titulo,
            "body": texto,
            "tag": TAG,
            "sesion": it["session"],
            "mazo": it["key"],
            "imagen": con_imagen,
        }
    for it in b["visuales_por_juzgar"]:
        out[f"v:{it['id']}"] = {
            "title": i18n.t("{0} por juzgar: {1}").format(
                i18n.t(_QUE.get(it["clase"], "Imagen")), it["titulo"] or it["title"]
            ),
            "body": str(it.get("nota") or i18n.t("En «{0}»").format(it["title"])),
            "tag": TAG,
            "mazo": it["key"],
            "imagen": False,
        }
    return out


def _aviso_agrupado(titulos: list[str], total: int) -> dict[str, Any]:
    """«3 cosas nuevas por decidir», con los títulos de lo último de cuerpo; abre el mazo."""
    return {
        "title": i18n.t("{0} cosas nuevas por decidir").format(total),
        "body": " · ".join(titulos),
        "tag": TAG,
        "mazo": "",
    }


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
        self._intentos: dict[str, int] = {}
        # Avisos de una vez de las extensiones: `(store, ahora)` → `[(clave, aviso)]`.
        self.extras = extras
        # Todo lo que enseña el Feed (`avisos_feed.cartas`); sin él, ni aviso del Feed ni número.
        self.feed = feed
        self.ficha_de = ficha_de
        self._feed_mirado: datetime | None = None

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

    def baja(self, endpoint: Any) -> bool:
        with self._candado:
            datos = self._leer()
            subs = datos.get("subs", [])
            quedan = [s for s in subs if s.get("endpoint") != endpoint]
            if len(quedan) == len(subs):
                return False
            datos["subs"] = quedan
            self._escribir(datos)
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
        """Manda el aviso a todos los móviles suscritos. Quita los que el servicio da por muertos
        (404 y 410: el usuario desinstaló la PWA o quitó el permiso). Devuelve cuántos llegaron,
        cuántos fallaron por algo pasajero y cuántos se quitaron."""
        carga = json.dumps(
            {**aviso, "body": str(aviso.get("body", ""))[:CUERPO_MAX]}, ensure_ascii=False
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
            if 200 <= codigo < 300:
                cuenta["enviados"] += 1
            elif codigo in (404, 410):
                muertos.add(s["endpoint"])
            else:
                cuenta["fallos"] += 1
                log.warning(i18n.t("push a %s: código %s"), _aud(s["endpoint"]), codigo)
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
                "tag": "sb-prueba",
            }
        )

    # --- el bucle ------------------------------------------------------------------------------

    def revisar(self, store: Store, ahora: datetime) -> list[str]:
        """Un sondeo: avisa de lo que esperaba y no estaba avisado. Devuelve los títulos avisados.

        La primera vez (sin lista de avisadas) solo se anota lo que ya había: no se avisa de un
        montón de preguntas viejas al activar. Lo que desaparece (el usuario contestó) sale de la
        lista, así que si vuelve a esperar, vuelve a avisar."""
        avisados = self._revisar_preguntas(store, ahora)
        avisados.extend(self.revisar_extras(store, ahora))
        avisados.extend(self.revisar_feed(store, ahora))
        return avisados

    def _con_numero(self, aviso: dict[str, Any], store: Store, ahora: datetime) -> dict[str, Any]:
        """El aviso con cuántas cosas del Feed no ha visto (`n`): el número del icono de la app."""
        if self.feed is None:
            return aviso
        try:
            visto = set(feed_visto.leer(store))
            n = sum(c.n for k, c in self.feed(store, ahora).items() if k not in visto)
            return {**aviso, "n": n}
        except Exception:  # sin número, pero el aviso sale
            log.exception(i18n.t("sondeo de avisos push"))
            return aviso

    def revisar_feed(self, store: Store, ahora: datetime) -> list[str]:
        """«Tienes 3 cosas nuevas en el Feed»: un aviso para lo que llega sin aviso propio.

        Cuenta lo que la persona no ha visto (`feed_visto`), no todo lo que hay. La primera vez solo
        se anota lo que ya había. Lo que no sale todavía (de noche, o hace poco del último) no se da
        por avisado: entra en el siguiente. Cuando ya vio o contestó todas las avisadas, el aviso se
        cierra en sus dispositivos."""
        if self.feed is None:
            return []
        if self._feed_mirado and 0 <= (ahora - self._feed_mirado).total_seconds() < FEED_CADA_S:
            return []
        moviles = self.n_suscripciones()
        if not moviles and not feed_visto.leer(store):
            return []
        self._feed_mirado = ahora
        cartas = self.feed(store, ahora)
        # Lo que ya no está en el Feed deja de estar visto: si vuelve («Más tarde»), avisa y cuenta.
        # La web no basta: manda lo suyo antes de que el PC sepa que la persona lo aplazó.
        feed_visto.apuntar(store, [], cartas)
        if not moviles:
            return []
        with self._candado:
            estado = self._leer().get("feed")
        if not isinstance(estado, dict):
            self._guardar_feed({"vistas": list(cartas), "avisadas": [], "at": None})
            return []
        vistas = [k for k in estado.get("vistas") or [] if k in cartas]
        avisadas = [str(k) for k in estado.get("avisadas") or []]
        nuevo = {**estado, "vistas": vistas}
        visto = set(feed_visto.leer(store))
        sin_ver = {k: c for k, c in cartas.items() if k not in visto}
        total = sum(c.n for c in sin_ver.values())
        if avisadas and not any(k in sin_ver for k in avisadas):
            cierre: dict[str, Any] = {"title": "Scroll Builder", "body": "", "tag": TAG_CIERRE}
            cierre["cierra"] = avisadas[:FEED_CLAVES]  # las que llevaba el aviso
            self.avisar({**cierre, "n": total})
            nuevo["avisadas"] = []  # si no llegó, el siguiente aviso lo sustituye
        # Lo urgente y los recordatorios ya avisan por su cuenta: no suenan dos veces.
        propias = {
            str(a.get("mazo")) for a in avisos_pendientes(store, ahora, self.ficha_de).values()
        }
        propias |= {
            str(a.get("mazo")) for _, a in (self.extras(store, ahora) if self.extras else [])
        }
        nuevo["vistas"] = [*vistas, *(k for k in cartas if k in propias and k not in vistas)]
        nuevas = [k for k in sin_ver if k not in nuevo["vistas"]]
        if not nuevas or not self._toca_feed(estado.get("at"), ahora):
            self._guardar_feed(nuevo)
            return []
        titulo = (
            i18n.t("Tienes 1 cosa nueva en el Feed")
            if total == 1
            else i18n.t("Tienes {0} cosas nuevas en el Feed").format(total)
        )
        cuenta = self.avisar(
            {
                "title": titulo,
                "body": " · ".join(cartas[k].titulo for k in nuevas if cartas[k].titulo),
                "tag": TAG_FEED,
                "mazo": nuevas[0] if total == 1 else "",
                "claves": list(sin_ver)[:FEED_CLAVES],
                "n": total,
            }
        )
        if not cuenta["enviados"]:
            # Sin darlas por vistas: se reintenta pasada la espera, no en cada sondeo.
            self._guardar_feed({**nuevo, "at": _ahora_iso(ahora)})
            return []
        estado = {"vistas": list(cartas), "avisadas": list(sin_ver), "at": _ahora_iso(ahora)}
        self._guardar_feed(estado)
        return [titulo]

    def feed_mirado(self) -> None:
        """La persona acaba de ver el Feed: el próximo sondeo cierra sus avisos, sin esperar."""
        self._feed_mirado = None

    @staticmethod
    def _toca_feed(ultimo: Any, ahora: datetime) -> bool:
        if not FEED_DESDE_H <= ahora.astimezone().hour < FEED_HASTA_H:
            return False
        try:
            hace = ahora - datetime.fromisoformat(str(ultimo).replace("Z", "+00:00"))
        except ValueError:  # aún no salió ninguno
            return True
        return not 0 <= hace.total_seconds() < FEED_ESPERA_S

    def _guardar_feed(self, estado: dict[str, Any]) -> None:
        with self._candado:
            datos = self._leer()
            if datos.get("feed") == estado:
                return
            datos["feed"] = estado
            self._escribir(datos)

    def revisar_extras(self, store: Store, ahora: datetime) -> list[str]:
        """Los avisos de una vez que dan las extensiones (`Push.extras`, p. ej. el aviso diario de
        un mazo de valoración): cada uno trae su clave y se manda una sola vez por clave. Sin
        móviles suscritos no se anotan: avisarán cuando haya uno. Un fallo pasajero del servicio se
        reintenta `INTENTOS_MAX` veces y después se da por hecho. Devuelve los títulos avisados."""
        if self.extras is None:
            return []
        with self._candado:
            hechos = list(self._leer().get("extras") or [])
        pendientes = [(k, a) for k, a in self.extras(store, ahora) if k not in hechos]
        if not pendientes or not self.n_suscripciones():
            return []
        avisados: list[str] = []
        visto = set(feed_visto.leer(store))
        en_feed: list[str] = []  # sus tarjetas: el aviso se cierra al verlas, como el del Feed
        for clave, aviso in pendientes:
            if aviso.get("mazo") and aviso["mazo"] in visto:  # ya la tuvo delante
                hechos.append(clave)
                continue
            cuenta = self.avisar(self._con_numero(aviso, store, ahora))
            if cuenta["enviados"] == 0 and cuenta["fallos"] > 0:
                self._intentos[clave] = self._intentos.get(clave, 0) + 1
                if self._intentos[clave] < INTENTOS_MAX:
                    continue  # el siguiente sondeo lo reintenta
            self._intentos.pop(clave, None)
            hechos.append(clave)
            if cuenta["enviados"]:
                avisados.append(str(aviso.get("title", "")))
                if aviso.get("mazo"):
                    en_feed.append(str(aviso["mazo"]))
        # Solo las que están en el Feed: a otra, el sondeo le cerraría el aviso al momento.
        if en_feed:
            try:
                cartas = self.feed(store, ahora) if self.feed else {}
            except Exception:  # ya se mandaron: hay que apuntarlos igual, o sonarían en cada sondeo
                log.exception(i18n.t("sondeo de avisos push"))
                cartas = {}
            en_feed = [k for k in en_feed if k in cartas]
        with self._candado:
            datos = self._leer()
            if en_feed and isinstance(datos.get("feed"), dict):
                previas = datos["feed"].get("avisadas") or []
                datos["feed"]["avisadas"] = list(dict.fromkeys([*previas, *en_feed]))
            datos["extras"] = hechos[-EXTRAS_GUARDADOS:]
            self._escribir(datos)
        return avisados

    def _recordar_avisados(self, nuevos: dict[str, str]) -> None:
        """Las tarjetas de las que sí se avisó (clave del aviso → clave de la tarjeta): cuando dejen
        de esperar al usuario, se cierra su aviso en el móvil."""
        if not nuevos:
            return
        with self._candado:
            datos = self._leer()
            avisados = {**(datos.get("avisados") or {}), **nuevos}
            datos["avisados"] = dict(list(avisados.items())[-AVISADOS_GUARDADOS:])
            # Una tarjeta que vuelve a avisarse ya no cuenta como cerrada (su aviso nuevo seguiría
            # cerrándose con un cierre ajeno).
            datos["cerradas"] = [c for c in datos.get("cerradas") or [] if c not in nuevos.values()]
            self._escribir(datos)

    def _cerrar_avisos(
        self, pendientes: dict[str, dict[str, Any]], store: Store, ahora: datetime
    ) -> None:
        """Las tarjetas avisadas que ya no esperan (contestadas, retiradas por el editor, vencidas o
        apartadas), o que la persona ya vio en el Feed, dejan su aviso en la pantalla del móvil: un
        push que el service worker usa para cerrarlas. Sin móviles suscritos no hay nada que
        cerrar. Un fallo del servicio se reintenta `INTENTOS_MAX` veces; después se da por hecho."""
        with self._candado:
            datos = self._leer()
            avisados = {str(k): str(v) for k, v in (datos.get("avisados") or {}).items()}
            cerradas = [str(c) for c in datos.get("cerradas") or []]
        visto = set(feed_visto.leer(store))
        idas = {k: v for k, v in avisados.items() if k not in pendientes or v in visto}
        if not idas:
            return
        # Una pregunta con otro texto cambia de clave de aviso pero sigue esperando: no se cierra.
        siguen = {str(p.get("mazo")) for p in pendientes.values() if p.get("mazo")} - visto
        cierran = sorted({v for v in idas.values() if v not in siguen})
        # Un aviso agrupado [A, B] solo se cierra si el mismo push trae todas sus claves: si B se
        # fue en un sondeo anterior, al irse A se repiten las ya cerradas (las que no esperan).
        previas = [c for c in cerradas if c not in siguen and c not in cierran]
        if cierran and self.n_suscripciones():
            cierre = {
                "title": "Scroll Builder",
                "body": "",
                "tag": TAG_CIERRE,
                "cierra": [*previas, *cierran],
            }
            cuenta = self.avisar(self._con_numero(cierre, store, ahora))
            if cuenta["enviados"] == 0 and cuenta["fallos"] > 0:
                self._intentos[_CLAVE_CIERRE] = self._intentos.get(_CLAVE_CIERRE, 0) + 1
                if self._intentos[_CLAVE_CIERRE] < INTENTOS_MAX:
                    return  # el siguiente sondeo lo reintenta
            self._intentos.pop(_CLAVE_CIERRE, None)
        with self._candado:
            datos = self._leer()
            datos["avisados"] = {k: v for k, v in avisados.items() if k not in idas}
            datos["cerradas"] = [*previas, *cierran][-CERRADAS_GUARDADAS:]
            self._escribir(datos)

    def _revisar_preguntas(self, store: Store, ahora: datetime) -> list[str]:
        pendientes = avisos_pendientes(store, ahora, self.ficha_de)
        self._cerrar_avisos(pendientes, store, ahora)
        with self._candado:
            datos = self._leer()
        anteriores = datos.get("avisadas")
        if anteriores is None:
            self._guardar_avisadas(list(pendientes))
            return []
        visto = set(feed_visto.leer(store))  # lo que ya tuvo delante en el Feed no suena
        nuevas = [
            k for k in pendientes if k not in anteriores and pendientes[k].get("mazo") not in visto
        ]
        orden = sorted(nuevas, key=lambda k: not pendientes[k].get("imagen"))  # conceptos primero
        hechas = [k for k in pendientes if k in anteriores or pendientes[k].get("mazo") in visto]
        if not orden:
            self._guardar_avisadas(hechas)
            return []
        if (
            not self.n_suscripciones()
        ):  # sin móviles no se acumula: al suscribirse no llega lo de antes
            self._guardar_avisadas(hechas + orden)
            return []
        # Lo nuevo de este sondeo, y lo de hace un momento, sale como un solo aviso.
        previos, claves_previas = self._racha(datos, ahora, visto)
        total = previos + len(orden)
        titulos = [pendientes[k]["title"] for k in orden]
        aviso = _aviso_agrupado(titulos, total) if total > 1 else pendientes[orden[0]]
        claves = [str(pendientes[k]["mazo"]) for k in orden if pendientes[k].get("mazo")]
        todas = [*claves_previas, *(c for c in claves if c not in claves_previas)]
        if total > 1 and todas:  # el agrupado cubre también la racha anterior (sustituye su aviso)
            aviso = {**aviso, "claves": todas}
        cuenta = self.avisar(self._con_numero(aviso, store, ahora))
        if cuenta["enviados"] == 0 and cuenta["fallos"] > 0:
            intento = max(self._intentos.get(k, 0) for k in orden) + 1
            if intento < INTENTOS_MAX:
                for k in orden:
                    self._intentos[k] = intento
                self._guardar_avisadas(hechas)
                return []  # sin anotarlas: el siguiente sondeo lo reintenta
        for k in orden:
            self._intentos.pop(k, None)
        self._guardar_avisadas(hechas + orden)
        if cuenta["enviados"]:
            self._guardar_racha(total, ahora, todas)
            self._recordar_avisados(
                {k: str(pendientes[k]["mazo"]) for k in orden if pendientes[k].get("mazo")}
            )
            return titulos
        return []

    @staticmethod
    def _racha(datos: dict[str, Any], ahora: datetime, visto: set[str]) -> tuple[int, list[str]]:
        """Cuántas cosas se avisaron hace menos de `RACHA_S` y siguen sin ver, y sus claves."""
        racha = datos.get("racha")
        if not isinstance(racha, dict):
            return 0, []
        try:
            hace = ahora - datetime.fromisoformat(str(racha.get("at")).replace("Z", "+00:00"))
        except ValueError:
            return 0, []
        n = racha.get("n")
        if not (isinstance(n, int) and 0 <= hace.total_seconds() < RACHA_S):
            return 0, []
        claves = racha.get("claves")
        todas = [str(c) for c in claves] if isinstance(claves, list) else []
        quedan = [c for c in todas if c not in visto]
        return max(0, n - (len(todas) - len(quedan))), quedan

    def _guardar_racha(self, n: int, ahora: datetime, claves: list[str]) -> None:
        with self._candado:
            datos = self._leer()
            datos["racha"] = {"at": _ahora_iso(ahora), "n": n, "claves": claves}
            self._escribir(datos)

    def _guardar_avisadas(self, claves: list[str]) -> None:
        with self._candado:
            datos = self._leer()
            if datos.get("avisadas") == claves:
                return
            datos["avisadas"] = claves
            self._escribir(datos)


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
