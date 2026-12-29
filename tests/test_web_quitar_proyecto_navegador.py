"""La tarjeta de `quitar_proyecto` en un navegador real. Playwright para Node (`PLAYWRIGHT_NODE`);
sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.config import cargar_config
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.proyecto_nuevo import desde_chat, quitar_chat
from bandeja.store import Store

pytestmark = requiere_playwright


def test_pulsar_la_tarjeta_quita_el_proyecto_de_la_app_sin_recargar(tmp_path: Path) -> None:
    """Si se rompe, no ves el botón, el proyecto quitado sigue en la lista hasta recargar, o el Feed
    te corta la carpeta sobre la que dices que sí."""
    cfg = config(tmp_path)
    otro = tmp_path / "trabajo" / "clientes" / "una-carpeta-de-ejemplo-larga" / "otro"
    otro.mkdir(parents=True)
    ruta = tmp_path / "config.toml"
    ruta.write_text(
        f'[proyectos.demo]\nrepo = "{cfg.scopes["demo"].repo}"\nname = "Demo"\n'
        f'[proyectos.otro]\nrepo = "{otro}"\nname = "Otro"\n'
    )
    cfg.scopes = cargar_config(ruta).scopes
    store = Store(tmp_path / "t.db")
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    ficha = {"proyecto": "otro", "accion": "quitar", "nombre": "Otro"}
    ficha["carpeta"] = str(otro)
    peticion = {"sesion": "s-confirma", "herramienta": quitar_chat.HERRAMIENTA, "datos": ficha}
    store.set(
        desde_chat.COLECCION, "a" * 32, {**peticion, "estado": desde_chat.POR_CONFIRMAR}, None
    )
    pregunta = quitar_chat.pregunta(quitar_chat.respuesta_por_confirmar("a" * 32, ficha))
    paso = {"type": "tool", "id": "t1", "name": quitar_chat.NOMBRE_COMPLETO, "summary": "Otro"}
    pendiente = {"run": "r-confirma", "tool": "t1", "at": at}
    store.set(
        "sessions",
        "s-confirma",
        {"scope": "", "createdAt": at, "preguntaPendiente": pendiente},
        None,
    )
    run = {"session": "s-confirma", "status": "done", "prompt": "quita Otro", "createdAt": at}
    paso |= {"output": "Todavía no", "pregunta": [pregunta]}
    store.set("runs", "r-confirma", {**run, "steps": [paso]}, None)
    registro = Registro([extension(cfg)])
    runner = RunnerFalso(store)
    with servidor(tmp_path, store, runner, registro=registro, cfg=cfg, config_ruta=ruta) as url:
        r = guion("quitar_proyecto_chat_navegador.js", url, carpeta_capturas(tmp_path))
    assert r["errores"] == []
    assert r["enFeed"] == {"entero": True, "carpeta": True, "siDebajo": True}
    assert r["filas"] == 0 and r["botones"] == ["Quitar proyecto", "Ahora no"]
    assert r["antes"] and r["quedaElOtro"]
    assert list(cargar_config(ruta).scopes) == ["demo"]
