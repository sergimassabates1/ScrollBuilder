# ruff: noqa: F811  (las fixtures importadas vuelven como parámetros)
"""Cuando el motor no contesta se cuenta quién y por qué, de listas cerradas. El motor es
falso y ningún test toca la red."""

import asyncio
import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from test_errores import RESP, Falso, Reloj
from test_runner_fiabilidad import _correr, cfg, store  # noqa: F401  (fixtures)

import bandeja.runner as mod
from bandeja import errores, telemetria
from bandeja.config import Config
from bandeja.runner import Runner
from bandeja.store import Store
from bandeja.telemetria import Telemetria

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
SECRETO = "soy Ana y esto es privado"


@pytest.fixture(autouse=True)
def _entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod, "LATIDO_S", 0.2)
    monkeypatch.setattr(mod, "ESPERA_MUERTE_S", 0.3)
    monkeypatch.setattr(telemetria, "cargar_responsable", lambda *a: RESP)


def _con_el_si(data: Path) -> Telemetria:
    t = Telemetria(data, responsable=RESP, transporte=Falso())
    t.activar()
    return t


def _contado(data: Path) -> dict[str, int]:
    ruta = data / telemetria.ARCHIVO
    dias = json.loads(ruta.read_text())["respuestas"] if ruta.exists() else {}
    return {par: n for dia in dias.values() for par, n in dia.items()}


def _motor(tmp: Path, cuerpo: str) -> str:
    ruta = tmp / "motor"
    ruta.write_text(f"#!{sys.executable}\nimport sys\nsys.stdin.readline()\n{cuerpo}\n")
    ruta.chmod(0o755)
    return str(ruta)


def _run(cfg: Config, store: Store, data: Path, claude: str) -> dict[str, Any]:
    cfg = cfg.model_copy(update={"data_dir": data})
    runner = Runner(store, cfg, data, claude_bin=claude)
    sid = runner.new_session("web", "x", None, "web-cto")
    return asyncio.run(_correr(runner, sid, SECRETO))


