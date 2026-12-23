"""El registro propio de las líneas «dictado vivo»: un fichero por mes con el dispositivo."""

import importlib.util
import json
import time
from pathlib import Path
from typing import Any

import pytest
from test_voz import TranscriptorConVivo, _app, _login  # type: ignore[import-not-found]
from test_voz_ws import _cookie  # type: ignore[import-not-found]

from bandeja import voz_ws
from bandeja.dictado_log import RegistroDictado, carpeta_por_defecto, dispositivo

MOVIL = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"
)
PC = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"


class ConPalabras(TranscriptorConVivo):
    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        return {"palabras": [{"ini": 0.0, "fin": 0.2, "texto": "secreto"}], "segundos": 0.5}


def test_dispositivo_por_user_agent() -> None:
    assert dispositivo(MOVIL) == "movil"
    assert dispositivo("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Safari") == "movil"
    assert dispositivo(PC) == "pc"
    assert dispositivo(None) == "-" and dispositivo("") == "-"


def test_un_fichero_por_mes_con_el_formato_del_log(tmp_path: Path) -> None:
    r = RegistroDictado(tmp_path / "d")
    r.escribir(
        "dictado vivo id=a parte=0", ahora=time.mktime((2026, 12, 14, 9, 5, 7, 0, 0, -1)) + 0.038
    )
    r.escribir("dictado vivo id=b parte=0", ahora=time.mktime((2027, 1, 2, 9, 5, 7, 0, 0, -1)))
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == ["2026-12.log", "2027-01.log"]
    linea = (tmp_path / "d" / "2026-12.log").read_text()
    assert linea.startswith("2026-12-14 09:05:07,038 ") and "dictado vivo id=a" in linea


def test_un_disco_roto_no_rompe_el_dictado(tmp_path: Path) -> None:
    fichero = tmp_path / "ocupado"
    fichero.write_text("x")  # la «carpeta» es un fichero: mkdir falla
    RegistroDictado(fichero / "d").escribir("dictado vivo id=a")


def test_off_apaga_el_registro(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BANDEJA_DICTADO_LOG_DIR", "off")
    assert carpeta_por_defecto(tmp_path) is None
    monkeypatch.delenv("BANDEJA_DICTADO_LOG_DIR")
    assert carpeta_por_defecto(tmp_path) == tmp_path / "dictado-vivo"


def _lineas(carpeta: Path) -> list[str]:
    return [x for f in sorted(carpeta.glob("*.log")) for x in f.read_text().splitlines()]


def test_http_guarda_la_linea_con_el_dispositivo_y_sin_texto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    carpeta = tmp_path / "log"
    monkeypatch.setenv("BANDEJA_DICTADO_LOG_DIR", str(carpeta))
    c = _app(tmp_path, ConPalabras())
    csrf = _login(c)
    for ua, qs in (
        (MOVIL, "id=grabacion-1&parte=0"),
        (PC, "id=grabacion-2&parte=0&nav=830,191,301,3400"),
    ):
        r = c.post(
            f"/api/voz/parcial?{qs}", content=b"a", headers={"x-csrf": csrf, "user-agent": ua}
        )
        assert r.status_code == 200
    movil, pc = _lineas(carpeta)
    assert "dictado vivo id=grabacio" in movil and " via=http disp=movil " in movil
    assert " disp=pc " in pc and "nav_retraso=830" in pc
    assert "secreto" not in movil + pc and "Android" not in movil, "ni texto ni User-Agent"


def test_ws_guarda_la_linea_con_el_dispositivo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(voz_ws, "_hay_libreria", lambda: True)
    carpeta = tmp_path / "log"
    monkeypatch.setenv("BANDEJA_DICTADO_LOG_DIR", str(carpeta))
    c = _app(tmp_path, ConPalabras())
    csrf = _login(c)
    cab = {**_cookie(c), "user-agent": MOVIL}
    with c.websocket_connect("/api/voz/ws", headers=cab) as s:
        s.send_text(json.dumps({"t": "hola", "csrf": csrf, "id": "grabacion-1"}))
        s.send_bytes(b"a")
        assert json.loads(s.receive_text())["t"] == "res"
    (linea,) = _lineas(carpeta)
    assert " via=ws disp=movil " in linea


def test_retraso_produccion_lee_la_carpeta_y_separa_por_dispositivo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = Path(__file__).parents[2] / "ops" / "voz-oido" / "retraso_produccion.py"
    if not script.exists():
        pytest.skip("sin el lector de medidas al lado")
    carpeta = tmp_path / "log"
    monkeypatch.setenv("BANDEJA_DICTADO_LOG_DIR", str(carpeta))
    c = _app(tmp_path, ConPalabras())
    csrf = _login(c)
    for ua, id_, nav in (
        (MOVIL, "movil0001", "900,300,300,3000"),
        (PC, "pc00000001", "600,100,100,1000"),
    ):
        r = c.post(
            f"/api/voz/parcial?id={id_}&parte=0&nav={nav}",
            content=b"a",
            headers={"x-csrf": csrf, "user-agent": ua},
        )
        assert r.status_code == 200
    salida = tmp_path / "s.csv"
    monkeypatch.setattr("sys.argv", ["retraso_produccion.py", str(carpeta), str(salida)])
    spec = importlib.util.spec_from_file_location("retraso_produccion", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main()
    filas = [f.split(",") for f in salida.read_text().splitlines()[1:]]
    assert [(f[0], f[2], f[4]) for f in filas] == [
        ("movil000", "0.9", "movil"),
        ("pc000000", "0.6", "pc"),
    ]
