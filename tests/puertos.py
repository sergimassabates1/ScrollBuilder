"""Puertos para las pruebas que arrancan un servidor en un puerto elegido de antemano.

Pedir uno con `bind(..., 0)`, soltarlo y usarlo después es una carrera: el sistema se lo daba a otro
proceso de la batería mientras tanto. Estos salen de debajo del rango que el sistema reparte solo
(32768 en Linux, 49152 en macOS) y cada proceso de pytest tiene su tramo.
"""

import os
import random
import socket

_DESDE, _TRAMO, _TRAMOS = 20000, 180, 64
_siguiente = random.randrange(_TRAMO)  # otra batería del mismo equipo empieza por otro sitio


def libre() -> int:
    global _siguiente
    proceso = int(os.environ.get("PYTEST_XDIST_WORKER", "gw0")[2:]) % _TRAMOS
    for _ in range(_TRAMO):
        puerto = _DESDE + proceso * _TRAMO + _siguiente % _TRAMO
        _siguiente += 1
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", puerto))
            except OSError:
                continue
        return puerto
    raise OSError("sin puertos libres para la prueba")
