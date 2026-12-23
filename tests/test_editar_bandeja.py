"""El gancho `editar_bandeja`: una extensión edita lo que espera al usuario."""

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja, webpush
from bandeja.extensiones import Extension, Registro
from bandeja.store import Store
from bandeja.volcado import importar

FIX = Path(__file__).parent / "fixtures" / "tablero_min"
AHORA = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


class RunnerFalso:
    def __init__(self) -> None:
        self.starts: list[tuple[str, str]] = []
        self.origenes: list[str | None] = []

    def new_session(self, scope: str, title: str, task_id: str | None, owner: str) -> str:
        return "s1"

    async def start(
        self,
        session_id: str,
        prompt: str,
        display: str | None = None,
        adjuntos: list[dict[str, Any]] | None = None,
        responde_a: str | None = None,
        respuestas: list[dict[str, Any]] | None = None,
        origen: str | None = None,
    ) -> str:
        self.starts.append((session_id, prompt))
        self.origenes.append(origen)
        return "r1"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    importar(s, FIX)
    return s


@pytest.fixture
def store_con_pregunta_chat(tmp_path: Path) -> Store:
    """Una conversación que espera respuesta (`preguntaPendiente`)."""
    s = Store(tmp_path / "chat.db")
    tarjeta = [
        {
            "question": "¿Qué dirección?",
            "header": "Concepto",
            "multiSelect": False,
            "options": [{"label": "A"}],
        }
    ]
    s.set("sessions", "s1", {"scope": "proy-a", "title": "Landing"}, None)
    s.set(
        "runs",
        "run-s1",
        {"session": "s1", "status": "done", "steps": [{"id": "t1", "pregunta": tarjeta}]},
        None,
    )
    doc = s.get("sessions", "s1")
    assert doc is not None
    pend = {"run": "run-s1", "tool": "t1", "at": "2026-11-30T11:59:00Z"}
    s.update("sessions", "s1", {"preguntaPendiente": pend}, doc["version"])
    return s


