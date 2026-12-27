"""Un encargo por voz cortado matando el proceso: al arrancar no queda ninguna tarea en `running`
sin agente, y el encargo no se duplica."""

import asyncio
import json
import signal
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bandeja.config import Config
from bandeja.llamada import encargo
from bandeja.runner import Runner
from bandeja.store import Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
# El hijo encarga con el `Runner` de verdad y se mata (SIGKILL) al llegar a `corte`, sin pasar por
# ningún `except`: lo que queda en la base de datos es lo que dejaría un apagón.
HIJO = """
import asyncio, json, os, signal, sys
from datetime import UTC, datetime
from pathlib import Path
from bandeja.config import Config
from bandeja.llamada import encargo
from bandeja.runner import Runner
from bandeja.store import Store

carpeta, corte = Path(sys.argv[1]), sys.argv[2]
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
    {"proyecto": "web", "encargo": "Prepara el informe de precios"},
    scopes=cfg.scopes, owner_de=lambda s: s, nota="", ahora=datetime.now(UTC),
))
"""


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
        [sys.executable, "-c", HIJO, str(tmp_path), corte, json.dumps(datos), FAKE],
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
