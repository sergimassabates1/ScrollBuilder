"""La hoja móvil de la pregunta con contexto, en un navegador real.

En el móvil la pregunta con contexto es una fila corta en la lista; al tocarla, una hoja a pantalla
completa que se mide SIN scroll a 390x844 y 375x667 (cede en un orden fijo y nunca
más). Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta. Servidor real con uvicorn, un runner
falso que acepta el mensaje y datos ficticios."""

import json
import struct
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja.store import Store
from bandeja.visuales import Visuales

pytestmark = requiere_playwright


class _RunnerQueAcepta(RunnerFalso):
    """Acepta el mensaje (el servidor de la prueba no lanza `claude`) y deja la pregunta pendiente:
    el guion contesta en dos contextos seguidos y la segunda pasada necesita la misma tarjeta."""


def _png(ruta: Path, w: int = 640, h: int = 400) -> None:
    filas = b"".join(
        b"\x00" + bytes(v for x in range(w) for v in (80 + 120 * x // w, 120 + 100 * y // h, 200))
        for y in range(h)
    )

    def trozo(tipo: bytes, datos: bytes) -> bytes:
        crc = zlib.crc32(tipo + datos) & 0xFFFFFFFF
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", crc)

    cab = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    ruta.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + trozo(b"IHDR", cab)
        + trozo(b"IDAT", zlib.compress(filas))
        + trozo(b"IEND", b"")
    )


# Textos largos pero dentro de los límites de la herramienta (título 140, filas 120, etiqueta y
# descripción 120): lo que de verdad escribe el equipo, no un caso de laboratorio.
TITULO = "¿Reservamos la sala de 17 € para que el taller del sábado quepa entero en un solo sitio?"
POR_QUE = "Gasta dinero y cambia lo que pediste al principio: hacerlo en casa, sin alquilar nada."
DESBLOQUEA = "Las tres pruebas del taller, de la más corta a la más larga, hasta cerrar el guion."
SI_NO = "Nada se rompe: las pruebas siguen paradas y el taller sigue en casa como hasta ahora."
OPCIONES = [
    (
        "Solo la sala pequeña de 17 € (Recomendada)",
        "Es lo único que no gasta de más si el grupo ya cabe.",
    ),
    (
        "Ninguna sala: seguir solo con el salón de casa",
        "Mantiene tu idea del principio, aunque la gente esté muy justa.",
    ),
    (
        "Reservar la sala grande ya, tras el paso 2",
        "Gasta hasta 77 € y deja sitio de sobra para los demás talleres.",
    ),
    (
        "Esperar a ver cuántos se apuntan a la de 5 €",
        "Decidimos con la lista de gente delante, sin gastar nada más hoy.",
    ),
]


def _pregunta(n_ops: int, visual: dict[str, Any] | None, header: str = "Sala") -> dict[str, Any]:
    q: dict[str, Any] = {
        "question": TITULO,
        "header": header,
        "multiSelect": False,
        "options": [{"label": a, "description": b} for a, b in OPCIONES[:n_ops]],
        "por_que": {"tipo": "estrategia", "texto": POR_QUE},
        "desbloquea": DESBLOQUEA,
        "si_no": SI_NO,
    }
    if visual:
        q["visual"] = visual
    return q


def _datos(tmp_path: Path) -> Store:
    fuentes = tmp_path / "fuentes"
    fuentes.mkdir()
    _png(fuentes / "a.png")
    (fuentes / "t.html").write_text("<!doctype html><title>t</title><p>tabla</p>", "utf-8")
    vis = Visuales(tmp_path / "v", [fuentes])
    v_png = vis.guardar({"ruta": str(fuentes / "a.png"), "titulo": "Fotos"})["id"]
    v_html = vis.guardar({"ruta": str(fuentes / "t.html"), "titulo": "Tabla"})["id"]
    adjuntos: dict[str, dict[str, Any] | None] = {
        "sin": None,
        "img": {"id": v_png, "clase": "imagen"},
        "html": {"id": v_html, "clase": "html"},
    }
    store = Store(tmp_path / "t.db")
    casos: dict[str, list[dict[str, Any]]] = {}
    for n in (2, 3, 4):
        for adj, vis_adj in adjuntos.items():
            casos[f"o{n}-{adj}"] = [_pregunta(n, vis_adj)]
    casos["multi"] = [
        _pregunta(3, None, "Sala"),
        _pregunta(2, None, "Plazo"),
        _pregunta(4, None, "Dinero"),
    ]
    # El caso largo de verdad: título de 140, filas de 120, etiquetas de ~55 y descripciones de 120.
    largo = _pregunta(4, adjuntos["img"])
    largo["question"] = (
        "¿Reservamos la sala de 17 € para las tres primeras sesiones, para que el taller "
        "quepa entero y sin gente de pie en la puerta?"
    )
    largo["por_que"]["texto"] = (
        POR_QUE + " Y no se puede deshacer una vez pagada."[: 120 - len(POR_QUE)]
    )
    largo["desbloquea"] = (DESBLOQUEA + " Y las dos que siguen a esas.")[:120]
    largo["si_no"] = (SI_NO + " Y las tres tareas siguen esperando tu respuesta.")[:120]
    largo["options"] = [
        {"label": a, "description": (b + " Y además " + b)[:120]}
        for a, b in [
            ("Solo la sala pequeña de 17 € en las tres sesiones (Recomendada)", OPCIONES[0][1]),
            ("Ninguna sala: seguir solo con el salón de casa de siempre", OPCIONES[1][1]),
            ("Reservar la sala grande ya, justo después del paso 2 de pruebas", OPCIONES[2][1]),
            ("Esperar a la respuesta de la sala de 5 € antes de gastar nada", OPCIONES[3][1]),
        ]
    ]
    assert len(largo["question"]) <= 140 and all(len(o["label"]) <= 66 for o in largo["options"])
    casos["largo"] = [largo]
    # El límite absoluto de la herramienta (etiquetas de 120): ahí la hoja no cabe y scrollea
    # por dentro, pero el título y «Enviar» siguen a la vista y la página no se desborda.
    extremo = _pregunta(4, adjuntos["img"])
    extremo["options"] = [
        {
            "label": (o["label"].replace(" (Recomendada)", "") + " y además " + o["label"])[
                : 120 - (14 if k == 0 else 0)
            ]
            + (" (Recomendada)" if k == 0 else ""),
            "description": o["description"],
        }
        for k, o in enumerate(largo["options"])
    ]
    casos["extremo"] = [extremo]
    # Tarjeta mixta: una pregunta con contexto y otra sin él.
    sin_ctx = {
        k: v
        for k, v in _pregunta(2, None, "Plazo").items()
        if k not in ("por_que", "desbloquea", "si_no")
    }
    casos["mixta"] = [_pregunta(4, None, "Kit"), sin_ctx]
    casos["antigua"] = [
        {
            "question": "¿Seguimos?",
            "header": "Antigua",
            "multiSelect": False,
            "options": [{"label": "Sí", "description": ""}, {"label": "No", "description": ""}],
        }
    ]
    ahora = datetime.now(UTC)
    for i, (caso, preg) in enumerate(casos.items()):
        tarea = f"PRJ-{200 + i}"
        store.set(
            "tasks",
            tarea,
            {"scope": "demo", "status": "blocked-question", "title": tarea},
            None,
        )
        if caso != "antigua":
            for k in range(3):
                t = {
                    "scope": "demo",
                    "status": "pending",
                    "title": f"P{k}",
                    "blockedBy": [tarea],
                }
                store.set("tasks", f"PRJ-{400 + i * 10 + k}", t, None)
        sid = f"s-{caso}"
        at = (
            (ahora - timedelta(days=3, minutes=i))
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        store.set(
            "sessions",
            sid,
            {"scope": "demo", "title": f"Charla ({caso})", "createdAt": at, "task": tarea},
            None,
        )
        paso = {
            "type": "tool",
            "id": f"t-{caso}",
            "name": "mcp__bandeja__preguntar",
            "input": {},
            "output": "ok",
            "pregunta": preg,
        }
        store.set(
            "runs",
            f"run-{sid}",
            {"session": sid, "status": "done", "createdAt": at, "steps": [paso]},
            None,
        )
        doc = store.get("sessions", sid)
        assert doc is not None
        pend = {"run": f"run-{sid}", "tool": f"t-{caso}", "at": at}
        store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])
    return store


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp_path = tmp_path_factory.mktemp("hoja_movil")
    store = _datos(tmp_path)
    with servidor(tmp_path, store, _RunnerQueAcepta(store)) as url:
        return guion("hoja_movil_navegador.js", url, carpeta_capturas(tmp_path), timeout=300)


