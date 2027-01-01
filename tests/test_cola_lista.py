"""«Tus cambios» (`bandeja.cola_lista`): la cola como la lee quien pidió el cambio."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_cola import Mundo, config

from bandeja import actualizacion, cola, cola_lista, recordatorios


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    mundo = Mundo(tmp_path, origen=False)
    mundo.montar(config(tmp_path, "demo"))
    return mundo


def fila(m: Mundo, n: int, titulo: str, estado: str, **kw: Any) -> int:
    datos = {"motivo": "", "tarea": "", "revisor": "otra", "en_app": "", "llano": "", **kw}
    campos = ["pid", "sha", "autor", "titulo", "estado", "at", *datos]
    valores = ["demo", f"{n:040d}", "autor", titulo, estado, f"2026-01-0{n}T10:00:00Z"]
    m.cola._hacer(
        f"INSERT INTO cambios({', '.join(campos)}) VALUES({', '.join('?' * len(campos))})",
        *valores,
        *datos.values(),
    )
    return int(m.cola._uno("SELECT id FROM cambios WHERE sha=?", f"{n:040d}")["id"])


def ver(m: Mundo) -> dict[str, list[tuple[str, str]]]:
    grupos = cola_lista.lista(m.cola)["grupos"]
    return {g: [(c["titulo"], c["linea"]) for c in filas] for g, filas in grupos.items()}


def test_los_cuatro_estados_con_su_linea_y_un_cambio_sin_tarea_sale_igual(m: Mundo) -> None:
    fila(m, 1, "SB-1: Entró", cola.DENTRO)
    parado = fila(m, 2, "Se cayó (#12)", cola.PARADO, motivo="falla tests/test_x.py::test_y")
    sube = fila(m, 3, "Subiendo", cola.PUBLICANDO)
    fila(m, 4, "Primero de la cola", cola.ESPERANDO)
    fila(m, 5, "Segundo", cola.ESPERANDO)
    fila(m, 6, "Sin revisar", cola.ESPERANDO, revisor="")
    m.cola._hacer(
        "INSERT INTO tandas(pid, fase, miembros) VALUES('demo', 'guardar', ?)", f"[{sube}]"
    )
    m.cola._hacer("INSERT INTO pruebas VALUES('demo', 'a', 'o', 1, '[]', 600)")
    assert ver(m) == {
        "parado": [("Se cayó", "No ha pasado las comprobaciones. Lo anterior sigue funcionando.")],
        "publicando": [("Subiendo", "Guardando, paso 2 de 2 · suele tardar 10 min")],
        "esperando": [
            ("Primero de la cola", "En cola"),
            ("Segundo", "En cola"),
            ("Sin revisar", "Falta revisarlo"),
        ],
        "hecho": [("Entró", "")],
    }
    filas = cola_lista.lista(m.cola)["grupos"]["parado"]
    assert filas[0]["id"] == parado and filas[0]["reintentable"]
    assert "test_" not in str(cola_lista.lista(m.cola))  # nada técnico


def test_sin_nada_publicandose_el_primero_es_el_siguiente(m: Mundo) -> None:
    fila(m, 1, "Uno", cola.ESPERANDO)
    fila(m, 2, "Dos", cola.ESPERANDO)
    assert ver(m)["esperando"] == [("Uno", "El siguiente"), ("Dos", "En cola")]


def test_un_cambio_una_fila_con_su_ultimo_intento(m: Mundo) -> None:
    fila(m, 1, "Arreglar el menú", cola.PARADO)
    fila(m, 2, "SB-7: Arreglar el menú", cola.DENTRO)  # mismo título, con código
    fila(m, 3, "Primer intento", cola.DEVUELTO, tarea="SB-8", motivo="falta un test")
    fila(m, 4, "Segundo intento", cola.ESPERANDO, tarea="SB-8")
    assert ver(m) == {
        "parado": [],
        "publicando": [],
        "esperando": [("Segundo intento", "El siguiente")],
        "hecho": [("Arreglar el menú", "")],
    }


def test_lo_devuelto_no_es_un_quinto_estado(m: Mundo) -> None:
    fila(m, 1, "Pide cambios", cola.DEVUELTO, motivo="falta un test")
    fila(m, 2, "Con commits nuevos", cola.DEVUELTO, motivo="hay un commit posterior a la revisión")
    fila(m, 3, "Cerrado", cola.DEVUELTO, motivo="no está abierto para fusionar")
    grupos = cola_lista.lista(m.cola)["grupos"]
    assert [(c["titulo"], c["linea"], c["reintentable"]) for c in grupos["parado"]] == [
        ("Pide cambios", "La revisión pide cambios", False)
    ]
    assert ver(m)["esperando"] == [("Con commits nuevos", "Falta revisar lo último")]
    assert "Cerrado" not in str(grupos)


@pytest.mark.parametrize(
    ("consentimiento", "grupo", "linea"),
    [
        ("si", "esperando", "Se instala en cuanto no haya nada abierto"),
        ("no", "parado", "La actualización automática está apagada"),
    ],
)
def test_guardado_sin_instalar_no_sale_en_produccion(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, consentimiento: str, grupo: str, linea: str
) -> None:
    monkeypatch.setattr(actualizacion, "leer_estado", lambda: {"consentimiento": consentimiento})
    monkeypatch.setattr(m.cola, "_puesta_contiene", lambda pid, sha: False)
    fila(m, 1, "Guardado", cola.DENTRO, en_app="a" * 40)
    assert ver(m)[grupo] == [("Guardado", linea)]
    assert ver(m)["hecho"] == []


def test_la_publicacion_parada_sale_arriba_sin_jerga(m: Mundo) -> None:
    aviso = "main ya falla: tests/test_x.py::test_y"
    fila(m, 1, "Espera", cola.ESPERANDO, motivo=aviso)
    m.cola.poner("demo", aviso=aviso)
    avisos = cola_lista.lista(m.cola)["avisos"]
    assert [a["texto"] for a in avisos] == [
        "Lo que ya hay publicado no pasa las comprobaciones. No se sube nada más."
    ]


def test_apagada_en_todos_no_ensena_nada(m: Mundo) -> None:
    fila(m, 1, "Uno", cola.PARADO)
    m.cola.poner("demo", encendida=False)
    datos = cola_lista.lista(m.cola)
    assert not datos["encendida"] and not any(datos["grupos"].values())


def vigilar(m: Mundo, desde: int, hasta: int) -> int:
    cero = datetime(2026, 1, 1, tzinfo=UTC)
    return sum(m.cola.vigilar(cero + timedelta(minutes=i)) for i in range(desde, hasta + 1))


def cartas(m: Mundo) -> list[tuple[str, str]]:
    return [(d["data"]["title"], d["data"]["desc"]) for d in m.store.list("tasks")]


def test_lo_devuelto_que_nadie_vuelve_a_pedir_avisa_una_vez_y_lleva_a_la_lista(m: Mundo) -> None:
    fila(m, 1, "SB-3: Pide cambios", cola.DEVUELTO, motivo="falta un test")
    fila(m, 2, "Sustituido", cola.DEVUELTO, motivo="mal")
    fila(m, 3, "Sustituido", cola.DENTRO)
    assert vigilar(m, 0, 59) == 0
    assert vigilar(m, 60, 200) == 1
    assert cartas(m) == [("No se ha publicado: Pide cambios", "La revisión pide cambios")]
    [carta] = recordatorios.tarjetas(m.store, None, datetime.now(UTC))
    assert carta["vista"] == "tus-cambios"


def test_uno_parado_por_la_cola_avisa_una_vez(m: Mundo) -> None:
    m.entra("roto", {"test_roto.sh": "false\n"})
    m.cola.pasada("demo")
    m.cola.pasada("demo")
    vigilar(m, 0, 200)
    assert [t for t, _ in cartas(m)] == ["No se ha publicado: cambio roto"]
    [parado] = cola_lista.lista(m.cola)["grupos"]["parado"]
    assert parado["motivo"] == "No ha pasado las comprobaciones. Lo anterior sigue funcionando."
