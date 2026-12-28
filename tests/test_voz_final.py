"""La pasada final del dictado en catalán (`voz_final.py` y lo que la usa)."""

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from test_voz import (  # type: ignore[import-not-found]
    ModeloFalso,
    SegmentoT,
    TranscriptorConVivo,
    _app,
    _login,
    _parcial,
)
from test_voz_ws import _abrir, _res  # type: ignore[import-not-found]

np = pytest.importorskip("numpy")

from bandeja import voz, voz_final, voz_ws  # noqa: E402

M = voz.MUESTREO


@pytest.fixture(autouse=True)
def _con_pasada_final(monkeypatch: pytest.MonkeyPatch) -> None:
    """Apagada de serie: estas pruebas la encienden, y las de «apagada» la quitan."""
    monkeypatch.setenv("BANDEJA_VOZ_REFINAR", "ca")


def _audio(segundos: float) -> Any:
    return np.zeros(int(segundos * M), np.float32)


def _res_pasada(dur: float, *pausas: tuple[float, float]) -> dict[str, Any]:
    return {"segundos": dur, "pausas": [{"ini": a, "fin": b} for a, b in pausas]}


def _final(
    texto_de: Any = None, idiomas: tuple[str, ...] = ("ca",), **kw: Any
) -> voz_final.PasadaFinal:
    return voz_final.PasadaFinal(
        texto_de or (lambda pcm, idioma: f"t{len(pcm) // M}"),
        lambda: idiomas,
        lambda audio: audio,
        **kw,
    )


# --- los trozos mientras se habla -------------------------------------------------------------


def test_un_trozo_cerrado_por_una_pausa_sale_en_segundo_plano_y_corta_en_su_medio() -> None:
    cortes: list[tuple[int, str]] = []

    def texto(pcm: Any, idioma: str) -> str:
        cortes.append((len(pcm), idioma))
        return "hola"

    f = _final(texto)
    audio = _audio(12)
    # voz de 0 a 6, pausa de 6 a 7 (cerrada: hay voz después), voz hasta 12
    assert f.seguir("g1", audio, "ca", _res_pasada(12, (6.0, 7.0)))
    f.cerrar("g1", audio, "ca")
    assert f.esperar("g1", 5) == {"texto": "hola hola", "trozos": 2}
    # el trozo va de 0 al medio de la pausa (6,5 s) y la cola, de ahí al final
    assert cortes == [(int(6.5 * M), "ca"), (int(5.5 * M), "ca")]


def test_sin_idioma_o_con_otro_no_hace_nada() -> None:
    f = _final()
    assert not f.seguir("g1", _audio(12), None, _res_pasada(12, (6.0, 7.0)))
    assert not f.seguir("g1", _audio(12), "es", _res_pasada(12, (6.0, 7.0)))
    assert not f.cerrar("g1", _audio(12), "es")
    assert f.esperar("g1", 1) is None


def test_un_trozo_corto_o_una_pausa_corta_no_lanzan_nada() -> None:
    f = _final()
    # la pausa está a 3 s del principio: menos del mínimo (5 s)
    assert not f.seguir("g1", _audio(12), "ca", _res_pasada(12, (3.0, 4.0)))
    # pausa de 0,3 s: no es un sitio donde cortar
    assert not f.seguir("g1", _audio(12), "ca", _res_pasada(12, (6.0, 6.3)))
    # sin pausas
    assert not f.seguir("g1", _audio(12), "ca", _res_pasada(12))


def test_la_pausa_que_sigue_abierta_vale_si_ya_dura_y_corta_cerca_de_su_principio() -> None:
    cortes: list[int] = []
    f = _final(lambda pcm, i: cortes.append(len(pcm)) or "x")
    # silencio desde 7 s hasta el final del audio (7,8 s): 0,8 s, ya vale
    assert f.seguir("g1", _audio(7.8), "ca", _res_pasada(7.8, (7.0, 7.8)))
    f.cerrar("g1", _audio(8), "ca")
    f.esperar("g1", 5)
    assert cortes[0] == int(7.25 * M)
    # solo 0,4 s abierta: puede ser una pausa entre palabras, todavía no
    g = _final()
    assert not g.seguir("g2", _audio(7.4), "ca", _res_pasada(7.4, (7.0, 7.4)))


