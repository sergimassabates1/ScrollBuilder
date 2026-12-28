"""Entrar con una cuenta: solo la cuenta que vinculó esta bandeja abre, solo desde el navegador que
empezó, y en un dispositivo nuevo, si se enciende, hace falta además la contraseña."""

import asyncio
import json
import stat
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from starlette.testclient import TestClient
from test_acceso import PASS, SistemaFalso, _login, _post

from bandeja import cli
from bandeja.acceso import Acceso
from bandeja.app import COOKIE, crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config, cargar_config
from bandeja.cuentas import Cuentas, ErrorCuenta, _reto
from bandeja.store import Store

SERVICIO = "https://cuentas.ejemplo.com"


class ServicioFalso:
    """Lo mínimo del servicio: abre flujos y dice que ha entrado `quien`."""

    def __init__(self) -> None:
        self.quien = "cuenta-ana"
        self.flujos: list[dict[str, Any]] = []
        self.llaves: dict[str, str] = {}
        self.responde: int | None = None
        self.tunel = False  # ¿abre túneles este servicio?

    def __call__(
        self, metodo: str, url: str, cuerpo: dict[str, Any] | None, llave: str | None
    ) -> tuple[int, dict[str, Any]]:
        ruta = url.removeprefix(SERVICIO)
        if self.responde:
            return self.responde, {}
        if ruta == "/v1/equipo":
            return (204, {}) if self.llaves.pop(llave or "", None) else (401, {})
        assert cuerpo is not None
        if ruta == "/v1/tunel":
            if not self.tunel:
                return 404, {}
            return 200, {"host": "b-0a1b.ejemplo.com", "token": "eyJ" + "t" * 40}
        if ruta == "/v1/flujos":
            if cuerpo["tipo"] == "entrar" and llave not in self.llaves:
                return 401, {}
            self.flujos.append(cuerpo)
            return 200, {"url": f"{SERVICIO}/entrar?flujo={cuerpo['estado']}"}
        f = next(f for f in self.flujos if f["reto"] == _reto(cuerpo["verificador"]))
        r = {"tipo": f["tipo"], "cuenta": self.quien, "correo": "ana@ejemplo.com"}
        if f["tipo"] == "vincular":
            nueva = f"llave-{len(self.flujos)}"
            self.llaves[nueva] = self.quien
            r |= {"equipo": "e1", "llave": nueva}
        return 200, r


@pytest.fixture
def servicio() -> ServicioFalso:
    return ServicioFalso()


@pytest.fixture
def app(tmp_path: Path, servicio: ServicioFalso) -> Any:
    return _app(tmp_path, servicio)


def _app(
    tmp_path: Path,
    servicio: Any,
    hosts: Sequence[str] = (),
    cuentas_url: str = SERVICIO,
    cuentas: Cuentas | None = None,
) -> Any:
    carpeta = tmp_path / "cfg"
    crear_usuario(carpeta / "auth.json", "ana", PASS)
    cfg = Config.model_validate(
        {
            "hosts": ["testserver", "127.0.0.1", *hosts],
            "auth_path": str(carpeta / "auth.json"),
            "cuentas_url": cuentas_url,
        }
    )
    static = tmp_path / "web"
    static.mkdir()
    for f in ("index.html", "cuenta.html"):
        (static / f).write_text("<!doctype html><title>Bandeja</title>")
    acceso = Acceso(carpeta, 8790, SistemaFalso(), espera=lambda s: None, reintentos=1)
    app = crear_app(
        Store(tmp_path / "t.db"),
        object(),  # type: ignore[arg-type]
        Auth(carpeta / "auth.json"),
        cfg,
        static_dir=static,
        usuario="ana",
        acceso=acceso,
        cuentas=cuentas or Cuentas(carpeta, cuentas_url, pedir=servicio),
    )
    app.acceso_de_prueba = acceso
    return app


def _nav(app: Any, base: str = "https://testserver") -> TestClient:
    return TestClient(app, base_url=base)


def _vuelta(c: TestClient, url: str) -> Any:
    estado = parse_qs(urlsplit(url).query)["flujo"][0]
    return c.post("/cuenta/canje", json={"codigo": "c", "estado": estado})