def test_el_gancho_cambia_lo_que_devuelve_items(store: Store) -> None:
    def gancho(st: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
        items["preguntas_chat"] = []
        items["editor"] = {"redactando": 1}
        return items

    registro = Registro([Extension(nombre="x", editar_bandeja=gancho)])
    out = bandeja.items(store, None, AHORA, None, registro)
    assert out["preguntas_chat"] == [] and out["editor"] == {"redactando": 1}


def test_los_ganchos_se_encadenan_en_orden(store: Store) -> None:
    def primero(st: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
        return {**items, "orden": ["a"]}

    def segundo(st: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
        return {**items, "orden": [*items["orden"], "b"]}

    registro = Registro(
        [
            Extension(nombre="a", editar_bandeja=primero),
            Extension(nombre="b", editar_bandeja=segundo),
        ]
    )
    assert bandeja.items(store, None, AHORA, None, registro)["orden"] == ["a", "b"]


def test_un_gancho_que_falla_no_rompe_items(store: Store, caplog: pytest.LogCaptureFixture) -> None:
    registro = Registro([Extension(nombre="x", editar_bandeja=lambda *a: 1 / 0)])
    with caplog.at_level(logging.ERROR, logger="bandeja.extensiones"):
        out = bandeja.items(store, None, AHORA, None, registro)
    assert "preguntas" in out
    assert "editar bandeja" in caplog.text


def test_un_gancho_que_falla_deja_pasar_a_los_siguientes(store: Store) -> None:
    def malo(st: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
        items["a_medias"] = True  # lo hace y luego falla: no debe quedar
        raise RuntimeError("roto")

    registro = Registro(
        [
            Extension(nombre="a", editar_bandeja=malo),
            Extension(nombre="b", editar_bandeja=lambda st, i, ah: {**i, "bueno": True}),
        ]
    )
    out = bandeja.items(store, None, AHORA, None, registro)
    assert out["bueno"] is True and "a_medias" not in out


def test_un_gancho_que_no_devuelve_un_dict_se_ignora(store: Store) -> None:
    registro = Registro(
        [
            Extension(nombre="a", editar_bandeja=lambda st, i, ah: None),  # type: ignore[arg-type,return-value]
            Extension(nombre="b", editar_bandeja=lambda st, i, ah: {**i, "bueno": True}),
        ]
    )
    out = bandeja.items(store, None, AHORA, None, registro)
    assert "preguntas" in out and out["bueno"] is True


def test_el_registro_por_defecto_solo_edita_y_el_explicito_tambien_añade(store: Store) -> None:
    def editar(st: Store, items: dict[str, Any], ahora: datetime) -> dict[str, Any]:
        items["marca"] = True
        return items

    registro = Registro(
        [
            Extension(
                nombre="x",
                bandeja=lambda st, scope, ah: {"extra": 1},
                editar_bandeja=editar,
            )
        ]
    )
    bandeja.registro_defecto(registro)
    por_defecto = bandeja.items(store, None, AHORA)
    assert por_defecto["marca"] is True and "extra" not in por_defecto
    explicito = bandeja.items(store, None, AHORA, None, registro)
    assert explicito["marca"] is True and explicito["extra"] == 1


def test_el_push_pasa_por_el_registro_por_defecto(store_con_pregunta_chat: Store) -> None:
    assert webpush.avisos_pendientes(store_con_pregunta_chat, AHORA) != {}
    bandeja.registro_defecto(
        Registro(
            [
                Extension(
                    nombre="x",
                    editar_bandeja=lambda st, i, ah: {**i, "preguntas_chat": []},
                )
            ]
        )
    )
    assert webpush.avisos_pendientes(store_con_pregunta_chat, AHORA) == {}
    bandeja.registro_defecto(None)
    assert webpush.avisos_pendientes(store_con_pregunta_chat, AHORA) != {}


def test_responder_con_by_y_resumen_no_parece_el_ceo(store: Store) -> None:
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    asyncio.run(
        bandeja.responder(
            store,
            RunnerFalso(),  # type: ignore[arg-type]
            "T-1",
            if_version=v,
            option=0,
            texto=None,
            ahora=AHORA,
            by="editor",
            resumen="Vencida: sigue la recomendada (editor del mazo)",
        )
    )
    t = store.get("tasks", "T-1")["data"]  # type: ignore[index]
    assert t["lastAction"]["by"] == "editor" and t["timeline"][-1]["by"] == "editor"
    assert t["lastAction"]["summary"] == "Vencida: sigue la recomendada (editor del mazo)"


def test_responder_sin_by_sigue_siendo_yo(store: Store) -> None:
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    asyncio.run(
        bandeja.responder(
            store,
            RunnerFalso(),  # type: ignore[arg-type]
            "T-1",
            if_version=v,
            option=0,
            texto=None,
            ahora=AHORA,
        )
    )
    t = store.get("tasks", "T-1")["data"]  # type: ignore[index]
    assert t["lastAction"]["by"] == "yo" and t["timeline"][-1]["by"] == "yo"
    assert t["lastAction"]["summary"] == "Respondida desde la bandeja"


def test_la_respuesta_del_editor_queda_marcada_como_suya_y_no_entra_en_vivo(store: Store) -> None:
    runner = RunnerFalso()
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    asyncio.run(
        bandeja.responder(
            store,
            runner,  # type: ignore[arg-type]
            "T-1",
            if_version=v,
            option=0,
            texto=None,
            ahora=AHORA,
            by="editor",
            resumen="Vencida (editor del mazo)",
        )
    )
    t = store.get("tasks", "T-1")["data"]  # type: ignore[index]
    assert t["question"]["por"] == "editor"
    assert t["qlog"][-1]["por"] == "editor" and t["qlog"][-1]["answer"]
    assert runner.origenes == ["editor"]


def test_la_respuesta_del_ceo_no_lleva_por_ni_origen(store: Store) -> None:
    runner = RunnerFalso()
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    asyncio.run(
        bandeja.responder(
            store,
            runner,  # type: ignore[arg-type]
            "T-1",
            if_version=v,
            option=0,
            texto=None,
            ahora=AHORA,
        )
    )
    t = store.get("tasks", "T-1")["data"]  # type: ignore[index]
    assert "por" not in t["question"] and "por" not in t["qlog"][-1]
    assert runner.origenes == [None]
