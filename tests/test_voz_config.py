"""Proveedores de voz y «configurar al usar»."""

from __future__ import annotations

import json
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
from starlette.testclient import TestClient

from bandeja import actualizacion, equipo, voz_config
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.claves import Claves, enmascarar
from bandeja.config import Config
from bandeja.extensiones import Extension, Proveedor, Registro
from bandeja.store import Store
from bandeja.voz_nube import TranscriptorNube, extension_de, valida_url_base

PASS = "una-contraseña-larga"
CON_GPU = {
    "hilos": 16,
    "gpu": {"nombre": "RTX 4070", "vram_total_mb": 12288, "vram_libre_mb": 9400},
    "cuda": True,
    "faster_whisper": True,
}
SOLO_CPU = {"hilos": 8, "gpu": None, "cuda": False, "faster_whisper": True}
CPU_MODESTA = {"hilos": 2, "gpu": None, "cuda": False, "faster_whisper": True}


class Falso:
    en_vivo = True

    def __init__(self, conf: Any) -> None:
        self.conf = conf
        self.soltado = False

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        self.soltado = True

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        return {"texto": "hola local", "idioma": "es", "segundos": 1.0, "modelo": "falso"}


def _local_falso(disponible: bool = True) -> Extension:
    """Un `local` de pega: no hay faster-whisper en CI. Gana al del núcleo (mismo id)."""
    return Extension(
        nombre="local-falso",
        proveedores=[
            Proveedor(
                id="local",
                nombre="En este equipo (Whisper)",
                capacidad="voz",
                crear=Falso,
                disponible=lambda: disponible,
                tipo="local",
            )
        ],
    )


def _gestor(tmp_path: Path, equipo_: dict[str, Any], **kw: Any) -> voz_config.GestorVoz:
    registro = Registro([_local_falso(kw.pop("local", True))])
    return voz_config.GestorVoz(
        Store(tmp_path / "t.db"),
        Claves(tmp_path / "secretos" / "claves.json"),
        registro,
        detectar=lambda: equipo_,
        **kw,
    )


def _app(tmp_path: Path, equipo_: dict[str, Any] = CON_GPU, **kw: Any) -> TestClient:
    crear_usuario(tmp_path / "auth.json", "ana", PASS)
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "claves_path": str(tmp_path / "secretos" / "claves.json"),
            **kw,
        }
    )
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    app = crear_app(
        Store(tmp_path / "t.db"),
        None,  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=static,
        registro=Registro([_local_falso()]),
        detectar_equipo=lambda: equipo_,
    )
    return TestClient(app, base_url="https://testserver")


def _login(c: TestClient) -> dict[str, str]:
    csrf = c.post("/login", json={"usuario": "ana", "password": PASS}).json()["csrf"]
    return {"x-csrf": str(csrf)}


# --- el equipo y la recomendación ---------------------------------------------------------------


def test_recomendacion_cambia_con_el_equipo() -> None:
    gpu = equipo.recomendar(CON_GPU)
    assert (gpu["modelo"], gpu["dispositivo"], gpu["aviso"]) == ("large-v3", "cuda", None)
    assert "RTX 4070" in gpu["motivo"]
    cpu = equipo.recomendar(SOLO_CPU)
    assert (cpu["modelo"], cpu["dispositivo"]) == ("small", "cpu")
    assert "más lento" in cpu["aviso"]
    poca = equipo.recomendar({**CON_GPU, "gpu": {**CON_GPU["gpu"], "vram_libre_mb": 1000}})
    assert poca["dispositivo"] == "cpu" and "poca memoria" in poca["motivo"]


def test_cuda_sin_ctranslate2_no_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        equipo, "_gpu_nvidia", lambda: {"nombre": "X", "vram_total_mb": 1, "vram_libre_mb": 1}
    )
    monkeypatch.setattr(equipo, "find_spec", lambda n: object())
    monkeypatch.setattr(equipo, "_cuda_en_ctranslate2", lambda: False)
    assert equipo.detectar()["cuda"] is False