@pytest.mark.parametrize(
    ("dicho", "motivo"),
    [
        ("Invalid API key · Please run /login", "sin_sesion"),
        ('API Error: 401 {"type":"authentication_error"}', "sin_sesion"),
        ("Claude AI usage limit reached|1780000000", "limite"),
        ("You've hit your weekly limit · resets 9am", "limite"),
        (f"API Error: 529 Overloaded {SECRETO}", "saturado"),
        ("You've hit your monthly spend limit · /usage-credits to raise it", "limite"),
        ("You're out of extra usage · resets 3pm", "limite"),
        ("We're currently experiencing high demand", "saturado"),
    ],
)
def test_un_error_del_motor_suma_en_su_motivo_y_no_guarda_texto(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dicho: str,
    motivo: str,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", dicho)
    t = _con_el_si(tmp_path)
    assert _run(cfg, store, tmp_path, FAKE)["status"] == "failed"
    assert _contado(tmp_path) == {f"claude {motivo}": 1}
    assert "privado" not in t.ruta.read_text()


@pytest.mark.parametrize(
    "dicho",
    [
        f"algo raro: {SECRETO}",
        "API Error: Request timed out",
        "API Error: The socket connection was closed unexpectedly",
        "Prompt is too long",
    ],
)
def test_una_respuesta_con_un_error_desconocido_nunca_es_fallo_nuestro(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dicho: str
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_API_ERROR", dicho)
    _con_el_si(tmp_path)
    assert _run(cfg, store, tmp_path, FAKE)["status"] == "failed"
    assert _contado(tmp_path) == {}


@pytest.mark.parametrize(
    ("mensaje", "estado", "motivo"),
    [
        ("stream disconnected before completion: error sending request", None, None),
        ("unexpected status 503 Service Unavailable", None, "saturado"),
        ("Your workspace is out of credits", None, "limite"),
        ("upstream", 529, "saturado"),
        ("codex salió con 1", None, "cortado"),
    ],
)
def test_el_cajon_de_sastre_del_adaptador_no_abre_cartas_falsas(
    mensaje: str, estado: int | None, motivo: str | None
) -> None:
    from bandeja import opencode, opencode_adapter

    fallo = opencode.Fallo("otro", mensaje, estado)
    assert opencode_adapter._motivo_contado(fallo) == motivo


@pytest.mark.parametrize(
    ("cuerpo", "motivo"),
    [
        (None, "sin_instalar"),
        ("sys.exit(1)", "no_arranca"),
        ('print(\'{"type":"system","subtype":"init"}\', flush=True); sys.exit(1)', "cortado"),
        ('sys.stderr.write("Not logged in"); sys.exit(1)', "sin_sesion"),
        ('sys.stderr.write("fetch failed"); sys.exit(1)', None),  # la red del equipo
        ("import time; time.sleep(30)", "sin_respuesta"),
    ],
)
def test_un_proceso_que_no_contesta_suma_en_su_motivo(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    cuerpo: str | None,
    motivo: str | None,
) -> None:
    _con_el_si(tmp_path)
    cfg = cfg.model_copy(update={"run_timeout_s": 2})
    claude = str(tmp_path / "no-esta") if cuerpo is None else _motor(tmp_path, cuerpo)
    assert _run(cfg, store, tmp_path, claude)["status"] == "failed"
    assert _contado(tmp_path) == ({f"claude {motivo}": 1} if motivo else {})


def test_un_turno_contestado_o_un_tope_de_turnos_no_cuentan(
    cfg: Config,
    store: Store,
    tmp_path: Path,
) -> None:
    _con_el_si(tmp_path)
    assert _run(cfg, store, tmp_path, FAKE)["status"] == "done"
    tope = '{"type":"result","subtype":"error_max_turns","is_error":true}'
    assert _run(cfg, store, tmp_path, _motor(tmp_path, f"print('{tope}', flush=True)"))
    assert _contado(tmp_path) == {}


def test_sin_el_si_al_aviso_5_no_se_apunta_nada(
    cfg: Config,
    store: Store,
    tmp_path: Path,
) -> None:
    t = _con_el_si(tmp_path)
    d = json.loads(t.ruta.read_text())
    d["aviso"] = telemetria.AVISO_RESPUESTAS - 1
    t.ruta.write_text(json.dumps(d))
    _run(cfg, store, tmp_path, str(tmp_path / "no-esta"))
    assert _contado(tmp_path) == {} and t.pregunta() is True


def test_se_envia_el_dia_cerrado_una_vez_y_solo_con_listas_cerradas(tmp_path: Path) -> None:
    reloj, falso = Reloj(), Falso()
    t = Telemetria(tmp_path, responsable=RESP, transporte=falso, ahora=reloj)
    t.activar()
    t.sin_respuesta("claude", "limite")
    t.sin_respuesta("claude", "limite")
    t.sin_respuesta(SECRETO, "cortado")  # un motor desconocido es «otro»
    t.sin_respuesta("claude", SECRETO)  # un motivo desconocido no se apunta
    reloj.t += timedelta(days=1)
    t.enviar()
    [ev] = [e for e in json.loads(falso.envios[0])["eventos"] if e["e"] == "respuestas_dia"]
    assert ev["n"] == [
        {"motor": "claude", "motivo": "limite", "veces": 2},
        {"motor": "otro", "motivo": "cortado", "veces": 1},
    ]
    assert b"privado" not in falso.envios[0] and _contado(tmp_path) == {}


def test_codex_sin_sesion_llega_clasificado_por_el_adaptador(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja import codex, opencode_adapter

    monkeypatch.setattr(codex, "estado", lambda: {"instalado": True, "sesion": False})
    res = opencode_adapter.correr(
        "hola", session_id="s1", cadena=[codex.POR_DEFECTO], estado=tmp_path, cwd=str(tmp_path),
        claves={}, binario=None, ocultar=[],
    )  # fmt: skip
    assert res["is_error"] and res["fallo"] == ["codex", "sin_sesion"]
    assert set(res["fallo"][1:]) <= set(errores.MOTIVOS)
