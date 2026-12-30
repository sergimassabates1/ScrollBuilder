"""Las tareas automáticas: los frenos y el recorrido entero, con un runner falso."""

import asyncio
import json
import subprocess
import sys
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import (
    automaticas,
    bandeja,
    ciclo,
    cli_tablero,
    i18n,
    pausas,
    planificador,
    runner,
    uso,
)
from bandeja.cli import main
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro
from bandeja.store import Store, VersionConflict

INICIO = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
VIEJA = "2026-12-19T12:00:00Z"


class Runner:
    """Como `bandeja.runner.Runner`: la sesión y su run quedan en el almacén."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.reloj = INICIO
        self.falla: set[str] = set()  # tareas cuyo run no arranca
        self.lanzados: list[tuple[str, str]] = []  # (sesión, prompt)

    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str:
        sid = f"s{len(self.store.list('sessions')):02d}"
        datos = {"scope": scope, "title": title, "task": task_id, "owner": owner, "model": model}
        self.store.set("sessions", sid, {**datos, "createdAt": _iso(self.reloj)}, None)
        return sid

    async def start(
        self, session_id: str, prompt: str, display: str | None = None, **mas: Any
    ) -> str:
        doc = self.store.get("sessions", session_id)
        assert doc is not None
        if (doc["data"].get("task") or doc["data"].get("review")) in self.falla:
            raise RuntimeError("sin run")
        self.lanzados.append((session_id, prompt))
        rid = f"r-{session_id}-{len(self.lanzados):02d}"
        run = {"session": session_id, "status": "running", "createdAt": _iso(self.reloj)}
        for clave, campo in (("origen", "origen"), ("responde_a", "respondeA")):
            if mas.get(clave):
                run[campo] = mas[clave]
        self.store.set("runs", rid, run, None)
        return rid

    async def stop(self, session_id: str) -> int:
        vivos = [
            d
            for d in self.store.list("runs")
            if d["data"]["session"] == session_id and d["data"]["status"] == "running"
        ]
        for d in vivos:
            self.store.update("runs", d["id"], {"status": "stopped"}, d["version"])
        return len(vivos)


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Mundo:
    store: Store
    runner: Runner
    nucleo: Nucleo
    sondeos: list[int]

    @property
    def ahora(self) -> datetime:
        return self.runner.reloj

    def pasada(self, minutos: int = 1) -> bool:
        self.runner.reloj += timedelta(minutes=minutos)
        self.uso()
        return asyncio.run(automaticas.pasada(self.nucleo, self.ahora))

    def uso(self) -> None:
        if self.semana is None:
            return
        ventanas = {
            "seven_day": {"utilization": self.semana, "resetsAt": self.renueva},
            "five_hour": {"utilization": self.cinco, "resetsAt": "2027-01-01T00:00:00Z"},
            **self.ventanas,
        }
        at = _iso(self.ahora - timedelta(minutes=self.edad))
        doc = self.store.get("uso", "claude")
        version = doc["version"] if doc else None
        self.store.set("uso", "claude", {"windows": ventanas, "at": at}, version)

    semana: float | None = 0.1
    renueva: str | None = "2027-01-01T00:00:00Z"
    cinco: float = 0.1
    edad: int = 0
    ventanas: dict[str, Any] = field(default_factory=dict)  # las de cada modelo

    def encender(
        self, *proyectos: str, a_la_vez: int = 1, limite: int = 70, repartir: bool = False
    ) -> None:
        automaticas.guardar(
            self.store,
            proyectos=list(proyectos),
            a_la_vez=a_la_vez,
            limite=limite,
            repartir=repartir,
            if_version=automaticas.leer(self.store).version,
            conocidos=self.nucleo.cfg.scopes,
        )

    def tarea(self, tid: str, scope: str = "web", **datos: Any) -> None:
        base = {
            "id": tid,
            "scope": scope,
            "title": f"Tarea {tid}",
            "owner": scope,
            "status": "frontier",
            "createdAt": VIEJA,
            "updatedAt": VIEJA,
        }
        self.store.set("tasks", tid, {**base, **datos}, None)

    def datos(self, tid: str) -> dict[str, Any]:
        doc = self.store.get("tasks", tid)
        assert doc is not None
        return dict(doc["data"])

    def cambiar(self, tid: str, **cambios: Any) -> None:
        doc = self.store.get("tasks", tid)
        assert doc is not None
        self.store.update("tasks", tid, cambios, doc["version"])

    def vivos(self) -> list[str]:
        return [
            d["data"]["session"]
            for d in self.store.list("runs")
            if d["data"]["status"] == "running"
        ]

    def acabar(
        self,
        estado: str = "done",
        solo: Collection[str] | None = None,
        error: str | None = None,
        trabajo: bool | None = None,
    ) -> None:
        """Acaba los runs en marcha. `trabajo`: si gastó tokens (de serie, salvo que falle por la
        instalación)."""
        if trabajo is None:
            trabajo = not runner.fallo_de_instalacion({"status": "failed", "error": error})
        for d in self.store.list("runs"):
            if d["data"]["status"] == "running" and (solo is None or d["data"]["session"] in solo):
                fin = {"status": estado, "endedAt": _iso(self.ahora)}
                if error:
                    fin["error"] = error
                if trabajo:
                    fin["tokens"] = {"opus": {"input": 100, "output": 10}}
                self.store.update("runs", d["id"], fin, d["version"])

    def entregar(self, tid: str) -> None:
        """Lo que hace quien trabaja según `trabajar-tarea`, y su run acaba."""
        lane = {**self.datos(tid)["lane"], "entregada": _iso(self.ahora)}
        self.cambiar(tid, lane=lane, deliverable={"verdict": "cumple"})
        self.acabar()

    def sesiones_de(self, tid: str) -> list[str]:
        return [d["id"] for d in self.store.list("sessions") if d["data"].get("task") == tid]

    def sesiones(self, campo: str) -> list[str]:
        """Las tareas de las sesiones de trabajo (`task`) o de revisión (`review`), en orden."""
        docs = sorted(self.store.list("sessions"), key=lambda d: d["id"])
        return [
            d["data"][campo]
            for d in docs
            if d["data"].get(campo) and (campo == "review" or d["data"].get("launcher"))
        ]


def _mundo(tmp_path: Path, *extensiones: Extension) -> Mundo:
    for nombre in ("web", "blog"):
        (tmp_path / nombre).mkdir(exist_ok=True)
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path / "datos"),
            "proyectos": {
                "web": {"repo": str(tmp_path / "web"), "name": "Web"},
                "blog": {"repo": str(tmp_path / "blog"), "name": "Blog"},
            },
        }
    )
    store = Store(tmp_path / "t.db")
    runner = Runner(store)
    nucleo = Nucleo(store=store, cfg=cfg, runner=runner, registro=Registro(extensiones))
    sondeos: list[int] = []
    nucleo.extra["sondeo_uso"] = lambda: sondeos.append(1)
    return Mundo(store, runner, nucleo, sondeos)


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    return _mundo(tmp_path)


def _todo(store: Store) -> dict[str, Any]:
    return {c: store.versiones(c) for c in ("tasks", "sessions", "runs", "config", "gpu")}


# --- apagado y el otro lanzador -------------------------------------------------------------------


def test_apagado_no_lee_mas_que_su_config_ni_escribe_nada(
    m: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    m.tarea("T-1")
    m.tarea("T-2", status="running", lane={"note": "lanzada sola", "beatAt": VIEJA})
    antes = _todo(m.store)
    leido: list[str] = []
    for nombre in ("get", "list", "query", "list_in"):
        real = getattr(m.store, nombre)

        def espia(coll: str, *a: Any, _real: Any = real, **kw: Any) -> Any:
            leido.append(coll)
            return _real(coll, *a, **kw)

        monkeypatch.setattr(m.store, nombre, espia)
    assert asyncio.run(automaticas.pasada(m.nucleo, INICIO)) is False
    assert set(leido) == {"config"}
    monkeypatch.undo()
    assert _todo(m.store) == antes and not m.sondeos


def test_con_otro_lanzador_no_hay_pasada_aunque_este_encendido(tmp_path: Path) -> None:
    m = _mundo(tmp_path)
    m.tarea("T-1")
    m.encender("web")
    # Cargada después de construir el registro: se pregunta en cada pasada
    assert m.nucleo.registro is not None
    m.nucleo.registro.anadir(Extension(nombre="propia", lanza_tareas=True))
    antes = _todo(m.store)
    assert not m.pasada()
    assert _todo(m.store) == {**antes} and m.runner.lanzados == []


def test_la_pasada_va_en_la_ronda_del_planificador(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.uso()
    hechos = asyncio.run(planificador.ronda(m.nucleo, ahora=m.ahora))
    assert hechos == ["automaticas"]
    assert m.sesiones("task") == ["T-1"]


# --- el recorrido entero ---------------------------------------------------------------------------


def test_de_lista_a_cerrada_revisada_por_otro(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    assert m.pasada()
    tarea = m.datos("T-1")
    assert (tarea["status"], tarea["lane"]["by"]) == ("running", "web")
    sid, prompt = m.runner.lanzados[0]
    assert "bandeja:trabajar-tarea" in prompt and "T-1" in prompt
    sesion = m.store.get("sessions", sid)
    assert sesion is not None
    assert sesion["data"]["launcher"] and sesion["data"]["modelAuto"] is False  # solo Claude
    assert not m.pasada()  # en marcha: ni se relanza ni se revisa

    m.entregar("T-1")
    assert m.pasada()
    revision_sid, pedido = m.runner.lanzados[1]
    assert pedido == "/bandeja:revisar-tarea T-1"
    rev = m.store.get("sessions", revision_sid)
    assert rev is not None
    assert (rev["data"]["review"], rev["data"]["owner"]) == ("T-1", "web-revisor")
    assert rev["data"]["modelAuto"] is False

    m.cambiar("T-1", status="done", lane={"__delete__": True})
    m.acabar()
    assert not m.pasada()
    assert len(m.runner.lanzados) == 2


def test_un_run_sin_entrega_vuelve_y_a_los_tres_intentos_pregunta_una_vez(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    for _ in range(3):
        m.pasada(11)
        assert m.datos("T-1")["status"] == "running"
        m.acabar("failed", error="error_max_turns")
    assert m.pasada(11)
    tarea = m.datos("T-1")
    q = tarea["question"]
    assert (tarea["status"], q["to"], q["recommendation"]) == (
        "blocked-question",
        "yo",
        q["options"][0],
    )
    assert "3 veces" in q["text"] and "lane" not in tarea
    assert bandeja.items(m.store, None, m.ahora)["preguntas"]  # le sale en la Bandeja
    assert m.sesiones("task") == ["T-1"] * 3
    assert not m.pasada(60 * 25) and m.sesiones("task") == ["T-1"] * 3


def test_un_run_que_no_arranca_no_gasta_intento_y_hace_esperar(m: Mundo) -> None:
    m.tarea("T-1")
    m.runner.falla = {"T-1"}
    m.encender("web")
    m.pasada()
    # Vuelve como estaba y no arranca nada más hasta que pase la espera
    assert m.datos("T-1")["status"] == "frontier" and "lane" not in m.datos("T-1")
    m.pasada(14)
    assert len(m.sesiones("task")) == 1
    m.pasada(2)
    assert len(m.sesiones("task")) == 2
    m.runner.falla = set()
    m.pasada(31)
    assert m.datos("T-1")["status"] == "running" and "question" not in m.datos("T-1")


# --- dársela a Claude -----------------------------------------------------------------------------


def _dar(m: Mundo, tid: str, claude: bool = True) -> None:
    doc = m.store.get("tasks", tid)
    assert doc is not None
    automaticas.cambiar_de_manos(
        m.store, m.nucleo.cfg, tid, claude=claude, if_version=doc["version"], ahora=m.ahora
    )


def test_la_que_paro_se_vuelve_a_coger_si_se_la_dan_otra_vez(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.acabar("stopped")
    m.pasada(60)
    m.pasada(60)
    assert m.datos("T-1")["status"] == "frontier" and len(m.sesiones("task")) == 1
    m.runner.reloj += timedelta(minutes=1)
    _dar(m, "T-1", claude=False)
    _dar(m, "T-1")
    m.pasada()
    assert len(m.sesiones("task")) == 2


# --- lo que falla por la instalación -------------------------------------------------------------

SIN_LOGIN = f"{runner.NO_INSTALADO}. Tienes Codex: puedes seguir con él."
LIMITE = "Claude AI usage limit reached|1767225600"


@pytest.mark.parametrize(
    ("run", "esperado"),
    [
        ({"error": runner.NO_INSTALADO}, runner.SIN_SESION),
        ({"error": SIN_LOGIN}, runner.SIN_SESION),
        ({"error": "x", "errorOriginal": "Please run /login"}, runner.SIN_SESION),
        ({"error": LIMITE}, runner.INSTALACION),
        ({"error": "You've hit your limit · resets 5pm"}, runner.INSTALACION),
        ({"error": "error del núcleo: OSError"}, runner.INSTALACION),
        ({"error": runner.SIN_CONFIG_EFECTIVA}, runner.INSTALACION),
        ({"error": runner.REINICIO}, runner.INSTALACION),
        ({"error": "error_max_turns"}, None),
        ({"error": "tiempo agotado"}, None),
        ({}, None),
        ({"status": "done", "error": LIMITE}, None),
        ({"status": "stopped", "error": LIMITE}, None),
    ],
)
def test_que_fallos_son_de_la_instalacion(run: dict[str, str], esperado: str | None) -> None:
    assert runner.fallo_de_instalacion({"status": "failed", **run}) == esperado


def _parado(m: Mundo) -> tuple[Any, Any]:
    d = automaticas.resumen(m.nucleo, m.ahora)
    return d["parado"], d.get("reintento")


def test_sin_sesion_no_gasta_intentos_y_espera_cada_vez_mas(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    for espera in (15, 30, 60, 60, 60):
        m.acabar("failed", error=runner.NO_INSTALADO)
        antes = len(m.sesiones("task"))
        m.pasada()  # lo ve y devuelve la tarea
        parado, reintento = _parado(m)
        assert parado == "sin_sesion" and reintento
        # La espera está en el almacén: otro proceso lee la misma
        m.nucleo.extra.pop("automaticas_candado")
        m.pasada(espera - 3)
        assert len(m.sesiones("task")) == antes and m.datos("T-1")["status"] == "frontier"
        m.pasada(3)
        assert len(m.sesiones("task")) == antes + 1
    assert "question" not in m.datos("T-1")
    # Un run que acaba bien devuelve la espera al mínimo
    m.entregar("T-1")
    m.pasada()  # arranca la revisión
    assert _parado(m) == (None, None)
    m.acabar("failed", error=LIMITE)
    m.pasada()
    parado, reintento = _parado(m)
    assert parado == "fallando"
    fin = datetime.fromisoformat(reintento.replace("Z", "+00:00"))
    assert fin - m.ahora == timedelta(minutes=14)


def test_varios_fallos_a_la_vez_son_el_mismo_corte(m: Mundo) -> None:
    for tid in ("T-1", "T-2", "T-3"):
        m.tarea(tid)
    m.encender("web", a_la_vez=3)
    m.pasada()
    primero, *resto = m.vivos()
    m.acabar("failed", solo=[primero], error=LIMITE)
    m.pasada()
    m.acabar("failed", solo=resto, error=LIMITE)  # lanzados antes del primer fallo
    m.pasada()
    m.pasada(16)
    assert len(m.vivos()) == 3


def test_las_revisiones_sin_sesion_no_gastan_intento(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.entregar("T-1")
    for _ in range(5):
        m.pasada(61)
        assert len(m.vivos()) == 1
        m.acabar("failed", error=runner.NO_INSTALADO)
    m.pasada(61)
    assert "question" not in m.datos("T-1") and len(m.vivos()) == 1
    assert len(m.sesiones("review")) == 6


def test_tras_otro_fallo_la_misma_tarea_espera_10_minutos(m: Mundo) -> None:
    m.tarea("T-1", priority=1)
    m.tarea("T-2", priority=2)
    m.encender("web")
    m.pasada()
    m.acabar("failed", error="error_max_turns")
    m.pasada()
    assert m.datos("T-2")["status"] == "running"  # la otra no espera
    m.acabar()
    m.cambiar("T-2", status="done")
    m.pasada(5)
    assert m.sesiones("task") == ["T-1", "T-2"]
    m.pasada(5)
    assert m.sesiones("task") == ["T-1", "T-2", "T-1"]


@pytest.mark.parametrize("reescribe", [False, True])
def test_a_la_tercera_revision_sin_cerrar_pregunta(m: Mundo, reescribe: bool) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.entregar("T-1")
    for i in range(3):
        m.pasada()
        if reescribe:  # quien revisa (o trabaja) no puede poner el contador a cero
            lane = {**m.datos("T-1")["lane"], "session": f"otra-{i}", "entregada": _iso(m.ahora)}
            m.cambiar("T-1", lane=lane)
        m.acabar()
    assert m.pasada()
    tarea = m.datos("T-1")
    assert tarea["status"] == "blocked-question" and "revisado 3 veces" in tarea["question"]["text"]
    assert tarea["deliverable"] == {"verdict": "cumple"}
    assert m.sesiones("review") == ["T-1"] * 3
    assert not m.pasada()


def test_una_pregunta_del_revisor_o_una_parada_del_usuario_no_abren_otra(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.entregar("T-1")
    m.pasada()
    m.acabar("stopped")  # el usuario paró la revisión
    assert not m.pasada(5) and m.datos("T-1")["status"] == "running"
    assert m.pasada(10)  # no se abre otra: la tarea pasa a ser suya
    tarea = m.datos("T-1")
    assert (tarea["status"], tarea["owner"]) == ("frontier", "yo")
    assert tarea["deliverable"] == {"verdict": "cumple"} and m.sesiones("review") == ["T-1"]


def test_no_se_revisa_mientras_el_revisor_pregunta_o_alguien_escribe(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.entregar("T-1")
    m.pasada()
    rev, _ = m.runner.lanzados[1]
    m.acabar()
    doc = m.store.get("sessions", rev)
    assert doc is not None
    rid = next(d["id"] for d in m.store.list("runs") if d["data"]["session"] == rev)
    pend = {"preguntaPendiente": {"run": rid, "tool": "t", "at": _iso(m.ahora)}}
    m.store.update("sessions", rev, pend, doc["version"])
    assert not m.pasada() and m.sesiones("review") == ["T-1"]
    lane = {"by": "web", "entregada": _iso(m.ahora), "bandejaSession": "chat"}
    m.tarea("T-2", status="running", lane=lane)
    m.store.set("runs", "rc", {"session": "chat", "status": "running"}, None)
    assert not m.pasada() and m.sesiones("review") == ["T-1"]


def test_las_sesiones_cortadas_solo_se_recogen_en_los_encendidos(m: Mundo) -> None:
    for tid, scope in (("T-1", "web"), ("B-1", "blog")):
        lane = {"by": scope, "bandejaSession": f"m-{tid}", "beatAt": VIEJA}
        m.tarea(tid, scope, status="running", lane=lane)
        run = {"session": f"m-{tid}", "status": "failed", "endedAt": VIEJA, "createdAt": VIEJA}
        m.store.set("runs", f"r-{tid}", run, None)
    m.encender("web")
    m.semana = 0.99
    m.pasada()
    m.pasada(15)
    assert m.datos("T-1")["status"] == "frontier" and m.datos("B-1")["status"] == "running"


def test_lo_que_paro_el_usuario_no_se_relanza(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.acabar("stopped")
    assert m.pasada(90)  # a la hora, la tarea se suelta
    assert m.datos("T-1")["status"] == "frontier"
    assert not m.pasada(60 * 25) and m.sesiones("task") == ["T-1"]


def test_reclamada_sin_run_se_suelta_y_un_reinicio_no_relanza(tmp_path: Path) -> None:
    m = _mundo(tmp_path)
    lane = {"by": "web", "note": ciclo.Textos().nota, "beatAt": _iso(INICIO)}
    m.tarea("T-1", status="running", lane=lane)
    m.encender("web")
    assert not m.pasada()  # aún dentro de la gracia
    assert m.pasada(15)
    assert m.sesiones("task") == ["T-1"]  # suelta y, ya lista, arrancada de verdad
    otra = _mundo(tmp_path)  # otro proceso sobre el mismo almacén
    otra.runner.reloj = m.ahora
    assert not otra.pasada() and otra.sesiones("task") == ["T-1"]


def test_dos_pasadas_no_se_solapan(m: Mundo) -> None:
    m.tarea("T-1")
    m.tarea("T-2")
    m.encender("web", a_la_vez=2)
    m.uso()
    lento = m.runner.start

    async def start(*a: Any, **kw: Any) -> str:
        await asyncio.sleep(0.01)
        return await lento(*a, **kw)

    m.runner.start = start  # type: ignore[method-assign]

    async def dos() -> list[bool]:
        return await asyncio.gather(*(automaticas.pasada(m.nucleo, m.ahora) for _ in range(2)))

    assert asyncio.run(dos()) == [True, False]
    assert sorted(m.sesiones("task")) == ["T-1", "T-2"]


# --- huecos, orden y apagado -----------------------------------------------------------------------


@pytest.mark.parametrize("a_la_vez", [1, 2, 3])
def test_a_la_vez_cuenta_tambien_revisiones_y_lo_que_ya_corre(m: Mundo, a_la_vez: int) -> None:
    for i in range(5):
        m.tarea(f"T-{i}")
    m.encender("web", a_la_vez=a_la_vez)
    m.pasada()
    m.pasada()
    assert len(m.vivos()) == a_la_vez
    for tid in m.sesiones("task"):
        m.cambiar(tid, lane={**m.datos(tid)["lane"], "entregada": _iso(m.ahora)})
    m.acabar()
    m.pasada()
    m.pasada()
    assert len(m.vivos()) == a_la_vez and len(m.sesiones("review")) == a_la_vez


def test_un_chat_vivo_sobre_una_tarea_ocupa_hueco(m: Mundo) -> None:
    m.tarea("T-1")
    m.tarea("T-9", status="done")
    m.store.set("sessions", "chat", {"task": "T-9"}, None)
    m.store.set("runs", "rc", {"session": "chat", "status": "queued"}, None)
    m.encender("web")
    assert not m.pasada() and m.runner.lanzados == []


def test_no_arranca_encima_de_un_chat_que_solo_apunta_el_lane(m: Mundo) -> None:
    m.tarea("T-1", lane={"session": "chat", "beatAt": VIEJA})
    m.store.set("sessions", "chat", {}, None)
    m.store.set("runs", "rc", {"session": "chat", "status": "running"}, None)
    m.encender("web")
    m.pasada()
    assert m.runner.lanzados == []
    foto = automaticas._foto(m.store, m.ahora)
    assert automaticas.motivo(foto, foto.tablero.tasks["T-1"], m.ahora)  # y la pantalla lo dice


def test_un_chat_que_acabo_preguntando_en_texto_no_frena(m: Mundo) -> None:
    m.tarea("T-1")
    pend = {"run": "rc", "tool": "texto-rc", "enTexto": True}
    m.store.set("sessions", "chat", {"task": "T-1", "preguntaPendiente": pend}, None)
    paso = {"id": "texto-rc", "pregunta": [{"question": "¿Sigo?"}]}
    run = {"session": "chat", "status": "done", "endedAt": VIEJA, "steps": [paso]}
    m.store.set("runs", "rc", run, None)
    m.encender("web")
    m.pasada()
    assert len(m.runner.lanzados) == 1


def test_por_prioridad_y_antiguedad_repartiendo_entre_proyectos(m: Mundo) -> None:
    m.tarea("W-nueva", createdAt="2026-12-10T00:00:00Z")
    m.tarea("W-vieja", createdAt="2026-12-01T00:00:00Z")
    m.tarea("W-p1", priority=1, createdAt="2026-12-15T00:00:00Z")
    m.tarea("W-p2", priority=2, createdAt="2026-12-02T00:00:00Z")
    m.tarea("B-1", "blog", createdAt="2026-12-12T00:00:00Z")
    m.tarea("B-2", "blog", createdAt="2026-12-13T00:00:00Z")
    m.encender("web", "blog")
    for _ in range(6):
        m.pasada()
        m.cambiar(m.sesiones("task")[-1], status="done")
        m.acabar()
    assert m.sesiones("task") == ["W-p1", "B-1", "W-p2", "B-2", "W-vieja", "W-nueva"]


def test_los_proyectos_apagados_no_arrancan(m: Mundo) -> None:
    m.tarea("B-1", "blog")
    m.encender("web")
    assert not m.pasada() and m.runner.lanzados == []


def test_apagar_deja_de_arrancar_pero_revisa_y_devuelve_lo_lanzado(m: Mundo) -> None:
    m.tarea("T-1")
    m.tarea("T-2")
    m.encender("web", a_la_vez=2)
    m.pasada()
    m.tarea("T-3")
    lane = {"by": "web", "entregada": VIEJA}  # entregada en una conversación a mano
    m.tarea("T-9", status="running", lane=lane)
    m.encender()
    primera, segunda = m.runner.lanzados[0][0], m.runner.lanzados[1][0]
    lanzada = str((m.store.get("sessions", primera) or {"data": {}})["data"]["task"])
    cortada = str((m.store.get("sessions", segunda) or {"data": {}})["data"]["task"])
    m.cambiar(lanzada, lane={**m.datos(lanzada)["lane"], "entregada": _iso(m.ahora)})
    m.acabar()
    assert m.pasada(11)
    assert m.datos(cortada)["status"] == "frontier"
    assert m.sesiones("review") == [lanzada] and len(m.sesiones("task")) == 2
    m.cambiar(lanzada, status="done", lane={"__delete__": True})
    m.acabar()
    assert not m.pasada()
    estado = m.store.get("config", automaticas.DOC_ESTADO)
    assert estado is not None and estado["data"]["vigilar"] == []
    antes = _todo(m.store)
    assert not m.pasada() and _todo(m.store) == antes


# --- el uso ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limite", "semana", "arranca"),
    [(70, 0.69, True), (70, 0.70, False), (50, 0.5, False), (90, 0.89, True), (90, 0.9, False)],
)
def test_no_arranca_al_llegar_al_limite_semanal(
    m: Mundo, limite: int, semana: float, arranca: bool
) -> None:
    m.tarea("T-1")
    m.encender("web", limite=limite)
    m.semana = semana
    assert m.pasada() is arranca


# La semana de INICIO, partida por la mitad: se renueva 3,5 días después
MITAD = "2026-12-27T00:00:00Z"


@pytest.mark.parametrize(
    ("repartir", "renueva", "semana", "parado"),
    [
        (True, MITAD, 0.36, automaticas.RITMO),  # a mitad de semana toca el 35 % del 70
        (True, MITAD, 0.34, None),
        (False, MITAD, 0.36, None),
        (True, "2026-12-30T11:00:00Z", 0.09, None),  # recién renovada: el primer día, un 10 %
        (True, None, 0.01, automaticas.SIN_FECHA),  # sin saber cuándo se renueva
    ],
)
def test_repartido_no_gasta_mas_de_lo_que_toca_a_esa_altura(
    m: Mundo, repartir: bool, renueva: str | None, semana: float, parado: str | None
) -> None:
    """Si el reparto no frena, el límite de la semana se gasta de golpe el primer día."""
    m.tarea("T-1")
    m.encender("web", repartir=repartir)
    m.renueva, m.semana = renueva, semana
    assert m.pasada() is (parado is None)
    if parado:
        d = automaticas.resumen(m.nucleo, m.ahora)
        assert (d["parado"], d.get("toca")) == (parado, 35 if parado == "ritmo" else None)


def test_por_debajo_de_la_media_el_reparto_no_frena(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web", repartir=True)
    m.renueva, m.semana = MITAD, 0.36
    assert not m.pasada()
    automaticas.ajustar(m.nucleo.store, {"aLaVez": 2}, m.ahora)
    automaticas.ajustar(m.nucleo.store, {"min": 0, "media": 1}, m.ahora)
    assert m.pasada()


def test_ni_con_la_ventana_de_5_h_agotada(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.cinco = 1.0
    assert not m.pasada()
    assert automaticas.resumen(m.nucleo, m.ahora)["parado"] == automaticas.AGOTADA


@pytest.mark.parametrize("caso", ["sin dato", "viejo"])
def test_sin_dato_reciente_pide_un_sondeo_y_espera(m: Mundo, caso: str) -> None:
    m.tarea("T-1")
    m.encender("web")
    if caso == "viejo":
        m.edad = 20
    else:
        m.semana = None
    assert not m.pasada() and m.sondeos and m.runner.lanzados == []
    m.semana, m.edad = 0.1, 0
    assert m.pasada()


def test_las_revisiones_tienen_el_mismo_freno(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.entregar("T-1")
    m.semana = 0.8
    assert not m.pasada() and m.sesiones("review") == []
    m.semana = 0.1
    assert m.pasada() and m.sesiones("review") == ["T-1"]


def test_el_limite_de_un_proyecto_no_gasta_intentos(tmp_path: Path) -> None:
    m = _mundo(tmp_path, Extension(nombre="tope", frena_run=lambda st, s: "límite"))
    m.tarea("T-1")
    m.encender("web")
    assert not m.pasada() and m.store.list("sessions") == []


# --- la config -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mal",
    [
        {"proyectos": ["otro"]},
        {"proyectos": "web"},
        {"a_la_vez": 0},
        {"a_la_vez": 4},
        {"a_la_vez": True},
        {"limite": 100},
        {"limite": "70"},
    ],
)
def test_guardar_valida(m: Mundo, mal: dict[str, Any]) -> None:
    datos: dict[str, Any] = {"proyectos": ["web"], "a_la_vez": 1, "limite": 70, **mal}
    with pytest.raises(ValueError):
        automaticas.guardar(m.store, if_version=0, conocidos=m.nucleo.cfg.scopes, **datos)
    assert automaticas.leer(m.store) == automaticas.Ajustes()


def test_guardar_con_version_vieja_choca(m: Mundo) -> None:
    m.encender("web")
    with pytest.raises(VersionConflict):
        automaticas.guardar(
            m.store, proyectos=[], a_la_vez=1, limite=70, if_version=0, conocidos={}
        )


@pytest.mark.parametrize("doc", [automaticas.DOC, automaticas.DOC_ESTADO, "modelo-tarea"])
def test_bandeja_tablero_no_escribe_la_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, doc: str
) -> None:
    """Una tarea automática no puede encenderse, subirse el límite ni borrar sus topes."""
    db = tmp_path / "t.db"
    Store(db).set("config", doc, {"limite": 50}, None)
    monkeypatch.setenv("BANDEJA_DB", str(db))
    assert ("config", doc) in cli_tablero.DOCS_DEL_NUCLEO
    base = ["tablero", "--coll", "config", "--id", doc]
    for orden in (
        ["update", "--data", '{"limite": 90}', "--if-version", "1"],
        ["set", "--data", "{}", "--if-version", "1"],
        ["delete", "--if-version", "1"],
    ):
        assert main([base[0], orden[0], *base[1:], *orden[1:]]) == cli_tablero.INVALIDO
    lote = f'[{{"op": "delete", "collection": "config", "doc_id": "{doc}", "if_version": 1}}]'
    assert main(["tablero", "batch", "--data", lote]) == cli_tablero.INVALIDO
    guardado = Store(db).get("config", doc)
    assert guardado is not None and guardado["data"] == {"limite": 50}


def _tablero(*orden: str) -> int:
    return main(["tablero", *orden])


def _orden(
    op: str, tid: str, datos: dict[str, Any] | None = None, v: int | None = None
) -> list[str]:
    return [
        op,
        "--coll",
        "tasks",
        "--id",
        tid,
        *(["--data", json.dumps(datos)] if datos is not None else []),
        *(["--if-version", str(v)] if v else []),
    ]


def _lote(*writes: dict[str, Any]) -> list[str]:
    return ["batch", "--data", json.dumps([{"collection": "tasks", **w} for w in writes])]


@pytest.mark.parametrize("variable", ["BANDEJA_SESSION", "BANDEJA_SESION"])
@pytest.mark.parametrize("campo", ["launcher", "review"])
def test_una_conversacion_automatica_no_se_da_tareas(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, campo: str, variable: str
) -> None:
    m.tarea("T-1")
    m.tarea("TUYA", owner="yo")
    m.store.set("sessions", "auto", {campo: True, "task": "T-1"}, None)
    m.store.set("sessions", "chat", {"task": None}, None)
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    # La variable la heredan sus subagentes y comandos: la marca va con ellos
    monkeypatch.setenv("BANDEJA_SESSION", "otra")
    monkeypatch.setenv("BANDEJA_SESION", "otra")
    monkeypatch.setenv(variable, "auto")
    nueva = {"id": "N", "scope": "web", "status": "frontier", "owner": "web"}
    mal = cli_tablero.INVALIDO
    assert _tablero(*_orden("update", "TUYA", {"owner": "web"}, 1)) == mal
    assert _tablero(*_orden("set", "TUYA", {**m.datos("TUYA"), "owner": "web"}, 1)) == mal
    assert _tablero(*_orden("set", "N", nueva)) == mal
    assert _tablero(*_lote({"op": "set", "doc_id": "N", "data": nueva})) == mal
    lote = _lote({"op": "update", "doc_id": "TUYA", "if_version": 1, "data": {"owner": "web"}})
    assert _tablero(*lote) == mal
    # Borrar y volver a crear, en un lote o en dos órdenes
    lote = _lote(
        {"op": "delete", "doc_id": "T-1", "if_version": 1},
        {"op": "set", "doc_id": "T-1", "data": {**nueva, "id": "T-1"}},
    )
    assert _tablero(*lote) == mal
    assert _tablero("importar", str(tmp_path)) == mal
    assert m.datos("TUYA")["owner"] == "yo" and m.store.get("tasks", "N") is None
    # Lo demás, igual: escribir en la suya (con su mismo `owner` o sin él) y crear para la persona
    assert _tablero(*_orden("update", "T-1", {"status": "running", "owner": "web"}, 1)) == 0
    assert _tablero(*_orden("update", "T-1", {"status": "frontier"}, 2)) == 0
    assert _tablero(*_orden("set", "N", {**nueva, "owner": "yo"})) == 0
    assert _tablero(*_orden("delete", "T-1", v=3)) == 0
    assert _tablero(*_orden("set", "T-1", {**nueva, "id": "T-1"})) == mal
    # Una conversación con la persona sí puede
    monkeypatch.setenv(variable, "chat")
    assert _tablero(*_orden("update", "TUYA", {"owner": "web"}, 1)) == 0


def test_el_dato_semanal_viejo_no_rejuvenece_con_el_de_5_h(m: Mundo) -> None:
    ahora = datetime.now(UTC)
    semanal = {"utilization": 0.69, "resetsAt": "2099-01-01T00:00:00Z"}
    viejo = {"windows": {"seven_day": semanal}, "at": "2020-01-01T00:00:00Z"}
    m.store.set("uso", "claude", viejo, None)
    info = {"rateLimitType": "five_hour", "utilization": 0.2, "resetsAt": 4e9}
    uso.registrar(m.store, info, "run")
    assert automaticas.freno(m.store, ahora, 70) == automaticas.SIN_DATO
    uso.registrar(m.store, {**info, "rateLimitType": "seven_day"}, "run")
    assert automaticas.freno(m.store, ahora, 70) is None


def test_un_subagente_hereda_la_marca(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Sus subagentes y comandos son procesos hijos de la sesión: heredan `BANDEJA_SESSION`."""
    m.store.set("sessions", "auto", {"launcher": True, "task": "T-1"}, None)
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("BANDEJA_SESSION", "auto")
    monkeypatch.setenv("BANDEJA_CONFIG", str(tmp_path / "config.toml"))
    (tmp_path / "config.toml").write_text("", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(Path(automaticas.__file__).parents[1]))
    nueva = '{"id": "N", "owner": "web", "status": "frontier"}'
    orden = ["tablero", "set", "--coll", "tasks", "--id", "N", "--data", nueva]
    hijo = f"import sys; from bandeja.cli import main; sys.exit(main({orden!r}))"
    nieto = f"import subprocess, sys; sys.exit(subprocess.call([sys.executable, '-c', {hijo!r}]))"
    r = subprocess.run([sys.executable, "-c", nieto], capture_output=True, text=True, timeout=60)
    assert r.returncode == cli_tablero.INVALIDO, r.stderr
    assert "no da tareas" in r.stderr and m.store.get("tasks", "N") is None


