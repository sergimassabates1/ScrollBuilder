"""Pausa, foco, veto y pausa de una tarea en las tareas automáticas."""

import asyncio
import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, _mundo
from test_automaticas_web import _cliente

from bandeja import atascos, automaticas, bloqueos, cli_tablero, directivas, directo, i18n, pausas
from bandeja.cli import main
from bandeja.directo_mandos import pausadas
from bandeja.extensiones import Extension
from bandeja.store import Store


@pytest.fixture
def m(tmp_path: Path) -> Mundo:
    mundo = _mundo(tmp_path)
    mundo.encender("web", a_la_vez=3)
    return mundo


def _poner(m: Mundo, **datos: Any) -> str:
    doc = directivas.crear(m.store, {"scope": "web", "cita": "x", **datos}, m.ahora, "yo")
    return str(doc["id"])


def _motivos(m: Mundo) -> dict[str, str]:
    return {f["id"]: f["motivo"] for f in automaticas.resumen(m.nucleo, m.ahora)["frenadas"]}


@pytest.mark.parametrize(
    ("cambios", "motivo"),
    [({"todo": True}, "todo en pausa"), ({"scopes": ["web"]}, "proyecto en pausa")],
)
def test_en_pausa_no_empieza_nada_y_lo_dice(m: Mundo, cambios: dict[str, Any], motivo: str) -> None:
    """Si la pausa no frena, se gasta suscripción en lo que la persona paró."""
    m.tarea("T-1")
    bloqueos.guardar(m.store, cambios, m.ahora, "yo", m.nucleo.cfg.scopes)
    assert not m.pasada()
    assert _motivos(m) == {"T-1": motivo}
    bloqueos.guardar(m.store, {"todo": False, "scopes": []}, m.ahora, "yo", [])
    assert m.pasada() and m.sesiones("task") == ["T-1"]


def test_en_pausa_la_entrega_se_sigue_revisando(m: Mundo) -> None:
    """Si la pausa corta las revisiones, lo ya hecho se queda sin cerrar."""
    m.tarea("T-1")
    m.pasada()
    bloqueos.guardar(m.store, {"todo": True}, m.ahora, "yo", [])
    m.entregar("T-1")
    assert m.pasada() and m.sesiones("review") == ["T-1"]


def test_foco_y_veto_deciden_que_arranca(m: Mundo) -> None:
    """Si el foco o el veto no se miran, arranca justo lo que la persona dijo que no."""
    for gid in ("g-si", "g-no"):
        m.store.set("goals", gid, {"scope": "web", "type": "goal", "title": gid}, None)
    m.tarea("FUERA", goal="g-no")
    m.tarea("LEGAL", goal="g-si", area="legal")
    m.tarea("DENTRO", goal="g-si")
    m.tarea("ANTES", goal="g-no")  # la espera una del foco: la desbloquea
    m.tarea("LUEGO", goal="g-si", blockedBy=["ANTES"])
    foco = _poner(m, tipo="foco", objetivos=["g-si"])
    _poner(m, tipo="veto", areas=["legal"])
    assert _motivos(m) == {
        "FUERA": "este proyecto está centrado en «g-si»",
        "LEGAL": "no se toca el área Legal",
        "LUEGO": "espera a ANTES «Tarea ANTES»",
    }
    m.pasada()
    assert sorted(m.sesiones("task")) == ["ANTES", "DENTRO"]
    directivas.retirar(m.store, foco, "ya", m.ahora, "yo")
    assert "FUERA" not in _motivos(m)


def test_solo_lo_prioritario_deja_esperando_a_lo_demas(m: Mundo) -> None:
    """Si no se mira, se gasta en lo secundario; si no mira la cadena, lo urgente no llega nunca."""
    m.tarea("URGENTE", priority=1, blockedBy=["MEDIO"])
    m.tarea("MEDIO", priority=4, blockedBy=["PASO"])
    m.tarea("PASO", priority=4)
    m.tarea("YA", priority=1, status="done", blockedBy=["NORMAL"])  # cerrada: no tira de nada
    m.tarea("ALTA", priority=2)
    m.tarea("NORMAL", priority=3)
    m.tarea("SIN", goal=None)
    bloqueos.fijar_prioritarias(m.store, "otro", True, m.ahora, "yo")
    assert "NORMAL" not in _motivos(m)  # el de otro proyecto no cuenta
    bloqueos.fijar_prioritarias(m.store, "web", True, m.ahora, "yo")
    motivo = "este proyecto va solo con lo prioritario"
    assert _motivos(m) == {
        "URGENTE": "espera a MEDIO «Tarea MEDIO»",
        "MEDIO": "espera a PASO «Tarea PASO»",
        "NORMAL": motivo,
        "SIN": motivo,
    }
    m.pasada()
    assert sorted(m.sesiones("task")) == ["ALTA", "PASO"]
    bloqueos.fijar_prioritarias(m.store, "web", False, m.ahora, "yo")
    assert "NORMAL" not in _motivos(m)
    assert bloqueos.solo_prioritarias(m.store) == {"otro"}


def test_solo_lo_prioritario_por_la_web(tmp_path: Path) -> None:
    c, csrf = _cliente(tmp_path)
    ruta = "/api/automaticas/prioritario"
    si = {"scope": "web", "activo": True}
    assert c.put(ruta, json=si).status_code == 403  # sin CSRF
    assert c.put(ruta, json=si, headers=csrf).json()["proyectos"][0]["soloPrioritario"] is True
    no = {"scope": "web", "activo": False}
    assert c.put(ruta, json=no, headers=csrf).json()["proyectos"][0]["soloPrioritario"] is False
    for malo in ({"scope": "nada", "activo": True}, {"scope": "web", "activo": "sí"}):
        assert c.put(ruta, json=malo, headers=csrf).status_code == 400


def test_un_objetivo_en_pausa_para_sus_tareas(m: Mundo) -> None:
    """Si la pausa de un objetivo no baja a sus hijos, sus tareas arrancan igual."""
    m.store.set("goals", "mes", {"scope": "web", "type": "goal"}, None)
    m.store.set("goals", "semana", {"scope": "web", "type": "goal", "parent": "mes"}, None)
    m.tarea("T-1", goal="semana")
    _poner(m, tipo="pausa", objetivos=["mes"])
    assert not m.pasada()
    assert _motivos(m) == {"T-1": "«mes» está parado"}


