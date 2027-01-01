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


def test_una_tarea_cerrada_no_deja_nada_por_revisar_ni_apartado(tmp_path: Path) -> None:
    """Si falla, «En directo» cuenta como pendiente un cambio viejo de una tarea ya cerrada."""
    store = Store(tmp_path / "t.db")
    cerradas = [(f"SB-{i}", "done") for i in (1, 3, 4, 5, 6)]
    for tid, status in [*cerradas, ("SB-2", "cancelled"), ("SB-7", "running")]:
        store.set("tasks", tid, {"scope": "demo", "status": status}, None)
    store.set("sessions", "suya", {"task": "SB-3"}, None)
    c = cola.Cola(config(tmp_path), store)
    filas = [
        # título, tarea, autor, estado, revisor
        ("Sin revisar, hecha", "SB-1", "a", cola.ESPERANDO, ""),
        ("Apartado, cancelada", "SB-2", "a", cola.PARADO, "otra"),
        ("Devuelto, de su conversación", "", "suya", cola.DEVUELTO, "otra"),
        ("Aprobado, hecha", "SB-4", "a", cola.ESPERANDO, "otra"),
        ("Probando, hecha", "SB-5", "a", cola.PUBLICANDO, "otra"),
        ("Dentro, hecha", "SB-6", "a", cola.DENTRO, "otra"),
        ("Sin revisar, abierta", "SB-7", "a", cola.ESPERANDO, ""),
        ("Apartado, sin ficha", "SB-9", "a", cola.PARADO, "otra"),
    ]
    for i, (titulo, tarea, autor, estado, revisor) in enumerate(filas):
        c._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, tarea, estado, revisor, at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            *("demo", f"{i:040d}", autor, titulo, tarea, estado, revisor, "2030-05-10T08:00:00Z"),
        )
    assert [(x["titulo"], x["estacion"]) for x in c.vias("demo")] == [
        ("Aprobado, hecha", "lista"),
        ("Probando, hecha", "probando"),
        ("Dentro, hecha", "vivo"),
        ("Sin revisar, abierta", "revision"),
        ("Apartado, sin ficha", "apartado"),
    ]


def test_lo_ya_cerrado_no_sale_y_lo_cambiado_espera_revision(tmp_path: Path) -> None:
    """Si falla, un cambio ya publicado por fuera sale como atascado para siempre."""
    c = cola.Cola(config(tmp_path), Store(tmp_path / "t.db"))
    motivos = [
        ("Fusionado por fuera", "no está abierto para fusionar"),
        ("Con algo nuevo", "hay un commit posterior a la revisión"),
        ("Rechazado", "falta la prueba"),
    ]
    for i, (titulo, motivo) in enumerate(motivos):
        c._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, estado, motivo, at) VALUES(?,?,?,?,?,?,?)",
            *("demo", f"{i:040d}", "a", titulo, cola.DEVUELTO, motivo, "2030-05-10T08:00:00Z"),
        )
    assert [(x["titulo"], x["estacion"]) for x in c.vias("demo")] == [
        ("Con algo nuevo", "revision"),
        ("Rechazado", "apartado"),
    ]


def test_el_turno_es_el_orden_en_que_los_coge_la_cola(tmp_path: Path) -> None:
    """Si falla, «En directo» dice que sale antes algo que la cola cogerá después."""
    store = Store(tmp_path / "t.db")
    store.set("tasks", "SB-9", {"scope": "demo", "arregla": "rama:main"}, None)
    c = cola.Cola(config(tmp_path), store)
    debajo = "lleva debajo un cambio devuelto: que otra conversación lo revise"
    filas = [
        # título, tarea, estado, revisor, solo, motivo
        ("Va solo", "", cola.ESPERANDO, "otra", 1, ""),
        ("Primero", "", cola.ESPERANDO, "otra", 0, ""),
        ("Sin revisar", "", cola.ESPERANDO, "", 0, ""),
        ("Sobre un devuelto", "", cola.ESPERANDO, "otra", 0, debajo),
        ("Arreglo de main", "SB-9", cola.ESPERANDO, "otra", 0, ""),
    ]
    for i, (titulo, tarea, estado, revisor, solo, motivo) in enumerate(filas):
        c._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, tarea, estado, revisor, solo, motivo, at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            *("demo", f"{i:040d}", "a", titulo, tarea, estado, revisor, solo, motivo),
            "2030-05-10T08:00:00Z",
        )

    def turnos() -> dict[str, int]:
        return {x["titulo"]: x["turno"] for x in c.vias("demo")}

    sin_turno = {"Sin revisar": 0, "Sobre un devuelto": 0}
    assert turnos() == {"Primero": 1, "Arreglo de main": 2, "Va solo": 3, **sin_turno}
    c.poner("demo", encendida=True)
    c._hacer("UPDATE proyectos SET aviso='main ya falla' WHERE pid='demo'")
    assert turnos() == {"Arreglo de main": 1, "Primero": 2, "Va solo": 3, **sin_turno}