@pytest.mark.parametrize("campo", [{"status": "frontier"}, {"scope": "web"}])
def test_una_automatica_solo_mueve_su_tarea_y_las_que_crea(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, campo: dict[str, str]
) -> None:
    m.tarea("T-1", status="running")
    m.tarea("OTRA", "blog", status="done")
    m.store.set("sessions", "auto", {"launcher": True, "task": "T-1"}, None)
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("BANDEJA_SESSION", "auto")
    monkeypatch.setenv("BANDEJA_CONFIG", str(tmp_path / "config.toml"))
    (tmp_path / "config.toml").write_text("", encoding="utf-8")

    def orden(*args: str) -> int:
        return main(["tablero", *args])

    def cambiar(tid: str, datos: dict[str, Any], op: str = "update") -> int:
        doc = m.store.get("tasks", tid)
        assert doc is not None
        base = {**doc["data"], **datos} if op == "set" else datos
        args = [op, "--coll", "tasks", "--id", tid, "--if-version", str(doc["version"])]
        return orden(*args, "--data", json.dumps(base))

    otra = m.datos("OTRA")
    write = {"collection": "tasks", "doc_id": "OTRA"}
    assert cambiar("OTRA", campo) == cli_tablero.INVALIDO
    assert cambiar("OTRA", campo, "set") == cli_tablero.INVALIDO
    for ops in (
        [{**write, "op": "update", "data": campo, "if_version": 1}],
        [
            {**write, "op": "delete", "if_version": 1},
            {**write, "op": "set", "data": {**otra, **campo, "owner": "yo"}},
        ],
    ):
        assert orden("batch", "--data", json.dumps(ops)) == cli_tablero.INVALIDO
    assert orden("delete", "--coll", "tasks", "--id", "OTRA", "--if-version", "1") != 0
    assert m.datos("OTRA") == otra
    assert cambiar("OTRA", {"desc": "anotado", "status": "done"}) == 0  # anotar, sí
    assert cambiar("T-1", campo) == 0  # la suya
    nueva = json.dumps({"id": "N", "scope": "web", "status": "frontier", "owner": "yo"})
    assert orden("set", "--coll", "tasks", "--id", "N", "--data", nueva) == 0
    ops = [{"op": "set", "collection": "tasks", "doc_id": "M", "data": json.loads(nueva)}]
    assert orden("batch", "--data", json.dumps(ops)) == 0
    for tid in ("N", "M"):  # las que creó
        assert cambiar(tid, {"status": "cancelled"}) == 0


