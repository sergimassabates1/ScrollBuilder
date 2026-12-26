import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bandeja import uso
from bandeja.store import Store
from bandeja.uso import HISTORIAL, Sondeo, argv_sondeo, leer, registrar, ventanas, viejo

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
FUTURO = 4102444800  # 2100-01-01
PASADO = 946684800  # 2000-01-01


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _w(nombre: str, u: float, resets: int = FUTURO) -> dict:  # type: ignore[type-arg]
    return {"unifiedWindows": {nombre: {"utilization": u, "resetsAt": resets}}}


def test_ventanas_del_evento_real() -> None:
    info = {
        "status": "allowed",
        "resetsAt": FUTURO,
        "rateLimitType": "seven_day",
        "overageStatus": "rejected",
        "unifiedWindows": {"seven_day": {"utilization": 0.56, "resetsAt": FUTURO}},
    }
    assert ventanas(info) == {
        "seven_day": {"utilization": 0.56, "resetsAt": "2100-01-01T00:00:00Z"}
    }


def test_ventanas_ignora_basura_y_acota() -> None:
    assert ventanas(None) == {}
    assert ventanas({"unifiedWindows": "x"}) == {}
    info = {
        "unifiedWindows": {
            "five_hour": {"utilization": 1.7, "resetsAt": FUTURO},
            "seven_day": {"utilization": "nada"},
            "raro": 3,
        }
    }
    assert ventanas(info) == {"five_hour": {"utilization": 1.0, "resetsAt": "2100-01-01T00:00:00Z"}}


def test_registrar_funde_ventanas(store: Store) -> None:
    assert registrar(store, _w("seven_day", 0.5), "run")
    assert registrar(store, _w("five_hour", 0.2), "run")
    assert registrar(store, _w("seven_day", 0.6), "sondeo")
    assert not registrar(store, {"status": "allowed"}, "run")
    dato = leer(store)
    assert {k: v["utilization"] for k, v in dato["windows"].items()} == {
        "seven_day": 0.6,
        "five_hour": 0.2,
    }
    assert store.get("uso", "claude")["data"]["source"] == "sondeo"  # type: ignore[index]


def _reloj(monkeypatch: pytest.MonkeyPatch, inicio: str = "2026-11-21T10:00:00Z") -> list[str]:
    """Reloj controlable de `uso._ahora`: cambia `reloj[0]` para mover el tiempo."""
    reloj = [inicio]
    monkeypatch.setattr(uso, "_ahora", lambda: reloj[0])
    return reloj


