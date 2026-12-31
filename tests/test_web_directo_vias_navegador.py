"""La estación de «En directo» en un navegador real, con datos inventados.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import (
    USUARIO,
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja import cola
from bandeja.store import Store

pytestmark = requiere_playwright

PROYECTOS = [
    ("demo", "Olivar", "#2a78d6"),
    ("p0", "Nido", "#eb6834"),
    ("p1", "Faro", "#1baf7a"),
    ("p2", "Taller", "#f2a600"),
    ("p3", "Marea", "#6a4ce2"),
]
CAMBIOS = [
    ("Guardar el borrador", cola.DENTRO, "x", ""),
    ("Avisar al terminar", cola.DENTRO, "x", ""),
    ("Ordenar el tablero", cola.DENTRO, "x", ""),
    ("Subir adjuntos", cola.PARADO, "x", "falla una prueba"),
    ("Buscar en los chats", cola.PUBLICANDO, "x", ""),
    ("Modo oscuro", cola.ESPERANDO, "x", ""),
    ("Atajos de teclado", cola.ESPERANDO, "x", ""),
    ("Exportar a PDF", cola.ESPERANDO, "", ""),
]


@pytest.mark.parametrize("ancho", [390, 1280])
def test_las_vias_se_ven_y_se_tocan(tmp_path: Path, ancho: int) -> None:
    """Si falla, las cifras no salen de los datos, no se puede abrir un grupo o no cabe en el móvil."""
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)

    def hace(minutos: int) -> str:
        return (datetime.now(UTC) - timedelta(minutes=minutos)).strftime("%Y-%m-%dT%H:%M:%SZ")

    medianoche = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)

    def hoy(minutos: int) -> str:
        """Como `hace`, sin caer en ayer: «En vivo hoy» no cuenta lo de ayer."""
        desde = medianoche.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return max(hace(minutos), desde)

    for i, (pid, nombre, color) in enumerate(PROYECTOS):
        store.set("scopes", pid, {"name": nombre, "color": color}, None)
        store.set("sessions", f"s{i}", {"scope": pid, "title": f"Trabajo {i + 1}"}, None)
        run = {"session": f"s{i}", "status": "queued", "createdAt": hace(3 + i * 9)}
        store.set("runs", f"r{i}", run, None)
    store.set("tasks", "T-1", {"title": "Primero", "scope": "demo", "status": "frontier"}, None)
    despues = {"title": "Después", "scope": "demo", "status": "pending", "blockedBy": ["T-1"]}
    store.set("tasks", "T-2", despues, None)
    c = cola.Cola(cfg, store)
    c.poner("demo", encendida=True)
    # Un intento anterior de lo que ahora se prueba: la ficha dice que hubo que rehacerlo.
    previo = ("Buscar en los chats", cola.DEVUELTO, "", "falla el buscador")
    for i, (titulo, estado, revisor, motivo) in enumerate([previo, *CAMBIOS]):
        c._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, estado, revisor, motivo, at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            *("demo", f"{i:040d}", "a", titulo, estado, revisor, motivo, hoy(50 - i * 5)),
        )
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        r = guion(
            "directo_vias_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho)],
        )
    assert r["errores"] == [] and r["cabe"]
    assert r["cifras"] == ["5", "4", "3"]  # a la vez, en fila, en vivo
    assert r["alto"] <= 240  # compacto: la estación no se come la pantalla
    assert "rehecha 1 vez" in r["ficha"] and "Antes falló: falla el buscador" in r["ficha"]
    assert r["fila"] == 4
    assert "falla una prueba" in r["apartado"] and r["vivo"] == 3