def _vincular(app: Any) -> tuple[TestClient, dict[str, str]]:
    c = _nav(app)
    h = _login(c)
    r = _post(c, h, "/api/cuenta/vincular")
    assert r.status_code == 200, r.text
    v = _vuelta(c, r.json()["url"])
    assert v.status_code == 200
    return c, {"x-csrf": v.json()["csrf"]}  # al vincular se abre una sesión nueva


def _vincular_con_password(app: Any) -> tuple[TestClient, dict[str, str]]:
    c, h = _vincular(app)
    assert c.patch("/api/cuenta", json={"pedirPassword": True}, headers=h).status_code == 200
    return c, h


def _entrar(c: TestClient) -> Any:
    r = c.post("/cuenta/entrar", json={})
    assert r.status_code == 200, r.text
    return _vuelta(c, r.json()["url"])


def test_vincular_deja_el_equipo_accesible_desde_fuera(app: Any, servicio: ServicioFalso) -> None:
    servicio.tunel = True
    acceso, sistema = app.acceso_de_prueba, app.acceso_de_prueba.sistema
    sistema.cloudflared = False  # equipo limpio: ni el programa
    c, h = _vincular(app)
    acceso.esperar_solo()
    assert sistema.llamadas[:2] == ["descargar", "instalar"]
    assert c.get("/api/cuenta").json()["fuera"] == {"url": "https://b-0a1b.ejemplo.com"}
    # Desde el móvil, por el host nuevo: la bandeja lo admite y pide entrar.
    movil = _nav(app, "https://b-0a1b.ejemplo.com")
    assert movil.get("/api/yo").status_code == 401
    assert "csrf" in _entrar(movil).json()
    _post(c, h, "/api/cuenta/desvincular")
    assert acceso.fuera() is None and sistema.servicio is None
    assert movil.get("/api/yo").status_code == 400  # el host ya no vale


def test_quitar_el_equipo_mientras_se_prepara_no_deja_el_tunel_abierto(
    app: Any, servicio: ServicioFalso
) -> None:
    servicio.tunel = True
    acceso, sistema = app.acceso_de_prueba, app.acceso_de_prueba.sistema
    sistema.cloudflared = False
    descargando, seguir = threading.Event(), threading.Event()

    def descarga_lenta() -> None:
        descargando.set()
        assert seguir.wait(5)
        sistema.cloudflared = True

    sistema.cloudflared_descargar = descarga_lenta
    c, h = _vincular(app)
    assert descargando.wait(5)
    _post(c, h, "/api/cuenta/desvincular")
    seguir.set()
    acceso.esperar_solo()
    assert "instalar" not in sistema.llamadas and sistema.servicio is None
    assert acceso.fuera() is None and acceso.estado()["modo"] == "local"


def test_quitar_el_equipo_a_medio_cambiar_de_acceso_apaga_el_tunel(
    app: Any, servicio: ServicioFalso
) -> None:
    servicio.tunel = True
    acceso, sistema = app.acceso_de_prueba, app.acceso_de_prueba.sistema
    c, h = _vincular(app)
    acceso.esperar_solo()
    sistema.responde_con = {"responde": False, "login": False, "codigo": "no-responde"}
    acceso.tailscale()  # no responde: el túnel de la cuenta sigue en marcha
    acceso.esperar()
    assert sistema.servicio is not None
    _post(c, h, "/api/cuenta/desvincular")
    assert sistema.servicio is None and acceso.estado()["anterior"] is None


def test_con_un_servicio_sin_tuneles_se_dice_como_entrar(app: Any) -> None:
    acceso = app.acceso_de_prueba
    c, h = _vincular(app)
    acceso.esperar_solo()
    assert c.get("/api/cuenta").json()["fuera"] == {"sinTunel": "1"}
    _post(c, h, "/api/cuenta/acceso")
    acceso.esperar_solo()
    assert c.get("/api/cuenta").json()["fuera"] == {"sinTunel": "1"}