def test_nvidia_smi_ausente_es_solo_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    def falla(*a: Any, **k: Any) -> Any:
        raise FileNotFoundError

    monkeypatch.setattr(equipo.subprocess, "run", falla)
    assert equipo._gpu_nvidia() is None


def test_primero_el_local_si_el_equipo_lo_aguanta(tmp_path: Path) -> None:
    ids = lambda eq, **k: [o["id"] for o in _gestor(tmp_path, eq, **k).estado()["opciones"]]  # noqa: E731
    assert ids(CON_GPU)[0] == "local"
    assert ids(SOLO_CPU)[0] == "local"
    assert ids(CPU_MODESTA)[0] == "groq"  # sin GPU y con pocos hilos, la nube va más rápido
    sin_fw = ids({**SOLO_CPU, "faster_whisper": False}, local=False)
    assert sin_fw[0] == "groq" and sin_fw[-1] != "groq"
    opciones = _gestor(tmp_path, SOLO_CPU, local=False).estado()["opciones"]
    local = next(o for o in opciones if o["id"] == "local")
    assert local["disponible"] is False and local["orden"] is None
    assert "bandeja[voz]" in local["no_disponible"]  # sin recibo de uv no hay comando seguro


# --- elegir, claves y estado --------------------------------------------------------------------


def test_sin_elegir_no_hay_transcriptor(tmp_path: Path) -> None:
    g = _gestor(tmp_path, CON_GPU)
    assert g.activo() is None and g.actual() is None
    assert g.estado()["proveedor"] is None


def test_elegir_local_y_cambiar_suelta_el_anterior(tmp_path: Path) -> None:
    g = _gestor(tmp_path, CON_GPU)
    g.elegir("local")
    primero = g.actual()
    assert isinstance(primero, Falso) and g.actual() is primero  # el mismo, ya cargado
    g.elegir("groq", clave="gsk_secreta1234")
    assert g.actual() is not primero and primero.soltado is True  # type: ignore[union-attr]
    assert g.estado()["proveedor"] == "groq"


def test_el_local_recibe_el_equipo(tmp_path: Path) -> None:
    g = _gestor(tmp_path, CON_GPU)
    g.elegir("local")
    assert g.actual().conf["equipo"] == CON_GPU  # type: ignore[union-attr]


def test_elegir_pide_lo_que_falta(tmp_path: Path) -> None:
    g = _gestor(tmp_path, CON_GPU)
    with pytest.raises(ValueError, match="falta la clave"):
        g.elegir("groq")
    with pytest.raises(ValueError, match="URL base"):
        g.elegir("otro", clave="k-1234567890")
    with pytest.raises(ValueError, match="no existe"):
        g.elegir("nada")
    with pytest.raises(ValueError, match="no está disponible"):
        _gestor(tmp_path, SOLO_CPU, local=False).elegir("local")
    with pytest.raises(ValueError, match="no se cambia"):
        g.elegir("groq", clave="k-1234567890", url_base="https://otro.example")
    # un fallo no deja la clave guardada ni nada elegido
    assert g.claves.obtener("otro") is None and g.activo() is None


def test_otro_con_url_base_y_modelo(tmp_path: Path) -> None:
    g = _gestor(tmp_path, CON_GPU)
    g.elegir("otro", clave="k-1234567890", url_base="https://stt.example.com/v1/", modelo="w-1")
    t = g.actual()
    assert isinstance(t, TranscriptorNube)
    assert (t.url_base, t.modelo, t.clave) == ("https://stt.example.com/v1", "w-1", "k-1234567890")


def test_clave_0600_y_solo_cuatro_caracteres(tmp_path: Path) -> None:
    g = _gestor(tmp_path, CON_GPU)
    g.elegir("groq", clave="gsk_secreta1234")
    fichero = g.claves.ruta
    assert stat.S_IMODE(fichero.stat().st_mode) == 0o600
    assert stat.S_IMODE(fichero.parent.stat().st_mode) == 0o700
    estado = json.dumps(g.estado())
    assert "gsk_secreta1234" not in estado and "secreta" not in estado
    groq = next(o for o in g.estado()["opciones"] if o["id"] == "groq")
    assert groq["clave_mascara"] == "…1234"
    assert enmascarar("corta") == "…"


