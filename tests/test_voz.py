import concurrent.futures as futures
import shutil
import subprocess
import threading
import time
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import app as app_mod
from bandeja import voz
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.store import Store

PASS = "una-contraseña-larga"


class TranscriptorFalso:
    def __init__(self) -> None:
        self.preparado = 0
        self.audios: list[bytes] = []
        self.desdes: list[float] = []

    def preparar(self) -> None:
        self.preparado += 1

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        self.audios.append(audio)
        self.desdes.append(desde)
        return {"texto": "hola equipo", "idioma": "es", "segundos": 1.2, "modelo": "falso"}


def _app(tmp_path: Path, transcriptor: Any) -> TestClient:
    auth_path = tmp_path / "auth.json"
    crear_usuario(auth_path, "ana", PASS)
    cfg = Config.model_validate({"hosts": ["testserver"]})
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    app = crear_app(
        Store(tmp_path / "t.db"),
        None,  # type: ignore[arg-type]
        Auth(auth_path),
        cfg,
        static_dir=static,
        transcriptor=transcriptor,
    )
    return TestClient(app, base_url="https://testserver")


def _login(c: TestClient) -> str:
    return str(c.post("/login", json={"usuario": "ana", "password": PASS}).json()["csrf"])


def test_transcribir_devuelve_el_texto(tmp_path: Path) -> None:
    t = TranscriptorFalso()
    c = _app(tmp_path, t)
    csrf = _login(c)
    r = c.post(
        "/api/voz/transcribir",
        content=b"audio-webm",
        headers={"x-csrf": csrf, "content-type": "audio/webm"},
    )
    assert r.status_code == 200
    assert r.json()["texto"] == "hola equipo"
    assert t.audios == [b"audio-webm"]


class TranscriptorLento(TranscriptorFalso):
    def __init__(self) -> None:
        super().__init__()
        self.suelta = threading.Event()
        self.empezo = threading.Event()

    def preparar(self) -> None:
        self.empezo.set()
        self.suelta.wait(5)
        self.preparado += 1


def test_preparar_responde_sin_esperar_a_la_carga(tmp_path: Path) -> None:
    t = TranscriptorLento()
    c = _app(tmp_path, t)
    r = c.post("/api/voz/preparar", headers={"x-csrf": _login(c)})
    assert {k: r.json()[k] for k in ("ok", "en_vivo")} == {"ok": True, "en_vivo": True}
    assert t.empezo.wait(2)  # la carga arrancó...
    assert t.preparado == 0  # ...y la respuesta llegó antes de que acabara
    t.suelta.set()


def test_los_nombres_llegan_de_la_conversacion_en_la_que_se_dicta(tmp_path: Path) -> None:
    """Si llegaran los de otra (o se quedaran los de antes), se oirían nombres que no tocan."""

    class ConVocabulario(TranscriptorFalso):
        def poner_vocabulario(self, propios: Any, nombres: Any, conversacion: Any) -> None:
            self.conversacion = conversacion

    t = ConVocabulario()
    c = _app(tmp_path, t)
    store = Store(tmp_path / "t.db")
    for sid, nombre in (("s1", "ComfyUI"), ("s2", "DashScope")):
        pasos = [{"type": "text", "text": f"Uso {nombre}."}, {"type": "tool", "text": "MalaPista"}]
        run = {"session": sid, "createdAt": "2026-01-01", "display": "Prueba OtraCosa"}
        store.set("runs", f"r-{sid}", {**run, "steps": pasos}, None)
    h = {"x-csrf": _login(c)}
    for ruta, esperado in (("?sesion=s1", ("ComfyUI",)), ("?sesion=no-hay", ()), ("", ())):
        antes = t.preparado
        assert c.post(f"/api/voz/preparar{ruta}", headers=h).status_code == 200
        limite = time.monotonic() + 5
        while t.preparado == antes and time.monotonic() < limite:
            time.sleep(0.01)
        # Sin pedir nada más: el texto en vivo no vuelve a pedir su transcriptor.
        assert t.conversacion == esperado


def test_voz_pide_sesion_y_csrf(tmp_path: Path) -> None:
    t = TranscriptorFalso()
    c = _app(tmp_path, t)
    assert c.post("/api/voz/transcribir", content=b"x").status_code == 401
    _login(c)
    assert c.post("/api/voz/transcribir", content=b"x").status_code == 403
    assert c.post("/api/voz/preparar").status_code == 403
    assert t.audios == []
    assert t.preparado == 0


