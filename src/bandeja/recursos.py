"""Recursos del equipo: cuántos runs nuevos caben ahora.

La RAM es un límite real (cada run `claude` ocupa memoria, más los comandos que lance), así que un
lanzador mira cuánta queda antes de arrancar más. La regla es una función pura (`cupo`) y la lectura
de `/proc/meminfo`, de la carga y de la memoria de la GPU (sysfs, `leer`), otra, para poder probarla
con datos falsos. Solo hay dato en Linux: sin él, nada frena por recursos.
"""

from __future__ import annotations

import logging
import math
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

MEMINFO = Path("/proc/meminfo")
DRM = Path("/sys/class/drm")
KB_POR_GB = 1024 * 1024
B_POR_GB = 1024**3
_sin_lectura_avisado = False
# Desde aquí la VRAM es memoria reservada para la GPU, no un resto de la gráfica integrada.
VRAM_RESERVADA = 8 * B_POR_GB


@dataclass(frozen=True)
class Lectura:
    """Foto de los recursos: RAM disponible y total, swap libre, carga a 1 min, nº de CPUs y la
    memoria de la GPU (usada y total; None si el PC no la expone)."""

    mem_disponible_gb: float
    swap_libre_gb: float
    load1: float
    ncpu: int
    mem_total_gb: float | None = None
    gpu_usada_gb: float | None = None
    gpu_total_gb: float | None = None

    @property
    def ram_usada_gb(self) -> float | None:
        """RAM en uso: `MemTotal - MemAvailable` (la que el kernel no puede liberar)."""
        if self.mem_total_gb is None:
            return None
        return max(0.0, self.mem_total_gb - self.mem_disponible_gb)


@dataclass(frozen=True)
class Cupo:
    """Runs nuevos que caben y qué recurso manda (`RAM` o `CPU`)."""

    n: int
    motivo: str


def _kb(texto: str, clave: str) -> int | None:
    for linea in texto.splitlines():
        nombre, _, resto = linea.partition(":")
        if nombre == clave:
            partes = resto.split()
            return int(partes[0]) if partes and partes[0].isdigit() else None
    return None


def _bytes(ruta: Path) -> int | None:
    try:
        texto = ruta.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return int(texto) if texto.isdigit() else None


@dataclass(frozen=True)
class Gpu:
    """La tarjeta con más memoria: GB usados y totales. `compartida`: su memoria es la del
    sistema (gráfica integrada), así que además no puede pasar de la RAM que quede libre."""

    usada_gb: float
    total_gb: float
    compartida: bool = False


def _amd(drm: Path) -> list[Gpu]:
    """Las tarjetas que dan su memoria en sysfs (`mem_info_*`). Con una VRAM reservada de verdad
    cuenta solo la VRAM: la GTT sale de la RAM del sistema, que ya se cuenta aparte, y sumarla
    contaría esa memoria dos veces. Con una VRAM mínima (una gráfica integrada con memoria
    compartida) la GTT es lo que la GPU puede usar y se suma a la VRAM."""
    try:
        tarjetas = sorted(p for p in drm.glob("card[0-9]*") if "-" not in p.name)
    except OSError:
        return []
    out = []
    for tarjeta in tarjetas:
        d = tarjeta / "device"
        vals = [
            _bytes(d / f"mem_info_{n}")
            for n in ("vram_total", "vram_used", "gtt_total", "gtt_used")
        ]
        if any(v is None for v in vals):
            continue
        vt, vu, gt, gu = (int(v) for v in vals if v is not None)
        if vt >= VRAM_RESERVADA:
            out.append(Gpu(vu / B_POR_GB, vt / B_POR_GB))
        else:
            out.append(Gpu((vu + gu) / B_POR_GB, (vt + gt) / B_POR_GB, compartida=True))
    return out


class SinLectura(Exception):
    """Hay `nvidia-smi` pero no contesta: no se sabe cuánta memoria queda."""


class SinCifras(SinLectura):
    """`nvidia-smi` contesta pero no da la memoria (`[N/A]`, como en un DGX Spark): no la dará."""


def _nvidia() -> list[Gpu]:
    """Las tarjetas NVIDIA según `nvidia-smi` (su driver no las da en sysfs). `SinLectura` si está
    y falla o tarda más de 5 s."""
    if not shutil.which("nvidia-smi"):
        return []
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SinLectura from exc
    if r.returncode != 0:
        raise SinLectura
    out = []
    for linea in r.stdout.splitlines():
        try:
            usada, total = (float(x) / 1024 for x in linea.split(","))  # MiB
        except ValueError:
            continue
        out.append(Gpu(usada, total))
    if not out and r.stdout.strip():  # «[N/A]»: hay tarjeta, pero no se sabe cuánto le queda
        raise SinCifras
    return out


