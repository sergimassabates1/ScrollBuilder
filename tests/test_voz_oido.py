"""El oído de la GPU del texto en vivo, con un servidor falso que habla su protocolo."""

import json
import os
import stat
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from bandeja import voz, voz_oido  # noqa: E402

# El servidor falso: lee «N\n» y N float32, y contesta con las palabras que le diga `FALSO_RESPUESTA`.
FALSO = textwrap.dedent(
    """
    import json, os, sys
    out = sys.stdout
    if os.environ.get("FALSO_ARRANQUE") == "error":
        out.write(json.dumps({"error": "no carga el modelo"}) + "\\n"); out.flush(); sys.exit(1)
    out.write(json.dumps({"listo": True}) + "\\n"); out.flush()
    n_peticiones = 0
    while True:
        cab = sys.stdin.buffer.readline()
        if not cab:
            break
        n = int(cab.split()[0])
        if os.environ.get("FALSO_CABECERAS"):
            with open(os.environ["FALSO_CABECERAS"], "a") as f:
                f.write(cab.decode())
        sys.stdin.buffer.read(n * 4)
        n_peticiones += 1
        if os.environ.get("FALSO_RETRASO"):
            import time
            time.sleep(float(os.environ["FALSO_RETRASO"]))
        if os.environ.get("FALSO_MUERE_EN") == str(n_peticiones):
            sys.exit(3)
        r = json.loads(os.environ.get("FALSO_RESPUESTA", "{}"))
        if n_peticiones <= int(os.environ.get("FALSO_BUCLE_HASTA", "0")):
            r = {"bucle": True, "palabras": []}  # el servidor cortó un bucle del decodificador
        r.setdefault("ms", 1.0)
        r.setdefault("palabras", [])
        out.write(json.dumps(r) + "\\n"); out.flush()
    """
)


def _oido(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **env: str) -> voz_oido.OidoParakeet:
    return _servidor(voz_oido.OidoParakeet, tmp_path, monkeypatch, **env)  # type: ignore[return-value]


def _servidor(clase: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **env: str) -> Any:
    guion = tmp_path / "falso.py"
    guion.write_text(FALSO)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return clase([sys.executable, str(guion)], respuesta_s=5, arranque_s=10)


def _palabras(*ws: tuple[float, float, str]) -> str:
    return json.dumps({"palabras": [{"ini": a, "fin": b, "texto": t} for a, b, t in ws]})


def _con_audio(
    monkeypatch: pytest.MonkeyPatch, segundos: float, silencios: list[dict[str, float]]
) -> None:
    monkeypatch.setattr(voz_oido, "decodificar", lambda a: np.zeros(int(segundos * 16000), "f4"))
    monkeypatch.setattr(voz_oido, "pausas", lambda trozo, desde: silencios)


def test_parcial_da_palabras_en_segundos_del_audio_entero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    o = _oido(
        tmp_path,
        monkeypatch,
        FALSO_RESPUESTA=_palabras((0.1, 0.5, "Hola,"), (0.6, 1.0, "equipo.")),
    )
    _con_audio(monkeypatch, 4.0, [{"ini": 3.5, "fin": 4.0}])
    try:
        out = o.parcial(b"x", 2.0, "ca")
    finally:
        o.soltar()
    assert out["palabras"] == [
        {"ini": 2.1, "fin": 2.5, "texto": "Hola,"},
        {"ini": 2.6, "fin": 3.0, "texto": "equipo."},
    ]
    assert out["segmentos"] == [{"fin": 3.0, "texto": "Hola, equipo."}]
    assert out["pausas"] == [{"ini": 3.5, "fin": 4.0}]
    assert out["idioma"] == "ca" and out["segundos"] == 4.0
    # La ventana de esta pasada y en qué se fue (ms) para medirlo en producción.
    assert out["ventana"] == 2.0
    assert set(out["tiempos"]) == {"decodificar", "vad", "oido"}
    assert all(isinstance(v, int) and v >= 0 for v in out["tiempos"].values())