def test_sin_transcriptor_pide_configurar(tmp_path: Path) -> None:
    c = _app(tmp_path, None)
    r = c.post("/api/voz/transcribir", content=b"x", headers={"x-csrf": _login(c)})
    # Sin proveedor elegido la web enseña la tarjeta «configurar al usar». Ni 502 ni 503:
    # la web los lee como «el PC está apagado».
    assert r.status_code == 428
    assert r.json()["configurar"] == "voz"


def test_audio_vacio_400_y_enorme_413(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = TranscriptorFalso()
    c = _app(tmp_path, t)
    csrf = _login(c)
    assert c.post("/api/voz/transcribir", content=b"", headers={"x-csrf": csrf}).status_code == 400
    monkeypatch.setattr(app_mod, "AUDIO_MAX", 10)
    r = c.post("/api/voz/transcribir", content=b"x" * 11, headers={"x-csrf": csrf})
    assert r.status_code == 413
    assert t.audios == []


# --- Transcriptor con un modelo falso (el de verdad pesa 3 GB) ------------------------------


class Segmento:
    def __init__(self, text: str) -> None:
        self.text = text


class ModeloFalso:
    def __init__(self, probs: list[tuple[str, float]]) -> None:
        self.probs = probs
        self.idioma: str | None = None

    def detect_language(self, pcm: Any) -> tuple[str, float, list[tuple[str, float]]]:
        return self.probs[0][0], self.probs[0][1], self.probs

    def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[Segmento], None]:
        self.idioma = kw["language"]
        return [Segmento(" Hola, "), Segmento("qué tal. ")], None


def _tono(segundos: float) -> bytes:
    fuente = f"sine=frequency=440:duration={segundos}"
    r = subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            fuente,
            "-c:a",
            "libopus",
            "-f",
            "webm",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    return r.stdout


# La decodificación necesita ffmpeg y numpy (que trae `bandeja[voz]`): sin ellos se salta.
sin_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or find_spec("numpy") is None, reason="sin ffmpeg o numpy"
)
sin_vad = pytest.mark.skipif(find_spec("faster_whisper") is None, reason="sin bandeja[voz]")


@sin_ffmpeg
def test_decodifica_webm_a_16k() -> None:
    pcm = voz.decodificar(_tono(1.0))
    assert abs(len(pcm) - voz.MUESTREO) < voz.MUESTREO * 0.1
    assert pcm.dtype.name == "float32"


sin_av = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or find_spec("av") is None, reason="sin ffmpeg o PyAV"
)


@sin_av
def test_decodifica_en_proceso_lo_mismo_que_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    # Sin crear un proceso por pasada del texto en vivo, y el mismo audio.
    import numpy as np

    audio = _tono(2.0)
    en_proceso = voz._decodificar_av(audio)
    assert en_proceso is not None
    monkeypatch.setenv("BANDEJA_DECODIFICADOR", "ffmpeg")
    assert voz._decodificar_av(audio) is None  # apagado: va por ffmpeg
    con_ffmpeg = voz.decodificar(audio)
    assert len(en_proceso) == len(con_ffmpeg)
    assert float(np.abs(en_proceso - con_ffmpeg).max()) < 1e-3


@sin_av
def test_decodifica_en_proceso_un_ultimo_trozo_cortado(monkeypatch: pytest.MonkeyPatch) -> None:
    # La web sube trozos de 250 ms: una pasada puede llegar con el último cortado a medias.
    audio = _tono(2.0)
    cortado = audio[: len(audio) - 37]
    pcm = voz.decodificar(cortado)
    assert voz.MUESTREO * 1.5 < len(pcm) <= voz.MUESTREO * 2.1


@sin_av
def test_decodifica_en_proceso_no_lee_listas_hls_ni_audio_roto() -> None:
    lista = b"#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\n/etc/hostname\n#EXT-X-ENDLIST\n"
    assert voz._decodificar_av(lista) is None
    assert voz._decodificar_av(b"esto no es audio") is None


@sin_ffmpeg
def test_audio_ilegible_es_error_de_peticion() -> None:
    with pytest.raises(ValueError):
        voz.decodificar(b"esto no es audio")


@sin_ffmpeg
def test_idioma_solo_entre_los_permitidos() -> None:
    # Whisper confunde a veces el catalán con el gallego o el portugués: se queda con el mejor
    # de los idiomas permitidos.
    t = voz.Transcriptor("falso", ocioso_s=60)
    m = ModeloFalso([("gl", 0.5), ("ca", 0.4), ("es", 0.1)])
    t._m = m
    out = t.transcribir(_tono(1.0))
    assert m.idioma == "ca"
    assert out["texto"] == "Hola, qué tal."
    assert out["idioma"] == "ca"


