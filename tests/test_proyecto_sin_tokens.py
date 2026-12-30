"""Un proyecto sin tokens asignados está apagado: no pone nada en el Feed y no pierde nada."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import avisos_feed, bandeja, circulo, mazo_voz, orden_proyectos
from bandeja.store import Store

AHORA = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    store = Store(tmp_path / "t.db")
    for scope in ("web", "app", "plugins"):
        store.set("tasks", f"T-{scope}", pregunta(scope), None)
    return store


def pregunta(scope: str) -> dict[str, Any]:
    return {
        "scope": scope,
        "title": f"Elegir en {scope}",
        "status": "blocked-question",
        "question": {"id": "q1", "to": "yo", "text": "¿Cuál?", "options": ["Una", "Otra"]},
    }


def encender(store: Store, *scopes: str) -> None:
    store.set("config", "automaticas", {"proyectos": list(scopes)}, None)


def repartir(store: Store, **pct: float) -> None:
    doc = store.get("config", "reparto")
    store.set("config", "reparto", {"vigente": {"pct": pct}}, doc["version"] if doc else None)


def en_el_feed(store: Store) -> set[str]:
    return {i["scope"] for i in bandeja.items(store, None, AHORA)["preguntas"]}


def test_sin_reparto_elegido_no_se_apaga_nadie(store: Store) -> None:
    encender(store, "web", "app")
    assert en_el_feed(store) == {"web", "app", "plugins"}


def test_fuera_del_reparto_o_a_cero_calla_y_vuelve_al_darle_tokens(store: Store) -> None:
    encender(store, "web", "app")
    repartir(store, web=1.0, app=0.0)

    assert en_el_feed(store) == {"web"}
    assert {c.tarjeta.proyecto for c in mazo_voz.cartas(store, AHORA)} == {"web"}
    assert set(avisos_feed.cartas(store, None, AHORA, None)) == {
        i["key"] for i in bandeja.items(store, None, AHORA)["preguntas"]
    }
    guardada = store.get("tasks", "T-plugins")
    assert guardada and guardada["version"] == 1  # ni borrada ni contestada

    repartir(store, web=0.5, app=0.3, plugins=0.2)
    assert en_el_feed(store) == {"web", "app", "plugins"}


def test_el_recien_encendido_tiene_su_parte(store: Store) -> None:
    repartir(store, web=0.5, app=0.5)
    encender(store, "web", "app", "plugins")
    assert en_el_feed(store) == {"web", "app", "plugins"}


@pytest.mark.parametrize("encendidos", [("web",), ()])
def test_el_cero_elegido_calla_con_uno_o_ningun_encendido(
    store: Store, encendidos: tuple[str, ...]
) -> None:
    encender(store, *encendidos)
    repartir(store, web=1.0, app=0.0)
    assert en_el_feed(store) == {"web"}


def test_el_unico_encendido_lo_tiene_todo(store: Store) -> None:
    encender(store, "plugins")  # no estaba cuando se eligió el reparto
    repartir(store, web=1.0, app=0.0)
    assert en_el_feed(store) == {"web", "plugins"}


def test_el_limite_semanal_manda_sobre_el_reparto(store: Store) -> None:
    encender(store, "web", "app")
    repartir(store, web=1.0, app=0.0)
    store.set(circulo.COLECCION, circulo.DOC, {"millones": {"web": 0, "plugins": 5}}, None)
    assert en_el_feed(store) == {"plugins"}


def test_con_el_reparto_ilegible_no_se_apaga_nadie(store: Store) -> None:
    encender(store, "web", "app")
    store.set("config", "reparto", {"vigente": "roto"}, None)
    assert not orden_proyectos.sin_tokens(store)("plugins")
