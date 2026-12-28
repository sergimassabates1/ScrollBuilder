"""«Avanza» o «Parado», lo que sale junto al Feed y cambiar un objetivo sin pisar otro cambio."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from navegador import CLAVE, USUARIO, WEB, RunnerFalso, config
from starlette.testclient import TestClient

from bandeja import objetivos_ext, proyectos_estado
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.extensiones import Registro
from bandeja.store import Store

AHORA = datetime(2026, 6, 16, 12, tzinfo=UTC)


def _hace(dias: float) -> str:
    return (AHORA - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _objetivo(store: Store, scope: str, puesto: float = 30, **extra: Any) -> None:
    log = [{"at": _hace(puesto), "by": "yo", "cambio": "creado"}]
    meta = {"scope": scope, "title": f"Meta de {scope}", "horizon": "mes", "log": log}
    store.set("goals", f"g-{scope}", {**meta, **extra}, None)


def _tarea(store: Store, tid: str, scope: str, status: str, **extra: Any) -> None:
    base = {"title": tid, "scope": scope, "status": status, "goal": f"g-{scope}"}
    store.set("tasks", tid, {**base, **extra}, None)


def _pregunta(store: Store, scope: str) -> None:
    pregunta = {"text": "¿Abro las reservas?", "to": "yo"}
    _tarea(store, f"q-{scope}", scope, "blocked-question", question=pregunta)


def test_parado_solo_cuando_nada_se_mueve(tmp_path: Path) -> None:
    """Si la regla falla, un proyecto que avanza sale «Parado» (aviso falso) o uno atascado no avisa."""
    store = Store(tmp_path / "t.db")
    con_meta = ("ayer", "viejo", "marcha", "pregunta", "nuevo", "olvidado")
    for scope in con_meta:
        _objetivo(store, scope, puesto=0 if scope == "nuevo" else 30)
    _tarea(store, "T-1", "ayer", "done", doneAt=_hace(1))
    _tarea(store, "T-2", "viejo", "done", doneAt=_hace(8))
    _tarea(store, "T-3", "marcha", "done", doneAt=_hace(8))
    _tarea(store, "T-4", "marcha", "running", lane={"beatAt": _hace(0.01)})
    _tarea(store, "T-5", "pregunta", "done", doneAt=_hace(1))
    _pregunta(store, "pregunta")
    proyectos = {s: s.title() for s in (*con_meta, "sin")}

    r = proyectos_estado.resumen(store, proyectos, AHORA)
    estados = {p["id"]: p["estado"] for p in r["proyectos"]}
    assert estados == {
        "ayer": "avanza",
        "viejo": "parado",
        "marcha": "avanza",
        "pregunta": "parado",
        "nuevo": "avanza",
        "olvidado": "parado",
        "sin": None,
    }
    assert r["hayParados"] is True
    assert proyectos_estado.resumen(store, {}, AHORA) == {
        "proyectos": [],
        "resumen": [],
        "hayParados": False,
    }


def test_de_ocho_proyectos_salen_tres_con_los_parados_delante(tmp_path: Path) -> None:
    """Si el orden falla, el proyecto parado se queda fuera de las tres líneas y nadie lo ve."""
    store = Store(tmp_path / "t.db")
    proyectos = {f"p{i}": f"P{i}" for i in range(8)}
    for i, scope in enumerate(proyectos):
        _objetivo(store, scope)
        _tarea(store, f"T-{i}", scope, "done", doneAt=_hace(20 if i in (5, 7) else 1))
    r = proyectos_estado.resumen(store, proyectos, AHORA)
    assert r["resumen"] == ["p5", "p7", "p0"]
    assert [p["id"] for p in r["proyectos"]] == list(proyectos)  # la vista guarda su orden


def test_cambiar_texto_y_fecha_no_pisa_un_cambio_a_la_vez(tmp_path: Path) -> None:
    """Si la versión no manda, guardar en el móvil borra sin aviso lo que se cambió en el PC."""
    crear_usuario(tmp_path / "auth.json", USUARIO, CLAVE)
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path).model_copy(update={"extensiones": ["bandeja.objetivos_ext:extension"]})
    app = crear_app(
        store,
        RunnerFalso(store),  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=WEB,
        usuario=USUARIO,
        registro=Registro([objetivos_ext.extension(cfg)]),
    )
    c = TestClient(app, base_url="https://127.0.0.1")
    csrf = c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).json()["csrf"]
    c.headers["x-csrf"] = csrf
    nuevo = {"scope": "demo", "title": "Vender 10 cajas", "horizon": "mes", "due": "2030-01-31"}
    assert c.post("/api/arbol", json=nuevo).status_code == 200

    def leer() -> dict[str, Any]:
        r = c.get("/api/proyectos-estado")
        assert r.status_code == 200, (r.status_code, r.text)
        return dict(r.json()["proyectos"][0]["objetivo"])

    antes = leer()
    ruta = f"/api/arbol/{antes['id']}"
    mio = {"if_version": antes["version"], "title": "Vender 20 cajas", "due": "2030-02-28"}
    assert c.patch(ruta, json=mio).status_code == 200
    tarde = {"if_version": antes["version"], "title": "Otra cosa", "due": None}
    assert c.patch(ruta, json=tarde).status_code == 409
    despues = leer()
    assert (despues["titulo"], despues["due"]) == ("Vender 20 cajas", "2030-02-28")
    mala = {"if_version": despues["version"], "due": "2030-02-31"}
    assert c.patch(ruta, json=mala).status_code == 400
    sin_fecha = {"if_version": despues["version"], "due": None}
    assert c.patch(ruta, json=sin_fecha).status_code == 200
    assert leer()["due"] is None
