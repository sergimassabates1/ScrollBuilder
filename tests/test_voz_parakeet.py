"""El dictado con Parakeet Ultra en el procesador (`voz_parakeet.py`), con un modelo falso."""

import hashlib
import io
import os
import tarfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from bandeja import voz, voz_config, voz_parakeet  # noqa: E402
from bandeja.claves import Claves  # noqa: E402
from bandeja.extensiones import Extension, Proveedor, Registro  # noqa: E402
from bandeja.store import Store  # noqa: E402

M = voz.MUESTREO
FALSOS = {n: n.encode() for n in voz_parakeet.FICHEROS}
PUBLICADOS = dict(voz_parakeet.FICHEROS)  # antes de que `_huellas` los cambie


def _tar(tmp_path: Path, ficheros: dict[str, bytes]) -> str:
    ruta = tmp_path / "modelo.tar.bz2"
    with tarfile.open(ruta, "w:bz2") as t:
        for nombre, datos in ficheros.items():
            info = tarfile.TarInfo(nombre)
            info.size = len(datos)
            t.addfile(info, io.BytesIO(datos))
    return ruta.as_uri()


@pytest.fixture(autouse=True)
def _huellas(monkeypatch: pytest.MonkeyPatch) -> None:
    huellas = {n: hashlib.sha256(d).hexdigest() for n, d in FALSOS.items()}
    monkeypatch.setattr(voz_parakeet, "FICHEROS", huellas)


def test_baja_el_modelo_y_solo_saca_sus_ficheros(tmp_path: Path) -> None:
    """Un tar con rutas de fuera no puede escribir en otra carpeta."""
    dentro = {f"m/{n}": d for n, d in FALSOS.items()}
    url = _tar(tmp_path, {**dentro, "../fuera.txt": b"x", "m/test.wav": b"x"})
    d = voz_parakeet.Descarga(tmp_path / "voz" / "ultra", url)
    d.carpeta.mkdir(parents=True)
    (d.carpeta / "mio.txt").write_text("del usuario")  # `BANDEJA_PARAKEET_DIR` puede ser suya
    d.lanzar()
    assert d.esperar(10), d.error
    assert {p.name for p in d.carpeta.iterdir()} == {*FALSOS, "mio.txt"}
    assert {p.name for p in (tmp_path / "voz").iterdir()} == {"ultra"}  # ni temporales ni nada


def test_un_modelo_cambiado_no_se_usa_y_se_dice(tmp_path: Path) -> None:
    url = _tar(tmp_path, {**FALSOS, "tokens.txt": b"otro"})
    d = voz_parakeet.Descarga(tmp_path / "ultra", url)
    d.lanzar()
    assert not d.esperar(10) and not d.carpeta.exists()
    assert "tokens.txt no es el esperado" in (d.error or "")


def test_las_huellas_son_las_del_paquete_publicado() -> None:
    """El 25-12-2026 se volvió a publicar el paquete (k2-fsa/sherpa-onnx#4595): otro `encoder` y sus
    pesos aparte. Con las huellas de antes, nadie que instalara de nuevo podía dictar."""
    assert PUBLICADOS["encoder.int8.onnx"].startswith("8acac1919699fbb0")
    assert PUBLICADOS["encoder.int8.weights"].startswith("db43529de7127784")
    assert next(iter(PUBLICADOS)) == "encoder.int8.weights"  # se mueven antes que el `encoder`


def test_quien_ya_tenia_el_modelo_entero_no_lo_vuelve_a_bajar(tmp_path: Path) -> None:
    d = voz_parakeet.Descarga(tmp_path)
    for n in voz_parakeet.FICHEROS:
        if n != voz_parakeet.PESOS:
            (tmp_path / n).write_bytes(b"x")
    assert not d.lista()  # al paquete de ahora, sin sus pesos, le falta algo
    with (tmp_path / "encoder.int8.onnx").open("wb") as f:
        f.truncate(voz_parakeet.ENTERO_MIN)  # disperso: no ocupa disco
    assert d.lista()


def test_las_cifras_no_se_pegan_a_la_palabra_de_antes() -> None:
    piezas = [" vend", "er", " ", "2", "0", " bicis", "."]
    palabras = voz_parakeet.a_palabras(piezas, [n / 10 for n in range(7)], [0.1] * 7)
    assert [p["texto"] for p in palabras] == ["vender", "20", "bicis."]


