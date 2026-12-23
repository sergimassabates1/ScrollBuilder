"""El dictado manda en la GPU: a quién se congela, cuándo se descongela y qué no se toca."""

import logging
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from test_voz_oido import _con_audio, _oido, _palabras

from bandeja import voz_gpu


@pytest.fixture(autouse=True)
def _estado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANDEJA_GPU_CEDIDA_DIR", str(tmp_path / "estado"))
    monkeypatch.setenv("BANDEJA_OIDO_CEDER_GPU", "on")  # aquí sí está encendido
    # Y aun así, sin tocar los procesos reales: cada test fija a quién se puede congelar.
    monkeypatch.setattr(voz_gpu, "usuarios_gpu", lambda: [])
    monkeypatch.setattr(voz_gpu, "gpu_ocupada", lambda: (False, 0))


@pytest.fixture
def otro_trabajo():
    """Un proceso cualquiera que hace de «otro trabajo con la GPU»."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    time.sleep(0.2)
    yield p
    p.kill()
    p.wait()


def _uso(
    pid: int, comm: str = "python", unidad: str = "bandeja-run-x.scope", estado: str = "S"
) -> dict[str, Any]:
    return {"pid": pid, "comm": comm, "cmd": comm, "unidad": unidad, "estado": estado}


def test_el_navegador_y_lo_que_solo_pinta_no_se_congelan_y_un_patron_malo_no_rompe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chrome = _uso(20, "chrome", "app-com.google.Chrome-4242.scope")
    render = {**_uso(21, "python"), "kfd": False}  # solo el render node (pintar): no es cálculo
    calculo = {**_uso(22, "python"), "kfd": True}
    monkeypatch.setattr(voz_gpu, "usuarios_gpu", lambda: [chrome, render, calculo])
    monkeypatch.setattr(voz_gpu, "descendientes", lambda raiz: set())
    assert [u["pid"] for u in voz_gpu.congelables(set())] == [22]
    monkeypatch.setenv("BANDEJA_OIDO_NO_CONGELAR", "([")  # regex inválida: se ignora
    assert [u["pid"] for u in voz_gpu.congelables(set())] == [22]


def _estado_de(pid: int) -> str:
    return voz_gpu._estado(pid)


def _parado(pid: int) -> bool:
    """Si el proceso está parado: la señal se entrega de forma asíncrona, así que se espera."""
    for _ in range(50):
        if _estado_de(pid) == "T":
            return True
        time.sleep(0.02)
    return False


def _cesion(
    monkeypatch: pytest.MonkeyPatch,
    usuarios: list[dict[str, Any]],
    busy: tuple[bool, int] = (True, 100),
) -> voz_gpu.Cesion:
    monkeypatch.setattr(voz_gpu, "usuarios_gpu", lambda: usuarios)
    monkeypatch.setattr(voz_gpu, "gpu_ocupada", lambda: busy)
    # El «otro trabajo» de los tests cuelga de pytest, y lo que cuelga del núcleo es el oído.
    monkeypatch.setattr(voz_gpu, "descendientes", lambda raiz: set())
    c = voz_gpu.Cesion()
    monkeypatch.setattr(c, "_rearmar_helper", lambda: None)  # el vigilante externo, aparte
    return c


def test_solo_se_congela_lo_que_se_puede_parar_sin_hacer_daño(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        voz_gpu,
        "usuarios_gpu",
        lambda: [
            _uso(10, "python"),  # un trabajo cualquiera: sí
            _uso(11, "gnome-shell", "gnome-shell.service"),  # el escritorio: no
            _uso(12, "Xwayland", "app.slice"),  # el escritorio, aunque no sea un servicio: no
            _uso(13, "python", "ollama.service"),  # un servicio del sistema con clientes: no
            _uso(16, "python", "comfy-prueba.service"),  # el de una tarea: sí
            _uso(17, "llama-server", "mi-demo.service"),  # la demo del usuario: sí, sin configurar
            _uso(14, "python", estado="T"),  # ya parado: no
            _uso(15, "stt-whisper"),  # un hijo del núcleo (el oído): no
        ],
    )
    monkeypatch.setattr(voz_gpu, "descendientes", lambda raiz: {15})
    assert [u["pid"] for u in voz_gpu.congelables(set())] == [10, 16, 17]
    monkeypatch.setenv("BANDEJA_OIDO_NO_CONGELAR", "comfy")  # y se puede proteger más
    assert [u["pid"] for u in voz_gpu.congelables(set())] == [10, 17]


def test_lo_que_el_usuario_declara_en_la_config_no_se_congela(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La bandeja no conoce ninguna demo; las que no se paran las pone cada usuario,
    en `gpu_no_congelar` (config.toml) o en `BANDEJA_OIDO_NO_CONGELAR`, y las dos se suman."""
    monkeypatch.setattr(
        voz_gpu,
        "usuarios_gpu",
        lambda: [
            _uso(10, "python"),
            _uso(17, "llama-server", "mi-demo.service"),
            _uso(18, "python", "otra-demo.service"),
        ],
    )
    monkeypatch.setattr(voz_gpu, "descendientes", lambda raiz: set())
    monkeypatch.setattr(voz_gpu, "NO_CONGELAR_CONFIG", ["^mi-demo"])
    assert [u["pid"] for u in voz_gpu.congelables(set())] == [10, 18]
    monkeypatch.setenv("BANDEJA_OIDO_NO_CONGELAR", "otra-demo")
    assert [u["pid"] for u in voz_gpu.congelables(set())] == [10]


