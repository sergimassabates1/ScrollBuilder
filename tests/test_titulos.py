import asyncio
import json
from pathlib import Path

import pytest

from bandeja import titulos
from bandeja.store import Store
from bandeja.titulos import Titulador, argv_titulo, limpiar

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    s.set("sessions", "s1", {"title": "quiero que las conversaciones tengan título"}, None)
    return s


def _titulo(store: Store) -> str:
    doc = store.get("sessions", "s1")
    assert doc is not None
    return str(doc["data"]["title"])


def test_argv_titulo_barato_y_sin_herramientas() -> None:
    argv = argv_titulo("claude")
    assert argv[argv.index("--model") + 1] == "haiku"
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--max-turns") + 1] == "1"
    assert "--no-session-persistence" in argv
    assert "--strict-mcp-config" in argv
    assert "2 a 4 palabras" in argv[argv.index("--system-prompt") + 1]
    assert "bypassPermissions" not in argv


@pytest.mark.parametrize(
    ("bruto", "titulo"),
    [
        ("Títulos automáticos con Haiku", "Títulos automáticos con Haiku"),
        ("«demo de Proyecto A».\n", "Demo de Proyecto A"),
        ('Título: "Precio del plan Pro"', "Precio del plan Pro"),
        ("**Menú semanal**", "Menú semanal"),
        ("Reunión a las 10:30", "Reunión a las 10:30"),
        ("Ratio 16:9 del vídeo", "Ratio 16:9 del vídeo"),
        ("DEMO-12: títulos con Haiku", "Títulos con Haiku"),
        ("Título de conversación: Ajuste de títulos automáticos", "Ajuste de títulos automáticos"),
        (
            "Es solo un comando de slash, sin contenido.\n\nSemana del proyecto",
            "Semana del proyecto",
        ),
        ("\n\nEstado de la demo de Proyecto A", "Estado de la demo de Proyecto A"),
        ("", None),
        ("   ", None),
        ("Claro, aquí tienes un título que resume muy bien de qué va todo esto", None),
    ],
)
def test_limpiar(bruto: str, titulo: str | None) -> None:
    assert limpiar(bruto) == titulo


def test_pone_el_titulo_de_haiku_con_la_clave_del_usuario(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    monkeypatch.setenv("FAKE_CLAUDE_RESULTADO", "Títulos automáticos con Haiku")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-mia")

    async def correr() -> None:
        tarea = Titulador(store, FAKE).lanzar(
            "s1", "quiero que las conversaciones tengan título", _titulo(store)
        )
        assert tarea is not None
        await tarea

    asyncio.run(correr())
    assert _titulo(store) == "Títulos automáticos con Haiku"
    llamada = json.loads(log.read_text())
    assert llamada["stdin"] == "<mensaje>\nquiero que las conversaciones tengan título\n</mensaje>"
    assert llamada["env"]["ANTHROPIC_API_KEY"] == "sk-mia"


def test_no_pisa_el_titulo_que_el_usuario_cambio(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_RESULTADO", "Otro título")
    provisional = _titulo(store)
    doc = store.get("sessions", "s1")
    assert doc is not None
    store.update("sessions", "s1", {"title": "El mío"}, doc["version"])
    asyncio.run(Titulador(store, FAKE).titular("s1", "hola", provisional))
    assert _titulo(store) == "El mío"


def test_si_falla_se_queda_el_provisional(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "1")
    provisional = _titulo(store)
    asyncio.run(Titulador(store, FAKE).titular("s1", "hola", provisional))
    assert _titulo(store) == provisional


def test_sin_claude_no_rompe(store: Store) -> None:
    provisional = _titulo(store)
    asyncio.run(Titulador(store, "/no/existe/claude").titular("s1", "hola", provisional))
    assert _titulo(store) == provisional


def test_solo_adjuntos_no_lanza(store: Store) -> None:
    async def correr() -> object:
        return Titulador(store, FAKE).lanzar("s1", "  ", "1 adjunto")

    assert asyncio.run(correr()) is None


def test_colgado_se_corta_y_se_queda_el_provisional(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_HANG", "1")
    monkeypatch.setattr(titulos, "TIMEOUT_S", 0.5)
    provisional = _titulo(store)
    asyncio.run(Titulador(store, FAKE).titular("s1", "hola", provisional))
    assert _titulo(store) == provisional


def test_reintenta_si_el_runner_escribe_a_la_vez(store: Store) -> None:
    provisional = _titulo(store)
    t = Titulador(store, FAKE)
    real = store.update
    choques = [True]  # la primera escritura choca con la del runner

    def update(coll: str, id_: str, datos: dict, version: int):  # type: ignore[no-untyped-def,type-arg]
        if choques:
            choques.pop()
            doc = store.get(coll, id_)
            assert doc is not None
            real(coll, id_, {"started": True}, doc["version"])  # el runner se cuela
        return real(coll, id_, datos, version)

    store.update = update  # type: ignore[method-assign]
    t._poner("s1", "Título nuevo", provisional)
    doc = store.get("sessions", "s1")
    assert doc is not None
    assert doc["data"]["title"] == "Título nuevo"
    assert doc["data"]["started"] is True