def test_cada_trozo_repasado_viaja_una_vez_con_la_pasada_en_vivo() -> None:
    """Si no viajara, los fallos del texto en vivo seguirían a la vista hasta parar; si se repitiera,
    pisaría lo que ya se cambió."""
    t = voz.Transcriptor("large-v3", ocioso_s=60, vivo=Vivo())  # type: ignore[arg-type]
    t._m = ModeloTrozo([SegmentoT("hola", 3.0)])
    vistos = []
    for _ in range(100):
        res = _res_pasada(12, (6.0, 7.0))
        t.pasada_vista("g1", _audio(12), "ca", False, res)
        vistos += res.get("repaso", [])
        time.sleep(0.01)
    assert vistos == [{"ini": 0.0, "fin": 6.5, "texto": "hola"}]


def test_no_lanza_otro_trozo_mientras_corre_uno_y_luego_se_pone_al_dia() -> None:
    suelta = threading.Event()
    vistos: list[int] = []

    def texto(pcm: Any, idioma: str) -> str:
        vistos.append(len(pcm))
        suelta.wait(5)
        return "x"

    f = _final(texto)
    assert f.seguir("g1", _audio(12), "ca", _res_pasada(12, (6.0, 7.0)))
    # mientras corre el primero llegan más pausas: no se lanza otro
    assert not f.seguir("g1", _audio(20), "ca", _res_pasada(20, (6.0, 7.0), (12.0, 13.0)))
    suelta.set()
    time.sleep(0.2)
    # libre: el siguiente trozo va del corte anterior (6,5) al último hueco que cabe (12,5)
    assert f.seguir("g1", _audio(20), "ca", _res_pasada(20, (6.0, 7.0), (12.0, 13.0)))
    f.cerrar("g1", _audio(20), "ca")
    assert f.esperar("g1", 5) == {"texto": "x x x", "trozos": 3}
    assert vistos == [int(6.5 * M), int(6.0 * M), int(7.5 * M)]


def test_mucho_rato_sin_pausas_no_deja_todo_el_dictado_para_el_final() -> None:
    """Si nadie calla en 25 s, los trozos dejaban de salir y al parar se perdía el repaso."""
    f = _final(minimo_s=6.0, maximo_s=25.0)
    assert not f.seguir("a", _audio(40), "ca", _res_pasada(40.0))
    assert f.seguir("a", _audio(50), "ca", _res_pasada(50.0, (44.0, 45.0)))
    f.cerrar("a", _audio(60), "ca")
    r = f.esperar("a", 5)
    assert r is not None and r["texto"] == "t44 t15"


def test_sin_trozos_la_cola_es_todo_el_dictado() -> None:
    f = _final()
    f.cerrar("g1", _audio(3), "ca")
    assert f.esperar("g1", 5) == {"texto": "t3", "trozos": 1}


def test_cerrar_es_idempotente_y_ya_no_se_siguen_trozos() -> None:
    n = []
    f = _final(lambda pcm, i: n.append(1) or "x")
    f.cerrar("g1", _audio(3), "ca")
    f.cerrar("g1", _audio(3), "ca")
    assert not f.seguir("g1", _audio(12), "ca", _res_pasada(12, (6.0, 7.0)))
    f.esperar("g1", 5)
    assert len(n) == 1


def test_esperar_sin_pasada_final_o_pasado_el_plazo_o_si_falla_da_none() -> None:
    f = _final()
    assert f.esperar("nunca", 1) is None
    f.seguir("g1", _audio(12), "ca", _res_pasada(12, (6.0, 7.0)))
    assert f.esperar("g1", 1) is None  # no se cerró: no hay cola

    lento = threading.Event()

    def espera(pcm: Any, idioma: str) -> str:
        lento.wait(5)
        return "x"

    g = _final(espera)
    g.cerrar("g2", _audio(3), "ca")
    assert g.esperar("g2", 0.1) is None  # no acabó a tiempo
    lento.set()
    assert g.esperar("g2", 5) == {
        "texto": "x",
        "trozos": 1,
    }  # sigue ahí: la web puede volver a pedirla

    def falla(pcm: Any, idioma: str) -> str:
        raise RuntimeError("sin memoria")

    h = _final(falla)
    h.cerrar("g3", _audio(3), "ca")
    assert h.esperar("g3", 5) is None


