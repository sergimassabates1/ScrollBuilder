"""El círculo y los límites en un navegador de verdad, en móvil y escritorio.

Si algo se rompe aquí, la persona no ve el círculo al entrar en «En directo» o cambia un límite y no
se guarda. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import circulo
from bandeja.circulo_ext import extension
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright

PROYECTOS = (("tienda", "Tienda"), ("blog", "Blog"), ("app", "App móvil"))


def sembrar(store: Store) -> None:
    ahora = datetime.now(UTC)
    iso = lambda h: (ahora - timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    # Dentro de esta semana también en su primera hora (los lunes, «hace una hora» es la anterior).
    gastado = max(iso(1), circulo.semana(store, ahora)[0].strftime("%Y-%m-%dT%H:%M:%SZ"))
    estados = ["running", "frontier", "frontier", "pending", "pending", "blocked-question"]
    # La semana abierta alrededor de ahora: sin ella empieza el lunes a las 00:00 UTC y, en la primera
    # hora, el gasto de «hace 1 h» cae en la anterior y ningún proyecto llega a su tope.
    fin = (ahora + timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
    store.set("uso", "claude", {"windows": {"seven_day": {"resetsAt": fin}}}, None)
    for n, (pid, nombre) in enumerate(PROYECTOS):
        for k in range(14 - 3 * n):
            estado = estados[k % len(estados)]
            tarea = {"scope": pid, "title": f"{nombre}: tarea de ejemplo {k + 1}", "status": estado}
            if estado == "running":
                tarea["lane"] = {"by": "claude" if k % 2 == 0 else "yo", "beatAt": iso(0)}
            if k == 1:
                tarea["priority"] = 1
            store.set("tasks", f"{pid.upper()}-{k + 1}", tarea, None)
        hecha = [{"status": "done", "at": iso(2)}]
        store.set(
            "tasks",
            f"{pid.upper()}-HECHA",
            {"scope": pid, "title": "Hecha", "status": "done", "timeline": hecha},
            None,
        )
        store.set("sessions", f"ses-{pid}", {"scope": pid, "title": nombre}, None)
        usados = {"input": 900_000 - 250_000 * n, "output": 300_000}
        run = {"session": f"ses-{pid}", "status": "done", "createdAt": gastado}
        store.set("runs", f"run-{pid}", {**run, "tokens": {"claude-sonnet-5-5": usados}}, None)


@pytest.mark.parametrize("ancho", [390, 1280])
def test_circulo_y_limites(tmp_path: Path, ancho: int) -> None:
    proyectos = {}
    for pid, nombre in PROYECTOS:
        (tmp_path / pid).mkdir()
        proyectos[pid] = {"repo": str(tmp_path / pid), "name": nombre}
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path / "datos",
            "auth_path": tmp_path / "auth.json",
            "proyectos": proyectos,
        }
    )
    store = Store(tmp_path / "t.db")
    sembrar(store)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro, cfg=cfg) as url:
        res = guion("circulo_navegador.js", url, carpeta_capturas(tmp_path), extra=[str(ancho)])
    assert res["errores"] == []
    assert res["celdas"] == 14 + 11 + 8
    assert res["aMedias"] == ["app", "12"]
    assert res["movimiento"].endswith(": 3 terminadas")  # sin ceros de más
    assert res["circuloEntero"] and res["sinScrollLateral"]
    assert res["resumen"] == "1 con límite · 1 al tope"
    assert "al tope" in res["fila"]
    assert res["foco"] == ["blog", "2"]  # guardar no quita el foco ni lo escrito en el siguiente
    assert res["filtrado"] == "blog"
    dos = ["tienda", "blog"]
    assert res["varios"][:3] == [dos, dos, 14 + 11] and res["varios"][3] != "0"
    assert res["recargado"] == res["varios"] and res["todos"] == res["celdas"]
    assert "3 proyectos" in res["resumenDirecto"]
    assert circulo.limites(store) == {"tienda": 0.5}, res["ev"]


def test_sin_tareas_se_puede_subir_un_limite_gastado(tmp_path: Path) -> None:
    (tmp_path / "tienda").mkdir()
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path / "datos",
            "auth_path": tmp_path / "auth.json",
            "proyectos": {"tienda": {"repo": str(tmp_path / "tienda"), "name": "Tienda"}},
        }
    )
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s", {"scope": "tienda"}, None)
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    tokens = {"claude-sonnet-5-5": {"input": 900_000, "output": 300_000}}
    run = {"session": "s", "status": "done", "createdAt": ahora, "tokens": tokens}
    store.set("runs", "r", run, None)
    circulo.fijar(cfg, store, "tienda", 0.5)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro, cfg=cfg) as url:
        carpeta = carpeta_capturas(tmp_path)
        res = guion("circulo_vacio_navegador.js", url, carpeta, extra=["390"])
    assert res == {"resumen": "1 con límite · 1 al tope", "errores": []}
    assert circulo.limites(store) == {"tienda": 9}


def test_un_limite_olvidado_a_medias_no_se_guarda_solo(tmp_path: Path) -> None:
    proyectos = {}
    for pid, nombre in PROYECTOS:
        (tmp_path / pid).mkdir()
        proyectos[pid] = {"repo": str(tmp_path / pid), "name": nombre}
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path / "datos",
            "auth_path": tmp_path / "auth.json",
            "proyectos": proyectos,
        }
    )
    store = Store(tmp_path / "t.db")
    sembrar(store)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro, cfg=cfg) as url:
        res = guion("circulo_olvido_navegador.js", url, carpeta_capturas(tmp_path), timeout=90)
    assert res["guardados"] == [] and circulo.limites(store) == {}, res
    assert res["campo"] == [True, True, "12"]
    assert res["errores"] == []
