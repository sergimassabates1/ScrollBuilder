# ruff: noqa: E402
"""Reuniones: el reparto de voces, el texto que se copia, el avance del texto y el flujo entero
con un PC y un Whisper de mentira (el audio y los modelos reales se prueban a mano)."""

import json
from pathlib import Path
from typing import Any, ClassVar

import pytest

np = pytest.importorskip("numpy")  # `bandeja[voz]`: sin él no hay reuniones que probar

from bandeja import reunion
from bandeja.reunion import (
    COLECCION,
    Avance,
    Captura,
    ErrorReunion,
    Reuniones,
    armar_turnos,
    asignar_voces,
    leer_resumen,
    quitar_eco,
    textos,
)
from bandeja.store import Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")


def f(ini: float, fin: float, texto: str, **kw: Any) -> dict[str, Any]:
    return {"ini": ini, "fin": fin, "texto": texto, **kw}


# --- piezas sueltas -------------------------------------------------------------------------------


def test_asigna_a_cada_frase_la_voz_con_la_que_mas_se_solapa() -> None:
    turnos = [(0.0, 5.0, 1), (5.0, 9.0, 0)]  # la voz 1 habla primero: será «p1»
    frases = [f(0.5, 3.0, "hola"), f(4.5, 7.0, "gracias"), f(10.0, 11.0, "adiós")]
    quien = [x["quien"] for x in asignar_voces(frases, turnos)]
    assert quien == ["p1", "p2", "p2"]  # la última, sin solape, va con el turno más cercano


def test_sin_turnos_son_otros() -> None:
    assert asignar_voces([f(0, 1, "x")], [])[0]["quien"] == "otros"


def test_quita_el_eco_del_microfono_pero_no_lo_que_dices_tu() -> None:
    sistema = [f(10, 14, "Entonces el lanzamiento queda para el jueves")]
    mic = [
        f(10.2, 14.1, "entonces el lanzamiento queda para el jueves"),  # eco de los altavoces
        f(10.5, 13.0, "vale, me parece bien"),  # lo dices tú a la vez
        f(20, 22, "perfecto"),
    ]
    assert [x["texto"] for x in quitar_eco(mic, sistema)] == ["vale, me parece bien", "perfecto"]


def test_junta_las_frases_seguidas_de_la_misma_voz() -> None:
    turnos = armar_turnos(
        [
            f(0, 2, "uno", quien="yo"),
            f(3, 5, "dos", quien="yo"),
            f(5.5, 7, "tres", quien="p1"),
            f(30, 31, "cuatro", quien="p1"),  # mucha pausa: otro turno
        ]
    )
    assert [(t["quien"], t["texto"]) for t in turnos] == [
        ("yo", "uno dos"),
        ("p1", "tres"),
        ("p1", "cuatro"),
    ]


def test_texto_para_copiar_con_los_nombres_que_puso_el_usuario() -> None:
    d = {
        "titulo": "Plan del lanzamiento",
        "inicio": "2026-12-07T09:30:00Z",
        "duracion_s": 1500,
        "lineas": [f(0, 2, "Buenos días", quien="p1"), f(65, 70, "Hola", quien="yo")],
        "hablantes": {"yo": "Tú", "p1": "Marta"},
        "resumen": {
            "resumen": "Se fijó el jueves.",
            "puntos": ["Fecha"],
            "acuerdos": ["Ana manda el resumen"],
        },
    }
    t = textos(d)
    assert t["todo"].startswith("# Plan del lanzamiento\n2026-12-07 09:30 · 25 min")
    assert "**Marta** [0:00]: Buenos días" in t["transcripcion"]
    assert "**Tú** [1:05]: Hola" in t["transcripcion"]
    assert "- Fecha" in t["resumen"] and "Transcripción" not in t["resumen"]
    assert "## Resumen" in t["todo"] and "## Transcripción" in t["todo"]