@pytest.mark.parametrize(
    ("estado", "motivo"),
    [
        ("abandonado", "el objetivo «Ferias» está abandonado"),
        ("sustituido", "el objetivo «Ferias» se sustituyó por otro"),
        ("propuesto", None),
        ("activo", None),
    ],
)
def test_un_objetivo_que_ya_no_sigue_para_sus_tareas(
    m: Mundo, estado: str, motivo: str | None
) -> None:
    """Si no paran, se gasta en lo que la persona dejó; ni un foco que aún lo nombre las suelta."""
    mes = {"scope": "web", "type": "goal", "title": "Ferias", "status": estado}
    m.store.set("goals", "mes", mes, None)
    m.store.set("goals", "semana", {"scope": "web", "type": "goal", "parent": "mes"}, None)
    m.tarea("T-HIJO", goal="semana")
    m.tarea("T-MES", goal="mes")
    _poner(m, tipo="foco", objetivos=["mes"])
    esperado = {"T-MES": motivo} if motivo else {}
    assert {k: v for k, v in _motivos(m).items() if k == "T-MES"} == esperado
    m.store.delete("directivas", "dir-web-1", m.store.get("directivas", "dir-web-1")["version"])
    assert _motivos(m) == ({"T-MES": motivo, "T-HIJO": motivo} if motivo else {})
    m.pasada()
    assert sorted(m.sesiones("task")) == ([] if motivo else ["T-HIJO", "T-MES"])


def test_una_tarea_sin_objetivo_no_se_queda_fuera_en_silencio(m: Mundo) -> None:
    """Si falla, lo que pidió la persona, o lo que salió de una tarea del foco, no arranca nunca
    porque nadie le puso objetivo; o la IA se salta el foco creando tareas sin él."""
    for gid in ("g-si", "g-no"):
        m.store.set("goals", gid, {"scope": "web", "type": "goal", "title": gid}, None)
    m.tarea("MADRE", goal="g-si", status="done")
    m.tarea("OTRA", goal="g-no", status="done")
    m.tarea("PEDIDA", pedida="2026-12-20T10:00:00Z")
    m.tarea("SALIDA", **{"from": "MADRE"})
    m.tarea("NIETA", epic="SALIDA")
    m.tarea("DE-IA")
    m.tarea("PEDIDA-FUERA", pedida="2026-12-20T10:00:00Z", **{"from": "OTRA"})
    m.tarea("CICLO-A", epic="CICLO-B", status="done")
    m.tarea("CICLO-B", epic="CICLO-A")
    _poner(m, tipo="foco", objetivos=["g-si"])
    fuera = "este proyecto está centrado en «g-si»"
    assert _motivos(m) == {"DE-IA": fuera, "PEDIDA-FUERA": fuera, "CICLO-B": fuera}
    m.pasada()
    assert set(m.sesiones("task")) == {"PEDIDA", "SALIDA", "NIETA"}


@pytest.mark.parametrize("cuelga", ["from", "epic"])
@pytest.mark.parametrize(
    ("estado", "motivo"),
    [
        ("pausa", "«semana» está parado"),
        ("abandonado", "el objetivo «semana» está abandonado"),
        ("sustituido", "el objetivo «semana» se sustituyó por otro"),
    ],
)
def test_sin_objetivo_hereda_tambien_lo_que_para_al_de_su_madre(
    m: Mundo, cuelga: str, estado: str, motivo: str
) -> None:
    """Si falla, la hija hereda el foco pero no la pausa ni el abandono, y arranca sola."""
    m.store.set("goals", "mes", {"scope": "web", "type": "goal", "title": "mes"}, None)
    semana = {"scope": "web", "type": "goal", "title": "semana", "parent": "mes"}
    if estado != "pausa":
        semana["status"] = estado
    m.store.set("goals", "semana", semana, None)
    m.tarea("MADRE", goal="semana", status="done")
    m.tarea("HIJA", **{cuelga: "MADRE"})
    _poner(m, tipo="foco", objetivos=["mes"])
    if estado == "pausa":
        _poner(m, tipo="pausa", objetivos=["semana"])
    assert _motivos(m) == {"HIJA": motivo}
    assert not m.pasada()
    assert m.sesiones("task") == []


def test_con_relleno_el_foco_va_delante(m: Mundo) -> None:
    """Si con el modo relleno manda la antigüedad, lo de fuera del foco le quita el sitio."""
    m.encender("web", a_la_vez=1)
    m.store.set("goals", "g", {"scope": "web", "type": "goal"}, None)
    m.tarea("A-VIEJA", priority=1)
    m.tarea("B-FOCO", goal="g", priority=3)
    _poner(m, tipo="foco", objetivos=["g"])
    directivas.guardar_relleno(m.store, {"activo": True}, m.ahora, "yo")
    m.pasada()
    assert m.sesiones("task") == ["B-FOCO"]


def test_pausar_una_tarea_la_para_y_reanudar_sigue_en_la_misma(m: Mundo) -> None:
    """Si al reanudar se abre otra conversación, o la pausada se relanza sola, se pierde lo hecho."""
    m.tarea("T-1")
    m.pasada()
    sid = m.vivos()[0]

    async def parar(s: str) -> int:
        m.acabar("stopped", solo=[s])
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]
    cfg, store = m.nucleo.cfg, m.store
    assert automaticas.ficha(store, cfg, "T-1", m.ahora)["pausable"]
    asyncio.run(automaticas.pausar(m.nucleo, "T-1", m.ahora))
    assert m.datos("T-1")["status"] == "frontier" and m.vivos() == []
    assert automaticas.ficha(store, cfg, "T-1", m.ahora)["reanudable"]
    assert not m.pasada(30) and _motivos(m) == {"T-1": "en pausa"}
    m.encender()  # aunque el proyecto se apague, lo reanudado se revisa
    m.pasada()
    asyncio.run(automaticas.reanudar(m.nucleo, "T-1", m.ahora))
    assert m.vivos() == [sid] and m.datos("T-1")["status"] == "running"
    # Sin decírselo, Claude daría por vivos los servidores que la pausa cerró
    assert "procesos en segundo plano" in m.runner.lanzados[-1][1]
    m.entregar("T-1")
    assert m.pasada() and m.sesiones("review") == ["T-1"]


