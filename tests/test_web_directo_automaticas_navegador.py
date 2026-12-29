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
    assert (res["apagadas"], res["sinElegir"], res["equipoAntes"]) == ("Apagadas", True, False)
    assert (res["propone"], res["sinPulsar"]) == ("8", 0)
    # Primero cuántas y luego dónde: al revés arrancarían con el número de antes
    assert res["envios"] == ["/api/automaticas/concurrencia", "/api/automaticas"]
    assert "Tienda" in res["encendidas"] and "7" in res["encendidas"]
    assert (res["focoSigue"], res["boton"]) == ("abrir", "Apagar")
    assert automaticas.leer(store).proyectos == ()
    assert concurrencia.propios(store).max == 7
