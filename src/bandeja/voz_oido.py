"""Oído en la GPU para el texto en vivo del dictado.

Hasta ahora el texto en vivo lo daba large-v3 en el procesador (faster-whisper no usa la GPU AMD):
1,6-3 s por pasada, así que el texto iba 2-4 s por detrás de la voz. Aquí lo da Parakeet TDT 0.6B
v3 con whisper.cpp en Vulkan (0,12 s por frase, WER 2,6 % frente a 2,9 % de Whisper turbo,
~0,9 GB de GPU), en un proceso aparte (`stt-server`, que no va en este paquete) que carga el modelo
una vez y contesta por tuberías. Con pasadas de ~0,2-0,4 s, la web puede subir trozos de 300 ms
y repasar cada vez lo que lleva sin fijar.

El proceso se carga al arrancar el núcleo y al empezar a dictar o a llamar (`preparar`), y se queda
cargado: con memoria de sobra los ~2 GB de los dos oídos no pesan y ninguna llamada
espera a que carguen. Un vigilante lo vuelve a levantar si el proceso muere en reposo.
`BANDEJA_OIDO_OCIOSO_S=900` (segundos) lo suelta tras ese rato sin uso, como antes (libera la GPU
en un equipo justo). Si no está instalado (`crear_oido` devuelve `None`) o falla, se sigue con
Whisper en CPU como antes: nunca deja de dictar.

Las mismas defensas contra alucinaciones que el camino de Whisper, adaptadas: VAD de
Silero (sin voz en el trozo, el oído ni se llama), sin pista del texto anterior (Parakeet no la
admite), palabras dentro de un silencio de ≥ 2 s descartadas, filtro de bucles por compresión y de
las frases fantasma de los vídeos.

Un oído por idioma: Parakeet v3 cubre 25 idiomas europeos, con español e inglés, pero
**no el catalán**. Para él hay un segundo proceso (`stt-whisper`, que tampoco va aquí) con Whisper
large-v3-turbo q8_0 en la misma GPU (Vulkan), que además detecta el idioma entre es, ca y en. Lo
reparte `OidoDoble`: con el idioma ya fijado por la web, `ca` va a Whisper y `es`/`en` a Parakeet;
sin idioma (el principio de cada dictado) oye Whisper, que detecta, y solo cuando está seguro lo da
por fijado. Si Whisper no está instalado o falla, se queda como antes (Parakeet; el catalán, en el
procesador).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import select
import subprocess
import threading
import time
import unicodedata
import zlib
from pathlib import Path
from typing import Any

from bandeja import i18n, voz_gpu
from bandeja.voz import (
    COMPRESION_MAX,
    FANTASMAS,
    IDIOMAS,
    MUESTREO,
    cortes,
    decodificar,
    ocioso_por_defecto,
    pausas,
    preferido,
)

log = logging.getLogger("bandeja.voz")

MODELO = "parakeet-tdt-0.6b-v3"
MODELO_WHISPER = "whisper-large-v3-turbo-q8_0"
# Detección de idioma de Whisper: con poco audio se equivoca y con mucha confianza
# («Ottawa és l'encantadora…» sale inglés 0,89 a los 3 s y español 0,81 a los 5 s; catalán 0,97 a
# los 8 s). Se da por fijada con esta confianza y este mínimo de voz; antes, la web la fija sola a
# los 8 s.
DETECCION_CONFIANZA = 0.95
# Sesgo al español (el dictado es casi siempre en español de España): «es» se fija con una sola
# pasada y esta confianza (sin esperar a verlo dos veces), y el catalán o el inglés siguen
# necesitando verse dos veces con DETECCION_CONFIANZA; si la detección duda, se queda en «es».
DETECCION_CONFIANZA_ES = 0.95  # como el catalán: se midió un catalán claro como es 0,81 a los 5 s
DETECCION_VOZ_S = 4.0
# Y tiene que salir lo mismo en dos pasadas seguidas, con menos de esto entre una y otra: una sola
# detección equivocada y segura dejaba todo el dictado en otro idioma (WER 0,8-0,9).
DETECCION_REPETIDA_S = 5.0
# El codificador de Whisper mira 30 s por defecto; recortado al audio recibido más este margen (en
# posiciones de 20 ms) la pasada tarda la mitad. 0 lo deja entero.
WHISPER_MARGEN = 60
# Con el audio cortado a media palabra Whisper a veces se pone a repetir una frase. Con
# `BANDEJA_OIDO_CORTA_BUCLES=1` el servidor lo corta y lo dice con `bucle`. **NO USAR**
# (medido): no baja el p90 y pierde texto.
# El mismo audio sin su último trozo suele salir bien: se repite la
# pasada quitando esto del final, hasta dos veces.
BUCLE_RECORTES_S = (0.3, 0.6)
DIR_POR_DEFECTO = Path.home() / ".local" / "share" / "bandeja" / "oido"
VIGILAR_S = 10  # cada cuánto mira el vigilante si el proceso sigue vivo
VIGILAR_MAX_S = 15 * 60  # y lo máximo que espera entre intentos si no consigue levantarlo
REINTENTO_S = 60  # tras no arrancar, hasta pasado esto no se vuelve a intentar: va Whisper
ARRANQUE_S = 90  # cargar el modelo en la GPU: ~2 s en frío; esto es el tope
RESPUESTA_S = 20  # una pasada tarda ~0,2-0,6 s: más es un proceso colgado
# Una palabra dentro de un silencio así no la dijo nadie. Con menos de 2 s el VAD se come palabras
# cortas («y», «si», «o», «porque») que Parakeet sí oye: con 0,5 s el WER pasaba de 0,7 % a 6 %.
PAUSA_LARGA_S = 2.0
SEGUNDOS_MIN = 0.3
SEGUNDOS_MAX = 60.0  # la web corta cada ≤ 25 s; un trozo más largo se oye por partes


def _apagado() -> bool:
    return os.environ.get("BANDEJA_OIDO", "").lower() in ("whisper", "off", "0", "no")


def _base() -> Path:
    return Path(os.environ.get("BANDEJA_OIDO_DIR") or DIR_POR_DEFECTO)


def crear_oido_parakeet() -> OidoParakeet | None:
    """Parakeet si está instalado (`stt-server` y un modelo Parakeet en `BANDEJA_OIDO_DIR`, por
    defecto `~/.local/share/bandeja/oido`); `None` si no, o si `BANDEJA_OIDO=whisper` lo apaga."""
    if _apagado():
        return None
    base = _base()
    servidor = base / "stt-server"
    modelos = sorted(base.glob("ggml-parakeet*.bin"), key=lambda p: ("q8_0" not in p.name, p.name))
    if not servidor.is_file() or not os.access(servidor, os.X_OK) or not modelos:
        return None
    return OidoParakeet(
        [str(servidor), str(modelos[0]), str(os.environ.get("BANDEJA_OIDO_HILOS") or 4)],
        entorno={"LD_LIBRARY_PATH": str(base)},
    )


def crear_oido_whisper() -> OidoWhisper | None:
    """Whisper turbo en la GPU si está instalado (`stt-whisper` y un modelo
    `ggml-large-v3-turbo*.bin` en `BANDEJA_OIDO_DIR`); `None` si no, o si `BANDEJA_OIDO=whisper`
    lo apaga. `BANDEJA_OIDO_CATALAN=off` lo deja fuera (solo Parakeet)."""
    if _apagado() or os.environ.get("BANDEJA_OIDO_CATALAN", "").lower() in ("off", "0", "no"):
        return None
    base = _base()
    servidor = base / "stt-whisper"
    modelos = sorted(
        base.glob("ggml-large-v3-turbo*.bin"), key=lambda p: ("q8_0" not in p.name, p.name)
    )
    if not servidor.is_file() or not os.access(servidor, os.X_OK) or not modelos:
        return None
    margen = os.environ.get("BANDEJA_OIDO_CATALAN_MARGEN")
    # Cortar los bucles del decodificador. NO USAR: no baja el p90 y pierde
    # texto.
    corta = os.environ.get("BANDEJA_OIDO_CORTA_BUCLES", "").lower() in ("1", "on", "si", "sí")
    if corta:
        log.warning(i18n.t("BANDEJA_OIDO_CORTA_BUCLES=1: opción descartada, pierde texto; quítala"))
    return OidoWhisper(
        [
            str(servidor),
            str(modelos[0]),
            str(os.environ.get("BANDEJA_OIDO_HILOS") or 4),
            str(int(margen) if margen and margen.isdigit() else WHISPER_MARGEN),
        ],
        entorno={"LD_LIBRARY_PATH": str(base), **({"STT_CORTA_BUCLES": "1"} if corta else {})},
    )


def crear_oido() -> OidoParakeet | OidoWhisper | OidoDoble | None:
    """El oído de la GPU: Parakeet y Whisper repartidos por idioma si están los dos, o el que
    haya; `None` si no hay ninguno (o `BANDEJA_OIDO=whisper`): va Whisper en el procesador."""
    parakeet, whisper = crear_oido_parakeet(), crear_oido_whisper()
    if parakeet is not None and whisper is not None:
        return OidoDoble(parakeet, whisper)
    return parakeet or whisper


def _letras(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto.lower()) if c.isalnum())


def sin_repeticion(palabras: list[dict[str, Any]], minimo: int = 4) -> list[dict[str, Any]]:
    """Quita lo que Whisper repite en una ventana sin terminar: los puntos suspensivos
    sueltos («…», «...») o pegados a una palabra («...homides») y una tanda de `minimo` palabras
    o más que vuelve a salir justo detrás
    («Casa Blanca és un dels llocs… Casa Blanca és un dels llocs…»). Nadie dicta la misma
    frase dos veces seguidas palabra por palabra."""
    pal = [
        {**w, "texto": str(w["texto"]).lstrip(".…")} for w in palabras if _letras(str(w["texto"]))
    ]
    claves = [_letras(str(w["texto"])) for w in pal]
    i = 0
    while i < len(pal):
        for n in range((len(pal) - i) // 2, minimo - 1, -1):
            if claves[i : i + n] == claves[i + n : i + 2 * n]:
                del pal[i + n : i + 2 * n]
                del claves[i + n : i + 2 * n]
                break
        else:
            i += 1
    # Sin los reintentos de Whisper (ver `stt_whisper.cpp`), un bucle vuelve a decir el principio de
    # la frase de hace poco y se corta donde se acaba (a media frase): una tanda de 5 palabras o más
    # (4 si va tras un punto) que repite la que empieza hasta 16 palabras antes, sin solaparse, se
    # quita. Nadie dicta lo mismo, tan seguido y con las mismas palabras.
    i = 0
    while i < len(pal):
        for j in range(i + 4, min(i + 17, len(pal))):
            m = 0
            while j + m < len(pal) and m < j - i and claves[i + m] == claves[j + m]:
                m += 1
            # Tras un punto, el bucle suele volver a empezar la frase de antes: bastan 4 palabras.
            nuevo_frase = str(pal[j - 1]["texto"]).rstrip().endswith((".", "!", "?"))
            if m >= (4 if nuevo_frase else 5):
                del pal[j : j + m]
                del claves[j : j + m]
                break
        else:
            i += 1
    return pal


_DEFECTO: Any = object()  # «sin pedirlo»: manda `BANDEJA_OIDO_OCIOSO_S`, y si no, siempre cargado


class _Proceso:
    """Un servidor de la GPU en un proceso aparte, que habla por tuberías: lo arranca al hacer
    falta, no se queda colgado si falla y, según `ocioso_s`, o se queda siempre cargado (`None`, lo
    normal: un vigilante lo levanta si muere) o se suelta tras ese rato sin uso."""

    nombre = "oído"
    modelo = ""

    def __init__(
        self,
        comando: list[str],
        *,
        entorno: dict[str, str] | None = None,
        ocioso_s: float | None = _DEFECTO,
        arranque_s: float = ARRANQUE_S,
        respuesta_s: float = RESPUESTA_S,
        reintento_s: float = REINTENTO_S,
    ) -> None:
        self.comando = comando
        self.entorno = entorno or {}
        self.ocioso_s: float | None = (
            ocioso_por_defecto("BANDEJA_OIDO_OCIOSO_S") if ocioso_s is _DEFECTO else ocioso_s
        )
        self.arranque_s = arranque_s
        self.respuesta_s = respuesta_s
        self.reintento_s = reintento_s
        self._p: subprocess.Popen[bytes] | None = None
        self._candado = threading.Lock()  # un proceso, una petición a la vez
        self._ultimo = 0.0
        self._fallo = -1e9  # cuándo no arrancó por última vez
        self._reloj: threading.Timer | None = None
        self._vigilante: threading.Thread | None = None
        self._firma_arranque: tuple[int, ...] = ()
        self._parar = threading.Event()  # `soltar` lo activa: el vigilante se acaba

    def _linea(self, plazo_s: float, sospecha_s: float = 0.0) -> dict[str, Any]:
        """Una línea de la respuesta. Con `sospecha_s`, si pasado ese tiempo no ha llegado nada, se
        avisa a `voz_gpu` (¿la GPU la tiene otro?) y se sigue esperando lo que quede."""
        p = self._p
        assert p is not None and p.stdout is not None
        if 0 < sospecha_s < plazo_s:
            listo, _, _ = select.select([p.stdout], [], [], sospecha_s)
            if not listo:
                voz_gpu.CESION.sospecha(self._pids())
                plazo_s -= sospecha_s
        listo, _, _ = select.select([p.stdout], [], [], plazo_s)
        if not listo:
            raise TimeoutError(i18n.t("el oído no contesta"))
        linea = p.stdout.readline()
        if not linea:
            raise RuntimeError(i18n.t("el oído se cerró"))
        out: dict[str, Any] = json.loads(linea)
        return out

    def _matar(self) -> None:
        p, self._p = self._p, None
        if p is not None and p.poll() is None:
            p.kill()
        if p is not None:
            with contextlib.suppress(subprocess.TimeoutExpired):  # un kill no se queda colgado
                p.wait(timeout=5)
            for f in (p.stdin, p.stdout):
                if f is not None:
                    with contextlib.suppress(OSError):
                        f.close()

    def _arrancar(self) -> None:
        """Con el candado cogido."""
        if self._p is not None and self._p.poll() is None:
            return
        self._matar()
        t = time.monotonic()
        if t - self._fallo < self.reintento_s:
            # Un oído que no arranca (driver roto…) no frena cada pasada 2-90 s: Whisper hasta
            # que pase el plazo.
            raise RuntimeError(
                i18n.t("el oído de la GPU no arrancó hace poco: se espera para reintentar")
            )
        env = {**os.environ, **self.entorno}
        try:
            self._p = subprocess.Popen(
                self.comando,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            hola = self._linea(self.arranque_s)
        except (OSError, TimeoutError, RuntimeError, ValueError) as exc:
            self._matar()
            self._fallo = time.monotonic()
            raise RuntimeError(i18n.t("no arranca el oído de la GPU: {0}").format(exc)) from exc
        if not hola.get("listo"):
            self._matar()
            self._fallo = time.monotonic()
            raise RuntimeError(
                i18n.t("no arranca el oído de la GPU: {0}").format(hola.get("error", hola))
            )
        self._firma_arranque = self._firma()
        log.info(i18n.t("Oído %s cargado en %.1f s"), self.modelo, time.monotonic() - t)

    def _usado(self) -> None:
        self._ultimo = time.monotonic()
        if self._reloj is not None:
            self._reloj.cancel()
        if self.ocioso_s is None:  # siempre encendido: no hay cuenta atrás
            self._vigilar()
            return
        self._reloj = threading.Timer(self.ocioso_s, self._soltar_si_ocioso)
        self._reloj.daemon = True
        self._reloj.start()

    def _soltar_si_ocioso(self) -> None:
        with self._candado:
            if (
                self.ocioso_s is not None
                and self._p is not None
                and time.monotonic() - self._ultimo >= self.ocioso_s
            ):
                self._matar()
                log.info(i18n.t("Oído %s soltado por inactividad"), self.modelo)

    def _firma(self) -> tuple[int, ...]:
        """Fecha del binario y del modelo: si cambia (se reinstaló el oído), hay que relanzarlo."""
        out: list[int] = []
        for ruta in self.comando[:2]:
            with contextlib.suppress(OSError):
                out.append(os.stat(ruta).st_mtime_ns)
        return tuple(out)

    def _vigilar(self) -> None:
        """Con el candado cogido: arranca, si no lo hay, el vigilante del proceso."""
        if self._vigilante is not None and self._vigilante.is_alive() and not self._parar.is_set():
            return
        self._parar = threading.Event()  # uno por vigilante: `soltar` y `preparar` no se pisan
        self._vigilante = threading.Thread(
            target=self._vigilia, args=(self._parar,), daemon=True, name="oido-vigilante"
        )
        self._vigilante.start()

    def _vigilia(self, parar: threading.Event) -> None:
        """Siempre encendido: si el proceso muere en reposo, lo levanta sin esperar a la próxima
        pasada, y si se reinstala el oído (binario o modelo nuevos) lo relanza para que lo recoja.
        Si no arranca, espera cada vez más entre intentos y avisa una sola vez."""
        espera: float = VIGILAR_S
        fallos = 0
        while not parar.wait(espera):
            if self.ocioso_s is not None:
                return
            with self._candado:
                if parar.is_set():
                    return
                viva = self._p is not None and self._p.poll() is None
                if viva and self._firma() == self._firma_arranque:
                    espera = VIGILAR_S
                    continue
                if viva:
                    log.info(i18n.t("Oído %s reinstalado: se relanza"), self.modelo)
                    self._matar()
                    self._fallo = -1e9
                try:
                    self._arrancar()
                except RuntimeError as exc:
                    fallos += 1
                    if fallos == 1:
                        log.warning(
                            i18n.t("el vigilante no levanta el oído %s: %s"), self.modelo, exc
                        )
                    espera = min(max(espera * 2, self.reintento_s), VIGILAR_MAX_S)
                else:
                    fallos, espera = 0, VIGILAR_S

    def soltar(self) -> None:
        self._parar.set()
        with self._candado:
            if self._reloj is not None:
                self._reloj.cancel()
            self._matar()

    def _pids(self) -> set[int]:
        return {self._p.pid} if self._p is not None else set()

    def preparar(self) -> None:
        with self._candado:
            self._arrancar()
            self._usado()
            voz_gpu.CESION.al_preparar(self._pids())  # La GPU, ocupada, se cede ya

    def _pedir(self, cabecera: str, pcm: Any) -> dict[str, Any]:
        """Una petición: `cabecera` y el PCM (float32 de 16 kHz); la respuesta, sin comprobar."""
        datos = pcm.astype("<f4").tobytes()
        with self._candado:
            self._arrancar()
            p = self._p
            assert p is not None and p.stdin is not None
            t_pedido = time.monotonic()
            try:
                p.stdin.write(cabecera.encode() + datos)
                p.stdin.flush()
                r = self._linea(self.respuesta_s, voz_gpu.SOSPECHA_S)
            except (OSError, TimeoutError, RuntimeError, ValueError) as exc:
                self._matar()  # el siguiente intento arranca otro
                raise RuntimeError(i18n.t("falló el oído de la GPU: {0}").format(exc)) from exc
            self._usado()
        ms = (time.monotonic() - t_pedido) * 1000
        if ms >= voz_gpu.LENTA_MS:  # La línea que dice quién frenó la pasada
            with contextlib.suppress(Exception):  # el log nunca rompe una pasada
                log.warning(voz_gpu.diagnostico(self.modelo, ms))
        if "error" in r:
            raise RuntimeError(i18n.t("falló el oído de la GPU: {0}").format(r["error"]))
        return r


class _OidoGPU(_Proceso):
    """Lo común de los oídos de la GPU: el contrato del texto en vivo (`parcial`) con sus defensas.
    Cada uno pone `_oir_idioma`."""

    en_vivo = True
    # `Transcriptor.preparar` no carga large-v3 por delante: solo se carga si hace falta (final).
    oido_gpu = True
    # Si cubre el catalán: `Transcriptor.parcial` manda `ca` a large-v3 en el procesador si no.
    cubre_catalan = False
    _segundos = 0.0  # lo que duraba el audio de la pasada anterior

    def _nuevo_dictado(self) -> None:
        """Un dictado nuevo (el audio vuelve a empezar): lo que el oído recordaba del anterior."""

    def _oir_idioma(
        self, pcm: Any, idioma: str | None, final: bool = False
    ) -> tuple[list[dict[str, Any]], str | None, bool, dict[str, Any]]:
        """Las palabras `{ini, fin, texto}` (s del trozo) de un PCM de 16 kHz, el idioma de la
        respuesta, si es firme (la web lo da por fijado) y datos extra de la respuesta."""
        raise NotImplementedError

    # --- lo que pide la web -----------------------------------------------------------------

    @staticmethod
    def _limpiar(
        palabras: list[dict[str, Any]], silencios: list[dict[str, float]], desde: float
    ) -> list[dict[str, Any]]:
        """Las defensas contra lo que un modelo se inventa en el silencio y en el ruido."""
        largas = [s for s in silencios if s["fin"] - s["ini"] >= PAUSA_LARGA_S]
        out = []
        for w in palabras:
            ini, fin = desde + float(w["ini"]), desde + float(w["fin"])
            medio = (ini + fin) / 2
            if any(s["ini"] <= medio <= s["fin"] for s in largas):
                continue
            out.append(
                {"ini": round(ini, 2), "fin": round(fin, 2), "texto": str(w["texto"]).strip()}
            )
        texto = " ".join(str(w["texto"]) for w in out)
        crudo = texto.encode()
        if len(crudo) > 40 and len(crudo) / max(1, len(zlib.compress(crudo))) > COMPRESION_MAX:
            return []  # un bucle («no tinc gaire… no tinc gaire…»), no una frase
        if FANTASMAS.search(texto) and len(out) <= 12:
            return []
        return out

    @staticmethod
    def _tramos(
        silencios: list[dict[str, float]], desde: float, dur: float
    ) -> list[tuple[float, float]]:
        """Casi siempre, el trozo entero. Tras un corte de red llegan minutos de golpe: se oyen
        todos, por partes; la web da por oído todo lo que cubre la respuesta."""
        if dur <= SEGUNDOS_MAX:
            return [(0.0, dur)]
        huecos = [{"ini": s["ini"] - desde, "fin": s["fin"] - desde} for s in silencios]
        return cortes(huecos, dur)

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        """Igual que `Transcriptor.parcial`: palabras, segmentos y pausas del audio desde `desde`
        (s), con los tiempos en segundos del audio entero."""
        t_ini = time.monotonic()
        voz_gpu.CESION.renovar()  # Sigue el dictado: lo congelado, congelado
        pcm = decodificar(audio)
        t_dec = time.monotonic()
        segundos = len(pcm) / MUESTREO
        if segundos < self._segundos - 0.5:  # el audio vuelve a empezar: otro dictado
            self._nuevo_dictado()
        self._segundos = segundos
        desde = min(max(0.0, desde), segundos)
        trozo = pcm[int(desde * MUESTREO) :]
        dur = len(trozo) / MUESTREO
        palabras: list[dict[str, Any]] = []
        silencios: list[dict[str, float]] = []
        idioma_oido, firme = idioma, True
        extra: dict[str, Any] = {}
        t_vad = t_oido = t_dec
        if dur >= SEGUNDOS_MIN:
            silencios = pausas(trozo, desde)
            t_vad = t_oido = time.monotonic()
            todo_silencio = (
                len(silencios) == 1
                and silencios[0]["ini"] <= desde + 0.01
                and silencios[0]["fin"] >= desde + dur - 0.01
            )
            if not todo_silencio:  # sin voz, el oído ni se llama: no puede inventar nada
                for a, b in self._tramos(silencios, desde, dur):
                    oidas, i, firme, extra = self._oir_idioma(
                        trozo[int(a * MUESTREO) : int(b * MUESTREO)], idioma_oido, final
                    )
                    idioma_oido = i or idioma_oido
                    # Por partes: minutos de texto normal se comprimen como un bucle.
                    palabras += self._limpiar(oidas, silencios, desde + a)
                t_oido = time.monotonic()
        segmentos: list[dict[str, Any]] = []
        actual: list[dict[str, Any]] = []
        for w in palabras:
            actual.append(w)
            if w["texto"].endswith((".", "!", "?")):
                segmentos.append({"fin": w["fin"], "texto": " ".join(x["texto"] for x in actual)})
                actual = []
        if actual:
            segmentos.append(
                {"fin": actual[-1]["fin"], "texto": " ".join(x["texto"] for x in actual)}
            )
        if firme and extra.get("probs") and palabras:
            # Detección con poca voz: puede bailar entre es y ca; no se da por fijada.
            firme = palabras[-1]["fin"] - palabras[0]["ini"] >= DETECCION_VOZ_S
        if final:
            voz_gpu.CESION.terminar_pronto()  # el dictado acabó: la GPU vuelve a quien la tenía
        return {
            "segmentos": segmentos,
            "palabras": palabras,
            "pausas": silencios,
            "idioma": (idioma_oido if idioma_oido in IDIOMAS else preferido())
            if palabras
            else None,
            # Con la web ya sabiendo el idioma (o con un oído que no lo detecta) no hay
            # que esperar 8 s para fijarlo: se fija con la primera respuesta.
            "idioma_fijo": bool(firme),
            "segundos": round(segundos, 2),
            "modelo": self.modelo,
            # En qué se va la pasada (ms): decodificar lo grabado, VAD del trozo y oído.
            "ventana": round(dur, 2),
            "tiempos": {
                "decodificar": round((t_dec - t_ini) * 1000),
                "vad": round((t_vad - t_dec) * 1000),
                "oido": round((t_oido - t_vad) * 1000),
            },
        }

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        r = self.parcial(audio, desde, None, True)
        return {
            "texto": " ".join(w["texto"] for w in r["palabras"]),
            "idioma": r["idioma"],
            "segundos": r["segundos"],
            "modelo": self.modelo,
        }


class OidoParakeet(_OidoGPU):
    """Mismo contrato que `voz.Transcriptor` para el texto en vivo (`parcial`), con Parakeet."""

    modelo = MODELO

    def _oir(self, pcm: Any) -> list[dict[str, Any]]:
        """Las palabras `{ini, fin, texto}` (s del trozo) de un PCM de 16 kHz."""
        r = self._pedir(f"{len(pcm)}\n", pcm)
        return [w for w in r.get("palabras", []) if str(w.get("texto", "")).strip()]

    def _oir_idioma(
        self, pcm: Any, idioma: str | None, final: bool = False
    ) -> tuple[list[dict[str, Any]], str | None, bool, dict[str, Any]]:
        # Parakeet v3 elige el idioma solo y no lo dice: es o en, lo que pida la web.
        return self._oir(pcm), idioma, True, {}


class OidoWhisper(_OidoGPU):
    """Whisper large-v3-turbo en la GPU: el oído del catalán, y del idioma detectado."""

    modelo = MODELO_WHISPER
    cubre_catalan = True

    def __init__(self, *args: Any, **kw: Any) -> None:
        super().__init__(*args, **kw)
        self._detectado: tuple[Any, float] | None = None  # idioma seguro de la pasada anterior

    def _nuevo_dictado(self) -> None:
        self._detectado = None

    def _oir_idioma(
        self, pcm: Any, idioma: str | None, final: bool = False
    ) -> tuple[list[dict[str, Any]], str | None, bool, dict[str, Any]]:
        pedido = idioma if idioma in IDIOMAS else "auto"
        # Las pasadas en vivo van sin reintentos (un reintento cuesta 1,5 s y la siguiente pasada,
        # 0,3 s después, ya corrige); la final, que es la que se queda, con ellos (el «+»).
        r = self._pedir(f"{len(pcm)} {pedido}{'+' if final else ''}\n", pcm)
        if r.get("bucle") and not final:
            for recorte in BUCLE_RECORTES_S:
                corto = pcm[: len(pcm) - int(recorte * MUESTREO)]
                if len(corto) / MUESTREO < SEGUNDOS_MIN:
                    break
                r = self._pedir(f"{len(corto)} {pedido}\n", corto)
                if not r.get("bucle"):
                    break
        palabras = sin_repeticion(
            [w for w in r.get("palabras", []) if str(w.get("texto", "")).strip()]
        )
        probs = r.get("probs")
        if pedido != "auto" or not isinstance(probs, dict):
            return palabras, pedido if pedido != "auto" else None, True, {}
        mejor = r.get("idioma")
        propio = preferido()
        if mejor != propio and float(probs.get(mejor, 0.0)) < DETECCION_CONFIANZA:
            mejor = propio  # sin seguridad de que sea otro, es el idioma de la app
        if mejor == propio:
            # Una sola pasada basta (la web esperaba a ver «es» dos veces o 8 s de audio).
            es_firme = float(probs.get(propio, 0.0)) >= DETECCION_CONFIANZA_ES
            self._detectado = None
            return palabras, propio, es_firme, {"probs": probs}
        seguro = float(probs.get(mejor, 0.0)) >= DETECCION_CONFIANZA
        ahora = time.monotonic()
        previo, self._detectado = self._detectado, ((mejor, ahora) if seguro else None)
        firme = bool(
            seguro and previo and previo[0] == mejor and ahora - previo[1] <= DETECCION_REPETIDA_S
        )
        return palabras, mejor if mejor in IDIOMAS else None, firme, {"probs": probs}


class OidoDoble:
    """Un oído por idioma: reparte el texto en vivo entre Parakeet (es, en) y Whisper
    en la GPU (ca, y la detección del idioma al empezar un dictado)."""

    en_vivo = True
    oido_gpu = True
    cubre_catalan = True

    def __init__(self, parakeet: OidoParakeet, whisper: OidoWhisper) -> None:
        self.parakeet = parakeet
        self.whisper = whisper
        self.modelo = f"{parakeet.modelo} + {whisper.modelo}"

    def preparar(self) -> None:
        """Arranca los dos a la vez (~2 s cada uno); solo falla si no arranca ninguno."""
        errores: list[Exception] = []

        def uno(oido: _OidoGPU) -> None:
            try:
                oido.preparar()
            except RuntimeError as exc:
                errores.append(exc)

        hilo = threading.Thread(target=uno, args=(self.whisper,), daemon=True)
        hilo.start()
        uno(self.parakeet)
        hilo.join()
        if len(errores) == 2:
            raise errores[0]

    def soltar(self) -> None:
        self.parakeet.soltar()
        self.whisper.soltar()

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        if idioma == "ca":
            return self.whisper.parcial(audio, desde, idioma, final)
        if idioma in IDIOMAS:  # es, en: Parakeet; si falla, Whisper del propio GPU antes que CPU
            try:
                return self.parakeet.parcial(audio, desde, idioma, final)
            except RuntimeError as exc:
                log.warning(i18n.t("Parakeet falla (%s): este pase va por Whisper en la GPU"), exc)
                return self.whisper.parcial(audio, desde, idioma, final)
        # Sin idioma (el principio del dictado): Whisper lo detecta entre es, ca y en.
        try:
            return self.whisper.parcial(audio, desde, None, final)
        except RuntimeError as exc:
            log.warning(i18n.t("Whisper en la GPU falla (%s): este pase va por Parakeet"), exc)
            return self.parakeet.parcial(audio, desde, None, final)

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        r = self.parcial(audio, desde, None, True)
        return {
            "texto": " ".join(w["texto"] for w in r["palabras"]),
            "idioma": r["idioma"],
            "segundos": r["segundos"],
            "modelo": self.modelo,
        }
