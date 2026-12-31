"""Nada se tapa ni cambia sin avisar en la hoja del micrófono (SB-668), a 375 px en un navegador real; lo que también se ve en el ordenador, a 1280."""

from pathlib import Path
from typing import Any

import pytest
from navegador import requiere_playwright
from test_plugins_acoplado_navegador import OidoFalso
from test_web_barra_simple_navegador import _correr

from bandeja import llamada_ext

pytestmark = requiere_playwright

ANCHOS = pytest.mark.parametrize("ancho", ["", "@1280"], ids=["375", "1280"])


# Un objetivo en Taller Ruiz: con su pregunta sin contestar, el proyecto está «parado» y hay punto.
OBJETIVO = {
    "scope": "taller",
    "title": "Diez clientes",
    "level": "mes",
    "status": "activo",
    "createdAt": "2026-01-01T00:00:00Z",
}


def _caso(tmp: Path, caso: str) -> dict[str, Any]:
    r = _correr(
        tmp,
        "es",
        "micro_avisos_navegador.js",
        oido=OidoFalso(),
        mas=[caso],
        quitable=True,
        docs=(("goals", "obj-1", OBJETIVO),),
        con=(llamada_ext,) if caso.startswith("llamada") else (),
    )
    assert r["errores"] == []
    return r


@ANCHOS
def test_sin_red_dos_mensajes_salen_una_vez_y_nada_tapa_el_panel(
    tmp_path: Path, ancho: str
) -> None:
    """Si alguno se pierde o se repite al volver la conexión, o la tira tapa el panel."""
    r = _caso(tmp_path, f"sin-red{ancho}")
    assert sorted(list(m) for m in r["mensajes"]) == [["taller", "primero"], ["taller", "segundo"]]
    assert r["tapados"] == [] and len(r["tira"]) == 2 and r["queda"] == []


@ANCHOS
def test_con_una_llamada_en_marcha_la_hoja_queda_entera(tmp_path: Path, ancho: str) -> None:
    """Si la barra sube y tapa «Enviar» o los botones del dictado."""
    r = _caso(tmp_path, f"llamada{ancho}")
    assert r["tapados"] == [] and r["conTeclado"] == []


@ANCHOS
def test_quitar_el_proyecto_de_un_borrador_se_dice_antes_de_enviar(
    tmp_path: Path, ancho: str
) -> None:
    """Si el borrador pasa a otro proyecto sin decirlo, o se envía sin elegir."""
    r = _caso(tmp_path, f"quitado{ancho}")
    for momento in (r["abre"], r["sinElegir"]):
        assert momento["marcados"] == [] and momento["borrador"] == "presupuesto del tejado"
        assert momento["nota"] == ["«Taller Ruiz» ya no está. Elige otro antes de enviar."]
    assert r["elegido"]["nota"] == [] and r["elegido"]["marcados"] == ["Guardería Sol"]
    assert [list(m) for m in r["mensajes"]] == [["demo", "presupuesto del tejado"]]


def test_recuperar_lo_de_un_proyecto_quitado_no_lo_pasa_a_otro(tmp_path: Path) -> None:
    """Si el texto recuperado queda marcado con el proyecto que se está viendo."""
    r = _caso(tmp_path, "quitado-recuperar")
    visto = r["recuperado"]
    assert visto["marcados"] == [] and visto["borrador"] == "presupuesto del tejado"
    assert visto["nota"] == ["«Taller Ruiz» ya no está. Elige otro antes de enviar."]
    assert r["mensajes"] == []


def test_una_transcripcion_lenta_explica_por_que_no_se_puede_editar(tmp_path: Path) -> None:
    """Si el cuadro se queda en solo lectura sin decir nada."""
    r = _caso(tmp_path, "transcribiendo")
    assert r["espera"]["soloLectura"]
    # La ✕ del panel descarta: el aviso no puede invitar a cerrar con ella.
    assert r["espera"]["nota"] == ["Sigue transcribiendo: se enviará solo. La ✕ lo cancela."]
    assert r["despues"]["nota"] == []


def test_descartar_un_texto_rechazado_se_puede_deshacer(tmp_path: Path) -> None:
    """Si un toque en la ✕ lo borra para siempre."""
    r = _caso(tmp_path, "descartar")
    assert len(r["antes"]) == 1 and r["descartado"]["filas"] == []
    assert r["descartado"]["quitado"] == ["Descartado el texto para Taller Ruiz.Deshacer"]
    assert len(r["deshecho"]) == 1 and "el que rechazan" in r["deshecho"][0]


def test_dictar_en_vivo_con_el_anterior_saliendo_no_repite(tmp_path: Path) -> None:
    """Si al salir el primero, lo que se está dictando queda dos veces en el borrador."""
    r = _caso(tmp_path, "vivo")
    assert r["borrador"].strip() == "más corto"


def test_recargar_con_un_dictado_apartado_no_pierde_lo_tecleado(tmp_path: Path) -> None:
    """Si lo escrito a mano desaparece al recargar."""
    r = _caso(tmp_path, "recarga")
    assert len(r["filas"]) == 1 and "tecleado a mano" in r["filas"][0]


def test_recargar_donde_no_hay_microfono_tampoco_pierde_lo_tecleado(tmp_path: Path) -> None:
    """Si recargar fuera del Feed borra lo apuntado antes de poder recuperarlo."""
    r = _caso(tmp_path, "recarga-en-chat")
    assert len(r["filas"]) == 1 and "tecleado a mano" in r["filas"][0]


def test_descartar_el_audio_de_un_envio_dice_que_no_se_envio(tmp_path: Path) -> None:
    """Si no queda nada que diga que el mensaje no salió."""
    r = _caso(tmp_path, "audio-descartado")
    assert r["linea"] == ["Has descartado el audio: no se ha enviado nada a Taller Ruiz."]
    assert r["mensajes"] == []


def test_lo_recuperado_y_ya_enviado_no_se_vuelve_a_ofrecer(tmp_path: Path) -> None:
    """Si tras recargar sale a la vez en la tira y como texto por recuperar."""
    r = _caso(tmp_path, "recuperado")
    assert r["filas"] == [] and len(r["tira"]) == 1


def test_en_mas_nada_flota_encima_y_el_punto_se_va_al_contestar(tmp_path: Path) -> None:
    """Si «Respuesta enviada · Deshacer» tapa la hoja, o el aviso de «Más» se queda encendido."""
    r = _caso(tmp_path, "mas")
    assert r["sobreMas"] == "debajo"
    assert r["puntoAntes"] and r["puntoDespues"] == ""


def test_tras_un_envio_recargar_tampoco_pierde_lo_tecleado(tmp_path: Path) -> None:
    """Si el cuadro que ya envió deja de guardar lo que se teclea en él."""
    r = _caso(tmp_path, "recarga-tras-enviar")
    assert len(r["filas"]) == 1 and "tecleado despues" in r["filas"][0]


def test_con_dos_pestanas_lo_tecleado_no_cambia_de_una_viva_a_otra(tmp_path: Path) -> None:
    """Si la segunda ofrece como «Sin enviar» lo de una que sigue abierta, o al cerrarla se pierde."""
    r = _caso(tmp_path, "dos-pestanas")
    assert r["viva"] == {"temprana": [], "tardia": []}
    # La cerrada deja su texto a una de las que quedan, una sola vez, y sigue ahí al volver a entrar.
    filas = r["cerrada"]["temprana"] + r["cerrada"]["tardia"]
    assert len(filas) == 1 and len(r["despues"]) == 1
