"""Lo pedido con las automáticas apagadas se ve en el Feed, y con un toque empieza. Playwright para
Node (`PLAYWRIGHT_NODE`)."""

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import automaticas, piezas
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_la_tarea_pedida_se_ofrece_y_empieza_con_un_toque(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    piezas.marcar(store, True)  # lo hace el arranque de la app
    ahora = datetime.now(UTC)
    at = ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
    semana = {"utilization": 0.1, "resetsAt": (ahora + timedelta(days=3)).isoformat()}
    store.set("uso", "claude", {"windows": {"seven_day": semana}, "at": at}, None)
    tarea = {"scope": "demo", "owner": "demo", "status": "frontier", "createdAt": at}
    pedida = {"title": "Preparar la página de reservas", "source": "usuario:chat", "pedida": at}
    accion = {"at": at, "by": "chat", "summary": "Creada desde un chat"}
    recien = {"updatedAt": at, "lastAction": accion}  # como la deja `crear_tarea`
    store.set("tasks", "T-1", {**tarea, **pedida, **recien}, None)

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("feed_encender_navegador.js", url, carpeta_capturas(tmp_path))
        for _ in range(100):  # el arranque va en segundo plano
            if store.get("tasks", "T-1")["data"]["status"] == "running":  # type: ignore[index]
                break
            time.sleep(0.1)

    assert res["errores"] == []
    assert res["titulo"] == "«Preparar la página de reservas» no ha empezado"
    assert "Encenderlas gasta tu suscripción" in res["texto"]
    assert res["botonVisible"] and res["quedan"] == 0
    assert automaticas.leer(store).proyectos == ("demo",)
    assert store.get("tasks", "T-1")["data"]["status"] == "running"  # type: ignore[index]
