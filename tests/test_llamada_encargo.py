"""Encargar por voz: la tarea del encargo, su conversación y los segundos
de llamada, con un store de mentira y un runner falso, sin nada fuera del paquete."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja.llamada import encargo
from bandeja.llamada.ganchos import FUENTE_VOZ_POR_DEFECTO
from bandeja.store import Store

AHORA = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
CUERPO = {
    "llamada": "ll-1",
    "proyecto": "proy-a",
    "encargo": "Prepara el informe de precios",
    "texto": "Encargo por voz (llamada): Prepara el informe de precios",
    "persona": "cto",
    "brief_s": 42,
}


class Runner:
    """Lo justo de un runner: abre una conversación y la arranca con el texto."""

    def __init__(self, store: Store, falla: bool = False) -> None:
        self.store, self.falla, self.mensajes = store, falla, []  # type: ignore[var-annotated]

    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str:
        self.store.set("sessions", "s-1", {"scope": scope, "title": title, "task": task_id}, None)
        return "s-1"

    async def start(
        self, session_id: str, prompt: str, display: str | None = None, **_: Any
    ) -> str:
        if self.falla:
            raise RuntimeError("sin agente")
        self.mensajes.append(prompt)
        self.store.set("runs", "r-1", {"session": session_id, "status": "queued"}, None)
        return "r-1"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _crear(store: Store, runner: Runner, **extra: Any) -> dict[str, Any]:
    return asyncio.run(
        encargo.crear_encargo(
            store,
            runner,
            {**CUERPO, **extra.pop("cuerpo", {})},
            scopes={"proy-a": object()},
            owner_de=lambda scope: f"{scope}-cos",
            nota="",
            ahora=AHORA,
            **extra,
        )
    )


def test_el_encargo_crea_la_tarea_neutra_su_conversacion_y_el_brief(store: Store) -> None:
    runner = Runner(store)
    r = _crear(store, runner)
    t = store.get("tasks", r["tarea"])["data"]  # type: ignore[index]
    assert r["tarea"] == "VOZ-1" and t["source"] == FUENTE_VOZ_POR_DEFECTO == "usuario:voz"
    assert t["owner"] == "proy-a-cto" and t["status"] == "running" and t["scope"] == "proy-a"
    assert "llamada:ll-1" in t["labels"] and t["timeline"][0]["status"] == "running"
    assert t["desc"].endswith("dice qué es y dónde verlo.")  # sin texto de ninguna extensión
    assert r["session"]["data"]["task"] == "VOZ-1" and r["run"] is not None
    assert "informe de precios" in runner.mensajes[0]
    (tramo,) = store.get(encargo.COLECCION_VOZ, "VOZ-1")["data"]["tramos"]  # type: ignore[index]
    assert (tramo["s"], tramo["llamada"], tramo["brief"]) == (42, "ll-1", True)


def test_el_encargo_escribe_con_una_conexion_abierta(store: Store, tmp_path: Path) -> None:
    """Sin `store.seguidas()`, cada escritura vuelca el WAL al cerrar y el encargo tarda el triple
    con el disco ocupado: al lanzar al agente, lo escrito antes tiene que seguir en el WAL."""
    wal = tmp_path / "t.db-wal"
    habia: list[bool] = []

    class Mirando(Runner):
        async def start(self, *a: Any, **k: Any) -> str:
            habia.append(wal.exists())
            return await super().start(*a, **k)

    _crear(store, Mirando(store))
    assert habia == [True]


def test_una_extension_pone_su_fuente_y_su_texto_de_cierre(store: Store) -> None:
    r = _crear(store, Runner(store), fuente="ana:voz", cierre=" Avisa cuando acabes.")
    t = store.get("tasks", r["tarea"])["data"]  # type: ignore[index]
    assert t["source"] == "ana:voz" and t["desc"].endswith("dónde verlo. Avisa cuando acabes.")


def test_el_numero_de_la_tarea_sigue_al_prefijo_del_proyecto(store: Store) -> None:
    store.set("scopes", "proy-a", {"prefix": "PRA"}, None)
    store.set("tasks", "PRA-7", {"scope": "proy-a", "title": "Otra"}, None)
    assert (_crear(store, Runner(store)))["tarea"] == "PRA-8"


def test_un_proyecto_desconocido_o_sin_encargo_no_crea_nada(store: Store) -> None:
    with pytest.raises(encargo.SinProyecto):
        _crear(store, Runner(store), cuerpo={"proyecto": "otro"})
    with pytest.raises(ValueError, match="falta el encargo"):
        _crear(store, Runner(store), cuerpo={"encargo": "  ", "texto": ""})
    assert store.list("tasks") == []


def test_si_no_se_puede_lanzar_al_agente_la_tarea_se_cancela_y_no_queda_huerfana(
    store: Store,
) -> None:
    with pytest.raises(RuntimeError, match="sin agente"):
        _crear(store, Runner(store, falla=True))
    t = store.get("tasks", "VOZ-1")["data"]  # type: ignore[index]
    assert t["status"] == "cancelled" and t["timeline"][-1]["status"] == "cancelled"


def test_los_segundos_hablando_de_un_encargo_se_suman_con_tope_y_solo_si_es_suyo(
    store: Store,
) -> None:
    r = _crear(store, Runner(store))
    sesion = r["session"]["id"]
    hecho = encargo.anotar_en_sesion(store, sesion, "ll-2", 30, AHORA)
    assert hecho == {"tarea": "VOZ-1", "segundos": 30}
    encargo.anotar_en_sesion(store, sesion, "ll-2", 10**9, AHORA)  # tope de 15 min por tramo
    tramos = store.get(encargo.COLECCION_VOZ, "VOZ-1")["data"]["tramos"]  # type: ignore[index]
    assert [x["s"] for x in tramos] == [42, 30, encargo.TOPE_VOZ_S]
    # Una conversación que no es de un encargo (o con otra fuente) no suma nada.
    store.set("sessions", "s-2", {"scope": "proy-a", "title": "Charla"}, None)
    assert encargo.anotar_en_sesion(store, "s-2", "ll-2", 30, AHORA) == {
        "tarea": None,
        "segundos": 0,
    }
    assert encargo.tarea_de_encargo(store, sesion, "ana:voz") is None
    with pytest.raises(KeyError):
        encargo.tarea_de_encargo(store, "no-existe")


def test_los_segundos_raros_cuentan_cero() -> None:
    assert encargo._segundos(-5) == 0 and encargo._segundos("9") == 0
    assert encargo._segundos(True) == 0 and encargo._segundos(float("nan")) == 0
    assert encargo._segundos(10**9) == encargo.TOPE_VOZ_S


def test_el_encargo_guarda_el_area_y_las_persona_antiguas_siguen(
    store: Store, tmp_path: Path
) -> None:
    """Si falla, lo encargado por voz queda sin área y no se cuenta ni carga su skill."""
    antigua = _crear(store, Runner(store))["tarea"]
    otro = Store(tmp_path / "otro.db")
    nueva = _crear(otro, Runner(otro), cuerpo={"persona": None, "area": "legal"})["tarea"]
    a, n = store.get("tasks", antigua), otro.get("tasks", nueva)
    assert a and (a["data"]["owner"], a["data"]["area"]) == ("proy-a-cto", "tech")
    assert n and (n["data"]["owner"], n["data"]["area"]) == ("proy-a-cos", "legal")