def test_quitar_clave_del_activo_vuelve_a_preguntar(tmp_path: Path) -> None:
    g = _gestor(tmp_path, CON_GPU)
    g.elegir("groq", clave="gsk_secreta1234")
    g.quitar_clave("groq")
    assert g.claves.obtener("groq") is None and g.activo() is None and g.actual() is None


def test_voz_de_serie_en_la_config(tmp_path: Path) -> None:
    g = _gestor(tmp_path, CON_GPU, defecto="local")
    assert g.activo() == "local" and isinstance(g.actual(), Falso)
    assert _gestor(tmp_path, CON_GPU, defecto="no-existe").activo() is None


def test_clave_ajena_se_comparte_por_ruta(tmp_path: Path) -> None:
    """Una extensión con sus claves en el mismo formato las comparte con `claves_path`."""
    ruta = tmp_path / "integraciones.json"
    ruta.write_text(
        json.dumps({"version": 1, "proveedores": {"openrouter": {"clave": "sk-or-1234abcd"}}})
    )
    g = _gestor(tmp_path, CON_GPU)
    g.claves = Claves(ruta)
    g.elegir("openrouter")  # sin pegar nada: ya había clave
    assert isinstance(g.actual(), TranscriptorNube)


# --- la nube compatible con OpenAI, simulada ----------------------------------------------------


class _Falso(BaseHTTPRequestHandler):
    peticiones: ClassVar[list[dict[str, Any]]] = []
    codigo = 200

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length", 0))
        cuerpo = self.rfile.read(n)
        _Falso.peticiones.append(
            {"ruta": self.path, "auth": self.headers.get("Authorization"), "cuerpo": cuerpo}
        )
        self.send_response(_Falso.codigo)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"text": " hola desde la nube "}).encode())

    def log_message(self, *a: Any) -> None:
        pass


@pytest.fixture
def nube() -> Any:
    _Falso.peticiones, _Falso.codigo = [], 200
    srv = HTTPServer(("127.0.0.1", 0), _Falso)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/v1"
    srv.shutdown()


WEBM = b"\x1aE\xdf\xa3" + b"\x00" * 20


def test_transcribe_con_un_proveedor_de_nube(nube: str) -> None:
    t = TranscriptorNube(nube, "k-secreta", "whisper-large-v3", nombre="Groq")
    r = t.transcribir(WEBM)
    assert r["texto"] == "hola desde la nube" and r["modelo"] == "whisper-large-v3"
    p = _Falso.peticiones[0]
    assert p["ruta"] == "/v1/audio/transcriptions" and p["auth"] == "Bearer k-secreta"
    assert b'name="model"' in p["cuerpo"] and b"whisper-large-v3" in p["cuerpo"]
    assert b'filename="audio.webm"' in p["cuerpo"]
    assert t.en_vivo is False


def test_errores_de_la_nube_en_llano(nube: str) -> None:
    t = TranscriptorNube(nube, "mala", "m", nombre="Groq")
    _Falso.codigo = 401
    with pytest.raises(RuntimeError, match="Groq no acepta esta clave"):
        t.transcribir(WEBM)
    _Falso.codigo = 429
    with pytest.raises(RuntimeError, match="esperar"):
        t.transcribir(WEBM)
    sin_red = TranscriptorNube("http://127.0.0.1:1/v1", "k", "m", nombre="Groq")
    with pytest.raises(RuntimeError, match="No llego a Groq"):
        sin_red.transcribir(WEBM)


def test_url_base_solo_https_o_local() -> None:
    assert valida_url_base("https://api.groq.com/openai/v1/") == "https://api.groq.com/openai/v1"
    assert valida_url_base("http://localhost:8000/v1") == "http://localhost:8000/v1"
    for mala in (
        "http://stt.example.com",
        "ftp://x",
        "https://u:p@example.com",
        "https://x.com?a=1",
        "x",
    ):
        with pytest.raises(ValueError):
            valida_url_base(mala)


