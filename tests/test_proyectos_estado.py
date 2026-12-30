"""«Avanza» o «Parado», lo que sale junto al Feed y cambiar un objetivo sin pisar otro cambio."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import CLAVE, USUARIO, WEB, RunnerFalso, config
from starlette.testclient import TestClient

from bandeja import objetivos_cambiar, objetivos_ext, objetivos_vista
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.extensiones import Registro
from bandeja.store import Foto, Store

AHORA = datetime(2026, 6, 16, 12, tzinfo=UTC)


def _hace(dias: float) -> str:
    return (AHORA - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _objetivo(store: Store, scope: str, puesto: float = 30, **extra: Any) -> None:
    log = [{"at": _hace(puesto), "by": "yo", "cambio": "creado (mes, activo)"}]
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

    r = objetivos_vista.como_van(store, proyectos, AHORA)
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
    assert objetivos_vista.como_van(store, {}, AHORA) == {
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
    r = objetivos_vista.como_van(store, proyectos, AHORA)
    assert r["resumen"] == ["p5", "p7", "p0"]
    assert [p["id"] for p in r["proyectos"]] == list(proyectos)  # la vista guarda su orden


def test_los_que_tienen_tokens_van_delante_de_un_parado_sin_ellos(tmp_path: Path) -> None:
    """Si el orden falla, los proyectos en los que se trabaja quedan debajo de los que no tienen nada."""
    store = Store(tmp_path / "t.db")
    proyectos = {f"p{i}": f"P{i}" for i in range(5)}
    for i, scope in enumerate(proyectos):
        _objetivo(store, scope)
        _tarea(store, f"T-{i}", scope, "done", doneAt=_hace(20 if i == 0 else 1))
    r = objetivos_vista.como_van(store, proyectos, AHORA, asignado={"p2": 30, "p4": 70, "p1": 0})
    assert [(p["id"], p["asignado"]) for p in r["proyectos"]] == [
        ("p4", 70),
        ("p2", 30),
        ("p0", 0),
        ("p1", 0),
        ("p3", 0),
    ]
    assert r["resumen"] == ["p4", "p2", "p0"] and r["hayParados"] is True


def test_cambiar_texto_y_fecha_no_pisa_un_cambio_a_la_vez(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si la versión no manda, guardar en el móvil borra sin aviso lo que se cambió en el PC; y si
    la lectura no va en otro hilo sobre una foto, el servidor no contesta a nadie mientras dura."""
    lecturas: list[tuple[bool, bool]] = []
    como_van = objetivos_vista.como_van

    def espia(store: Store, *args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            asyncio.get_running_loop()
            en_el_bucle = True
        except RuntimeError:
            en_el_bucle = False
        lecturas.append((en_el_bucle, isinstance(store, Foto)))
        return como_van(store, *args, **kwargs)

    monkeypatch.setattr(objetivos_vista, "como_van", espia)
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
    assert set(lecturas) == {(False, True)}


def _estado(store: Store, ahora: datetime = AHORA) -> dict[str, Any]:
    r = objetivos_vista.como_van(store, {"web": "Web"}, ahora)
    return dict(r["proyectos"][0])


def _cambiar(store: Store, dias: int, **cambios: Any) -> None:
    doc = store.get("goals", "g-web")
    objetivos_cambiar.cambiar(
        store,
        "g-web",
        cambios,
        by="yo",
        motivo="prueba",
        origen="persona",
        ahora=AHORA - timedelta(days=dias),
        if_version=doc["version"] if doc else None,
    )


def test_los_siete_dias_cuentan_desde_que_quedo_activo(tmp_path: Path) -> None:
    """Si se cuenta desde que se propuso, aceptarlo hoy ya lo pinta «Parado»; si la fecha se va
    con el historial recortado, uno parado hace semanas deja de avisar."""
    store = Store(tmp_path / "t.db")
    meta = {"scope": "web", "title": "Vender", "horizon": "mes"}
    _cambiar(store, 10, **meta, status="propuesto")
    _cambiar(store, 0, status="activo")
    assert _estado(store)["estado"] == "avanza"

    _cambiar(store, 0, status="abandonado")
    _cambiar(store, 20, status="activo")
    for n in range(35):  # el historial se queda en 30: la activación se cae de él
        _cambiar(store, 1, title=f"Vender {n}")
    assert _estado(store)["estado"] == "parado"

    # Uno de antes, sin `activeAt`: vale la entrada que lo activó; sin ninguna, no se dice nada.
    doc = store.get("goals", "g-web")
    assert doc is not None
    sin = {k: v for k, v in doc["data"].items() if k != "activeAt"}
    store.set("goals", "g-web", sin, doc["version"])
    assert _estado(store)["estado"] is None
    activado = {"at": _hace(9), "cambio": "status: 'propuesto' → 'activo'"}
    store.set("goals", "g-web", {**sin, "log": [activado]}, doc["version"] + 1)
    assert _estado(store)["estado"] == "parado"


def test_cuando_se_cerro_una_tarea(tmp_path: Path) -> None:
    """Si colgar hoy una tarea vieja cuenta como avance, o un `doneOn` cuenta desde medianoche,
    el estado miente."""
    store = Store(tmp_path / "t.db")
    _objetivo(store, "web")
    hoy = {"at": _hace(0), "by": "yo", "summary": "Objetivo cambiado"}
    _tarea(store, "Vieja", "web", "done", updatedAt=_hace(20), lastAction=hoy)
    assert (_estado(store)["estado"], _estado(store)["ultimo"]) == ("parado", "Vieja")
    # Hace 7 días y medio desde la medianoche de ese día, 6 y medio desde que acabó.
    dia = (AHORA - timedelta(days=7)).date().isoformat()
    _tarea(store, "con-dia", "web", "done", doneOn=dia)
    assert _estado(store)["estado"] == "avanza"


def test_cada_pregunta_dice_donde_se_contesta(tmp_path: Path) -> None:
    """Si una pospuesta, o la de una tarea que no está en el Feed, lleva al Feed, no hay nada."""
    store = Store(tmp_path / "t.db")
    _objetivo(store, "web")
    q = {"text": "¿Sigo?", "to": "yo"}
    _tarea(store, "abierta", "web", "blocked-question", question=q)
    manana = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _tarea(store, "pospuesta", "web", "blocked-question", question=q, snoozeUntil=manana)
    _tarea(store, "lista", "web", "frontier", question=q)
    _tarea(store, "fallida", "web", "failed", question=q)
    p = _estado(store, datetime.now(UTC))
    assert p["estado"] == "parado"
    assert {e["tarea"]: (e["donde"], e["tarde"]) for e in p["esperan"]} == {
        "abierta": ("feed", False),
        "pospuesta": ("tarea", True),
        "lista": ("tarea", False),
        "fallida": ("tarea", False),
    }
    # El Feed pone delante las cartas que lo tienen parado, no las que la persona dejó para luego.
    assert sorted(p["paran"]) == sorted(e["clave"] for e in p["esperan"] if not e["tarde"])
    assert len(p["paran"]) == 3
    _tarea(store, "marcha", "web", "running", lane={"beatAt": _hace(0)})
    assert _estado(store, AHORA)["paran"] == []  # con algo en marcha no lo para nada


def test_reactivarlo_hoy_vuelve_a_contar(tmp_path: Path) -> None:
    """Si manda lo último terminado aunque sea viejo, un objetivo aceptado o reactivado hoy nace
    «Parado»."""
    store = Store(tmp_path / "t.db")
    _cambiar(store, 30, scope="web", title="Vender", horizon="mes", status="activo")
    _tarea(store, "Vieja", "web", "done", doneAt=_hace(20))
    assert _estado(store)["estado"] == "parado"
    _cambiar(store, 0, status="abandonado")
    _cambiar(store, 0, status="activo")
    assert _estado(store)["estado"] == "avanza"


def test_escribir_el_estado_por_primera_vez_no_es_activarlo(tmp_path: Path) -> None:
    """Si `None → activo` cuenta como activación, un objetivo de siempre parece puesto hoy."""
    store = Store(tmp_path / "t.db")
    store.set("goals", "g-web", {"scope": "web", "title": "Vender", "horizon": "mes"}, None)
    _cambiar(store, 0, status="activo")
    assert _estado(store)["estado"] is None
