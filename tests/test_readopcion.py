"""Las conversaciones sobreviven a un reinicio del núcleo.

Cada run escribe su stream-json en un fichero propio y el Runner lo sigue (tail). Al reiniciar,
`recover()` readopta los runs vivos, cierra los que acabaron mientras tanto y marca los demás.
El reinicio se simula cancelando las tareas del primer Runner (como hace asyncio al apagar) y
creando otro sobre el mismo store.
"""

import asyncio
import contextlib
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import entrada_viva
from bandeja.config import Config
from bandeja.runner import Runner, _lineas, arranque, prefijo_systemd
from bandeja.store import Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")


@pytest.fixture
def cfg(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Config:
    repo = tmp_path / "repo"
    repo.mkdir()
    return Config.model_validate(
        {
            "proyectos": {"web": {"repo": str(repo), "name": "Mi web"}},
            "run_timeout_s": 30,
            "runs_dir": str(tmp_path_factory.mktemp("estado") / "runs"),
            "adjuntos_dir": str(tmp_path / "adjuntos"),
        }
    )


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


@pytest.fixture(autouse=True)
def entorno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(tmp_path / "argv.jsonl"))
    monkeypatch.delenv("FAKE_CLAUDE_SLEEP", raising=False)


def _run(store: Store, rid: str) -> dict[str, Any]:
    doc = store.get("runs", rid)
    assert doc is not None
    return doc["data"]


async def _hasta(cond: Any, limite: float = 10) -> None:
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > limite:
            raise TimeoutError("la condición no se cumplió")
        await asyncio.sleep(0.05)


async def _morir(runner: Runner) -> None:
    """Muerte del núcleo: asyncio cancela sus tareas al apagar. El `claude` no debe morir."""
    for tarea in list(runner._workers.values()):
        tarea.cancel()
    await asyncio.sleep(0.1)


async def _nada(*_: Any, **__: Any) -> str:
    return ""


def _vivo(pid: int) -> bool:
    try:
        estado = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return estado != "Z"


async def _oir(runner: Runner, sid: str, eventos: list[dict[str, Any]]) -> None:
    async for ev in runner.subscribe(sid):
        eventos.append(ev)
        if ev["type"] == "done":
            return


def test_el_run_guarda_pid_pgid_log_y_startedat(cfg: Config, store: Store, tmp_path: Path) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def correr() -> dict[str, Any]:
        rid = await runner.start(sid, "hola")
        return (await runner.wait(rid))["data"]

    run = asyncio.run(correr())
    assert run["status"] == "done"
    assert isinstance(run["pid"], int) and run["pgid"] == run["pid"]
    log = Path(run["log"])
    assert log.parent == cfg.runs_dir
    assert log.is_file() and '"type": "result"' in log.read_text()
    assert run["startedAt"]
    assert not list(cfg.runs_dir.glob("*.prompt"))  # el prompt no se queda en disco
    llamada = json.loads((tmp_path / "argv.jsonl").read_text().splitlines()[0])
    assert llamada["stdin"] == "hola"
    assert "hola" not in llamada["argv"]


def test_reinicio_readopta_el_run_vivo_y_acaba_done(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "2")
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[dict[str, int], list[dict[str, Any]], dict[str, Any], str]:
        rid = await r1.start(sid, "hola")
        await _hasta(lambda: _run(store, rid).get("pid"))
        await asyncio.sleep(0.5)  # ya escribió texto y la herramienta; aún no el resultado
        await _morir(r1)
        assert _run(store, rid)["status"] == "running"
        assert _vivo(_run(store, rid)["pid"])
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        eventos: list[dict[str, Any]] = []
        oyente = asyncio.create_task(_oir(r2, sid, eventos))
        await asyncio.sleep(0)
        resumen = await r2.recover()
        assert r2.busy(sid)
        await asyncio.wait_for(oyente, 15)
        return resumen, eventos, (await r2.wait(rid))["data"], rid

    resumen, eventos, run, _rid = asyncio.run(escenario())
    assert resumen["readoptados"] == 1
    assert run["status"] == "done"
    assert run["result"] == "Hola"
    assert run["tokens"]["claude-sonnet-5-5"]["output"] == 20
    assert [p["type"] for p in run["steps"]] == ["text", "tool", "tool", "text"]
    assert run["steps"][1]["output"] == "T-1 frontier"
    tipos = [e["type"] for e in eventos]
    assert tipos[0] == "start" and tipos[-1] == "done"
    assert {"type": "text", "delta": "Hola "} in eventos  # el SSE repite desde el principio
    assert "tool_result" in tipos


