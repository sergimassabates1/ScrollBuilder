"""Ajustes → Acceso: el túnel de Cloudflare con un token simulado, Tailscale simulado y
el login desde un host de fuera."""

import json
import stat
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja.acceso import (
    URL_TEMPORAL,
    Acceso,
    ErrorAcceso,
    SistemaReal,
    extraer_token,
    normalizar_host,
)
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.store import Store

PASS = "una-contraseña-larga"
TOKEN = "eyJhIjoiYWJjZGVmZ2hpamtsbW5vcCIsInQiOiJ4eXoifQ=="


class SistemaFalso:
    def __init__(self) -> None:
        self.ts = {"instalado": True, "conectado": True, "dns": "pc.mi-red.ts.net."}
        self.cloudflared = True
        self.servicio: Path | None = None  # el token_file con el que está en marcha
        self.servido: int | None = None
        self.temporal = False
        self.llamadas: list[str] = []
        self.responde_con: dict[str, Any] = {"responde": True, "login": True, "detalle": "ok"}
        self.estado_tunel: dict[str, Any] = {"estado": "conectado"}

    def tailscale(self) -> dict[str, Any]:
        return {**self.ts, "dns": self.ts["dns"].rstrip(".") if self.ts["dns"] else None}

    def tailscale_servir(self, puerto: int) -> None:
        self.llamadas.append("serve")
        self.servido = puerto

    def tailscale_quitar(self) -> None:
        self.llamadas.append("serve-off")
        self.servido = None

    def cloudflared_instalado(self) -> bool:
        return self.cloudflared

    def cloudflared_descargar(self) -> None:
        self.llamadas.append("descargar")
        self.cloudflared = True

    def servicio_instalar(self, token_file: Path, log: Path) -> None:
        self.llamadas.append("instalar")
        assert token_file.read_text() == token_file.read_text().strip()
        self.servicio = token_file

    def servicio_quitar(self) -> None:
        self.servicio = None

    def servicio_activo(self) -> bool:
        return self.servicio is not None

    def tunel(self, log: Path) -> dict[str, Any]:
        return self.estado_tunel

    def temporal_lanzar(self, puerto: int) -> str:
        self.temporal = True
        return "azul-rojo-verde.trycloudflare.com"

    def temporal_parar(self) -> None:
        self.temporal = False

    def responde(self, host: str) -> dict[str, Any]:
        self.llamadas.append(f"responde:{host}")
        return self.responde_con


@pytest.fixture
def entorno(tmp_path: Path) -> tuple[TestClient, SistemaFalso, Acceso, Path]:
    store = Store(tmp_path / "t.db")
    carpeta = tmp_path / "cfg"
    crear_usuario(carpeta / "auth.json", "ana", PASS)
    cfg = Config.model_validate({"hosts": ["testserver"], "auth_path": str(carpeta / "auth.json")})
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    sis = SistemaFalso()
    acceso = Acceso(carpeta, 8790, sis, espera=lambda s: None, reintentos=3)

    class Runner:
        pass

    app = crear_app(
        store,
        Runner(),
        Auth(carpeta / "auth.json"),
        cfg,
        static_dir=static,
        usuario="ana",
        acceso=acceso,
    )  # type: ignore[arg-type]
    return TestClient(app, base_url="https://testserver"), sis, acceso, carpeta


def _login(c: TestClient) -> dict[str, str]:
    r = c.post("/login", json={"usuario": "ana", "password": PASS})
    assert r.status_code == 200
    return {"x-csrf": r.json()["csrf"]}


def _post(c: TestClient, h: dict[str, str], url: str, **cuerpo: Any) -> Any:
    return c.post(url, json=cuerpo, headers=h)


def test_por_defecto_solo_este_equipo(entorno: Any) -> None:
    c, _sis, acceso, _ = entorno
    _login(c)
    e = c.get("/api/acceso").json()
    assert e["modo"] == "local"
    assert e["local"]["url"] == "http://127.0.0.1:8790"
    assert e["hosts"] == []
    assert e["tailscale"]["dns"] == "pc.mi-red.ts.net"  # sin el punto final del DNS
    assert acceso.hosts() == []