CASOS = [f"o{n}-{a}" for n in (2, 3, 4) for a in ("sin", "img", "html")]
VISTAS = ["390x844", "375x667"]


@pytest.mark.parametrize("vista", VISTAS)
@pytest.mark.parametrize("caso", CASOS)
def test_la_hoja_cabe_sin_scroll(res: dict[str, Any], vista: str, caso: str) -> None:
    x = res[vista][caso]
    assert x["docSinScroll"] is True, x  # scrollHeight <= innerHeight
    assert x["hojaSinScroll"] is True, x  # ninguna diapositiva scrollea por dentro
    assert x["enviarVisible"] is True, x
    assert x["tituloVisible"] is True and x["etiquetasVisibles"] is True, x
    assert x["recomendadaVisible"] is True, x
    assert x["sinDesborde"] is True, x


@pytest.mark.parametrize("vista", VISTAS)
def test_en_el_peor_caso_la_hoja_no_se_desborda_y_enviar_sigue_a_la_vista(
    res: dict[str, Any], vista: str
) -> None:
    x = res[vista]["largo"]
    assert x["docSinScroll"] is True and x["sinDesborde"] is True, x
    assert x["enviarVisible"] is True and x["tituloVisible"] is True, x  # el botón no se va
    # Nada se esconde: ni una opción ni «Otra…» ni la marca, y no scrollea por dentro.
    assert x["hojaSinScroll"] is True and x["ultimaYOtraVisibles"] is True, x
    assert x["etiquetasVisibles"] is True and x["recomendadaVisible"] is True, x
    # El límite absoluto de la herramienta: puede scrollear por dentro, pero lo esencial no se va.
    e = res[vista]["extremo"]
    assert e["docSinScroll"] is True and e["sinDesborde"] is True, e
    assert e["enviarVisible"] is True and e["tituloVisible"] is True, e


