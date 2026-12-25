"""El círculo de «En directo» y el límite por proyecto, con el runner de verdad y un `claude` falso."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from bandeja import circulo, circulo_historia
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.circulo_ext import extension
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro
from bandeja.runner import Runner
from bandeja.store import Store

FAKE = Path(__file__).parent / "fixtures" / "fake_claude.py"
AHORA = datetime(2026, 1, 7, 12, tzinfo=UTC)


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    for pid in ("web", "tienda"):
        (tmp_path / pid).mkdir()
    return Config.model_validate(
        {
            "hosts": ["testserver"],
            "data_dir": str(tmp_path / "datos"),
            "auth_path": str(tmp_path / "auth.json"),
            "proyectos": {
                "web": {"repo": str(tmp_path / "web"), "name": "Mi web"},
                "tienda": {"repo": str(tmp_path / "tienda"), "name": "Tienda"},
            },
        }
    )


def test_con_el_limite_alcanzado_no_se_lanza_claude_y_al_subirlo_si(
    cfg: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el límite no frena el lanzamiento, la persona pone un tope y sigue gastando igual."""
    argv = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(argv))
    store = Store(tmp_path / "t.db")
    runner = Runner(store, cfg, tmp_path, claude_bin=str(FAKE), registro=Registro([extension(cfg)]))

    def llamadas() -> int:
        return len(argv.read_text().splitlines()) if argv.exists() else 0

    async def pedir(pid: str) -> dict[str, object]:
        sid = runner.new_session(pid, "x", None, pid)
        rid = await runner.start(sid, "hola")
        return (await runner.wait(rid))["data"]

    async def guion() -> None:
        assert (await pedir("web"))["status"] == "done"
        gastado = circulo.consumo(store, datetime.now(UTC))["web"]
        assert gastado > 0
        circulo.fijar(cfg, store, "web", gastado)  # justo al tope
        antes = llamadas()
        frenado = await pedir("web")
        assert frenado["status"] == "failed" and llamadas() == antes
        assert "«Mi web»" in json.dumps(frenado, ensure_ascii=False)
        assert (await pedir("tienda"))["status"] == "done"  # el límite es de su proyecto
        circulo.fijar(cfg, store, "web", gastado * 10)
        assert (await pedir("web"))["status"] == "done"

    asyncio.run(guion())


def test_el_gasto_es_el_de_la_semana_y_ponderado(cfg: Config, tmp_path: Path) -> None:
    """Si se suma lo de semanas pasadas o sin pesos, el límite salta cuando no toca."""
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s", {"scope": "web"}, None)
    tokens = {"claude-opus-5-5": {"input": 500_000, "output": 0, "cacheRead": 10_000_000}}
    for rid, cuando in (("hoy", AHORA), ("vieja", AHORA - timedelta(days=8))):
        run = {"session": "s", "createdAt": cuando.isoformat(), "tokens": tokens}
        store.set("runs", rid, run, None)
    # Opus pesa 2 y la caché leída 0,05: 2 · (0,5 M + 0,05 · 10 M) = 2 M
    assert circulo.consumo(store, AHORA) == {"web": pytest.approx(2.0)}


def test_las_tareas_de_cualquiera_salen_en_su_estado(tmp_path: Path) -> None:
    """Si las tareas sin equipo detrás (`owner` «yo») se descartan, una instalación nueva ve el
    círculo vacío; si una «en curso» sin proceso cuenta como en curso, miente."""
    store = Store(tmp_path / "t.db")
    for id_, t in {
        "T-1": {"status": "frontier"},
        "T-2": {"status": "pending", "blockedBy": ["T-1"]},
        "T-3": {"status": "running", "lane": {"by": "yo", "beatAt": "2026-01-01T00:00:00Z"}},
        "T-4": {"status": "running", "lane": {"by": "claude", "beatAt": "2026-01-07T11:00:00Z"}},
        "T-5": {"status": "done"},
    }.items():
        store.set("tasks", id_, {"scope": "web", "title": id_, **t}, None)
    vistas = {x["i"]: (x["e"], x["w"], x.get("sp")) for x in circulo.tareas(store, AHORA)}
    assert vistas == {
        "T-1": ("n", "yo", None),
        "T-2": ("b", "yo", None),
        "T-3": ("a", "yo", None),  # lo tuyo parado espera, pero no es «sin proceso»
        "T-4": ("r", "claude", None),
    }


def test_la_marca_sin_proceso_es_la_de_la_lista(tmp_path: Path) -> None:
    """Si el círculo cuenta una que la lista ya no enseña, la persona busca algo que no está."""
    store = Store(tmp_path / "t.db")
    lane = {"by": "claude", "beatAt": "2026-01-01T00:00:00Z"}
    for id_, t in {
        "PARADA": {"status": "running", "lane": lane},
        "PLAN": {"status": "running", "lane": lane, "kind": "plan-epic"},
        "HIJA": {"status": "frontier", "epic": "PLAN"},
    }.items():
        store.set("tasks", id_, {"scope": "web", "title": id_, "owner": "claude", **t}, None)
    marcas = {x["i"]: x.get("sp") for x in circulo.tareas(store, AHORA)}
    assert marcas == {"PARADA": 1, "PLAN": None, "HIJA": None}