def test_cloudflare_con_token_simulado_genera_el_servicio_y_añade_el_host(entorno: Any) -> None:
    c, sis, acceso, carpeta = entorno
    h = _login(c)
    r = _post(
        c, h, "/api/acceso", modo="cloudflare", host="https://Bandeja.MiDominio.com/", token=TOKEN
    )
    assert r.status_code == 200, r.text
    acceso.esperar()
    e = c.get("/api/acceso").json()
    assert e["modo"] == "cloudflare"
    assert e["cloudflare"]["host"] == "bandeja.midominio.com"
    assert e["cloudflare"]["tunel"]["estado"] == "conectado"
    assert sis.servicio_activo()
    assert sis.servicio == carpeta / "secretos" / "cloudflare.token"
    assert e["hosts"] == ["bandeja.midominio.com"]
    assert acceso.hosts() == ["bandeja.midominio.com"]
    assert e["comprobacion"]["estado"] == "ok" and e["comprobacion"]["login"] is True
    assert "responde:bandeja.midominio.com" in sis.llamadas


def test_el_token_solo_sale_con_los_4_ultimos_caracteres_y_se_guarda_0600(entorno: Any) -> None:
    c, _sis, acceso, carpeta = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    acceso.esperar()
    e = c.get("/api/acceso")
    assert e.json()["cloudflare"]["tokenFin"] == TOKEN[-4:]
    assert TOKEN not in e.text
    f = carpeta / "secretos" / "cloudflare.token"
    assert f.read_text() == TOKEN
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert stat.S_IMODE(f.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE((carpeta / "acceso.json").stat().st_mode) == 0o600
    assert TOKEN not in (carpeta / "acceso.json").read_text()


def test_desactivar_cloudflare_quita_servicio_host_y_token(entorno: Any) -> None:
    c, sis, acceso, carpeta = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    acceso.esperar()
    r = _post(c, h, "/api/acceso", modo="local")
    assert r.json()["modo"] == "local"
    assert sis.servicio is None
    assert acceso.hosts() == []
    assert not (carpeta / "secretos" / "cloudflare.token").exists()
    # un host que se quitó ya no entra
    r2 = c.get("/api/yo", headers={"host": "b.midominio.com"})
    assert r2.status_code == 400


def test_rotar_token_cambia_el_guardado_y_reinicia_el_servicio(entorno: Any) -> None:
    c, sis, acceso, carpeta = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    acceso.esperar()
    nuevo = TOKEN[:-4] + "ZZZZ"
    r = _post(c, h, "/api/acceso/token", token=nuevo)
    assert r.status_code == 200
    acceso.esperar()
    assert (carpeta / "secretos" / "cloudflare.token").read_text() == nuevo
    assert sis.llamadas.count("instalar") == 2
    assert c.get("/api/acceso").json()["cloudflare"]["tokenFin"] == "ZZZZ"


def test_rotar_sin_tunel_falla(entorno: Any) -> None:
    c, *_ = entorno
    h = _login(c)
    r = _post(c, h, "/api/acceso/token", token=TOKEN)
    assert r.status_code == 400 and r.json()["codigo"] == "sin-tunel"


def test_volver_a_conectar_reutiliza_el_token_guardado(entorno: Any) -> None:
    c, _sis, acceso, carpeta = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    r = _post(c, h, "/api/acceso", modo="cloudflare", host="otra.midominio.com")
    assert r.status_code == 200
    acceso.esperar()
    assert (carpeta / "secretos" / "cloudflare.token").read_text() == TOKEN
    assert acceso.hosts() == ["otra.midominio.com"]


def test_cloudflare_sin_token_ni_guardado_pide_el_token(entorno: Any) -> None:
    c, *_ = entorno
    h = _login(c)
    r = _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com")
    assert r.status_code == 400 and r.json()["codigo"] == "sin-tunel"


def test_falta_cloudflared_da_el_enlace_y_no_toca_nada(entorno: Any) -> None:
    c, sis, acceso, _ = entorno
    h = _login(c)
    sis.cloudflared = False
    r = _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    assert r.status_code == 400
    assert r.json()["codigo"] == "falta-cloudflared" and r.json()["enlace"].startswith("https://")
    assert sis.servicio is None and acceso.hosts() == []


def test_tailscale_simulado_devuelve_la_direccion(entorno: Any) -> None:
    c, sis, acceso, _ = entorno
    h = _login(c)
    r = _post(c, h, "/api/acceso", modo="tailscale")
    assert r.status_code == 200, r.text
    acceso.esperar()
    e = r.json()
    assert e["modo"] == "tailscale" and e["tailscale"]["dns"] == "pc.mi-red.ts.net"
    assert sis.servido == 8790
    assert acceso.hosts() == ["pc.mi-red.ts.net"]
    _post(c, h, "/api/acceso", modo="local")
    assert sis.servido is None  # `tailscale serve` se quita al volver a local


def test_tailscale_no_instalado_o_desconectado(entorno: Any) -> None:
    c, sis, _acceso, _ = entorno
    h = _login(c)
    sis.ts = {"instalado": False, "conectado": False, "dns": None}
    r = _post(c, h, "/api/acceso", modo="tailscale")
    assert r.status_code == 400 and r.json()["codigo"] == "falta-tailscale"
    assert r.json()["enlace"] == "https://tailscale.com/download"
    sis.ts = {"instalado": True, "conectado": False, "dns": None}
    r = _post(c, h, "/api/acceso", modo="tailscale")
    assert r.json()["codigo"] == "tailscale-sin-sesion"
    assert sis.servido is None


def test_cambiar_de_modo_quita_lo_del_anterior(entorno: Any) -> None:
    c, sis, acceso, carpeta = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    _post(c, h, "/api/acceso", modo="tailscale")
    acceso.esperar()
    assert sis.servicio is None and acceso.hosts() == ["pc.mi-red.ts.net"]
    assert not (carpeta / "secretos" / "cloudflare.token").exists()


def test_temporal_sin_cuenta_y_vuelve_a_local_al_reiniciar(entorno: Any) -> None:
    c, _sis, acceso, carpeta = entorno
    h = _login(c)
    r = _post(c, h, "/api/acceso", modo="temporal")
    assert r.status_code == 200
    acceso.esperar()
    e = c.get("/api/acceso").json()
    assert e["cloudflare"]["temporal"] is True
    assert e["hosts"] == ["azul-rojo-verde.trycloudflare.com"]
    assert e["cloudflare"]["tokenFin"] is None
    # el túnel temporal muere con la bandeja: un arranque nuevo lo deja en local
    de_nuevo = Acceso(carpeta, 8790, SistemaFalso())
    assert de_nuevo.hosts() == [] and de_nuevo.estado()["modo"] == "local"


@pytest.mark.parametrize(
    ("linea", "host"),
    [
        ("|  https://azul-rojo.trycloudflare.com   |", "azul-rojo.trycloudflare.com"),
        ("|  https://azul-rojo.z1.trycloudflare.com  |", "azul-rojo.z1.trycloudflare.com"),
        ('failed: Post "https://api.trycloudflare.com/tunnel": EOF', None),
    ],
)
def test_la_direccion_temporal_en_el_registro(linea: str, host: str | None) -> None:
    m = URL_TEMPORAL.search(linea)
    assert (m.group(1) if m else None) == host


def test_la_direccion_temporal_tarda_y_se_sigue_comprobando(tmp_path: Path) -> None:
    sis = SistemaFalso()
    tarde = {"responde": False, "login": False, "codigo": "no-responde", "detalle": "no llega"}
    vistas: list[dict[str, Any]] = []

    def espera(_s: float) -> None:
        vistas.append(acceso.estado()["comprobacion"])
        if len(vistas) == 40:  # más que los reintentos de un túnel con dominio
            sis.responde_con = {"responde": True, "login": True, "detalle": "ok"}

    sis.responde_con = tarde
    acceso = Acceso(tmp_path, 8790, sis, espera=espera)
    acceso.temporal()
    acceso.esperar()
    assert vistas[-1]["estado"] == "comprobando" and vistas[-1]["ultimo"]
    assert acceso.estado()["comprobacion"]["estado"] == "ok"


def test_comprobacion_que_no_pide_login_es_un_error(entorno: Any) -> None:
    c, sis, acceso, _ = entorno
    h = _login(c)
    sis.responde_con = {"responde": True, "login": False, "detalle": "responde, pero NO pide login"}
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    acceso.esperar()
    comp = c.get("/api/acceso").json()["comprobacion"]
    assert comp["estado"] == "error" and comp["login"] is False


def test_comprobacion_que_no_llega_reintenta_y_acaba_en_error(entorno: Any) -> None:
    c, sis, acceso, _ = entorno
    h = _login(c)
    sis.responde_con = {
        "responde": False,
        "login": False,
        "codigo": "no-responde",
        "detalle": "no llega",
    }
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    acceso.esperar()
    assert sis.llamadas.count("responde:b.midominio.com") == 3  # reintentos del fixture
    comp = c.get("/api/acceso").json()["comprobacion"]
    assert comp["estado"] == "error" and comp["detalle"] == "no llega"
    r = _post(c, h, "/api/acceso/comprobar")
    assert r.status_code == 200


def test_sin_login_no_se_entra_desde_un_host_externo(entorno: Any) -> None:
    c, _sis, acceso, _ = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    acceso.esperar()
    fuera = TestClient(c.app, base_url="https://b.midominio.com")
    assert fuera.get("/api/yo").status_code == 401  # el host entra, pero pide login
    assert fuera.get("/api/acceso").status_code == 401
    assert fuera.post("/api/acceso", json={"modo": "local"}).status_code == 401
    assert fuera.get("/api/bandeja").status_code == 401
    # y un host que no está en la lista, ni eso
    otro = TestClient(c.app, base_url="https://otro.com")
    assert otro.get("/api/yo").status_code == 400
    # con login desde fuera sí, y las escrituras piden CSRF
    h2 = _login(fuera)
    assert fuera.get("/api/acceso").status_code == 200
    assert fuera.post("/api/acceso", json={"modo": "local"}).status_code == 403
    assert fuera.post("/api/acceso", json={"modo": "local"}, headers=h2).status_code == 200


def test_las_rutas_piden_csrf_y_validan(entorno: Any) -> None:
    c, *_ = entorno
    h = _login(c)
    assert c.post("/api/acceso", json={"modo": "local"}).status_code == 403
    assert _post(c, h, "/api/acceso", modo="otro").status_code == 400
    r = _post(c, h, "/api/acceso", modo="cloudflare", host="no es un host", token=TOKEN)
    assert r.json()["codigo"] == "host-invalido"
    r = _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token="corto\nX")
    assert r.json()["codigo"] == "token-invalido"
    assert _post(c, h, "/api/acceso", modo="cloudflare").status_code == 400
    assert _post(c, h, "/api/acceso/comprobar").json()["codigo"] == "sin-acceso"


