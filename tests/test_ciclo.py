"""El ciclo de una tarea que arranca sola: reclamar, abrir su sesión y devolverla, con las reglas
de serie y sobre un tablero temporal."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bandeja import ciclo
from bandeja.store import Store, VersionConflict, Write
from bandeja.tareas import motivo_no_lista

AHORA = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
AT = "2026-12-23T12:00:00Z"


def _hace(**kw: float) -> str:
    return (AHORA - timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%SZ")


VIEJA = _hace(days=4)


class Runner:
    """Como `bandeja.runner.Runner`: la sesión queda en el almacén."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str:
        datos = {"scope": scope, "title": title, "task": task_id, "owner": owner, "model": model}
        self.store.set("sessions", "s-1", datos, None)
        return "s-1"

    async def start(self, session_id: str, prompt: str, display: str | None = None) -> str:
        return "r-1"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _tarea(store: Store, tid: str = "T-1", **datos: Any) -> None:
    base = {
        "id": tid,
        "scope": "web",
        "title": "Medir",
        "owner": "web-tech",
        "status": "frontier",
        "createdAt": VIEJA,
        "updatedAt": VIEJA,
    }
    store.set("tasks", tid, {**base, **datos}, None)


def _datos(store: Store, coll: str, id_: str) -> dict[str, Any]:
    doc = store.get(coll, id_)
    assert doc is not None
    return dict(doc["data"])


def _lista(store: Store, tid: str = "T-1") -> str | None:
    """El motivo por el que la tarea no está lista para arrancar, o None."""
    tasks = {d["id"]: d["data"] for d in store.list("tasks")}
    tablero = SimpleNamespace(tasks=tasks, esperando=(), pausadas=(), visuales_abiertos={})
    return motivo_no_lista(tasks[tid], tablero, AHORA, AHORA.date())


def _arrancada(
    store: Store,
    run: dict[str, Any] | None,
    *,
    sola: bool = True,
    lane: dict[str, Any] | None = None,
    **datos: Any,
) -> None:
    """`T-1` en marcha con la sesión `s-1` (automática o abierta a mano) y su último run."""
    nota = ciclo.Textos().nota
    propio = {"session" if sola else "bandejaSession": "s-1", "note": nota, "beatAt": VIEJA}
    _tarea(store, status="running", lane=propio if lane is None else lane, **datos)
    sesion = {"task": "T-1", "createdAt": VIEJA, **({"launcher": True} if sola else {})}
    store.set("sessions", "s-1", sesion, None)
    if run is not None:
        store.set("runs", "r-1", {"session": "s-1", "createdAt": VIEJA, **run}, None)


def test_reclamar_y_abrir_su_sesion(store: Store) -> None:
    """Si falla, dos pasadas reclaman la misma tarea, o la que arranca no queda enlazada a su
    conversación y se da por perdida."""
    _tarea(store)
    leida = store.get("tasks", "T-1")
    assert leida is not None
    assert ciclo.reclamar(store, "T-1", leida, AT, "web-tech") is None
    otra = ciclo.reclamar(store, "T-1", leida, AT, "web-tech")
    assert otra == "conflicto de versión al reclamar"
    sid = ciclo.abrir_sesion(
        store,
        Runner(store),
        "T-1",
        scope="web",
        titulo="T-1 · Medir",
        owner="web-tech",
        modelo="sonnet",
        tipo="tareas",
    )
    tarea = _datos(store, "tasks", "T-1")
    assert (tarea["status"], tarea["startedAt"]) == ("running", AT)
    assert (tarea["lane"]["session"], tarea["lane"]["beatAt"]) == (sid, AT)
    assert sid in ciclo.sesiones_de_trabajo(store)
    assert _lista(store) == "estado running"


def test_si_el_run_no_arranca_la_tarea_vuelve_como_estaba(store: Store) -> None:
    """Si falla, un run que no arranca deja la tarea en marcha sin nadie, o le pisa cuándo se
    empezó y quién la tocó, y no vuelve a arrancar en 24 h."""
    accion = {"at": VIEJA, "by": "ana", "summary": "Creada"}
    _tarea(store, lastAction=accion, startedAt=VIEJA)
    antes = _datos(store, "tasks", "T-1")
    leida = store.get("tasks", "T-1")
    assert leida is not None
    ciclo.reclamar(store, "T-1", leida, AT, "web-tech")
    assert _datos(store, "tasks", "T-1")["startedAt"] == VIEJA
    ciclo.deshacer_reclamo(store, "T-1", antes, AT)
    despues = _datos(store, "tasks", "T-1")
    assert [e["status"] for e in despues.pop("timeline")] == ["running", "frontier"]
    assert despues == antes
    assert _lista(store) is None