def test_el_tunel_automatico_no_pisa_un_acceso_puesto_a_mano(
    app: Any, servicio: ServicioFalso
) -> None:
    servicio.tunel = True
    acceso = app.acceso_de_prueba
    acceso.tailscale()
    c, _ = _vincular(app)
    acceso.esperar_solo()
    assert c.get("/api/cuenta").json()["fuera"] is None
    assert acceso.estado()["modo"] == "tailscale" and acceso.sistema.servicio is None


def test_con_un_host_publico_en_la_config_no_se_abre_otro(
    tmp_path: Path, servicio: ServicioFalso
) -> None:
    servicio.tunel = True
    con_host = _app(tmp_path, servicio, hosts=["bandeja.ejemplo.com"])
    _vincular(con_host)
    con_host.acceso_de_prueba.esperar_solo()
    assert con_host.acceso_de_prueba.sistema.servicio is None


def test_dispositivo_nuevo_pide_la_contrasena_una_vez(app: Any) -> None:
    _vincular_con_password(app)
    movil = _nav(app)
    assert _entrar(movil).json() == {"falta": "password"}
    assert movil.get("/api/yo").status_code == 401
    assert movil.post("/cuenta/confirmar", json={"password": "no es"}).status_code == 401
    assert movil.post("/cuenta/confirmar", json={"password": PASS}).status_code == 200
    assert movil.get("/api/yo").status_code == 200
    del movil.cookies[COOKIE]  # la sesión caduca, el dispositivo ya se conoce
    assert "csrf" in _entrar(movil).json()
    assert movil.get("/api/yo").status_code == 200


def test_cerrar_sesion_olvida_el_dispositivo(app: Any) -> None:
    c, h = _vincular_con_password(app)
    r = c.post("/logout", headers=h)
    assert r.json()["salirDe"] == f"{SERVICIO}/salir"  # la sesión de la cuenta también se cierra
    assert _entrar(c).json() == {"falta": "password"}


@pytest.mark.parametrize(
    ("previa", "pide"),
    [
        (None, False),
        ({"servicio": SERVICIO}, True),  # de antes de guardar el ajuste
        ({"servicio": SERVICIO, "pedirPassword": True}, True),
        ({"servicio": "https://otro.ejemplo.com", "pedirPassword": True}, True),
        ({"servicio": SERVICIO, "pedirPassword": False}, False),
    ],
)
def test_vincular_otra_vez_conserva_si_se_pide_la_contrasena(
    app: Any, tmp_path: Path, previa: dict[str, Any] | None, pide: bool
) -> None:
    if previa is not None:
        ruta = tmp_path / "cfg" / "cuenta.json"
        ruta.write_text(json.dumps({"cuenta": "cuenta-ana", "llave": "vieja", **previa}))
    c, _ = _vincular(app)
    assert c.get("/api/cuenta").json()["pedirPassword"] is pide


@pytest.mark.parametrize("quitado_desde_el_servicio", [False, True])
def test_quitar_y_vincular_otra_vez_conserva_la_contrasena(
    app: Any, tmp_path: Path, servicio: ServicioFalso, quitado_desde_el_servicio: bool
) -> None:
    c, h = _vincular_con_password(app)
    if quitado_desde_el_servicio:
        servicio.llaves.clear()
    assert _post(c, h, "/api/cuenta/desvincular").json()["vinculada"] is False
    guardado = json.loads((tmp_path / "cfg" / "cuenta.json").read_text())
    assert guardado == {"pedirPassword": True}  # ni la cuenta ni la llave
    _vincular(app)
    assert _entrar(_nav(app)).json() == {"falta": "password"}


def test_con_el_fichero_roto_se_pide_la_contrasena(app: Any, tmp_path: Path) -> None:
    (tmp_path / "cfg" / "cuenta.json").write_text("{a medias")
    _vincular(app)
    assert _entrar(_nav(app)).json() == {"falta": "password"}


def test_de_serie_entra_directo_y_no_queda_de_confianza(app: Any) -> None:
    c, h = _vincular(app)
    movil = _nav(app)
    assert "csrf" in _entrar(movil).json()
    c.patch("/api/cuenta", json={"pedirPassword": True}, headers=h)
    assert _entrar(movil).json() == {"falta": "password"}