class Reconocedor:
    """Contesta «hola mundo» y apunta cuánto audio y qué pistas le llegan."""

    def __init__(self) -> None:
        self.oido: list[tuple[int, str]] = []

    def create_stream(self, hotwords: str = "") -> Any:
        res = SimpleNamespace(
            text=" hola minecraft.",
            tokens=[" ho", "la", " mine", "craft", "."],
            timestamps=[0.1, 0.3, 0.6, 0.8, 1.0],
            durations=[0.2, 0.1, 0.2, 0.2, 0.0],
        )
        return SimpleNamespace(
            result=res, accept_waveform=lambda _, pcm: self.oido.append((len(pcm), hotwords))
        )

    def decode_stream(self, s: Any) -> None:
        pass


@pytest.fixture
def ligero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> voz_parakeet.OidoLigero:
    carpeta = tmp_path / "ultra"
    carpeta.mkdir()
    for n in FALSOS:
        (carpeta / n).write_text("▁ 0\na 1\n▁a 2\n")
    # Todo es voz, salvo una pausa a los 20 s.
    pausa = [{"ini": 20.0, "fin": 21.0}]
    for modulo in ("voz", "voz_oido", "voz_parakeet"):
        monkeypatch.setattr(
            f"bandeja.{modulo}.pausas", lambda pcm, d: pausa if len(pcm) > 21 * M else []
        )
    r = Reconocedor()
    o = voz_parakeet.OidoLigero(voz_parakeet.Descarga(carpeta), crear=lambda c, h: r)
    o.r = r  # type: ignore[attr-defined]
    return o


def _transcriptor(ligero: Any, **kw: Any) -> voz.Transcriptor:
    t = voz.Transcriptor("whisper-falso", ligero=ligero, **kw)
    t._abrir = lambda modelo, opciones: pytest.fail("no debía cargar Whisper")  # type: ignore[method-assign]
    t.poner_vocabulario([{"termino": "mini PC", "alias": ["minecraft"]}], ("a",))
    return t


def _audio(s: float) -> Any:
    return np.ones(int(s * M), np.float32)


def test_sin_gpu_el_vivo_y_el_final_van_por_parakeet_con_el_vocabulario(ligero: Any) -> None:
    """Si el español volviera a pasar por Whisper, un equipo sin GPU esperaría y saldría peor."""
    t = _transcriptor(ligero)
    t.preparar()
    assert t.refina == ("es", "en")
    r = t.parcial(_audio(2), 0.0, None)
    assert [p["texto"] for p in r["palabras"]] == ["hola", "mini PC."] and r["idioma"] == "es"
    t.pasada_vista("g1", _audio(2), "es", True)
    assert t.final.esperar("g1", 5) == {"texto": "hola mini PC.", "trozos": 1}
    assert all(pistas == "▁a" for _, pistas in ligero.r.oido)


def test_un_audio_largo_se_parte_en_una_pausa(ligero: Any) -> None:
    """De una vez, 4 min de voz ocupan varios GB de memoria."""
    assert ligero.texto(_audio(30)) == "hola minecraft. hola minecraft."
    assert [n / M for n, _ in ligero.r.oido] == [20.5, 9.5]


def test_lo_dicho_durante_un_corte_de_red_se_oye_entero(ligero: Any) -> None:
    """Llegan dos minutos de golpe: antes se oía el primero y la web daba por oído el resto."""
    r = ligero.parcial(_audio(150.0), 10.0, "es", True)
    assert sum(n for n, _ in ligero.r.oido) == 140 * M  # todo el audio, sin repetir nada
    assert max(n for n, _ in ligero.r.oido) <= 25 * M
    inicios = [w["ini"] for w in r["palabras"]]
    assert inicios == sorted(inicios) and inicios[0] < 11 and inicios[-1] > 125


def test_el_vivo_oye_lo_anterior_sin_volver_a_escribirlo(ligero: Any) -> None:
    """Si oyera solo lo nuevo, cambiaría el doble de palabras a la vista; si devolviera lo de antes,
    saldría dos veces. El modelo de mentira dice «hola» en 0,1-0,4 s y «minecraft.» en 0,6-1 s."""
    r = ligero.parcial(_audio(8), 6.5, "es")
    assert ligero.r.oido[-1][0] == 7.5 * M  # 6 s de contexto y 1,5 s nuevos
    assert r["palabras"] == []
    r = ligero.parcial(_audio(2), 0.5, "es")
    assert [w["texto"] for w in r["palabras"]] == ["minecraft."]


def test_en_un_equipo_lento_el_vivo_no_carga_con_el_contexto(ligero: Any) -> None:
    """Si lo hiciera, el texto llegaría segundos tarde."""
    ligero._ritmo = 0.5
    ligero.parcial(_audio(8), 6.5, "es")
    assert ligero.r.oido[-1][0] == 1.5 * M


