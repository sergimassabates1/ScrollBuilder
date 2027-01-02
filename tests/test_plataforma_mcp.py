"""Usar Scroll Builder desde un chat: ver el Feed, enseñar una carta y crear una tarea."""

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja, mcp_bandeja, plataforma_mcp
from bandeja.config import Config, ScopeCfg
from bandeja.extensiones import Nucleo, Registro
from bandeja.hilo import Pasos
from bandeja.proyecto_nuevo import atender, desde_chat
from bandeja.runner import argv_ligera
from bandeja.store import Store


@pytest.fixture
def nucleo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Nucleo:
    cfg = Config(data_dir=tmp_path, proyectos={"web": ScopeCfg(name="Mi web", repo=tmp_path)})
    store = Store(tmp_path / "db.sqlite")
    store.set("scopes", "web", {"name": "Mi web", "prefix": "WEB"}, None)
    store.set(
        "tasks",
        "WEB-1",
        {
            "scope": "web",
            "title": "Elegir el precio",
            "status": "blocked-question",
            "owner": "web-cos",
            "updatedAt": "2026-01-01T00:00:00Z",
            "question": {
                "id": "q1",
                "at": "2026-01-01T00:00:00Z",
                "text": "¿Cuánto cobramos?",
                "to": "yo",
                "options": ["9 euros", "19 euros"],
                "recommendation": "19 euros",
            },
        },
        None,
    )
    n = Nucleo(store=store, cfg=cfg, registro=Registro([]))
    monkeypatch.setattr(mcp_bandeja, "_nucleo_cache", [n])
    monkeypatch.setenv(mcp_bandeja.ENV_SESION, "s1")
    return n


def _chat(n: Nucleo, **datos: Any) -> None:
    n.store.set("sessions", "s1", {"usuarioAt": "2026-01-01T00:00:00Z", **datos}, None)


def _llamar(nombre: str, **args: Any) -> tuple[str, bool]:
    r = plataforma_mcp.llamar(nombre, args)
    return r["content"][0]["text"], r["isError"]


