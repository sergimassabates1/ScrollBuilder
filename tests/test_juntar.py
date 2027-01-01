"""Al salir una versión nueva, las pruebas de antes se juntan en una sola publicación."""

import asyncio
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bandeja import bandeja, juntar, mazo_ext, mazo_voz, runner
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.store import Store

AHORA = datetime(2026, 12, 20, 12, tzinfo=UTC)


def _git(repo: Path, fecha: str, *args: str) -> None:
    env = {**os.environ, "GIT_COMMITTER_DATE": fecha, "GIT_AUTHOR_DATE": fecha}
    quien = ["-c", "user.name=a", "-c", "user.email=a@example.com"]
    subprocess.run(
        ["git", "-C", str(repo), *quien, *args], check=True, env=env, capture_output=True
    )


def _version(repo: Path, etiqueta: str, fecha: str) -> None:
    (repo / "CHANGELOG.md").write_text(
        f"## {etiqueta[1:]} · {fecha[:10]}\n- Cambio de {etiqueta}\n"
    )
    _git(repo, fecha, "add", "-A")
    _git(repo, fecha, "commit", "-m", f"Sale {etiqueta}")
    _git(repo, fecha, "tag", "-a", etiqueta, "-m", etiqueta)


def _mundo(tmp_path: Path) -> tuple[Store, Config, Path]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "2026-12-01T00:00:00Z", "init", "-q")
    _version(repo, "v0.1.0", "2026-12-01T00:00:00Z")
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {"data_dir": str(tmp_path), "proyectos": {"web": {"repo": str(repo), "name": "Web"}}}
    )
    store.set("scopes", "web", {"name": "web", "type": "company"}, None)
    store.set("config", "main", {"focus": ["web"]}, None)
    store.set("config", "feed_resultados", {"desde": "2026-11-01T00:00:00Z"}, None)
    return store, cfg, repo


def _pendientes(store: Store) -> None:
    antes = "2026-12-03T00:00:00Z"
    base = {"scope": "web", "createdAt": antes, "updatedAt": antes}
    store.set(
        "tasks",
        "SUYA",
        {**base, "title": "Prueba el menú", "owner": "yo", "status": "frontier"},
        None,
    )
    pregunta = {"id": "q", "at": antes, "to": "yo", "text": "¿Se ve bien?", "options": ["Sí"]}
    store.set(
        "tasks",
        "PREG",
        {
            **base,
            "title": "Menú",
            "owner": "web-cto",
            "status": "blocked-question",
            "question": pregunta,
        },
        None,
    )
    entrega = {"at": antes, "done": ["Menú nuevo"], "check": {"how": "120 tests en verde"}}
    store.set(
        "tasks",
        "RES",
        {
            **base,
            "title": "Logo",
            "owner": "web-cto",
            "status": "done",
            "source": "usuario",
            "deliverable": entrega,
        },
        None,
    )


def _modelo(monkeypatch: pytest.MonkeyPatch, incluye: list[str] | None = None) -> list[Any]:
    vistos: list[Any] = []

    async def preguntar(_argv: Any, entrada: bytes, *_: Any) -> str:
        vistos.append(json.loads(entrada))
        ids = incluye or [p["id"] for p in vistos[-1]["publicaciones"]]
        return json.dumps(
            {
                "incluye": ids,
                "cambios": ["Menú nuevo (0.2.0)"],
                "probado": ["120 tests en verde"],
                "prueba": ["Abre la web", "Abre el menú"],
            }
        )

    monkeypatch.setattr(runner, "preguntar_contando", preguntar)
    return vistos


def _feed(store: Store, cfg: Config) -> dict[str, list[str]]:
    registro = Registro([mazo_ext.extension(cfg)])
    items = bandeja.items(store, None, AHORA, registro=registro)
    return {k: [i["id"] for i in items.get(k, [])] for k in ("preguntas", "esperan", "resultados")}


def _nucleo(store: Store, cfg: Config) -> Nucleo:
    return Nucleo(store=store, cfg=cfg, runner=SimpleNamespace(claude_bin="claude"))


def _conjunta(store: Store) -> dict[str, Any]:
    [doc] = [d for d in juntar.conjuntas(store) if d["data"]["status"] == "blocked-question"]
    return doc


def test_con_dos_versiones_el_feed_ensena_una_sola_publicacion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, repo = _mundo(tmp_path)
    _pendientes(store)
    vistos = _modelo(monkeypatch)
    antes = _feed(store, cfg)
    assert antes == {"preguntas": ["PREG"], "esperan": ["SUYA"], "resultados": ["RES"]}
    assert not asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))  # una sola versión
    _version(repo, "v0.2.0", "2026-12-10T00:00:00Z")
    assert asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))
    doc = _conjunta(store)
    assert _feed(store, cfg) == {"preguntas": [doc["id"]], "esperan": [], "resultados": []}
    texto = doc["data"]["question"]["text"]
    for parte in (
        "CAMBIOS",
        "YA PROBADO",
        "120 tests en verde",
        "TU PRUEBA\n1. Abre la web",
        "• Prueba el menú",
    ):
        assert parte in texto
    assert "Cambio de v0.2.0" in vistos[0]["cambios"] and "v0.1.0\n" not in vistos[0]["cambios"]
    # las antiguas no se dan por verificadas
    assert store.get("tasks", "SUYA")["data"]["status"] == "frontier"  # type: ignore[index]
    assert "veredicto" not in store.get("tasks", "RES")["data"]  # type: ignore[index]
    assert not asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))  # una vez por versión