def test_reanudar_no_arranca_encima_de_un_chat_que_ya_esta_en_ella(m: Mundo) -> None:
    """Al volver de «apagado total» quedaban dos trabajando en la misma tarea."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()

    async def parar(s: str) -> int:
        m.acabar("stopped", solo=[s])
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]
    asyncio.run(automaticas.apagar(m.nucleo, "total", m.ahora))
    m.store.set("sessions", "chat", {"task": "T-1"}, None)
    m.store.set("runs", "rc", {"session": "chat", "status": "running"}, None)
    antes = len(m.runner.lanzados)
    hecho = asyncio.run(automaticas.apagar(m.nucleo, "encendido", m.ahora))
    assert hecho["reanudadas"] == [] and len(m.runner.lanzados) == antes
    assert m.store.get("pausas", "T-1") is None  # la recoge el lanzador cuando el chat acabe


@pytest.mark.parametrize("camino", ["reanudar", "apagado"])
@pytest.mark.parametrize("freno", [None, "la_para", "veto", "sin_cuota"])
def test_lo_que_no_se_reanuda_por_otro_chat_lo_recoge_el_lanzador(
    m: Mundo, camino: str, freno: str | None
) -> None:
    """La pausa se quitaba y el lanzador la daba por parada por la persona: no arrancaba nunca."""
    m.tarea("T-1", area="legal")
    m.encender("web")
    m.pasada()

    async def parar(s: str) -> int:
        m.acabar("stopped", solo=[s])
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]
    if camino == "apagado":
        asyncio.run(automaticas.apagar(m.nucleo, "total", m.ahora))
    else:
        asyncio.run(automaticas.pausar(m.nucleo, "T-1", m.ahora))
    m.runner.reloj += timedelta(minutes=1)
    ahora = m.ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
    m.store.set("sessions", "chat", {"task": "T-1", "createdAt": ahora}, None)
    m.store.set("runs", "rc", {"session": "chat", "status": "running", "createdAt": ahora}, None)
    if camino == "apagado":
        asyncio.run(automaticas.apagar(m.nucleo, "encendido", m.ahora))
    else:
        asyncio.run(automaticas.reanudar(m.nucleo, "T-1", m.ahora))
    assert m.store.get("pausas", "T-1") is None
    antes = len(m.runner.lanzados)
    m.pasada(5)
    assert len(m.runner.lanzados) == antes  # con el chat corriendo, nada encima
    m.acabar("stopped" if freno == "la_para" else "done", solo=["chat"])
    if freno == "veto":
        _poner(m, tipo="veto", areas=["legal"])
    if freno == "sin_cuota":
        m.semana = 95
        m.renueva = "2027-01-01T00:00:00Z"
    m.pasada(25 * 60)  # las 24 h que se le dejan a quien estaba en el chat
    assert len(m.runner.lanzados) == antes + (freno is None)
    if freno is None:
        assert m.datos("T-1")["status"] == "running"


def test_el_apagado_no_revive_la_que_la_persona_paro_a_mano(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.acabar("stopped")  # la paró en su chat
    asyncio.run(automaticas.apagar(m.nucleo, "total", m.ahora))
    asyncio.run(automaticas.apagar(m.nucleo, "encendido", m.ahora))
    antes = len(m.runner.lanzados)
    m.pasada(25 * 60)
    assert len(m.runner.lanzados) == antes and "dadaAt" not in m.datos("T-1")


def _cortar(m: Mundo, camino: str) -> None:
    async def parar(s: str) -> int:
        m.acabar("stopped", solo=[s])
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]
    if camino == "apagado":
        asyncio.run(automaticas.apagar(m.nucleo, "total", m.ahora))
    else:
        asyncio.run(automaticas.pausar(m.nucleo, "T-1", m.ahora))
    m.runner.reloj += timedelta(minutes=1)


def _volver(m: Mundo, camino: str) -> None:
    if camino == "apagado":
        asyncio.run(automaticas.apagar(m.nucleo, "encendido", m.ahora))
    else:
        asyncio.run(automaticas.reanudar(m.nucleo, "T-1", m.ahora))


def _otro_chat(m: Mundo) -> str:
    ahora = m.ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
    m.store.set("sessions", "chat", {"task": "T-1", "createdAt": ahora}, None)
    m.store.set("runs", "rc", {"session": "chat", "status": "running", "createdAt": ahora}, None)
    return ahora


def _en_que_acaba(m: Mundo, antes: int) -> str:
    """Arranca (trabajo o revisión), cerrada o en espera con el motivo que se ve."""
    if m.sesiones("review"):
        return "revisa"
    if len(m.runner.lanzados) > antes:
        return "arranca"
    t = m.datos("T-1")
    if t["status"] in ("done", "cancelled"):
        return "cerrada"
    if motivo := _motivos(m).get("T-1"):
        return motivo
    if t["status"] == "blocked-question":
        return "espera tu respuesta"
    lista = atascos.lista(m.store, m.ahora, directo.sin_proceso(m.store, m.ahora))
    filas = [*lista["sinProceso"], *lista["atascadas"]]
    return next((f["porque"] for f in filas if f["id"] == "T-1"), "EN TIERRA DE NADIE")


PARADA = "la paraste tú"
RESPUESTA = "espera tu respuesta"
# estado en que queda la tarea → con el otro chat: ninguno, vivo que acaba, vivo que se para
TABLA = {
    "frontier": ("arranca", "arranca", PARADA),
    "reclamada": ("arranca", "arranca", PARADA),
    "entregada": ("revisa", "revisa", "revisa"),  # lo entregado se revisa
    "preguntando": (RESPUESTA, RESPUESTA, RESPUESTA),
    "hecha": ("cerrada", "cerrada", "cerrada"),
    "cancelada": ("cerrada", "cerrada", "cerrada"),
}


@pytest.mark.parametrize("camino", ["reanudar", "apagado"])
@pytest.mark.parametrize("chat", ["ninguno", "acaba", "lo_para"])
@pytest.mark.parametrize("estado", list(TABLA))
def test_quitada_la_pausa_nada_queda_en_tierra_de_nadie(
    m: Mundo, estado: str, chat: str, camino: str
) -> None:
    """Se quitaba la pausa y el lanzador daba la tarea por parada por la persona para siempre."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    _cortar(m, camino)
    if chat != "ninguno":
        _otro_chat(m)
    ahora = m.ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
    lane: dict[str, Any] = {"by": "web", "beatAt": ahora}
    lane |= {"where": "terminal"} if chat == "ninguno" else {"bandejaSession": "chat"}
    pregunta = {"id": "q1", "to": "yo", "text": "¿Cuál?", "options": ["A", "B"]}
    cambios: dict[str, Any] = {
        "frontier": {},
        "reclamada": {"status": "running", "lane": lane},
        "entregada": {"status": "running", "lane": {**lane, "entregada": ahora}},
        "preguntando": {"status": "blocked-question", "question": pregunta},
        "hecha": {"status": "done"},
        "cancelada": {"status": "cancelled"},
    }[estado]
    if cambios:
        m.cambiar("T-1", **cambios)
    antes = len(m.runner.lanzados)
    _volver(m, camino)
    assert m.store.get("pausas", "T-1") is None
    if chat != "ninguno":
        m.acabar("done" if chat == "acaba" else "stopped", solo=["chat"])
    for _ in range(3):  # las 24 h de la persona, y lo que tarda en volver sola a la cola
        m.pasada(25 * 60)
    assert _en_que_acaba(m, antes) == TABLA[estado][["ninguno", "acaba", "lo_para"].index(chat)]