@sin_ffmpeg
def test_idioma_sesgado_al_espanol_si_la_deteccion_duda() -> None:
    # El dictado es en español: un catalán o inglés dudoso (aquí 0,45 frente a 0,2) sale «es».
    t = voz.Transcriptor("falso", ocioso_s=60)
    m = ModeloFalso([("en", 0.45), ("es", 0.2), ("ca", 0.05)])
    t._m = m
    out = t.transcribir(_tono(1.0))
    assert m.idioma == "es" and out["idioma"] == "es"


@sin_ffmpeg
def test_audio_demasiado_corto_no_transcribe() -> None:
    t = voz.Transcriptor("falso", ocioso_s=60)
    m = ModeloFalso([("es", 1.0)])
    t._m = m
    assert t.transcribir(_tono(0.1))["texto"] == ""
    assert m.idioma is None


def test_suelta_el_modelo_tras_inactividad() -> None:
    t = voz.Transcriptor("falso", ocioso_s=0)
    t._m = ModeloFalso([("es", 1.0)])
    t._soltar_si_ocioso()
    assert t._m is None


def test_sin_ocioso_el_modelo_se_queda_siempre() -> None:
    t = voz.Transcriptor("falso", ocioso_s=None)
    t._m = ModeloFalso([("es", 1.0)])
    t._usado()
    assert t._reloj is None
    t._soltar_si_ocioso()
    assert t._m is not None


def test_ocioso_por_defecto_es_nunca_y_se_afina_por_entorno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BANDEJA_VOZ_OCIOSO_S", raising=False)
    monkeypatch.delenv("SB_LLAMADA_OCIOSO_S", raising=False)
    assert voz.ocioso_por_defecto() is None
    monkeypatch.setenv("BANDEJA_VOZ_OCIOSO_S", "900")
    assert voz.ocioso_por_defecto() == 900
    assert voz.ocioso_por_defecto("SB_LLAMADA_OCIOSO_S") == 900  # cae a la general
    monkeypatch.setenv("SB_LLAMADA_OCIOSO_S", "60")
    assert voz.ocioso_por_defecto("SB_LLAMADA_OCIOSO_S") == 60
    monkeypatch.setenv("BANDEJA_VOZ_OCIOSO_S", "nunca")
    assert voz.ocioso_por_defecto() is None
    monkeypatch.setenv("BANDEJA_VOZ_OCIOSO_S", "basura")
    assert voz.ocioso_por_defecto() is None


def test_no_suelta_el_modelo_si_se_uso_hace_poco() -> None:
    t = voz.Transcriptor("falso", ocioso_s=60)
    t._m = ModeloFalso([("es", 1.0)])
    t._usado()
    t._soltar_si_ocioso()
    assert t._m is not None


def test_no_suelta_el_modelo_en_mitad_de_una_transcripcion() -> None:
    # El reloj salta mientras se transcribe: espera al candado y, como acaba de usarse, no suelta.
    t = voz.Transcriptor("falso", ocioso_s=0.2)
    t._m = ModeloFalso([("es", 1.0)])
    t._ultimo = time.monotonic() - 10
    with t._candado:
        hilo = threading.Thread(target=t._soltar_si_ocioso)
        hilo.start()
        time.sleep(0.05)
        t._usado()
    hilo.join(2)
    assert t._m is not None


@sin_ffmpeg
def test_corta_el_audio_demasiado_largo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voz, "AUDIO_MAX_S", 1)
    assert len(voz.decodificar(_tono(3.0))) <= voz.MUESTREO * 1.05
    monkeypatch.setenv("BANDEJA_DECODIFICADOR", "ffmpeg")
    assert len(voz.decodificar(_tono(3.0))) <= voz.MUESTREO * 1.05


@sin_ffmpeg
def test_no_lee_listas_hls(tmp_path: Path) -> None:
    # Una lista HLS haría a ffmpeg abrir otros ficheros del PC: solo formatos de grabación.
    lista = b"#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\n/etc/hostname\n#EXT-X-ENDLIST\n"
    with pytest.raises(ValueError):
        voz.decodificar(lista)


def test_modelo_por_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANDEJA_WHISPER_MODELO", "large-v3-turbo")
    assert voz.Transcriptor().modelo == "large-v3-turbo"
    monkeypatch.delenv("BANDEJA_WHISPER_MODELO")
    assert voz.Transcriptor().modelo == voz.MODELO_POR_DEFECTO == "large-v3"