@pytest.mark.parametrize(
    "bruto,ok",
    [
        ('{"titulo":"Plan del lanzamiento","resumen":"x","puntos":["a"],"acuerdos":[]}', True),
        (
            'Aquí está:\n```json\n{"titulo":"Plan","resumen":"x","puntos":[],"acuerdos":[]}\n```',
            True,
        ),
        ("no es json", False),
        ("{}", False),
        (None, False),
    ],
)
def test_lee_el_json_de_haiku(bruto: str | None, ok: bool) -> None:
    assert (leer_resumen(bruto) is not None) is ok


# --- un PC de mentira -----------------------------------------------------------------------------


class CapturaFalsa:
    """Dos pistas de 10 s ya grabadas; lo que se «oye» es ruido constante."""

    SEGUNDOS = 10

    def __init__(self, carpeta: Path, pistas: dict[str, str | None]) -> None:
        self.carpeta = carpeta
        self.pistas = {p: n for p, n in pistas.items() if n}
        self.parada = False

    def empezar(self) -> None:
        self.carpeta.mkdir(parents=True, exist_ok=True)

    def vivas(self) -> bool:
        return not self.parada

    def pids(self) -> list[int]:
        return []

    def parar(self) -> None:
        self.parada = True

    def muestras(self, pista: str) -> int:
        return self.SEGUNDOS * reunion.MUESTREO

    def leer(self, pista: str, ini: int, fin: int) -> Any:
        valor = 0.1 if pista == "mic" else 0.2  # así el Whisper falso sabe de qué pista es
        return np.full(max(0, min(fin, self.muestras(pista)) - ini), valor, np.float32)

    def nivel(self, pista: str) -> float:
        return 0.5


class WhisperFalso:
    """Una frase por pista (entre el segundo 1 y el 4 de la primera pasada entera); lo que
    queda después es silencio, como si ya estuviera dicho todo."""

    TEXTOS: ClassVar[dict[float, str]] = {
        0.1: "esta frase la digo yo sobre el calendario y los avisos del móvil",
        0.2: "y esta la dice otra persona sobre el lanzamiento del jueves próximo",
    }

    def preparar(self) -> None:
        pass

    def segmentos(self, pcm: Any, idioma: str | None = None) -> tuple[list[dict[str, Any]], str]:
        if len(pcm) < 10 * reunion.MUESTREO:
            return [], "es"
        return [f(1.0, 4.0, self.TEXTOS[round(float(pcm[0]), 1)])], "es"


class VocesFalsas:
    def __init__(self, listo: bool = True) -> None:
        self._listo = listo

    def estado(self) -> str:
        return "lista" if self._listo else "no_disponible"

    def listo(self) -> bool:
        return self._listo

    def preparar(self) -> None:
        pass

    def esperar(self, segundos: float) -> bool:
        return self._listo

    def turnos(self, pcm: Any) -> list[tuple[float, float, int]]:
        return [(0.0, 5.0, 0), (5.0, 10.0, 1)]


@pytest.fixture
def pc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reunion, "Captura", CapturaFalsa)
    monkeypatch.setattr(reunion, "captura_posible", lambda: True)
    monkeypatch.setattr(reunion, "dispositivos", lambda: {"sistema": "salida", "mic": "entrada"})
    monkeypatch.setenv(
        "FAKE_CLAUDE_RESULTADO",
        json.dumps(
            {
                "titulo": "Plan del lanzamiento de diciembre",
                "resumen": "Se habló del lanzamiento.",
                "puntos": ["Fecha", "Pruebas"],
                "acuerdos": ["Ana manda el resumen"],
            }
        ),
    )


def servicio(tmp_path: Path, voces: Any = None, whisper: Any = "bien") -> Reuniones:
    w = WhisperFalso() if whisper == "bien" else whisper
    return Reuniones(
        Store(tmp_path / "t.db"), tmp_path, lambda: w, FAKE, voces=voces or VocesFalsas()
    )