@pytest.mark.parametrize("camino", ["reanudar", "apagado"])
def test_lo_reanudado_que_la_persona_para_no_revive(m: Mundo, camino: str) -> None:
    """Se caía entre quitar la marca y la pausa, o `dadaAt` era posterior a la conversación."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    _cortar(m, camino)
    m.cambiar("T-1", dadaAt=m.ahora.strftime("%Y-%m-%dT%H:%M:%S.000Z"))
    m.runner.reloj += timedelta(minutes=1)
    _volver(m, camino)
    m.acabar("stopped")
    antes = len(m.runner.lanzados)
    m.pasada(25 * 60)
    assert len(m.runner.lanzados) == antes and _en_que_acaba(m, antes) != "EN TIERRA DE NADIE"


def test_con_otro_chat_el_apagado_no_revive_la_parada_a_mano(m: Mundo) -> None:
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.acabar("stopped")  # la paró en su conversación, y luego abre otra sobre la tarea
    m.runner.reloj += timedelta(minutes=1)
    _otro_chat(m)

    async def parar(s: str) -> int:
        m.acabar("stopped", solo=[s])
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]
    asyncio.run(automaticas.apagar(m.nucleo, "total", m.ahora))
    asyncio.run(automaticas.apagar(m.nucleo, "encendido", m.ahora))
    m.acabar()
    antes = len(m.runner.lanzados)
    for _ in range(3):
        m.pasada(25 * 60)
    assert len(m.runner.lanzados) == antes


@pytest.mark.parametrize("pausa", ["con_su_lista", "de_antes"])
@pytest.mark.parametrize("mensaje", ["corriendo", "acabado"])
@pytest.mark.parametrize("camino", ["reanudar", "apagado"])
def test_la_parada_a_mano_anterior_a_la_pausa_sigue_contando(
    m: Mundo, camino: str, mensaje: str, pausa: str
) -> None:
    """La pausa marcaba como suya la parada a mano, y el lanzador abría otra conversación."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sid = m.vivos()[0]
    m.acabar("stopped")  # la paró la persona, y luego le escribe en la misma conversación
    m.runner.reloj += timedelta(minutes=1)
    asyncio.run(m.runner.start(sid, "sigue tú"))
    if mensaje == "acabado":
        m.acabar()
        if camino == "apagado":  # solo para lo que corre
            m.runner.reloj += timedelta(minutes=1)
            asyncio.run(m.runner.start(sid, "otra cosa"))
    m.runner.reloj += timedelta(minutes=1)
    _cortar(m, camino)
    if pausa == "de_antes":
        doc = m.store.get("pausas", "T-1")
        assert doc is not None
        m.store.update("pausas", "T-1", {"runs": {"__delete__": True}}, doc["version"])
    _volver(m, camino)
    m.acabar()  # sin entregar
    antes = len(m.runner.lanzados)
    for _ in range(3):
        m.pasada(25 * 60)
    assert len(m.runner.lanzados) == antes


def test_lo_que_lanzo_la_pasada_en_curso_tambien_lo_marca_el_apagado(m: Mundo) -> None:
    """El apagado toma la hora antes de esperar a la pasada, y lo lanzado luego no se marcaba."""
    m.tarea("T-1")
    m.encender("web")
    hora = m.ahora
    m.runner.reloj += timedelta(seconds=5)
    m.pasada()

    async def parar(s: str) -> int:
        m.acabar("stopped", solo=[s])
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]
    asyncio.run(automaticas.apagar(m.nucleo, "total", hora))
    m.runner.reloj += timedelta(minutes=1)
    _otro_chat(m)
    _volver(m, "apagado")
    m.acabar(solo=["chat"])
    antes = len(m.runner.lanzados)
    m.pasada(25 * 60)
    assert len(m.runner.lanzados) == antes + 1


def test_dos_pausas_cruzadas_no_pierden_lo_que_detuvo_la_primera(m: Mundo) -> None:
    """La segunda empieza con un run ya parado por la primera y escribe después que ella."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    m.runner.reloj += timedelta(seconds=1)
    _otro_chat(m)
    detenidos = sorted(d["id"] for d in m.store.list("runs"))
    esperas = iter([0.01, 0.05])

    async def parar(s: str) -> int:
        m.acabar("stopped", solo=[s])
        await asyncio.sleep(next(esperas, 0))
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]

    async def a_la_vez() -> None:
        await asyncio.gather(
            automaticas.pausar(m.nucleo, "T-1", m.ahora),
            automaticas.pausar(m.nucleo, "T-1", m.ahora),
        )

    asyncio.run(a_la_vez())
    pausa = m.store.get("pausas", "T-1")
    assert pausa is not None and sorted(pausa["data"]["runs"]) == detenidos


@pytest.mark.parametrize("persona_primero", [True, False])
def test_si_la_persona_pausa_mientras_el_codigo_corta_manda_ella(
    m: Mundo, persona_primero: bool
) -> None:
    """La del límite semanal sigue sola; la de la persona, no: cruzadas, no vuelve sin ella."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    detenidos = [d["id"] for d in m.store.list("runs")]

    async def parar(s: str) -> int:
        await asyncio.sleep(0.01)
        m.acabar("stopped", solo=[s])
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]
    sola = replace(automaticas._SOLA, antes_de_parar=True)

    async def a_la_vez() -> None:
        suya = automaticas.pausar(m.nucleo, "T-1", m.ahora)
        corte = pausas.pausar(
            m.store, m.runner, "T-1", m.ahora, motivo=automaticas.CORTES_ANTIGUOS[0], reglas=sola
        )
        await asyncio.gather(*([suya, corte] if persona_primero else [corte, suya]))

    asyncio.run(a_la_vez())
    pausa = m.store.get("pausas", "T-1")
    assert pausa is not None and pausa["data"]["runs"] == detenidos
    if persona_primero:
        assert pausa["data"]["motivo"] == automaticas.PAUSA.motivo and pausa["data"]["by"] == "yo"