# --- Transcripción en vivo mientras se graba ---------------------------------------


class TranscriptorConVivo(TranscriptorFalso):
    def __init__(self) -> None:
        super().__init__()
        self.parciales: list[tuple[bytes, float, str | None]] = []
        self.finales: list[bool] = []

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        self.parciales.append((audio, desde, idioma))
        self.finales.append(final)
        return {"segmentos": [{"fin": 1.0, "texto": "hola"}], "idioma": "es", "segundos": 1.2}


def _parcial(c: TestClient, csrf: str, datos: bytes, qs: str) -> Any:
    return c.post(f"/api/voz/parcial?{qs}", content=datos, headers={"x-csrf": csrf})


def test_parcial_junta_los_trozos_de_la_grabacion(tmp_path: Path) -> None:
    # La web sube solo lo nuevo de cada segundo; el PC lo junta y transcribe desde `desde`.
    t = TranscriptorConVivo()
    c = _app(tmp_path, t)
    csrf = _login(c)
    r = _parcial(c, csrf, b"cabecera+1s", "id=grabacion-1&parte=0&desde=0")
    assert r.status_code == 200
    assert r.json()["segmentos"] == [{"fin": 1.0, "texto": "hola"}]
    assert (
        _parcial(c, csrf, b"+2s", "id=grabacion-1&parte=1&desde=12.5&idioma=ca").status_code == 200
    )
    assert t.parciales == [(b"cabecera+1s", 0.0, None), (b"cabecera+1s+2s", 12.5, "ca")]
    assert t.audios == []  # no toca el modelo grande


