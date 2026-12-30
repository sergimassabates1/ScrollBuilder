"""Fiabilidad del runner: el worker no muere, la sesión colgada se corta y lo cortado se reanuda."""

import asyncio
import time
from pathlib import Path

import pytest

import bandeja.runner as mod
from bandeja.config import Config
from bandeja.runner import Runner
from bandeja.store import Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")


@pytest.fixture
def cfg(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Config:
    repo = tmp_path / "repo"
    repo.mkdir()
    plugin = tmp_path / "plugin"
    (plugin / "agents").mkdir(parents=True)
    (plugin / "agents" / "cto.md").write_text("x")
    (plugin / ".claude-plugin").mkdir()
    (plugin / ".claude-plugin" / "plugin.json").write_text('{"name": "mi-plugin"}')
    return Config.model_validate(
        {
            "plugin_dir": str(plugin),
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
def _entorno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(tmp_path / "argv.jsonl"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-no")
    monkeypatch.setattr(mod, "LATIDO_S", 0.2)  # la vigilancia mira cada 0,2 s, no cada 15
    monkeypatch.setattr(mod, "ESPERA_MUERTE_S", 0.3)  # el `claude` falso no sale solo


def _runner(cfg: Config, store: Store, tmp_path: Path) -> tuple[Runner, str]:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    return runner, runner.new_session("web", "x", None, "web-cto")


async def _correr(runner: Runner, sid: str, prompt: str = "hola") -> dict:  # type: ignore[type-arg]
    rid = await runner.start(sid, prompt)
    return (await asyncio.wait_for(runner.wait(rid), 25))["data"]  # type: ignore[no-any-return]


# --- 2. el worker no muere por una excepción suelta -------------------------------------------


def test_una_excepcion_antes_de_lanzar_falla_el_run_y_la_cola_sigue(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, sid = _runner(cfg, store, tmp_path)
    real = mod.argv_claude
    llamadas = []

    def rota(**kw):  # type: ignore[no-untyped-def]
        llamadas.append(1)
        if len(llamadas) == 1:
            raise RuntimeError("argv roto")
        return real(**kw)

    monkeypatch.setattr(mod, "argv_claude", rota)

    async def dos() -> tuple[dict, dict]:  # type: ignore[type-arg]
        r1 = await runner.start(sid, "uno")
        r2 = await runner.start(sid, "dos")
        a = (await asyncio.wait_for(runner.wait(r1), 25))["data"]
        b = (await asyncio.wait_for(runner.wait(r2), 25))["data"]
        return a, b

    primero, segundo = asyncio.run(dos())
    assert primero["status"] == "failed"
    assert "argv roto" in primero["error"]  # el motivo, visible en el chat
    assert segundo["status"] == "done"  # la cola de la sesión siguió


def test_una_excepcion_al_cerrar_no_deja_el_run_en_marcha(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, sid = _runner(cfg, store, tmp_path)
    real = runner._cerrar
    n = []

    def cerrar(*a, **kw):  # type: ignore[no-untyped-def]
        n.append(1)
        if len(n) == 1:
            raise RuntimeError("store bloqueado")
        return real(*a, **kw)

    monkeypatch.setattr(runner, "_cerrar", cerrar)
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "failed"
    assert "store bloqueado" in run["error"]


def test_si_ni_cerrar_funciona_el_run_no_queda_en_queued_ni_running(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, sid = _runner(cfg, store, tmp_path)

    def rota(*_a, **_k):  # type: ignore[no-untyped-def]
        raise RuntimeError("todo roto")

    monkeypatch.setattr(mod, "argv_claude", rota)
    monkeypatch.setattr(runner, "_cerrar", rota)
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "failed"
    assert "todo roto" in run["error"]


# --- 3a. sesión colgada ------------------------------------------------------------------------


def test_defecto_de_inactividad_y_de_espera_de_comandos() -> None:
    c = Config()
    assert c.sin_actividad_min == 20
    assert c.espera_comandos_s == 900


def test_sesion_sin_actividad_se_corta_y_se_puede_reanudar(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SILENCIO", "1")
    cfg.sin_actividad_min = 0.03  # 1,8 s
    runner, sid = _runner(cfg, store, tmp_path)
    t0 = time.monotonic()
    run = asyncio.run(_correr(runner, sid))
    assert time.monotonic() - t0 < 15  # no espera al tope de 24 h
    assert run["status"] == "failed"
    assert run["error"].lower().startswith("sin actividad desde ")
    assert run["cortadas"][0]["tipo"] == "sesion"  # la bandeja enseña «Reanudar»
    assert "Continúa donde lo dejaste" in run["reanudar"]
    ultimo = store.get("sessions", sid)["data"]["lastRun"]  # type: ignore[index]
    assert ultimo["status"] == "failed"  # y ya no figura como «trabajando»


def test_con_la_vigilancia_apagada_no_se_corta_por_inactividad(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SILENCIO", "1")
    cfg.sin_actividad_min = 0
    cfg.run_timeout_s = 2
    runner, sid = _runner(cfg, store, tmp_path)
    run = asyncio.run(_correr(runner, sid))
    assert run["error"] == "tiempo agotado"


def test_el_latido_avisa_sin_romper_la_lectura() -> None:
    async def lento():  # type: ignore[no-untyped-def]
        await asyncio.sleep(0.5)
        yield 5, b"a"
        yield 9, b"b"

    async def todo() -> list[tuple[int, bytes]]:
        return [x async for x in mod._con_latido(lento(), 0.1)]

    visto = asyncio.run(todo())
    assert visto.count(mod._LATIDO) >= 2
    assert [x for x in visto if x != mod._LATIDO] == [(5, b"a"), (9, b"b")]


# --- 3b. errores de la API ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "API Error: Can't reach the API server — check your internet or DNS (EAI_AGAIN)",
        "API Error: Connection dropped (ECONNRESET)",
        "API Error: 529 overloaded_error",
        "Prompt is too long",
    ],
)
def test_un_error_de_la_api_acaba_fallido_y_reanudable(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, texto: str
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", texto)
    runner, sid = _runner(cfg, store, tmp_path)
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "failed"
    assert run["error"] == texto
    assert run["cortadas"][0]["tipo"] == "sesion"
    assert run["reanudar"].startswith("La sesión se cortó")
    assert store.get("sessions", sid)["data"]["lastRun"]["status"] == "failed"  # type: ignore[index]


def test_un_error_con_un_comando_de_fondo_no_espera_a_que_acabe(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un `result` con error no se retoma solo: con solo comandos vivos no hay nada que esperar."""
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", "API Error: Connection dropped (ECONNRESET)")
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "comando")
    cfg.espera_comandos_s = 30
    runner, sid = _runner(cfg, store, tmp_path)
    t0 = time.monotonic()
    run = asyncio.run(_correr(runner, sid))
    assert time.monotonic() - t0 < 10
    assert run["status"] == "failed"
    assert [c["tipo"] for c in run["cortadas"]] == ["comando"]  # se ofrece reanudarlo


def test_un_error_con_un_subagente_de_fondo_le_deja_terminar(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un subagente que iba bien no se mata por un error pasajero de la API: se le espera (hasta
    `espera_fondo_s`) y, si no acaba, el run queda reanudable con él en la lista de lo cortado."""
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", "API Error: Connection dropped (ECONNRESET)")
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "subagente")
    cfg.espera_fondo_s = 2
    runner, sid = _runner(cfg, store, tmp_path)
    t0 = time.monotonic()
    run = asyncio.run(_correr(runner, sid))
    assert time.monotonic() - t0 >= 1.9  # esperó al subagente en vez de matarlo al instante
    assert run["status"] == "failed"
    assert [c["tipo"] for c in run["cortadas"]] == ["subagente"]
    assert "servidor de pruebas" in run["reanudar"]


def test_un_fallo_de_instalacion_no_ofrece_reanudar(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin="/no/existe/claude")
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "failed"
    assert "reanudar" not in run


# --- 4. comandos en segundo plano --------------------------------------------------------------


def test_comando_de_fondo_cortado_se_ofrece_para_reanudar_con_aviso(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "comando")
    monkeypatch.setenv("FAKE_CLAUDE_FONDO_DESC", "uv run pytest -q")  # un comando finito
    cfg.espera_comandos_s = 1
    runner, sid = _runner(cfg, store, tmp_path)
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "done"
    (corte,) = run["cortadas"]
    assert corte["tipo"] == "comando"
    assert "uv run pytest" in corte["descripcion"]
    assert "tardó más de" in corte["descripcion"] and "se cortó" in corte["descripcion"]
    assert "uv run pytest" in run["reanudar"]
    assert "espera a que termine" not in run["reanudar"]  # no se manda esperar un comando
    assert run["comandosCortados"][0]["id"] == "c1"


def test_el_comando_finito_que_sigue_sacando_salida_se_espera_mas(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "comando")
    monkeypatch.setenv("FAKE_CLAUDE_FONDO_DESC", "uv run pytest -q")
    cfg.espera_comandos_s = 1
    cfg.espera_fondo_s = 4  # tope duro de la espera
    runner, sid = _runner(cfg, store, tmp_path)
    monkeypatch.setattr(
        runner, "_salida_de_comandos", lambda _s, _f: {"c1": (time.monotonic(), "compilando…")}
    )
    t0 = time.monotonic()
    run = asyncio.run(_correr(runner, sid))
    espera = time.monotonic() - t0
    assert 3.5 < espera < 12  # más que el segundo del tope, y cortado en el tope duro
    assert run["cortadas"][0]["tipo"] == "comando"


def test_el_comando_sin_salida_se_corta_en_su_tope(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "comando")
    monkeypatch.setenv("FAKE_CLAUDE_FONDO_DESC", "uv run pytest -q")
    cfg.espera_comandos_s = 1
    cfg.espera_fondo_s = 30
    runner, sid = _runner(cfg, store, tmp_path)
    monkeypatch.setattr(runner, "_salida_de_comandos", lambda _s, _f: {})
    t0 = time.monotonic()
    asyncio.run(_correr(runner, sid))
    assert time.monotonic() - t0 < 8


def test_un_servidor_de_fondo_no_retiene_el_run_ni_se_ofrece_reanudar(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un `npm run dev` no se espera `espera_comandos_s` aunque escriba logs."""
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "comando")
    monkeypatch.setenv("FAKE_CLAUDE_FONDO_DESC", "npm run dev")
    cfg.espera_comandos_s = 60
    cfg.espera_servidores_s = 1
    runner, sid = _runner(cfg, store, tmp_path)
    monkeypatch.setattr(  # un servidor escribe logs sin parar: no por eso se le espera más
        runner, "_salida_de_comandos", lambda _s, _f: {"c1": (time.monotonic(), "GET /")}
    )
    t0 = time.monotonic()
    run = asyncio.run(_correr(runner, sid))
    assert time.monotonic() - t0 < 8
    assert run["status"] == "done"
    assert "cortadas" not in run and "reanudar" not in run  # no se ofrece
    assert run["comandosCortados"][0]["id"] == "c1"  # pero queda anotado


def test_un_servidor_que_lo_delata_su_salida_pasa_al_tope_corto(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un comando con un nombre que no dice nada, pero que escribe «Listening on…», es un servidor."""
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "comando")
    monkeypatch.setenv("FAKE_CLAUDE_FONDO_DESC", "./lanzar-demo.sh")
    cfg.espera_comandos_s = 60
    cfg.espera_servidores_s = 1
    runner, sid = _runner(cfg, store, tmp_path)
    monkeypatch.setattr(
        runner,
        "_salida_de_comandos",
        lambda _s, _f: {"c1": (time.monotonic(), "INFO: Listening on http://127.0.0.1:8000")},
    )
    t0 = time.monotonic()
    run = asyncio.run(_correr(runner, sid))
    assert time.monotonic() - t0 < 8
    assert "cortadas" not in run


@pytest.mark.parametrize(
    ("comando", "salida", "servidor"),
    [
        ("npm run dev", "", True),
        ("pnpm start", "", True),
        ("python3 -m http.server 8000", "", True),
        ("uvicorn app:app --port 8000", "", True),
        ("tail -f /tmp/x.log", "", True),
        ("npx vite --host", "", True),
        ("./demo.sh", "Server running on http://localhost:3000", True),
        ("./demo.sh", "VITE ready in 312 ms\n  Local: http://localhost:5173/", True),
        ("uv run pytest -q -m 'not navegador'", "", False),
        ("npm run build", "", False),
        ("npm test", "", False),
        ('until grep -q "passed" /tmp/log; do sleep 5; done', "", False),
        ("git add -A && git commit -q -m 'x'", "", False),
        ("./build.sh", "compilando 12/40", False),
    ],
)
def test_criterio_de_servidor(comando: str, salida: str, servidor: bool) -> None:
    assert mod.es_servidor(comando, salida) is servidor


def test_comando_y_subagente_a_la_vez_se_espera_al_subagente(
    cfg: Config,
) -> None:
    """El tope mixto: con un subagente vivo manda `espera_fondo_s`; con un finito, el de comandos;
    solo con servidores, el corto."""
    cfg.espera_fondo_s, cfg.espera_comandos_s, cfg.espera_servidores_s = 3600, 900, 60
    sub = {"id": "a", "tipo": "subagente", "descripcion": "x"}
    fin = {"id": "b", "tipo": "comando", "descripcion": "uv run pytest"}
    srv = {"id": "c", "tipo": "comando", "descripcion": "npm run dev"}
    assert mod._tope_fondo(cfg, [sub, srv]) == 3600
    assert mod._tope_fondo(cfg, [fin, srv]) == 900
    assert mod._tope_fondo(cfg, [srv]) == 60
    assert (
        mod._tope_fondo(cfg, [{**fin, "descripcion": "./x.sh"}], {"b"}) == 60
    )  # lo delató su salida


def test_un_subagente_vivo_y_callado_no_se_corta_por_inactividad(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con un subagente de fondo vivo, la vigilancia usa el tope largo: no «sin actividad»."""
    monkeypatch.setenv("FAKE_CLAUDE_SILENCIO", "1")
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "subagente")
    cfg.sin_actividad_min = 0.03  # 1,8 s
    cfg.run_timeout_s = 4
    runner, sid = _runner(cfg, store, tmp_path)
    run = asyncio.run(_correr(runner, sid))
    assert run["error"] == "tiempo agotado"  # y no «Sin actividad desde…»


def test_salida_de_comandos_lee_el_fichero_de_salida_de_la_tarea(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, _ = _runner(cfg, store, tmp_path)
    monkeypatch.setattr(mod.tempfile, "gettempdir", lambda: str(tmp_path))
    import os

    tareas = tmp_path / f"claude-{os.getuid()}" / "-repo" / "sesion-1" / "tasks"
    tareas.mkdir(parents=True)
    fondo = [{"id": "c1", "tipo": "comando", "descripcion": "x"}]
    assert runner._salida_de_comandos("sesion-1", fondo) == {}  # sin fichero
    (tareas / "c1.output").write_text("hola\nListening on http://127.0.0.1:1")
    visto = runner._salida_de_comandos("sesion-1", fondo)
    mono, cola = visto["c1"]
    assert abs(mono - time.monotonic()) < 5 and "Listening on" in cola
    assert runner._salida_de_comandos("sesion-1", [{"id": "../x", "tipo": "comando"}]) == {}  # type: ignore[list-item]


# --- 5. reanudación automática: lo que se corta sigue solo ---------------------------------------


async def _con_auto(runner: Runner, sid: str, espera: float = 3.0) -> list[dict]:  # type: ignore[type-arg]
    """Lanza un mensaje y espera a que acaben también las reanudaciones automáticas que cuelgan."""
    rid = await runner.start(sid, "hola")
    await asyncio.wait_for(runner.wait(rid), 25)
    fin = time.monotonic() + espera
    while time.monotonic() < fin and (runner._auto or runner.busy(sid)):
        await asyncio.sleep(0.05)
    runs = runner.store.query("runs", [("session", "==", sid)])
    return [d["data"] for d in sorted(runs, key=lambda d: d["data"]["createdAt"])]


def _auto(cfg: Config, max_: int = 2) -> None:
    cfg.auto_reanudar_max = max_
    cfg.auto_reanudar_espera_s = 0.05


def test_un_comando_cortado_se_reanuda_solo(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FONDO", "comando")
    monkeypatch.setenv("FAKE_CLAUDE_FONDO_DESC", "uv run pytest -q")
    cfg.espera_comandos_s = 1
    _auto(cfg, 1)
    runner, sid = _runner(cfg, store, tmp_path)
    runs = asyncio.run(_con_auto(runner, sid, 15))
    assert len(runs) == 2  # el original y una única reanudación (tope 1)
    assert runs[1]["origen"] == "reanudar-auto"
    assert runs[1]["prompt"] == runs[0]["reanudar"]  # el mismo texto que el botón
    assert "Reanudada sola" in runs[1]["display"]
    assert store.get("sessions", sid)["data"]["autoReanudaciones"] == 1  # type: ignore[index]


def test_una_sesion_cortada_por_error_se_reanuda_con_tope(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", "API Error: Connection dropped (ECONNRESET)")
    _auto(cfg, 2)
    runner, sid = _runner(cfg, store, tmp_path)
    runs = asyncio.run(_con_auto(runner, sid, 15))
    assert [r.get("origen") for r in runs] == [None, "reanudar-auto", "reanudar-auto"]
    assert runs[-1]["reanudar"]  # tras el tope, solo queda el botón


@pytest.mark.parametrize(
    "error",
    [
        "Failed to authenticate: this login reached its time limit and cannot be renewed",
        "usage limit reached",
    ],
)
def test_login_caducado_o_limite_de_uso_no_se_reintenta(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: str
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", error)
    _auto(cfg)
    runner, sid = _runner(cfg, store, tmp_path)
    runs = asyncio.run(_con_auto(runner, sid, 1))
    assert len(runs) == 1


def test_la_persona_que_para_o_se_adelanta_no_dispara_la_reanudacion(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", "API Error: Connection dropped (ECONNRESET)")
    cfg.auto_reanudar_max = 2
    cfg.auto_reanudar_espera_s = 0.6
    runner, sid = _runner(cfg, store, tmp_path)

    async def prueba() -> list[dict]:  # type: ignore[type-arg]
        rid = await runner.start(sid, "hola")
        await asyncio.wait_for(runner.wait(rid), 25)
        monkeypatch.delenv("FAKE_CLAUDE_API_ERROR")
        propio = await runner.start(sid, "sigue tú")  # la persona escribe antes de la espera
        await asyncio.wait_for(runner.wait(propio), 25)
        await asyncio.sleep(1.5)
        docs = runner.store.query("runs", [("session", "==", sid)])
        return [d["data"] for d in docs]

    runs = asyncio.run(prueba())
    assert len(runs) == 2 and all(r.get("origen") != "reanudar-auto" for r in runs)


def test_un_run_limpio_pone_a_cero_los_intentos(cfg: Config, store: Store, tmp_path: Path) -> None:
    _auto(cfg)
    runner, sid = _runner(cfg, store, tmp_path)
    store.update("sessions", sid, {"autoReanudaciones": 2}, store.get("sessions", sid)["version"])  # type: ignore[index]
    asyncio.run(_correr(runner, sid))
    assert store.get("sessions", sid)["data"]["autoReanudaciones"] == 0  # type: ignore[index]


LIMITES = (
    "usage limit reached",
    "You've hit your limit · resets 3:45pm",
    "You've hit your session limit · resets 3:45pm",
    "You've hit your weekly limit · resets Mon 12:00am",
    "You've hit your Opus limit · resets 3:45pm",
    "You've hit your Sonnet limit · resets 3:45pm",
    "You've hit your monthly spend limit · raise it at https://claude.ai/settings/usage",
    # Lo que escribe `claude` 2.1.358 con el límite de sesión.
    "You've hit your 5-hour limit · resets 6:15pm (Europe/Madrid)",
)


def test_un_freno_pasajero_del_servicio_no_es_el_limite_de_la_persona() -> None:
    texto = (
        "API Error: Server is temporarily limiting requests (not your usage limit) · rate limited"
    )
    assert not mod._reintentar_no_sirve(texto)


@pytest.mark.parametrize("texto", LIMITES)
def test_con_un_limite_de_uso_no_se_reintenta_sola(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, texto: str
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", texto)
    _auto(cfg)
    runner, sid = _runner(cfg, store, tmp_path)
    (run,) = asyncio.run(_con_auto(runner, sid, 1))  # un solo envío
    assert run["status"] == "failed"
    assert run["reanudar"]  # el botón sigue ahí para cuando se renueve
    assert mod.fallo_de_instalacion(run) == mod.INSTALACION


def test_un_corte_de_red_se_sigue_reintentando(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", "API Error: Connection error (ECONNRESET)")
    _auto(cfg)
    runner, sid = _runner(cfg, store, tmp_path)
    runs = asyncio.run(_con_auto(runner, sid, 15))
    assert len(runs) == 3  # el envío y los dos reintentos del tope
    assert mod.fallo_de_instalacion(runs[-1]) is None


def test_un_turno_que_tarda_en_cerrarse_no_pierde_la_reanudacion(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con el equipo cargado, la espera vence con el turno anterior aún cerrándose."""
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", "API Error: Connection error (ECONNRESET)")
    _auto(cfg)
    runner, sid = _runner(cfg, store, tmp_path)

    async def foto_lenta(session_id: str, tipo: str) -> None:
        if tipo == "turno":
            await asyncio.sleep(0.5)

    monkeypatch.setattr(runner, "_foto", foto_lenta)
    assert len(asyncio.run(_con_auto(runner, sid, 15))) == 3


def test_auto_reanudar_max_cero_la_apaga(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", "API Error: Connection dropped (ECONNRESET)")
    _auto(cfg, 0)
    runner, sid = _runner(cfg, store, tmp_path)
    assert len(asyncio.run(_con_auto(runner, sid, 1))) == 1


def test_un_reinicio_del_nucleo_no_pierde_la_reanudacion_pendiente(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", "API Error: Connection dropped (ECONNRESET)")
    cfg.auto_reanudar_max = 0  # la primera instancia no la programa: es como si se hubiera caído
    runner, sid = _runner(cfg, store, tmp_path)
    asyncio.run(_correr(runner, sid))
    monkeypatch.delenv("FAKE_CLAUDE_API_ERROR")
    cfg.auto_reanudar_max = 2
    cfg.auto_reanudar_espera_s = 0.05
    nuevo = Runner(store, cfg, tmp_path, claude_bin=FAKE)  # el núcleo arranca otra vez

    async def prueba() -> tuple[dict, list[dict]]:  # type: ignore[type-arg]
        resumen = await nuevo.recover()
        fin = time.monotonic() + 15
        while time.monotonic() < fin and (nuevo._auto or nuevo.busy(sid)):
            await asyncio.sleep(0.05)
        runs = [d["data"] for d in store.query("runs", [("session", "==", sid)])]
        return resumen, runs

    resumen, runs = asyncio.run(prueba())
    assert resumen["reanudados"] == 1
    assert sorted(r.get("origen") or "" for r in runs) == ["", "reanudar-auto"]


@pytest.mark.parametrize(
    "campo", ["launcher", "review", "juez", "juezRetro", "hiddenAt", "preguntaPendiente"]
)
def test_no_se_reanudan_las_del_lanzador_revision_juez_ocultas_ni_con_pregunta_pendiente(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, campo: str
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", "API Error: Connection dropped (ECONNRESET)")
    cfg.auto_reanudar_max = 2
    cfg.auto_reanudar_espera_s = 0.5
    runner, sid = _runner(cfg, store, tmp_path)

    async def prueba() -> int:
        rid = await runner.start(sid, "hola")
        await asyncio.wait_for(runner.wait(rid), 25)
        doc = store.get("sessions", sid)
        valor = {"id": "q"} if campo == "preguntaPendiente" else True
        store.update("sessions", sid, {campo: valor}, doc["version"])  # type: ignore[index]
        await asyncio.sleep(1.5)
        return len(store.query("runs", [("session", "==", sid)]))

    assert asyncio.run(prueba()) == 1


def test_parar_la_sesion_no_la_reanuda(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SILENCIO", "1")
    cfg.auto_reanudar_max = 2
    cfg.auto_reanudar_espera_s = 0.2
    runner, sid = _runner(cfg, store, tmp_path)

    async def prueba() -> list[dict]:  # type: ignore[type-arg]
        rid = await runner.start(sid, "hola")
        await asyncio.sleep(1.0)
        await runner.stop(sid)
        await asyncio.wait_for(runner.wait(rid), 25)
        await asyncio.sleep(1.0)
        return [d["data"] for d in store.query("runs", [("session", "==", sid)])]

    runs = asyncio.run(prueba())
    assert len(runs) == 1 and runs[0]["status"] == "stopped"