@pytest.mark.parametrize(
    "texto,esperado",
    [
        ("https://Bandeja.Ejemplo.COM/", "bandeja.ejemplo.com"),
        ("  b.ejemplo.com. ", "b.ejemplo.com"),
        ("http://b.ejemplo.com/ruta?x=1", "b.ejemplo.com"),
    ],
)
def test_normalizar_host(texto: str, esperado: str) -> None:
    assert normalizar_host(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    ["", "localhost", "127.0.0.1", "10.0.0.1", "*.ejemplo.com", "a b.com", "b.com:8790", "-x.com"],
)
def test_normalizar_host_rechaza(texto: str) -> None:
    with pytest.raises(ErrorAcceso):
        normalizar_host(texto)


def test_extraer_token_del_comando_entero_o_suelto() -> None:
    assert extraer_token(f" {TOKEN} \n") == TOKEN
    assert extraer_token(f"sudo cloudflared service install {TOKEN}") == TOKEN
    assert extraer_token(f"cloudflared.exe service install {TOKEN}") == TOKEN
    assert extraer_token(f'cloudflared tunnel run --token "{TOKEN}"') == TOKEN
    for malo in ("", "corto", "a" * 2001, f"{TOKEN} {TOKEN[:-3]}abc", "sudo cloudflared service"):
        with pytest.raises(ErrorAcceso):
            extraer_token(malo)
    # una orden con dos cosas largas que no son de Cloudflare no se adivina
    with pytest.raises(ErrorAcceso):
        extraer_token("aaaaaaaaaaaaaaaaaaaaaaaaa bbbbbbbbbbbbbbbbbbbbbbbbbb")


