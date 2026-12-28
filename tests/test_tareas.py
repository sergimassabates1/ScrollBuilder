"""La regla «lista»: cuándo la IA puede arrancar una tarea, con las reglas de serie y con las
propias de una instalación."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from bandeja.tareas import Reglas, Textos, motivo_no_lista

AHORA = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def _hace(**kw: float) -> str:
    return (AHORA - timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%SZ")


VIEJA = _hace(days=4)


def _tarea(**datos: Any) -> dict[str, Any]:
    base = {
        "id": "T-1",
        "scope": "web",
        "owner": "web-tech",
        "status": "frontier",
        "createdAt": VIEJA,
        "updatedAt": VIEJA,
    }
    return {**base, **datos}


@dataclass
class Tablero:
    tasks: dict[str, dict[str, Any]] = field(default_factory=dict)
    esperando: set[str] = field(default_factory=set)
    pausadas: set[str] = field(default_factory=set)
    visuales_abiertos: dict[str, str] = field(default_factory=dict)


def _motivo(
    tarea: dict[str, Any], *otras: dict[str, Any], reglas: Reglas[Tablero] | None = None, **t: Any
) -> str | None:
    tablero = Tablero(tasks={x["id"]: x for x in (tarea, *otras)}, **t)
    return motivo_no_lista(tarea, tablero, AHORA, AHORA.date(), reglas)


def _accion(by: str, **hace: float) -> dict[str, Any]:
    return {"updatedAt": _hace(**hace), "lastAction": {"at": _hace(**hace), "by": by}}


@pytest.mark.parametrize(
    ("datos", "tablero", "motivo"),
    [
        ({}, {}, None),
        ({}, {"esperando": {"T-1"}}, "espera tu respuesta"),
        ({}, {"pausadas": {"T-1"}}, "pausada"),
        ({"question": {"to": "yo"}}, {}, "espera tu respuesta"),
        ({}, {"visuales_abiertos": {"T-1": "2026-12-23T13:00:00Z"}}, "espera visual"),
        ({}, {"visuales_abiertos": {"T-1": "2026-12-23T11:00:00Z"}}, None),
        ({"status": "pending"}, {}, "pending sin bloqueo"),
        ({"status": "done"}, {}, "estado done"),
        ({"status": "todo"}, {}, None),
        ({"blockedBy": ["NO-EXISTE"]}, {}, "bloqueada por otra tarea"),
        ({"owner": "yo"}, {}, "es tuya"),
        ({"later": True}, {}, "later (aparcada)"),
        ({"lane": {"beatAt": _hace(hours=1)}}, {}, "lane vivo"),
        (_accion("otra-sesion", hours=2), {}, "actividad ajena reciente"),
        (_accion("otra-sesion", hours=25), {}, None),
        ({"start": "2026-12-24"}, {}, "empieza más tarde"),
    ],
)
def test_motivo_de_cada_caso(
    datos: dict[str, Any], tablero: dict[str, Any], motivo: str | None
) -> None:
    """Si falla, la IA arranca una tarea que no debe o deja parada una que está lista."""
    assert _motivo(_tarea(**datos), **tablero) == motivo


def test_lo_que_depende_de_otras_tareas() -> None:
    """Si falla, se arranca antes de tiempo, se pisa una épica en marcha o un recordatorio frena
    a la IA."""
    bloqueo = _tarea(blockedBy=["T-2"])
    assert _motivo(bloqueo, _tarea(id="T-2")) == "bloqueada por otra tarea"
    assert _motivo(bloqueo, _tarea(id="T-2", status="done")) is None
    assert _motivo(bloqueo, _tarea(id="T-2", owner="yo", kind="recordatorio")) is None
    epica = _tarea(kind="plan-epic")
    assert _motivo(epica, _tarea(id="T-2", epic="T-1")) == "plan-epic con hijas"
    hija = _tarea(epic="T-2")
    padre = _tarea(id="T-2", status="running", **_accion("otra-sesion", hours=2))
    assert _motivo(hija, padre) == "epic en marcha"


def test_los_dos_vetos_van_antes_y_despues_de_later() -> None:
    """Si falla, una tarea vetada dice «aparcada» sin decir el veto, o el veto de después tapa
    que ya estaba aparcada."""
    antes: Reglas[Tablero] = Reglas(veto_antes=lambda task, t: "antes")
    despues: Reglas[Tablero] = Reglas(veto_despues=lambda task, t: "después")
    ambos: Reglas[Tablero] = Reglas(veto_antes=antes.veto_antes, veto_despues=despues.veto_despues)
    assert _motivo(_tarea(later=True), reglas=ambos) == "antes"
    assert _motivo(_tarea(later=True), reglas=despues) == "later (aparcada)"
    assert _motivo(_tarea(lane={"beatAt": _hace(hours=1)}), reglas=despues) == "después"
    assert _motivo(_tarea(owner="yo"), reglas=ambos) == "es tuya"


def test_quien_no_cuenta_como_trabajando_la_tarea() -> None:
    """Si falla, lo que escriben el usuario o el propio código deja la tarea parada un día, o una
    instalación no puede añadir los suyos."""
    for quien in ("yo", "orquestador", "planificador"):
        assert _motivo(_tarea(**_accion(quien, hours=2))) is None
    propia = _tarea(**_accion("web-jefe", hours=2))
    assert _motivo(propia) == "actividad ajena reciente"
    reglas: Reglas[Tablero] = Reglas(neutrales=lambda scope: (f"{scope}-jefe",))
    assert _motivo(propia, reglas=reglas) is None
    textos: Reglas[Tablero] = Reglas(textos=Textos(tuya="es de Ana"))
    assert _motivo(_tarea(owner="yo"), reglas=textos) == "es de Ana"


@pytest.mark.parametrize(
    ("quien", "motivo"),
    [
        ("web-cos", None),
        ("web-revisor", None),
        ("web-revisor-2", None),
        ("web-evaluador", None),
        ("web-cto", "actividad ajena reciente"),
        ("otra-cos", "actividad ajena reciente"),
        ("cos", "actividad ajena reciente"),
    ],
)
def test_la_nota_de_quien_coordina_o_revisa(quien: str, motivo: str | None) -> None:
    """Si falla, una nota del coordinador o del revisor retrasa la tarea un día, o la de otro rol
    deja arrancar encima de quien la trabaja."""
    nota = _accion(quien, hours=2)
    assert _motivo(_tarea(**nota)) == motivo
    epic = _tarea(id="e", status="running", **nota)
    assert _motivo(_tarea(epic="e"), epic) == (motivo and "epic en marcha")


@pytest.mark.parametrize(("minutos", "motivo"), [(29, "actividad ajena reciente"), (31, None)])
def test_tarea_recien_creada_desde_el_chat(minutos: int, motivo: str | None) -> None:
    """Si falla, lo que se crea en un chat se arranca antes de que acabe de escribirse o espera
    24 h."""
    at = _hace(minutes=minutos)
    nueva = _tarea(createdAt=at, **_accion("claude", minutes=minutos))
    assert _motivo(nueva) == motivo


def _soltada(hace: int, escrita: int | None = None, **datos: Any) -> dict[str, Any]:
    """Tarea que alguien soltó a `frontier` hace `hace` minutos (y volvió a escribir en ella hace
    `escrita`)."""
    base = {
        "timeline": [
            {"at": _hace(days=2), "status": "running"},
            {"at": _hace(minutes=hace), "status": "frontier"},
        ],
        **_accion("claude", minutes=hace if escrita is None else escrita),
    }
    return _tarea(**{**base, **datos})


@pytest.mark.parametrize(
    ("tarea", "motivo"),
    [
        (_soltada(31), None),
        (_soltada(29), "actividad ajena reciente"),
        # Lo que se tarda en escribir el estado y la acción (hasta 5 min) sigue siendo soltar.
        (_soltada(40, escrita=35), None),
        # Escribir más tarde ya es trabajar en ella: 24 h.
        (_soltada(40, escrita=34), "actividad ajena reciente"),
        # El último movimiento no fue hacia `frontier`: no la soltó nadie.
        (
            _soltada(40, timeline=[{"at": _hace(minutes=40), "status": "running"}]),
            "actividad ajena reciente",
        ),
        # Una fecha futura no es un traspaso, y cuenta como actividad reciente.
        (_soltada(-60), "actividad ajena reciente"),
    ],
    ids=["soltada", "recién soltada", "holgura", "tocada después", "no soltada", "futura"],
)
def test_tarea_soltada_a_frontier(tarea: dict[str, Any], motivo: str | None) -> None:
    """Si falla, lo que alguien suelta se queda parado un día, o se arranca encima de quien sigue
    escribiendo en ella."""
    assert _motivo(tarea) == motivo


@pytest.mark.parametrize(("horas", "motivo"), [(23.9, "lane vivo"), (24, None)])
def test_el_latido_vale_24_horas(horas: float, motivo: str | None) -> None:
    """Si falla, una tarea cuyo run murió no se retoma nunca, o se pisa una que aún late."""
    assert _motivo(_tarea(lane={"beatAt": _hace(hours=horas)})) == motivo


def test_de_quien_cuelga_de_una_epica() -> None:
    """Si falla, se arranca una épica que ya está partida en hijas, o sus hijas quedan paradas
    por una épica que nadie trabaja."""
    epica = _tarea(kind="plan-epic")
    assert _motivo(epica) is None
    assert _motivo(epica, _tarea(id="T-2", **{"from": "T-1"})) == "plan-epic con hijas"
    assert _motivo(epica, _tarea(id="T-2", epic="T-9", **{"from": "T-1"})) is None
    hija = _tarea(epic="T-2")
    for padre in (
        _tarea(id="T-2", status="running", **_accion("orquestador", hours=2)),
        _tarea(id="T-2", status="running", **_accion("otra-sesion", hours=25)),
        _tarea(id="T-2", status="frontier", **_accion("otra-sesion", hours=2)),
    ):
        assert _motivo(hija, padre) is None
