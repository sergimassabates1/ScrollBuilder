"""Modelos locales (Atomic Chat, Ollama) y el catálogo del selector: lo que no puede romperse."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bandeja import modelos, modelos_web, opencode, opencode_adapter
from bandeja.config import Config
from bandeja.runner import Runner
from bandeja.store import Store


def _sirve(*ids: str) -> Any:
    return lambda url, clave: {"data": [{"id": i} for i in ids]}


def test_el_catalogo_agrupa_por_acceso_y_no_ofrece_lo_que_no_se_puede_usar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el selector ofrece un proveedor sin clave o apagado, o un modelo `cloud` o de
    embeddings como local, la persona elige algo que falla o manda fuera lo que creía en su PC."""
    monkeypatch.setattr(opencode, "binario", lambda: "/usr/bin/opencode")
    claves = opencode.Claves(tmp_path / "claves.json")

    def fetch(url: str, clave: str | None) -> Any:
        if url.startswith("https://"):
            raise OSError("sin red")
        servido = _sirve("qwen3:8b", "nomic-embed-text", "gpt-oss:120b-cloud")(url, clave)
        servido["data"].append({"id": "gpt-5", "owned_by": "remote"})  # la nube, vía el local
        return servido

    d = modelos_web.catalogo_de_chat(["opus", "sonnet"], claves, opencode.Catalogo(fetch))
    grupos = {g["id"]: g for g in d["grupos"]}
    assert [g["acceso"] for g in d["grupos"]] == [
        "suscripcion", "suscripcion", "api", "local", "local",
    ]  # fmt: skip
    assert [m["ref"] for m in grupos["ollama"]["modelos"]] == ["ollama/qwen3:8b"]
    assert grupos["opencode-go"]["modelos"] == [] and "clave" in grupos["opencode-go"]["nota"]
    assert [m["ref"] for m in grupos["claude"]["modelos"]] == ["opus", "sonnet"]
    # Lo que pinta el gráfico y el control de esfuerzo; Sonnet 5.6 aún va con la nota de la 5.5.
    opus, sonnet = grupos["claude"]["modelos"]
    assert opus["esfuerzos"] == ["low", "medium", "high", "xhigh", "max"]
    assert opus["calidad"] > sonnet["calidad"] and (opus["gasto"], sonnet["gasto"]) == (2, 1)
    assert d["notas"]["licencia"] == "CC BY 4.0"  # la licencia pide decir de dónde sale la nota
    caro, barato = (
        modelos_web._ficha("opencode-go/glm-5.4", "", entrada=1.4, salida=4.4, limite=n)["gasto"]
        for n in (15, 60)
    )
    assert caro == pytest.approx(4 * barato, rel=0.01)  # con menos límite, la bolsa dura menos
    assert not opus["notaDe"] and "5.5" in sonnet["notaDe"]


def test_un_local_apagado_lo_dice_y_no_llama_a_nadie(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el servidor local está apagado y el run sigue por otro lado, lo que la persona quería
    dejar en su equipo sale a la nube; o el error no dice qué abrir."""
    lanzados: list[Any] = []
    monkeypatch.setattr(opencode_adapter, "intento", lambda *a: lanzados.append(a))
    res = opencode_adapter.correr(
        "hola",
        session_id="s",
        cadena=["atomic/qwen3"],
        estado=tmp_path,
        cwd=str(tmp_path),
        claves={},
        binario="opencode",
    )
    assert res["is_error"] and "Atomic Chat no responde" in res["result"] and not lanzados


def test_opencode_recibe_la_direccion_del_proveedor_local(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el `opencode.json` del run no declara el proveedor, OpenCode no encuentra el modelo."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "d"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "c"))
    env = opencode_adapter.entorno({}, tmp_path / "estado", cadena=["ollama/qwen3:8b"])
    cfg = json.loads((Path(env["XDG_CONFIG_HOME"]) / "opencode" / "opencode.json").read_text())
    assert cfg["provider"]["ollama"]["options"]["baseURL"] == "http://127.0.0.1:9/v1"
    assert "qwen3:8b" in cfg["provider"]["ollama"]["models"]
    assert not (tmp_path / "c" / "opencode").exists()  # la config personal no se toca


@pytest.mark.parametrize(
    "sesion,lista",
    [
        ({"model": "ollama/q", "modelAuto": False, "started": True}, []),  # empezó con Claude
        ({"model": "ollama/q", "modelAuto": False}, None),  # falla al preparar
    ],
)
def test_el_runner_no_manda_a_claude_lo_que_era_local(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sesion: dict[str, Any], lista: Any
) -> None:
    """Si preparar un modelo local falla o la sesión ya era de Claude y se sigue con Claude, lo
    que la persona creía en su equipo sale a la nube."""
    runner = Runner(Store(tmp_path / "t.db"), Config.model_validate({}), tmp_path)

    def roto(*a: Any, **k: Any) -> Any:
        raise RuntimeError("store ocupado")

    if lista is None:
        monkeypatch.setattr(runner, "_actualizar", roto)
    with pytest.raises(Exception, match="No se ha enviado nada"):
        runner._cadena_opencode("s", "r", dict(sesion))


def test_una_conversacion_en_local_sigue_en_local_si_cambian_los_ajustes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si vaciar la lista de Ajustes manda la conversación local siguiente a Claude, se filtra."""
    store = Store(tmp_path / "t.db")
    runner = Runner(store, Config.model_validate({}), tmp_path)
    modelos.guardar_cadenas(store, {"conversacion": []}, if_version=0)
    monkeypatch.setattr(runner, "_actualizar", lambda *a, **k: {})  # solo importa qué modelos
    sesion = {"motor": "opencode", "cadena": ["ollama/q"], "modelAuto": True, "started": True,
              "tipo": "conversacion", "model": "sonnet"}  # fmt: skip
    assert runner._cadena_opencode("s", "r", sesion) == ["ollama/q"]
