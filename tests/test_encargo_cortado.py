"""Un encargo por voz cortado matando el proceso: al arrancar no queda ninguna tarea en `running`
sin agente, y el encargo no se duplica."""

import asyncio
import json
import signal
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso

from bandeja.config import Config
from bandeja.llamada import encargo, sin_arrancar
from bandeja.runner import Runner
from bandeja.store import Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
# El hijo encarga con el `Runner` de verdad y se mata (SIGKILL) al llegar a `corte`, sin pasar por
# ningún `except`: lo que queda en la base de datos es lo que dejaría un apagón.
HIJO = """
import asyncio, json, os, signal, sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from bandeja.config import Config
from bandeja.llamada import encargo
from bandeja.runner import Runner
from bandeja.store import Store

carpeta, corte = Path(sys.argv[1]), sys.argv[2]
DICTADO = sys.argv[5]
cfg = Config.model_validate(json.loads(sys.argv[3]))
matar = lambda *a, **k: os.kill(os.getpid(), signal.SIGKILL)
donde = {
    "tarea creada": (encargo, "anotar_tramo"),
    "sin conversacion": (Runner, "new_session"),
    "sin run": (Runner, "start"),
    "run guardado": (Runner, "_ultimo_mensaje"),
}[corte]
setattr(*donde, matar)
store = Store(carpeta / "t.db")
asyncio.run(encargo.crear_encargo(
    store, Runner(store, cfg, carpeta, claude_bin=sys.argv[4]),
    {"proyecto": "web", "encargo": "Prepara el informe de precios", "texto": DICTADO},
    scopes=cfg.scopes, owner_de=lambda s: s, nota="", ahora=datetime.now(UTC),
))
"""


DICTADO = "Oye, prepárame el informe de precios\ny compáralo con el de marzo"


def _config(tmp_path: Path) -> dict[str, object]:
    (tmp_path / "repo").mkdir()
    return {
        "proyectos": {"web": {"repo": str(tmp_path / "repo"), "name": "Mi web"}},
        "run_timeout_s": 5,
        "adjuntos_dir": str(tmp_path / "adjuntos"),
        "runs_dir": str(tmp_path / "runs"),
    }


