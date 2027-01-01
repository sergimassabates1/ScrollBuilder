"""Parakeet Ultra en el procesador: el dictado en español e inglés sin tarjeta gráfica.

Parakeet Ultra (Moondream, CC-BY-4.0; Parakeet TDT 0.6B v3 de NVIDIA reentrenado) con
`sherpa-onnx` (Apache-2.0), en este mismo proceso. Medido con voz humana en español (FLEURS): se
equivoca casi igual de poco que Whisper large-v3 y gasta unas diez veces menos procesador. Ocupa
0,65 GB en disco y ~1,5 GB de memoria mientras se dicta; tras `OCIOSO_S` sin uso se suelta (vuelve a
cargar en ~1,5 s, mientras se dicen las primeras palabras).

Da el texto en vivo y, al parar, repasa lo dicho con más contexto; siempre con el vocabulario de
quien dicta (`voz_vocabulario`) dentro del modelo.

Entiende español e inglés sin que se le diga cuál. El catalán, no. El modelo se baja solo la
primera vez. `BANDEJA_PARAKEET=off` devuelve el dictado con Whisper (`voz.py`).
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tarfile
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from bandeja import i18n, voz_vocabulario
from bandeja.voz import MUESTREO, cortes, decodificar, ocioso_por_defecto, pausas
from bandeja.voz_oido import SEGUNDOS_MIN, _OidoGPU

log = logging.getLogger("bandeja.voz")

MODELO = "parakeet-ultra"
URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-nemo-parakeet-tdt-0.6b-ultra-int8.tar.bz2"
)
# Los pesos del `encoder` van aparte y se mueven los primeros: con él ya en su sitio, están.
PESOS = "encoder.int8.weights"
FICHEROS = {
    PESOS: "db43529de7127784ec7caddc94e1fe59bedd9571ac27efbd249d6ffb14e9b53d",
    "encoder.int8.onnx": "8acac1919699fbb0e1d10bb60fd502e41929e3850c739534cbc5a6a451720c22",
    "decoder.int8.onnx": "1fab98fe6c12aded87d2da66272cc9e148d0a0044ce3850a12fe56302ec4a922",
    "joiner.int8.onnx": "8a71aaccfdba3d451775507a889afd2257d2e754463fd81095a8c8f290f924c2",
    "tokens.txt": "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d",
}
# El `encoder` de antes del 25-12-2026 llevaba los pesos dentro (~650 MB): quien lo tiene no lo
# vuelve a bajar. El de ahora, sin ellos, ocupa unos 40 MB.
ENTERO_MIN = 300_000_000
DIR_POR_DEFECTO = Path.home() / ".local" / "share" / "bandeja" / "voz" / MODELO
OCIOSO_S = 10 * 60.0
HILOS_MAX = 4  # con más apenas va más rápido y se nota en lo demás que esté abierto
REINTENTO_S = 5 * 60.0  # una descarga que falla no se repite en cada dictado
RESTOS = ".bajando-parakeet-"
RESTOS_S = 6 * 3600.0  # más joven, puede ser de otra bandeja que está descargando
# Cuánto empujan las pistas del vocabulario. Con 5 ya cambia palabras corrientes («la raya» por un
# nombre parecido); con 3 deja escapar nombres que con 4 salen.
FUERZA_PISTAS = 4.0
# El texto en vivo se oye con estos segundos de lo anterior delante: sin ellos, cada pasada empieza
# a ciegas y cambia el doble de palabras ya escritas. En un equipo donde una pasada así pasaría de
# `PASADA_MAX_S`, se oye sin ellos.
CONTEXTO_S = 6.0
CONTEXTO_VENTANA_S = 15.0  # con más que esto por oír (vuelve la conexión), no hace falta
PASADA_MAX_S = 0.4  # la web espera otro tanto entre pasadas: cada décima aquí se nota doble
PASADA_FIJO_S = 0.04  # lo que cuesta una pasada por corta que sea; el resto crece con el audio
CADA_S = 0.4  # entre pasadas del texto en vivo: seguidas tendrían el procesador siempre ocupado


def instalado() -> bool:
    return find_spec("sherpa_onnx") is not None and find_spec("faster_whisper") is not None


def disponible() -> bool:
    """Está instalado y no lo apaga `BANDEJA_PARAKEET=off` (vuelve Whisper, como antes)."""
    apagado = os.environ.get("BANDEJA_PARAKEET", "").strip().lower() in ("off", "0", "no")
    return instalado() and not apagado


def _carpeta() -> Path:
    return Path(os.environ.get("BANDEJA_PARAKEET_DIR") or DIR_POR_DEFECTO)


class Descarga:
    """El modelo en disco: si está y, si no, bajarlo en segundo plano (una descarga a la vez)."""

    def __init__(self, carpeta: Path | None = None, url: str = URL) -> None:
        self.carpeta = carpeta or _carpeta()
        self.url = url
        self.error: str | None = None
        self.hecho = 0.0  # de 0 a 1
        self._fallo = -1e9
        self._hilo: threading.Thread | None = None
        self._candado = threading.Lock()

    def lista(self) -> bool:
        if not all((self.carpeta / f).is_file() for f in FICHEROS if f != PESOS):
            return False
        encoder = self.carpeta / "encoder.int8.onnx"
        return (self.carpeta / PESOS).is_file() or encoder.stat().st_size >= ENTERO_MIN

    def bajando(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def lanzar(self) -> None:
        with self._candado:
            if self.lista() or self.bajando() or time.monotonic() - self._fallo < REINTENTO_S:
                return
            self.error, self.hecho = None, 0.0
            self._hilo = threading.Thread(target=self._bajar, name="voz-parakeet", daemon=True)
            self._hilo.start()

    def esperar(self, segundos: float) -> bool:
        if self._hilo is not None:
            self._hilo.join(segundos)
        return self.lista()

    def _bajar(self) -> None:
        try:
            self.carpeta.parent.mkdir(parents=True, exist_ok=True)
            self._limpiar_restos()
            with tempfile.TemporaryDirectory(dir=self.carpeta.parent, prefix=RESTOS) as tmp:
                tar, sale = Path(tmp) / "modelo.tar.bz2", Path(tmp) / MODELO
                with urllib.request.urlopen(self.url, timeout=60) as r, tar.open("wb") as f:
                    total = int(r.headers.get("Content-Length") or 0)
                    while bloque := r.read(1 << 20):
                        f.write(bloque)
                        self.hecho = min(0.99, f.tell() / total) if total else 0.0
                sale.mkdir()
                self._sacar(tar, sale)
                # Uno a uno y sin borrar nada: la carpeta puede ser del usuario y tener más cosas.
                self.carpeta.mkdir(exist_ok=True)
                for nombre in FICHEROS:
                    (sale / nombre).replace(self.carpeta / nombre)
            self.hecho = 1.0
            log.info(i18n.t("modelo de voz %s listo en %s"), MODELO, self.carpeta)
        except Exception as exc:  # sin red, disco lleno, fichero cambiado…
            self.error, self._fallo = str(exc), time.monotonic()
            log.warning(i18n.t("no se pudo bajar el modelo de voz %s: %s"), MODELO, exc)

    def _limpiar_restos(self) -> None:
        """Lo que dejó una descarga cortada a medias por un apagado (hasta 1 GB)."""
        for resto in self.carpeta.parent.glob(f"{RESTOS}*"):
            if resto.is_dir() and time.time() - resto.stat().st_mtime > RESTOS_S:
                shutil.rmtree(resto, ignore_errors=True)

    @staticmethod
    def _sacar(tar: Path, sale: Path) -> None:
        """Saca solo los ficheros de `FICHEROS`, por su nombre, y comprueba que son los medidos."""
        with tarfile.open(tar) as t:
            for m in t:
                nombre = Path(m.name).name
                if nombre not in FICHEROS or not m.isfile():
                    continue
                f = t.extractfile(m)
                assert f is not None
                huella = hashlib.sha256()
                with (sale / nombre).open("wb") as g:
                    while bloque := f.read(1 << 20):
                        huella.update(bloque)
                        g.write(bloque)
                if huella.hexdigest() != FICHEROS[nombre]:
                    raise ValueError(i18n.t("{0} no es el esperado").format(nombre))
        if faltan := [n for n in FICHEROS if not (sale / n).is_file()]:
            raise ValueError(i18n.t("faltan ficheros del modelo: ") + ", ".join(faltan))


def _reconocedor(carpeta: Path, hilos: int) -> Any:
    import sherpa_onnx  # type: ignore[import-not-found,import-untyped,unused-ignore]

    return sherpa_onnx.OfflineRecognizer.from_transducer(
        str(carpeta / "encoder.int8.onnx"),
        str(carpeta / "decoder.int8.onnx"),
        str(carpeta / "joiner.int8.onnx"),
        str(carpeta / "tokens.txt"),
        num_threads=hilos,
        model_type="nemo_transducer",
        decoding_method="modified_beam_search",  # las pistas solo valen con esta búsqueda
        hotwords_score=FUERZA_PISTAS,
    )


def a_palabras(
    tokens: list[str], tiempos: list[float], duraciones: list[float]
) -> list[dict[str, Any]]:
    """Las piezas del modelo juntas en palabras `{ini, fin, texto}`: una que empieza por espacio
    abre palabra; la puntuación se pega a la anterior."""
    out: list[dict[str, Any]] = []
    abre = False  # las cifras llegan tras un espacio suelto: la siguiente pieza abre palabra
    for k, (pieza, ini) in enumerate(zip(tokens, tiempos, strict=False)):
        fin = ini + (duraciones[k] if k < len(duraciones) else 0.08)
        texto = pieza.replace("▁", " ")
        if not texto.strip():
            abre = True
            continue
        nueva, abre = abre or texto.startswith(" "), False
        if not out or nueva:
            out.append({"ini": ini, "fin": fin, "texto": texto.strip()})
        else:
            out[-1]["texto"] += texto
            out[-1]["fin"] = max(out[-1]["fin"], fin)
    return out


class OidoLigero(_OidoGPU):
    """Mismo contrato que los oídos de la GPU (`parcial`, con sus defensas), sin GPU ni proceso
    aparte."""

    oido_gpu = False
    modelo = MODELO
    cada_s = CADA_S

    def __init__(
        self,
        descarga: Descarga | None = None,
        *,
        ocioso_s: float | None = None,
        crear: Callable[[Path, int], Any] = _reconocedor,
    ) -> None:
        super().__init__([])
        self.descarga = descarga or Descarga()
        puesto = os.environ.get("BANDEJA_VOZ_OCIOSO_S") is not None
        self.ocioso_s = ocioso_s or (ocioso_por_defecto() if puesto else OCIOSO_S)
        self.hilos = min(HILOS_MAX, max(2, (os.cpu_count() or 4) // 2))
        self._crear = crear
        self._r: Any = None
        self._piezas: dict[str, int] = {}
        self._pistas = ""
        self._terminos: list[str] = []
        # Segundos que tarda por cada segundo de audio, en la última pasada y sin su coste fijo.
        self._ritmo = 0.0
        self._turno = threading.Lock()  # el vivo y la pasada final comparten el modelo

    # --- cargar y soltar ---

    def listo(self) -> bool:
        return self.descarga.lista()

    def preparar(self) -> None:
        if self.listo():
            self._cargado()
        else:
            self.descarga.lanzar()

    def _cargado(self) -> tuple[Any, str]:
        with self._candado:
            if self._r is None:
                if not self.descarga.lista():
                    self.descarga.lanzar()
                    raise RuntimeError(self.falta())
                t = time.monotonic()
                try:
                    self._r = self._crear(self.descarga.carpeta, self.hilos)
                    self._piezas = voz_vocabulario.cargar_piezas(
                        self.descarga.carpeta / "tokens.txt"
                    )
                except Exception as exc:
                    self._r = None
                    raise RuntimeError(
                        i18n.t("no carga el modelo de voz: {0}").format(exc)
                    ) from exc
                self._pistas = voz_vocabulario.pistas(self._terminos, self._piezas)
                log.info(i18n.t("Oído %s cargado en %.1f s"), self.modelo, time.monotonic() - t)
            self._en_uso()
            return self._r, self._pistas

    def falta(self) -> str:
        """Por qué no puede transcribir aún, para quien dicta."""
        if self.descarga.bajando():
            return i18n.t(
                "Descargando el modelo de voz ({0}, unos 490 MB, solo esta vez). "
                "Inténtalo de nuevo en unos minutos."
            ).format(format(self.descarga.hecho, ".0%"))
        return i18n.t("No se pudo bajar el modelo de voz: {0}").format(
            self.descarga.error or i18n.t("inténtalo de nuevo")
        )

    def _en_uso(self) -> None:
        """Con el candado cogido: reinicia la cuenta atrás para soltar el modelo."""
        self._ultimo = time.monotonic()
        if self._reloj is not None:
            self._reloj.cancel()
        if self.ocioso_s is None:
            return
        self._reloj = threading.Timer(self.ocioso_s, self._soltar_si_ocioso)
        self._reloj.daemon = True
        self._reloj.start()

    def _soltar_si_ocioso(self) -> None:
        with self._candado:
            if self.ocioso_s is None or time.monotonic() - self._ultimo < self.ocioso_s:
                return
            if self._r is not None:
                self._r = None
                log.info(i18n.t("Oído %s soltado por inactividad"), self.modelo)

    def soltar(self) -> None:
        with self._candado:
            if self._reloj is not None:
                self._reloj.cancel()
            self._r = None

    # --- transcribir ---

    def poner_vocabulario(self, terminos: list[str]) -> None:
        if terminos == self._terminos:
            return
        with self._candado:
            self._terminos = list(terminos)
            if self._r is not None:
                self._pistas = voz_vocabulario.pistas(self._terminos, self._piezas)

    def _oir(self, pcm: Any, idioma: str | None = None) -> Any:
        r, pistas = self._cargado()
        with self._turno:
            t = time.monotonic()
            s = r.create_stream(pistas) if pistas else r.create_stream()
            s.accept_waveform(MUESTREO, pcm)
            r.decode_stream(s)
            if len(pcm) >= MUESTREO:
                self._medir(len(pcm) / MUESTREO, time.monotonic() - t)
            return s.result

    def _medir(self, segundos: float, tarda: float) -> None:
        # Sin descontar lo fijo, una pasada corta parecería lenta y la siguiente iría sin contexto.
        self._ritmo = max(0.0, tarda - PASADA_FIJO_S) / segundos

    def _con_contexto(self, pcm: Any, desde: float) -> float:
        """Desde qué segundo se oye para dar el texto de `desde` en adelante."""
        nuevo = len(pcm) / MUESTREO - desde
        if desde <= 0 or not SEGUNDOS_MIN <= nuevo <= CONTEXTO_VENTANA_S:
            return desde
        if PASADA_FIJO_S + self._ritmo * (nuevo + CONTEXTO_S) > PASADA_MAX_S:
            return desde
        huecos = pausas(pcm[int(desde * MUESTREO) :], 0.0)
        if len(huecos) == 1 and huecos[0]["ini"] <= 0.01 and huecos[0]["fin"] >= nuevo - 0.01:
            return desde  # nada nuevo que oír: con lo anterior delante, repetiría su final
        return max(0.0, desde - CONTEXTO_S)

    def parcial(
        self, audio: Any, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        pcm = decodificar(audio)
        ini = self._con_contexto(pcm, desde)
        r = super().parcial(pcm, ini, idioma, final)
        if ini < desde:
            # Lo de antes de `desde` ya está escrito (cuenta el centro de la palabra).
            r["palabras"] = [w for w in r["palabras"] if (w["ini"] + w["fin"]) / 2 >= desde]
            r["segmentos"] = [g for g in r["segmentos"] if g["fin"] > desde]
            r["pausas"] = [p for p in r["pausas"] if p["fin"] > desde]
        return r

    def probar(self) -> None:
        """Carga el modelo y lo usa: RuntimeError, con un texto para el usuario, si no va."""
        import numpy as np

        self._oir(np.zeros(MUESTREO, np.float32))

    def _oir_idioma(
        self, pcm: Any, idioma: str | None, final: bool = False
    ) -> tuple[list[dict[str, Any]], str | None, bool, dict[str, Any]]:
        res = self._oir(pcm)
        duraciones = list(getattr(res, "durations", None) or [])
        # El modelo entiende el idioma solo y no dice cuál es: el que pida la web o español.
        return a_palabras(list(res.tokens), list(res.timestamps), duraciones), idioma, True, {}

    def texto(self, pcm: Any, idioma: str | None = None) -> str:
        """El texto de un audio de cualquier largo: por trozos cortados en pausas. Vacío si no hay
        voz (el modelo se inventa palabras sueltas en el silencio). `idioma` solo lo usa TinyASR:
        Parakeet lo entiende solo."""
        huecos = pausas(pcm, 0.0)
        fin = len(pcm) / MUESTREO
        if len(huecos) == 1 and huecos[0]["ini"] <= 0.01 and huecos[0]["fin"] >= fin - 0.01:
            return ""
        textos = []
        for a, b in cortes(huecos, fin):
            texto = str(self._oir(pcm[int(a * MUESTREO) : int(b * MUESTREO)], idioma).text).strip()
            if texto:
                textos.append(texto)
        return " ".join(textos)


def crear() -> OidoLigero | None:
    """El dictado en el procesador: Parakeet Ultra, o TinyASR si se pidió (`voz_tinyasr`)."""
    if not disponible():
        return None
    from bandeja import voz_tinyasr  # aquí: él importa este módulo

    return voz_tinyasr.OidoTiny() if voz_tinyasr.disponible() else OidoLigero()
