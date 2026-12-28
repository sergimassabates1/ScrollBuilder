"""Las rutas HTTP de `bandeja.llamada_ext` en una bandeja sin nada de quien la empezó: login, CSRF,
409 sin clave, sin sí o con el tope pasado, el ticket de Qwen de un solo uso y lo que una extensión
suma por `Extension.llamada` (una herramienta con su ruta, consultas y qué hacer al colgar). El
motor de Qwen es de mentira: nada sale del equipo."""

import asyncio
import json
import queue
import threading
import tomllib
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro
from bandeja.integraciones_ext import extension as integraciones_ext
from bandeja.llamada import gemini, live, openrouter, qwen
from bandeja.llamada.ganchos import AporteLlamada, ConsultaVoz, HerramientaVoz
from bandeja.llamada_ext import extension as llamada_ext
from bandeja.store import Store

PASS = "una-contraseña-larga"
CLAVE = "clave-de-prueba-4321"


class Mundo:
    def __init__(self, tmp_path: Path, *extensiones: Extension) -> None:
        self.store = Store(tmp_path / "t.db")
        self.claves = tmp_path / "cfg" / "integraciones.json"
        crear_usuario(tmp_path / "auth.json", "ana", PASS)
        cfg = Config.model_validate(
            {
                "hosts": ["testserver"],
                "data_dir": str(tmp_path / "datos"),
                "adjuntos_dir": str(tmp_path / "local" / "adjuntos"),
                "opencode_claves": str(tmp_path / "cfg" / "integraciones.json"),
            }
        )
        static = tmp_path / "web"
        static.mkdir()
        (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
        app = crear_app(
            self.store,
            None,  # type: ignore[arg-type]
            Auth(tmp_path / "auth.json"),
            cfg,
            static_dir=static,
            usuario="ana",
            registro=Registro([integraciones_ext(cfg), llamada_ext(cfg), *extensiones]),
        )
        self.c = TestClient(app, base_url="https://testserver")

    def entrar(self) -> None:
        r = self.c.post("/login", json={"usuario": "ana", "password": PASS})
        assert r.status_code == 200
        self.c.headers["x-csrf"] = r.json()["csrf"]

    def clave(self, proveedor: str, **mas: Any) -> None:
        r = self.c.post(f"/api/integraciones/{proveedor}", json={"clave": CLAVE, **mas})
        assert r.status_code == 200, r.text

    def retirar(self, proveedor: str, como: str) -> None:
        ruta = f"/api/integraciones/{proveedor}"
        r = (
            self.c.post(ruta, json={"consentimiento": False})
            if como == "si"
            else self.c.delete(ruta)
        )
        assert r.status_code == 200, r.text

    def token(self, modelo: str = "qwen") -> Any:
        return self.c.post("/api/llamada/live/token", json={"modelo": modelo})


@pytest.fixture
def mundo(tmp_path: Path) -> Mundo:
    m = Mundo(tmp_path)
    m.entrar()
    return m


@pytest.mark.parametrize(
    ("metodo", "ruta"),
    [
        ("post", "/api/llamada/live/token"),
        ("post", "/api/llamada/live/mazo"),
        ("post", "/api/llamada/live/fin"),
        ("get", "/api/llamadas"),
        ("get", "/api/llamada/motores"),
        ("get", "/api/llamada/live/eventos-store?llamada=ll-1"),
    ],
)
def test_sin_sesion_no_hay_nada(tmp_path: Path, metodo: str, ruta: str) -> None:
    assert getattr(Mundo(tmp_path).c, metodo)(ruta).status_code == 401


def test_el_selector_ofrece_los_motores_sin_el_de_pruebas(tmp_path: Path) -> None:
    m = Mundo(tmp_path)
    m.entrar()
    assert m.c.get("/api/llamada/motores").json() == [
        {"id": "gemini", "nombre": "Gemini Live"},
        {"id": "qwen", "nombre": "Qwen Omni"},
        {"id": "openrouter", "nombre": "OpenRouter"},
    ]


def test_una_instalacion_sin_extras_sabe_servir_websocket() -> None:
    """Si `websockets` vuelve a un extra, uvicorn responde 404 y la llamada con Qwen u OpenRouter no
    conecta. Se mira el `pyproject`: el entorno de pruebas puede llevar extras."""
    proyecto = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert any(d.startswith("websockets") for d in proyecto["project"]["dependencies"])


def test_escribir_pide_el_csrf(mundo: Mundo) -> None:
    del mundo.c.headers["x-csrf"]
    r = mundo.c.post("/api/llamada/live/token", json={})
    assert (r.status_code, r.json()) == (403, {"error": "csrf"})


@pytest.mark.parametrize("modelo", ["gemini", "qwen"])
def test_sin_clave_409(mundo: Mundo, modelo: str) -> None:
    r = mundo.token(modelo)
    assert (r.status_code, r.json()["error"]) == (409, "sin_clave")


def test_con_clave_pero_sin_el_si_409(mundo: Mundo) -> None:
    mundo.clave("qwen")
    r = mundo.token()
    assert (r.status_code, r.json()["error"]) == (409, "sin_consentimiento")
    assert mundo.store.list(live.COLECCION) == []


def test_pasado_el_tope_del_mes_409(mundo: Mundo) -> None:
    mundo.clave("qwen", consentimiento=True, topeEur=1)
    mundo.store.set(
        live.COLECCION,
        "ll-cara",
        {"motor": qwen.MODELO, "inicio": datetime.now(UTC).isoformat(), "coste_eur": 50},
        None,
    )
    r = mundo.token()
    assert (r.status_code, r.json()["error"]) == (409, "tope")


def test_el_ticket_de_qwen_abre_el_puente_una_sola_vez(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    visto: dict[str, Any] = {}

    async def puente_falso(ws: Any, setup: Mapping[str, Any], clave: str, **_: Any) -> None:
        visto.update(clave=clave, hay_setup="systemInstruction" in setup)
        await ws.send_text('{"setupComplete": {}}')
        await ws.close()

    monkeypatch.setattr(qwen, "puente", puente_falso)
    mundo.clave("qwen", consentimiento=True)
    datos = mundo.token().json()
    assert datos["ws"] == "/api/llamada/live/qwen" and CLAVE not in str(datos)
    url = f"/api/llamada/live/qwen?ticket={datos['token']}"
    with mundo.c.websocket_connect(url) as ws:
        assert ws.receive_json() == {"setupComplete": {}}
    assert visto == {"clave": CLAVE, "hay_setup": True}
    with pytest.raises(WebSocketDisconnect) as exc, mundo.c.websocket_connect(url):
        pass
    assert exc.value.code == 4401


PUENTES = [("qwen", "qwen", qwen), ("openrouter", "openrouter-voz", openrouter)]


@pytest.mark.parametrize("como", ["si", "clave"])
@pytest.mark.parametrize(("modelo", "integracion", "motor"), PUENTES)
def test_retirar_el_si_anula_el_ticket_ya_emitido(
    mundo: Mundo,
    monkeypatch: pytest.MonkeyPatch,
    modelo: str,
    integracion: str,
    motor: Any,
    como: str,
) -> None:
    conectadas: list[str] = []

    async def puente_falso(ws: Any, setup: Mapping[str, Any], clave: str, **_: Any) -> None:
        conectadas.append(clave)

    monkeypatch.setattr(motor, "puente", puente_falso)
    mundo.clave(integracion, consentimiento=True)
    datos = mundo.token(modelo).json()
    mundo.retirar(integracion, como)
    url = f"{datos['ws']}?ticket={datos['token']}"
    with pytest.raises(WebSocketDisconnect) as exc, mundo.c.websocket_connect(url):
        pass
    assert exc.value.code == 4401 and conectadas == []


class Nube:
    def __init__(self) -> None:
        self.enviados: list[str] = []

    def abrir(self, *_: Any) -> "Nube":
        return self

    async def __aenter__(self) -> "Nube":
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def send(self, crudo: str) -> None:
        self.enviados.append(crudo)

    async def __aiter__(self) -> AsyncIterator[str]:
        yield '{"type": "session.updated"}'
        await asyncio.Event().wait()


def recibir(ws: Any, limite_s: float = 10) -> Any:
    """`receive_json` con tope: si el puente no corta, el test falla en vez de quedarse esperando."""
    caja: queue.Queue[Any] = queue.Queue()

    def leer() -> None:
        try:
            caja.put(ws.receive_json())
        except BaseException as exc:  # el cierre del WebSocket llega así
            caja.put(exc)

    threading.Thread(target=leer, daemon=True).start()
    try:
        dado = caja.get(timeout=limite_s)
    except queue.Empty:
        pytest.fail(f"el puente no ha contestado ni cerrado en {limite_s} s")
    if isinstance(dado, BaseException):
        raise dado
    return dado


@pytest.mark.parametrize(("modelo", "integracion", "motor"), PUENTES)
def test_cambiar_de_clave_corta_la_llamada_aunque_no_se_vea_el_hueco(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch, modelo: str, integracion: str, motor: Any
) -> None:
    nube = Nube()
    monkeypatch.setattr(motor, "abrir", nube.abrir)
    monkeypatch.setattr(openrouter, "modelos", lambda _: {})
    mundo.clave(integracion, consentimiento=True)
    datos = mundo.token(modelo).json()
    with mundo.c.websocket_connect(f"{datos['ws']}?ticket={datos['token']}") as ws:
        assert recibir(ws) == {"setupComplete": {}}
        mundo.clave(integracion)  # otra clave sin pasar por «sin clave»
        with pytest.raises(WebSocketDisconnect) as exc:
            recibir(ws)
    assert exc.value.code == 4403


def test_el_permiso_de_gemini_vale_solo_para_la_clave_con_la_que_se_emitio(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gemini, "postear_real", lambda *_: {"name": "token-de-prueba"})
    mundo.clave("gemini", consentimiento=True)
    huella = mundo.token("gemini").json()["huella"]

    def vigente() -> bool:
        ruta = f"/api/llamada/live/permiso?modelo=gemini&huella={huella}"
        return bool(mundo.c.get(ruta).json()["vigente"])

    assert huella and vigente()
    mundo.clave("gemini")
    assert not vigente()


@pytest.mark.parametrize("como", ["si", "clave"])
@pytest.mark.parametrize(("modelo", "integracion", "motor"), PUENTES)
def test_retirar_el_si_corta_la_llamada_en_marcha(
    mundo: Mundo,
    monkeypatch: pytest.MonkeyPatch,
    modelo: str,
    integracion: str,
    motor: Any,
    como: str,
) -> None:
    nube = Nube()
    monkeypatch.setattr(motor, "abrir", nube.abrir)
    monkeypatch.setattr(openrouter, "modelos", lambda _: {})
    mundo.clave(integracion, consentimiento=True)
    datos = mundo.token(modelo).json()
    audio = {"realtimeInput": {"audio": {"data": "AAAA" * 800}}}
    with mundo.c.websocket_connect(f"{datos['ws']}?ticket={datos['token']}") as ws:
        assert recibir(ws) == {"setupComplete": {}}
        mundo.retirar(integracion, como)
        antes = len(nube.enviados)
        ws.send_json(audio)
        with pytest.raises(WebSocketDisconnect) as exc:
            recibir(ws)
    assert exc.value.code == 4403
    assert len(nube.enviados) == antes


@pytest.mark.parametrize("como", ["si", "clave"])
def test_retirado_mientras_google_contesta_no_entrega_el_token(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    def google(*_: Any) -> dict[str, Any]:
        datos = json.loads(mundo.claves.read_text())
        datos["proveedores"]["gemini"].pop("clave" if como == "clave" else "consentimiento")
        mundo.claves.write_text(json.dumps(datos))
        return {"name": "token-de-prueba"}

    mundo.clave("gemini", consentimiento=True)
    monkeypatch.setattr(gemini, "postear_real", google)
    r = mundo.token("gemini")
    assert (r.status_code, r.json()["error"]) == (409, "sin_consentimiento")
    assert mundo.store.list(live.COLECCION) == []


def test_una_extension_suma_su_herramienta_sus_consultas_y_el_colgar(tmp_path: Path) -> None:
    colgadas: list[Mapping[str, Any]] = []

    def llamar(_n: Nucleo, argumentos: Mapping[str, Any]) -> dict[str, Any]:
        return {"ok": True, "texto": f"riego {argumentos['zona']}"}

    def aporte(_n: Nucleo) -> AporteLlamada:
        return AporteLlamada(
            herramientas=[
                HerramientaVoz("regar", {"name": "regar", "description": "Riega."}, llamar, 1)
            ],
            consultas=[
                ConsultaVoz("huerto", "`huerto`: cómo está.", lambda _n, _a: "Huerto regado."),
                ConsultaVoz("en_marcha", "`en_marcha`: el riego.", lambda _n, _a: "Riego parado."),
            ],
            al_colgar=lambda _n, llamada: colgadas.append(llamada),
        )

    m = Mundo(tmp_path, Extension(nombre="huerto", llamada=aporte))
    m.entrar()
    r = m.c.post("/api/llamada/live/regar", json={"zona": "norte"})
    assert r.json() == {"ok": True, "texto": "riego norte"}
    consulta = "/api/llamada/live/consulta"
    assert m.c.post(consulta, json={"que": "huerto"}).json() == {"texto": "Huerto regado."}
    en_marcha = m.c.post(consulta, json={"que": "en_marcha"}).json()["texto"]
    assert en_marcha.endswith(" Riego parado.") and "Tareas en marcha" in en_marcha
    assert m.c.post("/api/llamada/live/fin", json={"segundos": 3}).status_code == 200
    assert [d["segundos"] for d in colgadas] == [3]