def test_avance_no_pierde_ni_repite_lo_que_queda_cortado(tmp_path: Path) -> None:
    class Corta(WhisperFalso):
        def segmentos(
            self, pcm: Any, idioma: str | None = None
        ) -> tuple[list[dict[str, Any]], str]:
            fin = len(pcm) / reunion.MUESTREO
            return [f(0.5, 3.0, "primera"), f(fin - 0.5, fin, "última, cortada")], "es"

    c = CapturaFalsa(tmp_path, {"mic": "m"})
    a = Avance(c, Corta(), "auto")
    nuevas, _ = a.avanzar()
    assert [x["texto"] for x in nuevas] == ["primera"]  # la que acaba pegada al final espera
    assert a.cursores["mic"] == int((10 - 0.5) * reunion.MUESTREO)
    nuevas, _ = a.avanzar(final=True)
    assert [x["texto"] for x in nuevas] == ["última, cortada"]  # «primera» ya estaba fijada
    assert a.termino()


# --- el servicio ----------------------------------------------------------------------------------


@pytest.mark.usefixtures("pc")
def test_una_reunion_online_de_principio_a_fin(tmp_path: Path) -> None:
    s = servicio(tmp_path)
    estado = s.iniciar("remota", "es")
    id = estado["activa"]["id"]
    assert estado["activa"]["niveles"] == {"sistema": 0.5, "mic": 0.5}
    s.parar()
    s.esperar()
    assert s.curso is None and s.estado()["activa"] is None

    r = s.ver(id)
    assert r["estado"] == "lista"
    assert r["titulo"] == "Plan del lanzamiento de diciembre"  # el de Haiku, no el de la fecha
    assert r["resumen"]["puntos"] == ["Fecha", "Pruebas"]
    assert {x["quien"] for x in r["lineas"]} == {"yo", "p1"}  # tú, y la voz de la pista del PC
    assert r["hablantes"] == {"yo": "Tú", "p1": "Persona 1"}
    assert "## Transcripción" in r["texto"]["todo"] and "Persona 1" in r["texto"]["todo"]
    assert not (tmp_path / "reuniones" / id).exists()  # el audio no se queda
    assert s.listar()[0]["id"] == id


@pytest.mark.usefixtures("pc")
def test_en_persona_separa_las_voces_del_microfono(tmp_path: Path) -> None:
    s = servicio(tmp_path)
    id = s.iniciar("presencial")["activa"]["id"]
    s.parar()
    s.esperar()
    r = s.ver(id)
    assert {x["quien"] for x in r["lineas"]} == {"p1"}
    assert r["pistas"] == ["mic"]


@pytest.mark.usefixtures("pc")
def test_sin_modelos_de_voces_la_pista_del_pc_queda_como_otros(tmp_path: Path) -> None:
    s = servicio(tmp_path, voces=VocesFalsas(listo=False))
    id = s.iniciar()["activa"]["id"]
    s.parar()
    s.esperar()
    assert {x["quien"] for x in s.ver(id)["lineas"]} == {"yo", "otros"}


@pytest.mark.usefixtures("pc")
def test_si_haiku_falla_queda_el_titulo_de_fecha_y_la_reunion_se_guarda(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "1")
    s = servicio(tmp_path)
    id = s.iniciar()["activa"]["id"]
    s.parar()
    s.esperar()
    r = s.ver(id)
    assert r["estado"] == "lista" and r["titulo"].startswith("Reunión ")
    assert r["lineas"]


@pytest.mark.usefixtures("pc")
def test_renombrar_titulo_y_voces_y_no_se_pisan_con_haiku(tmp_path: Path) -> None:
    s = servicio(tmp_path)
    id = s.iniciar()["activa"]["id"]
    s.parar()
    s.esperar()
    s.renombrar(id, "Mi título", {"p1": "Marta", "zz": "no existe"})
    r = s.ver(id)
    assert r["titulo"] == "Mi título" and r["hablantes"]["p1"] == "Marta"
    assert "zz" not in r["hablantes"]
    assert "**Marta**" in r["texto"]["transcripcion"]
    s.regenerar_resumen(id)  # rehacer el resumen no toca un título puesto a mano
    assert s.ver(id)["titulo"] == "Mi título"
    with pytest.raises(ValueError):
        s.renombrar(id, "   ", None)