def test_el_dictado_se_olvida_al_entregarlo() -> None:
    f = _final()
    f.cerrar("g1", _audio(3), "ca")
    assert f.esperar("g1", 5) is not None
    assert f.esperar("g1", 1) is None


def test_solo_se_guardan_unos_pocos_dictados_y_caducan() -> None:
    t = [0.0]
    f = _final(reloj=lambda: t[0])
    for i in range(voz_final.DICTADOS_MAX + 3):
        t[0] += 1
        f.seguir(f"g{i}", _audio(3), "ca", _res_pasada(3))
    assert len(f._d) == voz_final.DICTADOS_MAX
    assert "g0" not in f._d
    t[0] += voz_final.OCIOSO_S + 1
    f.seguir("nuevo", _audio(3), "ca", _res_pasada(3))
    assert list(f._d) == ["nuevo"]


def test_las_cortas_de_menos_de_un_tercio_de_segundo_no_llaman_al_modelo() -> None:
    llamadas = []
    f = _final(lambda pcm, i: llamadas.append(1) or "x")
    f.cerrar("g1", _audio(0.2), "ca")
    assert f.esperar("g1", 5) == {"texto": "", "trozos": 1}
    assert llamadas == []


# --- el Transcriptor --------------------------------------------------------------------------


class Vivo:
    def __init__(self, oido_gpu: bool = True, cubre_catalan: bool = True) -> None:
        self.oido_gpu = oido_gpu
        self.cubre_catalan = cubre_catalan
        self.preparado = 0

    def preparar(self) -> None:
        self.preparado += 1

    def soltar(self) -> None:
        pass


def test_refina_solo_si_el_oido_de_la_gpu_cubre_el_catalan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANDEJA_VOZ_REFINAR", "ca")
    assert voz.Transcriptor("m", ocioso_s=60).refina == ()  # sin oído: el catalán ya es large-v3
    assert voz.Transcriptor("m", ocioso_s=60, vivo=Vivo(oido_gpu=False)).refina == ()  # type: ignore[arg-type]
    assert voz.Transcriptor("m", ocioso_s=60, vivo=Vivo(cubre_catalan=False)).refina == ()  # type: ignore[arg-type]
    assert voz.Transcriptor("m", ocioso_s=60, vivo=Vivo()).refina == ("ca",)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("", ()),
        ("ca", ("ca",)),
        ("ca,es", ("ca", "es")),
        (" CA , xx ", ("ca",)),
        ("off", ()),
        ("0", ()),
        ("no", ()),
    ],
)
def test_refinar_por_entorno(
    monkeypatch: pytest.MonkeyPatch, valor: str, esperado: tuple[str, ...]
) -> None:
    monkeypatch.setenv("BANDEJA_VOZ_REFINAR", valor)
    assert voz.refinar_idiomas() == esperado


def test_apagada_de_serie_la_pasada_final_no_toca_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BANDEJA_VOZ_REFINAR", raising=False)
    t = voz.Transcriptor("large-v3", ocioso_s=60, vivo=Vivo())  # type: ignore[arg-type]
    assert t.refina == ()
    t._abrir = lambda modelo, opciones: pytest.fail("no debía cargar large-v3")  # type: ignore[method-assign]
    t.preparar()  # el oído de la GPU, y nada más
    t.pasada_vista("g1", _audio(12), "ca", False, _res_pasada(12, (6.0, 7.0)))
    t.pasada_vista("g1", _audio(12), "ca", True)
    assert t.final.esperar("g1", 0.1) is None