def test_estado_corrupto_vale_local(tmp_path: Path) -> None:
    (tmp_path / "acceso.json").write_text("{no es json")
    a = Acceso(tmp_path, 8790, SistemaFalso())
    assert a.estado()["modo"] == "local" and a.hosts() == []
    (tmp_path / "acceso.json").write_text(json.dumps({"modo": "raro", "hosts": ["x.com"]}))
    assert Acceso(tmp_path, 8790, SistemaFalso()).hosts() == []


def test_sistema_real_escribe_la_unidad_sin_el_token(tmp_path: Path, monkeypatch: Any) -> None:
    import bandeja.acceso as m

    llamadas: list[list[str]] = []

    class Hecho:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(
        m, "_ejecutar", lambda cmd, timeout=20.0: (llamadas.append(cmd), Hecho())[1]
    )
    monkeypatch.setattr(m.shutil, "which", lambda n: f"/usr/bin/{n}")
    monkeypatch.setattr(m.sys, "platform", "linux")
    s = SistemaReal(home=tmp_path)
    tok = tmp_path / "secretos" / "cloudflare.token"
    tok.parent.mkdir()
    tok.write_text(TOKEN)
    s.servicio_instalar(tok, tmp_path / "cloudflared.log")
    unidad = (tmp_path / ".config/systemd/user/bandeja-cloudflared.service").read_text()
    assert f"--token-file {tok}" in unidad and TOKEN not in unidad
    assert f"StandardError=append:{tmp_path / 'cloudflared.log'}" in unidad
    assert ["systemctl", "--user", "enable", "--now", "bandeja-cloudflared"] in llamadas
    s.servicio_quitar()
    assert not (tmp_path / ".config/systemd/user/bandeja-cloudflared.service").exists()
    assert ["systemctl", "--user", "disable", "--now", "bandeja-cloudflared"] in llamadas