def test_otra_cuenta_no_entra(app: Any, servicio: ServicioFalso) -> None:
    _vincular(app)
    servicio.quien = "cuenta-bea"
    movil = _nav(app)
    assert _entrar(movil).status_code == 403
    assert movil.post("/cuenta/confirmar", json={"password": PASS}).status_code == 400
    assert movil.get("/api/yo").status_code == 401


def test_la_vuelta_solo_vale_en_el_navegador_que_empezo_y_una_vez(app: Any) -> None:
    c, _ = _vincular(app)
    url = c.post("/cuenta/entrar", json={}).json()["url"]
    assert _vuelta(_nav(app), url).status_code == 400
    assert _vuelta(c, url).status_code == 200
    assert _vuelta(c, url).status_code == 400


def test_vincular_exige_sesion_al_ir_y_al_volver(app: Any) -> None:
    c = _nav(app)
    assert c.post("/api/cuenta/vincular", json={}).status_code == 401
    h = _login(c)
    assert c.post("/api/cuenta/vincular", json={}).status_code == 403  # sin CSRF
    url = _post(c, h, "/api/cuenta/vincular").json()["url"]
    del c.cookies[COOKIE]
    assert _vuelta(c, url).status_code == 401
    assert c.get("/cuenta").json() == {"vinculada": False}


def test_confirmar_comparte_el_bloqueo_del_login(app: Any) -> None:
    _vincular_con_password(app)
    movil = _nav(app)
    _entrar(movil)
    for _ in range(5):
        assert movil.post("/cuenta/confirmar", json={"password": "x"}).status_code == 401
    assert movil.post("/cuenta/confirmar", json={"password": PASS}).status_code == 429
    r = movil.post("/login", json={"usuario": "ana", "password": PASS})
    assert r.status_code == 429


def test_el_origen_sale_del_host_permitido(app: Any, servicio: ServicioFalso) -> None:
    _vincular(app)
    assert servicio.flujos[0]["origen"] == "https://testserver"
    _nav(app, "http://127.0.0.1:8790").post("/cuenta/entrar", json={})
    assert servicio.flujos[-1]["origen"] == "http://127.0.0.1:8790"
    n = len(servicio.flujos)
    r = _nav(app).post("/cuenta/entrar", json={}, headers={"host": "malo.com"})
    assert r.status_code >= 400 and len(servicio.flujos) == n


def test_ni_la_llave_ni_los_formularios_de_fuera(app: Any, tmp_path: Path) -> None:
    c, _ = _vincular(app)
    ruta = tmp_path / "cfg" / "cuenta.json"
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    llave = json.loads(ruta.read_text())["llave"]
    assert llave not in c.get("/api/cuenta").text
    r = c.post("/cuenta/entrar", content="{}", headers={"content-type": "text/plain"})
    assert r.status_code == 400
    assert c.post("/cuenta/entrar", json={"x": "a" * 5000}).status_code == 400


def test_quitado_desde_la_cuenta_o_sin_servicio_lo_explica(
    app: Any, servicio: ServicioFalso
) -> None:
    c, _ = _vincular(app)
    servicio.responde = 503
    r = c.post("/cuenta/entrar", json={})
    assert r.status_code == 502 and "contraseña" in r.json()["error"]
    servicio.responde = None
    servicio.llaves.clear()
    r = c.post("/cuenta/entrar", json={})
    assert r.status_code == 409 and "vincúlalo" in r.json()["error"]


def test_desvincular_y_volver_a_vincular(app: Any, servicio: ServicioFalso) -> None:
    c, h = _vincular(app)
    url = _post(c, h, "/api/cuenta/vincular").json()["url"]
    h = {"x-csrf": _vuelta(c, url).json()["csrf"]}
    assert len(servicio.llaves) == 1  # la vieja se quitó del servicio
    servicio.responde = 503
    r = _post(c, h, "/api/cuenta/desvincular").json()
    assert (r["vinculada"], r["avisado"]) == (False, False)