def test_registrar_anade_al_historial(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    reloj = _reloj(monkeypatch)
    registrar(store, _w("seven_day", 0.5), "run")
    reloj[0] = "2026-11-21T10:10:00Z"
    registrar(store, _w("seven_day", 0.6), "run")
    puntos = store.get("uso", HISTORIAL)["data"]["puntos"]  # type: ignore[index]
    assert [p["u"] for p in puntos] == [0.5, 0.6]
    assert all(p["resetsAt"] == "2100-01-01T00:00:00Z" and p["at"] for p in puntos)


def test_historial_se_vacia_al_cambiar_de_semana(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloj = _reloj(monkeypatch)
    registrar(store, _w("seven_day", 0.5), "run")
    reloj[0] = "2026-11-21T10:10:00Z"
    registrar(store, _w("seven_day", 0.6), "run")
    reloj[0] = "2026-11-21T10:20:00Z"
    registrar(store, _w("seven_day", 0.1, FUTURO + 7 * 86400), "run")
    puntos = store.get("uso", HISTORIAL)["data"]["puntos"]  # type: ignore[index]
    assert [p["u"] for p in puntos] == [0.1]
    assert puntos[0]["resetsAt"] == "2100-01-08T00:00:00Z"


def test_historial_ignora_evento_de_la_semana_anterior(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloj = _reloj(monkeypatch)
    registrar(store, _w("seven_day", 0.5), "run")
    reloj[0] = "2026-11-21T10:10:00Z"
    registrar(store, _w("seven_day", 0.9, FUTURO - 7 * 86400), "run")  # evento atrasado
    puntos = store.get("uso", HISTORIAL)["data"]["puntos"]  # type: ignore[index]
    assert [p["u"] for p in puntos] == [0.5]


def test_historial_ignora_resets_none(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    reloj = _reloj(monkeypatch)
    registrar(store, _w("seven_day", 0.5), "run")
    reloj[0] = "2026-11-21T10:10:00Z"
    registrar(store, _w("seven_day", 0.7, None), "run")  # type: ignore[arg-type]
    puntos = store.get("uso", HISTORIAL)["data"]["puntos"]  # type: ignore[index]
    assert [p["u"] for p in puntos] == [0.5]
    # el dato de uso sí se guarda aunque no haya punto
    assert leer(store)["windows"]["seven_day"]["utilization"] == 0.7


def test_historial_sustituye_el_punto_de_hace_menos_de_5_min(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloj = _reloj(monkeypatch)

    def ats() -> list[str]:
        return [p["at"] for p in store.get("uso", HISTORIAL)["data"]["puntos"]]  # type: ignore[index]

    registrar(store, _w("seven_day", 0.5), "run")  # 10:00
    reloj[0] = "2026-11-21T10:01:00Z"
    registrar(store, _w("seven_day", 0.55), "run")  # con menos de 2 puntos siempre se añade
    assert ats() == ["2026-11-21T10:00:00Z", "2026-11-21T10:01:00Z"]
    reloj[0] = "2026-11-21T10:03:00Z"
    registrar(store, _w("seven_day", 0.6), "run")  # a menos de 5 min del ancla: sustituye
    assert ats() == ["2026-11-21T10:00:00Z", "2026-11-21T10:03:00Z"]
    reloj[0] = "2026-11-21T10:05:00Z"
    registrar(store, _w("seven_day", 0.7), "run")  # 5 min exactos desde el ancla: añade
    assert ats() == ["2026-11-21T10:00:00Z", "2026-11-21T10:03:00Z", "2026-11-21T10:05:00Z"]


def test_historial_rafaga_larga_guarda_un_punto_cada_5_min(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloj = _reloj(monkeypatch)
    for minuto in range(13):  # un evento por minuto durante 12 min
        reloj[0] = f"2026-11-21T10:{minuto:02d}:00Z"
        registrar(store, _w("seven_day", 0.5 + minuto / 100), "run")
    puntos = store.get("uso", HISTORIAL)["data"]["puntos"]  # type: ignore[index]
    assert [p["at"][11:16] for p in puntos] == ["10:00", "10:04", "10:08", "10:12"]
    assert puntos[-1]["u"] == pytest.approx(0.62)  # el último es provisional pero el más reciente


def test_historial_solo_con_ventana_semanal(store: Store) -> None:
    registrar(store, _w("five_hour", 0.2), "run")
    assert store.get("uso", HISTORIAL) is None
    assert leer(store)["windows"]["five_hour"]["utilization"] == 0.2


def test_historial_roto_no_impide_guardar_el_uso(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla(*a: object, **k: object) -> None:
        raise RuntimeError("historial roto")

    monkeypatch.setattr(uso, "anadir_punto", falla)
    assert registrar(store, _w("seven_day", 0.5), "run")
    assert leer(store)["windows"]["seven_day"]["utilization"] == 0.5


def test_leer_quita_ventanas_reiniciadas(store: Store) -> None:
    info = {
        "unifiedWindows": {
            "five_hour": {"utilization": 0.9, "resetsAt": PASADO},
            "seven_day": {"utilization": 0.3, "resetsAt": FUTURO},
        }
    }
    registrar(store, info, "run")
    assert list(leer(store)["windows"]) == ["seven_day"]


def test_leer_sin_dato(store: Store) -> None:
    dato = leer(store)
    assert dato == {"windows": {}, "at": None}
    assert viejo(dato)


def test_viejo_segun_edad() -> None:
    ahora = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)

    def iso(d: datetime) -> str:
        return d.isoformat().replace("+00:00", "Z")

    assert not viejo({"at": iso(ahora - timedelta(minutes=5))}, ahora)
    assert viejo({"at": iso(ahora - timedelta(minutes=20))}, ahora)


def test_argv_sondeo_barato() -> None:
    argv = argv_sondeo("claude")
    assert argv[argv.index("--model") + 1] == "haiku"
    assert argv[argv.index("--tools") + 1] == ""
    assert "--no-session-persistence" in argv
    assert "--strict-mcp-config" in argv
    assert "bypassPermissions" not in argv


def test_sondeo_guarda_el_evento_sin_clave_si_se_quita(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    monkeypatch.setenv("FAKE_CLAUDE_USO", "0.42")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-mia")
    monkeypatch.setattr("bandeja.entorno._quitar", True)

    async def correr() -> None:
        s = Sondeo(store, FAKE)
        assert s.lanzar()
        assert s.lanzar()  # sigue el que corre, no lanza otro
        assert s._tarea is not None
        await s._tarea

    asyncio.run(correr())
    assert leer(store)["windows"]["seven_day"]["utilization"] == 0.42
    llamadas = [json.loads(x) for x in log.read_text().splitlines()]
    assert len(llamadas) == 1
    assert llamadas[0]["env"]["ANTHROPIC_API_KEY"] is None


def test_con_clave_del_usuario_no_se_sondea(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-mia")
    assert not Sondeo(store, FAKE).lanzar()


def test_una_clave_vacia_no_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert not uso.con_clave()


def test_sondeo_fallido_no_se_repite_en_bucle(store: Store, tmp_path: Path) -> None:
    async def correr() -> bool:
        s = Sondeo(store, "/no/existe/claude")
        assert s.lanzar()
        assert s._tarea is not None
        await s._tarea
        return s.lanzar()  # sin dato, pero dentro del margen: no se relanza

    assert asyncio.run(correr()) is False


def test_sondeo_sin_claude_no_rompe(store: Store) -> None:
    asyncio.run(Sondeo(store, "/no/existe/claude").sondear())
    assert leer(store)["windows"] == {}