@pytest.mark.parametrize("antes", [True, False])
def test_lo_que_corto_el_codigo_no_cuenta_como_parado_por_la_persona(m: Mundo, antes: bool) -> None:
    """También si el servidor muere entre apuntar la pausa y parar."""
    m.tarea("T-1")
    m.encender("web")
    m.pasada()
    sola = replace(automaticas._SOLA, antes_de_parar=antes)
    asyncio.run(pausas.pausar(m.store, m.runner, "T-1", m.ahora, reglas=sola))
    pausa = m.store.get("pausas", "T-1")
    assert pausa is not None
    pausas.quitar(m.store, "T-1", pausa)
    assert [d["data"].get("porPausa") for d in m.store.list("runs")] == [True]


def test_quedarse_una_pausada_quita_la_pausa(m: Mundo) -> None:
    """Si la pausa sobrevive al cambio de manos, al volver a darla no arranca nunca."""
    m.tarea("T-1")
    m.store.set("pausas", "T-1", {"task": "T-1", "sessions": []}, None)
    for claude in (False, True):
        doc = m.store.get("tasks", "T-1")
        assert doc is not None
        automaticas.cambiar_de_manos(
            m.store,
            m.nucleo.cfg,
            "T-1",
            claude=claude,
            if_version=doc["version"],
            ahora=m.ahora,
        )
    assert m.store.get("pausas", "T-1") is None
    assert m.pasada()


@pytest.mark.parametrize(
    "destino", [("config", "bloqueos"), ("directivas", "d"), ("pausas", "T-1")]
)
def test_una_tarea_automatica_no_toca_los_frenos(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, destino: tuple[str, str]
) -> None:
    """Si puede escribirlos, se levanta su propia pausa o su veto."""
    m.store.set("sessions", "auto", {"launcher": True, "task": "T-1"}, None)
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("BANDEJA_SESSION", "auto")
    lote = [{"op": "set", "collection": destino[0], "doc_id": destino[1], "data": {}}]
    with pytest.raises(ValueError, match="los pone la persona"):
        cli_tablero._comprobar_manos(m.store, lote)


def test_por_la_api_se_pausa_y_se_pone_un_veto(tmp_path: Path) -> None:
    """Si las rutas no escriben o dejan pasar un proyecto o un área que no existen."""
    c, csrf = _cliente(tmp_path)
    d = c.put("/api/automaticas/pausa", json={"scopes": ["web"]}, headers=csrf).json()
    assert d["pausa"] == {"todo": False, "scopes": ["web"]}
    veto = {"scope": "web", "tipo": "veto", "areas": ["legal"]}
    d = c.post("/api/automaticas/directivas", json=veto, headers=csrf).json()
    assert [(x["tipo"], x["que"]) for x in d["directivas"]] == [("veto", ["Legal"])]
    for mal in ({**veto, "scope": "otro"}, {**veto, "areas": ["nada"]}):
        assert c.post("/api/automaticas/directivas", json=mal, headers=csrf).status_code == 400
    d = c.delete(f"/api/automaticas/directivas/{d['directivas'][0]['id']}", headers=csrf).json()
    assert d["directivas"] == []


def test_con_otro_lanzador_los_mandos_no_escriben(tmp_path: Path) -> None:
    """Si escriben, la web del paquete cambiaría lo que decide el otro lanzador."""
    c, csrf = _cliente(tmp_path, Extension(nombre="propia", lanza_tareas=True))
    assert c.put("/api/automaticas/pausa", json={"todo": True}, headers=csrf).status_code == 403
    r = c.post("/api/tareas/T-1/pausa", json={"pausar": True}, headers=csrf)
    assert r.status_code == 403
    assert Store(tmp_path / "t.db").get("config", "bloqueos") is None


@pytest.mark.parametrize("palabras", [["(?i)precio"], ["(a)\\1", "b"], ["(?P<x>a)", "(?P<x>b)"]])
def test_un_veto_que_juntas_sus_palabras_no_vale_no_se_guarda(
    tmp_path: Path, palabras: list[str]
) -> None:
    """Si se guarda, cada lectura revienta: ni arranca nada ni se puede quitar desde la pantalla."""
    c, csrf = _cliente(tmp_path)
    veto = {"scope": "web", "tipo": "veto", "palabras": palabras}
    assert c.post("/api/automaticas/directivas", json=veto, headers=csrf).status_code == 400
    assert c.get("/api/automaticas").json()["directivas"] == []


@pytest.mark.parametrize(
    "mal",
    [
        {"tipo": "veto", "palabras": ["(?i)precio"]},
        {"tipo": "veto", "palabras": "precio"},
        {"tipo": "vetar", "areas": ["legal"]},
        {"tipo": "foco"},
    ],
)
def test_una_orden_guardada_que_no_se_entiende_se_dice_y_no_para_lo_demas(
    m: Mundo, mal: dict[str, Any]
) -> None:
    """Si tumba la foto, no arranca nada en ningún proyecto; si se calla, un veto desaparece."""
    m.store.set("directivas", "rota", {"scope": "web", "cita": "nada de precios", **mal}, None)
    m.tarea("T-1")
    assert m.pasada() and m.sesiones("task") == ["T-1"]
    d = automaticas.resumen(m.nucleo, m.ahora)
    assert d["directivas"] == []
    assert [(x["id"], x["proyecto"], x["cita"]) for x in d["ilegibles"]] == [
        ("rota", "web", "nada de precios")
    ]
    directivas.retirar(m.store, "rota", "x", m.ahora, "yo")
    assert automaticas.resumen(m.nucleo, m.ahora)["ilegibles"] == []


def test_un_proyecto_en_pausa_que_ya_no_existe_no_impide_pausar_los_demas(tmp_path: Path) -> None:
    """La pantalla manda la lista entera: si el proyecto viejo da 400, no hay pausa ni vuelta."""
    c, csrf = _cliente(tmp_path)
    store = Store(tmp_path / "t.db")
    store.set("config", "bloqueos", {"scopes": ["viejo"]}, None)
    for scopes in (["viejo", "web"], ["viejo"]):
        r = c.put("/api/automaticas/pausa", json={"scopes": scopes}, headers=csrf)
        assert r.status_code == 200 and r.json()["pausa"]["scopes"] == sorted(scopes)
    r = c.put("/api/automaticas/pausa", json={"scopes": ["otro"]}, headers=csrf)
    assert r.status_code == 400


