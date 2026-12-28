"""Registro propio de las líneas «dictado vivo».

journald del usuario solo guarda ~3 días, y el p90 del retraso del dictado en producción
se mide con dictados reales. Cada línea que el núcleo escribe en su log también se añade aquí, a un
fichero por mes (`<datos>/dictado-vivo/AAAA-MM.log`) con el mismo formato que el log del núcleo,
para poder leerlo igual que un volcado de `journalctl`.

Sin datos personales: solo tiempos, el id corto del dictado y el tipo de dispositivo; nunca el texto
ni el User-Agent entero.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from bandeja import i18n

log = logging.getLogger(__name__)

_MOVIL = ("mobi", "android", "iphone", "ipad", "ipod")


def dispositivo(user_agent: str | None) -> str:
    """`movil` o `pc` según el User-Agent (`-` si el navegador no lo manda)."""
    ua = (user_agent or "").lower()
    if not ua:
        return "-"
    return "movil" if any(s in ua for s in _MOVIL) else "pc"


def carpeta_por_defecto(data_dir: Path) -> Path | None:
    """`BANDEJA_DICTADO_LOG_DIR` manda (`off` lo apaga); si no, `<datos>/dictado-vivo`."""
    env = os.environ.get("BANDEJA_DICTADO_LOG_DIR")
    if env is not None:
        return None if env.strip().lower() in ("", "off") else Path(env).expanduser()
    return data_dir / "dictado-vivo"


class RegistroDictado:
    """Añade líneas a `<carpeta>/AAAA-MM.log`. Nunca rompe un dictado: un fallo de disco se avisa
    una vez y se sigue."""

    def __init__(self, carpeta: Path | None) -> None:
        self.carpeta = carpeta
        self._cierre = threading.Lock()
        self._avisado = False

    def escribir(self, mensaje: str, ahora: float | None = None) -> None:
        if self.carpeta is None:
            return
        t = time.time() if ahora is None else ahora
        lt = time.localtime(t)
        # Mismo formato que el log del núcleo (`%(asctime)s`): la hora local con milisegundos.
        sello = time.strftime("%Y-%m-%d %H:%M:%S", lt) + f",{int((t % 1) * 1000):03d}"
        linea = f"{sello} bandeja.app INFO {mensaje}\n"
        try:
            with self._cierre:
                self.carpeta.mkdir(parents=True, exist_ok=True)
                with (self.carpeta / f"{time.strftime('%Y-%m', lt)}.log").open(
                    "a", encoding="utf-8"
                ) as f:
                    f.write(linea)
        except OSError as exc:
            if not self._avisado:
                self._avisado = True
                log.warning(i18n.t("no se pudo guardar el registro del dictado en vivo: %s"), exc)