def test_preparar_carga_large_v3_por_delante_si_hay_pasada_final(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BANDEJA_VOZ_REFINAR", "ca")
    vivo = Vivo()
    t = voz.Transcriptor("large-v3", ocioso_s=60, vivo=vivo)  # type: ignore[arg-type]
    t._m = None
    cargado = []
    t._abrir = lambda modelo, opciones: cargado.append(modelo) or ModeloFalso([("es", 1.0)])  # type: ignore[method-assign]
    t.preparar()
    assert len(cargado) == 1  # large-v3 ya cargado: al parar no se espera a cargarlo
    assert vivo.preparado == 1


def test_preparar_sin_pasada_final_no_carga_large_v3(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANDEJA_VOZ_REFINAR", "off")
    t = voz.Transcriptor("large-v3", ocioso_s=60, vivo=Vivo())  # type: ignore[arg-type]
    t._abrir = lambda modelo, opciones: pytest.fail("no debía cargar large-v3")  # type: ignore[method-assign]
    t.preparar()


class ModeloTrozo(ModeloFalso):
    def __init__(self, segmentos: list[SegmentoT]) -> None:
        super().__init__([("ca", 1.0)])
        self.segmentos = segmentos
        self.opciones: dict[str, Any] = {}
        self.muestras = 0

    def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[SegmentoT], None]:
        self.opciones, self.muestras = kw, len(pcm)
        return self.segmentos, None


def test_el_trozo_va_a_large_v3_en_catalan_con_las_opciones_de_la_pasada_final() -> None:
    t = voz.Transcriptor("large-v3", ocioso_s=60, vivo=Vivo())  # type: ignore[arg-type]
    t._m = ModeloTrozo(
        [SegmentoT(" L'oficina ", 3.0), SegmentoT("  ", 4.0), SegmentoT("diu.", 6.0)]
    )
    texto = t._texto_cpu(_audio(6), "ca")
    assert texto == "L'oficina diu."  # el texto de los segmentos, sin «L 'oficina»
    o = t._m.opciones
    assert (o["language"], o["beam_size"], o["vad_filter"]) == ("ca", 5, True)
    assert o["temperature"] == (0.0, 0.2, 0.4, 0.6)
    assert o["condition_on_previous_text"] is False
    assert t._m.muestras == 6 * M


def test_el_trozo_descarta_lo_que_no_es_voz_ni_frases_de_video() -> None:
    sin_voz = SegmentoT("Gràcies.", 1.0)
    sin_voz.no_speech_prob = 0.95
    bucle = SegmentoT("no tinc gaire no tinc gaire", 2.0)
    bucle.compression_ratio = 3.0
    t = voz.Transcriptor("large-v3", ocioso_s=60, vivo=Vivo())  # type: ignore[arg-type]
    t._m = ModeloTrozo([sin_voz, bucle, SegmentoT("Bon dia.", 3.0)])
    assert t._texto_cpu(_audio(3), "ca") == "Bon dia."
    t._m = ModeloTrozo([SegmentoT("Subtítulos por la comunidad de Amara.org", 3.0)])
    assert t._texto_cpu(_audio(3), "ca") == ""


def test_pasada_vista_encadena_trozos_y_cola_y_nunca_falla() -> None:
    t = voz.Transcriptor("large-v3", ocioso_s=60, vivo=Vivo())  # type: ignore[arg-type]
    t._m = ModeloTrozo([SegmentoT("hola", 3.0)])
    audio = _audio(12)
    t.pasada_vista("g1", audio, "ca", False, _res_pasada(12, (6.0, 7.0)))
    t.pasada_vista("g1", audio, "ca", True)  # antes de la pasada final
    t.pasada_vista("g1", audio, None, True, {"idioma": "ca", **_res_pasada(12)})  # y después
    assert t.final.esperar("g1", 5) == {"texto": "hola hola", "trozos": 2}
    t.final.seguir = lambda *a: 1 / 0  # type: ignore[method-assign,assignment]
    t.pasada_vista("g2", audio, "ca", False, _res_pasada(12))  # una avería no rompe el dictado


def test_si_la_web_aun_no_sabia_el_idioma_la_cola_sale_con_el_de_la_respuesta() -> None:
    t = voz.Transcriptor("large-v3", ocioso_s=60, vivo=Vivo())  # type: ignore[arg-type]
    t._m = ModeloTrozo([SegmentoT("hola", 3.0)])
    audio = _audio(3)
    t.pasada_vista("g1", audio, None, True)  # sin idioma: nada
    assert t.final.esperar("g1", 0.1) is None
    t.pasada_vista("g1", audio, None, True, {"idioma": "ca", **_res_pasada(3)})
    assert t.final.esperar("g1", 5) == {"texto": "hola", "trozos": 1}


# --- la ruta y las conexiones -----------------------------------------------------------------


class ConPasadaFinal(TranscriptorConVivo):
    refina = ("ca",)

    def __init__(self) -> None:
        super().__init__()
        self.vistas: list[tuple[Any, ...]] = []
        self.final = _final()

    def pasada_vista(
        self, id_: str, audio: Any, idioma: str | None, final: bool, res: Any = None
    ) -> None:
        self.vistas.append((id_, final, res is not None))


def _post_final(c: TestClient, csrf: str, id_: str) -> Any:
    return c.post(f"/api/voz/final?id={id_}", headers={"x-csrf": csrf})


def test_preparar_dice_en_que_idiomas_hay_pasada_final(tmp_path: Path) -> None:
    c = _app(tmp_path, ConPasadaFinal())
    r = c.post("/api/voz/preparar", headers={"x-csrf": _login(c)})
    assert r.json()["refinar"] == ["ca"]
    (tmp_path / "otro").mkdir()
    c2 = _app(tmp_path / "otro", TranscriptorConVivo())
    r2 = c2.post("/api/voz/preparar", headers={"x-csrf": _login(c2)})
    assert r2.json()["refinar"] == []  # sin pasada final: la web no la pide


def test_final_devuelve_el_texto_de_todo_el_dictado(tmp_path: Path) -> None:
    t = ConPasadaFinal()
    c = _app(tmp_path, t)
    csrf = _login(c)
    t.final.cerrar("grabacion-1", _audio(3), "ca")
    r = _post_final(c, csrf, "grabacion-1")
    assert r.status_code == 200
    assert r.json()["texto"] == "t3" and isinstance(r.json()["espera_ms"], int)
    assert _post_final(c, csrf, "grabacion-1").json()["texto"] == ""  # ya entregado


def test_final_sin_nada_que_dar_es_texto_vacio_y_no_un_error(tmp_path: Path) -> None:
    c = _app(tmp_path, TranscriptorConVivo())  # sin `final`
    csrf = _login(c)
    assert _post_final(c, csrf, "grabacion-1").json() == {"texto": ""}
    (tmp_path / "b").mkdir()
    d = _app(tmp_path / "b", ConPasadaFinal())
    csrf_d = _login(d)
    assert _post_final(d, csrf_d, "no-es-un-id!").json() == {"texto": ""}
    assert _post_final(d, csrf_d, "grabacion-9").json()["texto"] == ""


def test_final_pide_sesion_y_csrf(tmp_path: Path) -> None:
    c = _app(tmp_path, ConPasadaFinal())
    assert c.post("/api/voz/final?id=grabacion-1").status_code in (401, 403)
    _login(c)
    assert c.post("/api/voz/final?id=grabacion-1").status_code == 403


def test_cada_pasada_http_avisa_a_la_pasada_final(tmp_path: Path) -> None:
    t = ConPasadaFinal()
    c = _app(tmp_path, t)
    csrf = _login(c)
    assert _parcial(c, csrf, b"uno", "id=grabacion-1&parte=0&desde=0&idioma=ca").status_code == 200
    assert (
        _parcial(c, csrf, b"dos", "id=grabacion-1&parte=1&desde=0&idioma=ca&fin=1").status_code
        == 200
    )
    # la pasada en vivo (después), y en la final: antes (la cola sale a la vez) y después
    assert t.vistas == [
        ("grabacion-1", False, True),
        ("grabacion-1", True, False),
        ("grabacion-1", True, True),
    ]


def test_cada_pasada_por_la_conexion_continua_avisa_a_la_pasada_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(voz_ws, "_hay_libreria", lambda: True)
    t = ConPasadaFinal()
    c = _app(tmp_path, t)
    with _abrir(c, _login(c), "grabacion-2") as s:
        s.send_text(json.dumps({"t": "est", "desde": 0, "gen": 0, "idioma": "ca"}))
        s.send_bytes(b"uno")
        _res(s)
        s.send_text(json.dumps({"t": "fin"}))
        m = _res(s)
        while not m["final"]:
            m = _res(s)
    assert t.vistas[0] == ("grabacion-2", False, True)
    assert ("grabacion-2", True, False) in t.vistas and t.vistas[-1] == ("grabacion-2", True, True)


def test_la_ruta_de_la_web_no_cambia_si_el_transcriptor_no_sabe_de_pasada_final(
    tmp_path: Path,
) -> None:
    t = TranscriptorConVivo()
    c = _app(tmp_path, t)
    csrf = _login(c)
    assert _parcial(c, csrf, b"uno", "id=grabacion-3&parte=0&desde=0&fin=1").status_code == 200
    assert t.finales == [True]


class VivoQueOye(Vivo):
    """Apunta el idioma que le piden y contesta como el oído sin poder fijarlo aún."""

    def __init__(self) -> None:
        super().__init__()
        self.pedidos: list[str | None] = []

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        self.pedidos.append(idioma)
        return {"idioma": idioma or "en", "idioma_fijo": False, "palabras": []}


def test_con_idioma_fijado_el_vivo_no_detecta_ni_hace_caso_a_la_web() -> None:
    oido = VivoQueOye()
    t = voz.Transcriptor("m", ocioso_s=60, vivo=oido)  # type: ignore[arg-type]
    t.idioma = "es"
    res = [t.parcial(b"", 0.0, pedido) for pedido in (None, "en")]
    assert oido.pedidos == ["es", "es"]
    assert all(r["idioma_fijo"] for r in res)  # la web lo da por fijado desde la primera
    t.idioma = None
    assert t.parcial(b"", 0.0, None)["idioma_fijo"] is False and oido.pedidos[-1] is None


@pytest.mark.parametrize(
    ("vivo", "esperado"),
    [
        (Vivo(), ("es", "ca", "en")),
        (Vivo(cubre_catalan=False), ("es", "en")),  # el catalán en vivo ya es large-v3
        (Vivo(oido_gpu=False), ()),
        (None, ()),
    ],
)
def test_repasar_al_parar_enciende_la_pasada_final_donde_cambia_algo(
    monkeypatch: pytest.MonkeyPatch, vivo: Any, esperado: tuple[str, ...]
) -> None:
    monkeypatch.delenv("BANDEJA_VOZ_REFINAR", raising=False)
    t = voz.Transcriptor("m", ocioso_s=60, vivo=vivo)
    assert t.refina == ()  # apagado de serie
    t.repaso = True
    assert t.refina == esperado


@pytest.mark.parametrize("modelo", ["small", "tiny", "large-v3"])
def test_el_repaso_carga_large_v3_sea_cual_sea_el_modelo(
    monkeypatch: pytest.MonkeyPatch, modelo: str
) -> None:
    class Modelo:
        def transcribe(self, pcm: Any, **kw: Any) -> tuple[list[Any], None]:
            return [], None

    cargados: list[str] = []
    monkeypatch.delenv("BANDEJA_VOZ_REFINAR", raising=False)
    t = voz.Transcriptor(modelo, ocioso_s=None, vivo=Vivo())  # type: ignore[arg-type]
    monkeypatch.setattr(t, "_abrir", lambda m, o: cargados.append(m) or Modelo())
    t.preparar()
    assert cargados == []  # apagado, el repaso no carga nada
    t.repaso = True
    t.preparar()
    t._texto_final(_audio(1), "es")
    assert cargados == ["large-v3"]


def test_si_la_deteccion_cambia_de_idioma_se_repite_desde_el_principio() -> None:
    """Un dictado en catalán que al principio parecía español: ese trozo saldría en español."""
    f = _final(lambda pcm, i: f"{i}{len(pcm) // M}", idiomas=("es", "ca"))
    assert f.seguir("g1", _audio(12), "es", _res_pasada(12, (6.0, 7.0)))
    f.cerrar("g1", _audio(14), "ca")
    assert f.esperar("g1", 5) == {"texto": "ca14", "trozos": 1}
