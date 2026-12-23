"""Planificador: el respaldo (si hay repo) y los trabajos que aportan las extensiones."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import planificador
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro, Trabajo
from bandeja.store import Store

AHORA = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)


class Respaldos:
    """Un `respaldar` falso: apunta cada llamada."""

    def __init__(self, falla: bool = False) -> None:
        self.llamadas: list[tuple[Store, Path]] = []
        self.falla = falla

    def __call__(self, store: Store, repo: Path) -> None:
        self.llamadas.append((store, repo))
        if self.falla:
            raise RuntimeError("git no responde")


class Llamadas:
    def __init__(self) -> None:
        self.por_trabajo: dict[str, list[datetime]] = {}

    def trabajo(self, nombre: str, *, devuelve: bool = True, falla: bool = False) -> Any:
        async def fn(_n: Nucleo, ahora: datetime) -> bool:
            self.por_trabajo.setdefault(nombre, []).append(ahora)
            if falla:
                raise RuntimeError(f"{nombre} roto")
            return devuelve

        return fn


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _nucleo(store: Store, tmp_path: Path, *extensiones: Extension, **cfg: Any) -> Nucleo:
    config = Config(data_dir=tmp_path / "datos", **cfg)
    return Nucleo(store=store, cfg=config, registro=Registro(list(extensiones)))


def _ronda(nucleo: Nucleo, ahora: datetime, respaldar: Respaldos | None = None) -> list[str]:
    return asyncio.run(planificador.ronda(nucleo, ahora=ahora, respaldar=respaldar or Respaldos()))


# --- toca ---------------------------------------------------------------------------------------


def test_toca_si_nunca_se_hizo_o_pasó_el_intervalo() -> None:
    assert planificador.toca(None, AHORA, 60)
    hace_59 = (AHORA - timedelta(minutes=59)).strftime("%Y-%m-%dT%H:%M:%SZ")
    hace_60 = (AHORA - timedelta(minutes=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert not planificador.toca(hace_59, AHORA, 60)
    assert planificador.toca(hace_60, AHORA, 60)


# --- respaldo -----------------------------------------------------------------------------------


def test_sin_respaldo_repo_no_hay_respaldo(store: Store, tmp_path: Path) -> None:
    resp = Respaldos()
    assert _ronda(_nucleo(store, tmp_path), AHORA, resp) == []
    assert resp.llamadas == []
    assert store.get("config", planificador.DOC) is None  # y no se ensucia el store


def test_con_respaldo_repo_respalda_la_primera_vez(store: Store, tmp_path: Path) -> None:
    resp = Respaldos()
    nucleo = _nucleo(store, tmp_path, respaldo_repo=tmp_path / "repo")
    assert _ronda(nucleo, AHORA, resp) == ["respaldo"]
    assert resp.llamadas == [(store, nucleo.cfg.respaldo_repo)]
    doc = store.get("config", planificador.DOC)
    assert doc is not None and doc["data"]["ultimo"]["respaldo"] == "2026-11-30T10:00:00Z"


def test_el_respaldo_va_cada_backup_every_minutes(store: Store, tmp_path: Path) -> None:
    resp = Respaldos()
    nucleo = _nucleo(store, tmp_path, respaldo_repo=tmp_path / "r", backup_every_minutes=30)
    _ronda(nucleo, AHORA, resp)
    assert _ronda(nucleo, AHORA + timedelta(minutes=29), resp) == []
    assert _ronda(nucleo, AHORA + timedelta(minutes=30), resp) == ["respaldo"]
    assert len(resp.llamadas) == 2


def test_un_reinicio_no_repite_el_respaldo(store: Store, tmp_path: Path) -> None:
    resp = Respaldos()
    cfg = {"respaldo_repo": tmp_path / "r"}
    _ronda(_nucleo(store, tmp_path, **cfg), AHORA, resp)
    # otro proceso con el mismo store: el estado vive en el store, no en memoria
    assert _ronda(_nucleo(store, tmp_path, **cfg), AHORA + timedelta(minutes=5), resp) == []
    assert len(resp.llamadas) == 1


def test_un_respaldo_que_falla_no_tumba_la_ronda_ni_se_da_por_hecho(
    store: Store, tmp_path: Path
) -> None:
    resp = Respaldos(falla=True)
    ll = Llamadas()
    ext = Extension(nombre="e", trabajos=[Trabajo("t", ll.trabajo("t"))])
    nucleo = _nucleo(store, tmp_path, ext, respaldo_repo=tmp_path / "r")
    assert _ronda(nucleo, AHORA, resp) == ["e:t"]  # el trabajo corre; el respaldo no consta hecho
    doc = store.get("config", planificador.DOC)
    assert doc is not None and "respaldo" not in doc["data"]["ultimo"]
    assert doc["data"]["respaldo_fallos"] == 1
    assert _ronda(nucleo, AHORA + timedelta(minutes=10), resp) == ["e:t"]  # no se martillea
    assert len(resp.llamadas) == 1


class PushFalso:
    def __init__(self) -> None:
        self.avisos: list[dict[str, Any]] = []

    def avisar(self, aviso: dict[str, Any]) -> dict[str, int]:
        self.avisos.append(aviso)
        return {"enviados": 1, "fallos": 0, "quitados": 0}


def test_respaldo_fallido_avisa_a_la_segunda_y_lo_repite_cada_dia(
    store: Store, tmp_path: Path
) -> None:
    """Si el aviso saliera una sola vez, un respaldo parado pasaría semanas sin que nadie lo viera
    (698 fallos seguidos con un único aviso)."""
    resp = Respaldos(falla=True)
    push = PushFalso()
    nucleo = _nucleo(store, tmp_path, respaldo_repo=tmp_path / "r")
    nucleo.extra["push"] = push
    _ronda(nucleo, AHORA, resp)
    assert push.avisos == []  # un fallo suelto no avisa
    t2 = AHORA + timedelta(minutes=planificador.REINTENTO_RESPALDO_MIN)
    _ronda(nucleo, t2, resp)
    assert len(resp.llamadas) == 2  # el reintento llega antes que la hora siguiente
    assert len(push.avisos) == 1
    assert "respaldo" in push.avisos[0]["title"].lower()
    assert "git no responde" in push.avisos[0]["body"]
    _ronda(nucleo, t2 + timedelta(minutes=15), resp)  # tercer fallo: ya está avisado
    assert len(push.avisos) == 1
    _ronda(nucleo, t2 + timedelta(hours=24), resp)
    assert len(push.avisos) == 2


def test_un_aviso_que_no_llega_a_ningun_movil_se_vuelve_a_intentar(
    store: Store, tmp_path: Path
) -> None:
    """Si contara como avisado sin llegar a nadie, el fallo se callaría un día entero."""

    class PushSinMoviles(PushFalso):
        def avisar(self, aviso: dict[str, Any]) -> dict[str, int]:
            super().avisar(aviso)
            return {"enviados": 0, "fallos": 1, "quitados": 0}

    push = PushSinMoviles()
    nucleo = _nucleo(store, tmp_path, respaldo_repo=tmp_path / "r")
    nucleo.extra["push"] = push
    for i in range(3):
        _ronda(nucleo, AHORA + timedelta(minutes=15 * i), Respaldos(falla=True))
    assert len(push.avisos) == 2


def test_respaldo_que_vuelve_a_ir_bien_limpia_los_fallos(store: Store, tmp_path: Path) -> None:
    resp = Respaldos(falla=True)
    push = PushFalso()
    nucleo = _nucleo(store, tmp_path, respaldo_repo=tmp_path / "r")
    nucleo.extra["push"] = push
    _ronda(nucleo, AHORA, resp)
    _ronda(nucleo, AHORA + timedelta(minutes=15), resp)
    resp.falla = False
    t3 = AHORA + timedelta(minutes=30)
    assert _ronda(nucleo, t3, resp) == ["respaldo"]
    doc = store.get("config", planificador.DOC)
    assert doc is not None
    assert doc["data"]["ultimo"]["respaldo"] == "2026-11-30T10:30:00Z"
    assert not {"respaldo_fallos", "respaldo_avisado", "respaldo_intento"} & set(doc["data"])
    assert _ronda(nucleo, t3 + timedelta(minutes=20), resp) == []  # vuelve a su ritmo normal


def test_respaldo_fallido_sin_push_no_rompe_la_ronda(store: Store, tmp_path: Path) -> None:
    resp = Respaldos(falla=True)
    nucleo = _nucleo(store, tmp_path, respaldo_repo=tmp_path / "r")
    _ronda(nucleo, AHORA, resp)
    _ronda(nucleo, AHORA + timedelta(minutes=15), resp)
    assert len(resp.llamadas) == 2


# --- trabajos de extensiones ---------------------------------------------------------------------


def test_trabajo_sin_cada_minutos_se_llama_en_cada_vuelta(store: Store, tmp_path: Path) -> None:
    ll = Llamadas()
    ext = Extension(nombre="e", trabajos=[Trabajo("siempre", ll.trabajo("siempre"))])
    nucleo = _nucleo(store, tmp_path, ext)
    for i in range(3):
        assert _ronda(nucleo, AHORA + timedelta(seconds=60 * i)) == ["e:siempre"]
    assert len(ll.por_trabajo["siempre"]) == 3
    assert store.get("config", planificador.DOC) is None  # sin hora que guardar


def test_trabajo_que_devuelve_false_no_cuenta_como_hecho(store: Store, tmp_path: Path) -> None:
    ll = Llamadas()
    ext = Extension(nombre="e", trabajos=[Trabajo("nada", ll.trabajo("nada", devuelve=False))])
    assert _ronda(_nucleo(store, tmp_path, ext), AHORA) == []
    assert len(ll.por_trabajo["nada"]) == 1  # se llamó, pero no hizo nada


def test_trabajo_con_cada_minutos_solo_cuando_toca(store: Store, tmp_path: Path) -> None:
    ll = Llamadas()
    ext = Extension(nombre="e", trabajos=[Trabajo("cada10", ll.trabajo("cada10"), 10)])
    nucleo = _nucleo(store, tmp_path, ext)
    assert _ronda(nucleo, AHORA) == ["e:cada10"]
    assert _ronda(nucleo, AHORA + timedelta(minutes=9)) == []
    assert _ronda(nucleo, AHORA + timedelta(minutes=10)) == ["e:cada10"]
    assert [h.minute for h in ll.por_trabajo["cada10"]] == [0, 10]


def test_el_estado_va_en_config_bandeja_planificador(store: Store, tmp_path: Path) -> None:
    ll = Llamadas()
    ext = Extension(nombre="uno", trabajos=[Trabajo("a", ll.trabajo("a"), 5)])
    otra = Extension(nombre="dos", trabajos=[Trabajo("a", ll.trabajo("a2"), 5)])
    _ronda(_nucleo(store, tmp_path, ext, otra), AHORA)
    doc = store.get("config", "bandeja-planificador")
    assert doc is not None
    # misma clave de trabajo en dos extensiones: no se pisan
    assert doc["data"]["ultimo"] == {
        "uno:a": "2026-11-30T10:00:00Z",
        "dos:a": "2026-11-30T10:00:00Z",
    }
    assert planificador.DOC == "bandeja-planificador"


def test_un_trabajo_que_falla_no_para_a_los_demas(store: Store, tmp_path: Path) -> None:
    ll = Llamadas()
    ext = Extension(
        nombre="e",
        trabajos=[
            Trabajo("roto", ll.trabajo("roto", falla=True)),
            Trabajo("sano", ll.trabajo("sano")),
        ],
    )
    otra = Extension(nombre="o", trabajos=[Trabajo("tambien", ll.trabajo("tambien"))])
    assert _ronda(_nucleo(store, tmp_path, ext, otra), AHORA) == ["e:sano", "o:tambien"]
    assert len(ll.por_trabajo["roto"]) == 1


def test_un_trabajo_periodico_que_falla_espera_su_ventana(store: Store, tmp_path: Path) -> None:
    ll = Llamadas()
    ext = Extension(nombre="e", trabajos=[Trabajo("roto", ll.trabajo("roto", falla=True), 15)])
    nucleo = _nucleo(store, tmp_path, ext)
    assert _ronda(nucleo, AHORA) == []
    assert _ronda(nucleo, AHORA + timedelta(minutes=1)) == []
    assert len(ll.por_trabajo["roto"]) == 1  # no se martillea cada minuto
    _ronda(nucleo, AHORA + timedelta(minutes=15))
    assert len(ll.por_trabajo["roto"]) == 2


def test_el_trabajo_recibe_el_nucleo_y_la_hora(store: Store, tmp_path: Path) -> None:
    visto: list[tuple[Nucleo, datetime]] = []

    async def fn(n: Nucleo, ahora: datetime) -> bool:
        visto.append((n, ahora))
        return True

    nucleo = _nucleo(store, tmp_path, Extension(nombre="e", trabajos=[Trabajo("t", fn)]))
    _ronda(nucleo, AHORA)
    assert visto == [(nucleo, AHORA)]


def test_sin_registro_no_hay_trabajos(store: Store, tmp_path: Path) -> None:
    nucleo = Nucleo(store=store, cfg=Config(data_dir=tmp_path / "d"))
    assert _ronda(nucleo, AHORA) == []


# --- bucle --------------------------------------------------------------------------------------


def test_el_bucle_da_una_vuelta_por_tick_y_sigue_aunque_falle(store: Store, tmp_path: Path) -> None:
    ll = Llamadas()
    ext = Extension(nombre="e", trabajos=[Trabajo("t", ll.trabajo("t"))])
    nucleo = _nucleo(store, tmp_path, ext)
    horas = iter(AHORA + timedelta(seconds=60 * i) for i in range(10))
    dormido: list[float] = []

    async def dormir(s: float) -> None:
        dormido.append(s)

    asyncio.run(planificador.bucle(nucleo, clock=lambda: next(horas), sleep=dormir, iteraciones=3))
    assert len(ll.por_trabajo["t"]) == 3
    assert dormido == [planificador.TICK_S] * 3


def test_el_bucle_sobrevive_a_una_ronda_rota(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    llamadas = 0

    async def rota(*_a: Any, **_k: Any) -> list[str]:
        nonlocal llamadas
        llamadas += 1
        raise RuntimeError("fallo de la ronda")

    monkeypatch.setattr(planificador, "ronda", rota)

    async def dormir(_s: float) -> None:
        return None

    asyncio.run(planificador.bucle(_nucleo(store, tmp_path), sleep=dormir, iteraciones=2))
    assert llamadas == 2