@pytest.mark.parametrize(
    ("run", "datos", "vuelve"),
    [
        ({"status": "done"}, {}, True),
        ({"status": "failed"}, {}, True),
        ({"status": "running"}, {}, False),
        ({"status": "stopped", "endedAt": _hace(minutes=59)}, {}, False),
        ({"status": "stopped", "endedAt": _hace(minutes=60)}, {}, True),
        ({"status": "done"}, {"lane": {"session": "s-1", "entregada": VIEJA}}, False),
        ({"status": "done"}, {"lane": {"session": "s-otra"}}, False),
    ],
    ids=["acabó", "falló", "corriendo", "recién parado", "parado", "entregada", "de otra sesión"],
)
def test_run_automatico_sin_entrega(
    store: Store, run: dict[str, Any], datos: dict[str, Any], vuelve: bool
) -> None:
    """Si falla, una tarea sin entregar se queda en marcha para siempre, o se devuelve una que
    aún se trabaja o ya se entregó."""
    _arrancada(store, run, **datos)
    hecho = ciclo.devolver_sin_entrega(store, AHORA)
    assert hecho == ([ciclo.Devolucion("web", "T-1")] if vuelve else [])
    assert _datos(store, "tasks", "T-1")["status"] == ("frontier" if vuelve else "running")
    if vuelve:  # quien la devuelve es neutral: puede arrancar otra vez ya
        assert _lista(store) is None


def test_si_espera_al_usuario_no_se_devuelve(store: Store) -> None:
    """Si falla, se rehace el trabajo mientras la conversación espera una respuesta, o no se
    avisa para que libere lo que tenía tomado."""
    _arrancada(
        store,
        {"status": "done", "steps": [{"id": "p", "type": "tool", "pregunta": {"text": "¿?"}}]},
    )
    sesion = store.get("sessions", "s-1")
    assert sesion is not None
    pendiente = {"preguntaPendiente": {"run": "r-1", "tool": "p"}}
    store.update("sessions", "s-1", pendiente, sesion["version"])
    avisos: list[str] = []
    reglas = ciclo.Reglas(al_esperar=lambda s, tid, at: avisos.append(tid))
    assert ciclo.devolver_sin_entrega(store, AHORA, reglas=reglas) == []
    assert avisos == ["T-1"]
    assert _datos(store, "tasks", "T-1")["status"] == "running"


@pytest.mark.parametrize(
    ("run", "datos", "vuelve"),
    [
        ({"status": "failed", "endedAt": _hace(minutes=10)}, {}, True),
        ({"status": "done", "endedAt": VIEJA, "reanudar": True}, {}, True),
        ({"status": "failed", "endedAt": _hace(minutes=9)}, {}, False),
        ({"status": "done", "endedAt": VIEJA}, {}, False),
        ({"status": "stopped", "endedAt": VIEJA}, {}, False),
        ({"status": "running"}, {}, False),
        ({"status": "failed", "endedAt": VIEJA}, {"labels": ["fijo"]}, False),
    ],
    ids=["falló", "cortado", "en la gracia", "turno limpio", "parado", "corriendo", "servicio"],
)
def test_sesion_abierta_a_mano_que_se_corta(
    store: Store, run: dict[str, Any], datos: dict[str, Any], vuelve: bool
) -> None:
    """Si falla, una conversación que murió deja su tarea parada un día, o se le quita la tarea a
    una que solo terminó su turno."""
    _arrancada(store, run, sola=False, **datos)
    reglas = ciclo.Reglas(es_servicio=lambda t: "fijo" in (t.get("labels") or []))
    arranque = AHORA - timedelta(days=30)
    hecho = ciclo.devolver_huerfanas(store, AHORA, arranque, reglas=reglas)
    assert bool(hecho) is vuelve
    tarea = _datos(store, "tasks", "T-1")
    assert tarea["status"] == ("frontier" if vuelve else "running")
    assert ("deliverable" in tarea) is vuelve


def test_la_cortada_con_su_cambio_ya_en_main_no_vuelve_a_la_cola(store: Store) -> None:
    """Si falla, se rehace desde cero un trabajo que ya está publicado y solo falta revisar."""
    git = {"fase": "integrado", "directos": [{"repo": "ana/demo", "sha": "a" * 40, "at": VIEJA}]}
    _arrancada(store, {"status": "failed", "endedAt": VIEJA}, sola=False, git=git)
    assert ciclo.devolver_huerfanas(store, AHORA, AHORA - timedelta(days=30)) == []


def test_no_se_devuelve_si_otra_conversacion_de_su_lane_sigue(store: Store) -> None:
    """Si falla, se le borra el `lane` a quien está trabajando y se lanza otra encima."""
    lane = {"bandejaSession": "s-1", "session": "s-2", "beatAt": VIEJA}
    _arrancada(store, {"status": "failed", "endedAt": VIEJA}, sola=False, lane=lane)
    store.set("sessions", "s-2", {}, None)
    store.set("runs", "r-2", {"session": "s-2", "status": "running"}, None)
    assert ciclo.devolver_huerfanas(store, AHORA, AHORA - timedelta(days=30)) == []
    store.update("runs", "r-2", {"status": "done"}, 1)
    assert ciclo.devolver_huerfanas(store, AHORA, AHORA - timedelta(days=30))