def test_con_la_gpu_ocupada_congela_y_al_acabar_el_dictado_descongela(
    monkeypatch: pytest.MonkeyPatch, otro_trabajo: subprocess.Popen[bytes]
) -> None:
    c = _cesion(monkeypatch, [_uso(otro_trabajo.pid)])
    monkeypatch.setattr(voz_gpu, "LEASE_S", 0.4)
    assert c.sospecha(set()) == [otro_trabajo.pid]
    assert _parado(otro_trabajo.pid)
    assert (voz_gpu._estado_dir() / "gpu-cedida.json").exists()
    c.renovar()  # mientras se sigue dictando, sigue parado
    time.sleep(0.2)
    assert _parado(otro_trabajo.pid)
    c.terminar_pronto()
    monkeypatch.setattr(voz_gpu, "LEASE_S", 0.0)  # sin pasadas más allá del plazo: vuelve
    # El apunte se escribe después de descongelar: se espera a él, no solo a que el proceso siga.
    registro, apunte = voz_gpu._estado_dir() / "gpu-cedida.jsonl", ""
    for _ in range(40):
        apunte = registro.read_text() if registro.exists() else ""
        if apunte.endswith("\n"):
            break
        time.sleep(0.1)
    assert _estado_de(otro_trabajo.pid) != "T"
    assert not (voz_gpu._estado_dir() / "gpu-cedida.json").exists()
    assert str(otro_trabajo.pid) in apunte and "GPU al 100 %" in apunte


def test_con_la_gpu_libre_no_se_toca_nada(
    monkeypatch: pytest.MonkeyPatch, otro_trabajo: subprocess.Popen[bytes]
) -> None:
    c = _cesion(monkeypatch, [_uso(otro_trabajo.pid)], busy=(False, 40))
    assert c.sospecha(set()) == []
    assert c.al_preparar(set()) == []
    assert _estado_de(otro_trabajo.pid) != "T"


def test_apagado_por_defecto_y_con_la_variable(
    monkeypatch: pytest.MonkeyPatch, otro_trabajo: subprocess.Popen[bytes]
) -> None:
    c = _cesion(monkeypatch, [_uso(otro_trabajo.pid)])
    monkeypatch.delenv("BANDEJA_OIDO_CEDER_GPU")  # sin la variable: solo diagnóstico
    assert c.sospecha(set()) == []
    assert _estado_de(otro_trabajo.pid) != "T"
    monkeypatch.setenv("BANDEJA_OIDO_CEDER_GPU", "off")
    assert c.sospecha(set()) == []
    assert _estado_de(otro_trabajo.pid) != "T"


def test_tope_de_una_congelacion_seguida_y_enfriamiento(
    monkeypatch: pytest.MonkeyPatch, otro_trabajo: subprocess.Popen[bytes]
) -> None:
    c = _cesion(monkeypatch, [_uso(otro_trabajo.pid)])
    monkeypatch.setattr(voz_gpu, "MAXIMO_S", 0.5)
    monkeypatch.setattr(voz_gpu, "ENFRIAR_S", 30.0)
    assert c.sospecha(set()) == [otro_trabajo.pid]
    assert _parado(otro_trabajo.pid)
    for _ in range(50):  # el dictado sigue (se renueva), pero el tope manda
        c.renovar()
        if not c._congelados:
            break
        time.sleep(0.1)
    assert not c._congelados
    assert c.sospecha(set()) == []  # enfriándose: no se vuelve a congelar enseguida


def test_el_vigilante_externo_descongela_si_el_nucleo_deja_de_renovar(
    monkeypatch: pytest.MonkeyPatch, otro_trabajo: subprocess.Popen[bytes]
) -> None:
    # Un «núcleo» que congela y desaparece (pid inexistente) sin descongelar.
    monkeypatch.setattr(voz_gpu, "usuarios_gpu", lambda: [_uso(otro_trabajo.pid)])
    monkeypatch.setattr(voz_gpu, "gpu_ocupada", lambda: (True, 100))
    monkeypatch.setattr(voz_gpu, "descendientes", lambda raiz: set())
    c = voz_gpu.Cesion()
    muerto = subprocess.Popen([sys.executable, "-c", "pass"])
    muerto.wait()
    monkeypatch.setattr(os, "getpid", lambda: muerto.pid)  # el pid que vigila el vigilante
    assert c.sospecha(set()) == [otro_trabajo.pid]  # arranca el vigilante de verdad
    for _ in range(60):
        if _estado_de(otro_trabajo.pid) != "T":
            break
        time.sleep(0.1)
    assert _estado_de(otro_trabajo.pid) != "T"
    c._congelados.clear()


