"""Las cartas que vencen solas: lo reversible sigue la recomendada, lo demás espera."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja, vencimientos
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

AHORA = datetime(2026, 1, 10, tzinfo=UTC)


def _pregunta(texto: str = "¿Qué color de botón?", tipo: str | None = "gusto") -> dict[str, Any]:
    q: dict[str, Any] = {
        "question": texto,
        "header": "Color",
        "reversible": True,
        "options": [{"label": "Azul (Recomendada)"}, {"label": "Verde"}],
    }
    if tipo:
        q["por_que"] = {"tipo": tipo, "texto": "Es cosa tuya."}
    return q


def _chat(store: Store, sid: str, pregunta: dict[str, Any]) -> None:
    store.set("sessions", sid, {"scope": "web", "title": "Charla"}, None)
    paso = {"id": f"toolu_{sid}", "pregunta": [pregunta]}
    store.set("runs", f"r_{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
    pend = {"run": f"r_{sid}", "tool": f"toolu_{sid}", "at": "2026-01-01T00:00:00Z"}
    store.update("sessions", sid, {"preguntaPendiente": pend}, 1)


class _Runner:
    def __init__(self) -> None:
        self.enviados: list[tuple[str, dict[str, Any]]] = []

    async def start(self, sid: str, prompt: str, **kw: Any) -> str:
        self.enviados.append((sid, kw))
        return "run"


def _encender(store: Store) -> None:
    store.set("config", "vencimientos", {"activo": True}, None)


def _vuelta(store: Store, runner: _Runner, ahora: datetime) -> None:
    nucleo = Nucleo(store=store, cfg=Config.model_validate({}), runner=runner)
    asyncio.run(vencimientos.vencer(nucleo, ahora))


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


@pytest.mark.parametrize(
    ("pregunta", "esperado"),
    [
        (_pregunta(), ("adelante_recomendada", timedelta(days=1))),
        (_pregunta(tipo="estrategia"), ("adelante_recomendada", timedelta(days=7))),
        (_pregunta(tipo="legal"), ("esperar", None)),
        (_pregunta(tipo="irreversible"), ("esperar", None)),
        (_pregunta(tipo=None), ("esperar", None)),
        (_pregunta("¿Pagamos el plan de 9 €?"), ("esperar", None)),
        (_pregunta("¿Borramos la base de datos vieja?"), ("esperar", None)),
        (_pregunta("Shall we deploy it?", "estrategia"), ("esperar", None)),
        ({**_pregunta(tipo="estrategia"), "reversible": False}, ("esperar", None)),
        ({**_pregunta(), "header": "Permiso"}, ("esperar", None)),
        ({**_pregunta(), "options": [{"label": "Azul"}, {"label": "Verde"}]}, ("esperar", None)),
    ],
)
def test_solo_vence_lo_reversible(pregunta: dict[str, Any], esperado: tuple[str, Any]) -> None:
    assert vencimientos.plazo({"title": "x", "questions": [pregunta]}) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "¿Invertimos 200 en anuncios?",
        "¿Subimos el precio del plan?",
        "¿Cancelamos la cuenta?",
        "¿Cerramos la cuenta de Stripe?",
        "Cancel the account?",
        "¿Sobrescribimos el fichero?",
        "¿Quitamos la tabla antigua?",
        "¿Migramos la base de datos?",
        "¿Damos de baja el dominio?",
        "¿Mandamos el correo a los clientes?",
        "¿Hacemos un tuit?",
        "Post it to X?",
        "¿Contactamos con la prensa?",
        "¿Subimos a producción?",
        "¿Fusionamos el PR?",
        "¿Desplegamos la web?",
        "¿Despleguemos hoy?",
        "¿Vaciemos la papelera?",
        "Irreversibly rewrite it?",
    ],
)
def test_dinero_irreversible_y_hacia_fuera_esperan_aunque_se_declaren_reversibles(
    texto: str,
) -> None:
    carta = {"title": "x", "questions": [_pregunta(texto, "estrategia")]}
    assert vencimientos.plazo(carta) == ("esperar", None)


def test_apagado_de_serie_no_contesta_ni_toca_las_cartas(store: Store) -> None:
    _chat(store, "s1", _pregunta())
    runner = _Runner()
    _vuelta(store, runner, AHORA)
    _vuelta(store, runner, AHORA + timedelta(days=30))
    assert runner.enviados == []
    items = bandeja.items(store, None, AHORA)
    assert vencimientos.editar(store, items, AHORA)["preguntas_chat"][0].get("vence") is None


def test_sigue_la_recomendada_al_vencer_y_el_dinero_espera(store: Store) -> None:
    _chat(store, "s1", _pregunta())
    _chat(store, "s2", _pregunta("¿Gastamos 20 € en anuncios?"))
    _encender(store)
    runner = _Runner()
    # La carta lleva semanas esperando, pero el plazo cuenta desde que se enciende.
    _vuelta(store, runner, AHORA)
    _vuelta(store, runner, AHORA + timedelta(hours=23))
    assert runner.enviados == []
    _vuelta(store, runner, AHORA + timedelta(days=8))
    ((sid, kw),) = runner.enviados
    assert sid == "s1" and kw["responde_a"] == "toolu_s1" and kw["origen"] == "vencimiento"
    assert kw["respuestas"][0]["elegidas"] == ["Azul (Recomendada)"]


def test_las_cartas_salen_por_prioridad_con_motivo_y_fecha(store: Store) -> None:
    _chat(store, "s1", _pregunta(tipo="estrategia"))
    _chat(store, "s2", _pregunta("¿Gastamos 20 € en anuncios?"))
    _encender(store)
    ext = extension(Config.model_validate({}))
    cartas = bandeja.items(store, None, AHORA, registro=Registro([ext]))["preguntas_chat"]
    assert [c["id"] for c in cartas] == ["toolu_s2", "toolu_s1"]
    assert "solo la decides tú" in cartas[0]["prioridad"]["motivos"]
    assert cartas[0]["vence"]["alVencer"] == "esperar"
    assert "si_no" not in cartas[1]["questions"][0]


def test_una_instalacion_sin_la_web_lo_trae_apagado(store: Store) -> None:
    assert vencimientos.leer(store) == {"activo": False, "version": 0}


def test_la_carta_redactada_no_conserva_el_si_no_contestas(store: Store) -> None:
    ficha = ["Pregunta original: ¿Color?", "Si no contestas: No pasa nada."]
    carta = {"key": "k", "title": "x", "questions": [_pregunta()], "redaccion": {"ficha": ficha}}
    _encender(store)
    (nueva,) = vencimientos.editar(store, {"preguntas_chat": [carta]}, AHORA)["preguntas_chat"]
    assert nueva["redaccion"]["ficha"] == ficha[:1]
