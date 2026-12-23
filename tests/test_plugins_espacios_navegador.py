"""Espacios en un navegador real: entrar, trabajar, salir y no quedarse nunca encerrado."""

import json
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext, plugins_ext
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins
from bandeja.store import Store

pytestmark = requiere_playwright


def _carpeta(tmp_path: Path, id_: str, html: str, **extra: object) -> Path:
    ruta = tmp_path / id_
    ruta.mkdir()
    datos = {
        "formato": 1,
        "id": id_,
        "nombre": id_.title(),
        "descripcion": "Prueba.",
        "version": "1.0.0",
        "autor": "Luz",
        "licencia": "MIT",
        "permisos": [],
        **extra,
    }
    (ruta / "bandeja-plugin.json").write_text(json.dumps(datos))
    (ruta / "index.html").write_text(html)
    return ruta


def test_un_espacio_cambia_la_app_y_siempre_se_vuelve(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    p = Plugins(cfg.data_dir)
    p.instalar_carpeta(_carpeta(tmp_path, "normal", "<p>plugin normal</p>"))
    p.instalar_carpeta(
        _carpeta(
            tmp_path,
            "bucle",
            "<p>bucle</p><script>setTimeout(function(){for(;;);},1500)</script>",
            permisos=["espacio.interfaz"],
            espacio={"barra": [{"vista": "plugin", "nombre": "Bucle"}]},
        )
    )
    store = Store(tmp_path / "t.db")
    ext = Registro([mazo_ext.extension(cfg), plugins_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        x = guion("plugins_espacios_navegador.js", url, carpeta_capturas(tmp_path), timeout=180)
    assert x["errores"] == []
    assert x["instalarNoActiva"] is True
    assert x["dentro"] == ["Hoy", "Ayudante", "Avisos", "Más", "Volver a Scroll Builder"]
    assert x["recarga"] == x["dentro"]
    assert x["movil"] == ["Hoy", "Ayudante", "Avisos", "Más", "Volver"]
    assert x["franja"] == ["Mi Negocio", "Recargar", "Volver a Scroll Builder"]
    assert x["cabeFormulario"] is True
    assert x["dosPantallas"] == ["Ana", "Eva", "Luis", "Marta", "Noa"]
    assert x["normalMismaPestana"] is True
    assert x["tituloDentro"] == "Avisos" and x["guiaDentro"] == 0
    assert x["acento"] == "#b4451f" and x["acentoFuera"] == "#5e6ad2"
    assert x["cita"] == "Ana"
    assert x["sesiones"] == ["mi-negocio", None]  # la de dentro y la de fuera
    assert x["proyectos"] == [False, True, True]
    assert "programación" in x["etiqueta"] and x["trasQuitarla"] is None
    assert x["normalDentro"] == "plugin normal"
    assert x["fuera"] == x["antes"]  # la barra de siempre, con lo que tenía fijado
    assert x["conHashNormal"] == x["antes"]
    assert x["trasColgarse"] is True
    assert x["trasDesinstalar"] == x["antes"]