def _cortar(tmp_path: Path, corte: str, datos: dict[str, object]) -> None:
    r = subprocess.run(
        [sys.executable, "-c", HIJO, str(tmp_path), corte, json.dumps(datos), FAKE, DICTADO],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert r.returncode == -signal.SIGKILL, r.stderr


@pytest.mark.parametrize("corte", ["tarea creada", "sin conversacion", "sin run"])
def test_cortado_antes_de_guardar_el_run_la_tarea_queda_libre(tmp_path: Path, corte: str) -> None:
    datos = _config(tmp_path)
    _cortar(tmp_path, corte, datos)
    store = Store(tmp_path / "t.db")
    ((tid, antes),) = [(d["id"], d["data"]) for d in store.list("tasks")]
    assert antes["status"] == "running" and store.list("runs") == []

    runner = Runner(store, Config.model_validate(datos), tmp_path, claude_bin=FAKE)
    for _ in range(2):  # un segundo arranque no la vuelve a tocar
        asyncio.run(runner.recover())

    (tarea,) = store.list("tasks")
    assert tarea["id"] == tid and tarea["data"]["status"] == "frontier"
    assert [x["status"] for x in tarea["data"]["timeline"]] == ["running", "frontier"]
    assert store.list("runs") == []

    # Lanzarlo desde el aviso: el agente recibe lo dictado, no solo la descripción.
    agente = RunnerFalso(store)
    asyncio.run(
        sin_arrancar.lanzar(
            store, agente, tid, owner_de=lambda s: s, nota="", ahora=datetime.now(UTC)
        )
    )
    (prompt,) = agente.prompts
    assert f"«{DICTADO}»" in prompt


def test_cortado_con_el_run_guardado_vuelve_a_la_cola_una_sola_vez(tmp_path: Path) -> None:
    datos = _config(tmp_path)
    _cortar(tmp_path, "run guardado", datos)
    store = Store(tmp_path / "t.db")
    runner = Runner(store, Config.model_validate(datos), tmp_path, claude_bin=FAKE)

    async def arrancar() -> int:
        return (await runner.recover())["encolados"]

    assert asyncio.run(arrancar()) == 1
    (tarea,) = store.list("tasks")
    assert tarea["data"]["status"] == "running" and len(store.list("runs")) == 1


def test_no_toca_lo_que_alguien_ya_ha_movido(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    nacida = {
        "status": "running",
        "labels": ["Voz"],
        "timeline": [{"status": "running", "by": "voz"}],
        "lastAction": {"by": "voz"},
    }
    store.set("tasks", "A-1", {**nacida, "lane": {"by": "cto"}}, None)
    store.set("tasks", "A-2", {**nacida, "lastAction": {"by": "cto"}}, None)
    store.set("tasks", "A-3", {**nacida, "labels": []}, None)
    store.set("tasks", "A-4", nacida, None)
    store.set("runs", "r", {"tarea": "A-4", "status": "done"}, None)
    assert encargo.soltar_sin_agente(store, datetime.now(UTC)) == []


NACIDA = {
    "status": "running",
    "labels": ["Voz"],
    "timeline": [{"status": "running", "by": "voz"}],
    "lastAction": {"by": "voz"},
}


@pytest.mark.parametrize(
    "rota",
    [
        {"lastAction": "voy por la mitad"},
        {"labels": 3},
        {"timeline": "ayer"},
        {"timeline": ["ayer"]},
    ],
)
def test_una_tarea_mal_escrita_no_para_el_arranque_ni_a_las_demas(
    tmp_path: Path, rota: dict[str, object]
) -> None:
    datos = _config(tmp_path)
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A-1", {**NACIDA, **rota}, None)
    store.set("tasks", "A-2", NACIDA, None)
    runner = Runner(store, Config.model_validate(datos), tmp_path, claude_bin=FAKE)
    asyncio.run(runner.recover())
    estados = {d["id"]: d["data"]["status"] for d in store.list("tasks")}
    assert estados == {"A-1": "running", "A-2": "frontier"}


def test_si_una_tarea_falla_se_apunta_y_siguen_las_demas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A-1", NACIDA, None)
    store.set("tasks", "A-2", NACIDA, None)
    escribir = store.update

    def falla(coll: str, doc_id: str, *a: Any) -> Any:
        if doc_id == "A-1":
            raise OSError("disco")
        return escribir(coll, doc_id, *a)

    monkeypatch.setattr(store, "update", falla)
    assert encargo.soltar_sin_agente(store, datetime.now(UTC)) == ["A-2"]
    assert "A-1" in caplog.text and "disco" in caplog.text


def test_si_recoger_encargos_falla_la_app_arranca_igual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def falla(*_: Any) -> list[str]:
        raise OSError("disco")

    monkeypatch.setattr(encargo, "soltar_sin_agente", falla)
    datos = _config(tmp_path)
    runner = Runner(Store(tmp_path / "t.db"), Config.model_validate(datos), tmp_path)
    assert asyncio.run(runner.recover())["encolados"] == 0
    assert "encargos cortados" in caplog.text


@pytest.mark.parametrize("caso", ["sesion empezada", "run sin tarea", "solo cambio desc"])
def test_no_libera_lo_que_ya_tuvo_agente_o_alguien_escribio(tmp_path: Path, caso: str) -> None:
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A-1", NACIDA, None)
    if caso == "sesion empezada":  # su run se borró
        store.set("sessions", "s", {"task": "A-1", "started": True}, None)
    elif caso == "run sin tarea":
        store.set("sessions", "s", {"task": "A-1", "started": False}, None)
        store.set("runs", "r", {"session": "s", "status": "done"}, None)
    else:  # desde una terminal, sin tocar `lastAction`
        store.update("tasks", "A-1", {"desc": "Otra cosa"}, 1)
    assert encargo.soltar_sin_agente(store, datetime.now(UTC)) == []


def test_los_runs_se_leen_una_sola_vez_para_todas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "t.db")
    for n in range(5):
        store.set("tasks", f"A-{n}", NACIDA, None)
    leidas: list[str] = []
    consultar = store.query

    def contando(coll: str, *a: Any, **k: Any) -> Any:
        leidas.append(coll)
        return consultar(coll, *a, **k)

    monkeypatch.setattr(store, "query", contando)
    assert len(encargo.soltar_sin_agente(store, datetime.now(UTC))) == 5
    assert leidas.count("runs") == 1 and leidas.count("sessions") == 1