def _sin_nvidia(drm: Path) -> bool:
    """El sistema enseña sus tarjetas o sus dispositivos PCI y ninguno es NVIDIA: un
    `nvidia-smi` que falle sobra. Se miran los dos: sin `nvidia-drm`, la NVIDIA solo está en PCI."""
    raiz = drm.parents[2]
    if (raiz / "dev/dxg").exists():  # WSL: la tarjeta no sale en /sys
        return False
    try:
        rutas = [
            *drm.glob("card[0-9]*/device/vendor"),
            *(raiz / "sys/bus/pci/devices").glob("*/vendor"),
        ]
        fabricantes = {f.read_text().strip() for f in rutas}
    except OSError:
        return False
    return bool(fabricantes) and "0x10de" not in fabricantes


def tarjeta(
    drm: Path = DRM, nvidia: Callable[[], list[Gpu]] = _nvidia, estricta: bool = False
) -> Gpu | None:
    """La GPU con más memoria de las que se pueden leer; None si no hay ninguna. Con `estricta`,
    una NVIDIA que no contesta es `SinLectura`, no «no hay»."""
    try:
        de_nvidia = nvidia()
    except SinLectura:
        if estricta and not _sin_nvidia(drm):
            raise
        de_nvidia = []
    todas = [g for g in [*_amd(drm), *de_nvidia] if g.total_gb > 0]
    return max(todas, key=lambda g: g.total_gb, default=None)


def leer_gpu(drm: Path = DRM) -> tuple[float, float] | None:
    """Memoria de la GPU en GB, `(usada, total)` (`tarjeta`); None si no hay o no se lee."""
    g = tarjeta(drm)
    return None if g is None else (g.usada_gb, g.total_gb)


def leer(meminfo: Path = MEMINFO, drm: Path = DRM) -> Lectura | None:
    """Lee `/proc/meminfo`, `os.getloadavg()` y la memoria de la GPU; None si el sistema no da la
    RAM o la carga (entonces el lanzador no frena por recursos: mejor eso que parar por un dato que
    no existe). Sin GPU legible, solo faltan sus campos: nunca frena por ella."""
    try:
        texto = meminfo.read_text(encoding="utf-8")
        disponible = _kb(texto, "MemAvailable")
        total = _kb(texto, "MemTotal")
        swap = _kb(texto, "SwapFree")
        if disponible is None:
            return None
        load1 = os.getloadavg()[0]
    except (OSError, UnicodeDecodeError):
        global _sin_lectura_avisado
        if not _sin_lectura_avisado:  # en macOS falla siempre y Ajustes lee a cada rato
            _sin_lectura_avisado = True
            log.warning("no se pudieron leer los recursos del equipo")
        return None
    gpu = leer_gpu(drm)
    return Lectura(
        mem_disponible_gb=disponible / KB_POR_GB,
        swap_libre_gb=(swap or 0) / KB_POR_GB,
        load1=load1,
        ncpu=os.cpu_count() or 1,
        mem_total_gb=None if total is None else total / KB_POR_GB,
        gpu_usada_gb=None if gpu is None else gpu[0],
        gpu_total_gb=None if gpu is None else gpu[1],
    )


def gpu_llena(lectura: Lectura | None, gpu_max_gb: float | None) -> bool:
    """La memoria de la GPU en uso llegó al máximo puesto: no se lanza nada que la use.
    Sin máximo, sin lectura o sin GPU, no frena."""
    return (
        lectura is not None
        and gpu_max_gb is not None
        and lectura.gpu_usada_gb is not None
        and lectura.gpu_usada_gb >= gpu_max_gb
    )


def cupo(
    lectura: Lectura,
    *,
    por_run_gb: float,
    reserva_gb: float,
    max_load: float,
    ram_max_gb: float | None = None,
    suelo_gb: float = 2.0,
) -> Cupo:
    """Cuántos runs nuevos caben: por RAM, `floor((máx - usada) / por_run)` (mínimo 0), con el
    máximo puesto (`ram_max_gb`) y la RAM en uso; sin máximo (o sin `MemTotal`), lo que
    queda libre tras la reserva: `floor((libre - reserva) / por_run)`. Por CPU, ninguno si la carga
    a 1 min por CPU pasa de `max_load`. Manda el menor; si los dos fallan, la RAM. El swap no
    resta: `MemAvailable` ya cuenta lo que el kernel puede liberar."""
    usada = lectura.ram_usada_gb
    if ram_max_gb is not None and usada is not None:
        por_ram = max(0, math.floor((ram_max_gb - usada) / por_run_gb))
        # Suelo duro: pase lo que pase con el máximo (p. ej. «liberar 0»), la RAM libre no baja de
        # `suelo_gb` por culpa de los runs nuevos.
        por_ram = min(
            por_ram, max(0, math.floor((lectura.mem_disponible_gb - suelo_gb) / por_run_gb))
        )
    else:
        por_ram = max(0, math.floor((lectura.mem_disponible_gb - reserva_gb) / por_run_gb))
    if lectura.load1 / max(lectura.ncpu, 1) > max_load and por_ram > 0:
        return Cupo(0, "CPU")
    return Cupo(por_ram, "RAM")
