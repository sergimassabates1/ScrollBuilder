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
    almacen = Visuales(tmp / "v", [tmp])
    fotos = []
    for n in (1, 3):
        png(tmp / f"{n}.png", n)
        meta = almacen.guardar_fichero(
            tmp / f"{n}.png", "Portada", "", de_confianza=True, origen="dibujo"
        )
        fotos.append(meta["id"])
    largo = (
        "Con el catálogo de temporada ya montado, ¿a quién se lo enviamos primero para no "
        "saturar a las tiendas que todavía no han contestado al pedido de otoño?"
    )
    preguntas = (
        ("marea", 200, "¿Abro ya las reservas de los cursos de verano?",
         "Todo está listo. Marea espera tu respuesta para seguir.",
         [("Sí, hoy (Recomendada)", "Con 10 % si reservan antes de febrero", None),
          ("Esperar a marzo", "Cuando suelen preguntar", None)]),
        ("olivar", 100, "¿Qué portada dejo en la tienda?", "La tienda abre el lunes.",
         [("Foto grande (Recomendada)", "Una imagen y un botón", fotos[0]),
          ("Seis productos", "Se compran desde la portada", fotos[1])]),
        ("nido", 60, "¿Qué precio le digo a la guardería Arcoíris?", "Piden precio para 60 familias.",
         [("49 € al mes (Recomendada)", "Lo que pagan las otras cuatro", None),
          ("39 € al mes", "Más fácil que digan que sí", None)]),
        ("olivar", 20, largo, largo,
         [("Primero a las tiendas que repiten cada año (Recomendada)", largo, None),
          ("A todas a la vez, con el mismo texto", "Sin ordenar", None),
          ("Solo a las que han pedido este mes", "Pocas, pero seguras", None),
          ("Esperar a que contesten las de otoño", "Sin fecha", None)]),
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
    registro = Registro([extension(cfg)])
    with servidor(tmp, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        return guion("feed_hilo_navegador.js", url, carpeta_capturas(tmp))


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


def test_en_el_ordenador_queda_sitio_a_la_derecha(res: dict[str, Any]) -> None:
    assert res["medidas"]["1280-es-light"]["margenDerecho"] >= 340


def test_se_comenta_se_contesta_y_se_deshace(res: dict[str, Any]) -> None:
    assert (res["errores"], res["hoja"], res["contestada"], res["deshecha"]) == ([], 1, True, 1)
