"""Mientras alguien dicta, el dictado va delante de lo demás que hace el servidor.

Python solo ejecuta un hilo a la vez y, con varios pidiendo turno, cada uno se lo queda hasta 5 ms.
Una pasada del texto en vivo suelta y vuelve a pedir el turno cientos de veces (una por cada trocito
que mira el VAD): con unas pocas lecturas del tablero a la vez, lo que tarda 0,4 s pasaba a tardar
varios, y el texto salía al parar. Con turnos cortos la espera casi desaparece.

- `dictando()`: llega audio en vivo. Pone los turnos cortos hasta `DURA_S` después del último aviso.
- `activa()`: si hay un dictado ahora. Lo de fondo que puede esperar un poco, espera.
"""

from __future__ import annotations

import sys
import threading
import time

TURNO_S = 0.0005  # con menos, cambiar de hilo empieza a costar más de lo que ahorra
DURA_S = 5.0  # una pausa para pensar no es el final del dictado

_candado = threading.Lock()
_hasta = 0.0
_normal: float | None = None  # el turno de antes; None = no hay dictado


def dictando() -> None:
    global _hasta, _normal
    with _candado:
        _hasta = time.monotonic() + DURA_S
        if _normal is not None:
            return  # el reloj que ya corre verá la hora nueva
        _normal = sys.getswitchinterval()
        sys.setswitchinterval(min(TURNO_S, _normal))
        _reloj(DURA_S)


def activa() -> bool:
    with _candado:
        return _normal is not None


def soltar() -> None:
    """El dictado se da por acabado ya."""
    global _hasta
    with _candado:
        _hasta = 0.0
    _acabar()


def _reloj(segundos: float) -> None:
    t = threading.Timer(segundos, _acabar)
    t.daemon = True
    t.start()


def _acabar() -> None:
    global _normal
    with _candado:
        if _normal is None:
            return
        if (falta := _hasta - time.monotonic()) > 0:
            _reloj(falta)
            return
        sys.setswitchinterval(_normal)
        _normal = None
