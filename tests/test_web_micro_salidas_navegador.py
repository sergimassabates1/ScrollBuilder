"""Salir de la hoja del micrófono en cada estado (SB-617): ni queda el micro vivo, ni se pierde lo
pedido, ni se envía dos veces o a otro proyecto, ni se clava la navegación."""

import json
from pathlib import Path
from typing import Any

import pytest
from navegador import requiere_playwright
from test_plugins_acoplado_navegador import OidoFalso
from test_web_barra_simple_navegador import _correr
from test_web_micro_voz_navegador import OidoLento

from bandeja import voz_parakeet

pytestmark = requiere_playwright

SALIDAS = ["mas", "escape", "vista", "fondo", "giro"]


class OidoRoto(OidoFalso):
    """La voz elegida que falla siempre."""

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        raise RuntimeError("la clave ha caducado")

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        raise RuntimeError("la clave ha caducado")


def _salidas(tmp: Path, estado: str, voz: str) -> dict[str, Any]:
    with pytest.MonkeyPatch.context() as mp:
        if voz == "sinvoz":
            mp.setattr(voz_parakeet, "disponible", lambda: False)
        r = _correr(
            tmp,
            "es",
            "micro_salidas_navegador.js",
            oido=OidoLento() if voz == "voz" else None,
            mas=[estado, voz],
        )
    print(json.dumps(r["filas"], ensure_ascii=False))
    assert r["errores"] == []
    return r


def _enviados(r: dict[str, Any], marca: str) -> list[str]:
    """El proyecto de cada mensaje que llegó al servidor con `marca`."""
    return [scope for scope, texto in r["mensajes"] if marca in texto]


@pytest.mark.parametrize("estado", ["abriendo", "grabando", "transcribiendo"])
def test_con_voz_salir_sin_enviar_deja_el_borrador(tmp_path: Path, estado: str) -> None:
    """Si al salir queda el micro vivo, se envía solo, o lo dictado desaparece sin decirlo."""
    r = _salidas(tmp_path, estado, "voz")
    assert set(r["filas"]) == set(SALIDAS) and r["mensajes"] == []
    for salida, f in r["filas"].items():
        assert (f["vivas"], f["vivasDespues"], f["navega"]) == (0, 0, True), salida
        assert f"{estado}-{salida}" in f["borrador"], salida
        if estado == "grabando" and salida in ("vista", "fondo"):
            assert f["sigue"] == 1, salida  # cambiar de pantalla no corta el dictado
            assert salida != "vista" or f["cambia"] == 1  # y la vista cambia de verdad
        if estado != "abriendo":
            assert "corto" in f["borrador"], salida
            if salida != "fondo":
                assert f["linea"] == "Tu dictado está en el borrador, sin enviar.", salida


@pytest.mark.parametrize("estado", ["envia-dictando", "enviando"])
def test_con_voz_salir_tras_enviar_envia_una_vez_al_elegido(tmp_path: Path, estado: str) -> None:
    """Si tras pulsar «Enviar» y salir no sale nada, sale dos veces o va a otro proyecto."""
    r = _salidas(tmp_path, estado, "voz")
    for salida, f in r["filas"].items():
        assert _enviados(r, f"{estado}-{salida}") == ["taller"], salida
        assert (f["vivas"], f["vivasDespues"], f["navega"]) == (0, 0, True), salida
        assert f["borrador"] == "" and "se escribirá solo" not in f["linea"], salida


def test_lo_siguiente_no_se_mezcla_con_lo_que_se_esta_enviando(tmp_path: Path) -> None:
    """Si lo escrito después se va con el envío anterior, o el envío cambia de proyecto."""
    r = _salidas(tmp_path, "reabrir", "voz")
    f = r["filas"]["escape"]
    assert _enviados(r, "reabrir-escape") == ["taller"] and _enviados(r, "lo-siguiente") == []
    assert "lo-siguiente" in f["borrador"] and "reabrir" not in f["borrador"]


@pytest.mark.parametrize("estado", ["abriendo", "escribiendo", "enviando"])
def test_sin_voz_cada_salida(tmp_path: Path, estado: str) -> None:
    """Si sin voz se pide el micro, se pierde lo escrito, o lo enviado sale de más o de menos."""
    r = _salidas(tmp_path, estado, "sinvoz")
    for salida, f in r["filas"].items():
        marca = f"{estado}-{salida}"
        assert (f["vivas"], f["vivasDespues"], f["navega"]) == (0, 0, True), salida
        if estado == "enviando":
            assert _enviados(r, marca) == ["taller"] and f["borrador"] == "", salida
        else:
            assert _enviados(r, marca) == [] and marca in f["borrador"], salida
        if estado == "abriendo":
            assert f["pista"] in (
                "Escribe lo que quieres pedir",
                "Dicta o escribe lo que quieres pedir",
            )


def test_abierta_antes_de_llegar_los_proyectos_salen_solos(tmp_path: Path) -> None:
    """Si al tocar el micrófono nada más entrar la hoja se queda sin proyectos a los que pedir."""
    r = _correr(tmp_path, "es", "micro_salidas_navegador.js", oido=OidoFalso(), mas=["pronto"])
    print(json.dumps(r["filas"], ensure_ascii=False))
    for ruta, f in r["filas"].items():
        assert f["despues"] == ["Guardería Sol", "Taller Ruiz", "Sin proyecto"], ruta
        # Lo ya dictado o escrito no pasa a otro proyecto por su cuenta: solo si se toca su chip.
        empezado = f["antes"] is not None and not ruta.endswith("-quieto")
        assert (f["elegido"] == ["Sin proyecto"]) == empezado, ruta
        assert f["tocado"] == ["Taller Ruiz"], ruta
        if empezado and ruta.endswith("-escrito"):
            assert f["texto"] == "antes-de-llegar", ruta
    assert r["filas"]["scopes-dictando"]["antes"] == ["Sin proyecto"]  # se abrió sin ellos
    assert r["errores"] == []