def _listadas() -> set[str]:
    r = mcp_bandeja.responder({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r is not None
    return {t["name"] for t in r["result"]["tools"]} & set(plataforma_mcp.HERRAMIENTAS)


def test_solo_las_tiene_un_chat_que_lleva_el_usuario(nucleo: Nucleo) -> None:
    assert _listadas() == set()  # no se sabe quién llama
    _chat(nucleo, auto=True, usuarioAt=None)
    assert _listadas() == set() and _llamar("feed")[1]
    nucleo.store.update("sessions", "s1", {"usuarioAt": "2026-01-02T00:00:00Z"}, 1)
    assert _listadas() == set(plataforma_mcp.HERRAMIENTAS)


def test_el_chat_sin_proyecto_las_lleva_permitidas(nucleo: Nucleo) -> None:
    argv = argv_ligera(
        session_id="s1", resume=False, model="sonnet", cfg=nucleo.cfg, crea_proyectos=True
    )
    permitidas = argv[argv.index("--allowedTools") + 1].split(",")
    assert {f"mcp__bandeja__{h}" for h in plataforma_mcp.HERRAMIENTAS} <= set(permitidas)


def test_feed_lee_las_cartas_y_filtra_por_proyecto(nucleo: Nucleo) -> None:
    _chat(nucleo)
    texto, error = _llamar("feed", proyecto="mi web")
    assert not error and "Elegir el precio" in texto and "¿Cuánto cobramos?" in texto
    assert _llamar("feed", sobre="facturas")[0] == "No hay nada esperando en el Feed con eso."
    texto, error = _llamar("feed", proyecto="otro")
    assert error and "Mi web" in texto


@pytest.mark.parametrize("ref", ["WEB-1", "web 1", "el precio"])
def test_ensenar_deja_la_tarjeta_en_el_chat(nucleo: Nucleo, ref: str) -> None:
    _chat(nucleo)
    texto, error = _llamar("ensenar", ref=ref)
    assert not error
    pasos = Pasos("/tmp", None)
    pasos.herramienta(
        {"type": "tool_use", "id": "t1", "name": plataforma_mcp.NOMBRE_ENSENAR, "input": {}}
    )
    (ev,) = pasos.resultado({"tool_use_id": "t1", "content": texto})
    carta = ev["carta"]
    assert carta["tarea"] == "WEB-1" and carta["key"].startswith("t:WEB-1")
    assert carta["opciones"][carta["recomendada"]] == "19 euros"


def test_ensenar_una_tarea_que_no_esta_en_el_feed(nucleo: Nucleo) -> None:
    _chat(nucleo)
    # En marcha en manos de Claude: una sin empezar acaba en el Feed cuando su carta está preparada (en segundo
    # plano), y según lo que tardara la prueba la encontraba o no.
    en_marcha = {"status": "running", "lane": {"by": "claude"}}
    tarea = {"scope": "web", "title": "Cambiar el logo", **en_marcha}
    nucleo.store.set("tasks", "WEB-2", tarea, None)
    ficha = plataforma_mcp.ficha_ensenada(_llamar("ensenar", ref="logo")[0])
    assert ficha and ficha["tarea"] == "WEB-2" and ficha["key"] == ""
    assert _llamar("ensenar", ref="submarino")[1]


def test_crear_tarea_en_un_chat_de_proyecto(nucleo: Nucleo) -> None:
    _chat(nucleo, scope="web")
    texto, error = _llamar("crear_tarea", titulo="Poner analítica")
    assert not error and "WEB-2" in texto
    doc = nucleo.store.get("tasks", "WEB-2")
    assert doc and doc["data"]["status"] == "frontier" and doc["data"]["owner"] != "yo"
    assert "Ya existe" in _llamar("crear_tarea", titulo="poner analitica")[0]
    _llamar("crear_tarea", titulo="Llamar al gestor", para="usuario")
    doc = nucleo.store.get("tasks", "WEB-3")
    assert doc and doc["data"]["owner"] == "yo"


@pytest.mark.parametrize(
    ("usadas", "suya"), [([], False), (["WebFetch"], True), (["mcp__bandeja__feed"], True)]
)
def test_sin_proyecto_la_tarea_no_empieza_sola_si_se_leyo_algo(
    nucleo: Nucleo, tmp_path: Path, usadas: list[str], suya: bool
) -> None:
    _chat(nucleo)

    class Runner:
        def herramientas_en_curso(self, _sesion: str) -> list[str]:
            return [*usadas, plataforma_mcp.NOMBRE_CREAR_TAREA]

    async def abrir(*_: str) -> str:
        raise AssertionError("una tarea no abre conversación")

    creador = atender.Creador(
        Nucleo(store=nucleo.store, cfg=nucleo.cfg, registro=nucleo.registro, runner=Runner()),
        tmp_path / "config.toml",
        al_anadir=lambda: None,
        abrir=abrir,
    )

    async def pedir_y_atender() -> str:
        peticion = asyncio.create_task(
            asyncio.to_thread(_llamar, "crear_tarea", titulo="Poner analítica", proyecto="web")
        )
        while not peticion.done():
            await asyncio.gather(*await creador.ronda())
            await asyncio.sleep(0.05)
        return (await peticion)[0]

    texto = asyncio.run(pedir_y_atender())
    doc = nucleo.store.get("tasks", "WEB-2")
    assert doc and (doc["data"]["owner"] == "yo") is suya
    assert ("sin empezar sola" in texto) is suya
    pedida = nucleo.store.list(desde_chat.COLECCION)[0]["data"]
    assert pedida["estado"] == desde_chat.HECHA and "datos" not in pedida
    assert json.dumps(pedida)


@pytest.mark.parametrize("marca", ["launcher", "review"])
def test_las_automaticas_no_las_tienen_ni_tras_contestarles(nucleo: Nucleo, marca: str) -> None:
    _chat(nucleo, **{marca: "WEB-1"}, auto=True, scope="web")
    assert _listadas() == set() and _llamar("crear_tarea", titulo="Otra")[1]
    assert nucleo.store.get("tasks", "WEB-2") is None


def test_feed_cuenta_lo_que_la_voz_no_lee(nucleo: Nucleo, monkeypatch: pytest.MonkeyPatch) -> None:
    _chat(nucleo)
    original = bandeja.items

    def items(*args: Any, **kw: Any) -> Any:
        extra = {
            "key": "r:WEB-9",
            "id": "WEB-9",
            "scope": "web",
            "title": "Landing entregada",
            "resumen": "La landing ya está publicada",
        }
        return {**original(*args, **kw), "resultados": [extra]}

    monkeypatch.setattr(bandeja, "items", items)
    assert "Landing entregada" in _llamar("feed")[0]
    ficha = plataforma_mcp.ficha_ensenada(_llamar("ensenar", ref="landing")[0])
    assert ficha and ficha["key"] == "r:WEB-9" and ficha["tarea"] == "WEB-9"
    assert ficha["texto"] == "La landing ya está publicada"


def test_la_imagen_de_un_resultado_no_se_cuenta_aparte(
    nucleo: Nucleo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La voz lee la imagen suelta; en el chat va la carta «Resultado», y solo ella."""
    _chat(nucleo)
    imagen = {"key": "v:" + "a" * 32, "id": "a" * 32, "scope": "web", "title": "Charla"}
    imagen |= {"titulo": "Portada nueva", "nota": "", "since": "2026-12-25T09:00:00Z"}
    imagen |= {"session": "s1", "clase": "imagen", "origen": "captura"}
    carta = {"key": "e:WEB-9@x", "id": "WEB-9", "scope": "web", "title": "Landing entregada"}
    original = bandeja.items

    def items(
        store: Any, scope: Any, ahora: Any, ficha_de: Any = None, registro: Any = None
    ) -> Any:
        b = original(store, scope, ahora, ficha_de, registro)
        if registro is None:
            return {**b, "visuales_por_juzgar": [imagen]}
        return {**b, "visuales_por_juzgar": [], "resultados": [carta]}

    monkeypatch.setattr(bandeja, "items", items)
    dicho = _llamar("feed")[0]
    assert "Landing entregada" in dicho and "Portada nueva" not in dicho


def test_una_carta_larga_tambien_sale(nucleo: Nucleo) -> None:
    _chat(nucleo)
    doc = nucleo.store.get("tasks", "WEB-1")
    assert doc
    q = {**doc["data"]["question"], "text": "¿" + "x" * 600, "options": ["y" * 500] * 4}
    nucleo.store.update("tasks", "WEB-1", {"question": q}, doc["version"])
    pasos = Pasos("/tmp", None)
    pasos.herramienta(
        {"type": "tool_use", "id": "t1", "name": plataforma_mcp.NOMBRE_ENSENAR, "input": {}}
    )
    (ev,) = pasos.resultado({"tool_use_id": "t1", "content": _llamar("ensenar", ref="WEB-1")[0]})
    assert ev["carta"]["tarea"] == "WEB-1"


@pytest.mark.parametrize(("scope", "cerrada"), [("", True), ("web", False)])
def test_tras_leer_el_feed_el_chat_sin_proyecto_no_navega(
    nucleo: Nucleo, scope: str, cerrada: bool
) -> None:
    _chat(nucleo, scope=scope)
    argv = argv_ligera(
        session_id="s1", resume=False, model="sonnet", cfg=nucleo.cfg, crea_proyectos=True
    )
    ajustes = json.loads(argv[argv.index("--settings") + 1])
    (regla,) = ajustes["hooks"]["PreToolUse"]
    orden = regla["hooks"][0]["command"]
    assert subprocess.run(orden, shell=True, check=False).returncode == 0
    _llamar("feed")
    assert (subprocess.run(orden, shell=True, check=False).returncode == 2) is cerrada


def test_lo_que_la_voz_no_contesta_dice_su_pregunta_y_no_la_frase_de_la_llamada(
    nucleo: Nucleo,
) -> None:
    _chat(nucleo)
    doc = nucleo.store.get("tasks", "WEB-1")
    assert doc
    q = {k: v for k, v in doc["data"]["question"].items() if k not in ("options", "recommendation")}
    nucleo.store.update("tasks", "WEB-1", {"question": q}, doc["version"])
    ficha = plataforma_mcp.ficha_ensenada(_llamar("ensenar", ref="WEB-1")[0])
    assert ficha and ficha["texto"] == "¿Cuánto cobramos?"
    assert "por voz" not in _llamar("feed")[0]