def test_en_ingles_los_fallos_de_la_instalacion_se_reconocen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(i18n, "_idioma", "en")
    casos = {
        i18n.t(runner.NO_INSTALADO) + ". You have Codex.": runner.SIN_SESION,
        i18n.t(runner.SIN_CONFIG_EFECTIVA): runner.INSTALACION,
        i18n.t("error del núcleo: {0}").format("OSError"): runner.INSTALACION,
    }
    for error, esperado in casos.items():
        assert runner.fallo_de_instalacion({"status": "failed", "error": error}) == esperado


def test_una_pregunta_con_botones_solo_en_el_lane_dice_que_te_espera(m: Mundo) -> None:
    m.encender("web")
    m.tarea("T-1", lane={"bandejaSession": "chat", "beatAt": VIEJA})
    pend = {"preguntaPendiente": {"run": "rc", "tool": "t", "at": _iso(m.ahora)}}
    m.store.set("sessions", "chat", pend, None)
    m.store.set("runs", "rc", {"session": "chat", "status": "done"}, None)
    frenadas = automaticas.resumen(m.nucleo, m.ahora)["frenadas"]
    assert [f["motivo"] for f in frenadas] == ["espera tu respuesta"]


def _frenos(m: Mundo, **frenos: Any) -> None:
    a = automaticas.leer(m.store)
    automaticas.guardar(
        m.store,
        proyectos=list(a.proyectos),
        a_la_vez=a.a_la_vez,
        limite=a.limite,
        if_version=a.version,
        conocidos=m.nucleo.cfg.scopes,
        **frenos,
    )