@pytest.fixture
def frenado(m: Mundo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Mundo:
    """Una tarea automática (AUTO) con foco, vetos, un objetivo parado y un proyecto en pausa."""
    for gid, scope in (("g", "web"), ("h", "web"), ("p", "web")):
        propuesto = {"decidedBy": "cos", "horizon": "semana"} if gid == "h" else {}  # suyo
        m.store.set("goals", gid, {"scope": scope, "type": "goal", "title": gid, **propuesto}, None)
    m.tarea("AUTO", goal="g", status="running")
    m.tarea("AREA", goal="g", area="datos")
    m.tarea("PALABRA", goal="h", desc="subir el precio")
    m.tarea("PARADA", goal="p")
    m.tarea("FUERA", goal="h")
    m.tarea("OTRA", scope="app")
    m.tarea("MIA", owner="yo")
    m.tarea("HECHA", goal="h", status="done")
    m.tarea("MIYA", goal="h", owner="yo", area="datos")  # la creó ella para la persona
    _poner(m, tipo="foco", objetivos=["g"])
    _poner(m, tipo="pausa", objetivos=["p"])
    _poner(m, tipo="veto", areas=["datos"])
    _poner(m, tipo="veto", palabras=["precio"])
    bloqueos.guardar(m.store, {"scopes": ["app"]}, m.ahora, "yo", ["app"])
    m.store.set(
        "sessions",
        "auto",
        {"launcher": True, "task": "AUTO", "creadas": ["OTRA", "MIYA", "goals/h"]},
        None,
    )
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("BANDEJA_SESSION", "auto")
    return m


def _escribir(coll: str, doc_id: str, op: str = "update", **datos: Any) -> dict[str, Any]:
    return {"op": op, "collection": coll, "doc_id": doc_id, "data": datos}


@pytest.mark.parametrize(
    "lote",
    [
        [_escribir("tasks", "AREA", area="tech")],
        [_escribir("tasks", "AUTO", area="datos"), _escribir("tasks", "AREA", area="tech")],
        [_escribir("tasks", "PALABRA", desc="subirlo", goal="g")],
        [_escribir("tasks", "PARADA", goal="g")],
        [_escribir("tasks", "OTRA", "set", scope="web", goal="g", owner="app")],
        [
            _escribir("tasks", "FUERA", goal={"__delete__": True}),
            _escribir("goals", "h", parent="g"),
        ],
        [_escribir("goals", "h", parent="g")],
        [_escribir("tasks", "AUTO", blockedBy=["FUERA"])],
        [
            _escribir(
                "tasks",
                "N",
                "set",
                scope="web",
                goal="g",
                owner="yo",
                status="frontier",
                blockedBy=["FUERA"],
            )
        ],
    ],
)
def test_una_tarea_automatica_no_levanta_foco_veto_ni_pausa(
    frenado: Mundo, lote: list[dict[str, Any]]
) -> None:
    """Si un campo cualquiera le quita el freno a una tarea, arranca lo que la persona paró."""
    with pytest.raises(ValueError, match="lo decide la persona"):
        cli_tablero._comprobar_manos(frenado.store, lote)


@pytest.mark.parametrize(
    "lote",
    [
        [_escribir("tasks", "BAJA", priority=1)],
        [
            _escribir(
                "tasks", "N", "set", scope="web", priority=1, status="pending", blockedBy=["BAJA"]
            )
        ],
        [_escribir("tasks", "N", "set", scope="web", priority=1, status="frontier", owner="web")],
        [_escribir("config", "niveles", "set", niveles={})],
    ],
)
def test_una_tarea_automatica_no_se_salta_solo_lo_prioritario(
    frenado: Mundo, lote: list[dict[str, Any]]
) -> None:
    """Si puede, sube la prioridad de lo que la persona dejó esperando y se gasta en ello."""
    frenado.tarea("BAJA", priority=3)
    bloqueos.fijar_prioritarias(frenado.store, "web", True, frenado.ahora, "yo")
    assert main(["tablero", "batch", "--data", json.dumps(lote)]) == 2
    assert bloqueos.solo_prioritarias(frenado.store) == {"web"}
    baja = frenado.store.get("tasks", "BAJA")
    assert baja and baja["data"]["priority"] == 3


def test_un_proyecto_mal_escrito_no_deja_a_las_automaticas_sin_escribir(frenado: Mundo) -> None:
    """Con «solo lo prioritario», una sola tarea así tumbaba cualquier entrega."""
    frenado.tarea("RARA", scope=["web"])
    bloqueos.fijar_prioritarias(frenado.store, "web", True, frenado.ahora, "yo")
    assert cli_tablero._comprobar_manos(frenado.store, [_escribir("tasks", "AUTO", title="Otro")])


@pytest.mark.parametrize(
    "lote",
    [
        [_escribir("tasks", "AUTO", title="Otro título", desc="hecho", status="frontier")],
        [_escribir("tasks", "PALABRA", qlog=["nota"], desc="subir el precio un 2 %")],
        [_escribir("tasks", "N", "set", scope="web", goal="h", owner="yo", area="datos")],
        [_escribir("goals", "h", title="Otro nombre")],
        [_escribir("tasks", "AUTO", blockedBy=["MIA"], status="pending")],  # esperar a la persona
        [_escribir("tasks", "AUTO", blockedBy=["HECHA"])],
        [_escribir("tasks", "MIYA", goal="g", area="tech")],
    ],
)
def test_una_tarea_automatica_sigue_escribiendo_lo_que_no_quita_frenos(
    frenado: Mundo, lote: list[dict[str, Any]]
) -> None:
    """Si la regla corta de más, no puede ni entregar ni anotar."""
    assert cli_tablero._comprobar_manos(frenado.store, lote)


def test_cerrar_la_suya_no_sirve_para_quitarse_un_veto_y_reabrirla(frenado: Mundo) -> None:
    """Si lo cerrado no se mira, se salta un veto puesto mientras la trabajaba."""
    frenado.cambiar("AUTO", status="done", area="datos")  # ya vetada y cerrada por ella
    for cambio in ({"area": "tech"}, {"area": "tech", "status": "frontier"}):
        with pytest.raises(ValueError, match="lo decide la persona"):
            cli_tablero._comprobar_manos(frenado.store, [_escribir("tasks", "AUTO", **cambio)])


@pytest.mark.parametrize(
    "escritura",
    [
        _escribir("tasks", "LUEGO", later=False),
        _escribir("tasks", "LUEGO", later={"__delete__": True}),
        _escribir("tasks", "ESPERA", blockedBy=[]),
        _escribir("tasks", "ESPERA", "set", scope="web", owner="web", status="pending"),
        _escribir("tasks", "ANTES", kind="recordatorio"),  # deja de bloquear
        _escribir("tasks", "FECHA", start={"__delete__": True}),
        _escribir("tasks", "FECHA", start="2020-01-01"),
        _escribir("tasks", "PREGUNTA", question={"to": "yo", "text": "?", "answer": "sí"}),
        _escribir("tasks", "PREGUNTA", question={"__delete__": True}),
        _escribir("tasks", "PLAN", kind="task"),
        _escribir("tasks", "HIJA", epic={"__delete__": True}),
    ],
)
def test_una_tarea_automatica_no_hace_arrancable_una_de_otros(
    frenado: Mundo, escritura: dict[str, Any]
) -> None:
    """Sin `later` ni bloqueo, el lanzador arranca lo que la persona dejó para después."""
    frenado.tarea("LUEGO", later=True)
    frenado.tarea("FECHA", start="2099-01-01")
    frenado.tarea("PREGUNTA", question={"to": "yo", "text": "?"})
    frenado.tarea("PLAN", kind="plan-epic")
    frenado.tarea("HIJA", epic="PLAN", owner="yo")
    frenado.tarea("ANTES")
    frenado.tarea("ESPERA", status="pending", blockedBy=["ANTES"])
    with pytest.raises(ValueError, match="no le quita"):
        cli_tablero._comprobar_manos(frenado.store, [escritura])


def test_lo_suyo_y_lo_que_no_hacia_esperar_si_se_quita(frenado: Mundo) -> None:
    """Si la regla corta de más, no puede ordenar sus subtareas ni cerrar lo que desbloquea."""
    frenado.tarea("ANTES")
    frenado.tarea("ESPERA", status="pending", blockedBy=["ANTES", "HECHA"])
    frenado.cambiar("AUTO", later=True, blockedBy=["ANTES"])
    assert cli_tablero._comprobar_manos(
        frenado.store,
        [
            _escribir("tasks", "AUTO", later=False, blockedBy=[]),
            _escribir("tasks", "ESPERA", blockedBy=["ANTES"]),
        ],
    )


def test_anotar_aplazar_y_quitar_su_propia_hija_si_se_puede(frenado: Mundo) -> None:
    """Si las reglas cortan de más, no puede anotar en otras ni deshacer lo que ella creó."""
    frenado.tarea("FECHA", start="2099-01-01")
    frenado.tarea("PREGUNTA", question={"to": "yo", "text": "?"})
    frenado.tarea("PLAN", kind="plan-epic")
    frenado.tarea("MIYA2", epic="PLAN", owner="yo")
    sesion = frenado.store.get("sessions", "auto")
    assert sesion is not None
    frenado.store.update("sessions", "auto", {"creadas": ["MIYA2"]}, sesion["version"])
    assert cli_tablero._comprobar_manos(
        frenado.store,
        [
            _escribir("tasks", "FECHA", start="2099-02-01", desc="aplazada"),
            _escribir("tasks", "PREGUNTA", qlog=["nota"]),
            _escribir("tasks", "PLAN", desc="nota"),
            {"op": "delete", "collection": "tasks", "doc_id": "MIYA2"},
        ],
    )


@pytest.mark.parametrize("tid", ["T-1", "NUEVA"])
def test_una_tarea_automatica_no_vuelve_a_arrancar_lo_que_paro_la_persona(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tid: str
) -> None:
    """`dadaAt` es «la persona se la volvió a dar»: si lo escribe otra, se relanza sola."""
    m.tarea("T-1")
    m.store.set("sessions", "auto", {"launcher": True, "task": "OTRA"}, None)
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("BANDEJA_SESSION", "auto")
    op = "update" if tid == "T-1" else "set"
    with pytest.raises(ValueError, match="dadaAt"):
        cli_tablero._comprobar_manos(
            m.store, [_escribir("tasks", tid, op, owner="yo", dadaAt="2099-01-01T00:00:00Z")]
        )


def _con_parada(m: Mundo) -> list[str]:
    """`stop` como el del runner: deja parado el run de la sesión."""
    paradas: list[str] = []

    async def parar(sid: str) -> int:
        paradas.append(sid)
        m.acabar("stopped", solo=[sid])
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]
    return paradas


