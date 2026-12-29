"""«Tienes 3 cosas nuevas en el Feed»: lo que cuenta, cuándo suena en el móvil y cuándo se calla."""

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
        original = self.push.avisar

        def avisar(aviso: dict[str, Any]) -> dict[str, int]:
            self.avisos.append(aviso)
            return original(aviso)

        self.push.avisar = avisar  # type: ignore[method-assign]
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
    assert webpush.avisos_pendientes(store, ahora, fichas.get)
    entrega = {"at": hora(10), "done": ["Listo"], "visuales": ["b" * 32]}
    store.set("tasks", "T-1", {**tarea, "status": "done", "deliverable": entrega}, 1)
    assert avisos_feed.cartas(store, registro, ahora, fichas.get) == {}
    assert webpush.avisos_pendientes(store, ahora, fichas.get) == {}


def test_avisa_de_lo_nuevo_una_vez_y_con_el_numero(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    cartas["r:viejo"] = Carta("Ya estaba")
    assert movil.push.revisar(store, MANANA) == []  # lo de antes de activar no suena
    cartas["r:1"] = Carta("Informe de ventas", 2)
    un_minuto = MANANA + timedelta(minutes=1)
    assert movil.push.revisar(store, un_minuto) == ["Tienes 3 cosas nuevas en el Feed"]
    (aviso,) = movil.avisos
    assert (aviso["body"], aviso["n"], aviso["mazo"]) == ("Informe de ventas", 3, "")
    assert movil.push.revisar(store, MANANA + timedelta(hours=2)) == []  # nada nuevo


def test_lo_seguido_espera_media_hora_y_no_se_pierde(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    assert movil.push.revisar(store, MANANA + timedelta(minutes=1)) == [
        "Tienes 1 cosa nueva en el Feed"
    ]
    assert movil.avisos[-1]["mazo"] == "r:1"  # con una sola, abre esa carta
    cartas["r:2"] = Carta("Dos")
    assert movil.push.revisar(store, MANANA + timedelta(minutes=10)) == []
    assert movil.push.revisar(store, MANANA + timedelta(minutes=32)) == [
        "Tienes 2 cosas nuevas en el Feed"
    ]
    assert movil.avisos[-1]["body"] == "Dos"


def test_de_noche_calla_y_avisa_por_la_manana(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    noche = MANANA.replace(hour=3) + timedelta(days=1)
    assert movil.push.revisar(store, noche) == []
    assert movil.push.revisar(store, noche.replace(hour=8)) == ["Tienes 1 cosa nueva en el Feed"]


def test_al_vaciar_el_feed_se_quita_el_aviso(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    movil.push.revisar(store, MANANA + timedelta(minutes=1))
    cartas.clear()
    movil.push.revisar(store, MANANA + timedelta(minutes=2))
    assert (movil.avisos[-1]["cierra"], movil.avisos[-1]["n"]) == (["r:1"], 0)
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
    assert movil.push.revisar(store, MANANA + timedelta(minutes=1)) == ["Pregunta para ti: Web"]
    assert movil.push.revisar(store, MANANA + timedelta(hours=1)) == []
    assert [a["n"] for a in movil.avisos] == [1]  # y lleva el número del icono
    store.update("tasks", "T-1", {"status": "done"}, 1)  # se contesta en el ordenador
    movil.push.revisar(store, MANANA + timedelta(hours=2))
    assert movil.avisos[-1]["cierra"] and movil.avisos[-1]["n"] == 0  # el icono vuelve a cero


def test_con_muchas_cartas_el_aviso_sigue_mientras_quede_alguna(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas.update({f"r:{i}": Carta("Uno") for i in range(webpush.FEED_CLAVES + 1)})
    movil.push.revisar(store, MANANA + timedelta(minutes=1))
    assert len(movil.avisos[-1]["claves"]) == webpush.FEED_CLAVES
    ultima = list(cartas)[-1]
    for k in list(cartas)[:-1]:
        del cartas[k]
    movil.push.revisar(store, MANANA + timedelta(minutes=2))
    assert len(movil.avisos) == 1
    del cartas[ultima]
    movil.push.revisar(store, MANANA + timedelta(minutes=4))
    assert len(movil.avisos[-1]["cierra"]) == webpush.FEED_CLAVES


def test_si_el_envio_falla_lo_reintenta_mas_tarde(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    movil.push.revisar(store, MANANA)
    cartas["r:1"] = Carta("Uno")
    movil.codigo = 500
    assert movil.push.revisar(store, MANANA + timedelta(minutes=1)) == []
    movil.codigo = 201
    assert movil.push.revisar(store, MANANA + timedelta(minutes=5)) == []  # sin insistir
    assert movil.push.revisar(store, MANANA + timedelta(minutes=40)) == [
        "Tienes 1 cosa nueva en el Feed"
    ]
    assert json.loads(movil.push.ruta.read_text("utf-8"))["feed"]["vistas"] == ["r:1"]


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
    # Al verla, su aviso se cierra en todos los dispositivos y el icono se queda sin número.
    assert movil.push.revisar(store, MANANA + timedelta(minutes=1, seconds=10)) == []
    assert (movil.avisos[-1]["cierra"], movil.avisos[-1]["n"]) == (["c:pc"], 0)
    cartas.update({f"r:{i}": Carta(f"Informe {i}") for i in range(3)})
    tarde = MANANA + timedelta(minutes=40)
    assert movil.push.revisar(store, tarde) == ["Tienes 3 cosas nuevas en el Feed"]
    assert movil.avisos[-1]["n"] == 3
    assert "c:pc" not in movil.avisos[-1]["claves"]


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
    assert suena == (["Tienes 1 cosa nueva en el Feed"] if con_movil else [])


def test_un_recordatorio_cuenta_lo_no_visto_y_se_cierra_al_ver_el_feed(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    cartas["r:vista"] = Carta("Ya vista")
    movil.push.revisar(store, MANANA)
    feed_visto.apuntar(store, ["r:vista"], cartas)
    cartas["rec:1"] = Carta("Llamar al gestor")
    movil.push.extras = lambda _s, _a: [("rec:1@10", {"title": "Llamar", "mazo": "rec:1"})]
    assert movil.push.revisar(store, MANANA + timedelta(minutes=2)) == ["Llamar"]
    assert movil.avisos[-1]["n"] == 1
    feed_visto.apuntar(store, ["rec:1"], cartas)
    movil.push.feed_mirado()
    movil.push.revisar(store, MANANA + timedelta(minutes=3))
    assert movil.avisos[-1]["cierra"] == ["rec:1"]
    # Uno que ya tiene delante no suena.
    movil.push.extras = lambda _s, _a: [("rec:1@11", {"title": "Otra vez", "mazo": "rec:1"})]
    assert movil.push.revisar(store, MANANA + timedelta(minutes=5)) == []


def test_un_aviso_de_algo_que_no_esta_en_el_feed_no_se_cierra_solo(
    movil: Movil, store: Store, cartas: dict[str, Carta]
) -> None:
    cartas["r:vista"] = Carta("Ya vista")
    movil.push.revisar(store, MANANA)
    movil.push.extras = lambda _s, _a: [("x@1", {"title": "De un plugin", "mazo": "x:1"})]
    assert movil.push.revisar(store, MANANA + timedelta(minutes=2)) == ["De un plugin"]
    movil.push.revisar(store, MANANA + timedelta(minutes=4))
    assert not any(a.get("cierra") for a in movil.avisos)


def test_si_no_se_puede_leer_el_feed_un_aviso_de_extension_sale_una_sola_vez(
    movil: Movil, store: Store
) -> None:
    def falla(_s: Store, _a: datetime) -> dict[str, Carta]:
        raise RuntimeError("no se puede leer")

    movil.push.feed = falla
    movil.push.extras = lambda _s, _a: [("rec:1@10", {"title": "Llamar", "mazo": "rec:1"})]
    assert movil.push.revisar_extras(store, MANANA) == ["Llamar"]
    assert movil.push.revisar_extras(store, MANANA + timedelta(seconds=10)) == []