@pytest.mark.parametrize("vista", VISTAS)
def test_la_hoja_cede_en_un_orden_fijo_y_nunca_mas(res: dict[str, Any], vista: str) -> None:
    for caso in CASOS:
        assert 0 <= res[vista][caso]["ceder"] <= 8, caso
    # A 390x844 basta con las cuatro primeras cesiones (las tres de más son solo de 375x667). El
    # diseño se calibró con
    # Inter y en un PC sin ella la letra cae a Noto Sans (≈ 13 % más ancha): el caso de 4 opciones, el más cargado, pide dos más.
    # El techo sigue siendo 8 y la hoja siempre cabe (los demás tests miden que no hay scroll).
    assert all(res["390x844"][c]["ceder"] <= (6 if c.startswith("o4") else 4) for c in CASOS), {
        c: res["390x844"][c]["ceder"] for c in CASOS
    }
    assert res["390x844"]["o2-sin"]["ceder"] == 0


def test_con_adjunto_cedido_el_boton_de_arriba_lo_abre(res: dict[str, Any]) -> None:
    x = res["375x667"]["o4-img"]
    assert x["ceder"] >= 1 and x["botonVer"] == "Ver imagen" and x["miniOculta"] is True
    assert res["375x667"]["o4-html"]["botonVer"] == "Ver adjunto"
    assert res["adjuntoAbre"] is True


def test_la_lista_es_una_fila_corta(res: dict[str, Any]) -> None:
    f = res["fila"]["o3-img"]
    assert f["meta"].startswith("Demo · PRJ-")
    assert f["titulo"].startswith("¿Reservamos la sala")
    assert f["desbloquea"] == "Desbloquea 3 tareas · 3 días"
    assert f["recomendada"] == "Recomendada: Solo la sala pequeña de 17 €"
    assert f["alto"] < 150 and f["hayTarjeta"] is False  # no hay contexto ni opciones en la lista
    assert res["fila"]["antigua"]["hayTarjeta"] is True  # sin contexto: la tarjeta de siempre


def test_con_varias_preguntas_hay_uno_de_n_y_se_desliza(res: dict[str, Any]) -> None:
    m = res["multi"]
    assert m["cuentas"] == ["1 de 3", "2 de 3", "3 de 3"]
    assert m["botones"] == ["Siguiente", "Siguiente", "Enviar"]
    assert m["errorSalta"] == {"aviso": "Elige una opción en «Sala».", "cuenta": "1 de 3"}
    assert m["cabeCadaUna"] is True


def test_enviar_cierra_la_hoja_y_escape_vuelve_a_la_lista(res: dict[str, Any]) -> None:
    assert res["cierre"]["escape"] is True and res["cierre"]["foco"] is True
    assert (
        res["cierre"]["trasEnviar"] is True
        and res["cierre"]["body"] == "Respuestas del usuario:\n- Sala: Solo la sala pequeña de 17 €"
    )


def test_atras_y_los_bloques_de_tareas_no_dejan_la_hoja_colgada(res: dict[str, Any]) -> None:
    a = res["atras"]
    assert a["cierra"] is True and a["bandejaSigue"] is True and a["rootLibre"] is True, a
    assert a["visorCierraYHojaSigue"] is True, a  # atrás con el visor encima: solo el visor
    assert a["bloqueAbreFicha"] is True, a  # la ficha no se abre detrás de la hoja
    # La ficha sustituye la entrada de la hoja (no queda una entrada muerta)
    # y un atrás basta.
    assert a["fichaSinEntradaDeHoja"]["ok"] is True, json.dumps(a["fichaSinEntradaDeHoja"])
    assert a["unAtrasBasta"] is True, json.dumps(a["fichaSinEntradaDeHoja"])