def test_cloudflare_en_dos_pasos_primero_el_token_y_luego_la_direccion(entorno: Any) -> None:
    c, sis, acceso, carpeta = entorno
    h = _login(c)
    r = _post(
        c, h, "/api/acceso", modo="cloudflare", token=f"sudo cloudflared service install {TOKEN}"
    )
    assert r.status_code == 200, r.text
    e = r.json()
    # a medias: túnel arrancado, sin dirección y sin nada que comprobar
    assert e["modo"] == "cloudflare" and e["cloudflare"]["host"] is None
    assert e["cloudflare"]["tunel"] == {"estado": "conectado"}
    assert e["cloudflare"]["tokenFin"] == TOKEN[-4:] and e["comprobacion"] is None
    assert acceso.hosts() == []
    assert (carpeta / "secretos" / "cloudflare.token").read_text() == TOKEN
    r = _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com")
    assert r.status_code == 200
    acceso.esperar()
    assert sis.llamadas.count("instalar") == 1  # el túnel no se reinicia al poner la dirección
    e = c.get("/api/acceso").json()
    assert e["comprobacion"]["estado"] == "ok" and acceso.hosts() == ["b.midominio.com"]


def test_la_direccion_sin_tunel_arrancado_pide_el_paso_2(entorno: Any) -> None:
    c, *_ = entorno
    h = _login(c)
    r = _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com")
    assert r.status_code == 400 and r.json()["codigo"] == "sin-tunel"


def test_el_estado_dice_si_el_tunel_conecto(entorno: Any) -> None:
    c, sis, _acceso, _ = entorno
    h = _login(c)
    sis.estado_tunel = {"estado": "error", "codigo": "token-rechazado", "detalle": "Unauthorized"}
    _post(c, h, "/api/acceso", modo="cloudflare", token=TOKEN)
    assert c.get("/api/acceso").json()["cloudflare"]["tunel"]["codigo"] == "token-rechazado"


def test_primero_el_nuevo_y_luego_el_viejo(entorno: Any) -> None:
    c, sis, acceso, carpeta = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    acceso.esperar()
    # Tailscale: mientras no pase la comprobación, Cloudflare sigue (y su host entra)
    sis.responde_con = {"responde": False, "login": False, "codigo": "no-responde"}
    r = _post(c, h, "/api/acceso", modo="tailscale")
    assert r.json()["anterior"] == {"modo": "cloudflare", "host": "b.midominio.com"}
    acceso.esperar()
    assert sis.servicio is not None and set(acceso.hosts()) == {
        "pc.mi-red.ts.net",
        "b.midominio.com",
    }
    assert (carpeta / "secretos" / "cloudflare.token").exists()
    # al pasar la comprobación, el viejo se apaga
    sis.responde_con = {"responde": True, "login": True, "detalle": "ok"}
    _post(c, h, "/api/acceso/comprobar")
    acceso.esperar()
    e = c.get("/api/acceso").json()
    assert e["anterior"] is None and e["hosts"] == ["pc.mi-red.ts.net"]
    assert sis.servicio is None and not (carpeta / "secretos" / "cloudflare.token").exists()


