"""El panel del micrófono del móvil: bajo, con los colores de cada proyecto y una sola fila de mandos;
cada envío abre su conversación y el Feed dice cómo va. Navegador real a 390 y 375."""

from pathlib import Path
from typing import Any

import pytest
from navegador import requiere_playwright, sin_webkit
from test_plugins_acoplado_navegador import OidoFalso
from test_web_barra_simple_navegador import _correr

pytestmark = requiere_playwright


@pytest.fixture(scope="module")
def panel(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp: Path = tmp_path_factory.mktemp("panel")
    return _correr(tmp, "es", "micro_panel_navegador.js", oido=OidoFalso())


@pytest.mark.parametrize("ancho", ["390", "375"])
def test_el_panel_es_bajo_y_los_mandos_van_en_una_fila(panel: dict[str, Any], ancho: str) -> None:
    """Si vuelve el título o la X de arriba, los mandos se parten en dos filas o no caben."""
    m = panel["tamanos"][ancho]
    assert m["alto"] <= 120 and m["fila"] == 1 and m["toque"] >= 44 and m["desborda"] <= 0
    assert m["mandos"] == ["Cancelar", "Parar y escribir", "Pausar", "Enviar a Claude"]
    assert not m["titulo"] and m["contraste"] >= 4.5
    assert m["nivel"] is not None  # la onda lee la intensidad del micro
    assert panel["errores"] == []


@sin_webkit("su micrófono simulado casi no calla (1 muestra de 80 en silencio)")
def test_la_onda_separa_el_silencio_de_la_voz(panel: dict[str, Any]) -> None:
    """Si el fondo vuelve a abultar o un sonido apenas levanta las barras."""
    bajo, alto = panel["tamanos"]["390"]["rango"]
    assert bajo < 0.05 and alto > 0.5


def test_pausar_para_el_reloj_y_apaga_el_micro_y_reanudar_sigue(panel: dict[str, Any]) -> None:
    """Si en pausa sigue contando o escuchando, o al reanudar no graba."""
    m = panel["tamanos"]["390"]
    assert m["pausa"]["antes"] == m["pausa"]["despues"] and m["pausa"]["boton"] == "Reanudar"
    assert m["pausa"]["micro"] == [False] and m["sigue"]["micro"] == [True]
    assert m["sigue"]["reloj"] > m["pausa"]["despues"]
    assert m["escribir"] == "TEXTAREA"


def test_la_x_tira_la_nota(panel: dict[str, Any]) -> None:
    """Si cancelar deja el micro vivo, el panel abierto, el texto guardado o envía algo."""
    assert panel["tamanos"]["390"]["cancelado"] == {"abierta": False, "vivas": 0, "borrador": ""}
    assert len(panel["sesiones"]) == 2  # solo los dos envíos de después


def test_cada_envio_abre_su_conversacion_y_el_feed_dice_como_va(panel: dict[str, Any]) -> None:
    """Si dos notas al mismo proyecto caen en la misma conversación, o hay que abrir el chat."""
    assert [scope for scope, _ in panel["mensajes"]] == ["demo", "demo"]
    assert panel["enviadas"] == ["Enviada", "Enviada"]
    assert sorted(panel["enMarcha"]) == ["Lista", "Trabajando"]
    assert sorted(panel["acabadas"]) == ["No ha terminado", "Te pregunta"]
    assert not panel["linea"] and panel["quitada"] == 1 and not panel["abre"]
