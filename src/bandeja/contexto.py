"""Cuánto lleva usado cada conversación de su ventana de contexto.

Como el indicador de Claude Code: el contexto es lo que ocupó la última llamada al modelo del hilo
principal (entrada + caché leída + caché escrita + su salida); los subagentes tienen el suyo y no
cuentan. La ventana la trae el `result` de `claude -p` (`modelUsage.<modelo>.contextWindow`). Un
`/compact` (o la compactación automática) emite `compact_boundary` con los tokens de antes y de
después.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from bandeja import i18n

COMPACTAR = "/compact"
_CAMPOS = (
    "input_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
    "output_tokens",
)


def _entero(valor: Any) -> int:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) and valor > 0 else 0


def _ahora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _miles(n: int) -> str:
    return f"{n / 1000:.1f} k".replace(".", ",") if n >= 1000 else str(n)


class Contexto:
    def __init__(self, previo: dict[str, Any] | None = None) -> None:
        previo = previo if isinstance(previo, dict) else {}
        self.tokens = _entero(previo.get("tokens"))
        self.ventana = _entero(previo.get("ventana"))
        self.modelo = ""
        c = previo.get("compactado")
        self.compactado: dict[str, Any] | None = c if isinstance(c, dict) else None
        self.cambiado = False
        self._por_id: dict[str, dict[str, int]] = {}
        self._ultimo = ""

    def init(self, ev: dict[str, Any]) -> None:
        self.modelo = str(ev.get("model") or "")

    def mensaje(self, mensaje: Any, padre: str | None) -> dict[str, Any] | None:
        """Un mensaje del modelo (`message_start` o `assistant`); devuelve el evento del directo si
        el contexto cambió."""
        if padre or not isinstance(mensaje, dict) or not isinstance(mensaje.get("usage"), dict):
            return None
        self._ultimo = str(mensaje.get("id") or self._ultimo or "?")
        return self._sumar(mensaje["usage"])

    def delta(self, usage: Any, padre: str | None) -> dict[str, Any] | None:
        """`message_delta`: trae la salida final del último mensaje (el `assistant` lleva la de su
        arranque)."""
        if padre or not self._ultimo or not isinstance(usage, dict):
            return None
        return self._sumar(usage)

    def _sumar(self, usage: dict[str, Any]) -> dict[str, Any] | None:
        # Por campo, el mayor visto: un `assistant` que llega después del delta no lo rebaja.
        u = self._por_id.setdefault(self._ultimo, {})
        for k in _CAMPOS:
            u[k] = max(u.get(k, 0), _entero(usage.get(k)))
        tokens = sum(u.values())
        if not tokens or tokens == self.tokens:
            return None
        self.tokens = tokens
        self.cambiado = True
        return self.evento()

    def compactar(self, meta: Any) -> tuple[dict[str, Any], str]:
        """`compact_boundary`: el evento del directo y la nota que queda en el hilo."""
        meta = meta if isinstance(meta, dict) else {}
        antes, despues = _entero(meta.get("pre_tokens")), _entero(meta.get("post_tokens"))
        auto = meta.get("trigger") == "auto"
        self.tokens = despues
        self._por_id.clear()  # lo de antes de compactar ya no está en el contexto
        self.compactado = {"at": _ahora(), "antes": antes, "despues": despues, "auto": auto}
        self.cambiado = True
        quien = (
            i18n.t("Claude compactó la conversación") if auto else i18n.t("Conversación compactada")
        )
        nota = i18n.t("\n\n**{0}**: de {1} a {2} tokens de contexto.\n\n").format(
            quien, _miles(antes), _miles(despues)
        )
        return self.evento(), nota

    def resultado(self, ev: dict[str, Any]) -> dict[str, Any] | None:
        """El `result` trae la ventana del modelo; la del hilo principal o, si no, la mayor."""
        uso = ev.get("modelUsage")
        if not isinstance(uso, dict):
            return None
        ventanas = {
            m: _entero(u.get("contextWindow")) if isinstance(u, dict) else 0 for m, u in uso.items()
        }
        ventana = ventanas.get(self.modelo) or max(ventanas.values(), default=0)
        if not ventana or ventana == self.ventana:
            return None
        self.ventana = ventana
        self.cambiado = True
        return self.evento()

    def evento(self) -> dict[str, Any]:
        return {"type": "contexto", **self.doc()}

    def doc(self) -> dict[str, Any]:
        out: dict[str, Any] = {"tokens": self.tokens, "ventana": self.ventana or None}
        out["at"] = _ahora()
        if self.compactado:
            out["compactado"] = self.compactado
        return out
