"""El texto en vivo por una conexión continua (`voz_ws.py`)."""

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from test_voz import TranscriptorConVivo, _app, _login  # type: ignore[import-not-found]

from bandeja import app as app_mod
from bandeja import voz_ws


@pytest.fixture(autouse=True)
def _con_websocket(monkeypatch: pytest.MonkeyPatch) -> None:
    """El `TestClient` habla WebSocket sin servidor: no hace falta `websockets` en el entorno."""
    monkeypatch.setattr(voz_ws, "_hay_libreria", lambda: True)


class Palabras(TranscriptorConVivo):
    """Una palabra por pasada, con lo que recibió, para ver qué audio y qué `desde` llegaron."""

    pausa = 0.0

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        self.parciales.append((audio, desde, idioma))
        self.finales.append(final)
        if self.pausa:
            time.sleep(self.pausa)
        n = len(audio)
        return {
            "palabras": [{"ini": 0.0, "fin": 0.2, "texto": f"w{n}"}],
            "segundos": 0.5,
            "idioma": "es",
        }


def _cookie(c: TestClient) -> dict[str, str]:
    """La cookie de sesión a mano: es `Secure` y el `TestClient` no la manda a un `ws://`."""
    return {"cookie": "; ".join(f"{k}={v}" for k, v in c.cookies.items())}


@contextmanager
def _abrir(c: TestClient, csrf: str, id_: str = "grabacion-1") -> Iterator[Any]:
    with c.websocket_connect("/api/voz/ws", headers=_cookie(c)) as s:
        s.send_text(json.dumps({"t": "hola", "csrf": csrf, "id": id_}))
        yield s


def _res(s: Any) -> dict[str, Any]:
    m = json.loads(s.receive_text())
    assert m["t"] == "res", m
    return m  # type: ignore[no-any-return]


def test_un_trozo_da_una_pasada_con_su_cola_y_su_tiempo(tmp_path: Path) -> None:
    t = Palabras()
    c = _app(tmp_path, t)
    with _abrir(c, _login(c)) as s:
        s.send_text(json.dumps({"t": "est", "desde": 1.5, "gen": 3, "idioma": "ca"}))
        s.send_bytes(b"cabecera")
        m = _res(s)
    assert m["parte"] == 0 and m["n"] == 1 and m["final"] is False
    assert (m["desde"], m["gen"]) == (1.5, 3)
    assert m["r"]["palabras"][0]["texto"] == "w8"
    assert isinstance(m["cola"], int) and isinstance(m["pasada"], int)
    assert t.parciales == [(b"cabecera", 1.5, "ca")]


def test_la_pasada_junta_lo_que_llego_mientras_corria_la_anterior(tmp_path: Path) -> None:
    t = Palabras()
    t.pausa = 0.3
    c = _app(tmp_path, t)
    with _abrir(c, _login(c)) as s:
        s.send_bytes(b"a")
        time.sleep(0.1)  # la primera pasada ya corre
        s.send_bytes(b"b")
        s.send_bytes(b"c")
        primera, segunda = _res(s), _res(s)
    assert (primera["n"], segunda["n"]) == (1, 3)
    assert [p[0] for p in t.parciales] == [b"a", b"abc"]
    assert (primera["parte"], segunda["parte"]) == (0, 1)


def test_fin_hace_la_pasada_final_con_todo_el_audio_y_cierra(tmp_path: Path) -> None:
    t = Palabras()
    c = _app(tmp_path, t)
    with _abrir(c, _login(c)) as s:
        s.send_bytes(b"uno")
        _res(s)
        s.send_bytes(b"dos")
        s.send_text(json.dumps({"t": "fin"}))
        m = _res(s)
        while not m["final"]:
            m = _res(s)
        with pytest.raises(WebSocketDisconnect):
            s.receive_text()
    assert t.finales[-1] is True
    assert t.parciales[-1][0] == b"unodos"