def test_al_llegar_al_limite_para_lo_que_corre_y_luego_sigue_solo(m: Mundo) -> None:
    """Apagado de serie. Encendido, la tarea queda en pausa con el motivo y, al volver a haber
    semana, sigue en la misma conversación: nada de lo hecho se pierde."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.semana = 0.69
    m.pasada()
    assert len(m.vivos()) == 1  # sin encenderlo, lo que corre acaba
    _frenos(m, cortar=True)
    sesion = m.vivos()[0]
    m.pasada()
    pausa = m.store.get(pausas.COLECCION, "T-1")
    assert not m.vivos() and pausa and pausa["data"]["motivo"] == automaticas.CORTE_LIMITE
    assert m.datos("T-1")["lastAction"]["summary"] == "En pausa: se llegó al límite semanal"
    assert not m.pasada()
    m.semana = 0.1
    m.pasada()
    assert m.vivos() == [sesion] and m.datos("T-1")["status"] == "running"
    assert m.store.get(pausas.COLECCION, "T-1") is None


def test_la_tarea_que_pasa_del_tope_queda_en_pausa(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    _frenos(m, tope_tarea=1)
    gasto = {"opus": {"output": 10}}
    m.runner.tokens_en_vivo = lambda _sid: gasto  # type: ignore[attr-defined]
    m.pasada()
    m.pasada()
    assert len(m.vivos()) == 1
    gasto["opus"]["output"] = 50_000_000
    m.pasada()
    assert not m.vivos()
    assert m.store.get(pausas.COLECCION, "T-1")["data"]["motivo"] == automaticas.CORTE_TAREA  # type: ignore[index]
    assert not m.pasada()  # no sigue sola: se volvería a pasar


@pytest.mark.parametrize(("por_hora_real", "arranca"), [(0.05, False), (0.0001, True)])
def test_repartido_por_horas_mira_lo_deprisa_que_se_va(
    m: Mundo, por_hora_real: float, arranca: bool
) -> None:
    m.tarea("T-1")
    m.encender("web", repartir=True)
    _frenos(m, por_hora=True)
    m.renueva, m.semana = MITAD, 0.36
    puntos = [
        {"at": _iso(m.ahora - timedelta(hours=2)), "u": 0.36 - 2 * por_hora_real},
        {"at": _iso(m.ahora), "u": 0.36},
    ]
    m.store.set("uso", "historial", {"puntos": puntos}, None)
    assert m.pasada() is arranca
    if not arranca:
        d = automaticas.resumen(m.nucleo, m.ahora)
        assert d["parado"] == automaticas.RITMO and "deprisa" in d["paradoFrase"]


def _cortada(m: Mundo, *tids: str, a_la_vez: int = 1) -> None:
    """Las tareas en marcha, paradas por el límite semanal, y la semana ya renovada."""
    for tid in tids:
        m.tarea(tid)
    m.encender("web", a_la_vez=a_la_vez)
    _frenos(m, cortar=True)
    m.pasada()
    m.semana = 0.69
    m.pasada()
    assert not m.vivos() and len(m.store.list(pausas.COLECCION)) == len(tids)
    m.semana = 0.1


def _suyo(m: Mundo, sid: str, estado: str) -> None:
    """Un mensaje de la persona en la conversación `sid`."""
    run = {"session": sid, "status": estado, "createdAt": _iso(m.ahora)}
    m.store.set("runs", f"r-mio-{sid}", run, None)


@pytest.mark.parametrize(
    "caso",
    [
        "otro chat",
        "escribiendo",
        "la paró",
        "later",
        "bloqueada",
        "start",
        "pregunta",
        "owner",
        "0",
    ],
)
def test_lo_cortado_no_sigue_si_no_arrancaria_de_nuevas(m: Mundo, caso: str) -> None:
    _cortada(m, "T-1", a_la_vez=3)
    cortada = m.sesiones_de("T-1")[0]
    if caso == "otro chat":
        m.store.set("sessions", "mio", {"scope": "web", "task": "T-1"}, None)
        _suyo(m, "mio", "running")
    elif caso == "escribiendo":
        _suyo(m, cortada, "running")
    elif caso == "la paró":
        _suyo(m, cortada, "stopped")
    elif caso == "later":
        m.cambiar("T-1", later=True)
    elif caso == "bloqueada":
        m.tarea("T-9", owner="yo")
        m.cambiar("T-1", blockedBy=["T-9"])
    elif caso == "start":
        m.cambiar("T-1", start="2027-06-01")
    elif caso == "pregunta":
        m.cambiar("T-1", question={"id": "q", "to": "yo", "text": "¿?", "at": VIEJA})
    elif caso == "owner":
        m.cambiar("T-1", owner="yo")
    else:
        m.encender("web", "blog", a_la_vez=3)
        _frenos(m, cortar=True)
        pct = {"pct": {"web": 0, "blog": 100}}
        automaticas.guardar_reparto(m.store, m.nucleo.cfg, pct, m.ahora)
    antes = len(m.runner.lanzados)
    m.pasada()
    m.pasada()
    assert len(m.runner.lanzados) == antes and m.store.get(pausas.COLECCION, "T-1")


def test_sigue_solo_con_la_cuota_del_modelo_de_su_conversacion(m: Mundo) -> None:
    _cortada(m, "T-1")
    sid = m.sesiones_de("T-1")[0]
    doc = m.store.get("sessions", sid)
    assert doc is not None
    m.store.update("sessions", sid, {"model": "opus"}, doc["version"])
    m.ventanas["seven_day_opus"] = {"utilization": 1.0, "resetsAt": "2027-01-01T00:00:00Z"}
    m.pasada()
    assert not m.vivos()


def test_reanudada_a_mano_en_el_limite_no_se_corta_hasta_la_renovacion(m: Mundo) -> None:
    _cortada(m, "T-1")
    m.semana = 0.69
    asyncio.run(automaticas.reanudar(m.nucleo, "T-1", m.ahora))
    m.pasada()
    m.pasada()
    assert len(m.vivos()) == 1
    m.renueva = "2027-01-08T00:00:00Z"  # otra semana: el límite vuelve a valer
    m.pasada()
    assert not m.vivos()


def test_una_lectura_que_baja_un_punto_no_hace_bucle(m: Mundo) -> None:
    _cortada(m, "T-1")
    antes = len(m.runner.lanzados)
    for i in range(10):
        m.semana = 0.67 if i % 2 == 0 else 0.68
        m.pasada()
    assert len(m.runner.lanzados) == antes
    automaticas.guardar(
        m.store,
        limite=90,
        if_version=automaticas.leer(m.store).version,
        conocidos=m.nucleo.cfg.scopes,
        proyectos=["web"],
        a_la_vez=1,
    )
    m.pasada()
    assert len(m.vivos()) == 1  # la persona subió el límite


def test_al_seguir_cuenta_la_memoria_de_lo_que_ya_solto(
    m: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cortada(m, "T-1", "T-2", "T-3", a_la_vez=3)
    monkeypatch.setattr(automaticas, "sitio_en_el_equipo", lambda _store: (1, "ram"))
    m.pasada()
    assert len(m.vivos()) == 1


def test_una_que_no_arranca_espera_cada_vez_mas_y_no_frena_a_las_demas(m: Mundo) -> None:
    _cortada(m, "T-1", "T-2", a_la_vez=3)
    m.runner.falla.add("T-1")
    m.pasada()
    assert len(m.vivos()) == 1 and m.datos("T-2")["status"] == "running"
    lineas = len(m.datos("T-1")["timeline"])
    m.pasada()
    assert len(m.datos("T-1")["timeline"]) == lineas  # espera antes de volver
    m.pasada(60)
    pausa = m.store.get(pausas.COLECCION, "T-1")
    assert pausa and pausa["data"]["veces"] == 2
    m.runner.falla.clear()
    m.pasada(60)
    assert len(m.vivos()) == 2


@pytest.mark.parametrize("pausada_encima", [False, True])
def test_el_tope_suma_todos_los_tramos_y_al_reanudar_a_mano_da_otro(
    m: Mundo, pausada_encima: bool
) -> None:
    m.tarea("T-1")
    m.encender("web")
    _frenos(m, tope_tarea=1, cortar=True)
    vivo = {"opus": {"output": 0}}
    m.runner.tokens_en_vivo = lambda _sid: vivo  # type: ignore[attr-defined]
    m.pasada()
    vivo["opus"]["output"] = 100_000  # 0,2 millones ponderados; luego cada tramo acaba
    m.semana = 0.69
    m.pasada()
    for d in m.store.list("runs"):  # lo que el runner apunta al parar: 0,6 millones
        m.store.update("runs", d["id"], {"tokens": {"opus": {"output": 300_000}}}, d["version"])
    m.semana = 0.1
    m.pasada()
    assert len(m.vivos()) == 1
    vivo["opus"]["output"] = 250_000  # 0,6 + 0,5: pasa del tope, y a la vez del límite
    m.semana = 0.69
    m.pasada()
    pausa = m.store.get(pausas.COLECCION, "T-1")
    assert pausa and pausa["data"]["motivo"] == automaticas.CORTE_TAREA
    f = automaticas.ficha(m.store, m.nucleo.cfg, "T-1", m.ahora)
    assert "otro tope entero" in f["pausadaPor"]
    m.semana = 0.1
    for d in m.store.list("runs"):  # y lo del tramo que acaba de parar
        m.store.update("runs", d["id"], {"tokens": {"opus": {"output": 300_000}}}, d["version"])
    if pausada_encima:  # se pulsó «Pausar» justo cuando el tope la paraba
        asyncio.run(automaticas.pausar(m.nucleo, "T-1", m.ahora))
    asyncio.run(automaticas.reanudar(m.nucleo, "T-1", m.ahora + timedelta(seconds=1)))
    m.pasada()
    m.pasada()
    assert len(m.vivos()) == 1 and not m.store.get(pausas.COLECCION, "T-1")


def test_el_limite_tambien_para_las_revisiones_y_no_las_relanza_sin_margen(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    _frenos(m, cortar=True)
    m.pasada()
    m.entregar("T-1")
    m.pasada()
    assert len(m.vivos()) == 1 and m.sesiones("review") == ["T-1"]
    m.semana = 0.69
    m.pasada()
    assert not m.vivos() and m.datos("T-1")["status"] == "running"
    m.semana = 0.67
    m.pasada()
    assert not m.vivos() and m.datos("T-1")["owner"] == "web"
    m.semana = 0.1
    m.pasada()
    assert len(m.vivos()) == 1 and m.sesiones("review") == ["T-1", "T-1"]


def test_lo_que_hace_solo_lo_firma_el_codigo_y_dice_el_porcentaje_real(m: Mundo) -> None:
    _cortada(m, "T-1")
    m.semana = 0.69
    m.uso()
    d = automaticas.resumen(m.nucleo, m.ahora)
    assert "69 %" in d["paradoFrase"] and "2 puntos antes" in d["paradoFrase"]
    assert m.datos("T-1")["lastAction"]["by"] == "planificador"
    f = automaticas.ficha(m.store, m.nucleo.cfg, "T-1", m.ahora)
    assert f["pausadaPor"] == "En pausa: se llegó al límite semanal"
    m.semana = 0.1
    m.pasada()
    assert m.datos("T-1")["lastAction"]["by"] == "planificador"
    assert "La persona" not in m.runner.lanzados[-1][1]


def test_si_el_servidor_muere_antes_de_arrancar_vuelve_a_la_cola_y_sigue(m: Mundo) -> None:
    _cortada(m, "T-1")
    m.pasada()
    for d in m.store.list("runs"):  # como si el run de la vuelta no hubiera llegado a crearse
        if d["data"]["status"] == "running":
            m.store.delete("runs", d["id"], d["version"])
    pausa = {"task": "T-1", "sessions": m.sesiones_de("T-1"), "motivo": automaticas.CORTE_LIMITE}
    m.store.set(pausas.COLECCION, "T-1", pausa, None)
    m.pasada(30)
    m.pasada()
    assert len(m.vivos()) == 1 and m.store.get(pausas.COLECCION, "T-1") is None


def test_una_tarea_lanzada_sola_no_escribe_su_permiso_de_gasto(
    m: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    monkeypatch.setenv("BANDEJA_DB", str(m.store.path))
    monkeypatch.setenv("BANDEJA_SESSION", m.runner.lanzados[0][0])
    datos = json.dumps({"sinCortar": {"renueva": m.renueva, "limite": 70}})
    assert main(["tablero", "set", "--coll", "gasto_tarea", "--id", "T-1", "--data", datos]) != 0
    assert m.store.get("gasto_tarea", "T-1") is None


def _pasada_de_tope(m: Mundo) -> None:
    """T-1, parada por pasar del tope de gasto, con 2 millones en su run."""
    m.tarea("T-1")
    m.encender("web")
    _frenos(m, tope_tarea=1)
    m.pasada()
    for d in m.store.list("runs"):
        gasto = {"tokens": {"opus": {"output": 1_000_000}}}
        m.store.update("runs", d["id"], gasto, d["version"])
    m.pasada()
    assert not m.vivos()


def test_darsela_otra_vez_a_claude_tras_el_tope_da_un_tope_entero(m: Mundo) -> None:
    _pasada_de_tope(m)
    for claude in (False, True):
        m.runner.reloj += timedelta(minutes=1)
        version = m.store.get("tasks", "T-1")["version"]  # type: ignore[index]
        automaticas.cambiar_de_manos(
            m.store, m.nucleo.cfg, "T-1", claude=claude, if_version=version, ahora=m.ahora
        )
    m.pasada()
    m.pasada()
    assert len(m.vivos()) == 1


def test_la_que_vuelve_a_la_cola_ya_pasada_del_tope_no_se_lanza(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    _frenos(m, tope_tarea=1)
    m.pasada()
    m.acabar("failed", error="error_max_turns")  # falla habiendo gastado de más
    for d in m.store.list("runs"):
        gasto = {"tokens": {"opus": {"output": 1_000_000}}}
        m.store.update("runs", d["id"], gasto, d["version"])
    antes = len(m.runner.lanzados)
    m.pasada(61)
    m.pasada()
    pausa = m.store.get(pausas.COLECCION, "T-1")
    assert len(m.runner.lanzados) == antes
    assert pausa and pausa["data"]["motivo"] == automaticas.CORTE_TAREA
    # Al reanudarla no se le cuenta que se paró por gasto: no se paró nada suyo
    asyncio.run(automaticas.reanudar(m.nucleo, "T-1", m.ahora))
    mensaje = m.runner.lanzados[-1][1]
    assert "vuelve a leer la tarea" in mensaje and "gasto" not in mensaje


@pytest.mark.parametrize(("usado", "sigue"), [(0.63, True), (0.64, False)])
def test_con_limite_70_al_63_justo_sigue(m: Mundo, usado: float, sigue: bool) -> None:
    _cortada(m, "T-1")
    m.semana = usado
    m.pasada()
    assert bool(m.vivos()) is sigue


def test_si_muere_antes_de_parar_y_vuelve_a_haber_semana_no_queda_en_pausa(
    m: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    m.tarea("T-1")
    m.encender("web")
    _frenos(m, cortar=True)
    m.pasada()

    async def muere(sid: str) -> int:
        raise RuntimeError("se apaga")

    monkeypatch.setattr(m.runner, "stop", muere)
    m.semana = 0.69
    m.pasada()
    assert m.store.get(pausas.COLECCION, "T-1") and len(m.vivos()) == 1
    m.semana = 0.1
    m.pasada()
    assert m.store.get(pausas.COLECCION, "T-1") is None and len(m.vivos()) == 1
    assert m.datos("T-1")["status"] == "running"


def test_si_el_servidor_muere_al_cortar_la_pausa_ya_esta_y_luego_sigue(
    m: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    m.tarea("T-1")
    m.encender("web")
    _frenos(m, cortar=True)
    m.pasada()
    parar = m.runner.stop

    async def muere(sid: str) -> int:
        await parar(sid)
        raise RuntimeError("se apaga")

    monkeypatch.setattr(m.runner, "stop", muere)
    m.semana = 0.69
    m.pasada()
    assert m.store.get(pausas.COLECCION, "T-1") and m.datos("T-1")["status"] == "frontier"
    m.semana = 0.1
    m.pasada()
    assert len(m.vivos()) == 1


def _runs(m: Mundo) -> list[dict[str, Any]]:
    return [d["data"] for d in m.store.list("runs")]


def test_reanudar_mientras_se_corta_no_la_deja_en_pausa(m: Mundo) -> None:
    """La pausa ya se ve antes de parar: quitada entonces, lo que paraba después no se marcaba."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    parar = m.runner.stop

    async def pulsa(sid: str) -> int:
        await automaticas.reanudar(m.nucleo, "T-1", m.ahora)
        return await parar(sid)

    m.runner.stop = pulsa  # type: ignore[method-assign]
    sola = replace(automaticas._SOLA, antes_de_parar=True)
    asyncio.run(pausas.pausar(m.store, m.runner, "T-1", m.ahora, reglas=sola))
    assert m.store.get(pausas.COLECCION, "T-1") is None
    assert [r.get("porPausa") for r in _runs(m)] == [True]
    m.pasada()
    assert len(m.vivos()) == 1