@pytest.mark.usefixtures("pc")
def test_solo_una_reunion_a_la_vez_y_hace_falta_el_whisper_local(tmp_path: Path) -> None:
    s = servicio(tmp_path)
    s.iniciar()
    with pytest.raises(ErrorReunion) as e:
        s.iniciar()
    assert e.value.status == 409
    s.parar()
    s.esperar()
    sin_whisper = servicio(tmp_path / "otro", whisper=object())
    with pytest.raises(ErrorReunion) as e2:
        sin_whisper.iniciar()
    assert e2.value.status == 428


@pytest.mark.usefixtures("pc")
def test_borrar_quita_la_reunion_y_no_deja_borrar_la_que_graba(tmp_path: Path) -> None:
    s = servicio(tmp_path)
    id = s.iniciar()["activa"]["id"]
    with pytest.raises(ValueError):
        s.borrar(id)
    s.parar()
    s.esperar()
    s.borrar(id)
    assert s.listar() == []
    with pytest.raises(KeyError):
        s.ver(id)
    with pytest.raises(KeyError):
        s.ver("../../etc")  # el id es de la forma r-<12 hex>: nada de rutas


@pytest.mark.usefixtures("pc")
def test_recuperar_termina_una_reunion_que_se_quedo_a_medias(tmp_path: Path) -> None:
    s = servicio(tmp_path)
    s.store.set(
        COLECCION,
        "r-0123456789ab",
        {
            "titulo": "Reunión 07/12/2026 09:00",
            "estado": "grabando",
            "inicio": "2026-12-07T08:00:00Z",
            "modo": "remota",
            "idioma": "es",
            "pistas": ["mic", "sistema"],
            "pids": [],
            "pendientes": [],
            "cursores": {},
        },
        None,
    )
    assert s.recuperar() == ["r-0123456789ab"]
    for _ in range(100):
        d = s.store.get(COLECCION, "r-0123456789ab")
        assert d is not None
        if d["data"]["estado"] != "grabando" and d["data"]["estado"] != "procesando":
            break
        import time

        time.sleep(0.1)
    assert d["data"]["estado"] == "lista"
    assert d["data"]["lineas"]


# --- la API ---------------------------------------------------------------------------------------


def _cliente(tmp_path: Path) -> tuple[Any, str]:
    from starlette.testclient import TestClient

    from bandeja.app import crear_app
    from bandeja.auth import Auth, crear_usuario
    from bandeja.config import Config
    from bandeja.extensiones import Registro
    from bandeja.reunion_ext import extension

    class Runner:
        claude_bin = FAKE

        def new_session(self, *a: Any, **k: Any) -> str:
            return "s1"

    crear_usuario(tmp_path / "auth.json", "ana", "una-contraseña-larga")
    cfg = Config(hosts=["testserver"], data_dir=tmp_path)
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    app = crear_app(
        Store(tmp_path / "t.db"),
        Runner(),  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=web,
        usuario="ana",
        registro=Registro([extension(cfg)]),
        transcriptor=WhisperFalso(),  # type: ignore[arg-type]
    )
    c = TestClient(app, base_url="https://testserver")
    csrf = c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"}).json()
    return c, str(csrf["csrf"])


