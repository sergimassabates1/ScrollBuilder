"""`GET /api/vias`: en qué estación está cada cambio (`cola.Cola.vias`, `cola_web.vias`)."""

from pathlib import Path

from navegador import config

from bandeja import cola
from bandeja.store import Store


def test_cada_cambio_sale_en_su_estacion_una_vez_y_dice_si_se_rehizo(tmp_path: Path) -> None:
    """Si falla, un commit sustituido sigue como apartado o lo aprobado sale sin revisar."""
    c = cola.Cola(config(tmp_path), Store(tmp_path / "t.db"))
    filas = [
        ("Arreglar el chat", cola.DEVUELTO, ""),
        ("Arreglar el chat", cola.ESPERANDO, ""),
        ("Ordenar el tablero", cola.ESPERANDO, "otra"),
        ("Avisar al terminar", cola.PUBLICANDO, "otra"),
        ("Guardar el borrador", cola.DENTRO, "otra"),
        ("Subir adjuntos", cola.PARADO, "otra"),
    ]
    for i, (titulo, estado, revisor) in enumerate(filas):
        c._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, estado, revisor, at) VALUES(?,?,?,?,?,?,?)",
            *("demo", f"{i:040d}", "a", titulo, estado, revisor, "2030-05-10T08:00:00Z"),
        )
    salen = c.vias("demo")
    assert [(x["titulo"], x["estacion"], x["rehecho"]) for x in salen] == [
        ("Arreglar el chat", "revision", 1),
        ("Ordenar el tablero", "lista", 0),
        ("Avisar al terminar", "probando", 0),
        ("Guardar el borrador", "vivo", 0),
        ("Subir adjuntos", "apartado", 0),
    ]


def test_los_cambios_se_juntan_por_tarea_y_por_titulo_solo_sin_ella(tmp_path: Path) -> None:
    """Si falla, «En directo» cuenta como apartado algo ya publicado, o dos tareas como una."""
    store = Store(tmp_path / "t.db")
    store.set("sessions", "suya", {"task": "SB-4"}, None)
    c = cola.Cola(config(tmp_path), store)
    filas = [
        # título, tarea, autor, estado, revisor
        ("Primer intento", "SB-1", "a", cola.DEVUELTO, ""),
        ("Con otro título", "SB-1", "a", cola.DENTRO, "otra"),
        ("Mismo título", "SB-2", "a", cola.ESPERANDO, "otra"),
        ("Mismo título", "SB-3", "a", cola.ESPERANDO, "otra"),
        ("Sin tarea en el cambio", "", "suya", cola.PARADO, "otra"),
        ("La de su conversación", "SB-4", "a", cola.ESPERANDO, "otra"),
        ("Primera parte, aprobada", "SB-5", "a", cola.ESPERANDO, "otra"),
        ("Segunda parte, ya dentro", "SB-5", "a", cola.DENTRO, "otra"),
        ("Lista", "SB-6", "a", cola.ESPERANDO, "otra"),
        ("Encima, devuelta", "SB-6", "a", cola.DEVUELTO, "otra"),
    ]
    for i, (titulo, tarea, autor, estado, revisor) in enumerate(filas):
        c._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, tarea, estado, revisor, at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            *("demo", f"{i:040d}", autor, titulo, tarea, estado, revisor, "2030-05-10T08:00:00Z"),
        )
    assert [(x["titulo"], x["estacion"], x["rehecho"]) for x in c.vias("demo")] == [
        ("Con otro título", "vivo", 1),
        ("Mismo título", "lista", 0),
        ("Mismo título", "lista", 0),
        ("La de su conversación", "lista", 1),
        # Lo aprobado sigue en fila aunque otro commit de su tarea ya esté dentro o devuelto.
        ("Primera parte, aprobada", "lista", 0),
        ("Segunda parte, ya dentro", "vivo", 1),
        ("Lista", "lista", 0),
    ]
