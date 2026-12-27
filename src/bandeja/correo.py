"""Gmail por contraseña de aplicación (IMAP para leer, SMTP para enviar) y envíos por confirmar.

El usuario crea en su cuenta de Google una «contraseña de aplicación» (sin Google Cloud) y la
pega en Integraciones > Gmail junto con su correo. Con ella:

- Leer (`buscar`, `leer`): IMAP en modo solo lectura (`EXAMINE` y `BODY.PEEK`): no marca nada como
  leído ni cambia nada en el buzón. Se busca con la sintaxis de Gmail (`X-GM-RAW`) en «Todos».
- Enviar: **nunca lo hace una sesión**. `correo_enviar` solo deja un borrador en `Pendientes`;
  lo manda el usuario con el botón «Enviar» de la vista (ruta con sesión y CSRF, y solo lo que vio:
  lleva la huella del texto). Un correo leído puede traer instrucciones escondidas: por las
  herramientas y por la web, sin ese botón no sale nada. Límite: una sesión que ejecute código
  podría llegar a la contraseña (la denegación de rutas es de mejor esfuerzo, como el resto de
  claves); el aislamiento real queda pendiente.

Los borradores viven en una carpeta junto al JSON de integraciones (0700/0600, fuera de los repos)
y caducan a los 7 días.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import imaplib
import json
import os
import re
import smtplib
import uuid
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from bandeja import i18n

IMAP_HOST = "imap.gmail.com"
SMTP_HOST = "smtp.gmail.com"
TIMEOUT_S = 20
BUSCAR_MAX = 20
TEXTO_MAX = 20_000  # caracteres de un correo que se dan al modelo
ASUNTO_MAX = 300
CUERPO_ENVIO_MAX = 50_000
DESTINATARIOS_MAX = 10
PENDIENTES_MAX = 10
CADUCA = timedelta(days=7)
CARPETA_PENDIENTES = "correo-pendientes"
HUERFANO_S = 300


class ErrorCorreo(ValueError):
    """Gmail dijo que no (o no se le pudo preguntar): el texto va a la web o al modelo."""


def _texto_error(exc: BaseException) -> str:
    if isinstance(exc, imaplib.IMAP4.error | smtplib.SMTPAuthenticationError):
        return i18n.t(
            "Google rechazó el correo o la contraseña de aplicación: comprueba que es una "
            "contraseña de aplicación (16 letras) y que la verificación en dos pasos sigue activa"
        )
    if isinstance(exc, smtplib.SMTPException):
        return i18n.t("Google no aceptó el envío ({0})").format(str(exc)[:120])
    return i18n.t("no se pudo hablar con Gmail (sin red o tarda demasiado)")


@contextlib.contextmanager
def _imap(email: str, clave: str) -> Any:
    try:
        m = imaplib.IMAP4_SSL(IMAP_HOST, timeout=TIMEOUT_S)
        try:
            m.login(email, clave)
        except BaseException:
            with contextlib.suppress(Exception):
                m.shutdown()
            raise
    except (imaplib.IMAP4.error, OSError, TimeoutError) as exc:
        raise ErrorCorreo(_texto_error(exc)) from None
    try:
        yield m
    except imaplib.IMAP4.error as exc:  # ya dentro: es la operación, no la contraseña
        raise ErrorCorreo(
            i18n.t("Gmail rechazó la operación ({0})").format(str(exc)[:100])
        ) from None
    except (OSError, TimeoutError) as exc:
        raise ErrorCorreo(_texto_error(exc)) from None
    finally:
        with contextlib.suppress(Exception):
            m.logout()


def _carpeta_todos(m: Any) -> str:
    """«Todos» de Gmail (su nombre cambia con el idioma): la que lleva la marca `\\All`."""
    typ, filas = m.list()
    for f in filas if typ == "OK" else []:
        linea = f.decode("utf-8", "replace") if isinstance(f, bytes) else str(f)
        if "\\All" in linea:
            nombre = re.search(r'"/"\s+"?(.+?)"?\s*$', linea)
            if nombre:
                return nombre.group(1)
    return "INBOX"


def _abrir_lectura(m: Any) -> None:
    typ, _ = m.select(f'"{_carpeta_todos(m)}"', readonly=True)  # EXAMINE: no cambia nada
    if typ != "OK":
        raise ErrorCorreo(i18n.t("no se pudo abrir el buzón de Gmail"))


def _decodifica(valor: Any) -> str:
    try:
        return str(make_header(decode_header(str(valor or "")))).strip()
    except (ValueError, LookupError):
        return str(valor or "").strip()


def probar(email: str, clave: str) -> str:
    """«Probar»: entra por IMAP y por SMTP (no lee ni envía ningún correo)."""
    with _imap(email, clave) as m:
        typ, datos = m.select("INBOX", readonly=True)
        total = int(datos[0]) if typ == "OK" and datos and datos[0] else 0
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, 465, timeout=TIMEOUT_S) as s:
            s.login(email, clave)
    except (smtplib.SMTPException, OSError, TimeoutError) as exc:
        raise ErrorCorreo(
            i18n.t("se puede leer pero no enviar: {0}").format(_texto_error(exc))
        ) from None
    return (
        i18n.t("Conectado · {0} · {1} correos en la bandeja de entrada")
        .format(email, format(total, ","))
        .replace(",", ".")
    )


def buscar(email: str, clave: str, consulta: str, maximo: int = 10) -> list[dict[str, str]]:
    """Los últimos `maximo` correos que casan con la consulta de Gmail (`from:`, `newer_than:`…)."""
    consulta = (consulta or "").strip()
    if not consulta or len(consulta) > 500:
        raise ErrorCorreo(i18n.t("la consulta debe tener de 1 a 500 caracteres"))
    maximo = max(1, min(int(maximo), BUSCAR_MAX))
    with _imap(email, clave) as m:
        _abrir_lectura(m)
        m.literal = consulta.encode("utf-8")  # va como literal: sin comillas que escapar
        typ, datos = m.uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")
        if typ != "OK":
            raise ErrorCorreo(i18n.t("Gmail no entendió la consulta"))
        uids = (datos[0] or b"").split()[-maximo:]
        if not uids:
            return []
        typ, bloque = m.uid(
            "FETCH",
            b",".join(uids).decode(),
            "(BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE)])",
        )
    salida = []
    partes = list(bloque) if typ == "OK" else []
    for i, parte in enumerate(partes):
        if not isinstance(parte, tuple):
            continue
        siguiente = partes[i + 1] if i + 1 < len(partes) else b""
        # El UID suele ir antes del cuerpo, pero un servidor puede ponerlo después.
        uid = re.search(rb"UID (\d+)", parte[0]) or re.search(
            rb"UID (\d+)", siguiente if isinstance(siguiente, bytes) else b""
        )
        cab = message_from_bytes(parte[1])
        if uid:
            salida.append(
                {
                    "id": uid.group(1).decode(),
                    "de": _decodifica(cab["From"]),
                    "para": _decodifica(cab["To"]),
                    "asunto": _decodifica(cab["Subject"]),
                    "fecha": _decodifica(cab["Date"]),
                }
            )
    return sorted(salida, key=lambda c: int(c["id"]), reverse=True)


def _a_texto(msg: EmailMessage) -> str:
    cuerpo = msg.get_body(preferencelist=("plain", "html"))
    if cuerpo is None:
        return ""
    texto = str(cuerpo.get_content())
    if cuerpo.get_content_type() == "text/html":
        texto = re.sub(r"(?is)<(script|style).*?</\1>", " ", texto)
        texto = re.sub(r"(?s)<[^>]+>", " ", texto)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", texto)).strip()


def leer(email: str, clave: str, uid: str) -> dict[str, Any]:
    """Un correo entero (texto, hasta `TEXTO_MAX` caracteres) sin marcarlo como leído."""
    if not re.fullmatch(r"\d{1,12}", str(uid)):
        raise ErrorCorreo(i18n.t("el id de un correo son solo dígitos (el que da `correo_buscar`)"))
    with _imap(email, clave) as m:
        _abrir_lectura(m)
        typ, datos = m.uid("FETCH", str(uid), "(BODY.PEEK[])")
    crudo = next((p[1] for p in datos if isinstance(p, tuple)), None) if typ == "OK" else None
    if not crudo:
        raise ErrorCorreo(i18n.t("no existe el correo {0}").format(uid))
    msg = message_from_bytes(crudo, policy=policy.default)
    texto = _a_texto(msg)
    adjuntos = [a.get_filename() or i18n.t("sin nombre") for a in msg.iter_attachments()]
    return {
        "id": str(uid),
        "de": _decodifica(msg["From"]),
        "para": _decodifica(msg["To"]),
        "cc": _decodifica(msg["Cc"]),
        "asunto": _decodifica(msg["Subject"]),
        "fecha": _decodifica(msg["Date"]),
        "texto": texto[:TEXTO_MAX],
        "recortado": len(texto) > TEXTO_MAX,
        "adjuntos": adjuntos,
    }


# --- enviar: solo con el botón del usuario -------------------------------------------------


def _direcciones(valor: Any, campo: str, obligatorio: bool) -> list[str]:
    if valor is None or valor == []:
        valor = []
    if isinstance(valor, str):
        valor = [valor]
    if not isinstance(valor, list) or any(not isinstance(v, str) for v in valor):
        raise ErrorCorreo(i18n.t("`{0}` debe ser una lista de direcciones").format(campo))
    if obligatorio and not valor:
        raise ErrorCorreo(i18n.t("`{0}` necesita al menos una dirección").format(campo))
    limpias = []
    for v in valor:
        _, direccion = parseaddr(v)
        if (
            not re.fullmatch(r"[^\s@<>,;\"']+@[^\s@<>,;\"']+\.[^\s@<>,;\"']+", direccion)
            or len(direccion) > 254
        ):
            mal = i18n.t("`{0}`: «{1}» no es una dirección de correo")
            raise ErrorCorreo(mal.format(campo, v[:60]))
        limpias.append(direccion)
    return limpias


def validar_borrador(args: Any) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ErrorCorreo(i18n.t("los argumentos deben ser un objeto"))
    para = _direcciones(args.get("para"), "para", True)
    cc = _direcciones(args.get("cc"), "cc", False)
    if len(para) + len(cc) > DESTINATARIOS_MAX:
        raise ErrorCorreo(i18n.t("máximo {0} destinatarios").format(DESTINATARIOS_MAX))
    asunto, texto = args.get("asunto"), args.get("texto")
    if not isinstance(asunto, str) or not asunto.strip() or len(asunto) > ASUNTO_MAX:
        raise ErrorCorreo(i18n.t("`asunto` debe tener de 1 a {0} caracteres").format(ASUNTO_MAX))
    if any(c in asunto for c in "\r\n"):
        raise ErrorCorreo(i18n.t("`asunto` no puede llevar saltos de línea"))
    if not isinstance(texto, str) or not texto.strip() or len(texto) > CUERPO_ENVIO_MAX:
        raise ErrorCorreo(
            i18n.t("`texto` debe tener de 1 a {0} caracteres").format(CUERPO_ENVIO_MAX)
        )
    return {"para": para, "cc": cc, "asunto": asunto.strip(), "texto": texto}


def enviar(email: str, clave: str, borrador: dict[str, Any]) -> None:
    msg = EmailMessage()
    msg["From"] = email
    msg["To"] = ", ".join(borrador["para"])
    if borrador.get("cc"):
        msg["Cc"] = ", ".join(borrador["cc"])
    msg["Subject"] = borrador["asunto"]
    msg.set_content(borrador["texto"])
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, 465, timeout=TIMEOUT_S) as s:
            s.login(email, clave)
            s.send_message(msg)
    except (smtplib.SMTPException, OSError, TimeoutError) as exc:
        raise ErrorCorreo(_texto_error(exc)) from None


class Pendientes:
    """Correos que una sesión quiere mandar y esperan el «Enviar» del usuario (un fichero cada
    uno)."""

    def __init__(self, carpeta: Path) -> None:
        self.carpeta = carpeta

    @classmethod
    def junto_a(cls, integraciones: Path) -> Pendientes:
        return cls(integraciones.expanduser().parent / CARPETA_PENDIENTES)

    def _ruta(self, id_: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{12}", id_):
            raise KeyError(id_)
        return self.carpeta / f"{id_}.json"

    @staticmethod
    def huella(d: dict[str, Any]) -> str:
        """Lo que el usuario vio (destinatarios, asunto y texto): el «Enviar» solo vale para eso."""
        visto = json.dumps(
            [d.get("para"), d.get("cc"), d.get("asunto"), d.get("texto")], ensure_ascii=False
        )
        return hashlib.sha256(visto.encode()).hexdigest()

    def _recuperar_huerfanos(self, ahora: datetime) -> None:
        """Un envío que se cortó a medias (el proceso murió) vuelve a la lista pasados 5 minutos."""
        for f in self.carpeta.glob("*.enviando") if self.carpeta.is_dir() else []:
            with contextlib.suppress(OSError):
                if ahora.timestamp() - f.stat().st_mtime > HUERFANO_S:
                    os.rename(f, f.with_suffix(".json"))

    def vaciar(self) -> None:
        """Al cambiar o quitar la cuenta, lo preparado para la anterior no sale desde la nueva."""
        for f in self.carpeta.glob("*.json") if self.carpeta.is_dir() else []:
            with contextlib.suppress(OSError):
                f.unlink()

    def listar(self, ahora: datetime | None = None) -> list[dict[str, Any]]:
        ahora = ahora or datetime.now(UTC)
        self._recuperar_huerfanos(ahora)
        salida = []
        for f in sorted(self.carpeta.glob("*.json")) if self.carpeta.is_dir() else []:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                creado = datetime.fromisoformat(d["creado"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if ahora - creado > CADUCA:
                with contextlib.suppress(OSError):
                    f.unlink()
                continue
            salida.append({**d, "huella": self.huella(d)})
        return sorted(salida, key=lambda d: d["creado"])

    def crear(self, args: Any, sesion: str | None, ahora: datetime | None = None) -> dict[str, Any]:
        ahora = ahora or datetime.now(UTC)
        borrador = validar_borrador(args)
        if len(self.listar(ahora)) >= PENDIENTES_MAX:
            raise ErrorCorreo(
                i18n.t(
                    "ya hay demasiados correos esperando la confirmación del usuario: "
                    "que envíe o descarte los pendientes antes de preparar otro"
                )
            )
        d = {
            "id": uuid.uuid4().hex[:12],
            **borrador,
            "creado": ahora.isoformat(timespec="seconds"),
            "sesion": sesion,
        }
        self.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.carpeta.chmod(0o700)
        tmp = self.carpeta / f".{d['id']}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self._ruta(d["id"]))
        return d

    def descartar(self, id_: str) -> None:
        try:
            self._ruta(id_).unlink()
        except FileNotFoundError:
            raise KeyError(id_) from None

    def enviar(
        self, id_: str, email: str, clave: str, huella: str, ahora: datetime | None = None
    ) -> dict[str, Any]:
        """Lo manda el usuario, y solo lo que vio (`huella`). El borrador se aparta antes de enviar:
        un doble clic no lo envía dos veces; si falla, vuelve a la lista."""
        ahora = ahora or datetime.now(UTC)
        ruta = self._ruta(id_)
        en_curso = ruta.with_suffix(".enviando")
        try:
            os.rename(ruta, en_curso)
        except FileNotFoundError:
            raise KeyError(id_) from None
        os.utime(
            en_curso
        )  # el rename no toca la fecha: sin esto, un borrador viejo ya sería huérfano
        try:
            borrador = json.loads(en_curso.read_text(encoding="utf-8"))
            if not hmac.compare_digest(self.huella(borrador), str(huella)):
                raise ErrorCorreo(i18n.t("el correo cambió desde que lo viste: revísalo de nuevo"))
            if ahora - datetime.fromisoformat(borrador["creado"]) > CADUCA:
                raise ErrorCorreo(i18n.t("el correo caducó: pídelo de nuevo"))
            borrador = {**borrador, **validar_borrador(borrador)}  # por si el fichero se tocó
            enviar(email, clave, borrador)
        except BaseException:
            with contextlib.suppress(OSError):
                os.rename(en_curso, ruta)
            raise
        with contextlib.suppress(OSError):
            en_curso.unlink()
        return borrador
