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
    ("Recordar el filtro", cola.DEVUELTO, "x", "falta la prueba del filtro"),
    ("Avisos en el móvil", cola.PARADO, "x", "choca con lo publicado"),
    ("Elegir el idioma", cola.DEVUELTO, "x", "falta un texto"),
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
    # De lo atascado: uno arreglándose, otro que te espera y dos sin nadie.
    arreglos = {
        "Recordar el filtro": {"status": "running"},
        "Avisos en el móvil": {"question": {"to": "yo", "text": "¿Ahora?"}},
        "Elegir el idioma": {"status": "frontier"},
    }
    for titulo, mas in arreglos.items():
        suya = {"title": f"Arreglar: {titulo}", "scope": "demo", "owner": "demo", "arregla": titulo}
        store.set("tasks", f"T-{titulo[:4]}", {"status": "frontier", **suya, **mas}, None)
    store.set("sessions", "sa", {"scope": "demo", "task": "T-Reco", "title": "Arreglo"}, None)
    store.set("runs", "ra", {"session": "sa", "status": "running", "createdAt": hace(12)}, None)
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
    assert r["cifras"] == ["6", "1", "3", "3"]  # en curso, revisión, pruebas, publicados
    assert r["atascados"] == [
        "Te espera Choca con otro",
        "Parado Fallan las pruebas",
        "Parado Piden cambios",
        "Arreglándose 12 min",
    ]
    assert r["fila"] == [
        "Buscar en los chats: Probándose ahora",
        "Modo oscuro: Es la siguiente",
        "Atajos de teclado: Sale la 2.ª",
        "Exportar a PDF: Sin turno: falta revisarla",
    ]
    assert r["marcada"].startswith("Buscar en los chats")
    assert "No tiene ninguna tarea abierta" in r["nota"]
    assert "rehecha 1 vez" in r["pruebas"] and r["vivo"] == 3
    assert r["vuelve"] == 4 and r["foco"] == "vivo"


@pytest.mark.parametrize("ancho", [390, 1280])
def test_con_muchas_se_ve_el_orden_y_el_estado_de_todas(tmp_path: Path, ancho: int) -> None:
    """Si falla, con la cola llena no se sabe qué sale antes o hay atascos que no se ven."""
    store = Store(tmp_path / "t.db")
    base = config(tmp_path)
    cfg = base.model_copy(update={"scopes": {**base.scopes, "p0": base.scopes["demo"]}})
    for pid, nombre, color in PROYECTOS[:2]:
        store.set("scopes", pid, {"name": nombre, "color": color}, None)
    c = cola.Cola(cfg, store)
    for pid in ("demo", "p0"):
        c.poner(pid, encendida=True)
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    grupos = [
        ("demo", "Prueba", cola.PUBLICANDO, "x", 3),
        ("demo", "En fila", cola.ESPERANDO, "x", 14),
        ("demo", "Sin revisar", cola.ESPERANDO, "", 5),
        ("demo", "Atascada", cola.PARADO, "x", 9),
        ("p0", "Otra en fila", cola.ESPERANDO, "x", 4),
        ("p0", "Otra atascada", cola.DEVUELTO, "x", 5),
    ]
    n = 0
    for pid, titulo, estado, revisor, cuantas in grupos:
        for i in range(1, cuantas + 1):
            n += 1
            c._hacer(
                "INSERT INTO cambios(pid, sha, autor, titulo, estado, revisor, motivo, at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                *(pid, f"{n:040d}", "a", f"{titulo} {i}", estado, revisor, "falla", ahora),
            )
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        r = guion(
            "directo_vias_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho), "muchas"],
        )
    assert r["errores"] == [] and r["cabe"]
    assert len(r["fila"]) == 26 and r["fila"][16] == "En fila 14: Sale la 14.ª"
    assert r["fila"][22] == "Otra en fila 1: Es la siguiente"  # cada proyecto, su fila
    assert r["otra"].startswith("En fila 10")
    assert len(r["atascados"]) == 5 and len(r["minis"]) == 9
    assert r["minis"][0].endswith(": Parado")
    assert r["abierta"] == r["minis"][-1].split(":")[0] and r["todas"] == 14
