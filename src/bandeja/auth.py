"""Login de la bandeja: un usuario, contraseña con scrypt y bloqueo por IP.

El fichero (`~/.config/bandeja/auth.json`, 0600) guarda el hash, la sal y una clave aleatoria
para firmar la cookie; nunca la contraseña. Detrás de Cloudflare la IP real llega en
`CF-Connecting-IP`. 5 fallos en 15 minutos bloquean esa IP 15 minutos.
"""

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from bandeja.config import dir_config

AUTH_POR_DEFECTO = dir_config() / "auth.json"
N, R, P = 2**15, 8, 1
MAXMEM = 64 * 1024 * 1024
VALIDEZ_S = 30 * 24 * 3600
CONFIANZA_S = 365 * 24 * 3600  # un dispositivo que ya demostró la contraseña (`cuentas.py`)
ENLACE_S = 6 * 3600  # un enlace firmado a un visual (el PDF que el visor vuelve a pedir)
FALLOS_MAX = 5
VENTANA_S = 900
FALLOS_GLOBAL_MAX = 20  # entre todas las IPs: frena a quien rota direcciones


def _hash(password: str, sal: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=sal, n=N, r=R, p=P, maxmem=MAXMEM)


def crear_usuario(path: Path, usuario: str, password: str) -> None:
    sal = secrets.token_bytes(16)
    datos = {
        "usuario": usuario,
        "sal": sal.hex(),
        "hash": _hash(password, sal).hex(),
        "secret": secrets.token_hex(32),
    }
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(datos, f)
    os.chmod(path, 0o600)


def clave_ip(ip: str) -> str:
    """IPv6 se agrupa por /64 (una casa o un servidor suele tener la /64 entera)."""
    try:
        dir_ = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if dir_.version == 6:
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return ip


def ip_cliente(headers: Mapping[str, str], peer: str) -> str:
    return headers.get("cf-connecting-ip") or headers.get("CF-Connecting-IP") or peer


class Auth:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        datos = json.loads(path.read_text(encoding="utf-8"))
        self._path = path
        self._usuario = str(datos["usuario"])
        self._sal = bytes.fromhex(datos["sal"])
        self._hash = bytes.fromhex(datos["hash"])
        self._secret = bytes.fromhex(datos["secret"])
        self._clock = clock
        self._fallos: dict[str, list[float]] = {}

    def cambiar_password(self, password: str) -> None:
        """Contraseña nueva sin cerrar las sesiones: el secreto de las cookies no cambia."""
        sal = secrets.token_bytes(16)
        huella = _hash(password, sal)
        datos = {
            "usuario": self._usuario,
            "sal": sal.hex(),
            "hash": huella.hex(),
            "secret": self._secret.hex(),
        }
        tmp = self._path.with_name(self._path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f)
        tmp.replace(self._path)
        self._sal, self._hash = sal, huella

    def _recientes(self, clave: str) -> list[float]:
        ahora = self._clock()
        vivos = [t for t in self._fallos.get(clave, []) if ahora - t < VENTANA_S]
        self._fallos[clave] = vivos
        return vivos

    def bloqueada(self, ip: str) -> bool:
        if len(self._recientes("*")) >= FALLOS_GLOBAL_MAX:
            return True
        return len(self._recientes(clave_ip(ip))) >= FALLOS_MAX

    def check(self, usuario: str, password: str, ip: str) -> bool:
        if self.bloqueada(ip):
            return False
        ok_usuario = hmac.compare_digest(usuario.encode(), self._usuario.encode())
        ok_pass = hmac.compare_digest(_hash(password, self._sal), self._hash)
        if ok_usuario and ok_pass:
            self._fallos.pop(clave_ip(ip), None)
            return True
        for clave in (clave_ip(ip), "*"):
            self._fallos.setdefault(clave, []).append(self._clock())
        return False

    def _firma(self, texto: str) -> str:
        return hmac.new(self._secret, texto.encode(), hashlib.sha256).hexdigest()

    def emitir_cookie(self) -> str:
        exp = str(int(self._clock()) + VALIDEZ_S)
        nonce = secrets.token_hex(8)
        cuerpo = f"{exp}.{nonce}"
        return f"{cuerpo}.{self._firma(cuerpo)}"

    def cookie_valida(self, token: str | None) -> bool:
        if not token or token.count(".") != 2:
            return False
        if not token.isascii():
            return False
        exp, nonce, firma = token.split(".")
        if not hmac.compare_digest(firma, self._firma(f"{exp}.{nonce}")):
            return False
        return exp.isdigit() and int(exp) > self._clock()

    def emitir_confianza(self) -> str:
        """Marca un dispositivo donde ya se escribió la contraseña. No abre nada por sí sola: solo
        evita repetirla al entrar con la cuenta. Cambiar la contraseña las anula todas."""
        cuerpo = f"{int(self._clock()) + CONFIANZA_S}.{secrets.token_hex(8)}"
        return f"{cuerpo}.{self._firma(f'confianza:{cuerpo}')}"

    def confianza_valida(self, token: str | None) -> bool:
        if not token or token.count(".") != 2 or not token.isascii():
            return False
        exp, nonce, firma = token.split(".")
        if not hmac.compare_digest(firma, self._firma(f"confianza:{exp}.{nonce}")):
            return False
        return exp.isdigit() and int(exp) > self._clock()

    def enlace_para(self, recurso: str) -> str:
        """Un enlace firmado y con caducidad para leer UN recurso (`exp.firma`). El visor de PDF del
        navegador vuelve a pedir el archivo sin la cookie (`SameSite=Strict`):
        con esto, la misma dirección sigue valiendo unas horas sin abrir la sesión a nada más."""
        exp = str(int(self._clock()) + ENLACE_S)
        return f"{exp}.{self._firma(f'enlace:{recurso}:{exp}')}"

    def enlace_valido(self, recurso: str, enlace: str | None) -> bool:
        if not enlace or enlace.count(".") != 1 or not enlace.isascii():
            return False
        exp, firma = enlace.split(".")
        if not hmac.compare_digest(firma, self._firma(f"enlace:{recurso}:{exp}")):
            return False
        return exp.isdigit() and int(exp) > self._clock()

    def csrf_para(self, token: str) -> str:
        return self._firma(f"csrf:{token}")

    def csrf_valido(self, token: str | None, csrf: str | None) -> bool:
        if not token or not csrf or not csrf.isascii() or not self.cookie_valida(token):
            return False
        return hmac.compare_digest(csrf, self.csrf_para(token))