@pytest.mark.parametrize("vista", VISTAS)
def test_con_otra_elegida_la_hoja_admite_texto_e_imagenes_sin_perder_enviar(
    res: dict[str, Any], vista: str
) -> None:
    x = res[vista]["otraElegida"]
    assert x["otraAbierta"] is True and x["hayAdjuntar"] is True, x
    assert x["docSinScroll"] is True and x["enviarVisible"] is True, x


@pytest.mark.parametrize("vista", VISTAS)
@pytest.mark.parametrize("caso", CASOS)
def test_que_decida_el_equipo_esta_a_la_vista_y_desde_la_cesion_6_comparte_fila_con_otra(
    res: dict[str, Any], vista: str, caso: str
) -> None:
    x = res[vista][caso]
    assert x["tuVisible"] is True, x  # Siempre a la vista, con 2, 3 y 4 opciones
    if x["ceder"] >= 6:
        assert x["tuConOtra"] is True, x  # cesión 6 (`.c6`): «Otra…» y «Que decida el equipo»


def test_que_decida_el_equipo_manda_la_delegacion_y_cierra_la_hoja(res: dict[str, Any]) -> None:
    d = res["delegar"]
    assert d["cierra"] is True, d
    assert d["respuestas"] == [
        {"header": "Sala", "elegidas": ["Que decida el equipo"], "otra": "", "nota": ""}
    ], d
    assert "Sala: Que decida el equipo: Decide tú con tu criterio y apúntalo." in d["texto"], d


@pytest.mark.parametrize("vista", VISTAS)
@pytest.mark.parametrize("caso", ["o2-sin", "o3-img", "o4-img"])
def test_una_nota_con_texto_nunca_se_esconde_al_marcar_otra(
    res: dict[str, Any], vista: str, caso: str
) -> None:
    # Escribir una nota y marcar «Otra…» no la hace desaparecer.
    x = res[vista][f"nota-{caso}"]
    if x.get("omitido"):  # la nota nace escondida (vacía y sin sitio): no se puede escribir en ella
        assert not (vista == "390x844" and caso != "o4-img"), x
        return
    assert x["valor"] == "sin gastar más de 20 €" and x["mostrada"] is True, x
    assert x["docSinScroll"] is True and x["enviarVisible"] is True, x
    if vista == "390x844":  # a la vista y sin scroll
        assert x["visible"] is True and x["hojaSinScroll"] is True, x


@pytest.mark.parametrize("vista", VISTAS)
@pytest.mark.parametrize("caso", CASOS)
def test_la_nota_vacia_solo_se_esconde_si_no_cabe(
    res: dict[str, Any], vista: str, caso: str
) -> None:
    # Con «Otra…» y «Que decida el equipo» ya unidas, la nota
    # se queda si cabe (a 375x667 con 2 opciones sobraban 58 px y se escondía igual).
    x = res[vista][caso]
    assert x["notaVisible"] is True or x["sobraConNota"] > 1, x
    if vista == "375x667" and caso.startswith("o2-"):
        assert x["notaVisible"] is True, x


@pytest.mark.parametrize("vista", VISTAS)
@pytest.mark.parametrize("caso", CASOS)
def test_que_decida_el_equipo_cabe_en_una_linea_y_la_fila_mide_46_o_menos(
    res: dict[str, Any], vista: str, caso: str
) -> None:
    # Columnas `max-content minmax(0,1fr)`.
    x = res[vista][caso]
    if x["ceder"] >= 6:
        assert x["tuLineas"] == 1 and x["filaAlto"] <= 46, x


def test_la_tarjeta_mixta_no_toca_la_pregunta_sin_contexto(res: dict[str, Any]) -> None:
    # El selector va por pregunta, no por tarjeta.
    x = res["375x667"]["mixta"]
    assert x["conCtx"] is True and x["sinCtx"] is True and x["ceder"] >= 4, x
    assert x["tuConOtra1"] is True and x["sinTu"] is True and x["notaVisible"] is True, x
    assert x["opsDisplay"] != "contents" and x["otraAncho"] >= x["opsAncho"] - 2, x


@pytest.mark.parametrize("vista", VISTAS)
@pytest.mark.parametrize("caso", ["o2-html", "o3-html"])
def test_con_una_imagen_en_otra_la_fila_con_que_decida_el_equipo_no_se_deshace(
    res: dict[str, Any], vista: str, caso: str
) -> None:
    # La caja de imágenes no puede ensanchar la columna de «Otra…».
    x = res[vista][f"adj-{caso}"]
    assert x["chips"] >= 1 and x["ceder"] >= 4, x
    assert x["tuLineas"] == 1 and x["tuEnPantalla"] is True and x["tuConOtra"] is True, x
    assert x["docSinScroll"] is True, x