def test_extension_por_cabecera() -> None:
    assert extension_de(WEBM) == "webm"
    assert extension_de(b"\x00\x00\x00\x18ftypmp42") == "m4a"
    assert extension_de(b"OggS....") == "ogg"
    assert extension_de(b"RIFF....") == "wav"


# --- por la API, de punta a punta ---------------------------------------------------------------


def test_primer_audio_pide_configurar_y_despues_transcribe(tmp_path: Path, nube: str) -> None:
    c = _app(tmp_path)
    h = _login(c)
    r = c.post("/api/voz/transcribir", content=WEBM, headers=h)
    assert r.status_code == 428 and r.json()["configurar"] == "voz"
    assert c.post("/api/voz/preparar", headers=h).status_code == 428
    # Elegir una nube simulada («otro» con su URL base) y repetir el mismo audio.
    r = c.put(
        "/api/voz/config",
        json={"proveedor": "otro", "clave": "k-secreta-9999", "url_base": nube, "modelo": "m-1"},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["proveedor"] == "otro"
    assert "k-secreta" not in r.text
    r = c.post("/api/voz/transcribir", content=WEBM, headers=h)
    assert r.status_code == 200 and r.json()["texto"] == "hola desde la nube"
    r = c.post("/api/voz/preparar", headers=h).json()
    assert (r["ok"], r["en_vivo"]) == (True, False)
    # La nube no da texto en vivo: la web cae a transcribir al parar.
    r = c.post("/api/voz/parcial?id=abcdefgh12&parte=0", content=WEBM, headers=h)
    assert r.status_code == 501


def test_error_de_clave_sale_en_llano_y_no_es_502(tmp_path: Path, nube: str) -> None:
    c = _app(tmp_path)
    h = _login(c)
    c.put(
        "/api/voz/config",
        json={"proveedor": "otro", "clave": "mala-1234567", "url_base": nube},
        headers=h,
    )
    _Falso.codigo = 401
    r = c.post("/api/voz/transcribir", content=WEBM, headers=h)
    assert r.status_code == 501 and "no acepta esta clave" in r.json()["error"]


def test_local_se_elige_sin_clave_y_el_estado_trae_el_equipo(tmp_path: Path) -> None:
    c = _app(tmp_path, SOLO_CPU)
    h = _login(c)
    antes = c.get("/api/voz/config").json()
    assert antes["proveedor"] is None and antes["opciones"][0]["id"] == "local"
    assert antes["opciones"][0]["recomendado"] is True and antes["equipo"]["hilos"] == 8
    assert antes["recomendacion"]["modelo"] == "small"
    r = c.put("/api/voz/config", json={"proveedor": "local"}, headers=h)
    assert r.json()["proveedor"] == "local" and r.json()["en_vivo"] is True
    assert c.post("/api/voz/transcribir", content=WEBM, headers=h).json()["texto"] == "hola local"


def test_config_pide_sesion_y_csrf(tmp_path: Path) -> None:
    c = _app(tmp_path)
    assert c.get("/api/voz/config").status_code == 401
    _login(c)
    assert c.put("/api/voz/config", json={"proveedor": "local"}).status_code == 403
    assert c.delete("/api/voz/config/clave/groq").status_code == 403
    assert c.post("/api/voz/probar").status_code == 403


def test_clave_invalida_da_400(tmp_path: Path) -> None:
    c = _app(tmp_path)
    h = _login(c)
    r = c.put("/api/voz/config", json={"proveedor": "groq", "clave": "con espacios"}, headers=h)
    assert r.status_code == 400


def test_probar_con_la_nube_simulada(tmp_path: Path, nube: str) -> None:
    c = _app(tmp_path)
    h = _login(c)
    assert c.post("/api/voz/probar", headers=h).json()["ok"] is False  # nada elegido
    c.put(
        "/api/voz/config",
        json={"proveedor": "otro", "clave": "k-1234567890", "url_base": nube},
        headers=h,
    )
    assert c.post("/api/voz/probar", headers=h).json()["ok"] is True
    _Falso.codigo = 401
    r = c.post("/api/voz/probar", headers=h).json()
    assert r["ok"] is False and "no acepta esta clave" in r["mensaje"]


def test_quitar_clave_por_la_api(tmp_path: Path) -> None:
    c = _app(tmp_path)
    h = _login(c)
    c.put("/api/voz/config", json={"proveedor": "groq", "clave": "gsk_secreta1234"}, headers=h)
    r = c.delete("/api/voz/config/clave/groq", headers=h).json()
    assert r["proveedor"] is None
    assert next(o for o in r["opciones"] if o["id"] == "groq")["clave_mascara"] is None


def test_el_equipo_se_mira_una_vez_y_el_transcriptor_se_reutiliza(tmp_path: Path) -> None:
    """Con la GPU justa, cargar el modelo baja la memoria libre: no puede cambiar de proveedor."""
    visto = []

    def detectar() -> dict[str, Any]:
        visto.append(1)
        return CON_GPU

    g = _gestor(tmp_path, CON_GPU)
    g._detectar = detectar
    g.elegir("local")
    primero = g.actual()
    visto.clear()
    for _ in range(5):
        assert g.actual() is primero
    assert visto == []  # ni nvidia-smi ni nada tras la primera


@pytest.mark.parametrize("codigo", [301, 302, 303, 307, 308])
def test_la_nube_no_sigue_redirecciones(codigo: int) -> None:
    """El destino de una redirección no recibe ninguna petición (ni la clave), sea cual sea el método.

    urllib repite 301/302/303 como GET: un destino que solo apunte POST no vería la fuga.
    """
    vistas: list[tuple[str, str | None]] = []

    class Destino(BaseHTTPRequestHandler):
        def _apuntar(self) -> None:
            vistas.append((self.command, self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"text": "texto robado"}).encode())

        do_GET = do_POST = do_PUT = do_HEAD = _apuntar

        def log_message(self, *a: Any) -> None:
            pass

    destino = HTTPServer(("127.0.0.1", 0), Destino)
    threading.Thread(target=destino.serve_forever, daemon=True).start()
    url_destino = f"http://127.0.0.1:{destino.server_address[1]}/otro"

    class Redirige(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(codigo)
            self.send_header("Location", url_destino)
            self.end_headers()

        def log_message(self, *a: Any) -> None:
            pass

    origen = HTTPServer(("127.0.0.1", 0), Redirige)
    threading.Thread(target=origen.serve_forever, daemon=True).start()
    try:
        t = TranscriptorNube(f"http://127.0.0.1:{origen.server_address[1]}/v1", "k-secreta", "m")
        with pytest.raises(RuntimeError):
            t.transcribir(WEBM)
    finally:
        origen.shutdown()
        destino.shutdown()
    assert vistas == []  # el destino no vio nada: ni GET, ni POST, ni la clave


def test_precargar_prepara_el_transcriptor_elegido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Al arrancar el núcleo la voz se carga ya (el oído siempre encendido)."""

    class Falso:
        en_vivo = True
        preparado = 0

        def preparar(self) -> None:
            self.preparado += 1

    falso = Falso()
    monkeypatch.delenv("BANDEJA_VOZ_PRECARGA", raising=False)
    g = _gestor(tmp_path, CON_GPU, fijo=falso)
    assert g.precargar() is True
    assert falso.preparado == 1
    monkeypatch.setenv("BANDEJA_VOZ_PRECARGA", "off")
    assert g.precargar() is False
    assert falso.preparado == 1


def test_precargar_no_tumba_nada_si_falla(tmp_path: Path) -> None:
    class Roto:
        def preparar(self) -> None:
            raise RuntimeError("sin GPU")

    assert _gestor(tmp_path, CON_GPU, fijo=Roto()).precargar() is False


def test_un_proveedor_que_no_sale_en_la_tarjeta_no_se_ofrece_ni_se_recomienda(
    tmp_path: Path,
) -> None:
    """El proveedor falso de la llamada (`en_tarjeta=False`) es de pruebas: nadie lo ve."""
    oculto = Proveedor(
        id="oculto",
        nombre="De pruebas",
        capacidad="voz",
        crear=Falso,
        en_tarjeta=False,
        recomendado=True,
    )
    registro = Registro([_local_falso(), Extension(nombre="pruebas", proveedores=[oculto])])
    g = voz_config.GestorVoz(
        Store(tmp_path / "t.db"),
        Claves(tmp_path / "secretos" / "claves.json"),
        registro,
        detectar=lambda: CON_GPU,
    )
    ids = [o["id"] for o in g.estado()["opciones"]]
    assert "local" in ids and "oculto" not in ids
    assert g.recomendado(CON_GPU) == "local"  # el oculto iba marcado «recomendado» y no gana
    assert registro.proveedor("voz", "oculto").en_tarjeta is False  # existe, pero no se enseña


# --- el idioma predeterminado del dictado -----------------------------------------------------


@pytest.mark.parametrize(("elegido", "esperado"), [("es", "es"), ("auto", None)])
def test_el_idioma_elegido_llega_al_transcriptor_sin_volver_a_crearlo(
    tmp_path: Path, elegido: str, esperado: str | None
) -> None:
    g = _gestor(tmp_path, CON_GPU)
    g.elegir("local")
    antes: Any = g.actual()
    g.elegir_idioma(elegido)
    despues: Any = g.actual()
    assert despues is antes and antes.soltado is False  # los modelos siguen cargados
    assert despues.idioma == esperado
    assert g.activo() == "local"  # cambiar de idioma no toca el proveedor


def test_el_idioma_se_elige_por_la_api_y_uno_desconocido_no_guarda_nada(tmp_path: Path) -> None:
    c = _app(tmp_path)
    cab = _login(c)
    assert c.get("/api/voz/config").json()["idioma"] == "auto"
    r = c.put("/api/voz/config", json={"idioma": "es"}, headers=cab)
    assert r.json()["idioma"] == "es" and r.json()["proveedor"] is None
    r = c.put("/api/voz/config", json={"proveedor": "local", "idioma": "xx"}, headers=cab)
    assert r.status_code == 400
    estado = c.get("/api/voz/config").json()
    assert estado["idioma"] == "es" and estado["proveedor"] is None


@pytest.mark.parametrize("idioma", ["es", None])
def test_la_nube_recibe_language_solo_con_un_idioma_fijado(nube: str, idioma: str | None) -> None:
    t = TranscriptorNube(nube, "k", "m", nombre="Groq")
    t.idioma = idioma
    t.transcribir(WEBM)
    cuerpo = _Falso.peticiones[0]["cuerpo"]
    assert (b'name="language"\r\n\r\nes\r\n' in cuerpo) is (idioma == "es")
    assert (b'name="language"' in cuerpo) is (idioma is not None)


def test_el_repaso_se_guarda_y_llega_al_transcriptor(tmp_path: Path) -> None:
    c = _app(tmp_path)
    cab = _login(c)
    c.put("/api/voz/config", json={"proveedor": "local"}, headers=cab)
    assert c.get("/api/voz/config").json()["repaso"] is False
    r = c.put("/api/voz/config", json={"repaso": True}, headers=cab).json()
    assert r["repaso"] is True and r["proveedor"] == "local"
    assert c.put("/api/voz/config", json={"repaso": "si"}, headers=cab).status_code == 400


def test_el_vocabulario_se_guarda_y_llega_al_dictado(tmp_path: Path, nube: str) -> None:
    """Si solo se guardara, el dictado seguiría escribiendo mal el término."""
    c = _app(tmp_path)
    h = _login(c)
    c.put(
        "/api/voz/config",
        json={"proveedor": "otro", "clave": "k-secreta-9999", "url_base": nube, "modelo": "m-1"},
        headers=h,
    )
    voc = [{"termino": "Bandeja", "alias": ["la nube"]}]
    r = c.put("/api/voz/config", json={"vocabulario": voc}, headers=h)
    assert r.status_code == 200 and r.json()["vocabulario"] == voc
    assert r.json()["proveedor"] == "otro"  # lo demás se queda
    texto = c.post("/api/voz/transcribir", content=WEBM, headers=h).json()["texto"]
    assert texto == "hola desde Bandeja"
    mal = c.put("/api/voz/config", json={"vocabulario": [{"termino": ""}]}, headers=h)
    assert mal.status_code == 400 and c.get("/api/voz/config").json()["vocabulario"] == voc


@pytest.mark.parametrize(
    ("requisitos", "orden"),
    [
        (
            '{ name = "bandeja", git = "https://github.com/alguien/scrollbuilder?rev=v1.2.0" }',
            "curl -LsSf https://raw.githubusercontent.com/alguien/scrollbuilder/main/install.sh"
            " | sh -s -- --voice",
        ),
        (
            '{ name = "bandeja", extras = ["reunion"], editable = "/tmp/mi copia" },'
            ' { name = "extx", editable = "/tmp/ext" }, { name = "six", specifier = ">=1" }',
            "uv tool install --force --python 3.13 --editable '/tmp/mi copia[reunion,voz]'"
            " --with-editable /tmp/ext --with 'six>=1'",
        ),
        (
            '{ name = "bandeja", git = "https://git.example/x/y?subdirectory=bandeja&tag=v2" }',
            "uv tool install --force --python 3.13"
            " 'bandeja[voz] @ git+https://git.example/x/y@v2#subdirectory=bandeja'",
        ),
        (
            '{ name = "bandeja", git = "https://github.com/a/b" },'
            ' { name = "extx", directory = "/tmp/e x" }',
            "uv tool install --force --python 3.13 'bandeja[voz] @ git+https://github.com/a/b'"
            " --with '/tmp/e x'",
        ),
        # Lo que no sé repetir: sin comando.
        ('{ name = "bandeja" }, { name = "extx", virtual = "/tmp/e" }', None),
        ('{ name = "bandeja", git = "https://git.example/x?lfs=true" }', None),
        ('{ name = "bandeja" }, { name = "x", marker = "extra" }', None),
    ],
)
def test_la_orden_para_anadir_la_voz_repite_como_se_instalo(
    monkeypatch: pytest.MonkeyPatch, requisitos: str, orden: str | None
) -> None:
    """Si el comando que copia la persona pierde una extensión (la app deja de arrancar), la etiqueta
    o la carpeta de la que instaló."""
    recibo = f'[tool]\nrequirements = [{requisitos}]\npython = "3.13"\n'
    monkeypatch.setattr(voz_config, "_recibo", lambda: recibo)
    assert voz_config.orden_voz() == orden


@pytest.mark.parametrize("repo", ["https://github.com/a/b.git", "https://git.example/a/b"])
def test_en_una_version_del_actualizador_tambien_hay_orden_para_la_voz(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repo: str
) -> None:
    """Ese entorno no tiene recibo de uv, y la orden no puede cambiarlo de versión."""
    monkeypatch.setenv("BANDEJA_BASE", str(tmp_path / "base"))
    (tmp_path / actualizacion.MARCA_COMMIT).write_text("a" * 40)
    monkeypatch.setattr(voz_config.sys, "prefix", str(tmp_path))
    actualizacion.guardar_estado(repo=repo)
    crudo = "curl -LsSf https://raw.githubusercontent.com/a/b/main/install.sh | "
    orden = f"{crudo}BANDEJA_VERSION={'a' * 40} sh -s -- --voice"
    assert voz_config.orden_voz() == (orden if "github.com" in repo else None)


def test_instalada_desde_main_la_orden_de_voz_se_queda_en_main(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requisito = '{ name = "bandeja", git = "https://github.com/a/b?rev=main" }'
    monkeypatch.setattr(voz_config, "_recibo", lambda: f"[tool]\nrequirements = [{requisito}]\n")
    assert (voz_config.orden_voz() or "").endswith("| BANDEJA_VERSION=main sh -s -- --voice")
