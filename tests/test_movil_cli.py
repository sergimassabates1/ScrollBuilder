"""`bandeja movil` contra una bandeja en marcha: pide la contraseña y pinta el QR."""

import io
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from navegador import CLAVE, config, servidor
from test_acceso import SistemaFalso

from bandeja import movil_cli
from bandeja.acceso import Acceso
from bandeja.store import Store


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="solo pide la contraseña en Linux")
def test_bandeja_movil_entra_con_la_contrasena(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    acceso = Acceso(tmp_path, 8790, SistemaFalso(), espera=lambda s: None, reintentos=1)
    acceso.tailscale()
    acceso.esperar()
    monkeypatch.setattr(sys, "stdin", _Terminal())
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")  # la contraseña no pasa por un proxy
    cfg = config(tmp_path)
    with servidor(tmp_path, Store(tmp_path / "t.db"), acceso=acceso) as url:
        puerto = int(url.rsplit(":", 1)[1].strip("/"))
        monkeypatch.setattr("getpass.getpass", lambda _: "mala")
        assert movil_cli.main(cfg, puerto) == 2
        assert "incorrectos" in capsys.readouterr().err
        monkeypatch.setattr("getpass.getpass", lambda _: CLAVE)
        assert movil_cli.main(cfg, puerto) == 0
    salida = capsys.readouterr().out
    assert "█" in salida and "pc.mi-red.ts.net" in salida and "/movil#" not in salida


@pytest.mark.parametrize("dueno", [None, 1])  # no se puede saber, o es de otro usuario
def test_bandeja_movil_no_pide_la_contrasena_a_lo_que_no_es_tuyo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    dueno: int | None,
) -> None:
    tabla = tmp_path / "tcp"
    monkeypatch.setattr(movil_cli, "TABLAS_TCP", (tabla,))
    monkeypatch.setattr(sys, "stdin", _Terminal())
    monkeypatch.setattr("getpass.getpass", lambda _: pytest.fail("pidió la contraseña"))
    cfg = config(tmp_path)
    with servidor(tmp_path, Store(tmp_path / "t.db")) as url:
        puerto = int(url.rsplit(":", 1)[1].strip("/"))
        if dueno is not None:
            fila = f"0: 0100007F:{puerto:04X} 00000000:0000 0A 0:0 0:0 0 {os.getuid() + dueno} 0 1"
            tabla.write_text(f"cabecera\n{fila}\n")
        assert movil_cli.main(cfg, puerto) == 2
    assert "no uso tu contraseña" in capsys.readouterr().err


def test_bandeja_movil_no_envia_la_contrasena_si_el_puerto_cambia_de_manos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    respuestas = iter([True, False])  # mío al pedirla; ya no al ir a enviarla
    monkeypatch.setattr(movil_cli, "_escucha_mio", lambda puerto: next(respuestas))
    monkeypatch.setattr(sys, "stdin", _Terminal())
    monkeypatch.setattr("getpass.getpass", lambda _: CLAVE)
    pedidas: list[str] = []
    pedir = movil_cli._pedir

    def anotar(base: str, ruta: str, *args: Any) -> tuple[dict[str, Any], str]:
        pedidas.append(ruta)
        return pedir(base, ruta, *args)

    monkeypatch.setattr(movil_cli, "_pedir", anotar)
    cfg = config(tmp_path)
    with servidor(tmp_path, Store(tmp_path / "t.db")) as url:
        assert movil_cli.main(cfg, int(url.rsplit(":", 1)[1].strip("/"))) == 2
    assert pedidas == ["/api/salud"]
    assert "no uso tu contraseña" in capsys.readouterr().err
