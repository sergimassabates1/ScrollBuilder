"""El registro de llamadas: cada turno con lo dicho, la decisión (acción, motor,
confianza, ruta, ms), su valoración y el JSONL; y la privacidad de las llamadas a terceros."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja.llamada import live as llamada_live
from bandeja.llamada import registro as llamada_registro
from bandeja.store import Store

AHORA = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _live(store: Store, id: str = "ll-live", **extra: Any) -> None:
    store.set(
        "llamadas",
        id,
        {
            "inicio": "2026-12-07T10:00:00+00:00",
            "fin": "2026-12-07T10:01:00+00:00",
            "motor": "gemini-4-live",
            "segundos": 60.0,
            "eventos": [
                {"t": 0, "tipo": "inicio"},
                {"t": 1000, "tipo": "usuario", "texto": "encarga esto al CTO"},
                {"t": 1200, "tipo": "turno_fin"},
                {"t": 1500, "tipo": "primer_audio"},
                {"t": 1600, "tipo": "herramienta", "nombre": "encargar", "args": "{}", "ms": 90},
                {"t": 1900, "tipo": "ia", "texto": "Hecho, lo he encargado."},
                {"t": 5000, "tipo": "usuario", "texto": "gracias"},
                {"t": 5100, "tipo": "turno_fin"},
                {"t": 5400, "tipo": "primer_audio"},
                {"t": 5500, "tipo": "ia", "texto": "De nada."},
            ],
            "valoraciones": {},
            **extra,
        },
        None,
    )


def test_una_llamada_live_da_un_turno_por_cada_frase_de_la_persona_con_su_decision(
    store: Store,
) -> None:
    _live(store)
    filas = llamada_registro.turnos(store, "ll-live")
    assert [f["clave"] for f in filas] == ["1", "6"]  # el índice del evento `usuario`
    primero = filas[0]
    assert primero["texto"] == "encarga esto al CTO"
    assert primero["accion"] == "encargar" and primero["motor"] == "gemini-4-live"
    assert primero["ms"] == 300  # de turno_fin a primer_audio
    assert primero["decir"] == "Hecho, lo he encargado."
    assert primero["confianza"] is None and primero["ruta"] is None
    assert primero["t"] == 1000 and primero["at"].startswith("2026-12-07T10:00:01")
    # Sin herramienta, la acción es contestar.
    assert filas[1]["accion"] == "responder" and filas[1]["ms"] == 300


def test_lo_que_dice_la_voz_tras_un_aviso_de_la_bandeja_no_es_respuesta_a_la_persona(
    store: Store,
) -> None:
    _live(store, "ll-aviso")
    d = store.get("llamadas", "ll-aviso")
    assert d is not None
    eventos = d["data"]["eventos"]
    eventos.insert(6, {"t": 3000, "tipo": "evento_store", "texto": "ha terminado «Informe»"})
    eventos.insert(7, {"t": 3100, "tipo": "ia", "texto": "Ha terminado el informe."})
    store.update("llamadas", "ll-aviso", {"eventos": eventos}, d["version"])
    filas = llamada_registro.turnos(store, "ll-aviso")
    assert filas[0]["decir"] == "Hecho, lo he encargado."  # sin «Ha terminado el informe.»


def test_una_llamada_antigua_da_sus_turnos_con_motor_o_reglas(store: Store) -> None:
    store.set(
        "llamadas",
        "ll-vieja",
        {
            "inicio": "2026-12-01T10:00:00+00:00",
            "turnos": [
                {"at": "2026-12-01T10:00:00+00:00", "evento": "inicio", "decir": "Hola"},
                {
                    "at": "2026-12-01T10:00:05+00:00",
                    "texto": "pospón esa",
                    "accion": "posponer",
                    "opcion": None,
                    "confianza": 0.93,
                    "ruta": "auto",
                    "motor": "decisor-es-v1",
                    "ms": {"stt": 200, "decidir": 412, "tts": 80},
                    "decir": "Pospuesta.",
                    "tarjeta": "t-1",
                    "hecho": ["Pospuesta"],
                },
            ],
            "valoraciones": {"t1": {"valor": "mal", "comentario": "debió preguntar"}},
        },
        None,
    )
    filas = llamada_registro.turnos(store, "ll-vieja")
    assert len(filas) == 1  # «inicio» no es un turno de la persona
    f = filas[0]
    assert f["clave"] == "t1" and f["texto"] == "pospón esa" and f["accion"] == "posponer"
    assert f["motor"] == "decisor-es-v1" and f["confianza"] == 0.93
    assert f["ruta"] == "auto" and f["ms"] == 412 and f["ejecutado"] is True
    assert f["valoracion"] == {"valor": "mal", "comentario": "debió preguntar"}


def test_la_traza_del_decisor_de_esa_llamada_entra_en_el_registro(store: Store) -> None:
    store.set("llamadas", "ll-1", {"inicio": "2026-12-07T10:00:00+00:00", "eventos": []}, None)
    store.set(
        "decisor_traza",
        "20261207T100003-ab",
        {
            "at": "2026-12-07T10:00:03.000+00:00",
            "tipo": "decision",
            "llamada": "ll-1",
            "texto": "hola",
            "accion": "responder",
            "confianza": 0.8,
            "ruta": "auto",
            "motor": "reglas-v0",
            "ms": 3,
            "decir": "Dime.",
            "ejecutado": False,
            "motivo": "sin ejecutar",
        },
        None,
    )
    store.set("decisor_traza", "otra", {"at": "2026-12-07T10:00:04+00:00", "llamada": "ll-2"}, None)
    filas = llamada_registro.turnos(store, "ll-1")
    assert [f["clave"] for f in filas] == ["d-20261207T100003-ab"]
    assert filas[0]["motor"] == "reglas-v0" and filas[0]["motivo"] == "sin ejecutar"


def test_las_llamadas_a_terceros_no_enseñan_ni_exportan_transcripcion(store: Store) -> None:
    _live(store, "ll-tercero", tercero=True, valoraciones={"1": {"valor": "bien"}})
    filas = llamada_registro.turnos(store, "ll-tercero")
    assert filas and all(f["texto"] is None and f["decir"] is None for f in filas)
    assert all(f["privada"] for f in filas)
    assert filas[0]["accion"] == "encargar"  # lo decidido sí, no lo dicho
    d = llamada_registro.detalle(store, "ll-tercero", None)
    assert d["transcripcion"] == [] and d["audio"] is False
    assert all("texto" not in e for e in d["eventos"])
    assert llamada_registro.exportar(store, None, todas=True) == []


def test_exportar_trae_solo_lo_valorado_con_su_texto_accion_motor_y_valoracion(
    store: Store,
) -> None:
    _live(store, valoraciones={"1": {"valor": "bien", "comentario": "justo lo que pedí"}})
    filas = llamada_registro.exportar(store, None, todas=False)
    assert len(filas) == 1
    f = filas[0]
    assert (f["texto"], f["accion"], f["motor"]) == (
        "encarga esto al CTO",
        "encargar",
        "gemini-4-live",
    )
    assert f["valoracion"] == "bien" and f["motivo"] == "justo lo que pedí"
    assert f["llamada"] == "ll-live" and f["turno"] == "1"
    todas = llamada_registro.exportar(store, "ll-live", todas=True)
    assert [x["valoracion"] for x in todas] == ["bien", None]


def test_a_jsonl_es_una_linea_json_por_fila_y_termina_en_salto(store: Store) -> None:
    _live(store, valoraciones={"1": {"valor": "mal", "comentario": "ñ"}})
    cuerpo = llamada_registro.a_jsonl(llamada_registro.exportar(store, None, todas=True))
    lineas = cuerpo.splitlines()
    assert cuerpo.endswith("\n") and len(lineas) == 2
    assert json.loads(lineas[0])["motivo"] == "ñ"
    assert llamada_registro.a_jsonl([]) == ""


def test_valorar_por_clave_guarda_quita_y_sigue_aceptando_el_indice(store: Store) -> None:
    _live(store)
    llamada_live.valorar(
        store, "ll-live", {"clave": "t1", "valor": "mal", "comentario": "x"}, AHORA
    )
    llamada_live.valorar(store, "ll-live", {"indice": 6, "valor": "bien"}, AHORA)
    v = store.get("llamadas", "ll-live")["data"]["valoraciones"]  # type: ignore[index]
    assert v["t1"]["valor"] == "mal" and v["6"]["valor"] == "bien"
    llamada_live.valorar(store, "ll-live", {"clave": "t1", "valor": "quitar"}, AHORA)
    assert "t1" not in store.get("llamadas", "ll-live")["data"]["valoraciones"]  # type: ignore[index]
    for malo in ({"clave": "a b", "valor": "bien"}, {"clave": "x" * 90, "valor": "bien"}, {}):
        with pytest.raises(ValueError):
            llamada_live.valorar(store, "ll-live", malo, AHORA)


def test_la_lista_cuenta_las_valoraciones_y_marca_las_de_terceros(store: Store) -> None:
    _live(
        store,
        valoraciones={"1": {"valor": "bien"}, "6": {"valor": "mal"}, "t0": {"valor": "bien"}},
    )
    _live(store, "ll-t", tercero=True)
    por_id = {x["id"]: x for x in llamada_live.listar(store)["llamadas"]}
    assert por_id["ll-live"]["valoradas"] == {"bien": 2, "mal": 1}
    assert por_id["ll-live"]["tercero"] is False and por_id["ll-t"]["tercero"] is True


def test_guardar_eventos_y_fin_de_un_tercero_no_guardan_lo_dicho(store: Store) -> None:
    store.set(
        "llamadas",
        "ll-t",
        {
            "inicio": "2026-12-07T10:00:00+00:00",
            "motor": "gemini-4-live",
            "eventos": [],
            "tercero": True,
        },
        None,
    )
    llamada_live.guardar_eventos(
        store,
        {
            "llamada": "ll-t",
            "eventos": [
                {"t": 1, "tipo": "usuario", "texto": "secreto", "trozos": ["secreto"]},
                {"t": 2, "tipo": "herramienta", "nombre": "encargar", "args": "{x}", "ms": 5},
            ],
        },
        AHORA,
    )
    llamada_live.guardar_fin(
        store,
        {"llamada": "ll-t", "segundos": 5, "transcripcion": [{"quien": "x", "texto": "secreto"}]},
        AHORA,
    )
    d = store.get("llamadas", "ll-t")["data"]  # type: ignore[index]
    assert "secreto" not in json.dumps(d, ensure_ascii=False)
    assert d["eventos"][1]["nombre"] == "encargar" and d["transcripcion"] == []


def test_el_registro_para_leer_cuenta_lo_dicho_y_lo_hecho(store: Store, tmp_path: Path) -> None:
    _live(store)
    fila = llamada_registro.registro(store)[0]
    assert fila["titulo"] == "Encarga esto al CTO" and fila["hechos"] == ["1 encargo"]
    assert llamada_registro.registro(store, "zanahoria") == []
    d = llamada_registro.leer(store, "ll-live", tmp_path)
    assert [x["yo"] for x in d["conversacion"]] == [True, False, True, False]
    assert d["audio"] is False
    llamada_live.guardar_audio(tmp_path, "ll-live", b"audio", AHORA)
    assert llamada_registro.leer(store, "ll-live", tmp_path)["audio"] is True
    with pytest.raises(KeyError):
        llamada_registro.leer(store, "no-esta")


def test_el_registro_para_leer_no_enseña_ni_busca_lo_dicho_a_un_tercero(store: Store) -> None:
    _live(store, "ll-t", tercero=True)
    assert llamada_registro.registro(store, "encarga esto") == []
    d = llamada_registro.leer(store, "ll-t")
    assert d["conversacion"] == [] and d["audio"] is False
    assert d["titulo"] == "Llamada a otra persona"