def test_reinicio_con_el_proceso_muerto_y_result_cierra_done(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    log = cfg.runs_dir / "rX.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(  # el claude falso entero, ya terminado: su log tiene el `result`
        [FAKE, "--session-id", sid], input="", stdout=log.open("w"), check=False
    )
    muerto = subprocess.Popen(["true"])
    muerto.wait()
    store.set(
        "runs",
        "rX",
        {
            "session": sid,
            "status": "running",
            "prompt": "hola",
            "createdAt": "2026-11-20T10:00:00Z",
            "startedAt": datetime.now(UTC).isoformat(),
            "pid": muerto.pid,
            "pgid": muerto.pid,
            "log": str(log),
        },
        None,
    )
    r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    resumen = asyncio.run(r2.recover())
    run = _run(store, "rX")
    assert resumen["cerrados"] == 1
    assert run["status"] == "done"
    assert run["result"] == "Hola"
    assert [p["type"] for p in run["steps"]] == ["text", "tool", "tool", "text"]


def test_tras_un_reinicio_no_se_resta_lo_que_no_se_ha_vuelto_a_leer(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    """`tokensBase` (turnos anteriores, o lo heredado de una sesión base) no está en el trozo de
    log que se relee: restarlo dejaría corto el consumo del run."""
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    log = cfg.runs_dir / "rB.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FAKE, "--session-id", sid], input="", stdout=log.open("w"), check=False)
    lineas = log.read_text().splitlines(keepends=True)
    log.write_text("".join(x for x in lineas if '"type": "result"' not in x))
    muerto = subprocess.Popen(["true"])
    muerto.wait()
    base = {"claude-sonnet-5-5": {"input": 3, "output": 1, "cacheRead": 90, "cacheWrite": 45}}
    store.set(
        "runs",
        "rB",
        {
            "session": sid,
            "status": "running",
            "prompt": "hola",
            "createdAt": "2026-11-20T10:00:00Z",
            "startedAt": datetime.now(UTC).isoformat(),
            "pid": muerto.pid,
            "pgid": muerto.pid,
            "log": str(log),
            "tokensBase": base,
        },
        None,
    )
    asyncio.run(Runner(store, cfg, tmp_path, claude_bin=FAKE).recover())
    assert _run(store, "rB")["tokensSinResultado"] == {
        "claude-sonnet-5-5": {"input": 5, "output": 1, "cacheRead": 100, "cacheWrite": 50}
    }


def test_un_run_que_murio_en_el_reinicio_conserva_la_persona_de_su_sesion(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    """El autor del turno sale de la persona de la sesión (antes caía en «Claude»)."""
    from bandeja.extensiones import Extension, Registro

    reg = Registro([Extension(nombre="t", etiqueta_persona=lambda v: "Marta" if v else None)])
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    log = cfg.runs_dir / "rP.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FAKE, "--session-id", sid], input="", stdout=log.open("w"), check=False)
    muerto = subprocess.Popen(["true"])
    muerto.wait()
    store.set(
        "runs",
        "rP",
        {
            "session": sid,
            "status": "running",
            "prompt": "hola",
            "createdAt": "2026-11-20T10:00:00Z",
            "startedAt": datetime.now(UTC).isoformat(),
            "pid": muerto.pid,
            "pgid": muerto.pid,
            "log": str(log),
        },
        None,
    )
    r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE, registro=reg)
    assert asyncio.run(r2.recover())["cerrados"] == 1
    assert _run(store, "rP")["autor"]["persona"] == "Marta"


def test_reinicio_con_el_proceso_muerto_sin_result_es_failed(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    log = cfg.runs_dir / "rY.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps({"type": "system", "subtype": "init"}) + "\n")
    muerto = subprocess.Popen(["true"])
    muerto.wait()
    base = {"session": "s", "status": "running", "prompt": "x", "createdAt": "2026-11-20T10:00:00Z"}
    store.set("runs", "rY", {**base, "pid": muerto.pid, "pgid": muerto.pid, "log": str(log)}, None)
    store.set("runs", "rViejo", base, None)  # de antes: sin pid ni log
    store.set("runs", "rHecho", {**base, "status": "done"}, None)
    r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    resumen = asyncio.run(r2.recover())
    assert resumen["fallidos"] == 2
    for rid in ("rY", "rViejo"):
        run = _run(store, rid)
        assert (run["status"], run["error"]) == ("failed", "reinicio del núcleo"), rid
    assert _run(store, "rHecho")["status"] == "done"


@pytest.mark.parametrize("caso", ["otro_cmdline", "otro_arranque"])
def test_un_pid_reutilizado_por_otro_proceso_no_se_readopta_ni_se_mata(
    cfg: Config, store: Store, tmp_path: Path, caso: str
) -> None:
    """La sesión existe, así que se llega a comprobar la identidad: cmdline y hora de arranque."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    if caso == "otro_cmdline":  # un pid reutilizado por un proceso cualquiera
        ajeno = subprocess.Popen(["sleep", "30"])
    else:  # lleva el session id (un `claude --resume <sid>` a mano), pero arrancó en otro momento
        ajeno = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", sid])
    try:
        time.sleep(0.2)
        inicio = arranque(ajeno.pid)
        assert inicio is not None
        log = cfg.runs_dir / "rZ.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("")
        store.set(
            "runs",
            "rZ",
            {
                "session": sid,
                "status": "running",
                "prompt": "x",
                "startedAt": datetime.now(UTC).isoformat(),
                "pid": ajeno.pid,
                "pgid": ajeno.pid,
                "pidStart": inicio if caso == "otro_cmdline" else inicio + 1,
                "log": str(log),
            },
            None,
        )
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        resumen = asyncio.run(r2.recover())
        assert resumen["readoptados"] == 0
        assert resumen["fallidos"] == 1
        assert _run(store, "rZ")["status"] == "failed"
        assert ajeno.poll() is None  # sigue vivo: no era nuestro
    finally:
        ajeno.kill()
        ajeno.wait()


def test_el_run_guarda_la_hora_de_arranque_del_proceso(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[int | None, int, dict[str, Any]]:
        rid = await runner.start(sid, "hola")
        await _hasta(lambda: _run(store, rid).get("pid"))
        d = _run(store, rid)
        vivo = arranque(int(d["pid"]))
        return vivo, int(d["pidStart"]), (await runner.wait(rid))["data"]

    vivo, guardado, run = asyncio.run(escenario())
    assert vivo == guardado
    assert run["status"] == "done"


def test_un_claude_vivo_sin_sesion_se_mata_en_vez_de_dejarlo_suelto(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_HANG", "1")
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    pids: list[int] = []

    async def escenario() -> dict[str, int]:
        rid = await r1.start(sid, "hola")
        await _hasta(lambda: _run(store, rid).get("pid"))
        await _morir(r1)
        pids.append(int(_run(store, rid)["pid"]))
        doc = store.get("sessions", sid)
        assert doc is not None
        store.delete("sessions", sid, doc["version"])  # sin sesión no se puede readoptar
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        return await r2.recover()

    try:
        resumen = asyncio.run(escenario())
        assert resumen["fallidos"] == 1
        time.sleep(0.3)
        assert not _vivo(pids[0])  # nada de claude huérfanos sin tope de tiempo
    finally:  # si el test falla, que no deje el claude falso colgado para siempre
        for pid in pids:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(pid, 9)


def test_si_el_pid_no_llego_a_guardarse_se_encuentra_por_su_log(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelado justo al lanzar: el run tiene log pero no pid. Se busca el proceso que escribe
    en ese log (su stdout) y se readopta."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "2")
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[dict[str, int], dict[str, Any]]:
        rid = await r1.start(sid, "hola")
        await _hasta(lambda: _run(store, rid).get("pid"))
        await _morir(r1)
        doc = store.get("runs", rid)
        assert doc is not None
        sin_pid = {k: v for k, v in doc["data"].items() if k not in ("pid", "pgid", "pidStart")}
        store.set("runs", rid, sin_pid, doc["version"])
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        resumen = await r2.recover()
        return resumen, (await asyncio.wait_for(r2.wait(rid), 15))["data"]

    resumen, run = asyncio.run(escenario())
    assert resumen["readoptados"] == 1
    assert run["status"] == "done"
    assert run["result"] == "Hola"


def test_releer_un_log_no_vuelve_a_registrar_su_uso(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_USO", "0.4")
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "2")
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[int, int, dict[str, Any]]:
        rid = await r1.start(sid, "hola")
        await _hasta(lambda: store.get("uso", "claude") is not None)
        await _morir(r1)
        antes = store.get("uso", "claude")
        assert antes is not None
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        await r2.recover()
        run = (await asyncio.wait_for(r2.wait(rid), 15))["data"]
        despues = store.get("uso", "claude")
        assert despues is not None
        return antes["version"], despues["version"], run

    antes, despues, run = asyncio.run(escenario())
    assert run["status"] == "done"
    assert despues == antes  # el aviso de antes del reinicio no se vuelve a escribir con hora nueva


def test_releer_un_log_grande_cede_el_bucle(tmp_path: Path) -> None:
    log = tmp_path / "grande.jsonl"
    log.write_text(
        "".join(json.dumps({"type": "x", "n": i, "relleno": "y" * 200}) + "\n" for i in range(5000))
    )

    async def escenario() -> tuple[int, int]:
        vueltas = 0
        parar = False

        async def otro() -> None:
            nonlocal vueltas
            while not parar:
                vueltas += 1
                await asyncio.sleep(0)

        tarea = asyncio.create_task(otro())
        await asyncio.sleep(0)
        inicio = vueltas
        n = 0
        async for _fin, _linea in _lineas(log, None):
            n += 1
        parar = True
        await tarea
        return n, vueltas - inicio

    n, vueltas = asyncio.run(escenario())
    assert n == 5000
    assert vueltas > 3  # mientras lee, otras tareas (el SSE, la API) siguen avanzando


def test_runs_dir_que_ya_existia_queda_en_0700(cfg: Config, store: Store, tmp_path: Path) -> None:
    cfg.runs_dir.mkdir(parents=True, exist_ok=True)
    cfg.runs_dir.chmod(0o755)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def correr() -> dict[str, Any]:
        rid = await runner.start(sid, "hola")
        return (await runner.wait(rid))["data"]

    assert asyncio.run(correr())["status"] == "done"
    assert cfg.runs_dir.stat().st_mode & 0o777 == 0o700


def test_si_falla_guardar_el_log_no_queda_el_prompt_en_disco(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La ruta del log se guarda antes de crear el `.prompt`: si esa escritura falla, el prompt
    (que puede llevar datos del usuario) no se queda en `runs_dir`."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    original = runner._actualizar

    def falla_con_el_log(coll: str, doc_id: str, cambios: dict[str, Any]) -> Any:
        if coll == "runs" and "log" in cambios:
            raise RuntimeError("store ocupado")
        return original(coll, doc_id, cambios)

    monkeypatch.setattr(runner, "_actualizar", falla_con_el_log)

    async def correr() -> dict[str, Any]:
        rid = await runner.start(sid, "dato privado")
        return (await asyncio.wait_for(runner.wait(rid), 10))["data"]

    run = asyncio.run(correr())
    assert run["status"] == "failed"
    assert "store ocupado" in run["error"]
    assert not list(cfg.runs_dir.glob("*.prompt"))


def test_los_logs_tampoco_pueden_ir_en_el_repo_de_una_empresa(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    cfg.runs_dir = cfg.scope("web").repo / ".sb-runs"
    with pytest.raises(ValueError, match="GitHub"):
        Runner(store, cfg, tmp_path.parent / "datos-fuera", claude_bin=FAKE)


def test_el_tope_de_tiempo_sigue_contando_tras_el_reinicio(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_HANG", "1")
    cfg.run_timeout_s = 3
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[dict[str, Any], float, int]:
        rid = await r1.start(sid, "hola")
        await _hasta(lambda: _run(store, rid).get("pid"))
        t0 = time.monotonic()
        await asyncio.sleep(1)
        await _morir(r1)
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        await r2.recover()
        run = (await asyncio.wait_for(r2.wait(rid), 10))["data"]
        return run, time.monotonic() - t0, run["pid"]

    run, segundos, pid = asyncio.run(escenario())
    assert (run["status"], run["error"]) == ("failed", "tiempo agotado")
    assert segundos < 4.5  # desde startedAt, no desde el reinicio
    time.sleep(0.2)
    assert not _vivo(pid)  # se mató el grupo


def test_parar_un_run_readoptado_mata_su_grupo(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El botón de parar también corta un run readoptado: por el pgid guardado."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
    cfg.run_timeout_s = 60
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[int, dict[str, Any], int, float]:
        rid = await r1.start(sid, "hola")
        await _hasta(lambda: _run(store, rid).get("pid"))
        await asyncio.sleep(0.5)
        await _morir(r1)
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        await r2.recover()
        await _hasta(lambda: sid in r2._procs)  # ya lo está siguiendo
        t0 = time.monotonic()
        n = await r2.stop(sid)
        run = (await asyncio.wait_for(r2.wait(rid), 10))["data"]
        return n, run, int(run["pid"]), time.monotonic() - t0

    n, run, pid, segundos = asyncio.run(escenario())
    assert n == 1
    assert run["status"] == "stopped"
    assert "error" not in run
    assert segundos < 8
    assert not _vivo(pid)


def test_la_cola_sobrevive_al_reinicio(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "1")
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[dict[str, Any], dict[str, Any], dict[str, int]]:
        a = await r1.start(sid, "uno")
        b = await r1.start(sid, "dos")
        await _hasta(lambda: _run(store, a).get("pid"))
        await _morir(r1)
        assert _run(store, b)["status"] == "queued"
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        resumen = await r2.recover()
        da = (await asyncio.wait_for(r2.wait(a), 15))["data"]
        db = (await asyncio.wait_for(r2.wait(b), 15))["data"]
        return da, db, resumen

    da, db, resumen = asyncio.run(escenario())
    assert (da["status"], db["status"]) == ("done", "done")
    assert resumen["encolados"] == 1
    stdins = [json.loads(x)["stdin"] for x in (tmp_path / "argv.jsonl").read_text().splitlines()]
    assert stdins == ["uno", "dos"]  # «dos» arranca después de que acabe «uno», una sola vez


@pytest.mark.parametrize("donde", ["respaldo", "plugin", "proyecto"])
def test_los_logs_no_pueden_ir_en_un_repo_que_se_sube(
    cfg: Config, store: Store, tmp_path: Path, donde: str
) -> None:
    cfg.runs_dir = tmp_path / "runs"  # tmp_path hace de repo en estos tests
    if donde == "respaldo":
        cfg.respaldo_repo = tmp_path
    elif donde == "plugin":
        cfg.plugin_dir = tmp_path
    else:
        cfg.scopes["web"].repo = tmp_path
    with pytest.raises(ValueError, match="no pueden ir dentro"):
        Runner(store, cfg, tmp_path, claude_bin=FAKE)


def test_limpieza_de_logs_viejos(cfg: Config, store: Store, tmp_path: Path) -> None:
    cfg.runs_dir.mkdir(parents=True, exist_ok=True)
    viejo = time.time() - timedelta(days=8).total_seconds()
    for nombre in ("viejo.jsonl", "viejo.err", "vivo.jsonl"):
        f = cfg.runs_dir / nombre
        f.write_text("x")
        os.utime(f, (viejo, viejo))
    (cfg.runs_dir / "nuevo.jsonl").write_text("x")
    store.set(
        "runs",
        "vivo",
        {"session": "s", "status": "queued", "log": str(cfg.runs_dir / "vivo.jsonl")},
        None,
    )
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    assert runner.limpiar_logs() == 2
    assert sorted(p.name for p in cfg.runs_dir.iterdir()) == ["nuevo.jsonl", "vivo.jsonl"]


def test_prefijo_systemd_mete_cada_run_en_su_scope() -> None:
    p = prefijo_systemd("1234-abcd")
    assert p[:3] == ["systemd-run", "--user", "--scope"]
    assert "--unit=bandeja-run-1234-abcd" in p
    assert p[-1] == "--"


def _empezada(store: Store, sid: str, **datos: Any) -> None:
    doc = store.get("sessions", sid)
    assert doc is not None
    store.update("sessions", sid, {"started": True, **datos}, doc["version"])


def _run_cortado(store: Store, cfg: Config, sid: str, rid: str = "rC") -> None:
    """Un run que estaba en marcha cuando se apagó el PC: su `claude` murió sin `result`."""
    log = cfg.runs_dir / f"{rid}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps({"type": "system", "subtype": "init"}) + "\n")
    muerto = subprocess.Popen(["true"])
    muerto.wait()
    store.set(
        "runs",
        rid,
        {
            "session": sid,
            "status": "running",
            "prompt": "haz la landing",
            "createdAt": "2026-11-20T10:00:00Z",
            "startedAt": datetime.now(UTC).isoformat(),
            "pid": muerto.pid,
            "pgid": muerto.pid,
            "log": str(log),
        },
        None,
    )


def test_tras_un_reinicio_la_sesion_cortada_sigue_sola_con_continue(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    _empezada(store, sid)
    _run_cortado(store, cfg, sid)
    r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)

    async def correr() -> tuple[dict[str, int], list[Any]]:
        resumen = await r2.recover()
        nuevos = [d for d in store.query("runs", [("session", "==", sid)]) if d["id"] != "rC"]
        for d in nuevos:
            await r2.wait(d["id"])
        return resumen, nuevos

    resumen, nuevos = asyncio.run(correr())
    assert resumen["continuados"] == 1
    assert _run(store, "rC")["status"] == "failed"
    assert len(nuevos) == 1
    nuevo = _run(store, nuevos[0]["id"])
    assert (nuevo["prompt"], nuevo["origen"], nuevo["status"]) == ("continue", "reinicio", "done")
    llamada = json.loads((tmp_path / "argv.jsonl").read_text().splitlines()[-1])
    assert llamada["stdin"] == "continue"
    assert "--resume" in llamada["argv"]


def test_si_ya_habia_un_mensaje_en_cola_no_se_anade_continue(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    _empezada(store, sid)
    _run_cortado(store, cfg, sid)
    store.set(
        "runs",
        "rCola",
        {
            "session": sid,
            "status": "queued",
            "prompt": "y luego esto",
            "createdAt": "2026-11-20T10:01:00Z",
        },
        None,
    )
    r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)

    async def correr() -> dict[str, int]:
        resumen = await r2.recover()
        await r2.wait("rCola")
        return resumen

    resumen = asyncio.run(correr())
    assert resumen["continuados"] == 0
    assert {d["id"] for d in store.query("runs", [("session", "==", sid)])} == {"rC", "rCola"}


@pytest.mark.parametrize(
    "sesion",
    [
        {"started": False},  # cortada antes del `init`: un «continue» abriría otra conversación
        {"started": True, "preguntaPendiente": {"toolUseId": "t1"}},  # espera los botones
    ],
)
def test_sin_continue_si_no_empezo_o_espera_una_pregunta(
    cfg: Config, store: Store, tmp_path: Path, sesion: dict[str, Any]
) -> None:
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    _empezada(store, sid, **sesion)
    _run_cortado(store, cfg, sid)
    r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    resumen = asyncio.run(r2.recover())
    assert (resumen["fallidos"], resumen["continuados"]) == (1, 0)
    assert len(store.query("runs", [("session", "==", sid)])) == 1


def test_un_run_que_acabo_bien_mientras_tanto_no_se_continua(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    _run_cortado(store, cfg, sid, "rOk")
    with (cfg.runs_dir / "rOk.jsonl").open("w") as log:  # acabó con su `result` antes de morir
        subprocess.run([FAKE, "--session-id", sid], input="", stdout=log, check=False)
    r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    resumen = asyncio.run(r2.recover())
    assert (resumen["cerrados"], resumen["continuados"]) == (1, 0)
    assert len(store.query("runs", [("session", "==", sid)])) == 1


# --- Mensajes que el usuario mandó a mitad del run ------------------------------------------


def test_reinicio_con_un_mensaje_ya_escrito_lo_responde_el_mismo_proceso(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El núcleo se reinicia (un despliegue) con un mensaje del usuario ya dentro del `claude`: el
    proceso lo lee igual y el núcleo nuevo parte el hilo en su sitio, sin relanzarlo."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "2")
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[dict[str, int], dict[str, Any], dict[str, Any], str]:
        a = await r1.start(sid, "uno")
        await _hasta(lambda: _run(store, a).get("pid"))
        await asyncio.sleep(0.5)
        b = await r1.start(sid, "dos")
        assert _run(store, b)["inyectado"] is True
        await _morir(r1)
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        resumen = await r2.recover()
        d1 = (await asyncio.wait_for(r2.wait(a), 15))["data"]
        d2 = (await asyncio.wait_for(r2.wait(b), 15))["data"]
        return resumen, d1, d2, b

    resumen, d1, d2, b = asyncio.run(escenario())
    assert resumen["readoptados"] == 1 and resumen["encolados"] == 0
    assert (d1["status"], d1["result"], d1["continuaEn"]) == ("done", "Hola", b)
    assert (d2["status"], d2["result"]) == ("done", "Respuesta a «dos»")
    assert d2["tokens"]["claude-sonnet-5-5"]["output"] == 20
    llamadas = (tmp_path / "argv.jsonl").read_text().splitlines()
    assert len(llamadas) == 1  # no se relanzó


def test_tras_un_reinicio_un_mensaje_nuevo_entra_en_el_mismo_proceso(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el reinicio (cada despliegue) cierra la entrada de `claude`, lo que el usuario escribe
    después espera a que acabe todo el trabajo en marcha. Con un mensaje largo, por si se parte."""
    monkeypatch.setenv("FAKE_CLAUDE_ESPERA_MENSAJE", "8")
    monkeypatch.setenv("FAKE_CLAUDE_VERSION", "2.1.354")
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    largo = "dos " + "ñ" * 200_000

    async def escenario() -> tuple[dict[str, Any], dict[str, Any], str]:
        a = await r1.start(sid, "uno")
        await _hasta(lambda: _run(store, a).get("pid"))
        await asyncio.sleep(0.5)
        await _morir(r1)
        # Como un run partido: su parte del log empieza después del `init` que dice la versión.
        doc = store.get("runs", a)
        assert doc is not None
        desde = Path(doc["data"]["log"]).stat().st_size
        store.update("runs", a, {"logDesde": desde}, doc["version"])
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        assert (await r2.recover())["readoptados"] == 1
        await _hasta(lambda: sid in r2._vivos)
        b = await r2.start(sid, largo)
        d1 = (await asyncio.wait_for(r2.wait(a), 5))["data"]
        return d1, (await asyncio.wait_for(r2.wait(b), 15))["data"], b

    d1, d2, b = asyncio.run(escenario())
    assert (d1["status"], d1["continuaEn"]) == ("done", b) and "tokens" in d1  # entró como «ya»
    assert d2["status"] == "done"
    assert any("Sobre «dos ñññ" in str(p.get("text")) for p in d2["steps"])
    assert len((tmp_path / "argv.jsonl").read_text().splitlines()) == 1  # no se relanzó
    assert not list(cfg.runs_dir.glob("*.in"))  # type: ignore[union-attr]


@pytest.mark.parametrize("sin_seguir", [False, True])
def test_reiniciar_justo_al_lanzar_no_pierde_el_mensaje(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sin_seguir: bool
) -> None:
    """Si el núcleo muere antes de que el proceso intermedio abra la entrada, o antes de empezar a
    seguir el run (`sin_seguir`), el prompt se pierde y la conversación se queda «trabajando» sin
    hacer nada."""
    lento = tmp_path / "lento.py"  # tarda en abrirla: el núcleo siempre muere antes
    lento.write_text(
        "import runpy, time\ntime.sleep(0.5)\n"
        f"runpy.run_path({entrada_viva.__file__!r}, run_name='__main__')\n"
    )
    monkeypatch.setattr(entrada_viva, "__file__", str(lento))
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    if sin_seguir:

        async def nunca(*_: Any, **__: Any) -> None:
            await asyncio.Event().wait()

        monkeypatch.setattr(r1, "_seguir", nunca)

    async def escenario() -> dict[str, Any]:
        a = await r1.start(sid, "uno")
        while not _run(store, a).get("pid"):
            await asyncio.sleep(0)
        for tarea in list(r1._workers.values()):  # sin la pausa de `_morir`
            tarea.cancel()
        await asyncio.gather(*r1._workers.values(), return_exceptions=True)
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        await r2.recover()
        return (await asyncio.wait_for(r2.wait(a), 10))["data"]

    assert asyncio.run(escenario())["status"] == "done"
    assert json.loads((tmp_path / "argv.jsonl").read_text().splitlines()[0])["stdin"] == "uno"


def test_en_macos_se_lanza_y_un_reinicio_no_deja_procesos_sueltos(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si se usan las llamadas de tuberías de Linux, en macOS falla cada conversación; y sin `/proc`
    cada reinicio dejaría un `claude` vivo esperando para siempre."""
    monkeypatch.delattr(fcntl, "F_SETPIPE_SZ", raising=False)
    monkeypatch.delattr(fcntl, "F_GETPIPE_SZ", raising=False)
    monkeypatch.setenv("FAKE_CLAUDE_ESPERA_MENSAJE", "60")
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> int:
        a = await r1.start(sid, "uno " + "x" * 5000)  # no cabe: lo escribe `_seguir`
        await _hasta(lambda: (tmp_path / "argv.jsonl").is_file())
        await _hasta(lambda: "tool_result" in Path(_run(store, a)["log"]).read_text())
        pid = int(_run(store, a)["pid"])
        await _morir(r1)
        monkeypatch.setattr("bandeja.runner.pid_vivo", lambda _: False)
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        monkeypatch.setattr(r2, "start", _nada)  # sin el «continue» automático
        await r2.recover()
        await _hasta(lambda: not _vivo(pid))
        return pid

    asyncio.run(escenario())
    assert not list(cfg.runs_dir.glob("*.in"))  # type: ignore[union-attr]


def test_reinicio_con_el_proceso_muerto_lee_solo_su_parte_del_log(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    """Un run que empezó a mitad de un proceso (`logDesde`) no se queda los pasos del anterior."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    cfg.runs_dir.mkdir(parents=True, exist_ok=True)
    log = cfg.runs_dir / "r1.jsonl"

    def texto(t: str) -> str:
        delta = {"type": "text_delta", "text": t}
        ev = {"type": "stream_event", "event": {"type": "content_block_delta", "delta": delta}}
        return json.dumps(ev) + "\n"

    antes = json.dumps({"type": "system", "subtype": "init"}) + "\n" + texto("del primero")
    eco = {"type": "user", "isReplay": True, "uuid": "r2", "message": {"content": "dos"}}
    resultado = {"type": "result", "subtype": "success", "is_error": False, "result": "fin"}
    despues = json.dumps(eco) + "\n" + texto("del segundo") + json.dumps(resultado) + "\n"
    log.write_text(antes + despues)
    hilo = {
        "session": sid,
        "status": "running",
        "prompt": "dos",
        "createdAt": "2026-11-24T10:00:00Z",
    }
    desde = len(antes.encode())
    store.set("runs", "r2", {**hilo, "log": str(log), "logDesde": desde, "pid": 0}, None)

    resumen = asyncio.run(runner.recover())
    run = _run(store, "r2")
    assert resumen["cerrados"] == 1
    assert run["status"] == "done"
    assert [p.get("text") for p in run["steps"]] == ["del segundo"]


def test_reinicio_tras_un_mensaje_a_mitad_no_mata_los_subagentes_que_ya_corrian(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el run empieza (`logDesde`) después del aviso de sus subagentes, un reinicio los daba por
    acabados: los mataba sin decirlo y el trabajo se quedaba parado hasta que alguien escribía."""
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "subagente")
    cfg.espera_fondo_s = 3
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[bool, dict[str, Any]]:
        a = await r1.start(sid, "uno")
        await _hasta(lambda: _run(store, a).get("log"))
        log = Path(_run(store, a)["log"])
        await _hasta(lambda: log.is_file() and b'"type": "result"' in log.read_bytes())
        await _morir(r1)
        crudo = log.read_bytes()
        desde = crudo.index(b"\n", crudo.index(b"background_tasks_changed")) + 1
        doc = store.get("runs", a)
        assert doc is not None
        store.update("runs", a, {"logDesde": desde}, doc["version"])
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        assert (await r2.recover())["readoptados"] == 1
        await asyncio.sleep(1.5)
        sigue = _run(store, a)["status"] == "running" and _vivo(_run(store, a)["pid"])
        return sigue, (await asyncio.wait_for(r2.wait(a), 15))["data"]

    sigue, run = asyncio.run(escenario())
    assert sigue
    assert [c["tipo"] for c in run["cortadas"]] == ["subagente"]  # y al vencer el tope, lo dice


def test_apagar_el_pc_con_un_subagente_en_marcha_lo_reanuda_solo(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    """Si el PC se apaga cuando Claude ya contestó pero su subagente seguía, el run se cerraba como
    acabado y nadie retomaba el trabajo. Se reanuda, y una sola vez."""
    cfg.auto_reanudar_espera_s = 0.05
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    cfg.runs_dir.mkdir(parents=True, exist_ok=True)
    log = cfg.runs_dir / "r1.jsonl"
    tarea = {"task_id": "s1", "task_type": "local_agent", "description": "Traducir la app"}
    eventos = [
        {"type": "system", "subtype": "init"},
        {"type": "system", "subtype": "background_tasks_changed", "tasks": [tarea]},
        {"type": "result", "subtype": "success", "is_error": False, "result": "en marcha"},
    ]
    log.write_text("".join(json.dumps(e) + "\n" for e in eventos))
    ahora = datetime.now(UTC).isoformat()
    hilo = {"session": sid, "status": "running", "prompt": "hola", "createdAt": ahora}
    store.set("runs", "r1", {**hilo, "log": str(log), "pid": 0}, None)

    async def escenario() -> dict[str, int]:
        resumen = await runner.recover()
        await _hasta(lambda: not runner._auto and not runner.busy(sid))
        return resumen

    assert asyncio.run(escenario())["reanudados"] == 1
    assert "Traducir la app" in _run(store, "r1")["reanudar"]
    otros = [d["data"] for d in store.query("runs", [("session", "==", sid)]) if d["id"] != "r1"]
    assert [r["origen"] for r in otros] == ["reanudar-auto"]


@pytest.mark.parametrize("muerto", [False, True])
def test_reinicio_tras_partir_el_hilo_no_cuenta_dos_veces_los_tokens(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    muerto: bool,
) -> None:
    """El hilo ya se partió (el run del mensaje está en marcha) y el núcleo se reinicia: el
    `result` final, que suma todo el proceso, se descuenta de lo ya repartido (`tokensBase`),
    tanto si el proceso sigue vivo como si murió mientras el núcleo estaba caído."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "1")
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP_TURNO", "2")
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")

    async def escenario() -> tuple[dict[str, Any], dict[str, Any]]:
        a = await r1.start(sid, "uno")
        await _hasta(lambda: _run(store, a).get("pid"))
        await asyncio.sleep(0.3)
        b = await r1.start(sid, "dos")
        await _hasta(lambda: _run(store, b)["status"] == "running")  # ya se partió
        assert _run(store, b)["tokensBase"]["claude-sonnet-5-5"]["output"] == 20
        await _morir(r1)
        if muerto:  # sin núcleo ya no sale solo (su entrada sigue abierta): muere tras contestar
            log = Path(_run(store, b)["log"])
            await _hasta(lambda: log.read_text().count('"type": "result"') == 2)
            os.killpg(_run(store, b)["pgid"], signal.SIGKILL)
            await _hasta(lambda: not _vivo(_run(store, b)["pid"]))
        r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        await r2.recover()
        return _run(store, a), (await asyncio.wait_for(r2.wait(b), 15))["data"]

    d1, d2 = asyncio.run(escenario())
    assert d1["tokens"]["claude-sonnet-5-5"]["output"] == 20
    assert (d2["status"], d2["result"]) == ("done", "Respuesta a «dos»")
    assert d2["tokens"]["claude-sonnet-5-5"]["output"] == 20  # 40 del proceso menos 20


@pytest.mark.parametrize(
    "basura", [b"\x00" * 7, b"\xff\xfe\x00", b"\x00\x00\x00\x00\x00\x00\x00\x00\x00"]
)
def test_una_linea_corrupta_en_el_log_no_tumba_el_arranque_ni_el_resto(
    cfg: Config, store: Store, tmp_path: Path, basura: bytes
) -> None:
    """Un log con una línea de bytes nulos o cortada (el núcleo o el PC murieron escribiendo) hacía
    saltar `UnicodeDecodeError` desde `recover()`: el núcleo no arrancaba, en bucle, y Cloudflare
    daba 502. La línea mala se salta y el run se cierra con lo que sí se leyó.
    """
    r1 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = r1.new_session("web", "x", None, "web-cto")
    log = cfg.runs_dir / "rX.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FAKE, "--session-id", sid], input="", stdout=log.open("w"), check=False)
    log.write_bytes(basura + b"\n" + log.read_bytes())
    muerto = subprocess.Popen(["true"])
    muerto.wait()
    store.set(
        "runs",
        "rX",
        {
            "session": sid,
            "status": "running",
            "prompt": "hola",
            "createdAt": "2026-11-20T10:00:00Z",
            "startedAt": datetime.now(UTC).isoformat(),
            "pid": muerto.pid,
            "pgid": muerto.pid,
            "log": str(log),
        },
        None,
    )
    r2 = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    resumen = asyncio.run(r2.recover())
    run = _run(store, "rX")
    assert resumen["cerrados"] == 1
    assert run["status"] == "done"
    assert run["result"] == "Hola"