def test_el_limite_solo_lo_cambia_la_persona_desde_la_web(cfg: Config, tmp_path: Path) -> None:
    """Si la API acepta basura o un run puede escribir el límite con `bandeja tablero`, el tope no
    vale nada."""
    store = Store(tmp_path / "t.db")
    crear_usuario(cfg.auth_path, "ana", "una-contraseña-larga")
    registro = Registro([extension(cfg)])
    app = crear_app(store, None, Auth(cfg.auth_path), cfg, static_dir=tmp_path, registro=registro)
    with TestClient(app, base_url="https://testserver") as c:
        csrf = c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"}).json()[
            "csrf"
        ]

        def put(pid: str, limite: object, token: str = csrf) -> int:
            url = f"/api/circulo/limites/{pid}"
            return c.put(url, json={"limite": limite}, headers={"x-csrf": token}).status_code

        assert put("web", 3, token="otro") == 403
        assert (put("web", -1), put("web", "mucho"), put("no-existe", 1)) == (400, 400, 404)
        assert put("web", 3) == 200
        assert c.get("/api/circulo").json()["limites"] == {"web": 3}
        assert put("web", None) == 200
        assert c.get("/api/circulo").json()["limites"] == {}
    assert circulo.COLECCION in Registro([extension(cfg)]).privadas()


def test_al_renovarse_la_semana_el_proyecto_se_suelta(tmp_path: Path) -> None:
    """Si al caducar la ventana se vuelve a la semana de lunes a lunes, el gasto anterior a la
    renovación vuelve a contar y el proyecto sigue frenado días después."""
    store = Store(tmp_path / "t.db")
    renovacion = datetime(2026, 1, 8, 10, tzinfo=UTC)  # jueves
    ventana = {"utilization": 0.5, "resetsAt": "2026-01-08T10:00:00Z"}
    store.set("uso", "claude", {"windows": {"seven_day": ventana}}, None)
    store.set("sessions", "s", {"scope": "web"}, None)
    tokens = {"claude-sonnet-5-5": {"input": 2_000_000}}
    miercoles = (renovacion - timedelta(days=1)).isoformat()
    store.set("runs", "r", {"session": "s", "createdAt": miercoles, "tokens": tokens}, None)
    assert circulo.consumo(store, renovacion - timedelta(hours=1)) == {"web": 2.0}
    for horas in (1, 24, 72):
        assert circulo.consumo(store, renovacion + timedelta(hours=horas)) == {}
    ahora = renovacion + timedelta(days=15)
    assert circulo.semana(store, ahora)[1] == renovacion + timedelta(days=21)


def test_un_run_sin_result_tambien_gasta_y_no_toca_tokens(
    cfg: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si un run que agota el tiempo cuenta 0, el proyecto gasta sin tope. Y si se apuntara en
    `tokens`, cambiarían las cifras y la telemetría de quien no usa límites."""
    monkeypatch.setenv("FAKE_CLAUDE_HANG", "1")
    cfg.run_timeout_s = 2
    cfg.auto_reanudar_max = 0
    store = Store(tmp_path / "t.db")
    runner = Runner(store, cfg, tmp_path, claude_bin=str(FAKE))

    async def guion() -> dict[str, object]:
        rid = await runner.start(runner.new_session("web", "x", None, "web"), "hola")
        return (await runner.wait(rid))["data"]

    run = asyncio.run(guion())
    assert run["status"] == "failed" and "tokens" not in run
    # 5 de entrada + 1 de salida + 50 de caché escrita + 0,05 · 100 leídos = 61 tokens
    assert circulo.consumo(store, datetime.now(UTC)) == {"web": pytest.approx(61e-6)}


def test_un_freno_que_no_devuelve_texto_no_frena() -> None:
    """Si un freno devuelve `True`, el run acababa en «error del núcleo»."""
    raro = Extension(nombre="raro", frena_run=lambda store, sesion: True)  # type: ignore[arg-type,return-value]
    assert Registro([raro]).frena_run(None, {}) is None  # type: ignore[arg-type]


def test_guarda_fotos_cada_2_h_y_cuenta_lo_movido(cfg: Config, tmp_path: Path) -> None:
    """Sin las fotos no hay historia; si no se podan, el disco crece sin fin."""
    store = Store(tmp_path / "t.db")
    pasos = [{"status": "running", "at": AHORA.isoformat()}]
    tarea = {"scope": "web", "title": "Portada", "owner": "claude", "timeline": pasos}
    store.set(
        "tasks",
        "WEB-1",
        {**tarea, "status": "running", "lane": {"by": "claude", "beatAt": pasos[0]["at"]}},
        None,
    )
    fin = [{"status": "done", "at": AHORA.isoformat()}]
    store.set("tasks", "WEB-2", {**tarea, "status": "done", "timeline": fin}, None)
    store.set("directo-fotos", "f-20251201T0000", {"at": "2025-12-01T00:00:00Z", "t": []}, None)
    ext = extension(cfg)
    assert "directo-fotos" in ext.privadas
    (trabajo,) = ext.trabajos
    nucleo = Nucleo(cfg=cfg, store=store)

    assert asyncio.run(trabajo.fn(nucleo, AHORA)) is True
    assert asyncio.run(trabajo.fn(nucleo, AHORA + timedelta(minutes=50))) is False
    assert [f["id"] for f in circulo_historia.indice(store)] == ["f-20260107T1200"]
    foto = circulo_historia.vista(store, "f-20260107T1200", AHORA, circulo.calcular)
    assert [(x["i"], x["e"], x["l"]) for x in foto["t"]] == [("WEB-1", "r", "Portada")]

    despues = AHORA + timedelta(hours=1)
    mov = circulo_historia.movimientos(store, None, despues, circulo.calcular)
    assert [x["i"] for x in mov["terminadas"]] == ["WEB-2"]
    assert [x["i"] for x in mov["empezadas"]] == ["WEB-1"]