def test_lo_que_el_modelo_deja_fuera_sigue_en_el_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, repo = _mundo(tmp_path)
    _pendientes(store)
    _version(repo, "v0.2.0", "2026-12-10T00:00:00Z")
    _modelo(monkeypatch, ["SUYA", "INVENTADA"])
    asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))
    feed = _feed(store, cfg)
    assert "PREG" in feed["preguntas"] and feed["esperan"] == [] and feed["resultados"] == ["RES"]


def test_una_respuesta_que_no_sirve_no_cambia_nada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, repo = _mundo(tmp_path)
    _pendientes(store)
    _version(repo, "v0.2.0", "2026-12-10T00:00:00Z")
    llamadas = []

    async def mal(*_: Any) -> str:
        llamadas.append(1)
        return "no sé"

    monkeypatch.setattr(runner, "preguntar_contando", mal)
    for _ in range(4):
        asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))
    assert len(llamadas) == juntar.INTENTOS and not juntar.conjuntas(store)
    assert _feed(store, cfg)["esperan"] == ["SUYA"]


def test_otra_version_absorbe_la_prueba_sin_contestar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, repo = _mundo(tmp_path)
    _pendientes(store)
    _version(repo, "v0.2.0", "2026-12-10T00:00:00Z")
    _modelo(monkeypatch)
    asyncio.run(juntar.programada(_nucleo(store, cfg), datetime(2026, 12, 11, tzinfo=UTC)))
    primera = _conjunta(store)["id"]
    _version(repo, "v0.3.0", "2026-12-15T00:00:00Z")
    asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))
    doc = _conjunta(store)
    assert doc["id"] != primera and "0.3.0" in doc["data"]["title"]
    assert {x["id"] for x in doc["data"]["juntadas"]} == {"SUYA", "PREG", "RES"}
    assert store.get("tasks", primera)["data"]["status"] == "cancelled"  # type: ignore[index]
    assert _feed(store, cfg) == {"preguntas": [doc["id"]], "esperan": [], "resultados": []}


@pytest.mark.parametrize("respuesta", [juntar.OK, "Algo ha fallado · el menú no abre"])
def test_la_respuesta_se_reparte_a_sus_tareas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, respuesta: str
) -> None:
    store, cfg, repo = _mundo(tmp_path)
    _pendientes(store)
    _version(repo, "v0.2.0", "2026-12-10T00:00:00Z")
    _modelo(monkeypatch)
    asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))
    doc = _conjunta(store)
    q = {**doc["data"]["question"], "answer": respuesta}
    store.update("tasks", doc["id"], {"question": q, "status": "running"}, doc["version"])
    contestadas: list[str] = []

    async def responder(_s: Any, _r: Any, tid: str, **_: Any) -> None:
        contestadas.append(tid)

    monkeypatch.setattr(bandeja, "responder", responder)
    assert asyncio.run(juntar.repartir(_nucleo(store, cfg), AHORA))
    assert not asyncio.run(juntar.repartir(_nucleo(store, cfg), AHORA))
    tareas = {d["id"]: d["data"] for d in store.list("tasks")}
    assert all(tareas[i]["respuestaJuntada"]["respuesta"] == respuesta for i in ("SUYA", "RES"))
    if respuesta == juntar.OK:
        assert tareas["SUYA"]["status"] == "done" and contestadas == ["PREG"]
        assert tareas["RES"]["veredicto"]["accion"] == "aceptar"
    else:
        assert tareas["SUYA"]["status"] == "frontier" and contestadas == []
        assert "veredicto" not in tareas["RES"]
        # al cerrar la conjunta vuelve lo que Claude no haya resuelto
        actual = _conjunta_cerrada(store, doc["id"])
        assert actual and _feed(store, cfg)["esperan"] == ["SUYA"]


def _conjunta_cerrada(store: Store, tid: str) -> bool:
    actual = store.get("tasks", tid)
    assert actual
    store.update("tasks", tid, {"status": "done"}, actual["version"])
    return True


@pytest.mark.parametrize("descartada", [False, True])
def test_una_sola_carta_por_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, descartada: bool
) -> None:
    store, cfg, repo = _mundo(tmp_path)
    _pendientes(store)
    _version(repo, "v0.2.0", "2026-12-10T00:00:00Z")
    vistos = _modelo(monkeypatch, ["SUYA"])  # deja dos fuera
    asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))
    if descartada:
        clave = bandeja._item(_conjunta(store))["key"]
        store.set(bandeja.MAZO, clave, {"estado": "descartada"}, None)
    assert not asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))
    assert len(vistos) == 1 and len(juntar.conjuntas(store)) == 1


def test_sin_nada_probado_se_junta_y_lo_dice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, repo = _mundo(tmp_path)
    _pendientes(store)
    _version(repo, "v0.2.0", "2026-12-10T00:00:00Z")

    async def preguntar(*_: Any) -> str:
        return json.dumps(
            {"incluye": ["SUYA"], "cambios": ["Menú"], "probado": [], "prueba": ["Abre"]}
        )

    monkeypatch.setattr(runner, "preguntar_contando", preguntar)
    assert asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))
    assert (
        "YA PROBADO\n• Todavía no hay nada probado." in _conjunta(store)["data"]["question"]["text"]
    )


def test_la_voz_no_repite_lo_que_ya_va_junto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, repo = _mundo(tmp_path)
    _pendientes(store)
    _version(repo, "v0.2.0", "2026-12-10T00:00:00Z")
    _modelo(monkeypatch)
    asyncio.run(juntar.programada(_nucleo(store, cfg), AHORA))
    # sin registro: la voz y el MCP fuera del servidor
    claves = {c.tarjeta.key for c in mazo_voz.cartas(store, AHORA)}
    assert bandeja._item(_conjunta(store))["key"] in claves
    assert not claves & juntar.ocultas(store)
