"""Errores que nadie cuenta: solo dónde y de qué tipo, y solo con el sí al aviso nuevo."""

from __future__ import annotations

import asyncio
import concurrent.futures
import importlib
import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import errores, telemetria
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Extension, Registro
from bandeja.store import Store
from bandeja.telemetria import Responsable, Telemetria

PASS = "una-contraseña-larga"
SECRETO = "/home/ana/secreto: hola, soy Ana"
RESP = Responsable(
    nombre="Ana Ejemplo",
    contacto="privacidad@ejemplo.com",
    endpoint="https://telemetria.ejemplo.com",
    encargado="Proveedor de ejemplo",
)


class Reloj:
    t = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.t


class Falso:
    def __init__(self) -> None:
        self.envios: list[bytes] = []

    def enviar(self, url: str, cuerpo: bytes) -> None:
        self.envios.append(cuerpo)

    def borrar(self, url: str, id_: str) -> None: ...

    def leer(self, url: str) -> bytes:
        return b"{}"


def _tel(tmp: Path, reloj: Reloj | None = None, falso: Falso | None = None) -> Telemetria:
    return Telemetria(tmp, responsable=RESP, transporte=falso or Falso(), ahora=reloj or Reloj())


def _guardado(t: Telemetria) -> dict[str, Any]:
    return dict(json.loads(t.ruta.read_text())["errores"]) if t.ruta.exists() else {}


def _romper(exc: BaseException) -> None:
    """Lanza `exc` desde código «del paquete» y la anota como lo hace una red de seguridad."""
    codigo = compile("raise exc", str(errores.PAQUETE / "runner.py"), "exec")
    try:
        exec(codigo, {"exc": exc})
    except BaseException:
        logging.getLogger("bandeja.prueba").exception("fallo: %s", SECRETO)


@pytest.fixture
def enganchado(tmp_path: Path) -> Any:
    reloj, falso = Reloj(), Falso()
    t = _tel(tmp_path, reloj, falso)
    t.activar()
    quitar = errores.instalar(t.error)
    yield t, reloj, falso
    quitar()


def test_sin_el_si_al_aviso_nuevo_no_se_guarda_nada(tmp_path: Path) -> None:
    """Si se cuenta con un sí antiguo, se trata un dato que la persona no aceptó."""
    t = _tel(tmp_path)
    t.error("runner", "KeyError")  # sin decidir
    assert not t.ruta.exists()
    t.activar()
    d = json.loads(t.ruta.read_text())
    d["aviso"] = telemetria.AVISO_ERRORES - 1
    t.ruta.write_text(json.dumps(d))
    t.error("runner", "KeyError")
    assert _guardado(t) == {} and t.pregunta() is True
    t.rechazar()
    t.error("runner", "KeyError")
    assert _guardado(t) == {}


def test_ni_el_mensaje_ni_la_ruta_se_guardan_ni_se_envian(enganchado: Any) -> None:
    t, reloj, falso = enganchado
    _romper(KeyError(SECRETO))
    assert _guardado(t) == {"2026-12-15": {"runner KeyError": 1}}
    reloj.t += timedelta(days=1)
    t.enviar()
    [ev] = [e for e in json.loads(falso.envios[0])["eventos"] if e["e"] == "errores_dia"]
    assert ev["n"] == [{"donde": "runner", "tipo": "KeyError", "veces": 1}]
    assert "ana" not in t.ruta.read_text().lower().replace("ana ejemplo", "")
    assert b"ana" not in falso.envios[0] and b"secreto" not in falso.envios[0]
    assert _guardado(t) == {}  # enviado: no sale dos veces


def test_con_el_fichero_ocupado_se_pierde_la_cuenta_en_vez_de_colgarse(tmp_path: Path) -> None:
    """Si `error()` espera el cerrojo que su propio hilo ya tiene, la app se para para siempre."""
    t = _tel(tmp_path)
    t.activar()

    def anotar_dentro() -> None:
        with t._abierto():
            t.error("runner", "KeyError")

    hilo = threading.Thread(target=anotar_dentro, daemon=True)
    hilo.start()
    hilo.join(5)
    assert not hilo.is_alive() and _guardado(t) == {}
    t.error("runner", "KeyError")
    assert list(_guardado(t).values()) == [{"runner KeyError": 1}]


def test_un_bucle_de_fallos_no_infla_la_cuenta(tmp_path: Path) -> None:
    t = _tel(tmp_path)
    t.activar()
    for _ in range(telemetria.ERRORES_MAX_VECES + 20):
        t.error("runner", "KeyError")
    for donde in errores.MODULOS[:40]:
        t.error(donde, "TypeError")
    [dia] = _guardado(t).values()
    assert dia["runner KeyError"] == telemetria.ERRORES_MAX_VECES
    assert len(dia) == telemetria.ERRORES_MAX_PARES


