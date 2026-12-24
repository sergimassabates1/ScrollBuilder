"""El editor del Feed: apagado no llama; encendido la pregunta llega reescrita; lo inválido no."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import bandeja, editor
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
PREGUNTA = {
    "question": "¿Qué precio ponemos?",
    "header": "Precio",
    "options": [
        {"label": "9 €/mes (Recomendada)", "description": "Más altas."},
        {"label": "12 €/mes", "description": "Más margen."},
    ],
}
BUENA = {
    "titulo": "Precio mensual",
    "subtitulo": "Hay que fijarlo antes de publicar.",
    "pasos": [
        {
            "pregunta": "¿Cuánto cobramos al mes?",
            "opciones": [
                {"i": 0, "label": "Cobrar 9 € al mes", "efecto": "Entra más gente."},
                {"i": 1, "label": "Cobrar 12 € al mes", "efecto": "Queda más margen."},
            ],
        }
    ],
}


class _Runner:
    claude_bin = FAKE


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    s.set("sessions", "s1", {"scope": "web", "title": "Charla"}, None)
    paso = {"id": "toolu_1", "pregunta": [PREGUNTA]}
    s.set("runs", "r1", {"session": "s1", "status": "done", "steps": [paso]}, None)
    pend = {"run": "r1", "tool": "toolu_1", "at": "2026-01-01T00:00:00Z"}
    s.update("sessions", "s1", {"preguntaPendiente": pend}, 1)
    return s


@pytest.fixture
def argv_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    return log


def _dos_vistas(store: Store) -> tuple[dict[str, Any], dict[str, Any]]:
    """Lo que ve la persona al pedir las cartas y lo que ve cuando acaba la redacción."""
    ext = extension(Config.model_validate({}))
    registro = Registro([ext])

    async def correr() -> tuple[dict[str, Any], dict[str, Any]]:
        assert ext.al_arrancar and ext.al_parar
        nucleo = Nucleo(store=store, cfg=Config.model_validate({}), runner=_Runner())
        await ext.al_arrancar(nucleo)  # type: ignore[misc]

        def ver() -> dict[str, Any]:
            return bandeja.items(store, None, datetime.now(UTC), registro=registro)

        antes = ver()
        for _ in range(200):
            await asyncio.sleep(0.05)
            despues = ver()
            if not despues.get("editor", {}).get("redactando"):
                break
        await ext.al_parar(nucleo)  # type: ignore[misc]
        return antes, despues

    return asyncio.run(correr())


def _api(store: Store, tmp_path: Path) -> TestClient:
    crear_usuario(tmp_path / "auth.json", "ana", "una-contraseña-larga")
    cfg = Config.model_validate({"hosts": ["testserver"], "data_dir": str(tmp_path / "datos")})
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<!doctype html>")
    auth = Auth(tmp_path / "auth.json")
    app = crear_app(
        store,
        None,  # type: ignore[arg-type]
        auth,
        cfg,
        static_dir=tmp_path / "web",
        registro=Registro([extension(cfg)]),
    )
    c = TestClient(app, base_url="https://testserver")
    r = c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"})
    c.headers["x-csrf"] = r.json()["csrf"]
    return c


def test_api_apagado_de_serie_y_mal_planteada(store: Store, tmp_path: Path) -> None:
    c = _api(store, tmp_path)
    assert c.get("/api/editor").json() == {"activo": False, "version": 0}
    assert c.post("/api/editor/mal", json={"key": "c:toolu_1"}).status_code >= 400
    r = c.put("/api/editor", json={"if_version": 0, "activo": True})
    assert r.json() == {"activo": True, "version": 1}
    red = {"titulo": "t", "subtitulo": "", "pasos": []}
    store.set("redacciones", "a", {"key": "c:toolu_1", "t": 1.0, "redaccion": red}, None)
    assert c.post("/api/editor/mal", json={"key": "c:toolu_1"}).status_code == 200
    quejas = [d for d in store.list("redacciones") if d["id"].startswith("q-")]
    assert [d["data"]["veces"] for d in quejas] == [1]


def test_apagado_no_llama(store: Store, argv_log: Path) -> None:
    antes, _ = _dos_vistas(store)
    assert len(antes["preguntas_chat"]) == 1 and "editor" not in antes
    assert "redaccion" not in antes["preguntas_chat"][0]
    assert not argv_log.exists()


def test_encendido_llega_reescrita_con_una_sola_llamada(
    store: Store, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_RESULTADO", json.dumps(BUENA))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-no")
    store.set("config", "editor", {"activo": True}, None)
    antes, despues = _dos_vistas(store)
    assert antes["preguntas_chat"] == [] and antes["editor"] == {"redactando": 1}
    (carta,) = despues["preguntas_chat"]
    assert carta["editor"] == "publicada"
    opciones = carta["redaccion"]["pasos"][0]["opciones"]
    assert opciones[0]["label"] == "Cobrar 9 € al mes (Recomendada)"
    assert carta["questions"][0]["options"][0]["label"] == "9 €/mes (Recomendada)"
    (llamada,) = argv_log.read_text().splitlines()
    argv = json.loads(llamada)["argv"]
    assert argv[argv.index("--tools") + 1] == "" and "--no-session-persistence" in argv


def test_salida_invalida_deja_la_original(
    store: Store, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_RESULTADO", "no es un JSON")
    store.set("config", "editor", {"activo": True}, None)
    _, despues = _dos_vistas(store)
    assert "redaccion" not in despues["preguntas_chat"][0]
    assert len(argv_log.read_text().splitlines()) == 1  # no se reintenta


def test_no_vale_si_cambia_opciones_cifras_o_comandos() -> None:
    entrada = editor._de_chat({"title": "x", "questions": [PREGUNTA]})
    assert entrada and editor.validar(json.dumps(BUENA), entrada)
    una_menos, cambiadas, inventada = (json.loads(json.dumps(BUENA)) for _ in range(3))
    una_menos["pasos"][0]["opciones"].pop()
    a, b = cambiadas["pasos"][0]["opciones"]
    a["label"], b["label"] = b["label"], a["label"]
    inventada["subtitulo"] = "Ya pagan 40 personas."
    for mala in (una_menos, cambiadas, inventada):
        assert editor.validar(json.dumps(mala), entrada) is None
    entrada["pasos"][0]["opciones"][1]["efecto"] = "Corre `make deploy`."
    assert editor.validar(json.dumps(BUENA), entrada) is None
    permiso = {**PREGUNTA, "header": "Permiso"}
    assert editor._de_chat({"questions": [permiso]}) is None


def test_no_vale_si_cambia_una_negacion_o_pierde_que_no_hay_vuelta() -> None:
    q = {
        "question": "¿Borramos las copias? No se puede deshacer.",
        "options": [{"label": "Borrar", "description": ""}, {"label": "No borrar"}],
    }
    entrada = editor._de_chat({"title": "x", "questions": [q]})
    assert entrada

    def redaccion(pregunta: str, a: str, b: str) -> str:
        opciones = [{"i": 0, "label": a, "efecto": ""}, {"i": 1, "label": b, "efecto": ""}]
        paso = {"pregunta": pregunta, "opciones": opciones}
        return json.dumps({"titulo": "Copias", "pasos": [paso]})

    buena = "¿Borramos las copias? No se puede deshacer."
    assert editor.validar(redaccion(buena, "Borrarlas", "No borrarlas"), entrada)
    assert editor.validar(redaccion(buena, "No borrarlas", "Borrarlas"), entrada) is None
    assert (
        editor.validar(redaccion("¿Borramos las copias?", "Borrar", "No borrar"), entrada) is None
    )