def test_sin_respuesta_del_pc_la_linea_dice_la_verdad(tmp_path: Path) -> None:
    """Si sigue diciendo que se escribirá cuando ya está escrito, o al salir no llega a enviarse."""
    r = _correr(tmp_path, "es", "micro_salidas_navegador.js", oido=OidoFalso(), mas=["sin-pc"])
    queda, va = r["filas"]["queda"], r["filas"]["va"]
    assert "se escribirá solo" in queda["antes"]
    assert queda["despues"] == "Tu dictado ya está escrito: revísalo y envía."
    assert "corto" in queda["borrador"] and _enviados(r, "se-queda") == []
    assert va["vivas"] == 0 and va["borrador"] == ""
    assert _enviados(r, "se-va") == ["taller"] and r["errores"] == []


TAMANOS = pytest.mark.parametrize(
    ("tam", "idioma"), [("375x667", "es"), ("390x844", "en")], ids=["375-es", "390-en"]
)
NO_ENVIADO = {"es": "No se ha enviado a Taller Ruiz", "en": "Not sent to Taller Ruiz"}


@TAMANOS
def test_un_rechazado_no_sale_pegado_al_mensaje_de_otro_proyecto(
    tmp_path: Path, tam: str, idioma: str
) -> None:
    """Si al quitar un proyecto, lo que iba para él le llega a otro junto a su mensaje, o se pierde."""
    r = _correr(
        tmp_path,
        idioma,
        "micro_salidas_navegador.js",
        oido=OidoLento(),
        mas=["quitado", "voz", tam],
        quitable=True,
    )
    f = r["filas"]
    assert len(f["aparte"]) == 1 and f["aparte"][0].startswith(NO_ENVIADO[idioma])
    assert "rechazado-D1" in f["recuperado"]
    d1, d2 = ([(s, t) for s, t in r["mensajes"] if m in t] for m in ("rechazado-D1", "bueno-D2"))
    assert [s for s, _ in d2] == ["demo"] and "rechazado-D1" not in d2[0][1]
    assert [s for s, _ in d1] == ["demo"] and "bueno-D2" not in d1[0][1]  # recuperado y reenviado
    assert r["errores"] == []


@TAMANOS
def test_un_rechazado_solo_vuelve_a_un_cuadro_vacio_y_quieto(
    tmp_path: Path, tam: str, idioma: str
) -> None:
    """Si pisa o alarga otro borrador, se pierde sin descartarlo o la línea sigue diciendo «Enviando»."""
    r = _correr(
        tmp_path,
        idioma,
        "micro_salidas_navegador.js",
        oido=OidoFalso(),
        mas=["rechazo", "voz", tam],
    )
    f, aviso = r["filas"], NO_ENVIADO[idioma]
    assert f["vacio"]["borrador"] == "rechaza-vacio" and f["vacio"]["filas"] == 0
    assert f["vacio"]["linea"].startswith(aviso)
    t = f["texto"]
    assert t["borrador"] == "otro borrador" and len(t["filas"]) == 1
    assert t["esperando"] == {"borrador": "otro borrador", "parado": True}
    assert t["despues"] == {"borrador": "rechaza-contexto", "filas": 0}
    assert "Enviando" not in t["linea"] and "Sending" not in t["linea"]
    assert "rechaza" not in f["dictando"]["borrador"] and len(f["dictando"]["filas"]) == 1
    assert [t for _, t in r["mensajes"]] == ["segundo"]
    # «segundo» ya no hace cola detrás: el rechazado vuelve al cuadro libre o queda aparte.
    e = f["enviando"]
    assert len(e["filas"]) == 1 or e["borrador"] == "rechaza-enviando"
    dos = f["dos"]
    assert dos["borrador"] == "ocupado" and len(dos["filas"]) == 2
    assert dos["trasDescartar"] == 1 and len(dos["trasRecargar"]) == 1
    assert "rechaza-dos" in dos["trasRecargar"][0] and r["errores"] == []


@TAMANOS
def test_con_la_app_oculta_el_micro_no_graba(tmp_path: Path, tam: str, idioma: str) -> None:
    """Si una respuesta que llega tarde abre el micro cuando la persona ya está en otra app."""
    r = _correr(
        tmp_path, idioma, "micro_salidas_navegador.js", oido=OidoFalso(), mas=["oculto", "voz", tam]
    )
    assert r["filas"] == {
        "recordaba-no": {"vivas": 0},
        "sin-saber": {"vivas": 0},
        "abriendo-el-micro": {"vivas": 0},
        "vuelve": {"vivas": 0, "pedidos": 0},
    }
    assert r["errores"] == []


def test_si_la_voz_falla_hay_un_aviso_en_la_hoja_y_no_la_tapa(tmp_path: Path) -> None:
    """Si las tiras tapan la hoja tras dos fallos o la misma frase sale repetida."""
    r = _correr(tmp_path, "es", "micro_salidas_navegador.js", oido=OidoRoto(), mas=["fallo"])
    assert r["hoja"] == {"tapados": [], "avisos": 1}
    assert len(r["tira"]) == 2 and not any("No se pudo transcribir." in t for t in r["tira"])
    assert r["mensajes"] == [] and r["errores"] == []
