"""Cancelar una tarea y deshacerlo, por la API de la web."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from starlette.testclient import TestClient

from bandeja import cancelar, cli_tablero
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Directo, Extension, Registro
from bandeja.runner import Runner
from bandeja.store import Store

WEB = Path(__file__).parents[1] / "src/bandeja/web"


class Parador(Runner):
    """Apunta qué conversaciones se paran, sin procesos de verdad."""

    paradas: list[str]

    async def stop(self, session_id: str) -> int:
        self.paradas.append(session_id)
        return 1


def _app(tmp_path: Path, *extensiones: Extension) -> tuple[Store, TestClient, Parador]:
    (tmp_path / "web").mkdir()
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "data_dir": str(tmp_path / "datos"),
            "auth_path": str(tmp_path / "auth.json"),
            "proyectos": {"web": {"repo": str(tmp_path / "web"), "name": "Mi web"}},
        }
    )
    store = Store(tmp_path / "t.db")
    crear_usuario(tmp_path / "auth.json", "ana", "una-contraseña-larga")
    registro = Registro(extensiones)
    runner = Parador(store, cfg, tmp_path, registro=registro)
    runner.paradas = []
    app = crear_app(
        store,
        runner,
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=WEB,
        usuario="ana",
        registro=registro,
    )
    return store, TestClient(app, base_url="https://testserver"), runner


def _entrar(c: TestClient) -> dict[str, str]:
    r = c.post(
        "/login",
        json={"usuario": "ana", "password": "una-contraseña-larga"},
        headers={"Origin": "https://testserver"},
    )
    assert r.status_code == 200, r.text
    return {"x-csrf": r.json()["csrf"], "Origin": "https://testserver"}


def _version(store: Store, tid: str) -> int:
    doc = store.get("tasks", tid)
    assert doc is not None
    return int(doc["version"])


def _corriendo(store: Store, tid: str, sid: str) -> None:
    base = {"scope": "web", "owner": "web", "status": "running", "title": tid}
    store.set("tasks", tid, {**base, "lane": {"by": "web", "session": sid}}, None)
    store.set("sessions", sid, {"scope": "web", "task": tid}, None)
    store.set("runs", f"run-{sid}", {"session": sid, "status": "running"}, None)


def _datos(store: Store, coll: str, doc_id: str) -> dict[str, Any]:
    doc = store.get(coll, doc_id)
    assert doc is not None
    return doc["data"]


def test_cancelar_para_solo_lo_de_esa_tarea_y_se_deshace(tmp_path: Path) -> None:
    store, c, runner = _app(tmp_path)
    _corriendo(store, "T-1", "s1")
    _corriendo(store, "T-2", "s2")
    otra = {d: store.get(*d) for d in (("tasks", "T-2"), ("runs", "run-s2"))}
    cuerpo = {"if_version": 1, "motivo": "ya no hace falta"}
    # Sin la sesión de la web (lo que tiene una conversación de Claude) no se cancela nada.
    assert c.post("/api/tareas/T-1/cancelar", json=cuerpo).status_code == 401
    cab = _entrar(c)
    assert c.post("/api/tareas/T-1/cancelar", json=cuerpo).status_code == 403
    assert runner.paradas == []

    r = c.post("/api/tareas/T-1/cancelar", json=cuerpo, headers=cab)

    assert r.status_code == 200, r.text
    assert runner.paradas == ["s1"]
    assert {d: store.get(*d) for d in otra} == otra
    tarea = _datos(store, "tasks", "T-1")
    assert tarea["status"] == "cancelled" and "lane" not in tarea
    assert tarea["cancelada"]["motivo"] == "ya no hace falta"
    assert tarea["lastAction"]["summary"] == "Cancelada: ya no hace falta"
    assert c.get("/api/yo").json().get("persona") is None
    assert c.post("/api/tareas/T-1/descancelar", json={}, headers=cab).status_code == 200
    assert _datos(store, "tasks", "T-1")["status"] == "frontier"


def test_lo_de_la_instalacion_nombre_y_como_se_escribe_la_tarea(tmp_path: Path) -> None:
    escritas: list[str] = []

    def soltar(store: Store, tid: str, cambios: dict[str, Any], version: int, at: str) -> None:
        escritas.append(tid)
        store.update("tasks", tid, cambios, version)

    ext = Extension("mia", directo=Directo(yo="Ana"), al_cancelar=cancelar.Reglas(soltar=soltar))
    store, c, _ = _app(tmp_path, ext)
    store.set("tasks", "T-1", {"scope": "web", "owner": "yo", "status": "frontier"}, None)
    cab = _entrar(c)

    r = c.post("/api/tareas/T-1/cancelar", json={"if_version": 1}, headers=cab)

    assert r.status_code == 200, r.text
    assert escritas == ["T-1"]
    assert _datos(store, "tasks", "T-1")["lastAction"]["summary"] == "Cancelada por Ana"
    assert c.get("/api/yo").json()["persona"] == "Ana"
    assert cli_tablero.CERRADAS == cancelar.CERRADAS


def test_si_no_se_puede_cerrar_lo_de_segundo_plano_se_dice(tmp_path: Path) -> None:
    store, _, runner = _app(tmp_path)
    _corriendo(store, "T-1", "s1")

    async def no_se_puede(run_id: str) -> bool:
        return False

    out = asyncio.run(
        cancelar.cancelar(
            store,
            runner,
            "T-1",
            datetime.now(UTC),
            if_version=_version(store, "T-1"),
            parar_scope=no_se_puede,
        )
    )
    assert out["sinParar"] == 1


def test_cancelar_desde_la_tarjeta_del_feed_no_abre_conversacion(tmp_path: Path) -> None:
    store, c, _ = _app(tmp_path)
    h = _entrar(c)
    q = {
        "id": "automaticas-trabajo",
        "to": "yo",
        "text": "¿Qué hago?",
        "options": ["Mira qué ha fallado", "La hago yo", "Cancelar la tarea"],
    }
    datos = {"title": "Uno", "scope": "web", "status": "blocked-question", "question": q}
    version = store.set("tasks", "T-1", datos, None)["version"]
    cuerpo = {"if_version": version, "option": 2}
    r = c.post("/api/tareas/T-1/responder", json=cuerpo, headers=h)
    assert r.status_code == 200 and r.json() == {"run": None}
    tarea = store.get("tasks", "T-1")
    assert tarea is not None and tarea["data"]["status"] == "cancelled"
    assert not store.list("sessions") and not store.list("runs")
    assert not c.get("/api/bandeja").json()["preguntas"]
    assert c.post("/api/tareas/T-1/responder", json=cuerpo, headers=h).status_code == 409
