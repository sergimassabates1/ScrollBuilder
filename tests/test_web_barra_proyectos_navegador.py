"""La barra de proyectos sobre la caja de texto: una línea, el elegido a la vista y lo escrito a salvo.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja import automaticas, i18n
from bandeja.config import Config
from bandeja.store import Store

pytestmark = requiere_playwright

NOMBRES = ["Tienda", "Blog", "App", "Taller de bicicletas del barrio norte"]
NOMBRES += [f"Proyecto de ejemplo {i}" for i in range(5, 13)]


def montar(tmp_path: Path, cuantos: int, idioma: str) -> tuple[Config, Path, Store]:
    cfg = config(tmp_path).model_dump()
    cfg["idioma"] = idioma
    cfg["proyectos" if "proyectos" in cfg else "scopes"] = {
        f"p{i}": {"repo": str(tmp_path), "name": NOMBRES[i]} for i in range(cuantos)
    }
    ruta = tmp_path / "config.toml"
    ruta.write_text("")
    store = Store(tmp_path / "t.db")
    # Uso más reciente: el último proyecto, luego el penúltimo… y una sin proyecto, más antigua.
    for i in range(cuantos):
        cuando = f"2026-01-{i + 2:02d}T00:00:00Z"
        store.set(
            "sessions",
            f"c{i}",
            {
                "scope": f"p{i}",
                "title": f"Charla {i}",
                "createdAt": cuando,
                "lastMessageAt": cuando,
            },
            None,
        )
    ligada = {"scope": "", "title": "De una tarea", "task": "EJ-1"}
    store.set("sessions", "tarea", {**ligada, "createdAt": "2026-01-01T00:00:00Z"}, None)
    return Config.model_validate(cfg), ruta, store


@pytest.mark.parametrize("ancho", [1280, 375])
@pytest.mark.parametrize("cuantos", [0, 1, 3, 12])
def test_barra_de_proyectos(tmp_path: Path, ancho: int, cuantos: int) -> None:
    idioma = "en" if (ancho, cuantos) == (375, 1) else "es"
    cfg, ruta, store = montar(tmp_path, cuantos, idioma)
    try:
        with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg, config_ruta=ruta) as url:
            res: dict[str, Any] = guion(
                "barra_proyectos_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=90,
                extra=[str(ancho), str(cuantos), idioma],
            )
    finally:
        i18n.fijar("es")
    sin = "No project" if idioma == "en" else "Sin proyecto"
    ver, anadir = (
        ("See more", "Add a folder") if idioma == "en" else ("Ver más", "Añadir una carpeta")
    )
    orden = [NOMBRES[i] for i in reversed(range(cuantos))]
    # Al entrar en «Nueva»: marcado el primer proyecto de la config, que ocupa el tercer sitio si no es reciente.
    vista = orden[:3]
    primero = NOMBRES[0] if cuantos else sin
    if primero not in vista:
        vista = [*vista[:2], primero]
    assert res["barra"] == vista and res["elegido"] == [primero]
    assert res["nuevo"] == ("New project" if idioma == "en" else "Nuevo proyecto")
    resto = [n for n in [*orden, sin] if n not in vista]
    assert res["verMas"] == ver and res["menu"] == [*resto, anadir]
    assert res["escape"] == {"cerrado": True, "foco": ver}
    assert all(res["unaLinea"]), res["unaLinea"]
    assert res["teclado"]
    # Solo con nombres largos y sin sitio se desplaza: con los cortos, como si no hubiera tira.
    assert res["desborda"] == (ancho == 375 and cuantos == 12)
    if cuantos:
        # Con el teclado, «Sin proyecto»: ocupa el tercer sitio, y lo escrito sigue.
        assert res["sinProyecto"] == {
            "barra": [*orden[:3][:2], sin] if cuantos >= 3 else [*orden, sin],
            "elegido": [sin],
            "foco": sin,
            "texto": "no me borres",
        }
    if cuantos:
        # En la conversación empezada del proyecto más reciente, otro abre una nueva y lo escrito se va con él.
        assert res["empezada"]["elegido"] == [orden[0]]
        assert res["cambio"] == {
            "cabecera": "New conversation" if idioma == "en" else "Nueva conversación",
            "elegido": [sin],
            "texto": "esto va a otro sitio",
            "adjuntos": ["nota.txt"],
            "antes": "",
        }
        assert store.get("sessions", f"c{cuantos - 1}")["data"]["scope"] == f"p{cuantos - 1}"  # type: ignore[index]
    assert res["enTarea"] == 0
    assert res["pregunta"] == 1 and res["dialogo"] == 1
    assert res["errores"] == []


def test_primero_los_que_mas_tokens_tienen_asignados(tmp_path: Path) -> None:
    """El reparto manda sobre el uso reciente; los que no tienen parte van detrás, por uso."""
    cfg, ruta, store = montar(tmp_path, 5, "es")
    ids = ["p0", "p1", "p2"]
    automaticas.guardar(
        store, proyectos=ids, a_la_vez=3, limite=90, if_version=0, conocidos=cfg.scopes
    )
    store.set("config", "reparto", {"vigente": {"pct": {"p0": 0.2, "p1": 0.5, "p2": 0.3}}}, None)
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg, config_ruta=ruta) as url:
        carpeta = carpeta_capturas(tmp_path)
        res = guion("barra_orden_navegador.js", url, carpeta, timeout=60)
    assert res["barra"] == [NOMBRES[1], NOMBRES[2], NOMBRES[0]]
    assert res["menu"][:2] == [NOMBRES[4], NOMBRES[3]]
    assert res["alCambiar"] == [NOMBRES[0], NOMBRES[2], NOMBRES[1]]
    assert res["tablero"] == [["p0", "p2", "p1"], ["p1", "p2", "p0"]]
    assert res["errores"] == []
