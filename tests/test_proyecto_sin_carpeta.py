"""Un proyecto que solo está en el tablero sale en el selector y se le puede poner carpeta."""

from pathlib import Path
from typing import Any

import pytest
from test_proyecto_nuevo import VIEJA, Equipo, casa  # noqa: F401

from bandeja.config import cargar_config


@pytest.fixture
def equipo(casa: Path) -> Equipo:  # noqa: F811
    (casa / "vieja").mkdir()
    equipo = Equipo(casa, VIEJA.format(casa / "vieja"))
    ficha = {"name": "Club de Lectura", "type": "company", "prefix": "CL"}
    equipo.store.set("scopes", "club", ficha, None)
    return equipo


def selector(equipo: Equipo) -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in equipo.web.get("/api/scopes").json()}


def poner(equipo: Equipo, sid: str = "club", **cuerpo: Any) -> Any:
    ruta = f"/api/proyectos/{sid}/carpeta"
    return equipo.web.post(ruta, json=cuerpo, headers=equipo.csrf)


def test_sale_en_el_selector_salvo_quitado_o_cerrado(equipo: Equipo) -> None:
    """Si se rompe, un proyecto creado por Claude en el tablero no se puede elegir para hablar."""
    equipo.store.set("scopes", "fuera", {"name": "F", "fuera": True}, None)
    equipo.store.set("scopes", "cerrada", {"name": "C", "cerrada": True}, None)
    lista = selector(equipo)
    assert lista.keys() == {"vieja", "club"}
    assert lista["club"]["sinCarpeta"] is True and lista["club"]["creado"]
    assert "sinCarpeta" not in lista["vieja"]


def test_carpeta_nueva_conserva_el_id_y_ya_se_puede_conversar(equipo: Equipo) -> None:
    """Si se rompe, sus tareas y su límite se quedan en otro proyecto."""
    r = poner(equipo)
    assert r.status_code == 200, r.text
    carpeta = equipo.casa / "Club de Lectura"
    assert r.json() == {"id": "club", "name": "Club de Lectura", "carpeta": str(carpeta)}
    assert carpeta.is_dir()
    assert cargar_config(equipo.ruta).scopes["club"].repo == carpeta
    doc = equipo.store.get("scopes", "club")
    assert doc is not None and doc["data"]["prefix"] == "CL"
    assert "sinCarpeta" not in selector(equipo)["club"]
    cuerpo = {"texto": "hola", "scope": "club"}
    nueva = equipo.web.post("/api/sesiones", json=cuerpo, headers=equipo.csrf)
    assert nueva.json()["session"]["data"]["scope"] == "club"
    assert poner(equipo).status_code == 400  # ya la tiene


def test_carpeta_que_ya_hay_pasa_los_mismos_filtros(equipo: Equipo) -> None:
    """Si se rompe, se daría acceso a una carpeta que no se puede añadir."""
    (equipo.casa / "lecturas").mkdir()
    assert poner(equipo, ruta="~").status_code == 400
    assert poner(equipo, ruta="~/.config").status_code == 400
    assert poner(equipo, ruta="~/vieja").json()["scope"] == "vieja"
    assert poner(equipo, sid="nadie", ruta="~/lecturas").status_code == 404
    assert selector(equipo)["club"]["sinCarpeta"] is True
    assert poner(equipo, ruta="~/lecturas").json()["id"] == "club"


def test_si_ya_hay_algo_con_su_nombre_no_lo_toma(equipo: Equipo) -> None:
    """Si se rompe, Claude entraría sin avisar en una carpeta con cosas tuyas."""
    suya = equipo.casa / "Club de Lectura"
    suya.mkdir()
    (suya / "notas.txt").write_text("mías")
    r = poner(equipo)
    assert r.status_code == 400 and "Ya hay algo" in r.json()["detalle"]
    assert (suya / "notas.txt").read_text() == "mías"


def test_un_nombre_con_barras_tambien_vale(equipo: Equipo) -> None:
    equipo.store.set("scopes", "ab", {"name": "A/B [prueba]"}, None)
    assert poner(equipo, sid="ab").json()["carpeta"] == str(equipo.casa / "A B prueba")


def test_las_paginas_abiertas_se_enteran(equipo: Equipo) -> None:
    """Si se rompe, un proyecto creado en el móvil no sale en el ordenador hasta recargar."""
    seq = equipo.web.get("/api/cambios?desde=0").json()["seq"]
    sid = equipo.crear("Otro").json()["id"]
    cambios = equipo.web.get(f"/api/cambios?desde={seq}").json()["cambios"]
    assert ["scopes", sid] in cambios


def test_crear_uno_con_su_nombre_no_lo_duplica(equipo: Equipo) -> None:
    """Si se rompe, salen dos iguales en el selector, o se pierde lo que contaste de él."""
    r = equipo.crear("Club de lectura", idea="Un club de barrio", tipo="personal")
    assert r.status_code == 200 and r.json()["id"] == "club", r.text
    assert selector(equipo).keys() == {"vieja", "club"}
    ficha = equipo.ver("club")
    assert (ficha["idea"], ficha["tipo"]) == ("Un club de barrio", "personal")
    doc = equipo.store.get("scopes", "club")
    assert doc is not None and doc["data"]["prefix"] == "CL"


def test_con_los_proyectos_en_una_sola_linea(casa: Path) -> None:  # noqa: F811
    """Si se rompe, en una instalación migrada el botón dice que no puede añadirlo."""
    (casa / "vieja").mkdir()
    (casa / "lecturas").mkdir()
    linea = f'proyectos = {{ "vieja" = {{ "repo" = "{casa}/vieja", "name" = "Vieja" }} }}\n'
    equipo = Equipo(casa, linea)
    equipo.store.set("scopes", "club", {"name": "Club de Lectura", "prefix": "CL"}, None)
    r = poner(equipo, ruta="~/lecturas")
    assert r.status_code == 200, r.text
    scopes = cargar_config(equipo.ruta).scopes
    assert {i: s.repo.name for i, s in scopes.items()} == {"vieja": "vieja", "club": "lecturas"}


def test_tiene_el_mismo_color_en_el_tablero_que_en_el_selector(equipo: Equipo) -> None:
    """Si falla, un proyecto sin color propio sale de un color en el Feed y el Chat y en gris en el
    tablero, antes y después de ponerle carpeta."""

    def colores() -> tuple[str, str, str]:
        entero = equipo.web.get("/api/datos").json()["scopes"]
        uno = equipo.web.get("/api/datos?docs=scopes/club").json()["scopes"]
        tablero = {d["id"]: d["data"].get("color") for d in entero}
        return selector(equipo)["club"]["color"], tablero["club"], uno[0]["data"].get("color")

    antes = colores()
    assert antes[0] and len(set(antes)) == 1
    assert poner(equipo).status_code == 200
    despues = colores()
    assert despues[0] and len(set(despues)) == 1
    doc = equipo.store.get("scopes", "club")
    assert doc is not None and "color" not in doc["data"]  # leer no escribe en la ficha