def test_cada_pasada_deja_su_linea_con_el_retraso(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Con estas líneas se mide en producción cuánto va el texto por detrás de la voz.
    class ConPalabras(TranscriptorConVivo):
        def parcial(
            self, audio: bytes, desde: float, idioma: str | None, final: bool = False
        ) -> dict[str, Any]:
            return {"palabras": [{"ini": 0.0, "fin": 0.2, "texto": "hola"}], "segundos": 0.5}

    c = _app(tmp_path, ConPalabras())
    csrf = _login(c)
    with caplog.at_level("INFO", logger="bandeja.app"):
        _parcial(c, csrf, b"a", "id=grabacion-1&parte=0")
        # El navegador manda en la pasada siguiente lo que midió en la anterior.
        _parcial(c, csrf, b"b", "id=grabacion-1&parte=1&nav=830,191,301,3400")
        _parcial(c, csrf, b"c", "id=grabacion-1&parte=2&fin=1&nav=raro")
    lineas = [r.getMessage() for r in caplog.records if r.getMessage().startswith("dictado vivo")]
    assert len(lineas) == 3
    assert "id=grabacio parte=0 audio=0.50 s" in lineas[0]
    assert "palabras=1 retraso_aprox=" in lineas[0]
    assert lineas[0].endswith("nav_retraso=- nav_rtt=- nav_cada=- nav_ventana=-")
    assert lineas[1].endswith("nav_retraso=830 nav_rtt=191 nav_cada=301 nav_ventana=3400")
    assert lineas[2].endswith("nav_ventana=-"), "un `nav` mal formado se ignora, no rompe la pasada"


def test_parcial_fuera_de_orden_409(tmp_path: Path) -> None:
    t = TranscriptorConVivo()
    c = _app(tmp_path, t)
    csrf = _login(c)
    assert _parcial(c, csrf, b"a", "id=grabacion-1&parte=1").status_code == 409  # sin la parte 0
    assert _parcial(c, csrf, b"a", "id=grabacion-1&parte=0").status_code == 200
    assert _parcial(c, csrf, b"b", "id=grabacion-1&parte=2").status_code == 409  # falta la 1
    assert _parcial(c, csrf, b"a", "id=x&parte=0").status_code == 400  # id raro
    assert len(t.parciales) == 1


def test_reenviar_la_misma_parte_no_duplica_el_audio(tmp_path: Path) -> None:
    """Si el PC recibe la parte 1 pero se reinicia antes de contestar, el móvil la reenvía con los
    trozos que grabó entre tanto. Si se añadiera otra vez, el audio saldría repetido y
    la transcripción diría la frase dos veces; si diera 409, el texto en vivo se perdería."""
    t = TranscriptorConVivo()
    c = _app(tmp_path, t)
    csrf = _login(c)
    _parcial(c, csrf, b"AAA", "id=grabacion-1&parte=0")
    _parcial(c, csrf, b"BB", "id=grabacion-1&parte=1")
    r = _parcial(c, csrf, b"BB+CC", "id=grabacion-1&parte=1")  # reenvío, ya con más trozos
    assert r.status_code == 200
    assert t.parciales[-1][0] == b"AAABB+CC"
    assert _parcial(c, csrf, b"BB+CC", "id=grabacion-1&parte=1").status_code == 200
    assert t.parciales[-1][0] == b"AAABB+CC"  # y reenviarla igual tampoco cambia nada
    assert _parcial(c, csrf, b"DD", "id=grabacion-1&parte=2").status_code == 200
    assert t.parciales[-1][0] == b"AAABB+CCDD"


def test_la_parte_final_se_puede_reenviar(tmp_path: Path) -> None:
    """La pasada final (`fin=1`) es la que más tarda y la que más se corta con un reinicio: su
    reenvío debe encontrar la grabación, no un 409 que obligue a subir todo el audio otra vez."""
    t = TranscriptorConVivo()
    c = _app(tmp_path, t)
    csrf = _login(c)
    _parcial(c, csrf, b"AAA", "id=grabacion-1&parte=0")
    assert _parcial(c, csrf, b"B", "id=grabacion-1&parte=1&fin=1").status_code == 200
    assert _parcial(c, csrf, b"B", "id=grabacion-1&parte=1&fin=1").status_code == 200
    assert t.parciales[-1][0] == b"AAAB" and t.finales == [False, True, True]


def test_saltarse_una_parte_sigue_siendo_409_aunque_se_acepte_el_reenvio() -> None:
    g = voz.Grabaciones()
    g.anadir("grabacion-1", 0, b"a")
    g.anadir("grabacion-1", 1, b"b")
    with pytest.raises(voz.FueraDeOrden):
        g.anadir("grabacion-1", 3, b"x")  # salta la 2
    with pytest.raises(voz.FueraDeOrden):
        g.anadir("otra-grabacion", 1, b"x")  # una grabación que el PC no conoce (reinicio)
    assert g.anadir("grabacion-1", 0, b"nuevo") == b"nuevo"  # la parte 0 siempre reinicia


def test_reenviar_la_ultima_parte_respeta_el_tope_de_tamano() -> None:
    g = voz.Grabaciones(tope_bytes=6)
    g.anadir("grabacion-1", 0, b"aaa")
    g.anadir("grabacion-1", 1, b"bb")
    assert g.anadir("grabacion-1", 1, b"bbb") == b"aaabbb"  # sustituye: 6 bytes, cabe
    with pytest.raises(ValueError):
        g.anadir("grabacion-1", 1, b"bbbb")  # 7 bytes: no cabe


def test_parcial_ignora_desde_e_idioma_raros(tmp_path: Path) -> None:
    t = TranscriptorConVivo()
    c = _app(tmp_path, t)
    csrf = _login(c)
    _parcial(c, csrf, b"a", "id=grabacion-1&parte=0&desde=nan&idioma=xx")
    _parcial(c, csrf, b"b", "id=grabacion-1&parte=1&desde=-3")
    assert [(d, i) for _, d, i in t.parciales] == [(0.0, None), (0.0, None)]


def test_el_texto_final_suelta_la_grabacion(tmp_path: Path) -> None:
    t = TranscriptorConVivo()
    c = _app(tmp_path, t)
    csrf = _login(c)
    _parcial(c, csrf, b"a", "id=grabacion-1&parte=0")
    c.post("/api/voz/transcribir?id=grabacion-1", content=b"todo", headers={"x-csrf": csrf})
    assert _parcial(c, csrf, b"b", "id=grabacion-1&parte=1").status_code == 409


def test_grabaciones_con_tope_de_cuantas_y_de_tamano() -> None:
    g = voz.Grabaciones(maximo=2, tope_bytes=5)
    g.anadir("grabacion-1", 0, b"a", ahora=0)
    g.anadir("grabacion-2", 0, b"b", ahora=1)
    g.anadir("grabacion-3", 0, b"c", ahora=2)  # la más vieja se va
    with pytest.raises(voz.FueraDeOrden):
        g.anadir("grabacion-1", 1, b"x", ahora=3)
    assert g.anadir("grabacion-3", 1, b"cc", ahora=3) == b"ccc"
    with pytest.raises(ValueError):
        g.anadir("grabacion-3", 2, b"ccc", ahora=4)


def test_grabaciones_caducan() -> None:
    g = voz.Grabaciones(ociosa_s=10)
    g.anadir("grabacion-1", 0, b"a", ahora=0)
    with pytest.raises(voz.FueraDeOrden):
        g.anadir("grabacion-1", 1, b"b", ahora=11)


def test_parcial_pide_sesion_y_csrf(tmp_path: Path) -> None:
    t = TranscriptorConVivo()
    c = _app(tmp_path, t)
    assert c.post("/api/voz/parcial", content=b"x").status_code == 401
    _login(c)
    assert c.post("/api/voz/parcial", content=b"x").status_code == 403
    assert t.parciales == []


def test_parcial_sin_transcriptor_pide_configurar(tmp_path: Path) -> None:
    c = _app(tmp_path, None)
    r = c.post("/api/voz/parcial", content=b"x", headers={"x-csrf": _login(c)})
    assert r.status_code == 428


class SegmentoT:
    def __init__(self, text: str, end: float, words: list[Any] | None = None) -> None:
        self.text = text
        self.end = end
        self.words = words
        self.no_speech_prob = 0.0
        self.compression_ratio = 1.5


class PalabraT:
    def __init__(self, word: str, start: float, end: float) -> None:
        self.word = word
        self.start = start
        self.end = end


class ModeloVivoFalso(ModeloFalso):
    def __init__(self) -> None:
        super().__init__([("gl", 0.5), ("es", 0.4)])
        self.muestras = 0
        self.detecta = 0

    def detect_language(self, pcm: Any) -> tuple[str, float, list[tuple[str, float]]]:
        self.detecta += 1
        return super().detect_language(pcm)

    def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[SegmentoT], None]:
        self.idioma = kw["language"]
        self.muestras = len(pcm)
        self.opciones = kw
        return [SegmentoT(" Hola, ", 0.8), SegmentoT("  ", 1.0), SegmentoT("qué tal. ", 1.9)], None


