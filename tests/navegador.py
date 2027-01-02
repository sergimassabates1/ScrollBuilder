"""Ayudas para los tests de web en un navegador real (Playwright para Node).

Si `PLAYWRIGHT_NODE` (la carpeta del paquete `playwright` de Node) no está puesta, o no hay `node`, los
tests que usan `requiere_playwright` se saltan. Con `BANDEJA_CAPTURAS` guardan las capturas en esa
carpeta (si no, en una temporal). Servidor real con uvicorn, runner falso y datos ficticios.
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import threading
import time
import zlib
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from puertos import libre

import bandeja
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store
from bandeja.telemetria import Telemetria

# La web del paquete que se prueba, no la de las fuentes: con la app instalada (ci-local, SB-602) solo se
# traduce lo del paquete, y los casos en inglés salían en español.
WEB = Path(bandeja.__file__).resolve().parent / "web"
FIXTURES = Path(__file__).parent / "fixtures"
USUARIO = "ana"
CLAVE = "una-contraseña-larga"
# Chrome ordena los campos de fecha según el idioma del equipo, no el `locale` del contexto: sin fijarlo,
# un equipo en español lee como día/mes lo que los guiones teclean como mes/día (SB-681).
IDIOMA = {"LANG": "en_US.UTF-8", "LANGUAGE": "en_US", "LC_ALL": "en_US.UTF-8"}
PLAYWRIGHT = Path(os.environ["PLAYWRIGHT_NODE"]) if os.environ.get("PLAYWRIGHT_NODE") else None
# El motor de los guiones (SB-930): `SB_MOTOR=webkit` los pasa por el de Safari, como un iPhone. Ver CONTRIBUTING.md.
MOTORES = ("chromium", "webkit")
EN_WEBKIT = os.environ.get("SB_MOTOR") == "webkit"
requiere_playwright = pytest.mark.skipif(
    not (shutil.which("node") and PLAYWRIGHT and PLAYWRIGHT.is_dir()),
    reason="sin Playwright para Node (PLAYWRIGHT_NODE)",
)


class RunnerFalso:
    """Un runner que no ejecuta nada: crea la sesión y el run en el store y recuerda los adjuntos."""

    claude_bin = "/nonexistent/claude"  # las cartas se redactan siempre: que no lance el del equipo

    def __init__(self, store: Store) -> None:
        self.store = store
        self.adjuntos: list[list[dict[str, Any]] | None] = []
        self.prompts: list[str] = []

    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str:
        sid = f"s{len(self.prompts) + 1}"
        self.store.set(
            "sessions", sid, {"scope": scope, "title": title, "task": task_id, "owner": owner}, None
        )
        return sid

    async def start(
        self,
        session_id: str,
        prompt: str,
        display: str | None = None,
        adjuntos: list[dict[str, Any]] | None = None,
        responde_a: str | None = None,
        respuestas: list[dict[str, Any]] | None = None,
        tambien_responde_a: list[str] | None = None,
    ) -> str:
        self.adjuntos.append(adjuntos)
        self.prompts.append(prompt)
        rid = f"r{len(self.prompts)}"
        run: dict[str, Any] = {"session": session_id, "status": "done", "prompt": prompt}
        if responde_a:  # Lo que guarda el runner de verdad, para que el chat las marque
            run.update(
                respondeA=responde_a,
                respuestas=respuestas,
                createdAt="2099-01-01T00:00:00Z",
                **({"tambienRespondeA": tambien_responde_a} if tambien_responde_a else {}),
            )
        self.store.set("runs", rid, run, None)
        return rid

    async def subscribe(self, session_id: str) -> AsyncIterator[dict[str, Any]]:
        return
        yield {}  # pragma: no cover - hace de esto un generador vacío

    async def stop(self, session_id: str) -> int:
        return 0

    def herramientas_en_curso(self, session_id: str) -> set[str]:
        return set()


def config(tmp_path: Path) -> Config:
    """La `Config` de un servidor de prueba: un proyecto, y todo lo que escribe dentro de `tmp_path`."""
    return Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "adjuntos_dir": tmp_path / "a",
            "visuales_dir": tmp_path / "v",
            "proyectos": {"demo": {"repo": str(tmp_path), "name": "Demo"}},
        }
    )


@contextmanager
def servidor(
    tmp_path: Path,
    store: Store,
    runner: Any = None,
    registro: Registro | None = None,
    transcriptor: Any = None,
    acceso: Any = None,
    cfg: Config | None = None,
    config_ruta: Path | None = None,
    telemetria: Telemetria | None = None,
    barra: str = "clasica",
) -> Iterator[str]:
    """Levanta la bandeja en un puerto libre y devuelve su URL; la apaga al salir."""
    crear_usuario(tmp_path / "auth.json", USUARIO, CLAVE)
    # Si la copia trae a dónde enviar, la primera visita saca la tarjeta «Datos de uso» (fixed, z-index
    # 60) y tapa los clics de los guiones. Quien prueba ya decidió «No, gracias»: nada se envía.
    if telemetria is None:
        telemetria = Telemetria(tmp_path)
        telemetria.rechazar()
    # La barra de la prueba (SB-650): sin decirlo, la de siempre, que es la que recorren los guiones. `sencilla`, la de una
    # instalación nueva. Si la prueba ya puso la suya en el store, manda esa.
    if not store.get("config", "barra"):
        store.set("config", "barra", {"simple": barra == "sencilla", "ofrecer": False}, None)
    app = crear_app(
        store,
        runner,
        Auth(tmp_path / "auth.json"),
        cfg or config(tmp_path),
        config_ruta=config_ruta,
        static_dir=WEB,
        usuario=USUARIO,
        registro=registro,
        transcriptor=transcriptor,
        telemetria=telemetria,
        acceso=acceso,
    )
    puerto = libre()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning"))
    hilo = threading.Thread(target=srv.run, daemon=True)
    hilo.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    assert srv.started
    try:
        yield f"http://127.0.0.1:{puerto}/"
    finally:
        srv.should_exit = True
        hilo.join(5)


def carpeta_capturas(tmp_path: Path) -> Path:
    carpeta = Path(os.environ.get("BANDEJA_CAPTURAS") or tmp_path / "capturas")
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def sin_webkit(causa: str) -> pytest.MarkDecorator:
    """Una prueba que en WebKit no puede medir lo suyo; `causa` es lo que se vio, no lo que se supone."""
    return pytest.mark.skipif(EN_WEBKIT, reason=f"WebKit: {causa}")


def paquete_del_motor() -> Path:
    """La carpeta que cada guion carga como `playwright`: la de verdad o, con WebKit, la que lo cambia."""
    motor = os.environ.get("SB_MOTOR") or "chromium"
    if motor not in MOTORES:
        raise ValueError(f"SB_MOTOR={motor!r}: solo vale {' o '.join(MOTORES)}")
    assert PLAYWRIGHT is not None
    return FIXTURES / "motor_webkit" if motor == "webkit" else PLAYWRIGHT


def guion(
    nombre: str, url: str, carpeta: Path, timeout: int = 240, extra: list[str] | None = None
) -> dict[str, Any]:
    """Corre un guion de Playwright de `fixtures/` y devuelve el JSON de su última línea."""
    entorno = {**os.environ, **IDIOMA}
    # El Chromium de las pruebas está en inglés y la app en español: la línea que ofrece cambiar de idioma
    # (SB-938) saldría en todos los guiones. Se da por contestada salvo en el suyo.
    if nombre != "idioma_movil_navegador.js":
        previo = entorno.get("NODE_OPTIONS", "")
        entorno["NODE_OPTIONS"] = (
            f'{previo} --require "{FIXTURES / "sin_oferta_idioma.js"}"'.strip()
        )
    r = subprocess.run(
        [
            "node",
            str(FIXTURES / nombre),
            str(paquete_del_motor()),
            url,
            str(carpeta),
            *(extra or []),
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=entorno,
    )
    assert r.returncode == 0, r.stderr
    salida: dict[str, Any] = json.loads(r.stdout.strip().splitlines()[-1])
    return salida


def png(ruta: Path, tono: int, w: int = 640, h: int = 400) -> None:
    """Un PNG de colores distintos según `tono` (sin dependencias)."""
    filas = b"".join(
        b"\x00"
        + bytes(
            v
            for x in range(w)
            for v in ((tono * 40 + x * 90 // w) % 256, 90 + 140 * y // h, 200 - tono * 20)
        )
        for y in range(h)
    )

    def trozo(tipo: bytes, datos: bytes) -> bytes:
        crc = zlib.crc32(tipo + datos) & 0xFFFFFFFF
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", crc)

    cab = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    ruta.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + trozo(b"IHDR", cab)
        + trozo(b"IDAT", zlib.compress(filas))
        + trozo(b"IEND", b"")
    )


def dar_de_alta(store: Store, ids: list[str], cuando: str) -> None:
    """Como si esos proyectos se hubieran creado en esa fecha (y no al arrancar el test)."""
    with store._conn() as con:
        con.executemany(
            "INSERT INTO changes (coll, id, at) VALUES ('scopes', ?, ?)",
            [(sid, cuando) for sid in ids],
        )