@pytest.mark.usefixtures("pc")
def test_api_de_reuniones(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path)
    h = {"x-csrf": csrf}
    assert any(v["id"] == "reunion" for v in c.get("/api/yo").json()["vistas"])
    assert c.get("/api/reunion/estado").json()["activa"] is None
    assert (
        c.post(
            "/api/reunion/iniciar", json={"modo": "remota"}, headers={"x-csrf": "mal"}
        ).status_code
        == 403
    )
    assert c.post("/api/reunion/iniciar", json={"modo": "otro"}, headers=h).status_code == 400

    id = c.post("/api/reunion/iniciar", json={"modo": "remota", "idioma": "es"}, headers=h).json()[
        "activa"
    ]["id"]
    assert c.post("/api/reunion/iniciar", json={}, headers=h).status_code == 409
    c.post("/api/reunion/parar", json={}, headers=h)
    for _ in range(100):
        if c.get("/api/reunion/estado").json()["activa"] is None:
            break
        __import__("time").sleep(0.1)

    lista = c.get("/api/reuniones").json()
    assert [r["id"] for r in lista] == [id] and lista[0]["estado"] == "lista"
    r = c.get(f"/api/reuniones/{id}").json()
    assert r["titulo"] == "Plan del lanzamiento de diciembre" and "todo" in r["texto"]
    r = c.patch(f"/api/reuniones/{id}", json={"titulo": "Otro"}, headers=h).json()
    assert r["titulo"] == "Otro"
    assert c.get("/api/reuniones/r-ffffffffffff").status_code == 404
    assert c.delete(f"/api/reuniones/{id}", headers=h).status_code == 200
    assert c.get("/api/reuniones").json() == []


def test_las_voces_se_numeran_seguidas_aunque_el_modelo_vea_mas_de_las_que_hablan() -> None:
    turnos = [(0.0, 3.0, 0), (3.0, 4.0, 1), (4.0, 8.0, 2)]  # la voz 1 es un ruido sin frases
    frases = [f(0.5, 2.5, "hola"), f(4.5, 7.0, "gracias")]
    assert [x["quien"] for x in asignar_voces(frases, turnos)] == ["p1", "p2"]


@pytest.mark.usefixtures("pc")
def test_si_algo_falla_la_captura_se_corta_y_la_reunion_queda_en_error(tmp_path: Path) -> None:
    class Rota(WhisperFalso):
        def segmentos(
            self, pcm: Any, idioma: str | None = None
        ) -> tuple[list[dict[str, Any]], str]:
            raise RuntimeError("Whisper no carga")

    cortada: list[bool] = []
    original = CapturaFalsa.parar

    def parar(self: CapturaFalsa) -> None:
        cortada.append(True)
        original(self)

    s = servicio(tmp_path, whisper=Rota())
    from unittest import mock

    with mock.patch.object(CapturaFalsa, "parar", parar):
        id = s.iniciar()["activa"]["id"]
        s.esperar()
    assert cortada  # los `pw-record` no se quedan grabando
    r = s.ver(id)
    assert r["estado"] == "error" and "Whisper no carga" in r["error"]
    assert s.curso is None


# --- grabar con el micrófono del navegador (un móvil) ----------------------------------------------


def _pcm(segundos: float, valor: int = 3000) -> bytes:
    return np.full(int(segundos * reunion.MUESTREO), valor, "<i2").tobytes()


def test_un_trozo_repetido_no_se_escribe_dos_veces_y_uno_adelantado_se_rechaza(
    tmp_path: Path,
) -> None:
    c = reunion.CapturaRemota(tmp_path / "r")
    c.empezar()
    assert c.anadir(0, _pcm(1)) == 16_000
    assert c.anadir(8_000, _pcm(1, 5000)) == 24_000  # la primera mitad ya estaba
    assert c.leer("mic", 15_999, 16_001).tolist() == pytest.approx([0.0916, 0.1526], abs=1e-3)
    with pytest.raises(reunion.ErrorReunion) as e:
        c.anadir(30_000, _pcm(1))
    assert e.value.status == 409 and e.value.datos == {"total": 24_000}
    # Tras un reinicio se lee con la captura normal, como una del PC.
    assert Captura(tmp_path / "r", {"mic": "x"}).muestras("mic") == 24_000
    c.parar()
    with pytest.raises(reunion.ErrorReunion) as e:
        c.anadir(24_000, _pcm(1))
    assert e.value.status == 410


