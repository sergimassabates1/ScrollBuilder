"""Esperar turno para publicarse no es un intento: ni se relanza, ni se devuelve, ni se pregunta."""

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, _iso, _mundo

from bandeja import cola, integradas

SHA = "a" * 40


@pytest.fixture
def m(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mundo:
    monkeypatch.setattr(integradas, "instalado", lambda: None)
    mundo = _mundo(tmp_path)
    mundo.encender("web")
    return mundo


def _cola(m: Mundo, estado: str, revisor: str = "otra", motivo: str = "") -> None:
    """El commit de T-1 en la cola, en `estado`."""
    c = cola.Cola(m.nucleo.cfg, m.store)
    c.poner("web", encendida=True)
    c._hacer("DELETE FROM cambios")
    _otro(m, SHA, estado, revisor, motivo)


def _otro(m: Mundo, sha: str, estado: str, revisor: str = "otra", motivo: str = "") -> None:
    """Otro commit de T-1, posterior a los que ya haya."""
    cola.Cola(m.nucleo.cfg, m.store)._hacer(
        "INSERT INTO cambios(pid, sha, autor, titulo, tarea, revisor, estado, motivo, at)"
        " VALUES('web', ?, 's00', 'cambio', 'T-1', ?, ?, ?, ?)",
        *(sha, revisor, estado, motivo, _iso(m.ahora)),
    )


def _lanzada(m: Mundo) -> None:
    m.tarea("T-1")
    m.pasada()
    assert m.sesiones("task") == ["T-1"]


def _ronda(m: Mundo, veces: int = 3) -> None:
    """Como el planificador: la entrega sola y el lanzador, con una hora entre vueltas."""
    for _ in range(veces):
        m.pasada(60)
        integradas.pasada(m.nucleo.cfg, m.store, m.ahora)


@pytest.mark.parametrize("estado", [cola.ESPERANDO, cola.PUBLICANDO])
def test_en_marcha_y_en_la_cola_no_se_devuelve_ni_se_lanza(m: Mundo, estado: str) -> None:
    _lanzada(m)
    _cola(m, estado)
    m.acabar()
    antes = m.datos("T-1")
    _ronda(m)
    assert m.datos("T-1") == antes
    assert m.sesiones("task") == ["T-1"] and m.sesiones("review") == []


def test_devuelta_y_en_la_cola_no_se_relanza_ni_pregunta_al_tope(m: Mundo) -> None:
    m.tarea("T-1")
    for _ in range(3):  # tres intentos ya gastados
        m.pasada(11)
        m.acabar("failed", error="se rompió", trabajo=True)
    m.cambiar("T-1", status="frontier", lane={"__delete__": True})
    _cola(m, cola.ESPERANDO)
    _ronda(m)
    assert m.datos("T-1")["status"] == "frontier" and "question" not in m.datos("T-1")
    assert len(m.sesiones("task")) == 3


def test_entregada_y_en_la_cola_se_revisa_al_salir_en_produccion(m: Mundo) -> None:
    _lanzada(m)
    _cola(m, cola.PUBLICANDO)
    m.entregar("T-1")
    _ronda(m)
    assert m.sesiones("review") == [] and m.datos("T-1")["lane"]["entregada"]
    _cola(m, cola.DENTRO)
    m.pasada()
    assert m.sesiones("review") == ["T-1"]


def test_al_salir_en_produccion_se_entrega_una_vez(m: Mundo) -> None:
    _lanzada(m)
    _cola(m, cola.ESPERANDO)
    m.acabar()
    _ronda(m, 1)
    _cola(m, cola.DENTRO)
    _ronda(m, 1)
    t = m.datos("T-1")
    assert t["lane"]["entregada"] and t["integrada"]["commits"] == [SHA]
    assert f"commit {SHA}" in t["deliverable"]["check"]["evidence"]
    _ronda(m, 1)
    assert m.sesiones("review") == ["T-1"] and m.sesiones("task") == ["T-1"]
    # la revisión la devuelve: el mismo commit no se vuelve a entregar ni la retiene
    m.acabar()
    m.cambiar("T-1", status="frontier", lane={"__delete__": True})
    m.pasada(60)
    assert m.sesiones("task") == ["T-1", "T-1"]


@pytest.mark.parametrize("estado", [cola.PARADO, cola.DEVUELTO])
def test_si_la_cola_la_para_se_relanza_con_el_motivo(m: Mundo, estado: str) -> None:
    _lanzada(m)
    _cola(m, cola.PUBLICANDO)
    m.acabar()
    _ronda(m, 1)
    _cola(m, estado, motivo="falla la prueba del botón")
    _ronda(m, 2)
    assert m.sesiones("task") == ["T-1", "T-1"]
    assert "falla la prueba del botón" in m.runner.lanzados[-1][1]


@pytest.mark.parametrize("estado", [cola.PARADO, cola.DEVUELTO])
def test_el_sustituido_sin_revisar_no_tapa_al_nuevo_que_la_cola_para(m: Mundo, estado: str) -> None:
    _lanzada(m)
    _cola(m, cola.ESPERANDO, revisor="")
    _otro(m, "b" * 40, estado, motivo="falla la prueba del botón")
    m.acabar()
    _ronda(m, 2)
    assert m.sesiones("task") == ["T-1", "T-1"] and m.sesiones("review") == []
    assert "falla la prueba del botón" in m.runner.lanzados[-1][1]


def test_el_sustituido_sin_revisar_no_se_entrega_en_vez_del_nuevo(m: Mundo) -> None:
    _lanzada(m)
    _cola(m, cola.ESPERANDO, revisor="")
    _otro(m, "b" * 40, cola.DENTRO)
    m.acabar()
    _ronda(m, 2)
    assert m.datos("T-1")["integrada"]["commits"] == ["b" * 40]
    assert m.sesiones("task") == ["T-1"] and m.sesiones("review") == ["T-1"]
    assert SHA not in m.runner.lanzados[-1][1]


def test_uno_aprobado_que_aun_espera_retiene_aunque_el_nuevo_se_pare(m: Mundo) -> None:
    _lanzada(m)
    _cola(m, cola.ESPERANDO)
    _otro(m, "b" * 40, cola.PARADO, motivo="falla la prueba del botón")
    m.acabar()
    _ronda(m)
    assert m.sesiones("task") == ["T-1"] and m.sesiones("review") == []


def test_sin_revisar_y_sin_nadie_va_a_revision_y_el_revisor_lo_sabe(m: Mundo) -> None:
    _lanzada(m)
    _cola(m, cola.ESPERANDO, revisor="")
    m.acabar()
    _ronda(m, 2)
    assert m.sesiones("task") == ["T-1"] and m.sesiones("review") == ["T-1"]
    assert SHA in m.runner.lanzados[-1][1]


def test_entregada_y_parada_por_la_cola_el_revisor_sabe_que_no_entro(m: Mundo) -> None:
    _lanzada(m)
    _cola(m, cola.PARADO, motivo="falla la prueba del botón")
    m.entregar("T-1")
    _ronda(m, 2)
    assert m.sesiones("review") == ["T-1"]
    assert "falla la prueba del botón" in m.runner.lanzados[-1][1]


def test_con_la_cola_apagada_sigue_como_siempre(m: Mundo) -> None:
    _lanzada(m)
    _cola(m, cola.ESPERANDO)
    cola.Cola(m.nucleo.cfg, m.store).poner("web", encendida=False)
    m.acabar()
    m.pasada(60)
    m.pasada(11)
    assert m.sesiones("task") == ["T-1", "T-1"]


def test_dentro_pero_sin_instalar_sigue_esperando(
    m: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    puesta = False
    monkeypatch.setattr(cola.Cola, "_puesta_contiene", lambda *a: puesta)
    monkeypatch.setattr(cola.actualizacion, "leer_estado", lambda: {"consentimiento": "si"})
    _lanzada(m)
    _cola(m, cola.DENTRO)
    cola.Cola(m.nucleo.cfg, m.store)._hacer("UPDATE cambios SET en_app=?", "b" * 40)
    m.acabar()
    _ronda(m)
    assert "entregada" not in m.datos("T-1")["lane"]
    puesta = True
    _ronda(m, 1)
    assert m.datos("T-1")["lane"]["entregada"]


def test_la_pantalla_dice_que_espera_turno(m: Mundo) -> None:
    from bandeja import automaticas

    m.tarea("T-1")
    _cola(m, cola.ESPERANDO)
    ficha: dict[str, Any] = automaticas.ficha(m.store, m.nucleo.cfg, "T-1", m.ahora)
    assert ficha["motivo"] == "su cambio espera turno para publicarse"


@pytest.mark.parametrize(
    ("espera", "dice"),
    [
        ({"start": "2099-01-01"}, "empieza más tarde"),
        ({"blockedBy": ["T-0"]}, "espera a"),
        ({}, "su cambio ya está puesto: pasa a revisión"),
    ],
)
def test_sin_turno_pendiente_no_dice_que_espera_turno(
    m: Mundo, espera: dict[str, Any], dice: str
) -> None:
    """Devuelta con su commit ya en producción: se dice por qué espera de verdad."""
    from bandeja import automaticas

    m.tarea("T-0", status="running")
    historial = [{"at": _iso(m.ahora), "status": s} for s in ("running", "frontier")]
    m.tarea("T-1", timeline=historial, **espera)
    _cola(m, cola.DENTRO)
    ficha: dict[str, Any] = automaticas.ficha(m.store, m.nucleo.cfg, "T-1", m.ahora)
    assert ficha["motivo"].startswith(dice)


def _fusionada(m: Mundo, fase: str) -> dict[str, Any]:
    pr = {"repo": "ana/web", "n": 7, "state": "merged", "mergeSha": SHA, "at": _iso(m.ahora)}
    return {"fase": fase, "prs": [pr]}


def _a_la_cola(m: Mundo, **mas: Any) -> None:
    historial = [*(m.datos("T-1").get("timeline") or [])]
    historial.append({"at": _iso(m.ahora), "status": "frontier"})
    m.cambiar("T-1", status="frontier", lane={"__delete__": True}, timeline=historial, **mas)


def test_parada_y_vuelta_a_dar_con_su_cambio_en_main_no_se_queda_quieta(
    m: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(integradas, "ejecutar", lambda argv: (1, ""))
    _lanzada(m)
    m.cambiar("T-1", git=_fusionada(m, "integrado"))
    m.acabar("stopped")
    m.runner.reloj += timedelta(hours=1)
    _a_la_cola(m, dadaAt=_iso(m.ahora))
    m.runner.reloj += timedelta(minutes=1)
    integradas.pasada(m.nucleo.cfg, m.store, m.ahora)  # aquí se ve puesto, ya devuelta
    m.pasada()
    assert m.datos("T-1")["lane"]["entregada"]
    assert m.sesiones("task") == ["T-1"] and m.sesiones("review") == ["T-1"]


def test_parada_sin_volver_a_darla_ni_se_lanza_ni_dice_que_pasa_a_revision(m: Mundo) -> None:
    from bandeja import automaticas

    _lanzada(m)
    m.acabar("stopped")
    _a_la_cola(m, git=_fusionada(m, "integrado"))
    m.runner.reloj += timedelta(hours=1)
    integradas.pasada(m.nucleo.cfg, m.store, m.ahora)
    _ronda(m)
    assert m.sesiones("task") == ["T-1"] and m.sesiones("review") == []
    ficha: dict[str, Any] = automaticas.ficha(m.store, m.nucleo.cfg, "T-1", m.ahora)
    assert "pasa a revisión" not in ficha["motivo"]


def test_devuelta_sin_desplegar_se_vuelve_a_trabajar(m: Mundo) -> None:
    """Lo que falta puede ser justo desplegar: si se retiene, nadie lo hace."""
    _lanzada(m)
    m.cambiar("T-1", git=_fusionada(m, "fusionado"))
    m.entregar("T-1")
    integradas.pasada(m.nucleo.cfg, m.store, m.ahora)
    m.pasada(60)
    m.acabar()
    _a_la_cola(m)
    _ronda(m)
    assert m.sesiones("task") == ["T-1", "T-1"] and m.sesiones("review") == ["T-1"]