def test_si_el_nucleo_murio_con_algo_congelado_el_siguiente_arranque_lo_suelta(
    monkeypatch: pytest.MonkeyPatch, otro_trabajo: subprocess.Popen[bytes]
) -> None:
    c = _cesion(monkeypatch, [_uso(otro_trabajo.pid)])
    c.sospecha(set())
    assert _parado(otro_trabajo.pid)
    nuevo = voz_gpu.Cesion()  # otro núcleo: no sabe nada, solo lee el fichero
    assert nuevo.recuperar() == 1
    for _ in range(20):
        if _estado_de(otro_trabajo.pid) != "T":
            break
        time.sleep(0.05)
    assert _estado_de(otro_trabajo.pid) != "T"
    c._congelados.clear()


def test_recuperar_no_toca_un_pid_reutilizado(
    monkeypatch: pytest.MonkeyPatch, otro_trabajo: subprocess.Popen[bytes]
) -> None:
    d = voz_gpu._estado_dir()
    d.mkdir(parents=True)
    (d / "gpu-cedida.json").write_text(
        f'[{{"pid": {otro_trabajo.pid}, "inicio": "otro-arranque", "comm": "python"}}]'
    )
    os.kill(otro_trabajo.pid, signal.SIGSTOP)  # lo para alguien que no es el núcleo
    time.sleep(0.1)
    assert voz_gpu.Cesion().recuperar() == 0
    assert _parado(otro_trabajo.pid)
    os.kill(otro_trabajo.pid, signal.SIGCONT)


# --- cómo lo usa el oído -----------------------------------------------------------------------


class _Registro:
    def __init__(self) -> None:
        self.llamadas: list[str] = []

    def sospecha(self, propios: set[int], motivo: str = "") -> list[int]:
        self.llamadas.append("sospecha")
        return []

    def al_preparar(self, propios: set[int]) -> list[int]:
        self.llamadas.append("preparar")
        return []

    def renovar(self) -> None:
        self.llamadas.append("renovar")

    def terminar_pronto(self) -> None:
        self.llamadas.append("terminar")


def test_una_pasada_lenta_avisa_a_la_cesion_una_vez_y_una_rapida_no(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reg = _Registro()
    monkeypatch.setattr(voz_gpu, "CESION", reg)
    monkeypatch.setattr(voz_gpu, "SOSPECHA_S", 0.1)
    o = _oido(tmp_path, monkeypatch, FALSO_RESPUESTA=_palabras((0.0, 0.4, "Hola")))
    _con_audio(monkeypatch, 2.0, [])
    try:
        o.parcial(b"x", 0.0, None)
        assert reg.llamadas.count("sospecha") == 0
        monkeypatch.setenv("FALSO_RETRASO", "0.5")
        o.soltar()  # el proceso nuevo ya nace con el retraso
        assert o.parcial(b"x", 0.0, None)["palabras"][0]["texto"] == "Hola"
        assert reg.llamadas.count("sospecha") == 1
        assert "renovar" in reg.llamadas and "preparar" not in reg.llamadas
    finally:
        o.soltar()


def test_la_final_deja_que_la_gpu_vuelva_y_preparar_cede_si_hace_falta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reg = _Registro()
    monkeypatch.setattr(voz_gpu, "CESION", reg)
    o = _oido(tmp_path, monkeypatch, FALSO_RESPUESTA=_palabras((0.0, 0.4, "Hola")))
    _con_audio(monkeypatch, 2.0, [])
    try:
        o.preparar()
        o.parcial(b"x", 0.0, None, final=True)
        assert reg.llamadas[0] == "preparar" and reg.llamadas[-1] == "terminar"
    finally:
        o.soltar()


def test_una_pasada_de_2_s_o_mas_deja_su_diagnostico_en_el_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(voz_gpu, "LENTA_MS", 100)
    monkeypatch.setattr(voz_gpu, "TITULAR_GPU", lambda: "TAR-384 (proy-cto)")
    monkeypatch.setattr(voz_gpu, "gpu_ocupada", lambda: (True, 97))
    monkeypatch.setattr(
        voz_gpu,
        "usuarios_gpu",
        lambda: [_uso(4242, "python"), _uso(5, "ollama", "ollama.service")],
    )
    o = _oido(
        tmp_path, monkeypatch, FALSO_RESPUESTA=_palabras((0.0, 0.4, "Hola")), FALSO_RETRASO="0.3"
    )
    _con_audio(monkeypatch, 2.0, [])
    try:
        with caplog.at_level(logging.WARNING, logger="bandeja.voz"):
            o.parcial(b"x", 0.0, None)
        texto = "\n".join(r.getMessage() for r in caplog.records)
        assert "pasada lenta del oído" in texto
        assert "GPU al 97 %" in texto
        assert "4242:python" in texto and "5:ollama(protegido)" in texto
        assert "TAR-384 (proy-cto)" in texto
    finally:
        o.soltar()
