"""La barra sencilla y el micrófono del móvil (SB-650 y SB-617), en un navegador real a 375 y 1280, en
español y en inglés. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from test_plugins_acoplado_navegador import OidoFalso

from bandeja import circulo_ext, demos_ext, mazo_ext, objetivos_ext, plugins_ext, reunion_ext
from bandeja.config import cargar_config
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


def _correr(
    tmp: Path,
    idioma: str,
    guion_: str = "barra_simple_navegador.js",
    sin: tuple[Any, ...] = (),
    oido: Any = None,
    mas: list[str] | None = None,
    quitable: bool = False,
    docs: tuple[tuple[str, str, dict[str, Any]], ...] = (),
    con: tuple[Any, ...] = (),
) -> dict[str, Any]:
    store = Store(tmp / "t.db")
    existente = guion_.startswith("barra_")  # los del micrófono, con la sencilla ya puesta
    store.set("config", "barra", {"simple": not existente, "ofrecer": existente}, None)
    for i, (sid, nombre) in enumerate((("demo", "Guardería Sol"), ("taller", "Taller Ruiz")), 1):
        color = ("#2a78d6", "#e8a317")[i - 1]  # dos distintos, uno claro
        store.set("scopes", sid, {"name": nombre, "color": color, "order": i}, None)
    pregunta = {"to": "yo", "text": "¿Subimos el precio en enero?", "options": ["Sí", "No"]}
    tarea = {"scope": "taller", "status": "blocked-question", "title": "Precio"}
    store.set("tasks", "PRJ-1", {**tarea, "question": pregunta}, None)
    for coleccion, ident, datos in docs:
        store.set(coleccion, ident, datos, None)
    base = config(tmp)
    otro = base.scopes["demo"].model_copy(update={"name": "Taller Ruiz"})
    cfg = base.model_copy(update={"idioma": idioma, "scopes": {**base.scopes, "taller": otro}})
    # Un ámbito del tablero que no es un proyecto: el servidor no admite pedirle nada.
    store.set("scopes", "casa", {"name": "Cosas de casa", "order": 3}, None)
    modulos = [mazo_ext, objetivos_ext, demos_ext, circulo_ext, plugins_ext]
    if idioma == "es":
        modulos.append(reunion_ext)
    ruta = None
    if quitable:  # con los proyectos en un `config.toml`, se pueden quitar de verdad desde la app
        ruta = tmp / "config.toml"
        nombres = {"demo": "Demo", "taller": "Taller Ruiz", "olivar": "Olivar"}
        store.set("scopes", "olivar", {"name": "Olivar", "order": 4}, None)
        for sid in nombres:
            (tmp / sid).mkdir()
        ruta.write_text(
            "".join(
                f'[proyectos.{s}]\nrepo = "{tmp / s}"\nname = "{n}"\n' for s, n in nombres.items()
            )
        )
        cfg.scopes = cargar_config(ruta).scopes
    registro = Registro([m.extension(cfg) for m in [*modulos, *con] if m not in sin])
    runner = RunnerFalso(store)
    with servidor(
        tmp, store, runner, registro=registro, cfg=cfg, config_ruta=ruta, transcriptor=oido
    ) as url:
        res = guion(guion_, url, carpeta_capturas(tmp), extra=mas or [idioma])
    res["sesiones"] = [d["data"] for d in store.list("sessions")]
    de = {d["id"]: d["data"]["scope"] for d in store.list("sessions")}
    res["mensajes"] = [
        (de.get(r["data"]["session"]), r["data"]["prompt"]) for r in store.list("runs")
    ]
    return res


@pytest.fixture(scope="module")
def es(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return _correr(tmp_path_factory.mktemp("barra_es"), "es")


BARRA = ["Feed", "Chat", "En directo", "Más"]


def test_en_el_movil_la_barra_es_la_misma_con_cualquier_eleccion(es: dict[str, Any]) -> None:
    """Si a quien tenía guardada una barra le falta el micrófono, Chat o En directo, o se le ofrece."""
    assert es["antes"] == es["probada"] == {"barra": BARRA, "mic": True, "oferta": 0}


def test_mas_lleva_proyectos_y_reuniones_arriba_y_no_deja_vistas_fuera(es: dict[str, Any]) -> None:
    """Si una vista se queda sin sitio desde el que abrirla, o los prioritarios no salen primero."""
    assert es["faltan_sencilla"] == [] and es["interruptor"] == 0
    assert es["arriba"] == ["Proyectos", "Reuniones"]


def test_el_microfono_no_tapa_nada_y_se_pide_al_proyecto_elegido(es: dict[str, Any]) -> None:
    """Si el botón tapa una respuesta, o el mensaje sale a un proyecto distinto del que se ve."""
    assert es["tapa"] == {"390x844": False, "375x667": False, "con_linea": False}
    assert es["pides"] == ["Pides a: Taller Ruiz", "Pides a: Guardería Sol"]
    assert [s["scope"] for s in es["sesiones"]] == ["demo"]
    assert "Cosas de casa" not in es["chips"]


def test_con_el_teclado_enviar_es_del_tamano_del_dedo_y_no_toca_activar(es: dict[str, Any]) -> None:
    for medida in es["enviar"]:
        assert medida["alto"] >= 44 and medida["hueco"] >= 8, es["enviar"]


def test_el_punto_de_proyectos_sale_solo_con_aviso(es: dict[str, Any]) -> None:
    """Si el punto de «Proyectos» sale sin nada parado o no sale cuando lo hay."""
    assert es["punto"] == [False, True]
    assert es["punto_en_mas"] == [[False, "50%"]] or es["punto_en_mas"] == [[True, "50%"]]


def test_en_el_ordenador_hay_nombres_chat_y_no_hay_microfono(es: dict[str, Any]) -> None:
    """Si en el ordenador se pierde Chat, los nombres no se ven o sale el micrófono."""
    assert es["pc"] == {
        "barra": ["Feed", "Proyectos", "Chat", "Reuniones", "Más"],
        "mic": False,
        "nombres": True,
    }
    assert es["errores"] == []
    assert "Probar" in es["oferta_pc"]
    assert "Chat se queda" in es["oferta_pc"] and "Chat y lo" not in es["oferta_pc"]


def test_sin_objetivos_ni_se_ofrece_ni_se_aplica(tmp_path: Path) -> None:
    """Si a quien no tiene Objetivos se le ofrece la barra sencilla y se queda con «Feed · Demos»."""
    r = _correr(tmp_path, "es", "barra_sin_objetivos_navegador.js", sin=(objetivos_ext,))
    de_siempre = {"barra": ["cartas", "chat", "directo"], "oferta": 0, "mic": 1}
    assert r["antes"] == r["despues"] == de_siempre
    assert r["interruptor"] == 0 and r["errores"] == []


def test_en_ingles_y_sin_la_extension_de_reuniones(tmp_path: Path) -> None:
    """Si la app en inglés habla en español en la barra, «Más» o el panel."""
    r = _correr(tmp_path, "en")
    assert "Try it" in r["oferta_pc"] and "Test" not in r["oferta_pc"]
    assert r["probada"]["barra"] == ["Feed", "Chat", "Live", "More"]
    assert r["arriba"] == ["Projects"]
    assert r["pides"][0].startswith("Asking:") and r["errores"] == []


class OidoAlMomento(OidoFalso):
    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        return super().parcial(audio, desde, idioma)  # sin la demora de la pasada final


@pytest.fixture(scope="module")
def micro(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("micro")
    # Con voz en el servidor: sin ella sale «¿Cómo transcribo tu voz?» y el caso siguiente no graba.
    return _correr(tmp, "es", "micro_privacidad_navegador.js", oido=OidoAlMomento())


def test_nunca_queda_un_microfono_abierto_sin_verse(micro: dict[str, Any]) -> None:
    """Si queda un micro vivo sin verse. Ya grabando, cambiar de vista o dejar la app no corta el
    dictado: sigue con la hoja a la vista, y al cerrarla se suelta."""
    assert micro["siguen"] == {"vista": [1, True], "fondo": [1, True]}
    assert {k: v for k, v in micro["casos"].items() if v} == {}
    assert len(micro["casos"]) == 18
    assert set(micro["pedidas"].values()) == {1}  # en los 18 se llegó a abrir un micro
    assert (micro["chatSigue"], micro["chatPara"]) == (1, 0)  # el dictado del chat, como estaba


def test_el_boton_dice_lo_que_hace_y_el_foco_no_se_pierde(micro: dict[str, Any]) -> None:
    """Si un lector de pantalla no sabe si el panel está abierto, o el teclado cae al principio."""
    assert micro["cerrado"] == ["Pedir algo a Claude", "false"]
    assert micro["abierto"] == ["Pedir algo a Claude", "true"]
    assert micro["focoDentro"] and micro["focoAlCerrar"] == "bb-mic"


def test_nunca_hay_dos_microfonos_ni_uno_bajo_crear_proyecto(micro: dict[str, Any]) -> None:
    """Si el chat y la barra graban a la vez, o crear un proyecto hablando deja uno sin verse."""
    assert micro["micBarraEnConversacion"] is False
    assert (micro["dosALaVez"], micro["trasCerrar"]) == (1, 0)
    assert (micro["bajoProyectoNuevo"], micro["proyectoNuevoCerrado"]) == (0, 0)


def test_un_proyecto_quitado_no_sale_en_los_chips(micro: dict[str, Any]) -> None:
    """Si a un proyecto quitado se le sigue ofreciendo pedir, o el borrador se queda con él."""
    assert "Taller Ruiz" not in micro["quitado"]["chips"]
    assert "Taller Ruiz" not in micro["quitado"]["pide"]
    assert micro["quitado"]["marcados"] == 1  # y se envía a uno de los que se ven


def test_un_doble_toque_no_envia_el_borrador(micro: dict[str, Any]) -> None:
    """Si el segundo toque de un doble toque manda lo que estaba a medias."""
    assert micro["dobleBorrador"] == {"queda": "a medias", "abierta": True}
    assert [s for s in micro["sesiones"] if s["title"] == "a medias"] == []


def test_ni_se_envia_dos_veces_ni_se_borra_lo_escrito(micro: dict[str, Any]) -> None:
    """Si al perderse una respuesta se duplica el encargo, o se borra lo tecleado mientras salía."""
    assert micro["reintentos"] >= 2
    assert [s["title"] for s in micro["sesiones"]].count("uno solo") == 1
    assert micro["queda"] == "y algo más"
    assert "No se ha enviado" in micro["aviso"]
    assert micro["errores"] == []


@pytest.fixture(scope="module", params=["390x844", "375x667"])
def linea(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("linea")
    return _correr(tmp, request.param, "micro_linea_navegador.js")


def test_la_linea_de_estado_no_tapa_nada(linea: dict[str, Any]) -> None:
    """Si la línea cambia mientras la hoja o el teclado la esconden y después tapa el Feed o el chat."""
    assert linea["feed"] == [] and linea["chat"] == [] and linea["tras_teclado"] == []
    assert linea["errores"] == []


def test_el_aviso_de_guardado_se_quita_al_enviarse(linea: dict[str, Any]) -> None:
    """Si la línea sigue diciendo que se enviará cuando ya ha salido."""
    assert linea["guardado"].startswith("Guardado.")
    assert not linea["despues"].startswith("Guardado.") and linea["conversacion"]
