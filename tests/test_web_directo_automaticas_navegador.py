"""Las tareas automáticas se encienden desde «En directo», también cuando están todas apagadas."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_web_circulo_navegador import PROYECTOS, sembrar

from bandeja import automaticas, concurrencia
from bandeja.circulo_ext import extension
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_se_encienden_y_se_apagan_desde_en_directo(tmp_path: Path, ancho: int) -> None:
    proyectos: dict[str, Any] = {}
    for pid, nombre in PROYECTOS:
        (tmp_path / pid).mkdir()
        proyectos[pid] = {"repo": str(tmp_path / pid), "name": nombre}
    datos = {"data_dir": tmp_path / "datos", "auth_path": tmp_path / "auth.json"}
    cfg = Config.model_validate({**datos, "proyectos": proyectos})
    store = Store(tmp_path / "t.db")
    sembrar(store)
    # Una media puesta de antes y ningún máximo: sin proponerla, encenderlas las dejaría de una en una
    store.set("config", "concurrencia", {"min": 4, "media": 8}, None)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro, cfg=cfg) as url:
        res = guion(
            "directo_automaticas_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[str(ancho)],
        )
    assert res["errores"] == [] and res["desborda"] is False
    assert (res["apagadas"], res["botonMuerto"], res["equipoAntes"]) == ("Apagadas", 0, False)
    assert res["pide"].endswith("Elige un proyecto y pulsa «Encender».")
    assert res["falta"] == "Falta pulsar «Encender»."  # el interruptor solo no enciende nada
    assert res["focoChoque"].startswith("p-")
    assert res["plegado"]  # abierto, el círculo no cabría en la primera pantalla
    assert (res["propone"], res["sinPulsar"]) == ("8", 0)
    # Una sola petición: o se guarda todo o nada
    assert res["envios"] == ["/api/automaticas/proyectos"]
    assert res["encendidas"] == "Tienda · hasta 7 a la vez"
    assert res["trasChoque"] == "Tienda · hasta 12 a la vez"  # sin Blog: no se guardó encima
    assert (res["focoTras"], res["focoSigue"], res["boton"]) == ("abrir", "abrir", "Apagar")
    # Fallo de red con cambio ajeno: se avisa y lo elegido a medias se suelta
    assert res["redConCambio"][0].startswith("Otra pantalla") and res["redConCambio"][1] == "false"
    assert res["colgado"].startswith("Sin conexión")  # a los 25 s como mucho
    assert automaticas.leer(store).proyectos == ()
    assert concurrencia.propios(store).max == 6
