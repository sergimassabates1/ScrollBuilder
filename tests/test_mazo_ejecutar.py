"""El Ejecutor del Mazo: aplica por voz lo que se decide sobre una carta.

Lo genérico (responder, posponer, descartar, deshacer, YaRespondida) con las preguntas del núcleo y
el registro de clases de carta de las extensiones (`registrar_accion`) con tipos de mentira."""

import asyncio
import functools
import subprocess
import sys
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import mazo_ejecutar, mazo_voz
from bandeja.mazo_ejecutar import (
    Ejecutor,
    Hecho,
    YaRespondida,
    hecho_descartada,
    registrar_accion,
)
from bandeja.mazo_voz import Carta
from bandeja.store import Store
from bandeja.volcado import importar

FIX = Path(__file__).parent / "fixtures" / "tablero_min"
AHORA = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
PREGUNTA = [
    {
        "question": "¿Qué precio?",
        "header": "Precio",
        "multiSelect": False,
        "options": [
            {"label": "9 €/mes (Recomendada)", "description": "Más altas, menos margen."},
            {"label": "12 €/mes", "description": "Equilibrio entre altas y margen."},
        ],
    }
]


def asincrono(prueba: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    """Corre una prueba `async` (el paquete no usa pytest-asyncio)."""

    @functools.wraps(prueba)
    def envuelta(*args: Any, **kw: Any) -> None:
        asyncio.run(prueba(*args, **kw))

    return envuelta


class RunnerFalso:
    """Apunta lo que se le manda y deja el run con su `respondeA`, como el verdadero."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.llamadas: list[dict[str, Any]] = []

    def new_session(self, scope: str, titulo: str, tarea: str, owner: str) -> str:
        sid = f"s-{tarea}"
        self.store.set("sessions", sid, {"scope": scope, "title": titulo, "started": True}, None)
        return sid

    async def start(self, sid: str, texto: str, **kw: Any) -> str:
        rid = f"run-{len(self.llamadas)}"
        self.llamadas.append({"sid": sid, "texto": texto, **kw})
        datos = {"session": sid, "status": "done", "steps": []}
        if kw.get("responde_a"):
            datos["respondeA"] = kw["responde_a"]
        self.store.set("runs", rid, datos, None)
        return rid


def _chat(store: Store, sid: str, tool: str) -> None:
    at = "2026-11-29T09:00:00Z"
    store.set("sessions", sid, {"scope": "proy-a", "title": "Charla", "createdAt": at}, None)
    paso = {"id": tool, "pregunta": PREGUNTA}
    store.set("runs", f"run-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"run-{sid}", "tool": tool, "at": at}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


def _carta_de(store: Store, tipo: str) -> Carta:
    return next(c for c in mazo_voz.cartas(store, AHORA) if c.tipo == tipo)


def _suelta(tipo: str, key: str = "x:1", **crudo: Any) -> Carta:
    """Una carta de una clase que no es del núcleo (la trae una extensión)."""
    t = mazo_voz.tarjeta_simple(
        key=key,
        titulo=f"Carta de {tipo}",
        tipo=tipo,
        clave=tipo,
        proyecto="proy-a",
        prioridad="Sin prisa",
    )
    return Carta(t, tipo, {"id": key, "version": 1, **crudo}, resoluble=False)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    importar(s, FIX)
    return s


@pytest.fixture
def runner(store: Store) -> RunnerFalso:
    return RunnerFalso(store)


@pytest.fixture
def ej(store: Store, runner: RunnerFalso) -> Ejecutor:
    return Ejecutor(store, runner, ahora=lambda: AHORA, owner_de=lambda scope: f"jefe-{scope}")


@pytest.fixture(autouse=True)
def _registro_limpio(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lo que un test registra no pasa al siguiente."""
    monkeypatch.setattr(mazo_ejecutar, "_ACCIONES", {})


# --- responder ----------------------------------------------------------------------------------


@asincrono
async def test_responder_una_pregunta_de_tarea_la_contesta_y_no_se_deshace(
    ej: Ejecutor, store: Store, runner: RunnerFalso
) -> None:
    carta = _carta_de(store, "pregunta")
    hecho = await ej.resolver(carta, 0)
    assert hecho.texto.startswith("Respondida «") and hecho.deshacer is None
    assert hecho.key == carta.tarjeta.key
    doc = store.get("tasks", carta.crudo["id"])
    assert doc is not None and doc["data"]["status"] == "running"
    assert doc["data"]["question"]["answer"]
    assert len(runner.llamadas) == 1


@asincrono
async def test_una_opcion_fuera_de_rango_no_responde_nada(
    ej: Ejecutor, store: Store, runner: RunnerFalso
) -> None:
    with pytest.raises(ValueError, match="fuera de rango"):
        await ej.resolver(_carta_de(store, "pregunta"), 99)
    assert runner.llamadas == []


@asincrono
async def test_responder_con_palabras_recorta_y_exige_texto(
    ej: Ejecutor, store: Store, runner: RunnerFalso
) -> None:
    carta = _carta_de(store, "pregunta")
    with pytest.raises(ValueError, match="falta la respuesta"):
        await ej.responder_texto(carta, "   ")
    hecho = await ej.responder_texto(carta, "x " * 600)
    assert hecho.texto.startswith("Respondida con tus palabras")
    doc = store.get("tasks", carta.crudo["id"])
    assert doc is not None
    assert len(doc["data"]["question"]["answer"]) <= mazo_ejecutar.TEXTO_RESPUESTA_MAX


@asincrono
async def test_responder_una_pregunta_de_conversacion_y_la_segunda_vez_ya_esta_respondida(
    ej: Ejecutor, store: Store, runner: RunnerFalso
) -> None:
    _chat(store, "s1", "tool-1")
    carta = _carta_de(store, "chat")
    hecho = await ej.resolver(carta, 1)
    assert "12 €/mes" in hecho.texto
    (llamada,) = runner.llamadas
    assert llamada["responde_a"] == "tool-1"
    assert llamada["respuestas"][0]["elegidas"] == ["12 €/mes"]
    with pytest.raises(YaRespondida):
        await ej.resolver(carta, 0)
    with pytest.raises(YaRespondida):
        await ej.responder_texto(carta, "otra cosa")
    with pytest.raises(YaRespondida):
        await ej.devolver_chat(carta)


@asincrono
async def test_descartar_la_pregunta_de_una_conversacion_le_contesta_que_ya_no_aplica(
    ej: Ejecutor, store: Store, runner: RunnerFalso
) -> None:
    _chat(store, "s1", "tool-1")
    hecho = await ej.devolver_chat(_carta_de(store, "chat"))
    assert hecho.texto.startswith("Descartada: ") and hecho.deshacer is None
    (llamada,) = runner.llamadas
    assert llamada["responde_a"] == "tool-1" and llamada["respuestas"] == []


@asincrono
async def test_tu_decides_solo_vale_en_una_pregunta_de_tarea(ej: Ejecutor, store: Store) -> None:
    _chat(store, "s1", "tool-1")
    with pytest.raises(ValueError, match="solo vale en una pregunta de tarea"):
        await ej.tu_decides(_carta_de(store, "chat"))
    hecho = await ej.tu_decides(_carta_de(store, "pregunta"))
    assert hecho.texto.startswith("Lo decide el equipo")


# --- posponer, descartar y deshacer -------------------------------------------------------------


@asincrono
async def test_posponer_una_pregunta_de_tarea_y_deshacerlo(ej: Ejecutor, store: Store) -> None:
    carta = _carta_de(store, "pregunta")
    hecho = ej.posponer(carta)
    tarea = carta.crudo["id"]
    doc = store.get("tasks", tarea)
    assert doc is not None
    hasta = AHORA + timedelta(hours=mazo_ejecutar.POSPUESTA_H)
    assert doc["data"]["snoozeUntil"] == hasta.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert hecho.deshacer is not None and hecho.deshacer["url"] == f"/api/tareas/{tarea}/posponer"
    assert ej.aplicar_deshacer(hecho.deshacer) is True
    doc = store.get("tasks", tarea)
    assert doc is not None and doc["data"]["snoozeUntil"] == "2026-11-30T12:00:00Z"


def test_posponer_con_fecha_dice_para_cuando(ej: Ejecutor, store: Store) -> None:
    hasta = AHORA + timedelta(days=3)
    hecho = ej.posponer(_carta_de(store, "pregunta"), hasta, "el jueves")
    assert hecho.texto.startswith("Pospuesta para el jueves: ")


def test_posponer_una_carta_suelta_se_aparta_y_se_restaura(ej: Ejecutor, store: Store) -> None:
    carta = _suelta("nota", "n:1")
    hecho = ej.posponer(carta)
    assert hecho.deshacer == {"url": "/api/mazo/restaurar", "body": {"key": "n:1"}}
    assert store.get("mazo", "n:1") is not None
    assert ej.aplicar_deshacer(hecho.deshacer) is True
    assert ej.aplicar_deshacer(hecho.deshacer) is False  # ya estaba restaurada


@asincrono
async def test_descartar_una_pregunta_de_tarea_no_se_deshace_y_pide_confirmacion(
    ej: Ejecutor, store: Store
) -> None:
    carta = _carta_de(store, "pregunta")
    hecho = await ej.descartar(carta)
    assert hecho.texto.startswith("Descartada: ") and hecho.deshacer is None
    doc = store.get("tasks", carta.crudo["id"])
    assert doc is not None and doc["data"]["lastAction"]["summary"].startswith("Descartada")
    assert Ejecutor.requiere_confirmacion("descartar", carta) is True
    assert Ejecutor.requiere_confirmacion("posponer", carta) is False


@asincrono
async def test_descartar_una_carta_suelta_se_puede_restaurar(ej: Ejecutor) -> None:
    carta = _suelta("nota", "n:2")
    hecho = await ej.descartar(carta)
    assert hecho.deshacer == {"url": "/api/mazo/restaurar", "body": {"key": "n:2"}}
    assert ej.aplicar_deshacer(hecho.deshacer) is True


def test_lo_que_la_voz_no_contesta_se_descarta_solo_con_un_si() -> None:
    assert Ejecutor.requiere_confirmacion("descartar", _suelta("nota")) is True
    suelta_resoluble = Carta(_suelta("nota").tarjeta, "nota", {}, resoluble=True)
    assert Ejecutor.requiere_confirmacion("descartar", suelta_resoluble) is False


@asincrono
async def test_descartar_una_imagen_se_registra_una_vez(ej: Ejecutor, store: Store) -> None:
    carta = _suelta("imagen", "i:1", session="s1", titulo="Concepto")
    hecho = await ej.descartar(carta)
    assert hecho.deshacer is None
    veredicto = store.get("veredictos", "i:1")
    assert veredicto is not None and veredicto["data"]["tipo"] == "descartar"
    with pytest.raises(YaRespondida):
        await ej.descartar(carta)
    with pytest.raises(ValueError, match="no tiene conversación"):
        await ej.descartar(_suelta("imagen", "i:2"))


def test_deshacer_nada_o_algo_desconocido(ej: Ejecutor, store: Store) -> None:
    assert ej.aplicar_deshacer(None) is False
    with pytest.raises(ValueError, match="no sé deshacer"):
        ej.aplicar_deshacer({"url": "/api/otra/cosa", "body": {}})
    assert ej.aplicar_deshacer({"url": "/api/tareas/NO-EXISTE/posponer", "body": {}}) is False


def test_deshacer_un_descarte_y_un_posponer_del_mazo(ej: Ejecutor, store: Store) -> None:
    assert ej.aplicar_deshacer({"url": "/api/mazo/descartar", "body": {"key": "n:3"}}) is True
    assert store.get("mazo", "n:3") is not None
    orden = {"url": "/api/mazo/posponer", "body": {"key": "n:4", "hasta": "2026-12-01T09:00:00Z"}}
    assert ej.aplicar_deshacer(orden) is True


# --- el registro de clases de carta de las extensiones -----------------------------------------


@asincrono
async def test_un_tipo_registrado_descarta_con_su_propia_accion(ej: Ejecutor) -> None:
    vistas: list[str] = []

    def descartar(e: Ejecutor, carta: Carta) -> Hecho:
        assert e is ej
        vistas.append(carta.crudo["id"])
        return hecho_descartada(carta)

    registrar_accion("nota", descartar=descartar)
    hecho = await ej.descartar(_suelta("nota", "n:1"))
    assert vistas == ["n:1"] and hecho.deshacer is None
    # La del tipo de al lado, sin acción registrada, sigue el camino del Mazo.
    otra = await ej.descartar(_suelta("aviso", "a:1"))
    assert otra.deshacer is not None and vistas == ["n:1"]


@asincrono
async def test_la_accion_registrada_puede_ser_asincrona(ej: Ejecutor) -> None:
    async def descartar(e: Ejecutor, carta: Carta) -> Hecho:
        return Hecho("hecho de forma asíncrona", carta.tarjeta.key)

    registrar_accion("nota", descartar=descartar)
    assert (await ej.descartar(_suelta("nota"))).texto == "hecho de forma asíncrona"


def test_un_tipo_registrado_pospone_con_su_propia_fecha(ej: Ejecutor) -> None:
    recibido: list[tuple[datetime | None, str | None]] = []

    def posponer(e: Ejecutor, carta: Carta, hasta: datetime | None, para: str | None) -> Hecho:
        recibido.append((hasta, para))
        return Hecho(f"Aplazada {para}", carta.tarjeta.key)

    registrar_accion("nota", posponer=posponer)
    hasta = AHORA + timedelta(days=2)
    assert ej.posponer(_suelta("nota"), hasta, "el lunes").texto == "Aplazada el lunes"
    assert recibido == [(hasta, "el lunes")]


@asincrono
async def test_un_tipo_registrado_se_acepta_y_sin_registro_no_se_sabe(ej: Ejecutor) -> None:
    with pytest.raises(ValueError, match="no sé aceptar una carta de tipo nota"):
        await ej.aceptar(_suelta("nota"))
    registrar_accion("nota", aceptar=lambda e, c: Hecho("Aceptada", c.tarjeta.key))
    assert (await ej.aceptar(_suelta("nota"))).texto == "Aceptada"
    registrar_accion("nota", descartar=lambda e, c: hecho_descartada(c))  # sustituye lo anterior
    with pytest.raises(ValueError, match="no sé aceptar"):
        await ej.aceptar(_suelta("nota"))


def test_un_tipo_registrado_deshace_sus_propias_ordenes(ej: Ejecutor) -> None:
    deshechas: list[dict[str, Any]] = []

    def deshacer(e: Ejecutor, orden: dict[str, Any]) -> bool:
        deshechas.append(orden)
        return True

    registrar_accion("nota", deshacer=deshacer)
    orden = {"tipo": "nota", "url": "", "body": {"id": "n:1"}}
    assert ej.aplicar_deshacer(orden) is True and deshechas == [orden]
    with pytest.raises(ValueError, match="no sé deshacer"):
        ej.aplicar_deshacer({"tipo": "aviso", "url": "", "body": {}})


def test_registrar_un_tipo_sin_nombre_falla() -> None:
    with pytest.raises(ValueError, match="falta el tipo"):
        registrar_accion("")


# --- el paquete no importa nada del harness de quien lo empezó --------------------------------


def test_el_ejecutor_se_importa_sin_cargar_sb() -> None:
    codigo = (
        "import sys, bandeja.mazo_ejecutar;"
        "assert not [m for m in sys.modules if m == 'sb' or m.startswith('sb.')], 'cargó sb'"
    )
    r = subprocess.run([sys.executable, "-I", "-c", codigo], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_la_voz_dice_la_pregunta_redactada_y_contesta_por_el_puesto_original() -> None:
    red = {
        "titulo": "Precio del plan",
        "pasos": [
            {
                "pregunta": "¿Cuánto cobramos al mes?",
                "opciones": [
                    {"i": 0, "label": "9 €", "efecto": "Entrada baja."},
                    {"i": 1, "label": "12 € (Recomendada)", "efecto": ""},
                ],
            }
        ],
    }
    carta, _ = mazo_voz._de_tarea(
        {
            "key": "t:T-1",
            "id": "T-1",
            "title": "pricing",
            "text": "Fijar pricing.tier_basic",
            "options": ["A) 9", "B) 12"],
            "recommended": 1,
            "redaccion": red,
        },
        datetime(2026, 12, 24, tzinfo=UTC),
    )
    t = carta.tarjeta
    assert t.pregunta == "¿Cuánto cobramos al mes?"
    assert [o.texto for o in t.opciones] == ["12 €", "9 €: Entrada baja."]
    assert mazo_voz.posicion_original(t, 0) == 1