def test_solo_ve_el_audio_desde_donde_se_pide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    o = _oido(tmp_path, monkeypatch, FALSO_RESPUESTA=_palabras((0.0, 0.3, "Sí")))
    _con_audio(monkeypatch, 5.0, [])
    mandado: list[int] = []
    original = o._oir
    monkeypatch.setattr(o, "_oir", lambda pcm: (mandado.append(len(pcm)), original(pcm))[1])
    try:
        o.parcial(b"x", 3.0, None)
    finally:
        o.soltar()
    assert mandado == [2 * 16000]


def test_sin_voz_no_llama_al_oido(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    o = _oido(tmp_path, monkeypatch, FALSO_RESPUESTA=_palabras((0.0, 0.5, "Gracias.")))
    _con_audio(monkeypatch, 3.0, [{"ini": 0.0, "fin": 3.0}])  # todo silencio
    out = o.parcial(b"x", 0.0, None)
    assert out["palabras"] == [] and out["idioma"] is None
    assert o._p is None  # ni siquiera arrancó el proceso


def test_descarta_lo_inventado_en_un_silencio_largo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    o = _oido(
        tmp_path,
        monkeypatch,
        FALSO_RESPUESTA=_palabras((0.0, 0.4, "Vale"), (2.0, 2.4, "gracias")),
    )
    _con_audio(monkeypatch, 4.0, [{"ini": 1.0, "fin": 3.5}])  # la 2.ª cae en 2,5 s de silencio
    try:
        out = o.parcial(b"x", 0.0, None)
    finally:
        o.soltar()
    assert [w["texto"] for w in out["palabras"]] == ["Vale"]


def test_descarta_bucles_y_frases_fantasma(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bucle = [(i * 0.3, i * 0.3 + 0.25, "no tinc gaire") for i in range(20)]
    o = _oido(tmp_path, monkeypatch, FALSO_RESPUESTA=_palabras(*bucle))
    _con_audio(monkeypatch, 8.0, [])
    try:
        assert o.parcial(b"x", 0.0, None)["palabras"] == []
    finally:
        o.soltar()
    fantasma = _palabras((0.0, 0.5, "Suscríbete"), (0.5, 0.9, "al"), (0.9, 1.3, "canal"))
    monkeypatch.setenv("FALSO_RESPUESTA", fantasma)
    o2 = voz_oido.OidoParakeet(o.comando, respuesta_s=5, arranque_s=10)
    try:
        assert o2.parcial(b"x", 0.0, None)["palabras"] == []
    finally:
        o2.soltar()


def test_un_proceso_caido_se_arranca_otra_vez(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    o = _oido(
        tmp_path,
        monkeypatch,
        FALSO_RESPUESTA=_palabras((0.0, 0.4, "Hola")),
        FALSO_MUERE_EN="1",
    )
    _con_audio(monkeypatch, 2.0, [])
    try:
        with pytest.raises(RuntimeError, match="oído de la GPU"):
            o.parcial(b"x", 0.0, None)
        monkeypatch.delenv("FALSO_MUERE_EN")  # el proceso nuevo ya no muere
        assert o.parcial(b"x", 0.0, None)["palabras"][0]["texto"] == "Hola"
    finally:
        o.soltar()


def test_si_no_arranca_es_un_error_y_no_un_cuelgue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    o = _oido(tmp_path, monkeypatch, FALSO_ARRANQUE="error")
    with pytest.raises(RuntimeError, match="no arranca"):
        o.preparar()
    o2 = voz_oido.OidoParakeet(["/no/existe/stt-server"])
    with pytest.raises(RuntimeError, match="no arranca"):
        o2.preparar()


def test_tras_un_fallo_al_arrancar_espera_antes_de_reintentar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Un oído que no arranca no frena cada pasada: durante un rato va Whisper sin intentarlo.
    o = _oido(tmp_path, monkeypatch, FALSO_ARRANQUE="error")
    with pytest.raises(RuntimeError, match="no arranca"):
        o.preparar()
    t = time.monotonic()
    with pytest.raises(RuntimeError, match="hace poco"):
        o.preparar()
    assert time.monotonic() - t < 0.5  # ni lo lanza
    o.reintento_s = 0  # pasado el plazo, lo vuelve a intentar
    with pytest.raises(RuntimeError, match="no arranca"):
        o.preparar()


def test_se_suelta_tras_inactividad(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    o = _oido(tmp_path, monkeypatch)
    o.ocioso_s = 0.2
    o.preparar()
    assert o._p is not None
    time.sleep(0.6)
    assert o._p is None
    o.soltar()


def test_por_defecto_no_se_suelta_nunca(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Siempre encendido: sin pedirlo, el proceso se queda cargado y no hay cuenta atrás."""
    monkeypatch.delenv("BANDEJA_OIDO_OCIOSO_S", raising=False)
    monkeypatch.delenv("BANDEJA_VOZ_OCIOSO_S", raising=False)
    o = _oido(tmp_path, monkeypatch)
    assert o.ocioso_s is None
    o.preparar()
    assert o._reloj is None
    assert o._p is not None
    o._soltar_si_ocioso()  # aunque algo lo llame, no suelta
    assert o._p is not None
    o.soltar()


def test_se_suelta_si_se_pide_por_entorno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANDEJA_OIDO_OCIOSO_S", "900")
    assert _oido(tmp_path, monkeypatch).ocioso_s == 900


def test_el_vigilante_levanta_el_oido_si_muere_en_reposo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(voz_oido, "VIGILAR_S", 0.1)
    o = _oido(tmp_path, monkeypatch)
    o.preparar()
    primero = o._p
    assert primero is not None
    primero.kill()
    primero.wait()
    for _ in range(50):  # hasta 5 s
        if o._p is not None and o._p is not primero and o._p.poll() is None:
            break
        time.sleep(0.1)
    assert o._p is not None and o._p is not primero and o._p.poll() is None
    o.soltar()
    time.sleep(0.3)
    assert o._p is None  # soltar a mano lo apaga y el vigilante no lo resucita


def test_el_vigilante_relanza_el_oido_si_se_reinstala(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(voz_oido, "VIGILAR_S", 0.1)
    o = _oido(tmp_path, monkeypatch)
    o.preparar()
    primero = o._p
    guion = tmp_path / "falso.py"
    nueva = guion.stat().st_mtime_ns + 5_000_000_000
    os.utime(guion, ns=(nueva, nueva))  # «reinstalado»: otra fecha
    for _ in range(50):
        if o._p is not None and o._p is not primero and o._p.poll() is None:
            break
        time.sleep(0.1)
    assert o._p is not None and o._p is not primero
    o.soltar()


def test_el_vigilante_no_llena_el_log_si_el_oido_no_arranca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(voz_oido, "VIGILAR_S", 0.05)
    o = _oido(tmp_path, monkeypatch)
    o.preparar()
    monkeypatch.setenv("FALSO_ARRANQUE", "error")
    o.reintento_s = 0.05
    assert o._p is not None
    o._p.kill()
    with caplog.at_level("WARNING", logger="bandeja.voz"):
        time.sleep(1.5)
    assert len([r for r in caplog.records if "vigilante" in r.getMessage()]) <= 1
    o.soltar()


# --- cómo se enchufa en el Transcriptor ------------------------------------------------------


class OidoRoto:
    en_vivo = True
    oido_gpu = True

    def __init__(self) -> None:
        self.llamadas = 0

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        pass

    def parcial(self, *a: Any) -> dict[str, Any]:
        self.llamadas += 1
        raise RuntimeError("sin GPU")


class ModeloQueNoCarga:
    def __init__(self) -> None:
        self.cargado = False


def test_preparar_no_carga_whisper_si_oye_la_gpu() -> None:
    t = voz.Transcriptor("grande", ocioso_s=60, vivo=OidoRoto())
    t._abrir = lambda modelo, opciones: pytest.fail("no debe cargar large-v3")  # type: ignore[method-assign]
    t.preparar()


def test_si_el_oido_falla_este_pase_va_por_whisper(monkeypatch: pytest.MonkeyPatch) -> None:
    oido = OidoRoto()
    t = voz.Transcriptor("grande", ocioso_s=60, vivo=oido)
    cargas: list[int] = []

    class M:
        def detect_language(self, pcm: Any) -> tuple[str, float, list[tuple[str, float]]]:
            return "es", 1.0, [("es", 1.0)]

        def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[Any], None]:
            cargas.append(len(pcm))
            return [], None

    t._m = M()
    monkeypatch.setattr(voz, "decodificar", lambda a: np.zeros(2 * 16000, "f4"))
    monkeypatch.setattr(voz, "pausas", lambda trozo, desde: [])
    out = t.parcial(b"x", 0.0, None)
    assert oido.llamadas == 1 and cargas == [2 * 16000]
    assert out["modelo"] == "grande"


def test_el_catalan_va_directo_a_whisper(monkeypatch: pytest.MonkeyPatch) -> None:
    oido = OidoRoto()
    t = voz.Transcriptor("grande", ocioso_s=60, vivo=oido)

    class M:
        def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[Any], None]:
            return [], None

    t._m = M()
    monkeypatch.setattr(voz, "decodificar", lambda a: np.zeros(2 * 16000, "f4"))
    monkeypatch.setattr(voz, "pausas", lambda trozo, desde: [])
    t.parcial(b"x", 0.0, "ca")
    assert oido.llamadas == 0  # Parakeet v3 no cubre el catalán
    t.parcial(b"x", 0.0, "es")
    assert oido.llamadas == 1


def test_crear_oido_busca_el_servidor_y_el_modelo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "oido"
    base.mkdir()
    monkeypatch.setenv("BANDEJA_OIDO_DIR", str(base))
    assert voz_oido.crear_oido() is None  # nada instalado
    srv = base / "stt-server"
    srv.write_text("#!/bin/sh\n")
    srv.chmod(srv.stat().st_mode | stat.S_IXUSR)
    assert voz_oido.crear_oido() is None  # falta el modelo
    (base / "ggml-parakeet-tdt-0.6b-v3-f16.bin").write_bytes(b"")
    (base / "ggml-parakeet-tdt-0.6b-v3-q8_0.bin").write_bytes(b"")
    o = voz_oido.crear_oido()
    assert o is not None and o.comando[1].endswith("q8_0.bin")  # prefiere el cuantizado
    assert o.entorno["LD_LIBRARY_PATH"] == str(base)
    monkeypatch.setenv("BANDEJA_OIDO", "whisper")
    assert voz_oido.crear_oido() is None
    monkeypatch.delenv("BANDEJA_OIDO")
    assert voz.crear_transcriptor().vivo is not None
    assert os.environ["BANDEJA_OIDO_DIR"] == str(base)


# --- Un oído por idioma (Whisper turbo en la GPU para el catalán) -----------------------


def _whisper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **env: str) -> voz_oido.OidoWhisper:
    return _servidor(voz_oido.OidoWhisper, tmp_path, monkeypatch, **env)  # type: ignore[no-any-return]


def _con_probs(idioma: str, p: float, *ws: tuple[float, float, str]) -> str:
    resto = (1 - p) / 2
    probs = {k: (p if k == idioma else resto) for k in ("es", "ca", "en")}
    return json.dumps(
        {
            "idioma": idioma,
            "probs": probs,
            "palabras": [{"ini": a, "fin": b, "texto": t} for a, b, t in ws],
        }
    )


FRASE_CA = ((0.0, 1.0, "L'oficina"), (1.0, 2.0, "del"), (2.0, 4.6, "governador"))
FRASE_ES = ((0.0, 1.0, "La"), (1.0, 2.0, "oficina"), (2.0, 4.6, "mañana"))


def test_whisper_con_el_idioma_fijado_lo_pide_y_lo_da_por_fijo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cab = tmp_path / "cab.txt"
    o = _whisper(
        tmp_path,
        monkeypatch,
        FALSO_CABECERAS=str(cab),
        FALSO_RESPUESTA=_palabras((0.1, 0.9, "Bon"), (1.0, 1.5, "dia")),
    )
    _con_audio(monkeypatch, 3.0, [])
    try:
        out = o.parcial(b"x", 0.0, "ca")
    finally:
        o.soltar()
    assert cab.read_text() == f"{3 * 16000} ca\n"
    assert out["idioma"] == "ca" and out["idioma_fijo"] is True
    assert [w["texto"] for w in out["palabras"]] == ["Bon", "dia"]
    assert out["modelo"] == voz_oido.MODELO_WHISPER


def test_whisper_sin_idioma_detecta_y_lo_fija_si_sale_lo_mismo_dos_veces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cab = tmp_path / "cab.txt"
    o = _whisper(
        tmp_path,
        monkeypatch,
        FALSO_CABECERAS=str(cab),
        FALSO_RESPUESTA=_con_probs("ca", 0.99, *FRASE_CA),
    )
    _con_audio(monkeypatch, 5.0, [])
    try:
        primera = o.parcial(b"x", 0.0, None)
        segunda = o.parcial(b"x", 0.0, None)
    finally:
        o.soltar()
    assert cab.read_text().endswith(" auto\n")
    # Una detección segura pero sola no basta (una equivocada dejaba todo el dictado en otro idioma).
    assert primera["idioma"] == "ca" and primera["idioma_fijo"] is False
    assert segunda["idioma"] == "ca" and segunda["idioma_fijo"] is True


def test_whisper_no_fija_si_la_deteccion_cambia_entre_pasadas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    o = _whisper(tmp_path, monkeypatch, FALSO_RESPUESTA=_con_probs("en", 0.97, *FRASE_CA))
    _con_audio(monkeypatch, 5.0, [])
    try:
        assert o.parcial(b"x", 0.0, None)["idioma_fijo"] is False
        monkeypatch.setenv("FALSO_RESPUESTA", _con_probs("ca", 0.97, *FRASE_CA))
        o.soltar()  # un proceso nuevo lee la respuesta nueva; la memoria de la detección sigue
        assert o.parcial(b"x", 0.0, None)["idioma_fijo"] is False  # en, luego ca
        assert o.parcial(b"x", 0.0, None)["idioma_fijo"] is True  # ca, ca
    finally:
        o.soltar()


def test_sin_repeticion_quita_suspensivos_y_tandas_repetidas() -> None:
    def pal(texto: str) -> list[dict[str, Any]]:
        return [
            {"ini": i * 0.3, "fin": i * 0.3 + 0.25, "texto": t} for i, t in enumerate(texto.split())
        ]

    out = voz_oido.sin_repeticion(
        pal("Ens ha portat el tren, el cotxe ... Ens ha portat el tren, el cotxe ...homides fem")
    )
    assert " ".join(w["texto"] for w in out) == "Ens ha portat el tren, el cotxe homides fem"
    # Una repetición corta («no no», «sí, sí») la dice la gente: se queda.
    assert len(voz_oido.sin_repeticion(pal("no no"))) == 2
    assert len(voz_oido.sin_repeticion(pal("molt bé molt bé"))) == 4
    # El bucle del final (sin reintentos de Whisper): repite el principio de la última frase y se
    # corta a media; también con algo inventado detrás.
    out = voz_oido.sin_repeticion(
        pal(
            "Ens ha portat el tren el cotxe i molts altres mitjans de transport Ens ha portat el tren el cotxe i molts"
        )
    )
    assert " ".join(w["texto"] for w in out).endswith("mitjans de transport")
    out = voz_oido.sin_repeticion(
        pal(
            "Els Aerosmith han cancelat la resta de concerts Els Aerosmith han cancelat la resta Fins demà"
        )
    )
    assert (
        " ".join(w["texto"] for w in out)
        == "Els Aerosmith han cancelat la resta de concerts Fins demà"
    )
    # Tras un punto, el bucle vuelve a empezar la frase de antes: con 4 palabras basta.
    out = voz_oido.sin_repeticion(
        pal(
            "Els Aerosmiths han cancel·lat la resta de concerts de la gira. Els Aerosmiths han cancel·lat Gràcies."
        )
    )
    assert " ".join(w["texto"] for w in out).endswith("gira. Gràcies.")
    # Cuatro palabras que se repiten a poca distancia las dice cualquiera.
    assert len(voz_oido.sin_repeticion(pal("a la casa de la Maria a la casa de l'Anna"))) == 11


@pytest.mark.parametrize(
    ("confianza", "palabras"),
    [
        (0.73, FRASE_CA),  # por debajo de DETECCION_CONFIANZA_ES: es, sin fijar
        (0.9, FRASE_CA),  # ni 0,9
        (0.81, FRASE_CA),  # Un catalán claro daba es 0,81 a los 5 s
        (0.99, ((0.0, 0.8, "Gracias."),)),  # demasiado poca voz para fiarse
    ],
)
def test_whisper_no_fija_el_idioma_si_duda(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    confianza: float,
    palabras: tuple[tuple[float, float, str], ...],
) -> None:
    o = _whisper(tmp_path, monkeypatch, FALSO_RESPUESTA=_con_probs("es", confianza, *palabras))
    _con_audio(monkeypatch, 4.0, [])
    try:
        out = o.parcial(b"x", 0.0, None)
    finally:
        o.soltar()
    assert out["idioma"] == "es" and out["idioma_fijo"] is False  # la web sigue sin fijar
    assert out["palabras"]  # el texto sale igual: el idioma se afina en la pasada siguiente


def test_whisper_fija_el_espanol_con_una_sola_pasada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    o = _whisper(tmp_path, monkeypatch, FALSO_RESPUESTA=_con_probs("es", 0.97, *FRASE_ES))
    _con_audio(monkeypatch, 4.0, [])
    try:
        out = o.parcial(b"x", 0.0, None)
    finally:
        o.soltar()
    assert out["idioma"] == "es" and out["idioma_fijo"] is True


def test_whisper_un_ingles_dudoso_se_queda_en_espanol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    o = _whisper(tmp_path, monkeypatch, FALSO_RESPUESTA=_con_probs("en", 0.89, *FRASE_CA))
    _con_audio(monkeypatch, 4.0, [])
    try:
        out = o.parcial(b"x", 0.0, None)
    finally:
        o.soltar()
    assert out["idioma"] == "es" and out["idioma_fijo"] is False


def test_whisper_sin_voz_no_da_idioma(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    o = _whisper(tmp_path, monkeypatch, FALSO_RESPUESTA=_con_probs("es", 0.9, *FRASE_CA))
    _con_audio(monkeypatch, 3.0, [{"ini": 0.0, "fin": 3.0}])
    out = o.parcial(b"x", 0.0, None)
    assert out["idioma"] is None and o._p is None


class _Falso:
    """Un oído que apunta quién lo llamó y con qué idioma (para probar el reparto)."""

    def __init__(self, nombre: str, falla: bool = False) -> None:
        self.nombre, self.falla, self.llamadas = nombre, falla, []
        self.modelo = nombre
        self.preparado = self.soltado = False

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        self.llamadas.append(idioma)
        if self.falla:
            raise RuntimeError("falló el oído de la GPU: roto")
        return {"palabras": [], "modelo": self.nombre, "idioma": idioma}

    def preparar(self) -> None:
        if self.falla:
            raise RuntimeError("no arranca")
        self.preparado = True

    def soltar(self) -> None:
        self.soltado = True


def _doble(
    parakeet_falla: bool = False, whisper_falla: bool = False
) -> tuple[voz_oido.OidoDoble, _Falso, _Falso]:
    p, w = _Falso("parakeet", parakeet_falla), _Falso("whisper", whisper_falla)
    return voz_oido.OidoDoble(p, w), p, w  # type: ignore[arg-type]


def test_el_doble_reparte_por_idioma() -> None:
    o, p, w = _doble()
    o.parcial(b"x", 0.0, "ca")
    o.parcial(b"x", 0.0, "es")
    o.parcial(b"x", 0.0, "en")
    o.parcial(b"x", 0.0, None)
    assert w.llamadas == ["ca", None]  # el catalán y la detección del principio
    assert p.llamadas == ["es", "en"]
    assert o.oido_gpu and o.cubre_catalan


def test_el_doble_tolera_que_falle_uno() -> None:
    o, _, _ = _doble(whisper_falla=True)
    assert o.parcial(b"x", 0.0, None)["modelo"] == "parakeet"  # sin detector: como antes
    with pytest.raises(RuntimeError):
        o.parcial(b"x", 0.0, "ca")  # sube: `Transcriptor` lo pasa a Whisper en el procesador
    o, _, _ = _doble(parakeet_falla=True)
    assert o.parcial(b"x", 0.0, "es")["modelo"] == "whisper"


def test_el_doble_prepara_los_dos_y_solo_falla_si_no_arranca_ninguno() -> None:
    o, p, w = _doble()
    o.preparar()
    assert p.preparado and w.preparado
    o.soltar()
    assert p.soltado and w.soltado
    o, p, w = _doble(whisper_falla=True)
    o.preparar()  # con uno basta
    assert p.preparado
    o, p, w = _doble(parakeet_falla=True, whisper_falla=True)
    with pytest.raises(RuntimeError):
        o.preparar()


def test_el_catalan_va_al_oido_de_la_gpu_si_lo_cubre(monkeypatch: pytest.MonkeyPatch) -> None:
    o, _, _ = _doble()
    t = voz.Transcriptor("grande", ocioso_s=60, vivo=o)  # type: ignore[arg-type]
    monkeypatch.setattr(voz, "decodificar", lambda a: np.zeros(2 * 16000, "f4"))
    assert t.parcial(b"x", 0.0, "ca")["modelo"] == "whisper"
    # Si Whisper en la GPU falla, el catalán cae al procesador (large-v3), no se pierde.
    o, _, _ = _doble(whisper_falla=True)
    t = voz.Transcriptor("grande", ocioso_s=60, vivo=o)  # type: ignore[arg-type]

    class M:
        def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[Any], None]:
            return [], None

    t._m = M()
    monkeypatch.setattr(voz, "pausas", lambda trozo, desde: [])
    assert t.parcial(b"x", 0.0, "ca")["modelo"] == "grande"


def _instalar(base: Path, *nombres: str) -> None:
    for n in nombres:
        f = base / n
        if n.startswith("stt-"):
            f.write_text("#!/bin/sh\n")
            f.chmod(f.stat().st_mode | stat.S_IXUSR)
        else:
            f.write_bytes(b"")


def test_crear_oido_elige_uno_o_los_dos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path / "oido"
    base.mkdir()
    monkeypatch.setenv("BANDEJA_OIDO_DIR", str(base))
    _instalar(base, "stt-whisper", "ggml-large-v3-turbo-q8_0.bin")
    w = voz_oido.crear_oido()
    assert isinstance(w, voz_oido.OidoWhisper)  # solo Whisper: sirve a los tres idiomas
    assert w.comando[3] == str(voz_oido.WHISPER_MARGEN)
    _instalar(base, "stt-server", "ggml-parakeet-tdt-0.6b-v3-q8_0.bin")
    assert isinstance(voz_oido.crear_oido(), voz_oido.OidoDoble)
    monkeypatch.setenv("BANDEJA_OIDO_CATALAN", "off")
    assert isinstance(voz_oido.crear_oido(), voz_oido.OidoParakeet)  # como antes
    monkeypatch.delenv("BANDEJA_OIDO_CATALAN")
    monkeypatch.setenv("BANDEJA_OIDO_CATALAN_MARGEN", "0")
    doble = voz_oido.crear_oido()
    assert isinstance(doble, voz_oido.OidoDoble) and doble.whisper.comando[3] == "0"
    monkeypatch.setenv("BANDEJA_OIDO", "whisper")
    assert voz_oido.crear_oido() is None  # lo apaga todo


def test_whisper_pide_reintentos_solo_en_la_pasada_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cab = tmp_path / "cab.txt"
    o = _whisper(
        tmp_path,
        monkeypatch,
        FALSO_CABECERAS=str(cab),
        FALSO_RESPUESTA=_palabras((0.1, 0.9, "Bon"), (1.0, 1.5, "dia")),
    )
    _con_audio(monkeypatch, 3.0, [])
    try:
        o.parcial(b"x", 0.0, "ca", final=True)
    finally:
        o.soltar()
    assert cab.read_text() == f"{3 * 16000} ca+\n"


def test_whisper_olvida_la_deteccion_al_empezar_otro_dictado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    o = _whisper(
        tmp_path, monkeypatch, FALSO_RESPUESTA=_con_probs("ca", 0.99, (0.0, 4.6, "Bon dia"))
    )
    try:
        _con_audio(monkeypatch, 6.0, [])
        o.parcial(b"x", 0.0, None)
        assert o._detectado is not None
        # Un audio más corto que el de la pasada anterior es otro dictado (aquí, solo silencio: el
        # oído ni se llama, así que lo único que puede borrar la detección es el olvido).
        _con_audio(monkeypatch, 1.0, [{"ini": 0.0, "fin": 1.0}])
        o.parcial(b"x", 0.0, None)
        assert o._detectado is None
    finally:
        o.soltar()


def test_si_whisper_se_pone_a_repetir_se_repite_la_pasada_sin_el_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Una pasada que sale con `bucle` se repite con el audio recortado por el final.
    cab = tmp_path / "cabeceras.txt"
    o = _whisper(
        tmp_path,
        monkeypatch,
        FALSO_RESPUESTA=_palabras((0.0, 0.4, "Hola")),
        FALSO_BUCLE_HASTA="1",
        FALSO_CABECERAS=str(cab),
    )
    _con_audio(monkeypatch, 3.0, [])
    try:
        r = o.parcial(b"x", 0.0, "ca")
        assert [w["texto"] for w in r["palabras"]] == ["Hola"]
        n = [int(linea.split()[0]) for linea in cab.read_text().splitlines()]
        assert n == [48000, 48000 - 4800]  # la segunda, 0,3 s más corta
    finally:
        o.soltar()


def test_si_los_dos_reintentos_tambien_repiten_no_se_insiste_mas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cab = tmp_path / "cabeceras.txt"
    o = _whisper(
        tmp_path,
        monkeypatch,
        FALSO_RESPUESTA=_palabras((0.0, 0.4, "Hola")),
        FALSO_BUCLE_HASTA="9",
        FALSO_CABECERAS=str(cab),
    )
    _con_audio(monkeypatch, 3.0, [])
    try:
        assert o.parcial(b"x", 0.0, "ca")["palabras"] == []
        assert len(cab.read_text().splitlines()) == 3  # la pasada y dos reintentos
        cab.write_text("")
        o.parcial(b"x", 0.0, "ca", final=True)  # la final no reintenta por esto
        assert len(cab.read_text().splitlines()) == 1
    finally:
        o.soltar()