def test_una_pasada_corta_no_hace_creer_que_el_equipo_es_lento(ligero: Any) -> None:
    """Medido: 1 s de audio tarda 0,07 s y 7,5 s tardan 0,25 s. Sin contexto, el texto baila más."""
    ligero._medir(1.0, 0.07)
    ligero.parcial(_audio(8), 6.5, "es")
    assert ligero.r.oido[-1][0] == 7.5 * M
    ligero._medir(1.0, 0.3)  # con el equipo saturado, sí
    ligero.parcial(_audio(8), 6.5, "es")
    assert ligero.r.oido[-1][0] == 1.5 * M


def test_con_ultra_nada_del_dictado_usa_la_gpu_ni_whisper(
    ligero: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2 GB de la tarjeta gráfica ocupados por un oído que ya no hace falta."""
    monkeypatch.setattr(voz_parakeet, "crear", lambda: ligero)
    monkeypatch.setattr("bandeja.voz.crear_vivo", lambda: pytest.fail("arrancó el oído viejo"))
    monkeypatch.setattr("bandeja.voz_config.crear_vivo", lambda: pytest.fail("arrancó el viejo"))
    cuda = {"hilos": 16, "cuda": True, "gpu": {"nombre": "X", "vram_libre_mb": 9000}}
    for t in (voz.crear_transcriptor(), voz_config._local({"equipo": cuda, "modelo": "medium"})):
        assert t.vivo is ligero  # type: ignore[attr-defined]


def test_las_reuniones_usan_el_idioma_elegido(ligero: Any) -> None:
    """El único efecto del idioma con Ultra: si se perdiera, el ajuste no haría nada."""
    t = _transcriptor(ligero)
    t.idioma = "en"
    pedidos: list[str] = []

    class Whisper:
        def transcribe(self, pcm: Any, language: str, **kw: Any) -> Any:
            pedidos.append(language)
            return [], None

    t._m = Whisper()
    t.segmentos(_audio(2))
    t.segmentos(_audio(2), "ca")  # lo que ya se sabe de la reunión manda
    assert pedidos == ["en", "ca"]


def test_mientras_se_baja_el_modelo_se_dice_y_no_se_baja_whisper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin esto, la primera vez se quedaría minutos bajando también Whisper sin decir nada."""
    d = voz_parakeet.Descarga(tmp_path / "ultra", (tmp_path / "no-hay").as_uri())
    monkeypatch.setattr(d, "bajando", lambda: True)
    monkeypatch.setattr("bandeja.voz_oido.pausas", lambda pcm, d: [])
    monkeypatch.setattr(voz_parakeet, "pausas", lambda pcm, d: [])
    t = _transcriptor(voz_parakeet.OidoLigero(d))
    t.preparar()
    assert t.refina == ()
    with pytest.raises(RuntimeError, match="Descargando el modelo de voz"):
        t.parcial(_audio(2), 0.0, None)
    with pytest.raises(RuntimeError, match="Descargando el modelo de voz"):
        t.transcribir(_audio(2))  # type: ignore[arg-type]


def test_no_hay_nada_que_elegir_y_lo_guardado_de_antes_no_estorba(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quien dejó puesto large-v3 o catalán seguiría con el modelo viejo sin poder verlo."""
    monkeypatch.setenv("BANDEJA_PARAKEET", "on")
    monkeypatch.setenv("BANDEJA_PARAKEET_DIR", str(tmp_path / "ultra"))
    monkeypatch.setattr(voz_parakeet, "instalado", lambda: True)
    monkeypatch.setattr(voz_config, "find_spec", lambda n: object())  # sin faster-whisper en CI
    monkeypatch.setattr(voz_parakeet.Descarga, "lanzar", lambda self: pytest.fail("bajó sin pedir"))
    store = Store(tmp_path / "t.db")
    equipo = {"hilos": 2, "cuda": False, "gpu": None}
    g = voz_config.GestorVoz(
        store, Claves(tmp_path / "c.json"), Registro([]), detectar=lambda: equipo
    )
    e = g.estado()
    assert e["sencillo"] and e["proveedor"] == "local" and e["idiomas"] == ["auto", "es", "en"]
    assert e["descarga"] == {"bajando": False, "hecho": 0.0, "error": None}
    assert g.precargar()  # quien nunca dicta no se baja 490 MB
    viejo = {"proveedor": "local", "idioma": "ca", "ajustes": {"local": {"modelo": "large-v3"}}}
    store.set("config", "voz", viejo, None)
    e = g.estado()
    assert e["idioma"] == "auto" and g.actual().idioma is None  # type: ignore[union-attr]
    assert next(o for o in e["opciones"] if o["id"] == "local")["modelos"] == ["parakeet-ultra"]
    assert g.actual().ligero is not None  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="idioma"):
        g.elegir_idioma("ca")


def test_se_suelta_sin_uso_y_en_silencio_no_inventa(
    ligero: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1,5 GB ocupados todo el día, o palabras que nadie dijo."""
    todo = [{"ini": 0.0, "fin": 2.0}]
    monkeypatch.setattr(voz_parakeet, "pausas", lambda pcm, d: todo)
    assert ligero.texto(_audio(2)) == "" and ligero._r is None
    ligero.ocioso_s = 0.05
    ligero.preparar()
    assert ligero._r is not None
    limite = time.monotonic() + 5
    while ligero._r is not None and time.monotonic() < limite:
        time.sleep(0.02)
    assert ligero._r is None


def test_el_vivo_y_el_repaso_no_usan_el_modelo_a_la_vez(ligero: Any) -> None:
    """Los dos hilos comparten un modelo que no promete aguantarlo."""
    dentro: list[int] = []
    juntos: list[int] = []

    def decodifica(s: Any) -> None:
        dentro.append(1)
        juntos.append(len(dentro))
        time.sleep(0.05)
        dentro.pop()

    ligero.r.decode_stream = decodifica
    hilos = [threading.Thread(target=ligero.texto, args=(_audio(2),)) for _ in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert juntos == [1, 1, 1, 1]


def test_probar_carga_el_modelo(
    ligero: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """«Funciona» con un modelo que no carga: el fallo saldría al dictar."""
    todo = [{"ini": 0.0, "fin": 1.0}]  # el silencio de la prueba no llega al modelo
    monkeypatch.setattr(voz_parakeet, "pausas", lambda pcm, d: todo)
    ligero._crear = lambda c, h: (_ for _ in ()).throw(OSError("fichero roto"))
    g = voz_config.GestorVoz(
        Store(tmp_path / "t.db"),
        Claves(tmp_path / "c.json"),
        Registro([]),
        fijo=_transcriptor(ligero),
    )
    r = g.probar()
    assert r["ok"] is False and "fichero roto" in r["mensaje"]


def test_al_bajar_se_limpia_lo_que_quedo_a_medias_y_nada_mas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cada descarga cortada por un apagado dejaría hasta 1 GB para siempre."""
    viejo, reciente = tmp_path / ".bajando-parakeet-a", tmp_path / ".bajando-parakeet-b"
    ajena = tmp_path / "modelos-mios"
    for c in (viejo, reciente, ajena):
        c.mkdir()
    for c in (viejo, ajena):
        os.utime(c, (1, 1))
    voz_parakeet.Descarga(tmp_path / "ultra")._limpiar_restos()
    assert not viejo.exists() and reciente.exists() and ajena.exists()


def test_apagado_vuelve_whisper_aunque_estuviera_guardado_ultra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La vuelta atrás cargaría un Whisper que se llama «parakeet-ultra»: no existe."""
    monkeypatch.setattr(voz_config, "crear_vivo", lambda: None)
    monkeypatch.delenv("BANDEJA_WHISPER_MODELO", raising=False)
    equipo = {"hilos": 16, "cuda": True, "gpu": {"nombre": "X", "vram_libre_mb": 9000}}
    t: Any = voz_config._local({"equipo": equipo, "modelo": "parakeet-ultra"})
    assert (t.ligero, t.modelo) == (None, "large-v3")


def test_con_la_voz_de_una_extension_se_puede_elegir_y_el_catalan_no_llega_a_ultra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin poder elegirla, la extensión no serviría; y Ultra escribe el catalán inventado."""
    monkeypatch.setattr(voz_parakeet, "disponible", lambda: True)
    monkeypatch.setattr(voz_config, "find_spec", lambda n: object())
    mia = Proveedor(id="mia", nombre="Mi voz", capacidad="voz", crear=lambda c: None)  # type: ignore[arg-type,return-value]
    store = Store(tmp_path / "t.db")
    store.set("config", "voz", {"proveedor": "local", "idioma": "ca"}, None)
    registro = Registro([Extension(nombre="e", proveedores=[mia])])
    g = voz_config.GestorVoz(store, Claves(tmp_path / "c.json"), registro)
    assert not g.sencillo() and "ca" not in g.idiomas() and g.idioma() == "auto"