def test_cancelar_deshace_lo_nuevo_y_deja_el_acceso_anterior(entorno: Any) -> None:
    c, sis, acceso, carpeta = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="tailscale")
    acceso.esperar()
    sis.responde_con = {"responde": False, "login": False, "codigo": "no-responde"}
    _post(c, h, "/api/acceso", modo="cloudflare", token=TOKEN)  # a medias
    assert sis.servicio is not None
    r = _post(c, h, "/api/acceso/cancelar")
    e = r.json()
    assert e["modo"] == "tailscale" and e["anterior"] is None
    assert sis.servicio is None and sis.servido == 8790
    assert not (carpeta / "secretos" / "cloudflare.token").exists()
    assert acceso.hosts() == ["pc.mi-red.ts.net"]
    # sin nada anterior, cancelar deja solo este equipo
    _post(c, h, "/api/acceso", modo="local")
    assert _post(c, h, "/api/acceso/cancelar").json()["codigo"] == "sin-acceso"


def test_si_la_direccion_no_pide_login_se_cierra_y_queda_lo_de_antes(entorno: Any) -> None:
    c, sis, acceso, carpeta = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="tailscale")
    acceso.esperar()
    sis.responde_con = {"responde": True, "login": False, "codigo": "sin-login", "detalle": "x"}
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com")
    acceso.esperar()
    e = c.get("/api/acceso").json()
    assert e["modo"] == "tailscale" and e["comprobacion"]["codigo"] == "sin-login"
    assert sis.servicio is None and acceso.hosts() == ["pc.mi-red.ts.net"]
    assert not (carpeta / "secretos" / "cloudflare.token").exists()


def test_sin_login_y_sin_nada_anterior_vuelve_a_este_equipo(entorno: Any) -> None:
    c, sis, acceso, _ = entorno
    h = _login(c)
    sis.responde_con = {"responde": True, "login": False, "codigo": "sin-login", "detalle": "x"}
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    acceso.esperar()
    e = c.get("/api/acceso").json()
    assert e["modo"] == "local" and e["comprobacion"]["codigo"] == "sin-login"
    assert sis.servicio is None and e["hosts"] == []


def test_la_comprobacion_distingue_no_responde_de_otra_cosa(entorno: Any) -> None:
    c, sis, acceso, _ = entorno
    h = _login(c)
    sis.responde_con = {"responde": True, "login": False, "codigo": "otra-cosa", "detalle": "403"}
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com", token=TOKEN)
    acceso.esperar()
    assert sis.llamadas.count("responde:b.midominio.com") == 1  # no se reintenta lo que no es red
    assert c.get("/api/acceso").json()["comprobacion"]["codigo"] == "otra-cosa"


def test_tailscale_pide_permiso_https_y_operador(tmp_path: Path, monkeypatch: Any) -> None:
    import subprocess

    import bandeja.acceso as m

    def correr(salida: str, codigo: int, timeout: bool = False) -> Any:
        def f(cmd: list[str], **kw: Any) -> Any:
            if timeout:
                raise subprocess.TimeoutExpired(cmd, 15, output=b"", stderr=salida.encode())
            return subprocess.CompletedProcess(cmd, codigo, "", salida)

        return f

    s = SistemaReal(home=tmp_path)
    aviso = "Serve is not enabled on your tailnet.\nTo enable, visit:\n https://login.tailscale.com/f/serve?node=abc"
    monkeypatch.setattr(m.subprocess, "run", correr(aviso, -1, timeout=True))
    with pytest.raises(ErrorAcceso) as e:
        s.tailscale_servir(8790)
    assert e.value.codigo == "tailscale-permiso"
    assert e.value.enlace == "https://login.tailscale.com/f/serve?node=abc"
    monkeypatch.setattr(
        m.subprocess, "run", correr("Access denied: use sudo tailscale set --operator=$USER", 1)
    )
    with pytest.raises(ErrorAcceso) as e2:
        s.tailscale_servir(8790)
    assert e2.value.codigo == "tailscale-operador"
    monkeypatch.setattr(m.subprocess, "run", correr("", 0))
    s.tailscale_servir(8790)


