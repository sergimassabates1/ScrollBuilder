"""Las tareas automáticas se encienden desde «En directo», también cuando están todas apagadas, y sus
topes se cambian ahí, en las barras de «Tu equipo»."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_web_circulo_navegador import PROYECTOS, sembrar

from bandeja import automaticas, concurrencia, recursos
from bandeja.circulo_ext import extension
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_se_encienden_y_se_apagan_desde_en_directo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    equipo = recursos.Lectura(33, 8, 0.5, 16, mem_total_gb=64)
    monkeypatch.setattr(recursos, "leer", lambda: equipo)
    proyectos: dict[str, Any] = {}
    for pid, nombre in PROYECTOS:
        (tmp_path / pid).mkdir()
        proyectos[pid] = {"repo": str(tmp_path / pid), "name": nombre}
    datos = {"data_dir": tmp_path / "datos", "auth_path": tmp_path / "auth.json"}
    cfg = Config.model_validate({**datos, "proyectos": proyectos})
    store = Store(tmp_path / "t.db")
    sembrar(store)
    store.set("config", "concurrencia", {"min": 4, "media": 8, "max": 8}, None)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro, cfg=cfg) as url:
        res = guion(
            "directo_automaticas_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[str(ancho)],
        )
    assert res["errores"] == [] and res["desborda"] is False
    if ancho == 390:  # sin solape, el caso de 16 y 17 no probaría nada
        assert res["encima"] == "max"
    assert (res["apagadas"], res["botonMuerto"], res["equipoAntes"]) == ("Apagadas", 0, False)
    assert res["pide"].endswith("Elige un proyecto y pulsa «Encender».")
    assert res["falta"] == "Falta pulsar «Encender»."  # el interruptor solo no enciende nada
    assert res["focoChoque"].startswith("p-")
    assert res["plegado"]  # abierto, el círculo no cabría en la primera pantalla
    assert (res["numeros"], res["sinPulsar"]) == (False, 0)
    # Una sola petición: o se guarda todo o nada
    assert res["envios"] == ["/api/automaticas/proyectos"]
    assert res["encendidas"] == "Tienda"
    assert (res["maxAntes"], res["barra"]) == ("8", "mín 4 · máx 18")
    assert "Blog" not in res["trasChoque"]  # no se guardó encima
    assert (res["focoTras"], res["focoSigue"], res["boton"]) == ("abrir", "abrir", "Apagar")
    # Fallo de red con cambio ajeno: se avisa y lo elegido a medias se suelta
    assert res["redConCambio"][0].startswith("Otra pantalla") and res["redConCambio"][1] == "false"
    assert res["colgado"].startswith("Sin conexión")  # a los 25 s como mucho
    assert automaticas.leer(store).proyectos == ()
    assert concurrencia.propios(store).max == 10 and res["crece"] == "20"
