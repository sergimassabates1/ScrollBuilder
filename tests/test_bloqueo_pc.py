"""«Acción en tu PC»: lo que solo el usuario puede hacer en su PC sale como un tipo de aviso
propio de la bandeja (tarjeta, Bandeja, push y prompt de los runs)."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja, bloqueo_pc, mcp_bandeja, webpush
from bandeja.config import Config
from bandeja.hilo import Pasos
from bandeja.permisos import reglas_nucleo
from bandeja.runner import REGLA_BLOQUEO_PC, argv_claude
from bandeja.store import Store

NOMBRE = bloqueo_pc.NOMBRE_COMPLETO
AHORA = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _entrada(**cambios: Any) -> dict[str, Any]:
    e: dict[str, Any] = {
        "accion": "Reiniciar el servicio de la demo con sudo",
        "pasos": "sudo systemctl restart mi-demo",
        "por_que": "La sesión no tiene sudo.",
        "desbloquea": "El despliegue del PR #300.",
        "si_no": "El PR está fusionado pero la demo sigue con la versión vieja.",
    }
    e.update(cambios)
    return e


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    repo = tmp_path / "web"
    repo.mkdir()
    return Config.model_validate(
        {
            "proyectos": {"web": {"repo": str(repo), "name": "Mi web"}},
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path / "runs"),
        }
    )


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


# --- la entrada y la tarjeta --------------------------------------------------------------------


@pytest.mark.parametrize(
    "cambio",
    [
        {"accion": ""},
        {"accion": "x" * (bloqueo_pc.ACCION_MAX + 1)},
        {"por_que": None},
        {"desbloquea": "dos\nlíneas"},
        {"si_no": "Hazlo cuanto antes o se rompe todo."},
        {"pasos": "y" * (bloqueo_pc.PASOS_MAX + 1)},
        {"pasos": [{"comando": "z" * (bloqueo_pc.COMANDO_MAX + 1)}]},
        {"pasos": [{"comando": "ls\nrm x"}]},
        {"pasos": [{}]},
        {"pasos": [{"comando": "ls", "valor": "x"}]},
        {"pasos": ["ls"]},
        {"pasos": [{"texto": "a"}] * (bloqueo_pc.PASOS_N_MAX + 1)},
    ],
)
def test_un_bloqueo_con_textos_invalidos_se_rechaza(cambio: dict[str, Any]) -> None:
    with pytest.raises(bloqueo_pc.BloqueoInvalido):
        bloqueo_pc.validar(_entrada(**cambio))


def test_la_tarjeta_lleva_el_sello_los_pasos_y_dos_botones_sin_recomendada() -> None:
    (q,) = bloqueo_pc.pregunta_web(_entrada())
    assert q["question"] == (
        "Reiniciar el servicio de la demo con sudo · Cómo: sudo systemctl restart mi-demo"
    )
    assert q["por_que"] == {"tipo": "pc", "texto": "La sesión no tiene sudo."}
    assert q["desbloquea"] == "El despliegue del PR #300."
    assert [o["label"] for o in q["options"]] == ["Hecho", "Ahora no"]
    assert not any("recomendada" in o["label"].casefold() for o in q["options"])
    assert q["bloqueoPc"] is True and len(q["header"]) <= 12
    assert bandeja.calidad_chat([q])["ok"]  # pasa el control de calidad de la Bandeja


def test_los_pasos_en_lista_viajan_enteros_y_en_prosa_para_el_push() -> None:
    pasos = [
        {"texto": "Abre la terminal"},
        {"texto": "Entra", "comando": "cd ~/demo"},
        {"valor": "K"},
    ]
    (q,) = bloqueo_pc.pregunta_web(_entrada(pasos=pasos))
    assert q["pasos"] == pasos
    assert q["question"].endswith(" · Cómo: 1) Abre la terminal 2) Entra: cd ~/demo 3) K")
    assert bandeja.calidad_chat([q])["ok"]


def test_sin_pasos_la_pregunta_es_solo_la_accion() -> None:
    (q,) = bloqueo_pc.pregunta_web(_entrada(pasos=""))
    assert q["question"] == "Reiniciar el servicio de la demo con sudo"


def test_es_bloqueo_solo_con_la_marca_del_codigo() -> None:
    assert bloqueo_pc.es_bloqueo(bloqueo_pc.pregunta_web(_entrada()))
    assert not bloqueo_pc.es_bloqueo([{"question": "¿Sí?", "bloqueoPc": "true"}])
    assert not bloqueo_pc.es_bloqueo(None)


# --- el hilo y el servidor MCP ------------------------------------------------------------------


def test_el_hilo_deja_el_bloqueo_como_pregunta_salvo_si_es_invalido_o_de_un_subagente() -> None:
    p = Pasos("/tmp/x")
    (ev,) = p.herramienta({"type": "tool_use", "id": "b1", "name": NOMBRE, "input": _entrada()})
    assert ev["pregunta"][0]["bloqueoPc"] is True
    assert p.ultima_pregunta() == "b1"
    p2 = Pasos("/tmp/x")
    (ev,) = p2.herramienta({"id": "b2", "name": NOMBRE, "input": _entrada(accion="")})
    assert "pregunta" not in ev
    (ev,) = p2.herramienta({"id": "b3", "name": NOMBRE, "input": _entrada()}, "agente-1")
    assert "pregunta" not in ev
    assert p2.ultima_pregunta() is None


def _llamar(args: Any) -> dict[str, Any]:
    r = mcp_bandeja.responder(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "bloqueo_pc", "arguments": args},
        }
    )
    assert r is not None and "error" not in r
    return dict(r["result"])


def test_el_servidor_ofrece_la_herramienta_y_valida_la_entrada() -> None:
    r = mcp_bandeja.responder({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r is not None
    herr = {t["name"]: t for t in r["result"]["tools"]}
    assert herr["bloqueo_pc"]["inputSchema"]["required"] == [
        "accion",
        "por_que",
        "desbloquea",
        "si_no",
    ]
    ok = _llamar(_entrada())
    assert not ok.get("isError") and "Acción en tu PC" in ok["content"][0]["text"]
    mal = _llamar(_entrada(accion=""))
    assert mal["isError"] is True and "accion" in mal["content"][0]["text"]


# --- permisos y prompt de los runs --------------------------------------------------------------


def test_la_herramienta_esta_permitida_y_el_prompt_la_explica(cfg: Config, tmp_path: Path) -> None:
    allow = reglas_nucleo(cfg, tmp_path / "datos", cfg.scope("web").repo)["allow"]
    assert NOMBRE == "mcp__bandeja__bloqueo_pc" and NOMBRE in allow
    argv = argv_claude(
        session_id="s-1",
        resume=False,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path,
        repo=cfg.scope("web").repo,
    )
    prompt = argv[argv.index("--append-system-prompt") + 1]
    assert REGLA_BLOQUEO_PC in prompt and NOMBRE in REGLA_BLOQUEO_PC
    assert "Acción en tu PC" in REGLA_BLOQUEO_PC and "UNA vez" in REGLA_BLOQUEO_PC


# --- la Bandeja y el push -----------------------------------------------------------------------


def _bloqueo_pendiente(store: Store, sid: str, tool: str) -> None:
    store.set("sessions", sid, {"scope": "web", "title": "Despliegue PR 300"}, None)
    store.set(
        "runs",
        f"run-{sid}",
        {
            "session": sid,
            "status": "done",
            "steps": [{"id": tool, "pregunta": bloqueo_pc.pregunta_web(_entrada())}],
        },
        None,
    )
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"run-{sid}", "tool": tool, "at": "2026-12-03T11:59:00Z"}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


def test_la_bandeja_lo_marca_y_el_push_lo_avisa_con_su_nombre(store: Store) -> None:
    _bloqueo_pendiente(store, "s1", "b1")
    (it,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert it["bloqueoPc"] is True and it["conImagen"] is False
    aviso = webpush.avisos_pendientes(store, AHORA)["c:b1"]
    assert aviso["title"] == "Acción en tu PC: Despliegue PR 300"
    assert aviso["body"].startswith("Reiniciar el servicio de la demo con sudo")
    assert aviso["sesion"] == "s1" and aviso["mazo"] == "c:b1"


def test_una_pregunta_normal_no_es_un_bloqueo(store: Store) -> None:
    store.set("sessions", "s2", {"scope": "web", "title": "Precio"}, None)
    tarjeta = [{"question": "¿9 o 12 €?", "header": "Precio", "options": [{"label": "9 €"}]}]
    store.set(
        "runs",
        "run-s2",
        {"session": "s2", "status": "done", "steps": [{"id": "q1", "pregunta": tarjeta}]},
        None,
    )
    doc = store.get("sessions", "s2")
    assert doc is not None
    pend = {"run": "run-s2", "tool": "q1", "at": "2026-12-03T11:59:00Z"}
    store.update("sessions", "s2", {"preguntaPendiente": pend}, doc["version"])
    (it,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert it["bloqueoPc"] is False
    assert webpush.avisos_pendientes(store, AHORA)["c:q1"]["title"] == "Pregunta en «Precio»"
