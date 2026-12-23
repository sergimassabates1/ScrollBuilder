"""Tickets de un solo uso para abrir el WebSocket de la llamada (el equivalente local al token
efímero de Gemini): guardan el setup bloqueado en el servidor y caducan."""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from typing import Any


class Tickets:
    """Hasta `maximo` tickets vivos; al llenarse sale el que caduca antes. `emitir` corre en un hilo
    (`to_thread`) y `canjear` en el bucle, por eso lleva cerrojo."""

    def __init__(self, vida_s: float, maximo: int) -> None:
        self.vida_s = vida_s
        self.maximo = maximo
        self._vivos: dict[str, tuple[float, dict[str, Any]]] = {}
        self._cerrojo = threading.Lock()

    def emitir(self, cfg: dict[str, Any], *, reloj: Callable[[], float] = time.monotonic) -> str:
        ahora = reloj()
        ticket = secrets.token_urlsafe(24)
        with self._cerrojo:
            for k in [k for k, (hasta, _) in self._vivos.items() if hasta < ahora]:
                self._vivos.pop(k, None)
            if len(self._vivos) >= self.maximo:
                self._vivos.pop(min(self._vivos, key=lambda k: self._vivos[k][0]), None)
            self._vivos[ticket] = (ahora + self.vida_s, cfg)
        return ticket

    def canjear(
        self, ticket: str, *, reloj: Callable[[], float] = time.monotonic
    ) -> dict[str, Any] | None:
        """El setup de un ticket vivo, una sola vez; `None` si no existe, ya se usó o caducó."""
        with self._cerrojo:
            entrada = self._vivos.pop(ticket, None)
        if entrada is None or entrada[0] < reloj():
            return None
        return entrada[1]
