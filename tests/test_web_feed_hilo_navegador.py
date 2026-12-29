"""El Feed como un hilo de publicaciones: el logo del proyecto en su columna y todo lo demás a su
derecha. Datos inventados. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    png,
    requiere_playwright,
    servidor,
)

from bandeja import i18n
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = requiere_playwright


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("feed_hilo")
    store = Store(tmp / "t.db")
    base = config(tmp).model_dump(mode="json", by_alias=True, exclude_unset=True)
    nombres = {"marea": "Marea", "olivar": "Olivar", "nido": "Nido"}
    base["proyectos"] = {k: {"repo": str(tmp), "name": n} for k, n in nombres.items()}
    cfg = type(config(tmp)).model_validate(base)
    ingles = cfg.model_copy(update={"idioma": "en"})
    almacen = Visuales(tmp / "v", [tmp])
    fotos = []
    for n, ancho, alto in ((1, 640, 400), (3, 400, 700)):  # la segunda, vertical
        png(tmp / f"{n}.png", n, ancho, alto)
        meta = almacen.guardar_fichero(
            tmp / f"{n}.png", "Portada", "", de_confianza=True, origen="dibujo"
        )
        fotos.append(meta["id"])
    largo = (
        "Con el catálogo de temporada ya montado, ¿a quién se lo enviamos primero para no "
        "saturar a las tiendas que todavía no han contestado al pedido de otoño?"
    )
    # minutos que llevan: en el Feed, lo más nuevo va arriba
    preguntas = (
        ("marea", 1, "¿Abro ya las reservas de los cursos de verano?",
         "Todo está listo. Marea espera tu respuesta para seguir.",
         [("Sí, hoy (Recomendada)", "Con 10 % si reservan antes de febrero", None),
          ("Esperar a marzo", "Cuando suelen preguntar", None)]),
        ("olivar", 3, "¿Qué portada dejo en la tienda?", "La tienda abre el lunes.",
         [("Foto grande", "Una imagen y un botón", fotos[0]),
          ("Seis productos (Recomendada)", "Se compran desde la portada", fotos[1])]),
        ("nido", 5, "¿Qué precio le digo a la guardería Arcoíris?", "Piden precio para 60 familias.",
         [("49 € al mes (Recomendada)", "Lo que pagan las otras cuatro", None),
          ("39 € al mes", "Más fácil que digan que sí", None)]),
        ("olivar", 7, largo, largo,
         [("Primero a las tiendas que repiten cada año (Recomendada)", largo, None),
          ("A todas a la vez, con el mismo texto", "Sin ordenar", None),
          ("Solo a las que han pedido este mes", "Pocas, pero seguras", None),
          ("Esperar a que contesten las de otoño", "Sin fecha", None)]),
        ("nido", 8, "¿Qué foto va en la web?", "",
         [(f"Foto {n}", "Apaisada", fotos[0]) for n in (1, 2, 3)]),
    )  # fmt: skip
    ahora = datetime.now(UTC)
    for i, (scope, hace, texto, porque, opciones) in enumerate(preguntas):
        at = (ahora - timedelta(minutes=hace)).isoformat(timespec="seconds").replace("+00:00", "Z")
        ops = [
            {"label": et, "description": d} | ({"imagen": img} if img else {})
            for et, d, img in opciones
        ]
        pregunta = {"question": texto, "header": "Tema", "options": ops}
        if porque:
            pregunta["por_que"] = {"tipo": "estrategia", "texto": porque}
        sid = f"c{i}"
        paso = {"id": f"t-{sid}", "pregunta": [pregunta]}
        store.set("sessions", sid, {"scope": scope, "title": "", "createdAt": at}, None)
        store.set("runs", f"r-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
        pendiente = {"run": f"r-{sid}", "tool": f"t-{sid}", "at": at}
        store.update("sessions", sid, {"preguntaPendiente": pendiente}, 1)
    # una decisión con una sola imagen (miniatura) y una consulta de dos preguntas
    at = (ahora - timedelta(minutes=10)).isoformat(timespec="seconds").replace("+00:00", "Z")
    cartel = almacen.guardar_fichero(
        tmp / "1.png", "Cartel", "", de_confianza=True, origen="dibujo"
    )
    si_no = [{"label": "Sí"}, {"label": "No"}]
    for sid, textos, extra in (
        ("mini", ["¿Pongo este cartel en el escaparate?"], {"visual": cartel["id"]}),
        ("consulta", ["¿De qué color va el toldo?", "¿Y la puerta?"], {}),
    ):
        preguntas_ = [{"question": x, "header": "Tienda", "options": si_no} | extra for x in textos]
        paso = {"id": f"t-{sid}", "pregunta": preguntas_}
        store.set("sessions", sid, {"scope": "nido", "title": "", "createdAt": at}, None)
        store.set("runs", f"r-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
        pendiente = {"run": f"r-{sid}", "tool": f"t-{sid}", "at": at}
        store.update("sessions", sid, {"preguntaPendiente": pendiente}, 1)
    res: dict[str, Any] = {"medidas": {}}
    for idioma, propia in (("es", cfg), ("en", ingles)):  # el idioma sale de la config
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(i18n, "_idioma", idioma)
            mp.setenv("BANDEJA_IDIOMA", idioma)
            registro = Registro([extension(propia)])
            with servidor(tmp, store, RunnerFalso(store), registro=registro, cfg=propia) as url:
                r = guion("feed_hilo_navegador.js", url, carpeta_capturas(tmp), extra=[idioma])
        assert r["errores"] == [], idioma
        res["medidas"] |= r.pop("medidas")
        res |= r
    return res


def test_dos_decisiones_caben_enteras_en_el_movil_pequeno(res: dict[str, Any]) -> None:
    """Si la publicación crece, a 375x667 hay que desplazarse para contestar la segunda."""
    for clave in ("375-es-light", "375-es-dark", "375-en-light"):
        assert res["medidas"][clave]["respuestasALaVista"][:2] == [True, True], clave


def test_todo_va_en_la_columna_a_la_derecha_del_logo(res: dict[str, Any]) -> None:
    """Si un bloque vuelve al margen, texto o respuestas quedan debajo del logo."""
    for clave, m in res["medidas"].items():
        assert m["inicios"] == [60], clave
        assert set(map(tuple, m["logo"])) == {(16, 32)}, clave
    assert set(map(tuple, res["medidas"]["375-es-light"]["deLadoALado"])) == {(0, 0)}


def test_con_textos_largos_y_cuatro_opciones_nada_se_corta_ni_se_toca_mal(
    res: dict[str, Any],
) -> None:
    """Si algo se sale de la columna o queda bajo 44 px, no se lee o no se acierta con el dedo."""
    for clave, m in [*res["medidas"].items(), ("largo", res["largo"])]:
        assert (m["cortado"], m["desborde"]) == ([], 0), clave
        if clave.startswith("375") or clave == "largo":
            assert m["toques"] == [], clave


def test_el_caso_en_ingles_sale_en_ingles(res: dict[str, Any]) -> None:
    """Si el servidor no está en inglés, las medidas «en inglés» son las de español repetidas."""
    for clave, m in res["medidas"].items():
        assert ("ago" in m["hace"]) == ("-en-" in clave), (clave, m["hace"])


def test_los_botones_de_la_cabecera_reciben_44_px_de_dedo(res: dict[str, Any]) -> None:
    """Si el post los recorta o algo los tapa, se toca Comentar o «⋯» y no pasa nada."""
    for donde, botones in res["toques"].items():
        assert len(botones) >= 1, donde
        assert [b for b in botones if b["alto"] < 44 or b["ancho"] < 44] == [], donde


def test_la_columna_va_centrada_y_la_hoja_y_el_aviso_con_ella(res: dict[str, Any]) -> None:
    """Si algo da por hecho el ancho de lo que hay a los lados, la hoja sale movida y lo tapa."""
    assert res["medidas"]["1280-es-light"]["descentrado"] <= 1
    assert max(res["hojaSola"], res["hojaConPanel"], res["avisoConPanel"]) <= 1


def test_cada_imagen_mide_lo_que_su_opcion_y_en_el_ordenador_es_grande(
    res: dict[str, Any],
) -> None:
    """Si no coinciden no se sabe cuál es cuál; si es baja, una vertical no se distingue."""
    for clave, m in res["medidas"].items():
        assert len(m["parejas"]) == 2, clave
        assert all(x["desfase"] <= 1 and x["suya"] for x in m["parejas"]), (clave, m["parejas"])
        if clave.startswith("1280"):
            assert all(x["alto"] >= 200 for x in m["parejas"]), clave
        assert [x["ajuste"] for x in m["parejas"] if x["vertical"]] == ["contain"], clave


def test_en_el_ordenador_las_imagenes_se_ven_enteras(res: dict[str, Any]) -> None:
    """Si el hueco no tiene la forma de la foto y se rellena recortando, se pierden los lados."""
    imagenes = res["medidas"]["1280-es-light"]["imagenes"]
    assert any(x["carrusel"] for x in imagenes) and any(not x["carrusel"] for x in imagenes)
    assert {x["ajuste"] for x in imagenes} == {"contain"}


def test_se_comenta_se_contesta_y_se_deshace(res: dict[str, Any]) -> None:
    assert (res["hoja"], res["contestada"], res["deshecha"]) == (1, True, 1)