@sin_ffmpeg
@sin_vad
def test_parcial_usa_el_modelo_vivo_y_solo_el_audio_desde() -> None:
    vivo = voz.Transcriptor("pequeño", ocioso_s=60)
    m = ModeloVivoFalso()
    vivo._m = m
    t = voz.Transcriptor("grande", ocioso_s=60, vivo=vivo)
    out = t.parcial(_tono(3.0), 1.0, None)
    # Solo transcribe lo que va desde `desde`, y los tiempos vuelven en segundos del audio entero.
    assert abs(m.muestras - 2 * voz.MUESTREO) < voz.MUESTREO * 0.1
    assert out["segmentos"] == [{"fin": 1.8, "texto": "Hola,"}, {"fin": 2.9, "texto": "qué tal."}]
    assert out["idioma"] == "es"  # el mejor de los permitidos
    assert abs(out["segundos"] - 3.0) < 0.1
    assert t._m is None  # el grande ni se carga


@sin_ffmpeg
@sin_vad
def test_parcial_con_idioma_no_lo_detecta_otra_vez() -> None:
    t = voz.Transcriptor("pequeño", ocioso_s=60)
    m = ModeloVivoFalso()
    t._m = m
    t.parcial(_tono(1.0), 0, "ca")
    assert m.detecta == 0
    assert m.idioma == "ca"


class ModeloSilencio(ModeloVivoFalso):
    def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[SegmentoT], None]:
        self.idioma = kw["language"]
        return [], None


@sin_ffmpeg
@sin_vad
def test_parcial_con_silencio_no_fija_el_idioma() -> None:
    # Whisper toma el silencio por inglés: sin segmentos, la web no debe quedarse con ese idioma.
    t = voz.Transcriptor("pequeño", ocioso_s=60)
    t._m = ModeloSilencio()
    out = t.parcial(_tono(1.5), 0, None)
    assert out["segmentos"] == []
    assert out["idioma"] is None


@sin_ffmpeg
def test_parcial_sin_audio_nuevo_no_transcribe() -> None:
    t = voz.Transcriptor("pequeño", ocioso_s=60)
    m = ModeloVivoFalso()
    t._m = m
    out = t.parcial(_tono(1.0), 5.0, "es")
    assert out["segmentos"] == []
    assert m.idioma is None


def test_preparar_carga_tambien_el_vivo() -> None:
    vivo = voz.Transcriptor("pequeño", ocioso_s=60)
    vivo._m = ModeloFalso([("es", 1.0)])
    t = voz.Transcriptor("grande", ocioso_s=60, vivo=vivo)
    t._m = ModeloFalso([("es", 1.0)])
    t.preparar()
    assert vivo._reloj is not None  # se usó: su cuenta atrás para soltarlo arrancó


