"""Dictado por voz de la bandeja: Whisper en el equipo del usuario; el audio no sale.

Modelo por defecto: `large-v3` general (el Whisper más grande). El `large-v3` afinado en catalán
del BSC, si se tiene instalado, catalaniza el español («Però eren un sistema antiguo i creo…»):
no sirve para dictar en los dos idiomas. Se cambia con `BANDEJA_WHISPER_MODELO`.

Corre en CPU salvo con GPU NVIDIA (`equipo.recomendar`; ctranslate2 no usa la GPU AMD): 20 s de
voz tardan ~5 s. El modelo se carga al empezar a grabar (`preparar`) y se suelta tras `OCIOSO_S`
sin uso, porque ocupa ~2 GB de una memoria que comparte con la GPU.

Transcripción en vivo: mientras el usuario habla, la web manda lo grabado y
large-v3 (el mismo modelo, con las mismas opciones que el texto final) devuelve el texto desde
`desde` (lo que la web aún no ha fijado). Cada pasada tarda ~1,6-3 s en CPU, sea la ventana corta o
de 20 s (el codificador siempre procesa 30 s): como el usuario hace pausas, el texto se pone al día
en ellas. `small` iba a 0,65 s, pero escribía otra cosa que el final y al parar había que esperar la
pasada buena. Ahora el texto en vivo es el final: al parar solo se transcribe el trozo que faltaba,
y si era silencio el VAD lo descarta en ~0,03 s. Sin pista del texto anterior (`initial_prompt`):
con trozos cortos, Whisper la copiaba («he programat molt i he programat molt…») en vez de oír. Nada
de la Web Speech API del navegador: mandaría el audio a Apple o a Google.

Pasada final (`voz_final.py`), pensada para el catalán: el oído de la GPU lo cubre con Whisper
turbo (0,6-1,0 s de retraso) pero se equivoca más que large-v3 (WER 8-10 % frente a 3,4 %).
Mientras se habla, large-v3 en el procesador transcribe en segundo plano los trozos
cerrados por una pausa y, al parar, la web pide el texto de todo el dictado, que sustituye al que
se vio en vivo. El texto en vivo no cambia ni espera a esta pasada. Solo para los idiomas de
`refinar_idiomas`: apagada de serie (la espera medida tras parar, p90 4,5-5,7 s en calma y mucho más
con el equipo cargado, no cumple los 4 s fijados como objetivo). Se enciende para todos los idiomas
con «Repasar al parar» (Ajustes → Voz) o, por entorno, con `BANDEJA_VOZ_REFINAR=es,ca`. En español
baja las palabras mal de 4,4 % a 2,5 % (voz humana de FLEURS); el mismo oído de la GPU repasando el
audio entero no mejora nada. Repasa siempre con large-v3, sea cual sea el Whisper elegido o
recomendado (sin NVIDIA sale `small`, que puede cambiar el texto del oído por otro peor); si no
es el mismo, se carga aparte (la primera vez se baja) y solo con el repaso encendido.

Con Parakeet Ultra (`voz_parakeet.py`, en el procesador y sin GPU) nada de lo anterior se usa para
dictar: da el texto en vivo y el final, en español e inglés. No entiende el catalán. Whisper queda
para las reuniones (`segmentos`) y para los equipos sin Ultra.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from bandeja import i18n, voz_vocabulario
from bandeja.voz_final import MINIMO_S, PasadaFinal

if TYPE_CHECKING:
    from bandeja.voz_parakeet import OidoLigero

log = logging.getLogger("bandeja.voz")

MODELO_POR_DEFECTO = "large-v3"
IDIOMAS = ("es", "ca", "en")  # se dicta en estos: la detección no se va a otro parecido
# El idioma predeterminado que se elige en Ajustes → Voz (`config/voz`, clave `idioma`): «auto» es
# detectarlo en cada dictado; con uno fijado, ni el vivo ni la pasada final detectan.
IDIOMA_AUTO = "auto"
SESGO_ES = 3.0  # el español gana si su probabilidad por 3 alcanza a la del catalán o inglés
OCIOSO_S = 15 * 60  # tras esto sin uso se soltaría el modelo, si se pide soltarlo
SIEMPRE = ("", "nunca", "never", "off", "no", "none")


def preferido() -> str:
    """El idioma que gana cuando la detección duda: el de la app."""
    return "en" if i18n.idioma() == "en" else "es"


def ocioso_por_defecto(variable: str = "BANDEJA_VOZ_OCIOSO_S") -> float | None:
    """Cuánto sin uso antes de soltar un modelo de voz; `None` = nunca, siempre en memoria.

    Por defecto nunca (el modelo pesa 1-2 GB y se da por hecho que caben): la
    llamada y el dictado no esperan a cargarlo. `BANDEJA_VOZ_OCIOSO_S=900` (segundos) vuelve a
    soltarlo tras ese rato sin uso, p. ej. en un equipo justo de memoria."""
    crudo = os.environ.get(variable)
    if crudo is None:
        crudo = os.environ.get("BANDEJA_VOZ_OCIOSO_S", "")
    crudo = crudo.strip().lower()
    if crudo in SIEMPRE:
        return None
    try:
        segundos = float(crudo)
    except ValueError:
        return None
    return segundos if segundos > 0 else None


def refinar_idiomas() -> tuple[str, ...]:
    """Idiomas con pasada final de large-v3 al parar. Apagada de serie: la espera tras
    parar medida (p90 4,5-5,7 s en calma, más con el PC cargado) no cumple los 4 s que se pedían.
    `BANDEJA_VOZ_REFINAR` es una lista separada por comas (`ca`) que la enciende para esos idiomas;
    `off` o vacío, apagada. Solo tiene efecto con un oído de la GPU que cubra el catalán."""
    crudo = os.environ.get("BANDEJA_VOZ_REFINAR", "").strip().lower()
    if crudo in SIEMPRE or crudo == "0":
        return ()
    return tuple(i for i in (x.strip() for x in crudo.split(",")) if i in IDIOMAS)


MUESTREO = 16_000
# Parakeet Ultra va sobrado de tiempo: con trozos de más contexto se equivoca menos (en frases con
# nombres técnicos, 5,9 % de palabras mal con 12 s y 8,3 % con 6 s).
LIGERO_MINIMO_S = 12.0
DETECTAR_S = 20  # con este principio basta para saber en qué idioma va un audio entero
FFMPEG_TIMEOUT_S = 60
# Un dictado no se corta por largo: la web para a la hora (`VOZ_MAX_S`), por si el micro se queda
# abierto, y esto es el tope del PC, algo por encima para no perder el final.
AUDIO_MAX_S = 3700
# Un trozo más largo gasta mucha memoria: se parte en una pausa.
TROZO_MAX_S = 25.0
PAUSA_MIN_MS = 250  # silencio más corto que esto no cuenta como pausa donde cortar
# Whisper se inventa frases en el silencio («Gràcies.», «Fins demà!») y las marca así.
SIN_VOZ_MAX = 0.9
# Por encima, el texto es un bucle («no tinc gaire… no tinc gaire…»): el umbral de Whisper.
COMPRESION_MAX = 2.4
# Frases que Whisper repite de sus datos de entrenamiento (vídeos) cuando solo hay ruido.
FANTASMAS = re.compile(
    r"suscr[ií]be|bot[oó]n de seguimiento|gracias por ver|subt[ií]tulos|amara\.org|"
    r"thanks for watching|subscribe",
    re.IGNORECASE,
)
# Solo lo que graba un navegador: sin listas HLS ni concat, que harían a ffmpeg leer otros ficheros.
FORMATOS = "matroska,webm,mov,mp4,m4a,ogg,wav"


# La web sube cada segundo solo lo nuevo de la grabación (un dictado de 4 min son ~1 MB: subirlo
# entero cada vez gastaría ~100 MB de datos del móvil). El PC junta los trozos aquí.
GRABACIONES_MAX = 4
GRABACION_OCIOSA_S = 120
GRABACION_MAX_BYTES = 80 * 1024 * 1024
ID_GRABACION = re.compile(r"[A-Za-z0-9-]{8,64}")


class FueraDeOrden(Exception):
    """Falta un trozo (o la grabación caducó): la web deja de pedir parciales."""


@dataclass
class _Grabacion:
    partes: int = 0
    audio: bytearray = field(default_factory=bytearray)
    uso: float = 0.0
    ini: int = 0  # dónde empieza la última parte dentro del audio
    cerrada: bool = False  # ya llegó la parte final: solo se admite reenviarla


class Grabaciones:
    def __init__(
        self,
        *,
        maximo: int = GRABACIONES_MAX,
        ociosa_s: float = GRABACION_OCIOSA_S,
        tope_bytes: int = GRABACION_MAX_BYTES,
    ) -> None:
        self.maximo = maximo
        self.ociosa_s = ociosa_s
        self.tope_bytes = tope_bytes
        self._g: dict[str, _Grabacion] = {}
        self._candado = threading.Lock()

    def anadir(
        self, id: str, parte: int, datos: bytes, *, final: bool = False, ahora: float | None = None
    ) -> bytes:
        """Añade la parte `parte` (0 = empieza) y devuelve la grabación entera hasta ahora.

        Reenviar la última parte ya recibida (también la final) es idempotente: la web la reenvía
        cuando se le perdió la respuesta (el PC se reiniciaba, un corte de Internet) y, entre un
        intento y otro, la parte ha crecido con los trozos nuevos. La reenviada sustituye a la
        anterior en vez de añadirse (si se añadiera, el audio saldría duplicado y la transcripción,
        repetida). Tras la final no se admite ninguna parte nueva."""
        ahora = time.monotonic() if ahora is None else ahora
        with self._candado:
            for k in [k for k, g in self._g.items() if ahora - g.uso > self.ociosa_s]:
                del self._g[k]
            if parte == 0:
                self._g.pop(id, None)
                while len(self._g) >= self.maximo:
                    del self._g[min(self._g, key=lambda k: self._g[k].uso)]
                self._g[id] = _Grabacion(uso=ahora)
            g = self._g.get(id)
            if g is None:
                raise FueraDeOrden(id)
            if parte == g.partes - 1 and parte > 0:  # reenvío de la última parte
                del g.audio[g.ini :]
                g.partes -= 1
            elif g.partes != parte or g.cerrada:
                raise FueraDeOrden(id)
            ini = len(g.audio)
            if ini + len(datos) > self.tope_bytes:
                del self._g[id]
                raise ValueError(i18n.t("la grabación es demasiado larga"))
            g.audio += datos
            g.partes, g.ini, g.uso, g.cerrada = g.partes + 1, ini, ahora, final
            return bytes(g.audio)

    def soltar(self, id: str) -> None:
        with self._candado:
            self._g.pop(id, None)


class TranscriptorLike(Protocol):
    en_vivo: bool

    def preparar(self) -> None: ...
    def soltar(self) -> None: ...
    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]: ...
    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]: ...


def pausas(pcm: Any, desde: float) -> list[dict[str, float]]:
    """Silencios del trozo según el VAD de Silero (el que ya usa Whisper), en segundos del audio
    entero, incluido el del final si lo hay. La web solo corta el audio dentro de uno: si una
    pasada empieza a media palabra, Whisper se inventa o repite palabras («Gràcies.»)."""
    from faster_whisper.vad import (  # type: ignore[import-untyped]
        VadOptions,
        get_speech_timestamps,
    )

    voz = get_speech_timestamps(
        pcm, VadOptions(min_silence_duration_ms=PAUSA_MIN_MS, speech_pad_ms=100)
    )
    fin = len(pcm) / MUESTREO
    huecos, previo = [], 0.0
    for v in voz:
        if v["start"] / MUESTREO - previo >= PAUSA_MIN_MS / 1000:
            huecos.append((previo, v["start"] / MUESTREO))
        previo = v["end"] / MUESTREO
    if not voz:
        huecos = [(0.0, fin)]
    elif fin - previo >= PAUSA_MIN_MS / 1000:
        huecos.append((previo, fin))
    return [{"ini": round(desde + a, 2), "fin": round(desde + b, 2)} for a, b in huecos]


def cortes(
    huecos: list[dict[str, float]], fin: float, maximo: float = TROZO_MAX_S
) -> list[tuple[float, float]]:
    """Los trozos `[a, b)` de como mucho `maximo` s que cubren `[0, fin)`, cortados en mitad de la
    última pausa que quepa; si en ese tramo no hay ninguna, justo en el máximo."""
    medios = [(h["ini"] + h["fin"]) / 2 for h in huecos]
    out: list[tuple[float, float]] = []
    a = 0.0
    while fin - a > maximo:
        caben = [m for m in medios if a + 1.0 < m <= a + maximo]
        b = max(caben) if caben else a + maximo
        out.append((a, b))
        a = b
    out.append((a, fin))
    return out


def _decodificar_av(audio: bytes) -> Any | None:
    """El mismo PCM que `decodificar` con ffmpeg, pero en este proceso (PyAV, que trae
    faster-whisper) y sin crear un proceso por pasada. Con el PC cargado, lanzar ffmpeg
    tardaba 0,1-0,4 s por pasada del texto en vivo (hasta 4 s con la carga a 100) y esa parte no
    crece con lo grabado: la decodificación sí, pero a ~1,7 ms por segundo de audio. `None` si no
    se puede (sin PyAV, formato raro, audio roto): quien llama sigue con ffmpeg, que es quien
    decide si el audio es ilegible. Mismos formatos permitidos que ffmpeg (`FORMATOS`: ninguna lista
    HLS puede abrir otros ficheros del PC) y mismo tope de duración."""
    if os.environ.get("BANDEJA_DECODIFICADOR", "av") != "av":
        return None
    try:
        import io

        import av
        import numpy as np

        trozos: list[Any] = []
        muestras = 0
        with av.open(
            io.BytesIO(audio), mode="r", options={"format_whitelist": FORMATOS}
        ) as contenedor:
            if not contenedor.streams.audio:
                return None
            remuestreo = av.AudioResampler(format="s16", layout="mono", rate=MUESTREO)
            try:
                for trama in contenedor.decode(audio=0):
                    for r in remuestreo.resample(trama):
                        trozos.append(r.to_ndarray().reshape(-1))
                        muestras += trozos[-1].size
                    if muestras >= AUDIO_MAX_S * MUESTREO:
                        break
                else:
                    for r in remuestreo.resample(None):
                        trozos.append(r.to_ndarray().reshape(-1))
            except av.error.FFmpegError:
                if not trozos:  # un último trozo cortado a medias no quita lo decodificado
                    return None
        if not trozos:
            return None
        pcm = np.concatenate(trozos)[: AUDIO_MAX_S * MUESTREO]
        return pcm.astype(np.float32) / 32768.0
    except Exception:
        return None


def decodificar(audio: Any) -> Any:
    """Cualquier formato del navegador (webm/opus, mp4/aac de Safari, ogg) a PCM mono de 16 kHz.
    Si ya es PCM (un array de numpy: la conexión continua manda PCM), lo devuelve tal cual.

    Con ffmpeg y no con PyAV: la versión de PyAV que instala faster-whisper ya no acepta sus
    argumentos, y ffmpeg lee todo lo que graba un móvil. Desde un fichero y no por tubería: el mp4
    lleva el índice al final y ffmpeg necesita saltar hasta él."""
    import numpy as np

    if isinstance(audio, np.ndarray):
        return audio
    pcm = _decodificar_av(audio)
    if pcm is not None:
        return pcm
    with tempfile.NamedTemporaryFile(prefix="bandeja-voz-") as f:
        f.write(audio)
        f.flush()
        try:
            r = subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-format_whitelist",
                    FORMATOS,
                    "-i",
                    f.name,
                    "-t",
                    str(AUDIO_MAX_S),
                    "-f",
                    "s16le",
                    "-ac",
                    "1",
                    "-ar",
                    str(MUESTREO),
                    "pipe:1",
                ],
                capture_output=True,
                timeout=FFMPEG_TIMEOUT_S,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(i18n.t("falta ffmpeg en el PC")) from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError(i18n.t("el audio tardó demasiado en leerse")) from exc
    if r.returncode != 0 or not r.stdout:
        raise ValueError(i18n.t("no se pudo leer el audio"))
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0


class Transcriptor:
    en_vivo = True

    def __init__(
        self,
        modelo: str | None = None,
        *,
        dispositivo: str = "cpu",
        compute_type: str = "int8",
        idiomas: tuple[str, ...] = IDIOMAS,
        ocioso_s: float | None = OCIOSO_S,
        hilos: int | None = None,
        vivo: TranscriptorLike | None = None,
        ligero: OidoLigero | None = None,
    ) -> None:
        self.modelo = modelo or os.environ.get("BANDEJA_WHISPER_MODELO") or MODELO_POR_DEFECTO
        self.ligero = ligero  # Parakeet Ultra en el procesador: con él, Whisper no dicta
        # El que hace los parciales; sin él, los hace este mismo modelo.
        self.vivo: TranscriptorLike | None = ligero if ligero is not None else vivo
        self.vocabulario: list[dict[str, Any]] = []  # el de quien dicta (`voz_vocabulario`)
        self.idioma: str | None = None  # el predeterminado de quien dicta; None = detectar
        self.repaso = False  # «Repasar al parar» (Ajustes → Voz): la pasada final en todo idioma
        self.dispositivo = dispositivo
        self.compute_type = compute_type
        self.idiomas = idiomas
        self.ocioso_s = ocioso_s
        self.hilos = hilos or max(4, (os.cpu_count() or 8) // 2)
        self._m: Any = None
        self._m_repaso: Any = None  # large-v3 para la pasada final, si `modelo` es otro
        self._candado = threading.Lock()  # una carga y una transcripción a la vez
        self._ultimo = 0.0
        self._reloj: threading.Timer | None = None
        # Pasada final del catalán (large-v3 en el procesador, por trozos)
        self.final = PasadaFinal(
            self._texto_final,
            lambda: self.refina,
            decodificar,
            minimo_de=lambda i: LIGERO_MINIMO_S if self.ligero is not None else MINIMO_S,
        )

    def _cargar(self) -> Any:
        if self._m is None:
            self._m = self._crear(self.modelo)
        return self._m

    def _cargar_repaso(self) -> Any:
        """El modelo de la pasada final: siempre large-v3."""
        if self.modelo == MODELO_POR_DEFECTO:
            return self._cargar()
        if self._m_repaso is None:
            self._m_repaso = self._crear(MODELO_POR_DEFECTO)
        return self._m_repaso

    def _crear(self, modelo: str) -> Any:
        t = time.monotonic()
        opciones: dict[str, Any] = {
            "device": self.dispositivo,
            "compute_type": self.compute_type,
            "cpu_threads": self.hilos,
        }
        try:
            m = self._abrir(modelo, opciones)
        except Exception:
            if self.dispositivo == "cpu":
                raise
            # CUDA que no carga (faltan cuBLAS/cuDNN, poca memoria…): al procesador.
            log.warning(i18n.t("Whisper no carga en %s: se usa el procesador"), self.dispositivo)
            self.dispositivo, self.compute_type = "cpu", "int8"
            opciones.update(device="cpu", compute_type="int8")
            m = self._abrir(modelo, opciones)
        log.info(i18n.t("Whisper %s cargado en %.1f s"), modelo, time.monotonic() - t)
        return m

    def _abrir(self, modelo: str, opciones: dict[str, Any]) -> Any:
        from faster_whisper import WhisperModel  # type: ignore[import-untyped]

        try:  # del disco, sin preguntar a Hugging Face; si no está, se descarga una vez
            return WhisperModel(modelo, local_files_only=True, **opciones)
        except Exception:
            return WhisperModel(modelo, **opciones)

    def poner_vocabulario(
        self,
        propios: list[dict[str, Any]],
        nombres: tuple[str, ...] = (),
        conversacion: tuple[str, ...] = (),
    ) -> None:
        """Lo apuntado por el usuario, los nombres de sus proyectos y los de la conversación en la
        que dicta."""
        self.vocabulario = propios
        if self.ligero is not None:
            self.ligero.poner_vocabulario(
                voz_vocabulario.para_modelo(propios, nombres, conversacion)
            )

    @property
    def cada_s(self) -> float:
        """Lo mínimo entre pasadas del texto en vivo."""
        return float(getattr(self.vivo, "cada_s", 0.0))

    def soltar(self) -> None:
        """Suelta el modelo ya (al cambiar de proveedor)."""
        with self._candado:
            if self._reloj is not None:
                self._reloj.cancel()
            self._m = self._m_repaso = None
        if self.vivo is not None:
            self.vivo.soltar()

    def _usado(self) -> None:
        """Reinicia la cuenta atrás para soltar el modelo (con el candado cogido)."""
        self._ultimo = time.monotonic()
        if self._reloj is not None:
            self._reloj.cancel()
        if self.ocioso_s is None:  # siempre encendido: no hay cuenta atrás
            return
        self._reloj = threading.Timer(self.ocioso_s, self._soltar_si_ocioso)
        self._reloj.daemon = True
        self._reloj.start()

    def _soltar_si_ocioso(self) -> None:
        with self._candado:
            if (
                self.ocioso_s is not None
                and (self._m is not None or self._m_repaso is not None)
                and time.monotonic() - self._ultimo >= self.ocioso_s
            ):
                self._m = self._m_repaso = None
                log.info(i18n.t("Whisper soltado por inactividad"))

    def preparar(self) -> None:
        """Carga el modelo mientras el usuario habla: al parar, solo queda transcribir."""
        if self.ligero is not None:
            self.ligero.preparar()
            return
        if self.vivo is not None and getattr(self.vivo, "oido_gpu", False):
            # El texto en vivo lo da el oído de la GPU; Whisper (2 GB) solo se carga si
            # hace falta de verdad (transcribir lo que falte, o el respaldo si el oído falla).
            # Con pasada final hace falta siempre: se carga ya, mientras se habla, y no al
            # parar (cargarlo tarda más que toda la pasada). Después del oído: si large-v3
            # hay que bajarlo, el texto en vivo no espera.
            self.vivo.preparar()
            if self.refina:
                try:
                    with self._candado:
                        self._cargar_repaso()
                        self._usado()
                except Exception:
                    log.warning(i18n.t("pasada final: large-v3 no carga"), exc_info=True)
            return
        with self._candado:
            self._cargar()
            self._usado()
        if self.vivo is not None:
            self.vivo.preparar()

    @property
    def refina(self) -> tuple[str, ...]:
        """Idiomas en los que la web pide la pasada final al parar. Con Parakeet Ultra, los dos que
        entiende (tarda poco). Con large-v3, solo si se pide y el texto en vivo lo da el oído de la
        GPU; el catalán, además, solo si ese oído lo cubre: si no, en vivo ya es large-v3 en el
        procesador y no hay nada que afinar."""
        if self.ligero is not None:
            return ("es", "en") if self.ligero.listo() else ()
        if not getattr(self.vivo, "oido_gpu", False):
            return ()
        cubre = getattr(self.vivo, "cubre_catalan", False)
        pedidos = IDIOMAS if self.repaso else refinar_idiomas()
        return tuple(i for i in IDIOMAS if i in pedidos and (cubre or i != "ca"))

    @property
    def repasable(self) -> bool:
        """Si «Repasar al parar» (large-v3) puede cambiar algo aquí: el vivo va por el oído de la
        GPU. Parakeet Ultra ya repasa siempre."""
        return self.ligero is None and bool(getattr(self.vivo, "oido_gpu", False))

    def _texto_final(self, pcm: Any, idioma: str) -> str:
        """Un trozo de la pasada final, con el modelo que toque a su idioma."""
        if self.ligero is not None:
            t = time.monotonic()
            texto = self.ligero.texto(pcm, idioma)
            log.info(
                i18n.t("pasada final: %.1f s de audio en %.1f s (%s, %s)"),
                len(pcm) / MUESTREO,
                time.monotonic() - t,
                idioma,
                self.ligero.modelo,
            )
        else:
            texto = self._texto_cpu(pcm, idioma)
        return voz_vocabulario.corregir(texto, self.vocabulario)

    def _texto_cpu(self, pcm: Any, idioma: str) -> str:
        """Un trozo de la pasada final: large-v3 en el procesador, en el
        idioma ya fijado. Las opciones de la pasada final de `parcial` (beam 5, reintentos a más
        temperatura, VAD y filtro de alucinaciones: las de la mejor medida), pero con el texto de
        los segmentos tal cual lo escribe Whisper («l'oficina», no «l 'oficina»). Vacío = nada
        fiable."""
        with self._candado:
            m = self._cargar_repaso()
            t = time.monotonic()
            segs, _ = m.transcribe(
                pcm,
                language=idioma,
                beam_size=5,
                temperature=(0.0, 0.2, 0.4, 0.6),
                vad_filter=True,
                condition_on_previous_text=False,
                word_timestamps=True,
                vad_parameters={"min_silence_duration_ms": 500},
                hallucination_silence_threshold=1.0,
            )
            textos = [
                s.text.strip()
                for s in segs
                if s.text.strip()
                and s.no_speech_prob < SIN_VOZ_MAX
                and s.compression_ratio <= COMPRESION_MAX
            ]
            tarda = time.monotonic() - t
            self._usado()
        texto = " ".join(textos)
        if FANTASMAS.search(texto) and len(texto.split()) <= 12:
            texto = ""
        log.info(
            i18n.t("pasada final: %.1f s de audio en %.1f s (%s)"),
            len(pcm) / MUESTREO,
            tarda,
            idioma,
        )
        return texto

    def pasada_vista(
        self,
        id_: str,
        audio: Any,
        idioma: str | None,
        final: bool,
        res: dict[str, Any] | None = None,
    ) -> None:
        """El núcleo avisa de cada pasada en vivo del dictado `id_`: antes de la final
        (`res` vacío) y después de cada una. Mientras se habla, lanza en segundo plano los trozos
        cerrados por una pausa y suma a `res` los que ya estén (`repaso`); al parar, lo que falta.
        Nunca falla: es un extra del en vivo."""
        try:
            idioma = self.idioma or idioma
            if final:
                # Antes de la pasada final no hay respuesta: se usa el idioma que dijo la web; si
                # aún no lo sabía, con la respuesta (el oído de la GPU lo detecta).
                self.final.cerrar(id_, audio, idioma or (res or {}).get("idioma"))
            elif res is not None:
                self.final.seguir(id_, audio, idioma or res.get("idioma"), res)
                if repaso := self.final.nuevos(id_):
                    res["repaso"] = repaso
        except Exception:
            log.warning(i18n.t("pasada final: no se pudo seguir el dictado"), exc_info=True)

    def _idioma(self, m: Any, pcm: Any) -> str:
        _, _, probs = m.detect_language(pcm)
        validos = [(p, lang) for lang, p in probs if lang in self.idiomas]
        if not validos:
            return self.idiomas[0]
        mejor = max(validos)
        # Sesgo al idioma de la app: los otros solo ganan si lo superan con claridad.
        propio = preferido()
        suyo = next((p for p, lang in validos if lang == propio), 0.0)
        if mejor[1] != propio and propio in self.idiomas and suyo * SESGO_ES >= mejor[0]:
            return propio
        idioma: str = mejor[1]
        return idioma

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        """Todo el audio desde `desde` (s) de una vez: lo usa la web si el texto en vivo falló."""
        pcm = decodificar(audio)
        pcm = pcm[int(min(max(0.0, desde), len(pcm) / MUESTREO) * MUESTREO) :]
        segundos = len(pcm) / MUESTREO
        if segundos < 0.3:
            return {
                "texto": "",
                "idioma": None,
                "segundos": round(segundos, 1),
                "modelo": self.modelo,
            }
        if self.ligero is not None:
            idioma = self.idioma or preferido()  # Parakeet entiende los dos y no dice cuál oyó
            texto = self.ligero.texto(pcm, idioma)
            return {
                "texto": voz_vocabulario.corregir(texto, self.vocabulario),
                "idioma": idioma,
                "segundos": round(segundos, 1),
                "modelo": self.ligero.modelo,
            }
        with self._candado:
            m = self._cargar()
            t = time.monotonic()
            idioma = self.idioma or self._idioma(m, pcm)
            segs, _ = m.transcribe(pcm, language=idioma, beam_size=5, vad_filter=True)
            texto = " ".join(s.text.strip() for s in segs).strip()
            tarda = time.monotonic() - t
            self._usado()
        log.info(i18n.t("dictado: %.1f s de audio en %.1f s (%s)"), segundos, tarda, idioma)
        return {
            "texto": voz_vocabulario.corregir(texto, self.vocabulario),
            "idioma": idioma,
            "segundos": round(segundos, 1),
            "modelo": self.modelo,
        }

    def segmentos(
        self, pcm: Any, idioma: str | None = None
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Los segmentos `{ini, fin, texto}` (s del trozo) de un PCM de 16 kHz, y el idioma usado
        (None si no hubo voz). Es lo que usan las reuniones: texto con tiempos para ponerle a
        cada frase quién la dijo. Mismas opciones y filtros que el dictado."""
        if len(pcm) / MUESTREO < 0.3:
            return [], None
        with self._candado:
            m = self._cargar()
            if idioma not in self.idiomas:
                idioma = self.idioma or self._idioma(m, pcm[: 30 * MUESTREO])
            segs, _ = m.transcribe(
                pcm,
                language=idioma,
                beam_size=5,
                temperature=(0.0, 0.2, 0.4, 0.6),
                vad_filter=True,
                condition_on_previous_text=False,
                word_timestamps=True,
                vad_parameters={"min_silence_duration_ms": 500},
                hallucination_silence_threshold=1.0,
            )
            out = [
                {"ini": round(s.start, 2), "fin": round(s.end, 2), "texto": s.text.strip()}
                for s in segs
                if s.text.strip()
                and s.no_speech_prob < SIN_VOZ_MAX
                and s.compression_ratio <= COMPRESION_MAX
                # Con trozos de ruido, Whisper se inventa frases de vídeo («haz clic en el botón»…):
                # una reunión no se dicta pegada al micrófono, así que se exige más seguridad.
                and not (s.avg_logprob < -1.0 and s.no_speech_prob > 0.3)
                and s.avg_logprob > -1.5
                and not (FANTASMAS.search(s.text) and len(s.text.split()) <= 12)
            ]
            self._usado()
        return out, (idioma if out else None)

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        """Texto de lo grabado desde `desde` (s), por segmentos y por palabras, y sus pausas, con
        los tiempos en segundos del audio entero: la web fija las palabras que dos pasadas
        seguidas dicen igual y corta el audio en una pausa. Con el modelo y el beam del texto
        final, para que lo que se ve en vivo sea lo que queda. La pasada `final` (al parar)
        reintenta a más temperatura si sale un bucle, como la transcripción entera; las de en
        medio no esperan."""
        res = self._parcial(audio, desde, idioma, final)
        return voz_vocabulario.en_respuesta(res, self.vocabulario)

    def _parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        idioma = self.idioma or idioma
        # Parakeet v3 no cubre el catalán: si la web ya sabe que es «ca» y el oído de la GPU no lo
        # cubre (Whisper turbo en la GPU sí), va directo a Whisper en el procesador (sin
        # pasar por el oído para que la respuesta diga «ca» con texto de otro idioma).
        if self.vivo is not None and not (
            self.ligero is None
            and getattr(self.vivo, "oido_gpu", False)
            and idioma == "ca"
            and not getattr(self.vivo, "cubre_catalan", False)
        ):
            try:
                res = self.vivo.parcial(audio, desde, idioma, final)
                if self.idioma and res.get("idioma"):
                    res["idioma_fijo"] = True  # no hay nada que detectar: la web lo fija ya
                return res
            except RuntimeError as exc:
                if self.ligero is not None or not getattr(self.vivo, "oido_gpu", False):
                    raise  # con Ultra: aún se está bajando, y el audio espera en la web
                # El oído de la GPU falló (proceso caído, sin GPU…): este pase va por Whisper, como
                # antes; el siguiente intenta arrancar el oído otra vez.
                log.warning(i18n.t("el oído de la GPU falla (%s): este pase va por Whisper"), exc)
        pcm = decodificar(audio)
        segundos = len(pcm) / MUESTREO
        desde = min(max(0.0, desde), segundos)
        trozo = pcm[int(desde * MUESTREO) :]
        segmentos: list[dict[str, Any]] = []
        palabras: list[dict[str, Any]] = []
        silencios: list[dict[str, float]] = []
        if len(trozo) / MUESTREO >= 0.3:
            silencios = pausas(trozo, desde)
            with self._candado:
                m = self._cargar()
                if idioma not in self.idiomas:
                    # Con todo lo grabado desde el principio (hasta 30 s), no solo el trozo:
                    # con 3 s, es, ca y en bailan.
                    idioma = self._idioma(m, pcm[: 30 * MUESTREO])
                segs, _ = m.transcribe(
                    trozo,
                    language=idioma,
                    beam_size=5,
                    # En medio, una sola pasada: el audio acaba a media palabra y los reintentos
                    # multiplicaban el tiempo. Lo que salga mal se rehace en la siguiente.
                    temperature=(0.0, 0.2, 0.4, 0.6) if final else 0.0,
                    vad_filter=True,
                    condition_on_previous_text=False,
                    word_timestamps=True,  # no se nota en el tiempo: el codificador manda
                    # Whisper se inventa frases en los silencios: el VAD quita los de más de 0,5 s
                    # (por defecto, solo los de 2 s) y el filtro de alucinaciones salta los que
                    # queden.
                    vad_parameters={"min_silence_duration_ms": 500},
                    hallucination_silence_threshold=1.0,
                )
                segs = [
                    s
                    for s in segs
                    if s.no_speech_prob < SIN_VOZ_MAX and s.compression_ratio <= COMPRESION_MAX
                ]
                for s in segs:
                    texto = s.text.strip()
                    if texto:
                        segmentos.append({"fin": round(desde + s.end, 2), "texto": texto})
                    for w in getattr(s, "words", None) or []:
                        if w.word.strip():
                            palabras.append(
                                {
                                    "ini": round(desde + w.start, 2),
                                    "fin": round(desde + w.end, 2),
                                    "texto": w.word.strip(),
                                }
                            )
                self._usado()
        return {
            "segmentos": segmentos,
            "palabras": palabras,
            "pausas": silencios,
            # Sin voz no hay idioma: el silencio del principio sale «en» y, fijado, traducía
            # al inglés todo el texto en vivo.
            "idioma": idioma if segmentos else None,
            "idioma_fijo": bool(self.idioma),
            "segundos": round(segundos, 2),
            "modelo": self.modelo,
        }


def crear_vivo() -> TranscriptorLike | None:
    """Quién da el texto en vivo: el oído de la GPU si está instalado (Parakeet en
    Vulkan, `bandeja.voz_oido`; `BANDEJA_OIDO=whisper` lo apaga); si no, `None` (el mismo large-v3
    que el final) o el modelo de `BANDEJA_WHISPER_MODELO_VIVO`."""
    from bandeja.voz_oido import crear_oido

    oido = crear_oido()
    if oido is not None:
        return oido
    vivo = os.environ.get("BANDEJA_WHISPER_MODELO_VIVO")
    return Transcriptor(vivo, ocioso_s=ocioso_por_defecto()) if vivo else None


def crear_transcriptor() -> Transcriptor:
    """El del núcleo: Parakeet Ultra en el procesador; sin él, Whisper con el texto en vivo por el
    oído de la GPU si está instalado."""
    from bandeja.voz_parakeet import crear

    ligero = crear()
    vivo = None if ligero is not None else crear_vivo()
    return Transcriptor(ocioso_s=ocioso_por_defecto(), vivo=vivo, ligero=ligero)
