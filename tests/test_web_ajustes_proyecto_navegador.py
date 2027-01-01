"""Ajustes, «Por proyecto», en un navegador real: lo que se pulsa es lo que se guarda.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

import pytest
from navegador import (
    USUARIO,
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja import git_proyectos
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_los_permisos_se_guardan_como_se_ven(tmp_path: Path, ancho: int) -> None:
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=config(tmp_path)) as url:
        r = guion(
            "ajustes_proyecto_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho)],
        )
    assert r["errores"] == []
    assert r["contadorAlEscribir"] == "1 de 3 propios"
    assert r["desdeRemoto"] == {"push": "no", "merge": "igual", "remoto": "upstream"}
    assert r["desdeIdentidad"] == {"push": "no", "merge": "no", "remoto": "upstream"}
    doc = store.get("config", "git")
    assert doc is not None  # «push» lo volvió a encender la otra ventana
    assert doc["data"]["proyectos"]["demo"] == {
        "push": True,
        "merge": False,
        "remote": "upstream",
    }
    assert "supera 20 MB" in r["grande"] and "no es una imagen" in r["svg"]
    assert "Como mucho 12" in r["demasiadas"] and r["imagenes"] == 12


def test_una_respuesta_que_llega_tarde_no_pinta_los_permisos_de_otro(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    (tmp_path / "otro").mkdir()
    cfg.scopes["otro"] = cfg.scopes["demo"].model_copy(
        update={"repo": tmp_path / "otro", "name": "Otro"}
    )
    git_proyectos.guardar(store, "otro", {"push": False}, if_version=0)
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        r = guion(
            "ajustes_proyecto_orden_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO],
        )
    assert r["errores"] == []
    assert r["cargando"] == 0  # mientras llega no se ven los del anterior
    assert r["trasCambiar"] == "igual"  # los de «Demo», no el «No» de «Otro»
    assert r["guardando"] and r["otraVez"]
    assert r["trasGuardar"] == "no" and r["trasLaVieja"] == "no"


def test_guardar_sin_respuesta_se_dice_y_se_reintenta_sin_perder_el_foco(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=config(tmp_path)) as url:
        r = guion(
            "ajustes_proyecto_espera_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO],
        )
    assert r["errores"] == []
    assert "no sé si se guardó" in r["aviso"] and r["boton"] == "Reintentar"
    assert r["focoSinRespuesta"] == "git:btn pri aj-guardar pp-guardar"
    assert r["focoGuardado"].startswith("git:aj-aviso")  # ya no queda nada que guardar
    doc = store.get("config", "git")
    assert doc is not None and doc["data"]["proyectos"]["demo"]["push"] is False


def test_un_cambio_que_llega_antes_de_escribir_no_borra_lo_escrito(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=config(tmp_path)) as url:
        r = guion(
            "ajustes_proyecto_cambio_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO],
        )
    assert r["errores"] == []
    assert r["git"] == {"trasAviso": "upstream", "alFinal": "upstream"}
    assert r["ide"] == {"trasAviso": "Verde y sin sombras", "alFinal": "Verde y sin sombras"}
    doc = store.get("config", "git")
    assert doc is not None  # el «push» que cambió el otro sigue como lo dejó
    assert doc["data"]["proyectos"]["demo"] == {"push": False, "remote": "upstream"}


def test_subir_imagenes_escribiendo_no_esconde_el_fallo_ni_frena_guardar(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=config(tmp_path)) as url:
        r = guion(
            "ajustes_proyecto_subida_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO],
        )
    assert r["errores"] == []
    assert r["fallo"] == {
        "aviso": "No se pudo subir la imagen.",
        "cursor": True,
        "texto": "Verde y gris",
    }
    assert r["listo"] == {"subir": "Añadir imágenes", "guardar": True, "cursor": True}
    assert r["dos"] == {"cursor": True, "texto": "Verde y gris, sin sombras"}
    assert r["imagenes"] == 3
    ide = store.get("scopes", "demo")  # lo del primer toque en «Guardar»
    assert ide is not None and "Verde y gris" in str(ide["data"])


@pytest.mark.parametrize("ancho", [390, 375])
def test_la_marca_sin_sesion_se_dice_como_en_el_proyecto_nuevo(tmp_path: Path, ancho: int) -> None:
    store = Store(tmp_path / "t.db")
    marca = {"aLaVista": True, "esperaLogo": True, "motivo": "sin_sesion"}
    store.set("proyecto_nuevo", "creado-x", {"respuesta": {"id": "demo"}, "marca": marca}, None)
    with servidor(tmp_path, store, RunnerFalso(store), cfg=config(tmp_path)) as url:
        r = guion(
            "ajustes_proyecto_sesion_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho)],
        )
    assert r["errores"] == [] and r["cabe"]
    assert r["orden"] == "claude auth login" and "`" not in r["texto"]
    assert "Claude Code no tiene la sesión iniciada en tu ordenador." in r["texto"]


@pytest.mark.parametrize("ancho", [390, 1280])
def test_al_recargar_en_ajustes_los_bloques_del_proyecto_cargan(tmp_path: Path, ancho: int) -> None:
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=config(tmp_path)) as url:
        r = guion(
            "ajustes_proyecto_recarga_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho)],
        )
    assert r["errores"] == [] and not r["dentro"]  # se dibujó antes de saber que hay sesión
    assert r["cargados"], r["pp"]  # antes: solo el título, sin volver a pedirlos
    assert r["ci"], "«Comprobaciones» no pidió sus datos"
