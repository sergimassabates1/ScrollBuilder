"""Lo pedido con las automáticas apagadas: la carta del Feed, y encender con un toque."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, m  # noqa: F401
from test_automaticas_web import _cliente

from bandeja import automaticas, ofrecer_automaticas, piezas, plataforma_mcp, solo_carpeta
from bandeja.extensiones import Extension, Registro


def _cartas(x: Mundo) -> list[dict[str, Any]]:
    return ofrecer_automaticas.tarjetas(x.store, x.nucleo.cfg, Registro(), None, x.ahora)


def _pedir(x: Mundo, tid: str = "T-1", **datos: Any) -> None:
    recien = {"at": x.ahora.isoformat(), "by": "chat", "summary": "Creada desde un chat"}
    x.tarea(tid, **{"source": "usuario:chat", "lastAction": recien, **datos})


def test_lo_pedido_se_ofrece_y_con_un_toque_empieza(m: Mundo) -> None:  # noqa: F811
    _pedir(m)
    [carta] = _cartas(m)
    assert carta["tareas"] == ["T-1"]
    assert not m.pasada()  # apagadas: nada empieza sin el toque
    assert ofrecer_automaticas.contestar(m.store, m.nucleo.cfg, Registro(), ["T-1"], True, m.ahora)
    assert automaticas.leer(m.store).proyectos == ("web",)
    # Recién creada desde el chat: no espera los 5 minutos de «actividad reciente»
    assert m.pasada()
    assert m.datos("T-1")["status"] == "running"
    assert _cartas(m) == []


def test_recien_creada_desde_el_chat_se_ofrece_al_momento(m: Mundo) -> None:  # noqa: F811
    """La vía real: `crear_tarea` pone también `updatedAt`, que no puede retrasar la carta."""
    piezas.marcar(m.store, True)  # lo hace el arranque de la app
    datos = {"proyecto": "web", "titulo": "Reservas", "detalle": "x", "para": "claude"}
    dicho = plataforma_mcp.crear_tarea(m.store, m.nucleo.cfg, datos, registro=Registro())
    assert "Encender y empezar" in dicho
    m.runner.reloj = m.ahora
    m.uso()
    [carta] = _cartas(m)
    [tid] = carta["tareas"]
    assert ofrecer_automaticas.contestar(m.store, m.nucleo.cfg, Registro(), [tid], True, m.ahora)
    assert m.pasada()
    assert m.datos(tid)["status"] == "running"


def test_ahora_no_la_quita_y_una_nueva_se_vuelve_a_ofrecer(m: Mundo) -> None:  # noqa: F811
    _pedir(m)
    ofrecer_automaticas.contestar(m.store, m.nucleo.cfg, Registro(), ["T-1"], False, m.ahora)
    assert _cartas(m) == []
    assert automaticas.leer(m.store).proyectos == ()
    _pedir(m, "T-2")
    assert _cartas(m)[0]["tareas"] == ["T-2"]


@pytest.mark.parametrize(
    "datos",
    [
        {"source": "ia:cpo"},
        {"owner": "yo"},
        {"status": "done"},
        {"later": True},
        {"blockedBy": ["T-9"]},
    ],
)
def test_lo_que_no_empezaria_no_se_ofrece(m: Mundo, datos: dict[str, Any]) -> None:  # noqa: F811
    m.tarea("T-9", owner="yo")
    _pedir(m, **datos)
    assert _cartas(m) == []


@pytest.mark.parametrize(
    "datos",
    [
        {"scope": ["web"]},
        {"blockedBy": [{"a": 1}]},
        {"status": ["frontier"]},
        {"blockedBy": 7},
    ],
)
def test_una_tarea_mal_escrita_no_tumba_la_carta_de_las_demas(
    m: Mundo,  # noqa: F811
    datos: dict[str, Any],
) -> None:
    _pedir(m, "T-mala", **datos)
    _pedir(m)
    [carta] = _cartas(m)
    assert carta["tareas"] == ["T-1"]


def test_con_otro_lanzador_no_se_ofrece(m: Mundo) -> None:  # noqa: F811
    _pedir(m)
    otro = Registro((Extension(nombre="x", lanza_tareas=True),))
    assert ofrecer_automaticas.sin_empezar(m.store, m.nucleo.cfg, otro, m.ahora) == []


def test_al_encender_se_pide_el_uso_y_arranca_sin_esperar(m: Mundo) -> None:  # noqa: F811
    _pedir(m, lastAction={})
    m.encender("web")
    m.semana = None

    def sondeo() -> bool:
        m.semana = 0.1
        m.uso()
        return True

    m.renueva = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    m.nucleo.extra["sondeo_uso"] = sondeo
    m.runner.reloj = datetime.now(UTC)  # `arrancar_ya` mira la hora de verdad
    asyncio.run(ofrecer_automaticas.arrancar_ya(m.nucleo))
    assert m.datos("T-1")["status"] == "running"


def _aviso(x: Mundo, tid: str = "T-1") -> str | None:
    return ofrecer_automaticas.aviso(x.store, x.nucleo.cfg, Registro(), tid, x.ahora)


def test_el_chat_que_la_apunta_lo_sabe(m: Mundo) -> None:  # noqa: F811
    _pedir(m)
    aviso = _aviso(m)
    assert aviso and "no empezará sola" in aviso and "Encender y empezar" in aviso
    m.encender("web")
    assert _aviso(m) is None


@pytest.mark.parametrize("caso", ["bloqueada", "solo carpeta", "otro lanzador", "sin registro"])
def test_el_chat_no_promete_una_carta_que_no_sale(
    m: Mundo,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    caso: str,
) -> None:
    m.tarea("T-9", owner="yo")
    _pedir(m, **({"blockedBy": ["T-9"]} if caso == "bloqueada" else {}))
    registro: Registro | None = Registro()
    if caso == "solo carpeta":
        # Sin poner la marca de verdad: la config de las pruebas la comparten todas
        monkeypatch.setattr(solo_carpeta, "activo", lambda cfg: True)
    if caso == "otro lanzador":
        registro = Registro((Extension(nombre="x", lanza_tareas=True),))
    if caso == "sin registro":  # la terminal, cuando no puede leer la configuración
        registro = None
    aviso = ofrecer_automaticas.aviso(m.store, m.nucleo.cfg, registro, "T-1", m.ahora)
    if caso == "otro lanzador":  # las lanza él: no se dice que no empezará
        assert aviso is None
        return
    assert aviso and "no empezará sola" in aviso
    assert "Encender y empezar" not in aviso


def test_la_ruta_exige_ids_y_respuesta(tmp_path: Path) -> None:
    c, h = _cliente(tmp_path)
    assert c.post("/api/automaticas/ofrecer", json={}, headers=h).status_code == 400
    r = c.post("/api/automaticas/ofrecer", json={"ids": ["T-1"], "empezar": True}, headers=h)
    assert r.status_code == 200, r.text