def test_lo_cortado_en_una_cerrada_que_se_reabre_vuelve_a_arrancar(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    _frenos(m, cortar=True)
    m.pasada()
    m.cambiar("T-1", status="done")
    m.semana = 0.69
    m.pasada()
    assert not m.vivos()
    m.cambiar("T-1", status="frontier", lane={"__delete__": True})
    m.semana = 0.1
    m.pasada(61)
    assert len(m.vivos()) == 1


def test_lo_que_corta_sobre_una_ya_pausada_se_suma_a_su_pausa(m: Mundo) -> None:
    """Si no se apunta, al quitarla parece que ese run lo paró la persona."""
    m.tarea("T-1")
    m.encender("web")
    _frenos(m, cortar=True)
    m.pasada()
    m.store.set(pausas.COLECCION, "T-1", {"task": "T-1", "sessions": [], "runs": []}, None)
    m.semana = 0.69
    m.pasada()
    pausa = m.store.get(pausas.COLECCION, "T-1")
    assert pausa and not m.vivos() and len(pausa["data"]["runs"]) == 1


def test_lo_que_entra_entre_apuntar_la_pausa_y_parar_tambien_se_apunta(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.store.set("sessions", "otra", {"task": "T-1", "createdAt": _iso(m.ahora)}, None)
    run = {"session": "otra", "status": "running", "createdAt": _iso(m.ahora)}
    m.store.set("runs", "r-a", run, None)
    parar = m.runner.stop

    async def entra(sid: str) -> int:
        if m.store.get("runs", "r-tarde") is None:  # en la que aún no se ha mirado
            otra = next(x for x in [d["id"] for d in m.store.list("sessions")] if x != sid)
            m.store.set("runs", "r-tarde", {**run, "session": otra}, None)
        return await parar(sid)

    m.runner.stop = entra  # type: ignore[method-assign]
    sola = replace(automaticas._SOLA, antes_de_parar=True)
    asyncio.run(pausas.pausar(m.store, m.runner, "T-1", m.ahora, reglas=sola))
    pausa = m.store.get(pausas.COLECCION, "T-1")
    assert pausa and "r-tarde" in pausa["data"]["runs"]


@pytest.mark.parametrize("quien", ["persona", "apagado"])
def test_pausar_la_que_corto_el_limite_la_deja_en_manos_de_la_persona(m: Mundo, quien: str) -> None:
    """Decía que sí y seguía sola con semana nueva. «Apagar todo» no la toca: al encender
    arrancaría por encima del límite."""
    _cortada(m, "T-1")
    if quien == "persona":
        asyncio.run(automaticas.pausar(m.nucleo, "T-1", m.ahora))
    else:
        m.semana = 0.69
        m.store.set("sessions", "chat", {"task": "T-1"}, None)
        m.store.set("runs", "rc", {"session": "chat", "status": "running"}, None)
        sesiones = m.store.get(pausas.COLECCION, "T-1")["data"]["sessions"]  # type: ignore[index]
        doc = m.store.get("sessions", "chat")
        assert doc and sesiones
        m.store.update("sessions", "chat", {"launcher": True}, doc["version"])
        asyncio.run(automaticas.apagar(m.nucleo, "total", m.ahora))
        asyncio.run(automaticas.apagar(m.nucleo, "encendido", m.ahora))
    pausa = m.store.get(pausas.COLECCION, "T-1")
    assert pausa
    if quien == "persona":
        assert (pausa["data"]["by"], pausa["data"]["motivo"]) == ("yo", automaticas.PAUSA.motivo)
        m.pasada()
        assert not m.vivos()
    else:
        assert pausa["data"]["motivo"] == automaticas.CORTE_LIMITE and not m.vivos()[1:]


def test_la_recien_tocada_dice_desde_cuando_podra_empezar(m: Mundo) -> None:
    toque = m.ahora - timedelta(hours=2)
    m.tarea("T-1", lastAction={"by": "otra-sesion", "at": _iso(toque)})
    foto = automaticas._foto(m.store, m.ahora)
    motivo = automaticas.motivo(foto, foto.tablero.tasks["T-1"], m.ahora)
    libre = (toque + timedelta(hours=24)).astimezone()
    assert motivo and f"desde las {libre:%H:%M}" in motivo


@pytest.mark.parametrize(
    ("por", "chat_desde", "chat_de", "arranca"),
    [
        # La anotó un rol y ya no hay ninguna conversación suya en marcha: no frena un día entero
        ("web-cto", None, "web-cto", True),
        # Su conversación sigue abierta desde antes de anotarla: la está trabajando
        ("web-cto", -60, "web-cto", False),
        # La de otro rol también: la nota pudo escribirla en nombre de este
        ("web-cto", -60, "web-cos", False),
        # La que tiene abierta empezó después: no es la que la anotó
        ("web-cto", -5, "web-cto", True),
        # De quien no es un rol del proyecto no se sabe si sigue: como siempre
        ("otro", None, "web-cto", False),
    ],
)
def test_una_nota_de_quien_ya_no_esta_no_frena_un_dia(
    m: Mundo, por: str, chat_desde: int | None, chat_de: str, arranca: bool
) -> None:
    hace = _iso(m.ahora - timedelta(minutes=40))
    m.tarea("T-1", updatedAt=hace, lastAction={"at": hace, "by": por, "summary": "Anotado"})
    if chat_desde is not None:
        creada = _iso(m.ahora + timedelta(minutes=chat_desde - 30))
        chat = {"scope": "web", "owner": chat_de, "createdAt": creada}
        m.store.set("sessions", "chat", chat, None)
        run = {"session": "chat", "status": "running", "createdAt": creada}
        m.store.set("runs", "r-chat", run, None)
    m.encender("web", a_la_vez=3)
    m.pasada()
    assert m.sesiones("task") == (["T-1"] if arranca else [])


def test_la_hora_que_se_anuncia_cuenta_desde_la_misma_marca_que_el_freno(m: Mundo) -> None:
    nota, toque = (_iso(m.ahora - timedelta(minutes=n)) for n in (20, 5))
    m.tarea("T-1", updatedAt=toque, lastAction={"at": nota, "by": "web-cto", "summary": "Anotado"})
    foto = automaticas._foto(m.store, m.ahora)
    motivo = automaticas.motivo(foto, foto.tablero.tasks["T-1"], m.ahora)
    libre = (m.ahora + timedelta(minutes=25)).astimezone()
    assert motivo and f"desde las {libre:%H:%M}" in motivo