def test_cuentas_en_el_dominio_de_marca_de_serie_y_personalizables(tmp_path: Path) -> None:
    assert Config().cuentas_url == "https://app.scrollbuilder.dev"
    assert Config.model_validate(
        {"cuentas_url": "https://cuentas.mi-dominio.example"}
    ).cuentas_url == ("https://cuentas.mi-dominio.example")
    # También se pueden apagar a mano; así no se abre ninguna conexión externa.
    assert Config.model_validate({"cuentas_url": ""}).cuentas_url == ""
    cuentas = Cuentas(tmp_path, "")
    assert not cuentas.vinculada
    with pytest.raises(ErrorCuenta):
        cuentas.iniciar("vincular", "https://a.com", "PC", "")
    with pytest.raises(ValueError):
        Config.model_validate({"cuentas_url": "http://malo.com"})


def test_cuentas_url_en_toml_real_gana_al_default_incluso_con_tablas_debajo(tmp_path: Path) -> None:
    repo = tmp_path / "demo"
    repo.mkdir()
    for valor, esperado in (
        ('""', ""),
        ('"https://cuentas.mi-dominio.example"', "https://cuentas.mi-dominio.example"),
    ):
        ruta = tmp_path / "config.toml"
        ruta.write_text(
            f'cuentas_url = {valor}\n[proyectos.demo]\nname = "Demo"\nrepo = "{repo}"\n',
            encoding="utf-8",
        )
        assert cargar_config(ruta).cuentas_url == esperado
    ruta.write_text(f'[proyectos.demo]\nname = "Demo"\nrepo = "{repo}"\n', encoding="utf-8")
    assert cargar_config(ruta).cuentas_url == "https://app.scrollbuilder.dev"


def test_el_default_de_marca_no_llama_fuera_ni_en_login_ni_en_ajustes(tmp_path: Path) -> None:
    llamadas: list[str] = []

    def espia(metodo: str, url: str, cuerpo: Any, llave: str | None) -> Any:
        llamadas.append(f"{metodo} {url}")
        raise AssertionError("llamada saliente sin vincular")

    app = _app(
        tmp_path,
        espia,
        cuentas_url="https://app.scrollbuilder.dev",
        cuentas=None,
    )
    # `_app` pasa `pedir=servicio` (aquí `espia`) al Cuentas real: si alguna ruta contacta fuera, falla.
    # Y para `cuentas_url` pasamos el default explícito, igual que Config() sin `cuentas_url`.
    assert Config().cuentas_url == "https://app.scrollbuilder.dev"
    with _nav(app) as c:
        assert c.get("/cuenta").status_code == 200
        _login(c)
        assert c.get("/api/cuenta").status_code == 200
    assert llamadas == []


def test_los_intentos_caducan_y_nadie_de_fuera_deja_sin_sitio(
    app: Any, tmp_path: Path, servicio: ServicioFalso
) -> None:
    _vincular(app)
    hora = [1000.0]
    c = Cuentas(tmp_path / "cfg", SERVICIO, pedir=servicio, clock=lambda: hora[0])

    def entrar(ip: str) -> str:
        return c.iniciar("entrar", "https://a.com", "PC", "", ip)[1]

    nav = entrar("203.0.113.9")
    estado = servicio.flujos[-1]["estado"]
    for _ in range(9):
        entrar("203.0.113.9")
    with pytest.raises(ErrorCuenta) as e:
        entrar("203.0.113.9")
    assert e.value.status == 429
    entrar("198.51.100.1")  # la dueña, desde otra dirección
    for _ in range(11):  # tras un proxy local todos son la misma dirección
        entrar("127.0.0.1")
    c.iniciar("vincular", "https://a.com", "PC", "", "203.0.113.9")
    hora[0] += 601
    with pytest.raises(ErrorCuenta):
        c.tomar(estado, nav)
    entrar("203.0.113.9")


def test_cambiar_la_contrasena_olvida_los_dispositivos(tmp_path: Path) -> None:
    ruta = tmp_path / "auth.json"
    crear_usuario(ruta, "ana", PASS)
    marca = Auth(ruta).emitir_confianza()
    assert Auth(ruta).confianza_valida(marca)
    assert not Auth(ruta).cookie_valida(marca)  # no sirve de sesión
    assert not Auth(ruta).confianza_valida(Auth(ruta).emitir_cookie())
    crear_usuario(ruta, "ana", PASS + "2")
    assert not Auth(ruta).confianza_valida(marca)