@pytest.mark.parametrize(
    ("orden", "motivo"),
    [
        ({"tipo": "veto", "areas": ["legal"]}, "no se toca el área Legal"),
        ({"tipo": "pausa", "objetivos": ["g"]}, "«Lanzar» está parado"),
    ],
)
def test_un_veto_a_mitad_corta_la_tarea_dice_por_que_y_se_reanuda_al_quitarlo(
    m: Mundo, orden: dict[str, Any], motivo: str
) -> None:
    """Si no corta, Claude sigue gastando en lo que la persona acaba de prohibir."""
    m.store.set("goals", "g", {"scope": "web", "type": "goal", "title": "Lanzar"}, None)
    m.tarea("T-1", goal="g", area="legal")
    m.pasada()
    sid = m.vivos()[0]
    paradas = _con_parada(m)
    puesta = _poner(m, **orden)
    assert m.pasada()
    assert paradas == [sid] and m.datos("T-1")["status"] == "frontier"
    assert m.datos("T-1")["lastAction"]["summary"] == f"En pausa: {motivo}"
    cfg, store = m.nucleo.cfg, m.store
    ficha = automaticas.ficha(store, cfg, "T-1", m.ahora)
    assert ficha == {"pausa": False, "suelta": False, "motivo": motivo}
    assert _motivos(m) == {"T-1": motivo}
    with pytest.raises(ValueError, match="No se puede reanudar"):
        asyncio.run(automaticas.reanudar(m.nucleo, "T-1", m.ahora))
    m.pasada(30)
    assert m.datos("T-1")["status"] == "frontier" and m.vivos() == []
    directivas.retirar(store, puesta, "ya", m.ahora, "yo")
    assert automaticas.ficha(store, cfg, "T-1", m.ahora)["reanudable"]
    assert asyncio.run(automaticas.reanudar(m.nucleo, "T-1", m.ahora))
    assert m.vivos() == [sid] and m.datos("T-1")["status"] == "running"


