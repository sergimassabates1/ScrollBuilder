"""Que las tareas automáticas no gasten sin tope, no dejen nada en marcha sin nadie y no tapen a
las demás: con el runner falso de `test_automaticas`."""

import asyncio
import random
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import LIMITE, VIEJA, Mundo, _dar, _iso, _mundo

from bandeja import automaticas, bandeja, cancelar, i18n, runner


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    return _mundo(tmp_path)


def _por_tarea(m: Mundo) -> Counter[str]:
    return Counter(m.sesiones("task"))


def _responder(m: Mundo, tid: str, option: int | None = 0, texto: str | None = None) -> None:
    doc = m.store.get("tasks", tid)
    assert doc is not None
    asyncio.run(
        bandeja.responder(
            m.store,
            m.runner,
            tid,
            if_version=doc["version"],
            option=option,
            texto=texto,
            ahora=m.ahora,
        )
    )


def _acabar_las_de(m: Mundo, tid: str, **falla: Any) -> None:
    """Los runs de `tid` acaban como diga `falla`; los demás, bien."""
    suyas = {d["id"] for d in m.store.list("sessions") if d["data"].get("task") == tid}
    m.acabar(solo=set(m.vivos()) - suyas)
    m.acabar("failed", solo=suyas, **falla)


def _al_tope_de_trabajo(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    for _ in range(3):
        m.pasada(11)
        m.acabar("failed", error="error_max_turns")
    m.pasada(11)
    assert m.datos("T-1")["question"]["id"] == "automaticas-trabajo"


def _al_tope_de_revision(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.entregar("T-1")
    _tres_revisiones(m)


def _tres_revisiones(m: Mundo) -> None:
    for _ in range(3):
        m.pasada(11)
        m.acabar()
    m.pasada(11)
    assert m.datos("T-1")["question"]["id"] == "automaticas-revision"
    assert not m.datos("T-1")["question"].get("answer")


# --- sin tope no hay gasto, y nadie tapa la cola --------------------------------------------------


def test_la_que_no_arranca_nunca_pregunta_a_la_decima_y_no_tapa_a_las_demas(m: Mundo) -> None:
    m.tarea("T-1", priority=1)
    m.tarea("T-2", priority=2)
    m.runner.falla = {"T-1"}
    m.encender("web")
    m.pasada()
    m.pasada(16)
    assert m.datos("T-2")["status"] == "running"  # detrás de la que falló ya no va nadie
    m.acabar()
    m.cambiar("T-2", status="done")
    for _ in range(40):
        m.pasada(61)
    tarea = m.datos("T-1")
    assert tarea["status"] == "blocked-question" and "10 veces" in tarea["question"]["text"]
    assert _por_tarea(m)["T-1"] == automaticas.MAX_EN_BALDE


@pytest.mark.parametrize("error", [runner.REINICIO, LIMITE, "error del núcleo: x"])
@pytest.mark.parametrize("trabajo", [True, False])
def test_el_fallo_de_la_instalacion_tambien_tiene_tope(m: Mundo, error: str, trabajo: bool) -> None:
    m.tarea("T-1", priority=1)
    m.tarea("B-1", "blog", priority=2)
    m.encender("web", "blog")
    for _ in range(60):
        m.pasada(61)
        _acabar_las_de(m, "T-1", error=error, trabajo=trabajo)
    assert m.datos("T-1")["status"] == "blocked-question"
    assert _por_tarea(m)["T-1"] == (3 if trabajo else 10)
    assert _por_tarea(m)["B-1"] >= 1


def test_un_run_con_pasos_llego_a_trabajar(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    for _ in range(3):
        m.pasada(61)
        for d in m.store.list("runs"):
            if d["data"]["status"] == "running":
                fin = {"status": "failed", "error": LIMITE, "endedAt": _iso(m.ahora)}
                paso = {"steps": [{"type": "tool", "name": "Bash"}]}
                m.store.update("runs", d["id"], {**fin, **paso}, d["version"])
    m.pasada(61)
    assert m.datos("T-1")["status"] == "blocked-question" and _por_tarea(m)["T-1"] == 3


def test_sin_sesion_no_hay_tope(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    for _ in range(25):
        m.pasada(61)
        m.acabar("failed", error=runner.NO_INSTALADO)
    m.pasada(61)
    assert "question" not in m.datos("T-1") and _por_tarea(m)["T-1"] == 26


def test_una_tarea_grande_que_agota_la_ventana_no_se_come_la_semana(m: Mundo) -> None:
    m.tarea("GRANDE", priority=1)
    m.tarea("PEQUE", priority=2)
    m.encender("web", limite=90)
    m.semana = 0.0
    for _ in range(40):
        m.pasada(200)
        _acabar_las_de(m, "GRANDE", error=LIMITE, trabajo=True)
    assert _por_tarea(m)["GRANDE"] == 3 and _por_tarea(m)["PEQUE"] >= 1
    assert m.datos("GRANDE")["question"]["id"] == "automaticas-trabajo"


# --- nada se queda en marcha sin nadie -------------------------------------------------------------


def test_con_el_lane_reescrito_tambien_se_devuelve(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    lane = {"by": "web", "where": "chat", "note": "a medias", "beatAt": _iso(m.ahora)}
    m.cambiar("T-1", lane=lane)
    m.acabar()
    m.pasada(5)
    assert m.datos("T-1")["status"] == "running" and len(m.sesiones("task")) == 1
    m.semana = 0.99  # sin gasto, para verla devuelta
    m.pasada(6)
    tarea = m.datos("T-1")
    assert tarea["status"] == "frontier" and "lane" not in tarea
    assert tarea["deliverable"]["verdict"] == "parcial"
    assert automaticas._foto(m.store, m.ahora).cuenta_trabajo("T-1").intentos == 1


def test_con_su_cambio_ya_en_main_espera_la_revision_y_no_vuelve_a_la_cola(m: Mundo) -> None:
    """Si falla, se rehace desde cero un trabajo que ya está publicado y solo falta revisar."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    git = {"fase": "integrado", "directos": [{"repo": "ana/web", "sha": "a" * 40, "at": VIEJA}]}
    m.cambiar("T-1", lane={"by": "web", "note": "a medias", "beatAt": _iso(m.ahora)}, git=git)
    m.acabar()
    m.semana = 0.99  # sin gasto, para verla devuelta
    m.pasada(60)
    assert m.datos("T-1")["status"] == "running"


def test_la_tarea_del_usuario_que_marco_en_marcha_no_se_toca(m: Mundo) -> None:
    _al_tope_de_trabajo(m)
    _responder(m, "T-1", option=1)
    m.acabar()
    m.pasada(11)
    accion = {"at": _iso(m.ahora), "by": "yo", "summary": "en marcha"}
    m.cambiar("T-1", status="running", lastAction=accion)  # él, desde la web
    m.pasada(600)
    assert m.datos("T-1")["status"] == "running"


@pytest.mark.parametrize("clase", ["trabajo", "revision"])
@pytest.mark.parametrize("opcion", [0, 1])
def test_cada_opcion_de_las_preguntas_tiene_salida(m: Mundo, clase: str, opcion: int) -> None:
    """La conversación contesta y no cambia el estado: el peor caso."""
    (_al_tope_de_trabajo if clase == "trabajo" else _al_tope_de_revision)(m)
    antes = len(m.sesiones("task")) + len(m.sesiones("review"))
    _responder(m, "T-1", option=opcion)
    assert m.datos("T-1")["owner"] == "yo"
    m.acabar()
    for _ in range(20):
        m.pasada(60)
    tarea = m.datos("T-1")
    assert (tarea["status"], tarea["owner"]) == ("frontier", "yo")
    assert len(m.sesiones("task")) + len(m.sesiones("review")) == antes
    _dar(m, "T-1")  # y se la puede volver a dar, con la cuenta nueva
    m.pasada()
    assert m.datos("T-1")["status"] == "running"


def test_si_la_conversacion_la_da_por_hecha_asi_se_queda(m: Mundo) -> None:
    _al_tope_de_revision(m)
    _responder(m, "T-1", option=1)
    m.cambiar("T-1", status="done")
    m.acabar()
    m.pasada(600)
    assert m.datos("T-1")["status"] == "done"


@pytest.mark.parametrize("idioma", ["es", "en"])
@pytest.mark.parametrize("clase", ["trabajo", "revision"])
def test_cancelar_la_tarea_la_cancela_la_app_sin_llamar_a_claude(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, clase: str, idioma: str
) -> None:
    """SB-643: se le pedía a una conversación y, si no lo hacía, la tarea volvía a la cola."""
    (_al_tope_de_trabajo if clase == "trabajo" else _al_tope_de_revision)(m)
    if idioma == "en":  # la pregunta quedó en español y la app se cambió después
        monkeypatch.setattr(i18n, "_idioma", "en")
    lanzados = len(m.runner.lanzados)
    _responder(m, "T-1", option=2, texto="ya no hace falta")
    for _ in range(20):
        m.pasada(60)
    tarea = m.datos("T-1")
    assert tarea["status"] == "cancelled" and len(m.runner.lanzados) == lanzados
    assert tarea["cancelada"]["motivo"] == "ya no hace falta"
    assert tarea["qlog"][-1]["answer"] == "Cancelar la tarea · ya no hace falta"


def test_reabrir_la_cancelada_en_la_pregunta_no_la_relanza_ni_repite_la_pregunta(m: Mundo) -> None:
    _al_tope_de_trabajo(m)
    m.cambiar("T-1", snoozeUntil=_iso(m.ahora + timedelta(days=30)))  # la contesta desde la ficha
    _responder(m, "T-1", option=2)
    assert "snoozeUntil" not in m.datos("T-1")
    cancelar.reabrir(m.store, "T-1", m.ahora)
    m.pasada(600)
    assert (m.datos("T-1")["status"], m.datos("T-1")["owner"]) == ("frontier", "yo")
    _dar(m, "T-1")
    m.pasada()
    assert m.datos("T-1")["status"] == "running"  # con la cuenta de intentos nueva


def test_la_opcion_de_cancelar_de_otra_pregunta_sigue_yendo_a_su_conversacion(m: Mundo) -> None:
    """Solo la de un tope es nuestra: en la que escribe Claude, cancelar puede llevar más pasos."""
    _al_tope_de_trabajo(m)
    q = {**m.datos("T-1")["question"], "id": "q-1"}
    m.cambiar("T-1", question=q)
    lanzados = len(m.runner.lanzados)
    _responder(m, "T-1", option=2)
    assert m.datos("T-1")["status"] == "running" and len(m.runner.lanzados) == lanzados + 1


def test_la_respuesta_abre_otra_cuenta_de_revisiones_y_vuelve_a_preguntar(m: Mundo) -> None:
    _al_tope_de_revision(m)
    for vuelta in (1, 2):
        _responder(m, "T-1", option=None, texto="arregla lo que falta y entrega")
        lane = {"by": "web", "note": "x", "beatAt": _iso(m.ahora), "entregada": _iso(m.ahora)}
        m.cambiar("T-1", lane=lane)
        m.acabar()
        _tres_revisiones(m)
        assert len(m.sesiones("review")) == 3 * (vuelta + 1)


def test_la_respuesta_abre_otra_cuenta_de_intentos(m: Mundo) -> None:
    _al_tope_de_trabajo(m)
    _responder(m, "T-1", option=None, texto="vuelve a intentarlo")
    m.cambiar("T-1", status="frontier")  # la conversación la devuelve a la cola
    m.acabar()
    m.pasada(600)
    assert len(m.sesiones("task")) == 3  # no hay cuarto intento sin que él la vuelva a dar
    assert m.datos("T-1")["owner"] == "yo"
    _dar(m, "T-1")
    m.pasada()
    assert m.datos("T-1")["status"] == "running" and len(m.sesiones("task")) == 4


def test_dimelo_antes_de_tocar_nada_no_relanza_aunque_la_suelte(m: Mundo) -> None:
    _al_tope_de_trabajo(m)
    _responder(m, "T-1", option=0)
    m.cambiar("T-1", status="frontier")  # como dice la skill al soltarla
    m.acabar()
    m.pasada(600)
    tarea = m.datos("T-1")
    assert (tarea["status"], tarea["owner"]) == ("frontier", "yo")
    assert len(m.sesiones("task")) == 3


# --- la que retomó otro -----------------------------------------------------------------------------


def _soltada(m: Mundo, estado: str = "failed") -> None:
    """Una tarea que se lanzó sola y volvió a la cola; el gasto queda frenado."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.acabar(estado, error="error_max_turns" if estado == "failed" else None)
    m.semana = 0.99
    m.pasada(11)


def _retomar(m: Mundo, **lane: Any) -> None:
    """Otro (una terminal, un chat) la toma."""
    at = _iso(m.ahora)
    m.cambiar(
        "T-1",
        status="running",
        lane={"by": "web", "where": "terminal", "note": "a mano", "beatAt": at, **lane},
        updatedAt=at,
        lastAction={"at": at, "by": "web", "summary": "sigo yo"},
    )


@pytest.mark.parametrize("antes", ["failed", "stopped"])
@pytest.mark.parametrize("chat", [None, "sin tarea, vivo", "de la tarea, callado"])
def test_la_que_retomo_otro_espera_las_24_horas(m: Mundo, antes: str, chat: str | None) -> None:
    _soltada(m, antes)
    m.pasada(1)
    if chat:
        tarea = {} if "sin tarea" in chat else {"task": "T-1"}
        estado = "running" if "vivo" in chat else "done"
        m.store.set("sessions", "chat", {"scope": "web", **tarea}, None)
        run = {"session": "chat", "status": estado, "createdAt": _iso(m.ahora)}
        m.store.set("runs", "rchat", {**run, "endedAt": _iso(m.ahora)}, None)
    _retomar(m)
    m.semana = 0.1
    for _ in range(23):
        m.pasada(60)
    assert m.datos("T-1")["lane"]["note"] == "a mano" and len(m.sesiones("task")) == 1
    m.semana = 0.99
    m.pasada(61)  # sin latido en 24 h ya no la tiene nadie
    assert m.datos("T-1")["status"] == "frontier"


@pytest.mark.parametrize("latido", [{"beatAt": None}, {"beatAt": 5}, {"beatAt": "ayer"}])
def test_sin_latido_legible_valen_los_10_minutos(m: Mundo, latido: dict[str, Any]) -> None:
    _soltada(m)
    _retomar(m, **latido)
    m.pasada(11)
    assert m.datos("T-1")["status"] == "frontier"


def test_una_cerrada_entre_la_lectura_y_la_escritura_se_queda_cerrada(
    m: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.acabar()
    m.semana = 0.99
    leer = automaticas._Pasada._mirar

    async def y_se_cierra(self: Any) -> Any:
        foto = await leer(self)
        monkeypatch.setattr(automaticas._Pasada, "_mirar", leer)
        m.cambiar("T-1", status="done", lane={"__delete__": True})
        return foto

    monkeypatch.setattr(automaticas._Pasada, "_mirar", y_se_cierra)
    m.pasada(11)
    assert m.datos("T-1")["status"] == "done" and "deliverable" not in m.datos("T-1")


# --- el invariante, con tableros al azar -----------------------------------------------------------


@pytest.mark.parametrize("semilla", range(12))
def test_al_azar_nada_queda_en_marcha_y_las_sesiones_tienen_tope(
    tmp_path: Path, semilla: int
) -> None:
    r = random.Random(semilla)
    m = _mundo(tmp_path)
    for i in range(4):
        m.tarea(f"T-{i}", r.choice(["web", "blog"]), priority=r.choice([1, 2, None]))
    m.runner.falla = {f"T-{i}" for i in range(4) if r.random() < 0.15}
    m.encender("web", "blog", a_la_vez=r.choice([1, 2, 3]))
    errores = [None, "error_max_turns", LIMITE, runner.REINICIO, "error del núcleo: x"]
    respuestas = 0
    suyos: set[str] = set()  # los runs que escribió la persona en una conversación del lanzador
    ajenas: dict[str, tuple[datetime, int]] = {}  # tarea → latido de otro y trabajos que llevaba

    def ruido() -> None:
        """Lo que hace quien trabaja, quien revisa, el usuario u otro que la retoma."""
        nonlocal respuestas
        m.runner.reloj += timedelta(minutes=1)  # después de lo que acaban de cerrar los runs
        vivas = set()
        for sid in m.vivos():
            sesion = m.store.get("sessions", sid)
            assert sesion is not None
            vivas.add(sesion["data"].get("task"))
        conversaciones = [
            d
            for d in m.store.list("sessions")
            if d["data"].get("task") and d["id"] not in m.vivos()
        ]
        tid = f"T-{r.randrange(4)}"
        if r.random() < 0.06 and tid not in m.runner.falla:  # abre su chat sobre una tarea
            sid = f"z{len(m.store.list('sessions')):03d}"
            datos = {"scope": m.datos(tid)["scope"], "task": tid, "createdAt": _iso(m.ahora)}
            m.store.set("sessions", sid, datos, None)
            asyncio.run(m.runner.start(sid, "miremos esto"))
            suyos.add(f"r-{sid}-{len(m.runner.lanzados):02d}")
        if conversaciones and r.random() < 0.1:
            d = r.choice(conversaciones)
            if d["data"]["task"] not in m.runner.falla:
                asyncio.run(m.runner.start(d["id"], "mejor así"))
                suyos.add(f"r-{d['id']}-{len(m.runner.lanzados):02d}")
        for i in range(4):
            tid = f"T-{i}"
            t = m.datos(tid)
            otro = tid not in vivas and t["owner"] != "yo"
            q = t.get("question") or {}
            contesta = t["status"] == "blocked-question" and not q.get("answer")
            if contesta and tid not in m.runner.falla and r.random() < 0.3:
                respuestas += 1
                ajenas.pop(tid, None)
                _responder(m, tid, option=r.choice([0, 1, 2]))
            elif t["status"] == "running" and (otro or tid in vivas) and r.random() < 0.25:
                lane: dict[str, Any] = {"by": "web", "beatAt": _iso(m.ahora)}
                ajenas.pop(tid, None)
                if r.random() < 0.5:
                    lane["entregada"] = _iso(m.ahora)
                elif otro:
                    ajenas[tid] = (m.ahora, _por_tarea(m)[tid])
                m.cambiar(tid, lane=lane)
            elif t["status"] == "frontier" and otro and r.random() < 0.1:
                ajenas[tid] = (m.ahora, _por_tarea(m)[tid])
                at = _iso(m.ahora)
                accion = {"at": at, "by": "web", "summary": "sigo yo"}
                lane = {"by": "web", "beatAt": at}
                m.cambiar(tid, status="running", lane=lane, lastAction=accion, updatedAt=at)
            elif t["status"] == "running" and r.random() < 0.05:
                ajenas.pop(tid, None)
                m.cambiar(tid, status="done")

    def respetadas() -> None:
        """Con latido ajeno de menos de 24 h, ni se le quita ni se lanza otra encima."""
        for tid, (at, trabajos) in ajenas.items():
            if m.ahora - at < timedelta(hours=24):
                t = m.datos(tid)
                assert t["status"] == "running" and t["lane"]["beatAt"] == _iso(at), (tid, t)
                assert _por_tarea(m)[tid] == trabajos, tid

    def pasada(minutos: int) -> None:
        """Con un run suyo de menos de 24 h, ni se le quita la tarea ni se lanza otra encima."""
        antes = {f"T-{i}": m.datos(f"T-{i}")["status"] for i in range(4)}
        entregadas = {t for t in antes if "entregada" in (m.datos(t).get("lane") or {})}
        m.pasada(minutos)
        sesiones = {d["id"]: d["data"] for d in m.store.list("sessions")}
        ultimo: dict[str, dict[str, Any]] = {}  # tarea → su último run
        for d in sorted(m.store.list("runs"), key=lambda d: str(d["data"].get("endedAt") or "")):
            if d["id"] in suyos and d["data"].get("endedAt"):
                ultimo[sesiones[d["data"]["session"]]["task"]] = d["data"]
        for tid, run in ultimo.items():
            if run["status"] == "stopped":  # su parada no caduca: no se le lanza trabajo encima
                desde = datetime.fromisoformat(run["endedAt"])
                for x in sesiones.values():
                    if x.get("launcher") and x["task"] == tid:
                        assert datetime.fromisoformat(x["createdAt"]) <= desde, tid
        for d in m.store.list("runs"):
            fin = d["data"].get("endedAt")
            if d["id"] not in suyos or not fin:
                continue
            desde = datetime.fromisoformat(fin)
            if m.ahora - desde >= timedelta(hours=24):
                continue
            tid = sesiones[d["data"]["session"]]["task"]
            if tid not in entregadas:  # la revisión parada sí la devuelve
                assert not (antes[tid] == "running" and m.datos(tid)["status"] == "frontier"), tid
            for s in sesiones.values():
                if s.get("launcher") and s["task"] == tid:
                    assert datetime.fromisoformat(s["createdAt"]) <= desde, tid
        respetadas()

    def acabar() -> None:
        for sid in m.vivos():
            if r.random() < 0.7:
                error = r.choice(errores)
                m.acabar(
                    "failed" if error else r.choice(["done", "done", "stopped"]),
                    solo=[sid],
                    error=error,
                    trabajo=r.random() < 0.6,
                )

    for _ in range(80):
        pasada(r.choice([1, 11, 61]))
        acabar()
        ruido()
    m.runner.falla = set()
    for _ in range(250):  # nadie contesta ni escribe ya, y todo run acaba
        pasada(61)
        acabar()
    m.acabar()
    for _ in range(3):
        m.pasada(61)
        m.acabar()
    foto = automaticas._foto(m.store, m.ahora)
    for i in range(4):
        tid = f"T-{i}"
        assert not (m.datos(tid)["status"] == "running" and foto.lanzada(tid)), m.datos(tid)
        # Cada cuenta (la primera y una por respuesta): 3 o 10 trabajos, y sus revisiones
        assert len(foto.de_tarea.get(tid, [])) <= (1 + respuestas) * 13 * 14
    quietas = len(m.store.list("sessions"))
    for _ in range(20):
        m.pasada(61)
        m.acabar()
    assert len(m.store.list("sessions")) == quietas


# --- lo mal escrito y el orden ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "malo",
    [
        {"labels": 5},
        {"blockedBy": 5},
        {"lastAction": "x"},
        {"epic": ["a"]},
        {"timeline": "x"},
        {"title": {"a": 1}},
        {"lane": "x"},
        {"question": "hola"},
        {"desc": 3},
        {"scope": ["web"]},
    ],
)
def test_una_tarea_mal_escrita_no_para_a_las_demas(m: Mundo, malo: dict[str, Any]) -> None:
    m.tarea("T-1", priority=1, **malo)
    m.tarea("T-2", priority=2)
    m.encender("web", a_la_vez=3)
    m.pasada()
    assert m.datos("T-2")["status"] == "running"


def test_la_que_fallo_va_detras_de_las_de_cualquier_proyecto(m: Mundo) -> None:
    m.tarea("T-1", priority=1)
    m.encender("web", "blog")
    m.pasada()
    m.acabar("failed", error="error_max_turns")
    m.tarea("B-1", "blog", priority=3, createdAt=VIEJA)
    m.semana = 0.99
    m.pasada(20)  # se devuelve sin arrancar nada
    m.semana = 0.1
    m.pasada(1)
    assert m.sesiones("task") == ["T-1", "B-1"]


# --- la persona escribe en la conversación del lanzador --------------------------------------------


def _escribe(m: Mundo, sid: str, texto: str = "mejor hazlo así", **como: Any) -> None:
    """«Hablar de esta tarea» reabre esa conversación."""
    m.runner.reloj += timedelta(minutes=2)
    asyncio.run(m.runner.start(sid, texto, **como))


@pytest.mark.parametrize("acaba", ["done", "failed"])
def test_lo_que_la_persona_escribe_en_la_conversacion_no_es_automatico(
    m: Mundo, acaba: str
) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sid = m.runner.lanzados[0][0]
    m.acabar("stopped")
    _escribe(m, sid)
    m.acabar(acaba, error="error_max_turns" if acaba == "failed" else None)
    for _ in range(23):
        m.pasada(60)
    assert m.datos("T-1")["status"] == "running" and len(m.sesiones("task")) == 1
    assert (
        automaticas._foto(m.store, m.ahora).cuenta_trabajo("T-1").intentos == 1
    )  # el suyo no cuenta
    m.pasada(61)
    assert m.datos("T-1")["status"] == "frontier"  # pasadas 24 h, a la lista; parada, no sola
    m.pasada(61)
    assert len(m.sesiones("task")) == 1


def test_con_la_tarea_en_la_lista_tampoco_se_lanza_encima(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sid = m.runner.lanzados[0][0]
    m.acabar("failed", error="error_max_turns")
    m.semana = 0.99
    m.pasada(11)
    _escribe(m, sid)
    m.acabar()
    m.semana = 0.1
    m.pasada(60)
    assert m.datos("T-1")["status"] == "frontier" and len(m.sesiones("task")) == 1
    m.pasada(60 * 24)
    assert len(m.sesiones("task")) == 2


def test_volver_a_darsela_la_libera_antes(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sid = m.runner.lanzados[0][0]
    m.acabar("failed", error="error_max_turns")
    m.semana = 0.99
    m.pasada(11)
    _escribe(m, sid)
    m.acabar()
    m.runner.reloj += timedelta(minutes=1)
    m.cambiar("T-1", dadaAt=_iso(m.ahora))
    m.semana = 0.1
    m.pasada()
    assert len(m.sesiones("task")) == 2


def test_en_la_de_revision_tambien(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.entregar("T-1")
    m.pasada()
    sid = m.runner.lanzados[-1][0]
    m.acabar("stopped")
    _escribe(m, sid)
    m.acabar()
    for _ in range(23):
        m.pasada(60)
    assert m.datos("T-1")["status"] == "running" and len(m.sesiones("review")) == 1
    assert automaticas._foto(m.store, m.ahora).cuenta_revision("T-1").intentos == 1
    m.pasada(61)
    tarea = m.datos("T-1")  # pasadas 24 h: la revisión la paró, queda para la persona
    assert (tarea["status"], tarea["owner"]) == ("frontier", "yo")


def test_si_su_conversacion_entrega_se_revisa_sin_esperar(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sid = m.runner.lanzados[0][0]
    m.acabar("stopped")
    _escribe(m, sid)
    m.entregar("T-1")
    m.pasada(11)
    assert len(m.sesiones("review")) == 1


@pytest.mark.parametrize(
    "como", [{"origen": "reinicio"}, {"origen": "reanudar-auto"}, {"origen": "permiso"}]
)
def test_lo_que_sigue_solo_a_un_run_automatico_son_10_minutos(
    m: Mundo, como: dict[str, str]
) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sid = m.runner.lanzados[0][0]
    m.acabar("failed", error=runner.REINICIO)
    _escribe(m, sid, runner.CONTINUAR, **como)
    m.acabar()
    m.semana = 0.99
    m.pasada(11)
    assert m.datos("T-1")["status"] == "frontier"


def test_el_corte_de_un_run_de_la_persona_sigue_siendo_suyo(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sid = m.runner.lanzados[0][0]
    m.acabar()
    _escribe(m, sid)
    m.acabar("failed", error=runner.REINICIO)
    _escribe(m, sid, runner.CONTINUAR, origen="reinicio")
    m.acabar()
    m.pasada(60)
    assert m.datos("T-1")["status"] == "running"


@pytest.mark.parametrize(("opcion", "texto", "suyo"), [(0, None, False), (None, "otra cosa", True)])
def test_contestar_con_botones_continua_el_run(
    m: Mundo, opcion: int | None, texto: str | None, suyo: bool
) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    pregunta = {"id": "q1", "to": "yo", "text": "¿Cuál?", "options": ["A", "B"]}
    m.cambiar("T-1", status="blocked-question", question=pregunta)
    m.acabar()
    _responder(m, "T-1", option=opcion, texto=texto)
    m.acabar()
    m.semana = 0.99
    m.pasada(11)
    assert m.datos("T-1")["status"] == ("running" if suyo else "frontier")


def test_contestado_en_un_chat_suyo_tambien_tiene_salida(m: Mundo) -> None:
    _al_tope_de_trabajo(m)
    m.store.set(
        "sessions", "zchat", {"scope": "web", "task": "T-1", "createdAt": _iso(m.ahora)}, None
    )
    _responder(m, "T-1")
    m.runner.reloj += timedelta(minutes=2)
    at = _iso(m.ahora)  # la conversación apunta un hito y acaba
    lane = {"by": "web", "beatAt": at}
    m.cambiar("T-1", lane=lane, lastAction={"at": at, "by": "web", "summary": "."})
    m.runner.reloj += timedelta(minutes=1)
    m.acabar()
    for _ in range(30):
        m.pasada(60)
    tarea = m.datos("T-1")
    assert (tarea["status"], tarea["owner"]) == ("frontier", "yo")


# --- su propio chat sobre la tarea ----------------------------------------------------------------


def _su_chat(m: Mundo, sid: str = "chat", tid: str = "T-1") -> str:
    """Un chat que abrió la persona sobre la tarea y que no apunta el `lane`."""
    m.store.set("sessions", sid, {"scope": "web", "task": tid, "createdAt": _iso(m.ahora)}, None)
    return sid


def test_su_chat_sobre_una_tarea_sin_lanzar_da_24_horas(m: Mundo) -> None:
    m.tarea("T-1")
    _escribe(m, _su_chat(m))
    m.encender("web")
    m.pasada(20)
    m.acabar()
    m.pasada()
    assert m.datos("T-1")["status"] == "frontier"
    for _ in range(23):
        m.pasada(60)
    assert not m.sesiones("task")
    m.pasada(61)
    assert m.sesiones("task") == ["T-1"]


@pytest.mark.parametrize("como", ["done", "stopped"])
def test_su_chat_sobre_una_ya_lanzada(m: Mundo, como: str) -> None:
    _soltada(m)
    _escribe(m, _su_chat(m))
    m.acabar(como)
    m.semana = 0.1
    m.pasada(60)
    assert len(m.sesiones("task")) == 1
    m.pasada(60 * 25)
    assert len(m.sesiones("task")) == (2 if como == "done" else 1)  # parada: no sola
    m.runner.reloj += timedelta(minutes=1)
    if como == "stopped":
        m.cambiar("T-1", dadaAt=_iso(m.ahora))
        m.pasada()
        assert len(m.sesiones("task")) == 2


def test_darsela_tras_hablarla_en_un_chat_sale_enseguida(m: Mundo) -> None:
    m.encender("web")
    m.tarea("T-1", owner="yo")
    _escribe(m, _su_chat(m))
    m.runner.reloj += timedelta(minutes=1)
    _dar(m, "T-1")  # el chat aún contesta
    m.pasada()
    m.acabar()
    m.pasada()
    assert m.sesiones("task") == ["T-1"]


@pytest.mark.parametrize("donde", ["lanzador", "chat"])
def test_parar_su_run_es_una_pausa(m: Mundo, donde: str) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sid = m.runner.lanzados[0][0]
    m.acabar()
    _escribe(m, sid if donde == "lanzador" else _su_chat(m))
    m.acabar("stopped")
    for _ in range(60):
        m.pasada(60)
    assert m.datos("T-1")["status"] == "frontier" and len(m.sesiones("task")) == 1
    m.runner.reloj += timedelta(minutes=1)
    _dar(m, "T-1", claude=False)
    m.runner.reloj += timedelta(minutes=1)
    _dar(m, "T-1")
    m.pasada()
    assert len(m.sesiones("task")) == 2


@pytest.mark.parametrize("como", ["done", "stopped"])
def test_con_su_chat_no_se_revisa_encima(m: Mundo, como: str) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.entregar("T-1")
    _escribe(m, _su_chat(m))
    m.acabar(como)
    for _ in range(23):
        m.pasada(60)
    assert not m.sesiones("review") and m.datos("T-1")["status"] == "running"
    m.pasada(61)
    tarea = m.datos("T-1")
    if como == "done":
        assert m.sesiones("review") == ["T-1"]
    else:
        assert (tarea["status"], tarea["owner"]) == ("frontier", "yo")
        assert not m.sesiones("review")


def test_su_tarea_en_marcha_a_mano_no_se_toca_por_hablarla_en_un_chat(m: Mundo) -> None:
    _soltada(m)
    _dar(m, "T-1", claude=False)
    m.runner.reloj += timedelta(minutes=1)
    accion = {"at": _iso(m.ahora), "by": "yo", "summary": "en marcha"}
    m.cambiar("T-1", status="running", lastAction=accion)
    _escribe(m, _su_chat(m))
    m.acabar()
    m.pasada(60 * 30)
    assert m.datos("T-1")["status"] == "running"


# --- la ficha siempre tiene salida ------------------------------------------------------------


def _salidas(m: Mundo, tid: str) -> tuple[bool, bool]:
    s = automaticas.salidas(m.store, m.nucleo.cfg, tid, m.ahora)
    return s["pausa"], s["suelta"]


@pytest.mark.parametrize("minutos", [1, 60])  # aún en marcha, y ya devuelta a la lista
def test_la_que_paro_sigue_con_un_toque(m: Mundo, minutos: int) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    assert _salidas(m, "T-1") == (False, False)  # trabajando: nada que ofrecer
    m.acabar("stopped")
    m.pasada(minutos)
    assert _salidas(m, "T-1")[0]
    m.runner.reloj += timedelta(minutes=1)
    _dar(m, "T-1")  # «Que siga Claude»
    assert m.datos("T-1")["status"] == "frontier" and _salidas(m, "T-1") == (False, False)
    m.pasada()
    assert len(m.sesiones("task")) == 2


@pytest.mark.parametrize("claude", [True, False])
def test_la_que_el_chat_de_la_persona_deja_en_marcha_tiene_salida(m: Mundo, claude: bool) -> None:
    m.tarea("T-1")
    sid = m.runner.new_session("web", "Tarea T-1", "T-1", "web")
    _escribe(m, sid)
    m.cambiar("T-1", status="running", lane={"by": "web", "bandejaSession": sid})
    assert _salidas(m, "T-1") == (False, False)  # el chat sigue en ello
    with pytest.raises(automaticas.NoSePuede):
        _dar(m, "T-1", claude=claude)
    m.acabar()
    assert _salidas(m, "T-1") == (False, True)
    _dar(m, "T-1", claude=claude)
    tarea = m.datos("T-1")
    assert (tarea["status"], tarea["owner"]) == ("frontier", "web" if claude else "yo")
    assert "lane" not in tarea and tarea["timeline"][-1]["status"] == "frontier"


@pytest.mark.parametrize(
    "lane",
    [{"by": "web", "entregada": VIEJA}, {"by": "web", "session": "de-un-terminal"}],
)
def test_la_entregada_o_la_de_otro_no_se_suelta(m: Mundo, lane: dict[str, str]) -> None:
    m.tarea("T-1")
    sid = m.runner.new_session("web", "Tarea T-1", "T-1", "web")
    _escribe(m, sid)
    m.acabar("stopped")
    m.cambiar("T-1", status="running", lane=lane)
    assert _salidas(m, "T-1") == (False, False)
    with pytest.raises(automaticas.NoSePuede):
        _dar(m, "T-1", claude=False)


def test_darsela_en_el_mismo_segundo_en_que_escribio_no_hace_esperar(m: Mundo) -> None:
    m.tarea("T-1", owner="yo")
    m.encender("web")
    sid = m.runner.new_session("web", "Tarea T-1", "T-1", "web")
    rid = asyncio.run(m.runner.start(sid, "hazlo"))
    m.acabar()
    doc = m.store.get("runs", rid)  # el runner real apunta milisegundos; el falso, no
    assert doc is not None
    con_ms = m.ahora.strftime("%Y-%m-%dT%H:%M:%S.100Z")
    m.store.update("runs", rid, {"createdAt": con_ms, "endedAt": con_ms}, doc["version"])
    m.runner.reloj = m.runner.reloj.replace(microsecond=600_000)
    _dar(m, "T-1")
    m.pasada()
    assert len(m.sesiones("task")) == 1