@pytest.mark.parametrize(
    "exc",
    [
        ConnectionError(),
        TimeoutError(),
        type("HTTPException", (Exception,), {})(),
        OSError(101, "Network is unreachable"),
        OSError(113, "No route to host"),
        concurrent.futures.CancelledError(),
        asyncio.IncompleteReadError(b"", 1),
        ExceptionGroup("cortes", [ConnectionError(), TimeoutError()]),
    ],
)
def test_los_errores_esperados_no_cuentan(enganchado: Any, exc: Exception) -> None:
    _romper(exc)
    assert _guardado(enganchado[0]) == {}


def test_lo_ajeno_cuenta_como_extension_sin_su_nombre(enganchado: Any, tmp_path: Path) -> None:
    ajeno = tmp_path / "mi_extension_privada.py"
    propia = type("MiErrorPrivado", (Exception,), {})
    try:
        exec(compile("raise propia()", str(ajeno), "exec"), {"propia": propia})
    except Exception:
        logging.getLogger("bandeja.extensiones").exception("extensión %s", "privada")
    [dia] = _guardado(enganchado[0]).values()
    assert dia == {"extension otro": 1}


def test_una_extension_instalada_entre_las_librerias_cuenta_como_extension(
    enganchado: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si no se reconoce, su fallo se apunta al módulo propio que la llamó."""
    paquete = tmp_path / "ext_de_ana"
    paquete.mkdir()
    (paquete / "__init__.py").write_text("def romper():\n    raise KeyError(1)\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(errores, "_LIBRERIAS", (*errores._LIBRERIAS, str(tmp_path)))
    monkeypatch.setattr(errores, "_AJENOS", set())
    modulo = importlib.import_module("ext_de_ana")
    errores.marcar_extensiones([Extension(nombre="ana", al_arrancar=modulo.romper)])
    try:
        modulo.romper()
    except KeyError:
        logging.getLogger("bandeja.extensiones").exception("extensión")
    [dia] = _guardado(enganchado[0]).values()
    assert dia == {"extension KeyError": 1}


def test_los_500_de_uvicorn_y_los_hilos_que_mueren_cuentan_una_vez(
    enganchado: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uvicorn no propaga al raíz: sin engancharlo aparte, los 500 no se ven."""
    log = logging.getLogger("uvicorn")
    antes, log.propagate = log.propagate, False
    try:
        try:
            raise ZeroDivisionError(SECRETO)
        except ZeroDivisionError:
            logging.getLogger("uvicorn.error").exception("Exception in ASGI application")
    finally:
        log.propagate = antes

    def morir() -> None:
        raise ValueError(SECRETO)

    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    quitar = errores.instalar(enganchado[0].error)
    hilo = threading.Thread(target=morir)
    hilo.start()
    hilo.join()
    quitar()
    [dia] = _guardado(enganchado[0]).values()
    assert sorted(v for v in dia.values()) == [1, 1]
    assert {k.split()[1] for k in dia} == {"ZeroDivisionError", "ValueError"}


def test_contar_un_fallo_nunca_rompe_a_quien_lo_anota() -> None:
    def rota(donde: str, tipo: str) -> None:
        logging.getLogger("bandeja.prueba").error("otro", exc_info=ValueError())
        raise OSError("disco lleno")

    quitar = errores.instalar(rota)
    try:
        _romper(KeyError())  # ni lanza ni recurre
    finally:
        quitar()


def test_la_lista_de_modulos_esta_al_dia() -> None:
    """Un módulo nuevo sin apuntar contaría como «otro» y no se sabría dónde falla. Al añadirlo,
    cópialo también al `validar.js` del servidor de telemetría."""
    reales = {p.stem for p in errores.PAQUETE.glob("*.py") if not p.stem.startswith("__")}
    reales |= {p.parent.name for p in errores.PAQUETE.glob("*/__init__.py")}
    assert reales <= set(errores.MODULOS)
    assert list(errores.MODULOS) == sorted(errores.MODULOS), "en orden: así dos PR no chocan"


def test_la_web_pide_sesion_y_csrf_limita_y_no_guarda_texto(tmp_path: Path) -> None:
    crear_usuario(tmp_path / "auth.json", "ana", PASS)
    cfg = Config.model_validate({"hosts": ["testserver"], "data_dir": str(tmp_path / "datos")})
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    t = _tel(tmp_path / "datos")
    t.activar()
    app = crear_app(
        Store(tmp_path / "t.db"),
        None,  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=static,
        registro=Registro(),
        telemetria=t,
    )
    c = TestClient(app, base_url="https://testserver")
    dato = {"donde": "web:chat", "tipo": "TypeError"}
    assert c.post("/api/telemetria/error", json=dato).status_code == 401
    r = c.post("/login", json={"usuario": "ana", "password": PASS})
    assert c.post("/api/telemetria/error", json=dato).status_code == 403
    h = {"x-csrf": r.json()["csrf"]}
    libre = {"donde": "runner", "tipo": SECRETO, "mensaje": SECRETO}
    assert c.post("/api/telemetria/error", json=libre, headers=h).status_code == 204
    for _ in range(50):
        assert c.post("/api/telemetria/error", json=dato, headers=h).status_code == 204
    [dia] = _guardado(t).values()
    assert dia == {"otro otro": 1, "web:chat TypeError": 29}
    assert "secreto" not in t.ruta.read_text()