def test_si_el_movil_deja_de_mandar_audio_la_reunion_se_cierra_sola(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = reunion.CapturaRemota(tmp_path / "r")
    c.empezar()
    assert c.vivas()
    monkeypatch.setattr(reunion, "SIN_AUDIO_MAX_S", 0.0)
    assert not c.vivas()


@pytest.mark.usefixtures("pc")
def test_api_grabar_con_el_movil_sin_pipewire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reunion, "captura_posible", lambda: False)
    monkeypatch.setattr(WhisperFalso, "TEXTOS", {0.1: WhisperFalso.TEXTOS[0.1]})
    monkeypatch.setattr(reunion.Voces, "instalado", staticmethod(lambda: False))
    c, csrf = _cliente(tmp_path)
    h = {"x-csrf": csrf}
    assert c.post("/api/reunion/iniciar", json={"modo": "remota"}, headers=h).status_code == 501
    a = c.post("/api/reunion/iniciar", json={"modo": "movil"}, headers=h).json()["activa"]
    ruta = f"/api/reunion/audio?id={a['id']}&desde="
    assert c.post(ruta + "0", content=_pcm(1), headers={"x-csrf": "mal"}).status_code == 403
    assert c.post(ruta + "x", content=_pcm(1), headers=h).status_code == 400
    otra = "/api/reunion/audio?id=r-ffffffffffff&desde=0"
    assert c.post(otra, content=_pcm(1), headers=h).status_code == 410
    grande = b"0" * (reunion.TROZO_MAX + 1)
    assert c.post(ruta + "0", content=grande, headers=h).status_code == 413
    assert c.post(ruta + "0", content=_pcm(10, 3277), headers=h).json() == {"total": 160_000}
    r = c.post(ruta + "999999", content=_pcm(1), headers=h)
    assert r.status_code == 409 and r.json()["total"] == 160_000
    assert c.get("/api/reunion/estado").json()["activa"]["sin_audio_s"] < 5
    c.post("/api/reunion/parar", json={}, headers=h)
    for _ in range(100):
        if c.get("/api/reunion/estado").json()["activa"] is None:
            break
        __import__("time").sleep(0.1)
    d = c.get(f"/api/reuniones/{a['id']}").json()
    assert d["estado"] == "lista" and d["modo"] == "movil" and d["duracion_s"] == 10
    assert [x["quien"] for x in d["lineas"]] == ["sala"]


@pytest.mark.usefixtures("pc")
def test_un_reinicio_no_corta_la_grabacion_del_movil(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(WhisperFalso, "TEXTOS", {0.1: WhisperFalso.TEXTOS[0.1]})
    monkeypatch.setattr(reunion.Voces, "instalado", staticmethod(lambda: False))
    id = "r-0123456789ab"
    s = servicio(tmp_path)
    previa = reunion.CapturaRemota(s.carpeta / id)
    previa.empezar()
    previa.anadir(0, _pcm(10, 3277))
    with previa.ruta("mic").open("ab") as f:
        f.write(b"x")  # media muestra: el servidor cayó escribiendo
    doc = {"titulo": "R", "estado": "grabando", "modo": "movil", "idioma": "es", "pistas": ["mic"]}
    s.store.set(
        COLECCION, id, {**doc, "inicio": reunion._iso(reunion.datetime.now(reunion.UTC))}, None
    )
    assert s.recuperar() == [id]
    activa = s.estado()["activa"]
    assert activa is not None and activa["id"] == id
    assert s.audio(id, 160_000, _pcm(2, 3277)) == {"total": 192_000}
    with pytest.raises(reunion.ErrorReunion):  # el reintento de otra no corta esta
        s.parar("r-ffffffffffff")
    s.parar(id)
    s.esperar()
    d = s.ver(id)
    assert d["estado"] == "lista" and d["duracion_s"] == 12 and d["lineas"]


def test_al_llegar_al_tope_se_corta_lo_escrito_y_se_rechaza_el_resto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reunion, "DURACION_MAX_S", 2)
    c = reunion.CapturaRemota(tmp_path / "r")
    c.empezar()
    assert c.anadir(0, _pcm(3)) == 32_000 == c.muestras("mic")
    with pytest.raises(reunion.ErrorReunion) as e:
        c.anadir(32_000, _pcm(1))
    assert e.value.status == 410
