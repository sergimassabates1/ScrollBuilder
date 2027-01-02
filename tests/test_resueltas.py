"""Las fallidas que ya resolvió otra tarea se cierran solas; las demás se quedan como están."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bandeja import bloqueos, cli_tablero, limpieza, planificador, resueltas, titulos, uso
from bandeja.extensiones import GASTOS_SUELTOS, Extension, Registro
from bandeja.store import Store

AHORA = datetime.now(UTC)
SI = {"falta": "nada", "resuelta": True, "por": ["T-2"], "motivo": "T-2 midió lo que faltaba."}


def _hace(dias: float) -> str:
    return (AHORA - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fallida(store: Store, tid: str = "T-1", **extra: Any) -> None:
    base = {
        "scope": "web",
        "owner": "web-cto",
        "source": "ia:web-cto",
        "status": "failed",
        "title": "Medir la carga de la portada",
        "createdAt": _hace(9),
        "updatedAt": _hace(5),
        "deliverable": {"at": _hace(5), "verdict": "falla", "notDone": ["La medida en móvil"]},
        "timeline": [{"at": _hace(5), "status": "failed", "by": "web-cto"}],
    }
    store.set("tasks", tid, {**base, **extra}, None)


def _hecha(store: Store, tid: str = "T-2", dias: float = 1, **extra: Any) -> None:
    base = {
        "scope": "web",
        "owner": "web-cto",
        "status": "done",
        "title": "Medir la portada en móvil",
        "createdAt": _hace(4),
        "deliverable": {"at": _hace(dias), "verdict": "cumple", "done": ["Medida en móvil"]},
        "timeline": [{"at": _hace(dias), "status": "done", "by": "web-revisor"}],
    }
    store.set("tasks", tid, {**base, **extra}, None)


def _juez(monkeypatch: pytest.MonkeyPatch, *respuestas: Any) -> list[tuple[list[str], str]]:
    """Un juez de mentira: contesta por orden y repite la última."""
    pedidos: list[tuple[list[str], str]] = []

    async def preguntar(argv: list[str], entrada: bytes, env: Any, t: Any, **kw: Any) -> str | None:
        r = respuestas[min(len(pedidos), len(respuestas) - 1)]
        pedidos.append((argv, entrada.decode()))
        uso_ = {"claude-opus": {"inputTokens": 900, "outputTokens": 100}}
        kw["al_evento"]({"type": "result", "modelUsage": uso_})
        return r if r is None or isinstance(r, str) else json.dumps(r)

    monkeypatch.setattr(titulos, "preguntar", preguntar)
    return pedidos


def _nucleo(tmp_path: Path, *ext: Extension) -> Any:
    return SimpleNamespace(
        store=Store(tmp_path / "t.db"), extra={}, runner=None, registro=Registro(ext)
    )


def _pasada(n: Any, ahora: datetime = AHORA) -> bool:
    n.extra.pop("resueltas_ultima", None)  # cada llamada es una ventana nueva

    async def vuelta() -> bool:
        lanzada = await resueltas.pasada(n, ahora)
        for t in list(n.extra.get("resueltas_tareas", ())):
            await t
        return lanzada

    return asyncio.run(vuelta())


def _ids(store: Store) -> dict[str, list[str]]:
    return {c["id"]: c["por"] for c in resueltas.por_juzgar(store, AHORA)}


def _estado(store: Store, tid: str = "T-1") -> str:
    doc = store.get("tasks", tid)
    assert doc
    return str(doc["data"]["status"])


# --- la regla -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fallida", "hecha"),
    [
        ({}, {"from": "T-1"}),
        ({}, {"desc": "Sigue lo que dejó T-1."}),
        ({"lastAction": {"at": _hace(0), "summary": "Se puede cerrar: la cubre T-2"}}, {}),
        ({"deliverable": {"at": _hace(5), "notDone": ["La medida sigue en T-2"]}}, {}),
    ],
)
def test_encuentra_la_que_siguio_con_ella(
    tmp_path: Path, fallida: dict[str, Any], hecha: dict[str, Any]
) -> None:
    store = Store(tmp_path / "t.db")
    _fallida(store, **fallida)
    _hecha(store, **hecha)
    assert _ids(store) == {"T-1": ["T-2"]}


@pytest.mark.parametrize(
    "hecha",
    [
        {},  # nada las une
        {"desc": "Como T-10 y XT-1"},  # otros ids que se le parecen
        {"from": "T-1", "dias": 7},  # se hizo antes de que fallara
        {"from": "T-1", "status": "running"},
        {"from": "T-1", "status": "cancelled"},
    ],
)
def test_sin_una_hecha_despues_que_la_siga_no_hay_caso(
    tmp_path: Path, hecha: dict[str, Any]
) -> None:
    store = Store(tmp_path / "t.db")
    _fallida(store)
    _hecha(store, **hecha)
    assert _ids(store) == {}


def test_un_repaso_que_nombra_muchas_no_cuenta_como_la_que_siguio(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for i in range(10, 15):
        _fallida(store, f"T-{i}")
    _hecha(store, desc="Repasar T-10, T-11, T-12, T-13 y T-14")
    assert _ids(store) == {}


@pytest.mark.parametrize(
    "extra",
    [
        {"owner": "yo"},
        {"pedida": _hace(9)},
        {"source": "usuario"},
        {"kind": "recordatorio"},
        {"kind": "plan-epic"},
        {"question": {"to": "yo", "text": "¿Sigo?"}},
        {"lane": {"by": "web-cto", "beatAt": _hace(0)}},
        {"git": {"prs": [{"n": 3, "state": "open"}]}},
        {"status": "frontier"},
    ],
)
def test_lo_de_la_persona_y_lo_que_tiene_a_alguien_no_se_toca(
    tmp_path: Path, extra: dict[str, Any]
) -> None:
    store = Store(tmp_path / "t.db")
    _fallida(store, **extra)
    _hecha(store, **{"from": "T-1"})
    assert _ids(store) == {}


def test_ni_la_pausada_ni_la_de_un_proyecto_quitado(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    _fallida(store)
    _hecha(store, **{"from": "T-1"})
    store.set("pausas", "T-1", {"at": _hace(1)}, None)
    _fallida(store, "T-3", scope="viejo")
    _hecha(store, "T-4", **{"from": "T-3"})
    store.set("scopes", "viejo", {"fuera": True, "quitado": _hace(1)}, None)
    assert _ids(store) == {}


# --- juzgar y cerrar ----------------------------------------------------------------------------


def test_resuelta_se_cierra_dice_por_cual_y_apunta_el_gasto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = _nucleo(tmp_path)
    _fallida(n.store)
    _hecha(n.store, **{"from": "T-1"})
    pedidos = _juez(monkeypatch, SI)
    assert _pasada(n)
    t = n.store.get("tasks", "T-1")["data"]
    assert (t["status"], t["resueltaPor"]) == ("done", ["T-2"])
    assert t["doneOn"] and t["timeline"][-1]["status"] == "done"
    assert "T-2" in t["lastAction"]["summary"]
    assert t["deliverable"]["verdict"] == "falla"  # lo que pasó no se reescribe
    argv, entrada = pedidos[0]
    assert argv[argv.index("--tools") + 1] == ""
    assert "La medida en móvil" in entrada and "Medida en móvil" in entrada
    gastos = [d["data"] for d in n.store.list(GASTOS_SUELTOS)]
    assert [(g["tipo"], g["scope"]) for g in gastos] == [("limpieza", "web")]


@pytest.mark.parametrize(
    "respuesta",
    [
        {**SI, "resuelta": False, "por": []},
        {**SI, "por": []},  # no dice cuál
        {**SI, "por": ["T-99"]},  # dice una que no se le enseñó
        {**SI, "motivo": ""},
    ],
)
def test_en_la_duda_se_queda_y_no_se_vuelve_a_pagar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, respuesta: dict[str, Any]
) -> None:
    n = _nucleo(tmp_path)
    _fallida(n.store)
    _hecha(n.store, **{"from": "T-1"})
    pedidos = _juez(monkeypatch, respuesta)
    assert _pasada(n) and not _pasada(n)
    assert _estado(n.store) == "failed" and len(pedidos) == 1


def test_vuelve_a_mirarse_si_aparece_otra_hecha_o_una_nota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = _nucleo(tmp_path)
    _fallida(n.store)
    _hecha(n.store, **{"from": "T-1"})
    pedidos = _juez(monkeypatch, {**SI, "resuelta": False}, {**SI, "resuelta": False}, SI)
    _pasada(n)
    _hecha(n.store, "T-3", **{"from": "T-1"})
    assert _pasada(n) and _estado(n.store) == "failed"
    nota = {"at": _hace(0), "by": "web-cos", "summary": "Se puede cerrar: la cubre T-2"}
    n.store.update("tasks", "T-1", {"lastAction": nota}, n.store.get("tasks", "T-1")["version"])
    assert _pasada(n) and _estado(n.store) == "done" and len(pedidos) == 3


@pytest.mark.parametrize("respuesta", [None, "no sé", '{"resuelta": "sí"}', "[]"])
def test_una_respuesta_que_no_vale_no_cierra_y_se_repite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, respuesta: str | None
) -> None:
    n = _nucleo(tmp_path)
    _fallida(n.store)
    _hecha(n.store, **{"from": "T-1"})
    pedidos = _juez(monkeypatch, respuesta)
    assert _pasada(n) and _pasada(n)
    assert _estado(n.store) == "failed" and len(pedidos) == 2


def test_si_cambia_mientras_se_juzga_no_se_pisa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = _nucleo(tmp_path)
    _fallida(n.store)
    _hecha(n.store, **{"from": "T-1"})
    _juez(monkeypatch, SI)
    casos = resueltas.por_juzgar(n.store, AHORA)
    n.store.update("tasks", "T-1", {"status": "frontier"}, casos[0]["version"])
    assert asyncio.run(resueltas.revisar(n, casos, AHORA)) == []
    assert _estado(n.store) == "frontier"


def test_se_deshace_y_no_se_vuelve_a_cerrar_sola(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = _nucleo(tmp_path)
    _fallida(n.store)
    _hecha(n.store, **{"from": "T-1"})
    pedidos = _juez(monkeypatch, SI)
    _pasada(n)
    hechas = limpieza.resumen(n, AHORA)["hechas"]
    assert [(h["id"], h["accion"]) for h in hechas] == [("T-1", "cerrar")]
    limpieza.deshacer(n, "T-1", AHORA)
    t = n.store.get("tasks", "T-1")["data"]
    assert t["status"] == "failed" and not {"doneOn", "doneAt", "resueltaPor"} & set(t)
    assert limpieza.resumen(n, AHORA)["hechas"] == []
    _hecha(n.store, "T-3", **{"from": "T-1"})
    assert not _pasada(n) and len(pedidos) == 1


def test_no_gasta_con_todo_parado_sin_cuota_ni_con_otra_limpieza(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = _nucleo(tmp_path)
    _fallida(n.store)
    _hecha(n.store, **{"from": "T-1"})
    pedidos = _juez(monkeypatch, SI)
    monkeypatch.setattr(uso, "agotado", lambda *a, **k: True)
    _pasada(n)
    monkeypatch.undo()
    pedidos = _juez(monkeypatch, SI)
    n.store.set("config", bloqueos.DOC, {"todo": True}, None)
    assert not _pasada(n)
    n.store.delete("config", bloqueos.DOC, n.store.get("config", bloqueos.DOC)["version"])
    n.registro = Registro((Extension("mia", limpia_tareas=True),))
    assert not _pasada(n)
    assert pedidos == [] and _estado(n.store) == "failed"


def test_una_pasada_juzga_como_mucho_unas_pocas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = _nucleo(tmp_path)
    for i in range(resueltas.POR_PASADA + 2):
        _fallida(n.store, f"F-{i}")
        _hecha(n.store, f"H-{i}", **{"from": f"F-{i}"})
    pedidos = _juez(monkeypatch, {**SI, "resuelta": False})
    _pasada(n)
    assert len(pedidos) == resueltas.POR_PASADA
    _pasada(n)
    assert len(pedidos) == resueltas.POR_PASADA + 2


def test_una_conversacion_no_escribe_lo_juzgado() -> None:
    assert ("config", "resueltas") in cli_tablero.DOCS_DEL_NUCLEO


def test_busca_cada_diez_minutos_y_el_planificador_la_llama(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_planificador import _nucleo as nucleo_entero

    veces: list[datetime] = []

    def por_juzgar(store: Store, ahora: datetime) -> list[dict[str, Any]]:
        veces.append(ahora)
        return []

    monkeypatch.setattr(resueltas, "por_juzgar", por_juzgar)
    n = nucleo_entero(Store(tmp_path / "t.db"), tmp_path)
    for minutos in (0, 1, 10):
        asyncio.run(planificador.ronda(n, ahora=AHORA + timedelta(minutes=minutos)))
    assert len(veces) == 2
