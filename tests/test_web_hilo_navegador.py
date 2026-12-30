"""«El hilo» de «En directo» en un navegador de verdad: se ve, se arrastra y guarda lo que se ve."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_web_circulo_navegador import PROYECTOS, sembrar

from bandeja import automaticas
from bandeja.circulo_ext import extension
from bandeja.config import Config
from bandeja.extensiones import Concurrencia, Directo, Extension, Registro, Semana
from bandeja.store import Store

pytestmark = requiere_playwright
AHORA = datetime.now(UTC)
USO = {"at": AHORA.isoformat(), "resetsAt": (AHORA + timedelta(days=2)).isoformat()}


@pytest.mark.parametrize("ancho", [390, 1280])
def test_el_hilo_se_arrastra_y_guarda(tmp_path: Path, ancho: int) -> None:
    proyectos: dict[str, Any] = {}
    for pid, nombre in PROYECTOS:
        (tmp_path / pid).mkdir()
        proyectos[pid] = {"repo": str(tmp_path / pid), "name": nombre}
    datos = {"data_dir": tmp_path / "datos", "auth_path": tmp_path / "auth.json"}
    cfg = Config.model_validate({**datos, "proyectos": proyectos})
    store = Store(tmp_path / "t.db")
    sembrar(store)
    ids = [pid for pid, _ in PROYECTOS]
    automaticas.guardar(
        store, proyectos=ids, a_la_vez=3, limite=90, if_version=0, conocidos=cfg.scopes
    )
    limites: dict[str, float | None] = {"tienda": 40, "blog": 30, "app": None}
    puesto: list[Any] = []
    pct = {"tienda": (31, "#2a78d6"), "blog": (19, "#eb6834"), "app": (12, "#1baf7a")}

    def ver(n: Any, ahora: datetime) -> dict[str, Any]:
        filas = [
            {"id": p, "name": nom, "color": pct[p][1], "pct": pct[p][0], "dia": 4, "enMarcha": 2}
            for p, nom in PROYECTOS
        ]
        return {
            **USO,
            "u": 62,
            "techo": 90,
            "porHora": 0.004,
            "proyectos": [{**f, "limite": limites[str(f["id"])]} for f in filas],
            "resto": 0,
            "limitable": True,
            "quitable": True,
        }

    def guardar(n: Any, pid: str, valor: float | None, ahora: datetime) -> None:
        puesto.append([pid, valor])
        limites[pid] = valor

    franja = {
        "ajustes": {"min": 0, "media": 18, "max": 18, "ramMaxGb": 55, "techo": 0.9},
        "ahora": {
            "enMarcha": 7,
            "ramUsadaGb": 31,
            "ramTotalGb": 61,
            "gpuUsadaGb": 3,
            "gpuTotalGb": 31,
        },
        "estado": {"nivel": "ok"},
        "uso": {**USO, "u": 0.62, "porHora": 0.004},
    }
    propia = Directo(
        semana=Semana(ver, guardar),
        concurrencia=Concurrencia(lambda n, a: franja, lambda n, c, a: None),
    )
    registro = Registro([extension(cfg), Extension("mia", directo=propia)])
    with servidor(tmp_path, store, RunnerFalso(store), registro, cfg=cfg) as url:
        res = guion("hilo_navegador.js", url, carpeta_capturas(tmp_path), extra=[str(ancho)])
    assert res["errores"] == []
    assert res["numeros"] == ["31 %", "19 %", "12 %"]
    assert res["filas"] == ["Tienda · 40 %", "Blog · 30 %", "App móvil · sin límite"]
    assert res["cabecera"] == ["Límite por proyecto", "Usado", "Límite"]
    assert res["enPausa"] == ["Blog · en pausa · 30 %"]
    # Con las automáticas, la fila abierta enseña antes sus mandos (prioritario, pausa, veto): el conteo va detrás
    assert "2 tareas ahora" in res["detalle"] and res["cerrado"]
    assert res["sinScrollLateral"] and res["automodePlegado"] and res["automodeAbierto"]
    assert res["deEntrada"] == 2 and res["equipoPlegado"]
    assert [t.split(" · ")[0] for t in res["tareas"]] == ["Prioritarias", "Secundarias"]
    assert res["equipo"] == [
        "Tareas a la vez",
        "RAM que quiero liberar",
        "Memoria de la GPU",
        "Techo de la semana",
    ]
    assert res["foco"] == "tienda"  # un repintado no se lo quita a quien va con teclado
    mas = ["Ver los 8 proyectos", "Ver menos"]
    assert res["extremos"] == {"filas": 2, "tope": 1, "mas": mas, "todas": 8}
    assert res["partes"]["filas"] == ["Tienda · 20 %", "Blog · 70 %", "App · 0 %"]
    assert res["partes"]["cabecera"] == ["Reparto de la suscripción", "Usado", "Asignado"]
    assert "0 tareas ahora" in res["partes"]["detalle"]
    assert (res["partes"]["tope"], res["partes"]["punto"]) == (0, "fuera del reparto")
    # arrastrar, teclado y llevarlo al final, que lo quita
    assert puesto[:4] == [["app", 54], ["blog", 45], ["tienda", 39], ["blog", None]]
    assert puesto[4:] == [["tienda", 38], ["tienda", 39]] and res["ultimo"] == "39"