def test_avisa_una_vez_al_dia_si_el_acceso_por_la_web_se_acerca_al_tope(tmp_path: Path) -> None:
    respuesta: tuple[int, dict[str, Any]] = (200, {"dia": "2030-01-01", "hoy": 10, "aviso": False})
    pedidas: list[tuple[str, str, str | None]] = []

    def servicio(
        metodo: str, url: str, cuerpo: dict[str, Any] | None, llave: str | None
    ) -> tuple[int, dict[str, Any]]:
        pedidas.append((metodo, url, llave))
        return respuesta

    cuentas = Cuentas(tmp_path, SERVICIO, pedir=servicio)
    avisos: list[dict[str, Any]] = []
    llegan = 0

    def avisar(aviso: dict[str, Any]) -> dict[str, int]:
        if llegan:
            avisos.append(aviso)
        return {"enviados": llegan}

    assert cuentas.avisar_consumo(avisar) is True
    assert pedidas == []  # sin vincular no se pregunta
    cuentas._guardar({"servicio": SERVICIO, "llave": "llave-1", "cuenta": "c"})
    assert cuentas.avisar_consumo(avisar) is True
    assert pedidas == [("GET", f"{SERVICIO}/v1/consumo", "llave-1")]
    respuesta = (200, {"dia": "2030-01-01", "hoy": 70100, "tope": 100000, "aviso": True})
    cuentas.avisar_consumo(avisar)  # el push no llega: el día no queda por avisado
    llegan = 1
    cuentas.avisar_consumo(avisar)
    cuentas.avisar_consumo(avisar)
    assert len(avisos) == 1
    assert "70100" in avisos[0]["body"] and "100000" in avisos[0]["body"]
    respuesta = (200, {"dia": "2030-01-02", "hoy": 80000, "tope": 100000, "aviso": True})
    cuentas.avisar_consumo(avisar)
    assert len(avisos) == 2
    respuesta = (404, {})  # no es la cuenta del acceso por la web
    assert cuentas.avisar_consumo(avisar) is False
    respuesta = (500, {})
    with pytest.raises(ErrorCuenta):
        cuentas.avisar_consumo(avisar)


@pytest.mark.parametrize("cambio", ["desvincular", "sin_password"])
def test_el_aviso_de_consumo_no_deshace_lo_hecho_mientras_se_enviaba(
    tmp_path: Path, cambio: str
) -> None:
    def servicio(
        metodo: str, url: str, cuerpo: dict[str, Any] | None, llave: str | None
    ) -> tuple[int, dict[str, Any]]:
        return (204, {}) if metodo == "DELETE" else (200, {"dia": "d", "aviso": True})

    cuentas = Cuentas(tmp_path, SERVICIO, pedir=servicio)
    cuentas._guardar({"servicio": SERVICIO, "llave": "llave-1", "cuenta": "c"})

    def avisar(aviso: dict[str, Any]) -> dict[str, int]:
        if cambio == "desvincular":
            cuentas.desvincular()
        else:
            cuentas.ajustar(False)
        return {"enviados": 1}

    cuentas.avisar_consumo(avisar)
    assert cuentas.vinculada is (cambio != "desvincular")
    assert cuentas.pide_password is (cambio == "desvincular")


def test_el_bucle_de_consumo_sigue_vivo_tras_un_404(monkeypatch: pytest.MonkeyPatch) -> None:
    esperas: list[float] = []

    async def dormir(s: float) -> None:
        esperas.append(s)
        if len(esperas) == 3:
            raise asyncio.CancelledError

    class SinAcceso:
        def avisar_consumo(self, avisar: Any) -> bool:
            return False

    monkeypatch.setattr(cli.asyncio, "sleep", dormir)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(cli._bucle_consumo(SinAcceso(), type("P", (), {"avisar": None})))
    assert esperas == [3600, 86400, 86400]