@pytest.mark.parametrize(
    ("orden", "es", "en"),
    [
        (
            {"tipo": "veto", "areas": ["datos"]},
            "no se toca el área Datos",
            "the Data area is off-limits",
        ),
        ({"tipo": "pausa", "objetivos": ["g"]}, "«Lanzar» está parado", "“Lanzar” is on hold"),
    ],
)
def test_el_motivo_de_lo_cortado_cambia_de_idioma_con_la_app(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, orden: dict[str, Any], es: str, en: str
) -> None:
    """Si se guarda ya traducido, la lista de pausadas se queda en el idioma del corte."""
    m.store.set("goals", "g", {"scope": "web", "type": "goal", "title": "Lanzar"}, None)
    m.tarea("T-1", goal="g", area="datos")
    m.pasada()
    _con_parada(m)
    monkeypatch.setattr(i18n, "_idioma", "en")
    puesta = _poner(m, **orden)
    assert m.pasada()
    directivas.retirar(m.store, puesta, "ya", m.ahora, "yo")  # el motivo es el de la pausa
    for idioma, frase in (("en", en), ("es", es)):
        monkeypatch.setattr(i18n, "_idioma", idioma)
        assert frase in pausadas(m.store)[0]["motivo"]
    pausa = m.store.get(pausas.COLECCION, "T-1")
    assert pausa  # la persona pausa encima: manda su motivo, no el del veto
    m.store.update(pausas.COLECCION, "T-1", {"motivo": "pausada por la persona"}, pausa["version"])
    assert pausadas(m.store)[0]["motivo"] == "pausada por la persona"


def test_un_veto_no_corta_lo_que_la_persona_esta_haciendo_ni_lo_ya_entregado(m: Mundo) -> None:
    """Cortar su propio chat, o la revisión de algo hecho, pierde trabajo sin ahorrar nada."""
    m.tarea("SUYA", area="legal")
    m.tarea("HECHA", area="legal")
    m.pasada()
    m.pasada()
    paradas = _con_parada(m)
    m.entregar("HECHA")
    m.store.set("sessions", "chat", {"task": "SUYA"}, None)
    m.store.set("runs", "r-chat", {"session": "chat", "status": "running"}, None)
    m.pasada()  # arranca la revisión de HECHA
    _poner(m, tipo="veto", areas=["legal"])
    m.pasada()
    assert paradas == []


def test_escribir_mientras_se_corta_otra_tarea_no_para_tu_mensaje(m: Mundo) -> None:
    """Parar tarda: decidir con la foto de antes para el mensaje que la persona acaba de mandar."""
    m.tarea("A", area="legal")
    m.tarea("B", area="legal")
    m.pasada()
    m.pasada()
    por_tarea = {m.datos(t)["lane"]["session"]: t for t in ("A", "B")}
    paradas: list[str] = []

    async def parar(sid: str) -> int:
        paradas.append(sid)
        if len(paradas) == 1:  # mientras para la primera, la persona escribe en la otra
            (otra,) = set(por_tarea) - {sid}
            run = {"session": otra, "status": "queued", "createdAt": "2099-01-01T00:00:00Z"}
            m.store.set("runs", "r-persona", run, None)
        m.acabar("stopped", solo=[sid])
        return 1

    m.runner.stop = parar  # type: ignore[attr-defined]
    _poner(m, tipo="veto", areas=["legal"])
    m.pasada()
    assert len(paradas) == 1


@pytest.mark.parametrize(
    ("coll", "doc"), [("config", "bloqueos"), ("config", "relleno"), ("pausas", "T-1")]
)
def test_sin_la_variable_de_sesion_tampoco_se_quitan_las_pausas(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, coll: str, doc: str
) -> None:
    """Quitar `BANDEJA_SESSION` es una orden de una línea: la pausa no puede depender de ella."""
    store = Store(tmp_path / "t.db")
    store.set(coll, doc, {"todo": True}, None)
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    for nombre in ("BANDEJA_SESSION", "BANDEJA_SESION"):
        monkeypatch.delenv(nombre, raising=False)
    base = ["tablero", "--coll", coll, "--id", doc, "--if-version", "1"]
    for orden in (["update", "--data", '{"todo": false}'], ["set", "--data", "{}"], ["delete"]):
        assert main([base[0], orden[0], *base[1:], *orden[1:]]) == cli_tablero.INVALIDO
    lote = [{"op": "delete", "collection": coll, "doc_id": doc, "if_version": 1}]
    assert main(["tablero", "batch", "--data", json.dumps(lote)]) == cli_tablero.INVALIDO
    guardado = store.get(coll, doc)
    assert guardado and guardado["data"] == {"todo": True}


def test_de_una_directiva_por_tablero_solo_se_anota_lo_que_se_habla(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Sin la variable de sesión, cambiar o borrar un veto era una orden."""
    store = Store(tmp_path / "t.db")
    veto = {"scope": "web", "tipo": "veto", "areas": ["legal"], "estado": "vigente"}
    store.set("directivas", "d", veto, None)
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    for nombre in ("BANDEJA_SESSION", "BANDEJA_SESION"):
        monkeypatch.delenv(nombre, raising=False)
    base = ["--coll", "directivas", "--id", "d", "--if-version", "1"]
    for orden in (
        ["update", *base, "--data", '{"estado": "retirada"}'],
        ["update", *base, "--data", '{"areas": [], "discusion": {"abierta": true}}'],
        ["set", *base, "--data", '{"discusion": {}}'],
        ["delete", *base],
        ["set", "--coll", "directivas", "--id", "otra", "--data", json.dumps(veto)],
    ):
        assert main(["tablero", *orden]) == cli_tablero.INVALIDO
    lote = [{"op": "delete", "collection": "directivas", "doc_id": "d", "if_version": 1}]
    assert main(["tablero", "batch", "--data", json.dumps(lote)]) == cli_tablero.INVALIDO
    assert store.get("directivas", "otra") is None
    nota = {"discusion": {"abierta": True}, "lastAction": {"by": "cos", "summary": "x"}}
    assert main(["tablero", "update", *base, "--data", json.dumps(nota)]) == 0
    guardada = store.get("directivas", "d")
    assert guardada and guardada["data"] == {**veto, **nota}
