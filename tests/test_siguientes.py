"""Los siguientes objetivos: una carta por proyecto cuando casi ha cumplido los suyos, y lo que
pasa al contestarla. Claude es falso."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_automaticas_web import _cliente

from bandeja import bloqueos, directivas, siguientes, titulos
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

AHORA = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)
DOS = [
    {"titulo": "Vender a diez empresas", "porque": "La web ya cobra", "primer_paso": "Listarlas"},
    {"titulo": "Abrir en Portugal", "porque": "Mismo envío", "primer_paso": "Traducir la portada"},
]


@pytest.fixture
def pedidos(monkeypatch: pytest.MonkeyPatch) -> Any:
    lista = type("Pedidos", (list,), {"respuesta": json.dumps(DOS)})()

    async def preguntar(argv: list[str], datos: bytes, env: Any, t: Any, **kw: Any) -> str | None:
        lista.append({"argv": argv, "datos": datos.decode()})
        uso = {"claude-sonnet": {"inputTokens": 900, "outputTokens": 100}}
        kw["al_evento"]({"type": "result", "modelUsage": uso})
        return lista.respuesta

    monkeypatch.setattr(titulos, "preguntar", preguntar)
    return lista


def _meta(n: Any, gid: str, horizonte: str, hechas: int = 0, de: int = 0, **mas: Any) -> None:
    n.store.set("goals", gid, {"scope": "web", "title": gid, "horizon": horizonte, **mas}, None)
    for i in range(de):
        t = {"scope": "web", "title": f"{gid} {i}", "goal": gid}
        n.store.set(
            "tasks", f"{gid}-{i}", {**t, "status": "done" if i < hechas else "pending"}, None
        )


def _mundo(tmp_path: Path, casi: bool = True) -> Any:
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Tienda"}},
        }
    )
    n = SimpleNamespace(
        store=Store(tmp_path / "t.db"), cfg=cfg, extra={}, runner=None, registro=Registro()
    )
    n.store.set("uso", "claude", _uso(AHORA), None)
    if casi:
        _meta(n, "Destino", "destino")
        _meta(n, "Estrenar", "mes", 19, 20, parent="Destino")
    return n


def _uso(at: datetime, gastado: float = 0.2) -> dict[str, Any]:
    semana = {"utilization": gastado, "resetsAt": (at + timedelta(days=3)).isoformat()}
    return {"windows": {"seven_day": semana}, "at": at.isoformat()}


def _pasada(n: Any, cuando: datetime = AHORA, gastado: float = 0.2) -> bool:
    n.store.set("uso", "claude", _uso(cuando, gastado), n.store.get("uso", "claude")["version"])

    async def una() -> bool:
        lanzada = await siguientes.programada(n, cuando)
        if tarea := n.extra.get("siguientes_tarea"):
            await tarea
        return lanzada

    return asyncio.run(una())


def _cartas(n: Any, cuando: datetime = AHORA) -> list[dict[str, Any]]:
    return siguientes.tarjetas(n.store, n.cfg, None, cuando)


def _de(n: Any, coleccion: str, titulo: str) -> list[dict[str, Any]]:
    return [d["data"] for d in n.store.list(coleccion) if d["data"].get("title") == titulo]


def test_casi_cumplido_propone_una_vez_y_a_medias_no(tmp_path: Path, pedidos: Any) -> None:
    """Si se mide mal el avance, la persona recibe preguntas de proyectos a medias o ninguna."""
    n = _mundo(tmp_path)
    assert _pasada(n) and not _pasada(n)
    [carta] = _cartas(n)
    assert carta["pct"] == 95 and [o["titulo"] for o in carta["opciones"]] == [
        d["titulo"] for d in DOS
    ]
    [gasto] = [d["data"] for d in n.store.list("gastos")]
    assert (gasto["tipo"], gasto["scope"]) == ("siguientes", "web")
    # Un objetivo nuevo puesto a mano es la respuesta: la carta sobra
    _meta(n, "Nuevo", "mes", 0, 2)
    assert _cartas(n) == []
    assert not _pasada(n, AHORA + timedelta(days=20)) and len(pedidos) == 1


@pytest.mark.parametrize(
    ("metas", "sale"),
    [
        ([], None),  # nunca tuvo objetivos: no es que los haya cumplido
        ([("A", "destino", 9, 10, {})], None),
        ([("A", "mes", 8, 10, {})], None),
        ([("A", "mes", 10, 10, {"kpi": {"value": 0, "target": 10}})], None),  # manda su cifra
        ([("A", "mes", 1, 1, {}), ("P", "mes", 0, 0, {"status": "propuesto"})], None),
        ([("A", "mes", 0, 0, {"status": "logrado"}), ("D", "destino", 0, 0, {})], 100),
        ([(f"A{i}", "semana", 1, 1, {}) for i in range(12)] + [("N", "mes", 0, 1, {})], None),
        ([(f"A{i}", "semana", 1, 1, {}) for i in range(12)] + [("N", "semana", 0, 1, {})], 92),
    ],
)
def test_cuando_toca(tmp_path: Path, metas: list[Any], sale: int | None) -> None:
    n = _mundo(tmp_path, casi=False)
    for gid, horizonte, hechas, de, mas in metas:
        _meta(n, gid, horizonte, hechas, de, **mas)
    assert siguientes.avance(siguientes._arbol(n.store, "web")) == sale


def test_elegir_crea_el_objetivo_con_su_tarea_y_se_deshace(tmp_path: Path, pedidos: Any) -> None:
    """Si al elegir no queda objetivo activo con trabajo, la carta no sirve de nada."""
    n = _mundo(tmp_path)
    _pasada(n)
    [carta] = _cartas(n)
    for mala in (7, -1, True, "0"):
        with pytest.raises(ValueError):
            siguientes.responder(n, carta["id"], opcion=mala, ahora=AHORA)
    siguientes.responder(n, carta["id"], opcion=1, ahora=AHORA)
    [meta] = _de(n, "goals", "Abrir en Portugal")
    assert (meta["status"], meta["horizon"], meta["parent"]) == ("activo", "mes", "Destino")
    [tarea] = _de(n, "tasks", "Traducir la portada")
    assert tarea["status"] == "frontier" and "Nada de lo escrito aquí vale" in tarea["desc"]
    assert _cartas(n) == []
    with pytest.raises(siguientes.YaNoVale):  # otra pantalla ya contestó
        siguientes.responder(n, carta["id"], opcion=0, ahora=AHORA)
    siguientes.deshacer(n, carta["id"])
    assert not _de(n, "goals", "Abrir en Portugal") and not _de(n, "tasks", "Traducir la portada")
    assert [c["id"] for c in _cartas(n)] == [carta["id"]]


def test_deshacer_no_borra_lo_que_ya_esta_en_marcha(tmp_path: Path, pedidos: Any) -> None:
    n = _mundo(tmp_path)
    _pasada(n)
    [carta] = _cartas(n)
    siguientes.responder(n, carta["id"], opcion=0, ahora=AHORA)
    [tid] = [d["id"] for d in n.store.list("tasks") if d["data"]["title"] == "Listarlas"]
    n.store.update("tasks", tid, {"status": "running"}, n.store.get("tasks", tid)["version"])
    with pytest.raises(siguientes.YaNoVale):
        siguientes.deshacer(n, carta["id"])
    assert _de(n, "goals", "Vender a diez empresas") and _de(n, "tasks", "Listarlas")


def test_el_objetivo_con_sus_palabras_no_pierde_nada(tmp_path: Path, pedidos: Any) -> None:
    """Un dictado largo no cabe en el título: lo que se corta tiene que llegar a la tarea."""
    n = _mundo(tmp_path)
    _pasada(n)
    [carta] = _cartas(n)
    dicho = "Completo para España, Italia y Portugal, " + "listo para probarlo entero " * 6 + "FIN"
    with pytest.raises(ValueError):
        siguientes.responder(n, carta["id"], texto="  ", ahora=AHORA)
    siguientes.responder(n, carta["id"], texto=dicho, ahora=AHORA)
    [meta] = [d["data"] for d in n.store.list("goals") if d["data"]["title"].startswith("Comp")]
    assert len(meta["title"]) <= 120 and meta["title"].endswith("…")
    [tarea] = [d["data"] for d in n.store.list("tasks") if d["data"].get("desc")]
    assert tarea["desc"].endswith("FIN")


def test_ahora_no_descansa_y_no_repite(tmp_path: Path, pedidos: Any) -> None:
    n = _mundo(tmp_path)
    _pasada(n)
    siguientes.responder(n, _cartas(n)[0]["id"], ahora=AHORA)
    assert _cartas(n) == [] and not _pasada(n, AHORA + timedelta(days=13))
    assert _pasada(n, AHORA + timedelta(days=14))
    assert "Abrir en Portugal" in pedidos[-1]["datos"].split('"descartados"')[1]


def test_no_gasta_apagado_en_pausa_ni_en_el_limite(tmp_path: Path, pedidos: Any) -> None:
    n = _mundo(tmp_path)
    siguientes.elegir(n.store, {"activo": False})
    assert not _pasada(n)
    siguientes.elegir(n.store, {"activo": True})
    assert not _pasada(n, gastado=0.99)
    bloqueos.guardar(n.store, {"todo": True}, AHORA, "yo", ["web"])
    assert not _pasada(n) and not pedidos


def test_si_falla_espera_un_dia_y_lo_vetado_no_sale(tmp_path: Path, pedidos: Any) -> None:
    n = _mundo(tmp_path)
    veto = {"tipo": "veto", "scope": "web", "palabras": ["portugal"], "cita": "Portugal no"}
    directivas.crear(n.store, veto, AHORA, "yo")
    pedidos.respuesta = "No sé"
    assert _pasada(n) and _cartas(n) == []
    assert not _pasada(n, AHORA + timedelta(hours=23))
    pedidos.respuesta = json.dumps(DOS)
    luego = AHORA + timedelta(days=1)
    assert _pasada(n, luego)
    assert [o["titulo"] for o in _cartas(n, luego)[0]["opciones"]] == ["Vender a diez empresas"]


def test_la_web_pide_sesion_y_se_apaga_con_piezas_ajenas(tmp_path: Path) -> None:
    cfg = Config.model_validate(
        {"data_dir": tmp_path, "auth_path": tmp_path / "a", "proyectos": {}}
    )
    c, csrf = _cliente(tmp_path, extension(cfg))
    assert c.get("/api/siguientes").json() == {"disponible": True, "activo": True}
    assert c.put("/api/siguientes", json={"activo": False}).status_code == 403
    assert not c.put("/api/siguientes", json={"activo": False}, headers=csrf).json()["activo"]
    r = c.post("/api/siguientes/responder", json={"id": "x", "opcion": 0}, headers=csrf)
    assert r.status_code == 409 and c.get("/api/bandeja").json()["siguientes"] == []
    (tmp_path / "otra").mkdir()
    sin, _ = _cliente(tmp_path / "otra", extension(cfg), ext={"mazo": {"piezas": False}})
    assert sin.get("/api/siguientes").json() == {"disponible": False, "activo": False}
