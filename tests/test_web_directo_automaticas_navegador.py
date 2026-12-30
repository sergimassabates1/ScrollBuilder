"""Las tareas automáticas se encienden, se paran, se priorizan, se vetan y se reparten desde «En directo»,
a 390 y a 1280 px; en Ajustes ya no hay bloque. Los topes se cambian en las barras de «Tu equipo»."""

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
    # Sin nada encendido: los interruptores están y la frase dice qué tocar, en «En directo»
    assert res["apagadas"].startswith("Enciende un proyecto")
    assert res["interruptoresApagados"] is True
    # Un toque enciende, sin confirmar: un envío y el Automode, que sale al encender, dice «Encendido»
    assert res["encendida"] == "true" and res["automodeTras"] == "Encendido"
    assert res["envios"] == ["PUT /api/automaticas/proyectos"]
    assert res["servidorEncendida"] is True
    # Fila abierta: prioritario, pausa y veto se guardan desde la fila, y el foco se queda en el mismo botón
    assert res["prioFoco"] == "tienda:1" and res["prioServidor"] is True
    assert res["pausaFoco"] == "tienda" and res["pausaServidor"] is True
    assert "en pausa" in res["enPausaFila"] and res["pausaQuitada"] is True
    assert res["vetoServidor"] is True and res["vetoQuitado"] is True
    # Con dos encendidos, el reparto sale en «Más ajustes» y se guarda desde ahí
    assert res["repartoServidor"] == {"tienda": 60, "blog": 40}
    # Ajustes ya no tiene el bloque
    assert res["textoEnAjustes"] is False and res["controlesEnAjustes"] == 0
    # Apagar desde la misma pantalla
    assert res["apagadasTras"].startswith("Enciende un proyecto") and res["servidorApagado"] is True
    # Choque con otra pestaña: se dice, se relee y el foco sigue en el interruptor
    assert res["focoChoque"] == "app" and res["estadoChoque"] == "false"
    assert res["focoTras"] == "app"
    # Otra pantalla enciende otros mientras esta tiene el suyo viejo: no se guarda encima
    assert res["trasChoque"] == ["false", "true", "true"] and res["envioTrasChoque"] == [
        "PUT /api/automaticas/proyectos"
    ]
    # Corte al guardar: se vuelve a leer y los interruptores enseñan lo guardado de verdad [blog, app]
    aviso = "Sin conexión al guardar lo de Blog: ya ves cómo ha quedado"
    assert res["redSinLlegar"] == [aviso, "false", "false"]
    assert res["redConCambio"] == [aviso, "false", "true"]
    assert res["redLlegada"] == [aviso, "true", "true"]
    # A los 25 s como mucho sale el aviso del corte por tiempo (el del paso anterior ya está cerrado)
    assert res["colgado"].startswith("El PC tardó")
    assert automaticas.leer(store).proyectos == ()
    # Las barras de «Tu equipo» (máximo y mínimo) se guardan aparte
    assert (res["maxAntes"], res["barra"]) == ("8", "mín 4 · máx 18")
    assert concurrencia.propios(store).max == 10 and res["crece"] == "20"
