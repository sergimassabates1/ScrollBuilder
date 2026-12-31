"""«3 consultas en el Feed»: lo que cuenta, cuándo suena en el móvil y cuándo se calla."""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import avisos_feed, bandeja, feed_visto, webpush
from bandeja.avisos_feed import Carta
from bandeja.extensiones import Extension, Registro
from bandeja.store import Store
from bandeja.webpush import Push, b64

SRC = Path(__file__).parents[1] / "src" / "bandeja"
MANANA = datetime(2026, 11, 30, 10, 0).astimezone()  # hora del equipo: de día


class Movil:
    """Un móvil suscrito: guarda cada aviso ya legible."""

    def __init__(self, ruta: Path, feed: Any) -> None:
        self.avisos: list[dict[str, Any]] = []
        self.codigo = 201
        self.push = Push(ruta, sub="https://x.test", enviar=lambda *_: self.codigo, feed=feed)
        original = self.push._mandar

        def avisar(aviso: dict[str, Any]) -> dict[str, int]:
            self.avisos.append(aviso)
            return original(aviso)

        self.push._mandar = avisar  # type: ignore[method-assign]
        from cryptography.hazmat.primitives.asymmetric import ec

        punto = webpush._punto(ec.generate_private_key(ec.SECP256R1()).public_key())
        claves = {"p256dh": b64(punto), "auth": b64(b"0" * 16)}
        self.push.suscribir({"endpoint": "https://web.push.apple.com/a", "keys": claves}, MANANA)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


@pytest.fixture
def cartas() -> dict[str, Carta]:
    return {}


@pytest.fixture
def movil(tmp_path: Path, cartas: dict[str, Carta]) -> Movil:
    return Movil(tmp_path / "secretos" / "webpush.json", lambda _s, _a: dict(cartas))


def test_las_claves_son_las_que_reparte_la_web() -> None:
    """Un tipo de carta nuevo que no se añada aquí saldría en el Feed sin avisar ni contar."""
    puro = (SRC / "mazo_web" / "cartas-puro.js").read_text("utf-8")
    fuentes = puro.split("const FUENTES = [")[1].split("];")[0]
    web = set(re.findall(r'\["(\w+)"', fuentes))
    for js in SRC.rglob("*.js"):
        if js.name != "cartas-puro.js":
            web |= set(re.findall(r'fuentes: \[\{ clave: "(\w+)"', js.read_text("utf-8")))
    assert web == set(avisos_feed.CLAVES)