def test_modelo_vivo_por_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANDEJA_WHISPER_MODELO_VIVO", "base")
    t = voz.crear_transcriptor()
    assert t.vivo is not None and t.vivo.modelo == "base"
    monkeypatch.delenv("BANDEJA_WHISPER_MODELO_VIVO")
    monkeypatch.delenv("BANDEJA_WHISPER_MODELO", raising=False)
    # Por defecto, el texto en vivo sale del mismo large-v3 que el final.
    t = voz.crear_transcriptor()
    assert t.vivo is None and t.modelo == "large-v3"


# --- Mismo modelo en vivo, sin segunda pasada ----------------------------------------


class Seg(SegmentoT):
    def __init__(
        self, text: str, end: float, sin_voz: float = 0.0, compresion: float = 1.5
    ) -> None:
        super().__init__(text, end)
        self.no_speech_prob = sin_voz
        self.compression_ratio = compresion


class ModeloQueAlucina(ModeloVivoFalso):
    def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[SegmentoT], None]:
        super().transcribe(pcm, **kw)
        return [
            Seg(" Esmeralda 4-3.", 1.0),
            Seg(" Gràcies.", 1.5, sin_voz=0.95),
            Seg(" no tinc gaire, no tinc gaire, no tinc gaire", 2.5, compresion=3.1),
        ], None


@sin_ffmpeg
@sin_vad
def test_parcial_con_las_opciones_del_final_y_sin_alucinaciones() -> None:
    t = voz.Transcriptor("grande", ocioso_s=60)
    m = ModeloQueAlucina()
    t._m = m
    out = t.parcial(_tono(3.0), 0, "ca")
    assert m.opciones["beam_size"] == 5  # como el texto final
    # Sin pista: con trozos cortos, Whisper la copiaba en vez de oír.
    assert "initial_prompt" not in m.opciones
    assert m.opciones["temperature"] == 0.0  # en medio, sin reintentos
    # Fuera lo que Whisper marca como silencio y los bucles.
    assert [s["texto"] for s in out["segmentos"]] == ["Esmeralda 4-3."]
    t.parcial(_tono(3.0), 0, "ca", final=True)
    assert m.opciones["temperature"][0] == 0.0 and len(m.opciones["temperature"]) > 1


def test_la_ultima_pasada_es_final_y_suelta_la_grabacion(tmp_path: Path) -> None:
    t = TranscriptorConVivo()
    c = _app(tmp_path, t)
    csrf = _login(c)
    _parcial(c, csrf, b"a", "id=grabacion-1&parte=0")
    r = _parcial(c, csrf, b"b", "id=grabacion-1&parte=1&fin=1")
    assert r.status_code == 200 and t.parciales[-1][0] == b"ab"  # la última se transcribe entera
    assert t.finales == [False, True]
    assert _parcial(c, csrf, b"c", "id=grabacion-1&parte=2").status_code == 409  # ya soltada


def test_transcribir_desde_lo_que_falta(tmp_path: Path) -> None:
    t = TranscriptorFalso()
    c = _app(tmp_path, t)
    csrf = _login(c)
    for qs, esperado in (("desde=12.5", 12.5), ("desde=nan", 0.0), ("desde=-1", 0.0), ("", 0.0)):
        c.post(f"/api/voz/transcribir?{qs}", content=b"todo", headers={"x-csrf": csrf})
        assert t.desdes[-1] == esperado


@sin_ffmpeg
def test_transcribir_desde_recorta_el_audio() -> None:
    t = voz.Transcriptor("grande", ocioso_s=60)
    m = ModeloVivoFalso()
    t._m = m
    out = t.transcribir(_tono(3.0), 2.0)
    assert abs(m.muestras - voz.MUESTREO) < voz.MUESTREO * 0.1
    assert abs(out["segundos"] - 1.0) < 0.1


class ModeloConPalabras(ModeloVivoFalso):
    def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[SegmentoT], None]:
        super().transcribe(pcm, **kw)
        self.detectado_con = getattr(self, "detectado_con", None)
        palabras = [
            PalabraT(" Hola,", 0.1, 0.5),
            PalabraT(" ", 0.5, 0.6),
            PalabraT(" qué", 0.7, 0.9),
        ]
        return [SegmentoT(" Hola, qué", 0.9, palabras)], None

    def detect_language(self, pcm: Any) -> tuple[str, float, list[tuple[str, float]]]:
        self.detectado_con = len(pcm)
        return super().detect_language(pcm)


