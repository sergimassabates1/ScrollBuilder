"""«Enviar cuando se renueve»: un toque, un envío, y nada sin toque."""

import asyncio
import time
from pathlib import Path

import pytest

import bandeja.renovacion as renovacion
from bandeja.config import Config
from bandeja.runner import Runner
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
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path_factory.mktemp("estado") / "runs"),
        }
    )


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


@pytest.fixture(autouse=True)
def _rapido(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(renovacion, "MARGEN_S", 0.0)
    monkeypatch.setattr(renovacion, "PASO_S", 0.05)
    monkeypatch.setattr(renovacion, "OCUPADA_S", 0.05)


def _runner(cfg: Config, store: Store, tmp_path: Path) -> Runner:
    cfg.auto_reanudar_espera_s = 0.05
    return Runner(store, cfg, tmp_path, claude_bin=FAKE)


def _limite(monkeypatch: pytest.MonkeyPatch, tipo: str = "five_hour", en: int = 6) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_LIMITE", f"{tipo}:{int(time.time()) + en}")


def _runs(store: Store, sid: str) -> list[dict]:  # type: ignore[type-arg]
    docs = store.query("runs", [("session", "==", sid)])
    return sorted((d["data"] | {"id": d["id"]} for d in docs), key=lambda d: d["createdAt"])


async def _chocar(runner: Runner, sid: str, prompt: str = "haz el encargo") -> str:
    rid = await runner.start(sid, prompt)
    await asyncio.wait_for(runner.wait(rid), 25)
    return rid


async def _asentar(runner: Runner, sid: str, segundos: float) -> None:
    await asyncio.sleep(segundos)
    fin = time.monotonic() + 20
    while time.monotonic() < fin and (runner.al_renovar.esperas or runner.busy(sid)):
        await asyncio.sleep(0.05)


def _sesion(runner: Runner) -> str:
    return runner.new_session("web", "x", None, "web-cto")


def test_el_run_guarda_el_limite_y_sin_toque_no_se_manda_nada(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _limite(monkeypatch, en=4)
    runner = _runner(cfg, store, tmp_path)
    sid = _sesion(runner)

    async def prueba() -> None:
        await _chocar(runner, sid)
        await asyncio.sleep(4.5)  # ya pasó la renovación

    asyncio.run(prueba())
    (run,) = _runs(store, sid)
    assert run["status"] == "failed"
    assert run["limite"]["tipo"] == "five_hour"
    assert run["limite"]["sePuedeEsperar"] is True
    assert run["limite"]["hasta"].endswith("Z")


@pytest.mark.parametrize("tipo", ["five_hour", "seven_day", "seven_day_opus"])
def test_con_un_toque_el_encargo_acaba_tras_la_renovacion(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tipo: str
) -> None:
    _limite(monkeypatch, tipo)
    runner = _runner(cfg, store, tmp_path)
    sid = _sesion(runner)

    async def prueba() -> None:
        rid = await _chocar(runner, sid)
        al = runner.al_renovar.programar(sid, rid)
        # el segundo toque llega en otro segundo: sigue siendo la misma espera y la misma carta
        with monkeypatch.context() as otro:
            otro.setattr(renovacion, "_ahora", lambda: "2000-01-01T00:00:00Z")
            assert runner.al_renovar.programar(sid, rid) == al  # dos toques, un envío
        monkeypatch.delenv("FAKE_CLAUDE_LIMITE")
        await asyncio.sleep(0.3)
        assert len(_runs(store, sid)) == 1  # aún no es la hora
        await _asentar(runner, sid, 6.5)

    asyncio.run(prueba())
    _, segundo = _runs(store, sid)
    assert segundo["status"] == "done"
    assert segundo["origen"] == "al-renovar"
    assert "renovarse" in segundo["display"]
    assert "alRenovar" not in store.get("sessions", sid)["data"]  # type: ignore[index]


def test_la_espera_sobrevive_a_un_reinicio(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _limite(monkeypatch)
    primero = _runner(cfg, store, tmp_path)
    sid = _sesion(primero)

    async def antes() -> None:
        primero.al_renovar.programar(sid, await _chocar(primero, sid))

    asyncio.run(antes())  # al cerrar el bucle se pierde la espera en memoria
    monkeypatch.delenv("FAKE_CLAUDE_LIMITE")
    nuevo = _runner(cfg, store, tmp_path)

    async def despues() -> None:
        assert (await nuevo.recover())["alRenovar"] == 1
        await _asentar(nuevo, sid, 6.5)

    asyncio.run(despues())
    assert [r["status"] for r in _runs(store, sid)] == ["failed", "done"]


def test_si_al_renovarse_vuelve_a_chocar_no_se_programa_otro(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _limite(monkeypatch, en=4)
    runner = _runner(cfg, store, tmp_path)
    sid = _sesion(runner)

    async def prueba() -> None:
        runner.al_renovar.programar(sid, await _chocar(runner, sid))
        await _asentar(runner, sid, 6.5)
        await asyncio.sleep(1)

    asyncio.run(prueba())
    assert [r["status"] for r in _runs(store, sid)] == ["failed", "failed"]
    assert "alRenovar" not in store.get("sessions", sid)["data"]  # type: ignore[index]


@pytest.mark.parametrize("como", ["anular", "seguir"])
def test_deshacerlo_o_seguir_la_conversacion_anula_el_envio(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    _limite(monkeypatch)
    runner = _runner(cfg, store, tmp_path)
    sid = _sesion(runner)

    async def prueba() -> None:
        runner.al_renovar.programar(sid, await _chocar(runner, sid))
        monkeypatch.delenv("FAKE_CLAUDE_LIMITE")
        if como == "anular":
            runner.al_renovar.anular(sid)
        else:
            await _chocar(runner, sid, "ya puedo")
        await _asentar(runner, sid, 6.5)

    asyncio.run(prueba())
    assert all(r.get("origen") != "al-renovar" for r in _runs(store, sid))


@pytest.mark.parametrize("que", ["gasto", "sin_hora", "automatica"])
def test_cuando_esperar_no_vale_no_hay_toque(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, que: str
) -> None:
    if que == "sin_hora":
        monkeypatch.setenv("FAKE_CLAUDE_LIMITE", "five_hour")
    else:
        _limite(monkeypatch, "overage" if que == "gasto" else "five_hour")
    runner = _runner(cfg, store, tmp_path)
    sid = _sesion(runner)
    if que == "automatica":
        runner._actualizar("sessions", sid, {"launcher": "tarea"})

    async def prueba() -> None:
        rid = await _chocar(runner, sid)
        with pytest.raises(renovacion.NoSePuede):
            runner.al_renovar.programar(sid, rid)

    asyncio.run(prueba())
    (run,) = _runs(store, sid)
    assert run["limite"]["sePuedeEsperar"] is False


def _cartas(store: Store) -> list[dict]:  # type: ignore[type-arg]
    return renovacion.tarjetas(store, None)


def test_la_carta_espera_sin_contar_y_acaba_contestada(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _limite(monkeypatch, en=4)
    runner = _runner(cfg, store, tmp_path)
    sid = _sesion(runner)

    async def prueba() -> None:
        rid = await _chocar(runner, sid)
        assert _cartas(store) == []  # sin toque no hay nada en el Feed
        runner.al_renovar.programar(sid, rid)
        (carta,) = _cartas(store)
        assert (carta["estado"], carta["espera"]) == ("esperando", True)
        assert carta["encargo"] == "haz el encargo" and carta["hasta"]
        monkeypatch.delenv("FAKE_CLAUDE_LIMITE")
        await _asentar(runner, sid, 4.5)

    asyncio.run(prueba())
    (carta,) = _cartas(store)
    assert carta["estado"] == "contestado" and "espera" not in carta
    assert carta["encargo"] == "haz el encargo"


def test_si_al_renovarse_vuelve_a_chocar_la_carta_dice_que_no_salio(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _limite(monkeypatch, en=4)
    runner = _runner(cfg, store, tmp_path)
    sid = _sesion(runner)

    async def prueba() -> None:
        rid = await _chocar(runner, sid)
        _limite(monkeypatch, "seven_day", en=600)  # lo siguiente vuelve a chocar
        runner.al_renovar.programar(sid, rid)
        await _asentar(runner, sid, 4.5)

    asyncio.run(prueba())
    (carta,) = _cartas(store)
    assert carta["estado"] == "fallo" and carta["hasta"]
    assert not runner.al_renovar.esperas  # no se programa solo


def test_el_limite_de_gasto_se_distingue(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _limite(monkeypatch, "overage", en=600)
    runner = _runner(cfg, store, tmp_path)
    sid = _sesion(runner)
    asyncio.run(_chocar(runner, sid))
    (run,) = _runs(store, sid)
    assert run["limite"]["gasto"] is True and run["limite"]["sePuedeEsperar"] is False


def test_visto_quita_la_carta(store: Store, cfg: Config) -> None:
    from starlette.applications import Starlette
    from starlette.testclient import TestClient

    from bandeja.extensiones import Extension, Nucleo

    store.set("sessions", "s1", {"scope": "web", "renovado": {"run": "r1", "nuevo": ""}}, None)
    assert [c["estado"] for c in _cartas(store)] == ["fallo"]
    nucleo = Nucleo.__new__(Nucleo)
    object.__setattr__(nucleo, "store", store)
    object.__setattr__(nucleo, "protegido", lambda escribe: lambda f: f)
    ext = renovacion.enganchar(lambda _cfg: Extension(nombre="x"))(cfg)
    assert ext.rutas is not None
    with TestClient(Starlette(routes=ext.rutas(nucleo))) as c:
        assert c.post("/api/al-renovar/s1/visto").status_code == 200
    assert _cartas(store) == []
