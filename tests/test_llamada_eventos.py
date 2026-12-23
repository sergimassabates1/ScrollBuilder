"""Los eventos del store para la voz: lo que ha pasado en la bandeja
desde la última vez que la llamada preguntó, con un store de mentira y sin nada fuera del paquete."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja.llamada import eventos
from bandeja.store import Store

AHORA = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _memoria_limpia(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    eventos.olvidar()
    monkeypatch.setattr(eventos, "MIN_ENTRE_LECTURAS_S", 0.0)  # sin freno entre lecturas
    yield
    eventos.olvidar()


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _encargo(store: Store, tid: str = "VOZ-1", estado: str = "running", **extra: Any) -> None:
    store.set(
        "tasks",
        tid,
        {
            "scope": "proy-a",
            "title": "Informe de precios",
            "status": estado,
            "source": "usuario:voz",
            "owner": "proy-a-cto",
            "lastAction": {
                "at": "2026-12-16T09:00:00Z",
                "by": "proy-a-cto",
                "summary": "en marcha",
            },
            **extra,
        },
        None,
    )


def _cerrar(store: Store, tid: str, estado: str = "done", por: str = "proy-a-cto") -> None:
    d = store.get("tasks", tid)
    assert d is not None
    cambios = {"status": estado, "lastAction": {"at": "2026-12-16T09:30:00Z", "by": por}}
    store.update("tasks", tid, cambios, d["version"])


def _leer(store: Store, desde: int | None, **kw: Any) -> dict[str, Any]:
    return eventos.eventos_store(store, "ll-1", desde, AHORA, **kw)


def test_la_primera_lectura_es_la_foto_de_partida_y_no_trae_eventos(store: Store) -> None:
    _encargo(store, estado="done")
    r = _leer(store, None)
    assert r["base"] is True and r["eventos"] == [] and isinstance(r["seq"], int)


def test_cerrar_un_encargo_durante_la_llamada_da_el_evento_una_sola_vez(store: Store) -> None:
    _encargo(store)
    seq = _leer(store, None)["seq"]
    _cerrar(store, "VOZ-1")
    r = _leer(store, seq)
    (e,) = r["eventos"]
    assert e == {
        "id": "tarea:VOZ-1:done",
        "tipo": "encargo_terminado",
        "titulo": "Informe de precios",
        "proyecto": "proy-a",
    }
    assert _leer(store, r["seq"])["eventos"] == []  # no se repite


def test_un_encargo_que_falla_se_avisa_y_lo_que_cierra_la_propia_persona_no(store: Store) -> None:
    _encargo(store, "VOZ-1")
    _encargo(store, "VOZ-2")
    seq = _leer(store, None)["seq"]
    _cerrar(store, "VOZ-1", "failed")
    _cerrar(store, "VOZ-2", "done", por="yo")
    assert [e["tipo"] for e in _leer(store, seq)["eventos"]] == ["encargo_fallado"]


def test_solo_cuentan_los_encargos_de_la_voz_y_no_los_recordatorios(store: Store) -> None:
    _encargo(store, "VOZ-1", source="otra-cosa")
    _encargo(store, "VOZ-2", kind="recordatorio")
    seq = _leer(store, None)["seq"]
    _cerrar(store, "VOZ-1")
    _cerrar(store, "VOZ-2")
    assert _leer(store, seq)["eventos"] == []


def test_una_extension_dice_que_es_un_encargo(store: Store) -> None:
    _encargo(store, "VOZ-1", source="ana:voz")
    seq = _leer(store, None, es_encargo=lambda t: t.get("source") == "ana:voz")["seq"]
    _cerrar(store, "VOZ-1")
    r = _leer(store, seq, es_encargo=lambda t: t.get("source") == "ana:voz")
    assert [e["tipo"] for e in r["eventos"]] == ["encargo_terminado"]


def test_las_tarjetas_de_una_extension_avisan_y_la_entrega_se_junta_con_el_encargo(
    store: Store,
) -> None:
    """La carta «Resultado» de un encargo que acaba de terminar no es otra noticia: va en la misma."""
    _encargo(store)
    nuevas: list[dict[str, Any]] = []
    kw = {"avisos": lambda ahora: list(nuevas)}
    seq = _leer(store, None, **kw)["seq"]
    nuevas.append({"key": "x:1", "titulo": "Una carta\ncualquiera", "proyecto": "proy-a"})
    _cerrar(store, "VOZ-1")  # un cambio en el store hace que se lea
    nuevas.append({"key": "e:VOZ-1@1", "titulo": "Entrega: Informe", "tarea": "VOZ-1"})
    r = _leer(store, seq, **kw)
    por_tipo = {e["tipo"]: e for e in r["eventos"]}
    assert set(por_tipo) == {"tarjeta_nueva", "encargo_terminado"}
    assert por_tipo["tarjeta_nueva"]["titulo"] == "Una carta cualquiera"
    assert por_tipo["encargo_terminado"]["resultado"] is True
    assert "tarea" not in por_tipo["tarjeta_nueva"]  # el aviso interno no sale a la voz


def test_lo_que_la_persona_pidio_no_oir_no_sale_y_no_vuelve(store: Store) -> None:
    _encargo(store)
    seq = _leer(store, None)["seq"]
    _cerrar(store, "VOZ-1", "failed")
    # «No me avises de encargos» incluye los que fallan.
    r = _leer(store, seq, no_preguntar={"encargo_terminado"})
    assert r["eventos"] == []
    assert _leer(store, r["seq"])["eventos"] == []


def test_sin_cambios_no_se_lee_nada_y_los_eventos_tienen_tope(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    seq = _leer(store, None)["seq"]
    llamadas: list[int] = []
    with monkeypatch.context() as m:
        m.setattr(eventos, "_foto", lambda *a, **k: llamadas.append(1) or ({}, {}))
        assert _leer(store, seq)["eventos"] == [] and llamadas == []
    for n in range(eventos.EVENTOS_MAX + 4):
        _encargo(store, f"VOZ-{n}")
    seq = _leer(store, None)["seq"]
    for n in range(eventos.EVENTOS_MAX + 4):
        _cerrar(store, f"VOZ-{n}")
    assert len(_leer(store, seq)["eventos"]) == eventos.EVENTOS_MAX


class _Runner:
    def __init__(self) -> None:
        self.activas: dict[str, dict[str, Any]] = {}

    def actividad(self, sesion: str) -> dict[str, Any] | None:
        return self.activas.get(sesion)


def test_una_conversacion_seguida_cuenta_lo_que_hace_y_cuando_acaba(store: Store) -> None:
    runner = _Runner()
    t = [0.0]
    eventos.seguir(store, runner, "ll-1", "c1", "Entorno local", trabajando_ya=True)
    runner.activas["c1"] = {"herramienta": "WebSearch", "pasos": 1}
    [e] = eventos.eventos_conversaciones(store, runner, "ll-1", reloj=lambda: t[0])
    assert (e["tipo"], e["detalle"]) == ("conversacion_actividad", "buscando en la web")
    # La misma actividad no se repite, ni dentro del tiempo mínimo entre avisos.
    assert eventos.eventos_conversaciones(store, runner, "ll-1", reloj=lambda: t[0]) == []
    # Termina: sale de la memoria del runner y su último run queda en el store.
    del runner.activas["c1"]
    store.set(
        "runs", "r1", {"session": "c1", "status": "done", "createdAt": "2026-12-16T09:00:00Z"}, None
    )
    [fin] = eventos.eventos_conversaciones(store, runner, "ll-1", reloj=lambda: t[0])
    assert (fin["tipo"], fin["sesion"]) == ("conversacion_respondio", "c1")
    assert eventos.eventos_conversaciones(store, runner, "otra-llamada") == []
    # Una llamada que no sigue nada no devuelve nada, y la foto de partida no gasta eventos.
    base = {"seq": 1, "eventos": [], "base": True}
    assert eventos.con_conversaciones(base, store, runner, "ll-1") == base
