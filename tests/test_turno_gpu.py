"""El turno de la GPU: dos trabajos no se pisan, un proceso muerto no lo retiene, no se arranca sin
memoria y sin gráfica no se nota."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bandeja import recursos, turno_gpu
from bandeja.store import Store, VersionConflict

LINUX = pytest.mark.skipif(not turno_gpu.inicio(os.getpid()), reason="sin /proc")
LIBRE = (2.0, 24.0, 22.0)  # usada, total y libre en GB
TRABAJO = """
import sys
from pathlib import Path
from bandeja import turno_gpu
from bandeja.store import Store
sys.exit(turno_gpu.usar(Store(Path(sys.argv[1])), sys.argv[3:], task=sys.argv[2], by="yo",
                        leer=lambda: (2.0, 24.0, 22.0), cada_s=0.05))
"""


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _gpu(store: Store) -> dict[str, Any]:
    doc = store.get("gpu", "main")
    return dict(doc["data"]) if doc else {}


def _lanzar(store: Store, task: str, *orden: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", TRABAJO, str(store.path), task, *orden])


def _hasta(cuando: Callable[[], Any]) -> Any:
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        if valor := cuando():
            return valor
        time.sleep(0.05)
    raise AssertionError("no ha pasado")


@LINUX
def test_dos_trabajos_van_de_uno_en_uno_y_uno_muerto_no_retiene_la_gpu(store: Store) -> None:
    uno = _lanzar(store, "A", "sleep", "60")
    hijo = _hasta(lambda: (_gpu(store).get("holder") or {}).get("hijo"))
    dos = _lanzar(store, "B", "true")
    try:
        _hasta(lambda: [q["task"] for q in _gpu(store).get("queue") or []] == ["B"])
        uno.kill()  # muere quien pidió el turno, pero su trabajo sigue: no se le quita
        uno.wait()
        time.sleep(0.5)
        assert _gpu(store)["holder"]["task"] == "A" and dos.poll() is None
        os.kill(hijo, signal.SIGKILL)  # ahora sí se ha acabado
        assert dos.wait(timeout=20) == 0
    finally:
        for p in (uno, dos):
            p.kill()
        if turno_gpu.inicio(hijo):
            os.kill(hijo, signal.SIGKILL)
    assert _gpu(store)["holder"] is None and _gpu(store)["queue"] == []


@LINUX
def test_sin_memoria_no_arranca_y_lo_que_no_cabe_se_rechaza(store: Store, tmp_path: Path) -> None:
    marca = tmp_path / "ha-corrido"
    llena = lambda: (20.0, 24.0, 4.0)  # noqa: E731

    def usar(gb: float) -> int:
        return turno_gpu.usar(
            store, ["touch", str(marca)], task="A", by="yo", pide_gb=gb, leer=llena,
            cada_s=0.01, espera_max_s=0.05,
        )  # fmt: skip

    assert usar(8) == 75 and not marca.exists() and _gpu(store)["queue"] == []
    assert usar(40) == 2 and not marca.exists()
    assert usar(4) == 0 and marca.exists()


@LINUX
def test_el_turno_escrito_a_mano_se_respeta_y_el_de_la_propia_tarea_se_usa(store: Store) -> None:
    a_mano = {"task": "A", "by": "yo", "since": "2026-01-01T00:00:00Z"}
    store.set("gpu", "main", {"holder": a_mano, "queue": []}, None)
    comun = {"by": "yo", "leer": lambda: LIBRE, "cada_s": 0.01, "espera_max_s": 0.05}
    assert turno_gpu.usar(store, ["true"], task="B", **comun) == 75  # type: ignore[arg-type]
    assert _gpu(store)["holder"] == a_mano
    assert turno_gpu.usar(store, ["true"], task="A", **comun) == 0  # type: ignore[arg-type]
    assert _gpu(store)["holder"]["task"] == "A" and "pid" not in _gpu(store)["holder"]


@LINUX
def test_si_muere_la_orden_lo_escrito_a_mano_sigue_siendo_de_su_tarea(store: Store) -> None:
    a_mano = {"task": "A", "by": "yo", "since": "2026-01-01T00:00:00Z"}
    store.set("gpu", "main", {"holder": a_mano, "queue": []}, None)
    uno = _lanzar(store, "A", "sleep", "60")
    hijo = _hasta(lambda: (_gpu(store).get("holder") or {}).get("hijo"))
    uno.kill()
    uno.wait()
    os.kill(hijo, signal.SIGKILL)
    _hasta(lambda: not turno_gpu.inicio(hijo))
    turno_gpu.limpiar(store)
    assert {k: v for k, v in _gpu(store)["holder"].items() if k != "beatAt"} == a_mano


@LINUX
def test_una_orden_que_vuelve_a_pedir_turno_no_se_espera_a_si_misma(store: Store) -> None:
    dentro = [sys.executable, "-c", TRABAJO, str(store.path), "B", "true"]
    fuera = _lanzar(store, "A", *dentro)
    try:
        assert fuera.wait(timeout=20) == 0
    finally:
        fuera.kill()
    assert _gpu(store)["holder"] is None and _gpu(store)["queue"] == []


def _no_contesta() -> tuple[float, float, float]:
    raise recursos.SinLectura


@LINUX
@pytest.mark.parametrize("ocupada", [True, False], ids=["turno-ajeno", "esperando-memoria"])
def test_si_nvidia_no_contesta_no_arranca_sin_turno_ni_da_la_memoria_por_buena(
    store: Store, tmp_path: Path, ocupada: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    ajeno = {"task": "B", "by": "yo", "since": "2026-01-01T00:00:00Z"}
    store.set("gpu", "main", {"holder": ajeno if ocupada else None, "queue": []}, None)
    lecturas = iter([] if ocupada else [(23.0, 24.0, 1.0)])  # después, todas fallan

    def leer() -> tuple[float, float, float]:
        return next(lecturas, None) or _no_contesta()

    marca = tmp_path / "ha-corrido"
    salida = turno_gpu.usar(
        store, ["touch", str(marca)], task="A", by="yo", pide_gb=12, leer=leer,
        cada_s=0.01, espera_max_s=0.1,
    )  # fmt: skip
    assert salida == 75 and not marca.exists()
    assert _gpu(store)["holder"] == (ajeno if ocupada else None)
    dicho = capsys.readouterr().err
    assert ocupada or ("nvidia-smi" in dicho and "Ctrl+C" in dicho)


def test_una_nvidia_que_falla_no_es_un_equipo_sin_grafica(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    falso = tmp_path / "bin" / "nvidia-smi"
    falso.parent.mkdir()
    falso.write_text("#!/bin/sh\nexit 9\n")
    falso.chmod(0o755)
    monkeypatch.setenv("PATH", str(falso.parent))
    with pytest.raises(recursos.SinLectura):
        recursos.tarjeta(tmp_path / "drm", estricta=True)
    assert recursos.tarjeta(tmp_path / "drm") is None  # los frenos de recursos siguen como estaban
    # Con las tarjetas a la vista y ninguna NVIDIA, ese `nvidia-smi` sobra
    amd = _sysfs(tmp_path / "amd", 8, 8)
    (amd / "card0" / "device" / "vendor").write_text("0x1002\n")
    assert recursos.tarjeta(amd, estricta=True) is not None


@LINUX
def test_si_el_tablero_no_deja_escribir_no_arranca(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def chocar(*_: Any, **__: Any) -> None:
        raise VersionConflict("gpu", "main", 1)

    monkeypatch.setattr(store, "set", chocar)  # los 20 intentos de cada escritura
    monkeypatch.setattr(turno_gpu.time, "sleep", lambda _: None)
    marca = tmp_path / "ha-corrido"
    salida = turno_gpu.usar(
        store, ["touch", str(marca)], task="A", by="yo", leer=lambda: LIBRE, espera_max_s=0
    )
    assert salida == 75 and not marca.exists()


def test_una_orden_que_no_existe_se_dice_en_una_frase(
    store: Store, capsys: pytest.CaptureFixture[str]
) -> None:
    for leer in (lambda: LIBRE, lambda: None):
        assert turno_gpu.usar(store, ["no-existe-7f3a"], task="A", by="yo", leer=leer) == 127
    assert "no-existe-7f3a" in capsys.readouterr().err
    assert not _gpu(store).get("holder")


def test_sin_grafica_la_orden_corre_y_no_se_escribe_nada(store: Store) -> None:
    assert turno_gpu.usar(store, ["true"], task="A", by="yo", leer=lambda: None) == 0
    assert store.get("gpu", "main") is None
    assert turno_gpu.usar(store, ["sh", "-c", "git push"], task="A", by="yo") == 2


def _sysfs(raiz: Path, vram: int, gtt: int) -> Path:
    d = raiz / "card0" / "device"
    d.mkdir(parents=True)
    for nombre, gb in (("vram_total", vram), ("vram_used", 0), ("gtt_total", gtt), ("gtt_used", 0)):
        (d / f"mem_info_{nombre}").write_text(str(gb * 1024**3))
    return raiz


def test_la_memoria_de_amd_de_nvidia_y_la_compartida(tmp_path: Path) -> None:
    ninguna: list[recursos.Gpu] = []
    assert recursos.tarjeta(tmp_path, nvidia=lambda: ninguna) is None
    integrada = recursos.tarjeta(_sysfs(tmp_path / "apu", 1, 31), nvidia=lambda: ninguna)
    assert integrada == recursos.Gpu(0, 32, compartida=True)
    dedicada = recursos.tarjeta(tmp_path / "apu", nvidia=lambda: [recursos.Gpu(1, 48)])
    assert dedicada == recursos.Gpu(1, 48)  # manda la de más memoria


@pytest.mark.parametrize(("fabricante", "wsl", "espera"), [
    ("0x8086", False, False), ("0x10de", False, True), ("0x1414", True, True),
    ("0x8086 0x10de", False, True),  # la placa sale en DRM y la NVIDIA solo en PCI
])  # fmt: skip
def test_sin_tarjeta_un_nvidia_smi_que_falla_no_hace_esperar(
    tmp_path: Path, fabricante: str, wsl: bool, espera: bool
) -> None:
    for i, uno in enumerate(fabricante.split()):
        pci = tmp_path / f"sys/bus/pci/devices/0000:0{i}:00.0"
        pci.mkdir(parents=True)
        (pci / "vendor").write_text(f"{uno}\n")
    if " " in fabricante:
        placa = tmp_path / "sys/class/drm/card0/device"
        placa.mkdir(parents=True)
        (placa / "vendor").write_text(f"{fabricante.split()[0]}\n")
    if wsl:
        (tmp_path / "dev").mkdir()
        (tmp_path / "dev/dxg").touch()

    def falla() -> list[recursos.Gpu]:
        raise recursos.SinLectura

    drm = tmp_path / "sys/class/drm"
    if espera:
        with pytest.raises(recursos.SinLectura):
            recursos.tarjeta(drm, nvidia=falla, estricta=True)
    else:
        assert recursos.tarjeta(drm, nvidia=falla, estricta=True) is None


@pytest.mark.parametrize("salida", ["[N/A], [N/A]", ""])
def test_una_nvidia_sin_cifras_de_memoria_no_es_un_equipo_sin_grafica(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, salida: str
) -> None:
    smi = tmp_path / "bin/nvidia-smi"
    smi.parent.mkdir()
    smi.write_text(f"#!/bin/sh\necho '{salida}'\n")
    smi.chmod(0o755)
    monkeypatch.setenv("PATH", f"{smi.parent}:{os.environ['PATH']}")
    drm = tmp_path / "sys/class/drm"
    if salida:
        with pytest.raises(recursos.SinCifras):
            recursos.tarjeta(drm, estricta=True)
        assert recursos.leer_gpu(drm) is None  # ni cifra inventada ni tope que frene
        hay = turno_gpu.estado(Store(tmp_path / "t.db"), drm)
        assert hay is not None and "de uno en uno" in hay["aviso"] and "totalGb" not in hay
    else:
        assert recursos.tarjeta(drm, estricta=True) is None


@pytest.mark.parametrize("ocupada", [False, True])
def test_sin_cifras_de_memoria_corre_con_turno_y_respeta_el_de_otro(
    store: Store, tmp_path: Path, ocupada: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    ajeno = {"task": "B", "by": "yo", "since": "2026-01-01T00:00:00Z"}
    store.set("gpu", "main", {"holder": ajeno if ocupada else None, "queue": []}, None)

    def leer() -> tuple[float, float, float]:
        raise recursos.SinCifras

    marca = tmp_path / "ha-corrido"
    salida = turno_gpu.usar(
        store, ["touch", str(marca)], task="A", by="yo", pide_gb=500, leer=leer,
        cada_s=0.01, espera_max_s=0.1,
    )  # fmt: skip
    assert (salida, marca.exists()) == ((75, False) if ocupada else (0, True))
    assert "sin comprobar la memoria ni --gb" in capsys.readouterr().err
    assert _gpu(store)["holder"] == (ajeno if ocupada else None)