def test_la_gracia_cuenta_desde_el_arranque(store: Store) -> None:
    """Si falla, tras reiniciar se dan por perdidas las sesiones antes de que la app las
    reanude."""
    _arrancada(store, {"status": "failed", "endedAt": VIEJA}, sola=False)
    assert ciclo.devolver_huerfanas(store, AHORA, AHORA - timedelta(minutes=9)) == []


def test_el_parcial_no_borra_la_entrega_anterior(store: Store) -> None:
    """Si falla, al cortar un run se pierde lo que entregó el anterior."""
    viejas = [{"n": n} for n in range(5)]
    _arrancada(
        store, {"status": "running"}, oracle="pytest", deliverable={"n": 5}, deliverableLog=viejas
    )
    assert ciclo.soltar_con_parcial(store, "T-1", "s-1", AHORA, "sin cuota", ["x"])
    tarea = _datos(store, "tasks", "T-1")
    assert [d["n"] for d in tarea["deliverableLog"]] == [1, 2, 3, 4, 5]
    assert tarea["deliverable"]["verdict"] == "parcial"
    assert tarea["deliverable"]["check"]["oracle"] == "pytest"
    assert "sin cuota" in tarea["deliverable"]["done"][0]
    assert "lane" not in tarea


def test_un_intento_cortado_no_pierde_lo_dicho_al_rehacer(store: Store) -> None:
    dicho = {"accion": "rehacer", "entrega": VIEJA, "at": VIEJA, "comentario": "Más corto"}
    _arrancada(store, {"status": "running"}, veredicto=dicho)
    assert ciclo.soltar_con_parcial(store, "T-1", "s-1", AHORA, "sin cuota", ["x"])
    tarea = {**_datos(store, "tasks", "T-1"), "id": "T-1"}
    assert "Más corto" in ciclo.prompt_de(tarea)
    assert "Más corto" not in ciclo.prompt_de({**tarea, "deliverable": {"verdict": "completa"}})


def test_lo_que_se_suelta_va_en_la_misma_transaccion(store: Store) -> None:
    """Si falla, se libera un turno de una tarea que sigue en marcha porque otro la escribió."""
    _arrancada(store, {"status": "done"})
    store.set("turnos", "uno", {"de": "T-1"}, None)

    def soltar(s: Store, tid: str, at: str) -> list[Write]:
        doc = s.get("turnos", "uno")
        assert doc is not None
        return [
            {
                "op": "update",
                "collection": "turnos",
                "doc_id": "uno",
                "data": {"de": None},
                "if_version": doc["version"],
            }
        ]

    reglas = ciclo.Reglas(al_soltar=soltar)
    leida = store.get("tasks", "T-1")
    assert leida is not None
    with pytest.raises(VersionConflict):
        ciclo.escribir(
            store, "T-1", {"status": "frontier"}, leida["version"] - 1, AT, reglas=reglas
        )
    assert _datos(store, "turnos", "uno") == {"de": "T-1"}
    ciclo.devolver_sin_entrega(store, AHORA, reglas=reglas)
    assert _datos(store, "turnos", "uno") == {"de": None}


def test_en_marcha_cuenta_el_ultimo_run_de_cada_tarea(store: Store) -> None:
    """Si falla, el contador de tareas a la vez suma conversaciones sin tarea o runs ya
    acabados."""
    _arrancada(store, {"status": "running"})
    store.set("sessions", "s-charla", {}, None)
    store.set("runs", "r-charla", {"session": "s-charla", "status": "running"}, None)
    assert ciclo.en_marcha(store) == 1
    store.set("runs", "r-2", {"session": "s-1", "status": "done", "createdAt": AT}, None)
    assert ciclo.en_marcha(store) == 0


def test_la_instalacion_pone_sus_textos(store: Store) -> None:
    """Si falla, el tablero firma con un nombre que no es el de la instalación y la tarea devuelta
    cuenta como trabajada por otro."""
    reglas = ciclo.Reglas(textos=replace(ciclo.Textos(), por="orquestador", sin_entrega="Nada"))
    _arrancada(store, {"status": "done"})
    ciclo.devolver_sin_entrega(store, AHORA, reglas=reglas)
    assert _datos(store, "tasks", "T-1")["lastAction"] == {
        "at": AT,
        "by": "orquestador",
        "summary": "Nada",
    }


def test_el_encargo_dice_como_entregar() -> None:
    """Si falla, el agente no sabe qué hacer o cierra la tarea sin que nadie la revise."""
    tarea = {"id": "T-1", "title": "Medir", "desc": "Mide X", "prompt": "Hazlo"}
    encargo = ciclo.prompt_de(tarea, "Objetivo: Y")
    assert [x for x in ("T-1", "Mide X", "Hazlo", "Objetivo: Y") if x not in encargo] == []
    assert encargo.endswith(ciclo.Textos().cierre)
