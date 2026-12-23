import stat
from pathlib import Path

import pytest

from bandeja.auth import Auth, crear_usuario, ip_cliente


class Reloj:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def ruta(tmp_path: Path) -> Path:
    p = tmp_path / "cfg" / "auth.json"
    crear_usuario(p, "ana", "una-contraseña-larga")
    return p


def test_password_correcta(ruta: Path) -> None:
    assert Auth(ruta).check("ana", "una-contraseña-larga", "192.0.2.1")


def test_password_incorrecta(ruta: Path) -> None:
    auth = Auth(ruta)
    assert not auth.check("ana", "otra", "192.0.2.1")
    assert not auth.check("otro", "una-contraseña-larga", "192.0.2.1")


def test_hash_no_guarda_la_password(ruta: Path) -> None:
    assert "una-contraseña-larga" not in ruta.read_text()


def test_auth_json_0600(ruta: Path) -> None:
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600


def test_bloqueo_por_ip_cloudflare(ruta: Path) -> None:
    reloj = Reloj()
    auth = Auth(ruta, clock=reloj)
    ip = ip_cliente({"cf-connecting-ip": "198.51.100.4"}, "127.0.0.1")
    assert ip == "198.51.100.4"
    for _ in range(5):
        assert not auth.check("ana", "mal", ip)
    assert auth.bloqueada(ip)
    assert not auth.check("ana", "una-contraseña-larga", ip)
    assert not auth.bloqueada("203.0.113.8")
    assert auth.check("ana", "una-contraseña-larga", "203.0.113.8")
    reloj.t += 901
    assert not auth.bloqueada(ip)
    assert auth.check("ana", "una-contraseña-larga", ip)


def test_ip_sin_cloudflare() -> None:
    assert ip_cliente({}, "10.0.0.2") == "10.0.0.2"


def test_cookie_valida_y_caduca(ruta: Path) -> None:
    reloj = Reloj()
    auth = Auth(ruta, clock=reloj)
    token = auth.emitir_cookie()
    assert auth.cookie_valida(token)
    assert not auth.cookie_valida(token + "x")
    assert not auth.cookie_valida("123.abc")
    reloj.t += 31 * 24 * 3600
    assert not auth.cookie_valida(token)


def test_enlace_de_un_recurso_caduca_y_es_solo_de_ese_recurso(ruta: Path, tmp_path: Path) -> None:
    reloj = Reloj()
    auth = Auth(ruta, clock=reloj)
    enlace = auth.enlace_para("v1")
    assert auth.enlace_valido("v1", enlace)
    assert not auth.enlace_valido("v2", enlace)
    assert not auth.enlace_valido("v1", None) and not auth.enlace_valido("v1", "")
    assert not auth.enlace_valido("v1", enlace + "x") and not auth.enlace_valido("v1", "1.2.3")
    assert not auth.enlace_valido("v1", auth.emitir_cookie())  # una cookie no sirve de enlace
    assert not auth.enlace_valido("v1", "é.x")  # no ASCII: no revienta
    reloj.t += 6 * 3600 + 1
    assert not auth.enlace_valido("v1", enlace)
    otra = tmp_path / "otra" / "auth.json"
    crear_usuario(otra, "ana", "una-contraseña-larga")
    assert not Auth(otra, clock=reloj).enlace_valido("v1", enlace)


def test_cookie_de_otra_clave_no_vale(ruta: Path, tmp_path: Path) -> None:
    otra = tmp_path / "otra.json"
    crear_usuario(otra, "ana", "una-contraseña-larga")
    assert not Auth(otra).cookie_valida(Auth(ruta).emitir_cookie())


def test_csrf(ruta: Path) -> None:
    auth = Auth(ruta)
    token = auth.emitir_cookie()
    csrf = auth.csrf_para(token)
    assert auth.csrf_valido(token, csrf)
    assert not auth.csrf_valido(token, "x")
    assert not auth.csrf_valido(auth.emitir_cookie() + "1", csrf)


def test_ipv6_se_agrupa_por_64(ruta: Path) -> None:
    auth = Auth(ruta, clock=Reloj())
    for i in range(5):
        assert not auth.check("ana", "mal", f"2001:db8:1:2::{i + 1}")
    assert auth.bloqueada("2001:db8:1:2::ffff")
    assert not auth.bloqueada("2001:db8:1:3::1")


def test_tope_global(ruta: Path) -> None:
    auth = Auth(ruta, clock=Reloj())
    for i in range(20):
        auth.check("ana", "mal", f"10.0.{i}.1")
    assert auth.bloqueada("192.168.1.1")


def test_cookie_no_ascii_no_revienta(ruta: Path) -> None:
    auth = Auth(ruta)
    assert not auth.cookie_valida("1.ñ.ñ")
    token = auth.emitir_cookie()
    assert not auth.csrf_valido(token, "ñ")