def test_tunel_lee_lo_que_dijo_cloudflared(tmp_path: Path, monkeypatch: Any) -> None:
    s = SistemaReal(home=tmp_path)
    monkeypatch.setattr(s, "servicio_activo", lambda: True)
    log = tmp_path / "cloudflared.log"
    assert s.tunel(log)["estado"] == "arrancando"  # aún sin registro
    log.write_text("INF Starting tunnel\nINF Registered tunnel connection connIndex=0\n")
    assert s.tunel(log)["estado"] == "conectado"
    log.write_text("ERR Unauthorized: Invalid tunnel secret\n")
    assert s.tunel(log)["codigo"] == "token-rechazado"
    log.write_text("ERR failed: dial tcp: lookup region1.v2.argotunnel.com: no such host\n")
    assert s.tunel(log)["codigo"] == "sin-conexion"
    monkeypatch.setattr(s, "servicio_activo", lambda: False)
    assert s.tunel(log)["codigo"] == "parado"


def test_cambiar_de_direccion_deja_la_vieja_hasta_que_la_nueva_responde(entorno: Any) -> None:
    c, sis, acceso, _ = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", token=TOKEN)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com")
    acceso.esperar()
    # la nueva no responde: el túnel sigue y la vieja sigue entrando
    sis.responde_con = {"responde": False, "login": False, "codigo": "no-responde"}
    r = _post(c, h, "/api/acceso", modo="cloudflare", host="otra.midominio.com")
    assert r.status_code == 200 and r.json()["cloudflare"]["hostPrevio"] == "b.midominio.com"
    acceso.esperar()
    e = c.get("/api/acceso").json()
    assert e["modo"] == "cloudflare" and e["comprobacion"]["estado"] == "error"
    assert set(acceso.hosts()) == {"otra.midominio.com", "b.midominio.com"}
    # al responder la nueva, la vieja sale de la lista
    sis.responde_con = {"responde": True, "login": True, "detalle": "ok"}
    _post(c, h, "/api/acceso/comprobar")
    acceso.esperar()
    e = c.get("/api/acceso").json()
    assert e["cloudflare"]["hostPrevio"] is None and acceso.hosts() == ["otra.midominio.com"]


def test_cancelar_un_cambio_de_direccion_vuelve_a_la_vieja_sin_tocar_el_tunel(entorno: Any) -> None:
    c, sis, acceso, _ = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", token=TOKEN)
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com")
    acceso.esperar()
    sis.responde_con = {"responde": False, "login": False, "codigo": "no-responde"}
    _post(c, h, "/api/acceso", modo="cloudflare", host="otra.midominio.com")
    acceso.esperar()
    sis.responde_con = {"responde": True, "login": True, "detalle": "ok"}
    r = _post(c, h, "/api/acceso/cancelar")
    assert r.status_code == 200
    acceso.esperar()
    e = c.get("/api/acceso").json()
    assert e["modo"] == "cloudflare" and e["cloudflare"]["host"] == "b.midominio.com"
    assert e["cloudflare"]["hostPrevio"] is None and sis.servicio is not None
    assert acceso.hosts() == ["b.midominio.com"]


def test_cancelar_la_primera_conexion_deja_el_tunel_y_el_token(entorno: Any) -> None:
    c, sis, acceso, carpeta = entorno
    h = _login(c)
    _post(c, h, "/api/acceso", modo="cloudflare", token=TOKEN)
    sis.responde_con = {"responde": False, "login": False, "codigo": "no-responde"}
    _post(c, h, "/api/acceso", modo="cloudflare", host="b.midominio.com")
    acceso.esperar()
    r = _post(c, h, "/api/acceso/cancelar", direccion=True)
    assert r.status_code == 200
    e = c.get("/api/acceso").json()
    assert e["modo"] == "cloudflare" and e["cloudflare"]["host"] is None
    assert e["cloudflare"]["tokenFin"] == TOKEN[-4:] and e["comprobacion"] is None
    assert sis.servicio is not None and acceso.hosts() == []
    # sin «direccion» sigue siendo quitar el túnel entero
    _post(c, h, "/api/acceso/cancelar")
    assert sis.servicio is None and not (carpeta / "secretos" / "cloudflare.token").exists()
