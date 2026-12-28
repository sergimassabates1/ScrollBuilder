"""Pasada final del dictado en catalán.

El oído de la GPU da el texto en vivo del catalán (Whisper turbo, 0,6-1,0 s de retraso) pero se
equivoca más que large-v3 (WER 8-10 % frente a 3,4 %). Al soltar el micro, el texto que se
queda es el de large-v3 en el procesador. Una sola pasada sobre toda la grabación tarda 5-12 s
(dictados de 28-40 s: el codificador de Whisper procesa ventanas de 30 s y la decodificación va
palabra a palabra), muy por encima de los 4 s que se aceptan. Por eso large-v3 **no espera a que se
pare**: mientras se habla, cada trozo cerrado por una pausa se transcribe en segundo plano (un
solo hilo, a la cola) y al parar solo queda la cola que falta por la última pausa.

Flujo (el núcleo llama desde `/api/voz/parcial` y desde la conexión continua, con el `id` de la
grabación):

- `seguir(id, audio, idioma, res)`: tras cada pasada en vivo. Apunta las pausas que vio el VAD y,
  si no hay ya un trozo en marcha y hay un corte entre `minimo_s` y `maximo_s` desde el último,
  lanza el trozo `[hasta, corte)`.
- `nuevos(id)`: los trozos ya repasados que la web aún no tiene. Viajan con la pasada en vivo y
  sustituyen a lo que se veía de ese tramo sin esperar a parar.
- `cerrar(id, audio, idioma)`: al llegar la pasada final. Lanza la cola `[hasta, fin)`.
- `esperar(id, plazo_s)`: la web lo pide cuando ya tiene el texto en vivo; devuelve el texto de
  los trozos y la cola juntos, o `None` si no hay nada fiable (la web se queda con lo que ya veía).

Solo para los idiomas de `idiomas()` (hoy, el catalán). Nada de esto toca el texto en vivo: si algo
falla aquí, la web sigue con lo que se veía.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from bandeja import i18n

log = logging.getLogger("bandeja.voz")

MINIMO_S = (
    6.0  # un trozo de menos que esto no compensa una pasada (el codificador mira 30 s siempre)
)
MAXIMO_S = 25.0  # y uno de más de esto no cabe con holgura en una ventana de Whisper
PAUSA_MIN_S = 0.4  # una pausa más corta que esto no es un sitio donde cortar
# La pausa que sigue abierta al final de lo oído (puede ser el final del dictado: se suelta el micro
# con ~0,5-1 s de silencio) ya vale para cortar con esto: el trozo sale antes de pulsar parar.
PAUSA_ABIERTA_S = 0.6
CORTE_ABIERTA_S = 0.25  # y se corta tan adentro de ella, pase lo que pase después
OCIOSO_S = 300.0  # un dictado sin pasadas en este tiempo se olvida
DICTADOS_MAX = 8


@dataclass
class _Dictado:
    uso: float
    hasta: float = 0.0  # lo transcrito (o ya en marcha) llega hasta este segundo del audio
    huecos: dict[float, float] = field(default_factory=dict)  # centro de la pausa → su duración
    trozos: list[Future[str]] = field(default_factory=list)
    tramos: list[tuple[float, float]] = field(
        default_factory=list
    )  # de qué segundo a cuál va cada uno
    dichos: int = 0  # cuántos se han mandado ya a la web
    cola: Future[str] | None = None
    cerrado: bool = False
    idioma: str | None = None


class PasadaFinal:
    def __init__(
        self,
        texto_de: Callable[[Any, str], str],
        idiomas: Callable[[], tuple[str, ...]],
        decodificar: Callable[[Any], Any],
        *,
        minimo_s: float = MINIMO_S,
        maximo_s: float = MAXIMO_S,
        minimo_de: Callable[[str], float] | None = None,  # si depende del idioma (del modelo)
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._texto_de = texto_de
        self._idiomas = idiomas
        self._decodificar = decodificar
        self._minimo_de = minimo_de or (lambda idioma: minimo_s)
        self.maximo_s = maximo_s
        self._reloj = reloj
        self._d: dict[str, _Dictado] = {}
        self._candado = threading.Lock()
        # Un solo hilo: los trozos se transcriben uno tras otro, y la cola va detrás del último.
        self._hilo = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bandeja-voz-final")

    # --- por dentro -------------------------------------------------------------------------

    def _dictado(self, id_: str) -> _Dictado:
        """Con el candado cogido."""
        ahora = self._reloj()
        for k in [k for k, d in self._d.items() if ahora - d.uso > OCIOSO_S]:
            del self._d[k]
        d = self._d.get(id_)
        if d is None:
            while len(self._d) >= DICTADOS_MAX:
                del self._d[min(self._d, key=lambda k: self._d[k].uso)]
            d = self._d[id_] = _Dictado(uso=ahora)
        d.uso = ahora
        return d

    def _hacer(self, audio: Any, ini: float, fin: float | None, idioma: str) -> str:
        from bandeja.voz import MUESTREO

        pcm = self._decodificar(audio)
        trozo = pcm[int(ini * MUESTREO) : None if fin is None else int(fin * MUESTREO)]
        if len(trozo) / MUESTREO < 0.3:
            return ""
        return self._texto_de(trozo, idioma)

    @staticmethod
    def _en_idioma(d: _Dictado, idioma: str | None) -> None:
        """Con el candado cogido. Si la detección cambia de idea (al principio dudaba), lo ya
        transcrito en el otro idioma no vale: se empieza de nuevo."""
        if d.idioma not in (None, idioma):
            for f in d.trozos:
                f.cancel()
            d.trozos, d.tramos, d.dichos, d.hasta = [], [], 0, 0.0
        d.idioma = idioma

    @staticmethod
    def _en_marcha(d: _Dictado) -> bool:
        return any(not f.done() for f in d.trozos)

    # --- lo que llama el núcleo -------------------------------------------------------------

    def seguir(self, id_: str, audio: Any, idioma: str | None, res: dict[str, Any]) -> bool:
        """Tras una pasada en vivo: si ya hay un trozo cerrado por una pausa, lo lanza. Devuelve si
        lanzó uno."""
        if not id_ or idioma is None or idioma not in self._idiomas():
            return False
        dur = float(res.get("segundos") or 0.0)
        with self._candado:
            d = self._dictado(id_)
            if d.cerrado:
                return False
            self._en_idioma(d, idioma)
            for p in res.get("pausas") or []:
                ini, largo = float(p["ini"]), float(p["fin"]) - float(p["ini"])
                if float(p["fin"]) < dur - 0.1:  # cerrada: hubo voz después
                    if largo >= PAUSA_MIN_S:
                        d.huecos[round(ini + largo / 2, 2)] = largo
                elif largo >= PAUSA_ABIERTA_S:  # abierta: sigue el silencio
                    d.huecos[round(ini + CORTE_ABIERTA_S, 2)] = largo
            for k in [k for k in d.huecos if k <= d.hasta]:
                del d.huecos[k]
            if self._en_marcha(d):
                return False
            minimo = self._minimo_de(idioma)
            candidatos = [c for c in d.huecos if d.hasta + minimo <= c <= d.hasta + self.maximo_s]
            if candidatos:
                corte = max(candidatos)  # si se tardó en estar libre, se pone al día
            elif lejos := [c for c in d.huecos if c > d.hasta + self.maximo_s]:
                corte = min(lejos)  # mucho rato sin pausas: un trozo largo, y no todo para el final
            else:
                return False
            d.trozos.append(self._hilo.submit(self._hacer, audio, d.hasta, corte, idioma))
            d.tramos.append((d.hasta, corte))
            d.hasta = corte
            return True

    def nuevos(self, id_: str) -> list[dict[str, Any]]:
        """Los trozos `{ini, fin, texto}` que ya están repasados y no se han mandado. Cada uno sale
        una vez: si se pierde por el camino, su texto llega igual al parar."""
        out: list[dict[str, Any]] = []
        with self._candado:
            d = self._d.get(id_)
            while d is not None and d.dichos < len(d.trozos) and d.trozos[d.dichos].done():
                f, (ini, fin) = d.trozos[d.dichos], d.tramos[d.dichos]
                d.dichos += 1
                if not f.cancelled() and f.exception() is None and (texto := f.result()):
                    out.append({"ini": ini, "fin": fin, "texto": texto})
        return out

    def cerrar(self, id_: str, audio: Any, idioma: str | None) -> bool:
        """Llegó la pasada final: lanza lo que falta desde el último corte. Idempotente."""
        if not id_ or idioma not in self._idiomas():
            return False
        with self._candado:
            d = self._dictado(id_)
            if not d.cerrado:
                d.cerrado = True
                self._en_idioma(d, idioma)
                d.cola = self._hilo.submit(self._hacer, audio, d.hasta, None, idioma)
            return True

    def esperar(self, id_: str, plazo_s: float) -> dict[str, Any] | None:
        """El texto de todo el dictado, esperando como mucho `plazo_s`; `None` si no hay pasada
        final para este id, no acabó a tiempo o falló (la web se queda con el texto en vivo)."""
        with self._candado:
            d = self._d.get(id_)
            cola = d.cola if d is not None else None
            trozos = list(d.trozos) if d is not None else []
        if d is None or cola is None:
            return None
        limite = self._reloj() + plazo_s
        textos: list[str] = []
        try:
            for f in (*trozos, cola):
                textos.append(f.result(timeout=max(0.0, limite - self._reloj())))
        except TimeoutError:
            log.warning(i18n.t("pasada final: no acabó en %.0f s"), plazo_s)
            return None
        except Exception:
            log.warning(i18n.t("pasada final: falló"), exc_info=True)
            return None
        with self._candado:
            self._d.pop(id_, None)
        return {"texto": " ".join(t for t in textos if t), "trozos": len(textos)}

    def soltar(self) -> None:
        self._hilo.shutdown(wait=False, cancel_futures=True)