@sin_ffmpeg
@sin_vad
def test_parcial_devuelve_las_palabras_y_detecta_con_todo_el_audio() -> None:
    t = voz.Transcriptor("grande", ocioso_s=60)
    m = ModeloConPalabras()
    t._m = m
    out = t.parcial(_tono(3.0), 2.0, None)
    assert m.opciones["word_timestamps"] is True
    assert m.opciones["vad_parameters"] == {"min_silence_duration_ms": 500}
    assert m.opciones["hallucination_silence_threshold"] == 1.0
    # Las palabras vienen en segundos del audio entero, sin las vacías.
    assert out["palabras"] == [
        {"ini": 2.1, "fin": 2.5, "texto": "Hola,"},
        {"ini": 2.7, "fin": 2.9, "texto": "qué"},
    ]
    # El idioma se mira con lo grabado desde el principio, no solo con el último segundo.
    assert abs(m.detectado_con - 3 * voz.MUESTREO) < voz.MUESTREO * 0.1
    assert out["pausas"] == [{"ini": 2.0, "fin": 3.0}]  # un tono no es voz: todo es pausa


@sin_vad
def test_pausas_entre_la_voz(monkeypatch: pytest.MonkeyPatch) -> None:
    import faster_whisper.vad as fvad

    s = voz.MUESTREO
    trozos = [
        {"start": int(0.1 * s), "end": 2 * s},
        {"start": int(2.1 * s), "end": 3 * s},
        {"start": 4 * s, "end": int(5.5 * s)},
    ]
    monkeypatch.setattr(fvad, "get_speech_timestamps", lambda pcm, opciones: trozos)
    # 0,1 s al principio y entre 2 y 2,1 no llegan a pausa; entre 3 y 4 sí, y al final 0,5 s.
    assert voz.pausas([0.0] * 6 * s, 10.0) == [
        {"ini": 13.0, "fin": 14.0},
        {"ini": 15.5, "fin": 16.0},
    ]


def test_un_apagado_limpio_no_da_500_en_transcribir(tmp_path: Path) -> None:
    """Un `CancelledError` en mitad de la transcripción (el servidor se apaga) es un 503 con
    `Retry-After`, no un 500 que la cola de envío de la web daba por fallo definitivo."""

    class Cancelado(TranscriptorFalso):
        def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
            raise futures.CancelledError

    c = _app(tmp_path, Cancelado())
    r = c.post("/api/voz/transcribir", content=b"audio", headers={"x-csrf": _login(c)})
    assert r.status_code == 503
    assert r.headers["retry-after"] == "5"


def test_transcribir_con_el_pool_apagado_da_503(tmp_path: Path) -> None:
    class Apagado(TranscriptorFalso):
        def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
            raise RuntimeError("cannot schedule new futures after shutdown")

    c = _app(tmp_path, Apagado())
    r = c.post("/api/voz/transcribir", content=b"audio", headers={"x-csrf": _login(c)})
    assert r.status_code == 503 and r.headers["retry-after"] == "5"


def test_cancelar_la_peticion_al_apagar_no_se_convierte_en_una_respuesta(tmp_path: Path) -> None:
    """Si cancelan la propia petición (el servidor se apaga), la cancelación sigue su camino; solo
    el trabajo cancelado por el pool se contesta con 503."""
    import asyncio

    import httpx

    entra = threading.Event()
    suelta = threading.Event()

    class Bloqueado(TranscriptorFalso):
        def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
            entra.set()
            suelta.wait(10)
            return {"texto": "", "idioma": "es", "segundos": 0.0, "modelo": "falso"}

    cliente = _app(tmp_path, Bloqueado())
    csrf = _login(cliente)
    cookies = dict(cliente.cookies)

    async def caso() -> str:
        transporte = httpx.ASGITransport(app=cliente.app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(
            transport=transporte, base_url="https://testserver", cookies=cookies
        ) as c:
            tarea = asyncio.ensure_future(
                c.post("/api/voz/transcribir", content=b"audio", headers={"x-csrf": csrf})
            )
            while not entra.is_set():
                await asyncio.sleep(0.01)
            tarea.cancel()
            try:
                r = await tarea
            except asyncio.CancelledError:
                return "cancelada"
            finally:
                suelta.set()
            return f"respuesta {r.status_code}"

    assert asyncio.run(caso()) == "cancelada"
