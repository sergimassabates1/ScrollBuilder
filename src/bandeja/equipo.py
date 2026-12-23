"""Qué equipo es este y qué voz local le conviene.

La bandeja mira el equipo antes de recomendar un Whisper local: con una GPU NVIDIA con CUDA y
memoria libre va `large-v3` en la GPU; con solo procesador, un modelo pequeño y un aviso de que va
más lento. `faster-whisper` usa CTranslate2, que acelera con CUDA y en el resto va por CPU (una GPU
AMD no cuenta).
"""

from __future__ import annotations

import os
import subprocess
from importlib.util import find_spec
from typing import Any

from bandeja import i18n

# large-v3 en float16 ocupa unos 3 GB de la GPU; con margen para el resto de lo que haya abierto.
VRAM_MIN_MB = 4096
NVIDIA_SMI_TIMEOUT_S = 5


def _gpu_nvidia() -> dict[str, Any] | None:
    """La primera GPU NVIDIA según `nvidia-smi`, o None si no hay (o no responde)."""
    try:
        r = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=NVIDIA_SMI_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    linea = (r.stdout or "").strip().splitlines()
    if r.returncode != 0 or not linea:
        return None
    nombre, _, resto = linea[0].partition(",")
    try:
        total, libre = (int(float(x)) for x in resto.split(","))
    except ValueError:
        return None
    return {"nombre": nombre.strip(), "vram_total_mb": total, "vram_libre_mb": libre}


def _cuda_en_ctranslate2() -> bool:
    """CTranslate2 (lo que usa faster-whisper) ve alguna GPU CUDA."""
    if find_spec("ctranslate2") is None:
        return False
    try:
        import ctranslate2  # type: ignore[import-not-found,import-untyped,unused-ignore]

        return int(ctranslate2.get_cuda_device_count()) > 0
    except Exception:
        return False


def detectar() -> dict[str, Any]:
    """`{hilos, gpu: {nombre, vram_total_mb, vram_libre_mb} | None, cuda, faster_whisper}`.

    `cuda` es que hay GPU NVIDIA y que CTranslate2 puede usarla; sin faster-whisper instalado no se
    puede comprobar, así que se fía de que `nvidia-smi` la ve (el aviso del instalador cubre el
    resto)."""
    gpu = _gpu_nvidia()
    instalado = find_spec("faster_whisper") is not None
    cuda = gpu is not None and (_cuda_en_ctranslate2() if instalado else True)
    return {
        "hilos": os.cpu_count() or 1,
        "gpu": gpu,
        "cuda": cuda,
        "faster_whisper": instalado,
    }


def recomendar(equipo: dict[str, Any]) -> dict[str, Any]:
    """El Whisper local que conviene: `{modelo, dispositivo, compute_type, motivo, aviso}`."""
    gpu = equipo.get("gpu")
    if equipo.get("cuda") and gpu and gpu["vram_libre_mb"] >= VRAM_MIN_MB:
        libre = gpu["vram_libre_mb"] / 1024
        return {
            "modelo": "large-v3",
            "dispositivo": "cuda",
            "compute_type": "float16",
            "motivo": i18n.t("{0} con {1} GB libres").format(gpu["nombre"], format(libre, ".0f")),
            "aviso": None,
        }
    if equipo.get("cuda") and gpu:
        motivo = i18n.t("{0} con poca memoria libre ({1} MB)").format(
            gpu["nombre"], gpu["vram_libre_mb"]
        )
    else:
        motivo = i18n.t("solo procesador ({0} hilos)").format(equipo.get("hilos", 1))
    return {
        "modelo": "small",
        "dispositivo": "cpu",
        "compute_type": "int8",
        "motivo": motivo,
        "aviso": i18n.t(
            "Sin una GPU NVIDIA libre va en el procesador: es más lento y menos preciso "
            "que en la nube."
        ),
    }