def test_cuenta_las_preguntas_que_faltan_y_lo_de_las_extensiones(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    tres = {"id": "q", "key": "c:q", "title": "Web", "questions": [{}, {}, {}], "bloqueoPc": False}
    monkeypatch.setattr(bandeja, "preguntas_chat", lambda *_a, **_k: [{**tres, "scope": "demo"}])
    extra = {
        "resultados": [{"key": "r:1", "title": "Informe"}, {"title": "sin clave"}],
        "siguientes": [{"key": "sig:1", "nombre": "Tienda"}],
        "parciales": {"q": {"0": "Azul"}},
    }
    registro = Registro([Extension(nombre="x", bandeja=lambda *_a: extra)])
    assert avisos_feed.cartas(store, registro, MANANA, None) == {
        "c:q": Carta("Web", 2),
        "r:1": Carta("Informe"),
        "sig:1": Carta("Tienda"),
    }


def test_un_concepto_ya_construido_ni_cuenta_ni_avisa(store: Store) -> None:
    """La web lo retira al entregarse la tarea con su captura; el móvil contaría uno de más."""
    ahora = datetime.now().astimezone()

    def hora(minutos: int) -> str:
        return (ahora - timedelta(minutes=minutos)).isoformat(timespec="seconds")

    concepto = {"clase": "imagen", "id": "a" * 32, "titulo": "Idea", "origen": "generada"}
    paso = {"type": "tool", "id": "m1", "visual": {**concepto, "para": "mirar"}}
    ultimo = {"id": "r1", "status": "done", "endedAt": hora(50)}
    sesion = {"scope": "demo", "title": "Diseño", "task": "T-1", "lastRun": ultimo}
    store.set("sessions", "s1", sesion, None)
    run = {"session": "s1", "status": "done", "createdAt": hora(55), "endedAt": hora(50)}
    store.set("runs", "r1", {**run, "steps": [paso]}, None)
    tarea = {"scope": "demo", "status": "running", "title": "Portada"}
    store.set("tasks", "T-1", tarea, None)
    fichas = {"b" * 32: {"origen": "captura"}}
    registro = Registro([])
    assert list(avisos_feed.cartas(store, registro, ahora, fichas.get)) == [f"v:{'a' * 32}"]
    assert webpush.urgentes(store, ahora, fichas.get)
    entrega = {"at": hora(10), "done": ["Listo"], "visuales": ["b" * 32]}
    store.set("tasks", "T-1", {**tarea, "status": "done", "deliverable": entrega}, 1)
    assert avisos_feed.cartas(store, registro, ahora, fichas.get) == {}
    assert webpush.urgentes(store, ahora, fichas.get) == {}


def test_avisa_de_lo_nuevo_una_vez_y_con_el_numero(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    cartas["r:viejo"] = Carta("Ya estaba")
    assert movil.push.revisar(store, MANANA) == []  # lo de antes de activar no suena
    cartas["r:1"] = Carta("Informe de ventas", 2)
    un_minuto = MANANA + timedelta(minutes=1)
    assert movil.push.revisar(store, un_minuto) == ["3 consultas en el Feed"]
    (aviso,) = movil.avisos
    assert (aviso["body"], aviso["n"], aviso["mazo"]) == ("Informe de ventas", 3, "")
    assert movil.push.revisar(store, MANANA + timedelta(hours=2)) == []  # nada nuevo


def test_lo_seguido_espera_media_hora_y_no_se_pierde(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    assert movil.push.revisar(store, MANANA + timedelta(minutes=1)) == ["1 consulta en el Feed"]
    assert movil.avisos[-1]["mazo"] == "r:1"  # con una sola, abre esa carta
    cartas["r:2"] = Carta("Dos")
    assert movil.push.revisar(store, MANANA + timedelta(minutes=10)) == []
    assert movil.push.revisar(store, MANANA + timedelta(minutes=32)) == ["2 consultas en el Feed"]
    assert movil.avisos[-1]["body"] == "Dos"


def test_de_noche_calla_y_avisa_por_la_manana(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    noche = MANANA.replace(hour=3) + timedelta(days=1)
    assert movil.push.revisar(store, noche) == []
    assert movil.push.revisar(store, noche.replace(hour=8)) == ["1 consulta en el Feed"]


def test_al_vaciar_el_feed_se_quita_el_aviso(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    movil.push.revisar(store, MANANA + timedelta(minutes=1))
    cartas.clear()
    movil.push.revisar(store, MANANA + timedelta(minutes=2))
    assert (movil.avisos[-1]["mudo"], movil.avisos[-1]["n"]) == (True, 0)
    movil.push.revisar(store, MANANA + timedelta(minutes=4))
    assert len(movil.avisos) == 2  # se quita una sola vez


def test_lo_urgente_no_suena_dos_veces(tmp_path: Path, store: Store) -> None:
    registro = Registro([])
    movil = Movil(
        tmp_path / "secretos" / "webpush.json",
        lambda s, a: avisos_feed.cartas(s, registro, a, None),
    )
    movil.push.revisar(store, MANANA)
    pregunta = {"to": "yo", "text": "¿Publicamos?", "at": "2026-11-30T09:00:00Z"}
    tarea = {"scope": "demo", "title": "Web", "status": "blocked-question", "question": pregunta}
    store.set("tasks", "T-1", tarea, None)
    assert movil.push.revisar(store, MANANA + timedelta(minutes=1)) == ["1 consulta en el Feed"]
    assert movil.push.revisar(store, MANANA + timedelta(hours=1)) == []
    assert [a["n"] for a in movil.avisos] == [1]  # y lleva el número del icono
    store.update("tasks", "T-1", {"status": "done"}, 1)  # se contesta en el ordenador
    movil.push.revisar(store, MANANA + timedelta(hours=2))
    assert movil.avisos[-1]["mudo"] and movil.avisos[-1]["n"] == 0  # el icono vuelve a cero


def test_de_noche_el_numero_no_cambia_hasta_que_no_queda_nada(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas.update({"r:1": Carta("Uno"), "r:2": Carta("Dos")})
    movil.push.revisar(store, MANANA + timedelta(minutes=1))
    noche = MANANA.replace(hour=3) + timedelta(days=1)
    del cartas["r:1"]
    movil.push.revisar(store, noche)
    assert len(movil.avisos) == 1
    cartas.clear()
    movil.push.revisar(store, noche + timedelta(minutes=2))
    assert [a["n"] for a in movil.avisos] == [2, 0]


def test_si_el_envio_falla_lo_reintenta_mas_tarde(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    movil.codigo = 500
    assert movil.push.revisar(store, MANANA + timedelta(minutes=1)) == []
    movil.codigo = 201
    assert movil.push.revisar(store, MANANA + timedelta(minutes=5)) == ["1 consulta en el Feed"]
    assert json.loads(movil.push.ruta.read_text("utf-8"))["feed"]["vistas"] == ["r:1"]


def test_si_no_llega_que_ha_bajado_el_numero_se_reintenta(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    movil.push.revisar(store, MANANA + timedelta(minutes=1))
    cartas.clear()
    movil.codigo = 500
    movil.push.revisar(store, MANANA + timedelta(minutes=2))
    movil.codigo = 201
    movil.push.revisar(store, MANANA + timedelta(minutes=2, seconds=10))
    movil.push.revisar(store, MANANA + timedelta(minutes=4))
    assert [a["n"] for a in movil.avisos] == [1, 0, 0]  # el fallido, el bueno y nada más


def test_tras_un_corte_corto_avisa_en_minutos(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    """Con una espera fija de media hora, 20 segundos sin red callaban el móvil media hora."""
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    movil.codigo = 500
    for s in (60, 70, 80):
        movil.push.revisar(store, MANANA + timedelta(seconds=s))
    movil.codigo = 201
    sonado = [movil.push.revisar(store, MANANA + timedelta(seconds=s)) for s in range(90, 200, 10)]
    assert sonado[0] == [] and ["1 consulta en el Feed"] in sonado


def test_con_el_servicio_caido_no_se_le_machaca(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    movil.codigo = 500
    for s in range(60, 3600, 10):
        movil.push.revisar(store, MANANA + timedelta(seconds=s))
    assert len(movil.avisos) < 20


def test_si_se_contesta_la_que_nombra_el_aviso_cambia_aunque_el_numero_sea_el_mismo(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    movil.push.revisar(store, MANANA + timedelta(minutes=1))
    del cartas["r:1"]
    cartas["r:2"] = Carta("Dos")
    assert movil.push.revisar(store, MANANA + timedelta(minutes=3)) == []
    ultimo = movil.avisos[-1]
    assert (ultimo["body"], ultimo["mazo"], ultimo["mudo"]) == ("Dos", "r:2", True)


def test_una_extension_rota_no_calla_las_preguntas(tmp_path: Path, store: Store) -> None:
    def rota(*_: Any) -> dict[str, Any]:
        raise RuntimeError("fallo de la extensión")

    registro = Registro([Extension(nombre="rota", bandeja=rota)])
    movil = Movil(
        tmp_path / "secretos" / "webpush.json",
        lambda s, a: avisos_feed.cartas(s, registro, a, None),
    )
    movil.push.revisar(store, MANANA)
    pregunta = {"to": "yo", "text": "¿Publicamos?", "at": "2026-11-30T09:00:00Z"}
    tarea = {"scope": "demo", "title": "Web", "status": "blocked-question", "question": pregunta}
    store.set("tasks", "T-1", tarea, None)
    assert movil.push.revisar(store, MANANA + timedelta(minutes=1)) == ["1 consulta en el Feed"]


def test_lee_el_fichero_de_la_version_anterior(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    datos = json.loads(movil.push.ruta.read_text("utf-8"))
    viejo = {"avisadas": ["c:1"], "avisados": {"c:1": "c:1"}, "cerradas": [], "racha": {"n": 1}}
    feed = {"vistas": ["r:1"], "avisadas": ["r:1"], "at": "2026-11-30T08:00:00Z"}
    movil.push.ruta.write_text(json.dumps({**datos, **viejo, "feed": feed}), "utf-8")
    cartas.update({"r:1": Carta("Uno"), "r:2": Carta("Dos")})
    assert movil.push.revisar(store, MANANA) == ["2 consultas en el Feed"]
    assert not viejo.keys() & json.loads(movil.push.ruta.read_text("utf-8")).keys()


def test_si_una_extension_falla_un_momento_lo_ya_visto_no_vuelve_a_sonar(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas.update({"r:1": Carta("Uno"), "r:2": Carta("Dos")})
    movil.push.revisar(store, MANANA + timedelta(minutes=1))
    sana = movil.push.feed

    def rota(*_: Any) -> dict[str, Carta]:
        raise RuntimeError("fallo de la extensión")

    movil.push.feed = rota
    rec = {"title": "Recordatorio: Llamar", "mazo": "r:1"}
    movil.push.extras = lambda *_: [("rec:1", rec)]
    assert movil.push.revisar(store, MANANA + timedelta(minutes=40)) == []
    movil.push.feed = sana
    assert movil.push.revisar(store, MANANA + timedelta(minutes=42)) == []
    assert len(movil.avisos) == 1


def test_solo_cuenta_y_avisa_lo_que_no_ha_visto(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    """Una acción en el PC que ya vio no puede seguir contando cada vez que llega otra cosa."""
    movil.push.revisar(store, MANANA)
    cartas["c:pc"] = Carta("Acción en tu PC")
    movil.push.revisar(store, MANANA + timedelta(minutes=1))
    assert movil.avisos[-1]["n"] == 1
    feed_visto.apuntar(store, ["c:pc"], cartas)
    movil.push.feed_mirado()
    # Al verla, el aviso se quita en todos los dispositivos y el icono se queda sin número.
    assert movil.push.revisar(store, MANANA + timedelta(minutes=1, seconds=10)) == []
    assert (movil.avisos[-1]["n"], movil.avisos[-1]["mudo"]) == (0, True)
    cartas.update({f"r:{i}": Carta(f"Informe {i}") for i in range(3)})
    tarde = MANANA + timedelta(minutes=40)
    assert movil.push.revisar(store, tarde) == ["3 consultas en el Feed"]
    assert movil.avisos[-1]["n"] == 3


def test_lo_que_llega_estando_en_el_feed_no_suena(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Informe")
    feed_visto.apuntar(store, ["r:1"], cartas)
    assert movil.push.revisar(store, MANANA + timedelta(minutes=2)) == []
    assert movil.avisos == []


def test_lo_que_se_va_del_feed_y_vuelve_es_nuevo_otra_vez(store: Store) -> None:
    """Lo apartado con «Más tarde» vuelve con la misma clave: si siguiera visto, no avisaría."""
    assert feed_visto.apuntar(store, ["a", "b", "ajena"], {"a", "b"}) == ["a", "b"]
    assert feed_visto.apuntar(store, [], {"a"}) == ["a"]
    assert feed_visto.leer(store) == ["a"]


@pytest.mark.parametrize("con_movil", [True, False])
def test_lo_aplazado_deja_de_estar_visto_aunque_la_web_no_lo_diga(
    movil: Movil, store: Store, cartas: dict[str, Carta], con_movil: bool
) -> None:
    """La web manda lo visto antes de que el PC sepa del «Más tarde» (espera al «Deshacer»): si solo
    se limpiara entonces, la pregunta volvería a su hora sin sonar ni contar."""
    if not con_movil:
        movil.push.baja("https://web.push.apple.com/a")
    cartas["c:1"] = Carta("Pregunta")
    movil.push.revisar(store, MANANA)
    feed_visto.apuntar(store, ["c:1"], cartas)
    del cartas["c:1"]
    movil.push.revisar(store, MANANA + timedelta(minutes=2))
    assert feed_visto.leer(store) == []
    cartas["c:1"] = Carta("Pregunta")
    suena = movil.push.revisar(store, MANANA + timedelta(hours=1))
    assert suena == (["1 consulta en el Feed"] if con_movil else [])