def test_el_nav_de_la_web_sale_en_el_log_de_la_pasada_siguiente(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    c = _app(tmp_path, Palabras())
    with caplog.at_level("INFO", logger="bandeja.app"), _abrir(c, _login(c)) as s:
        s.send_text(json.dumps({"t": "est", "desde": 0, "gen": 0, "nav": "830,191,301,3400,12,95"}))
        s.send_bytes(b"a")
        _res(s)
    (linea,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith("dictado vivo")]
    assert "via=ws" in linea and "cola=" in linea
    assert linea.endswith(
        "nav_cola=12 nav_red=95 nav_retraso=830 nav_rtt=191 nav_cada=301 nav_ventana=3400"
    )


def test_sin_sesion_no_abre(tmp_path: Path) -> None:
    c = _app(tmp_path, Palabras())
    with pytest.raises(WebSocketDisconnect), c.websocket_connect("/api/voz/ws"):
        pass


def test_csrf_malo_cierra(tmp_path: Path) -> None:
    c = _app(tmp_path, Palabras())
    _login(c)
    with _abrir(c, "no-es-el-csrf") as s, pytest.raises(WebSocketDisconnect) as e:
        s.receive_text()
    assert e.value.code == 4403


def test_origen_de_otra_web_no_abre(tmp_path: Path) -> None:
    c = _app(tmp_path, Palabras())
    _login(c)
    with (
        pytest.raises(WebSocketDisconnect),
        c.websocket_connect(
            "/api/voz/ws", headers={**_cookie(c), "origin": "https://otra.example"}
        ),
    ):
        pass
    with c.websocket_connect("/api/voz/ws", headers={**_cookie(c), "origin": "https://testserver"}):
        pass  # el de la propia bandeja sí abre (y cierra por no mandar el «hola»)


def test_id_raro_cierra(tmp_path: Path) -> None:
    c = _app(tmp_path, Palabras())
    with _abrir(c, _login(c), id_="../../x") as s, pytest.raises(WebSocketDisconnect) as e:
        s.receive_text()
    assert e.value.code == 4400


def test_proveedor_sin_texto_en_vivo_avisa_y_cierra(tmp_path: Path) -> None:
    t = Palabras()
    t.en_vivo = False  # type: ignore[attr-defined]
    c = _app(tmp_path, t)
    with _abrir(c, _login(c)) as s:
        m = json.loads(s.receive_text())
        assert (m["t"], m["status"]) == ("error", 501)
        with pytest.raises(WebSocketDisconnect):
            s.receive_text()


def test_preparar_dice_si_hay_conexion_continua(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = _app(tmp_path, Palabras())
    csrf = _login(c)
    assert c.post("/api/voz/preparar", headers={"x-csrf": csrf}).json()["ws"] is True
    monkeypatch.setenv("BANDEJA_DICTADO_WS", "off")
    assert c.post("/api/voz/preparar", headers={"x-csrf": csrf}).json()["ws"] is False
    with pytest.raises(WebSocketDisconnect), c.websocket_connect("/api/voz/ws", headers=_cookie(c)):
        pass


def test_http_cuenta_la_cola_y_la_pasada_del_servidor(tmp_path: Path) -> None:
    c = _app(tmp_path, Palabras())
    csrf = _login(c)
    r = c.post("/api/voz/parcial?id=grabacion-1&parte=0", content=b"a", headers={"x-csrf": csrf})
    sv = r.json()["servidor"]
    assert isinstance(sv["cola"], int) and isinstance(sv["pasada"], int)


def test_dos_conexiones_a_la_vez_no_se_mezclan(tmp_path: Path) -> None:
    t = Palabras()
    c = _app(tmp_path, t)
    csrf = _login(c)
    with _abrir(c, csrf, "grabacion-a") as sa, _abrir(c, csrf, "grabacion-b") as sb:
        sa.send_bytes(b"AAAA")
        sb.send_bytes(b"bb")
        assert _res(sa)["r"]["palabras"][0]["texto"] == "w4"
        assert _res(sb)["r"]["palabras"][0]["texto"] == "w2"


def test_sin_libreria_de_websocket_no_se_ofrece(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voz_ws, "_hay_libreria", lambda: False)
    assert voz_ws.disponible() is False


def test_con_pcm16_el_oido_recibe_el_audio_ya_decodificado_y_acumulado(tmp_path: Path) -> None:
    np = pytest.importorskip("numpy")  # `bandeja[voz]`: sin él no hay audio que decodificar

    t = Palabras()
    c = _app(tmp_path, t)
    csrf = _login(c)
    uno = np.array([0, 16384, -16384, 32767], dtype="<i2").tobytes()
    with c.websocket_connect("/api/voz/ws", headers=_cookie(c)) as s:
        s.send_text(
            json.dumps({"t": "hola", "csrf": csrf, "id": "grabacion-1", "formato": "pcm16"})
        )
        s.send_bytes(uno + b"\x01")  # un byte suelto de un trozo cortado
        primera = _res(s)
        s.send_bytes(b"\x00" + uno)  # lo completa
        s.send_text(json.dumps({"t": "fin"}))
        m = _res(s)
        while not m["final"]:
            m = _res(s)
    audio0 = t.parciales[0][0]
    assert audio0.dtype == np.float32 and len(audio0) == 4
    assert audio0[1] == 0.5 and audio0[2] == -0.5
    ultimo = t.parciales[-1][0]
    assert len(ultimo) == 9  # 4 + el que se completó + 4
    assert primera["n"] == 1
    assert t.finales[-1] is True


def test_un_dictado_largo_no_se_corta_ni_cambia_lo_que_otro_hilo_lee() -> None:
    """Si el audio creciera pisando lo ya entregado, la pasada final leería otra cosa."""
    np = pytest.importorskip("numpy")
    p = voz_ws._Pcm()
    p.HUECO = 3  # type: ignore[misc]  # crece a menudo
    minuto = np.full(60 * 16_000, 8192, dtype="<i2").tobytes()
    vistas = [p.sumar(minuto, voz_ws.MUESTREO * 2 * 3700) for _ in range(20)]
    assert len(vistas[-1]) == 20 * 60 * 16_000
    assert all(len(v) == (i + 1) * 60 * 16_000 for i, v in enumerate(vistas))
    assert vistas[0].min() == vistas[-1].min() == vistas[-1].max() == 0.25


def test_pcm16_respeta_el_tope_de_tamano(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("numpy")  # `bandeja[voz]`: el PCM se acumula con numpy
    monkeypatch.setattr(app_mod, "AUDIO_MAX_S", 1)
    t = Palabras()
    c = _app(tmp_path, t)
    csrf = _login(c)
    with c.websocket_connect("/api/voz/ws", headers=_cookie(c)) as s:
        s.send_text(
            json.dumps({"t": "hola", "csrf": csrf, "id": "grabacion-1", "formato": "pcm16"})
        )
        s.send_bytes(b"\x00" * (2 * 16_000 + 2))
        m = json.loads(s.receive_text())
        assert (m["t"], m["status"]) == ("error", 413)


def test_con_un_modelo_en_el_procesador_el_vivo_descansa_y_la_final_no_espera(
    tmp_path: Path,
) -> None:
    """Pasadas seguidas tendrían el procesador siempre ocupado; al parar, el texto sale ya."""
    t = Palabras()
    t.cada_s = 30.0  # type: ignore[attr-defined]
    c = _app(tmp_path, t)
    t0 = time.monotonic()
    with _abrir(c, _login(c)) as s:
        s.send_bytes(b"a")
        _res(s)
        for b in (b"b", b"c", b"d"):
            s.send_bytes(b)
        time.sleep(0.3)
        s.send_text(json.dumps({"t": "fin"}))
        assert _res(s)["final"] is True
    assert t.finales == [False, True] and t.parciales[-1][0] == b"abcd"
    assert time.monotonic() - t0 < 20
