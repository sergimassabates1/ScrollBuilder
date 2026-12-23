"""Las suscripciones (Claude, OpenCode Go, Codex): de dónde salen sus %, cuál es la principal y que
pintar la web no gaste red. Con un `codex` falso y un fetch falso."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import opencode, suscripciones, uso
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.store import Store

AHORA = datetime.now(UTC)
RESETS = AHORA + timedelta(days=3)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def codex_falso(tmp_path: Path, cuenta: Any, limites: Any = None, mudo: bool = False) -> str:
    """Un `codex app-server` de mentira: contesta por stdio y mete avisos entre medias."""
    ruta = tmp_path / "codex"
    ruta.write_text(
        f"""#!{sys.executable}
import json, sys, time
if {mudo!r}:
    time.sleep(60)
for linea in sys.stdin:
    m = json.loads(linea)
    if "id" not in m:
        continue
    print(json.dumps({{"method": "aviso/cualquiera", "params": {{}}}}), flush=True)
    r = {{"initialize": {{}}, "account/read": {{"account": json.loads({json.dumps(cuenta)!r})}},
         "account/rateLimits/read": {{"rateLimits": json.loads({json.dumps(limites)!r})}}}}
    print(json.dumps({{"id": m["id"], "result": r[m["method"]]}}), flush=True)
"""
    )
    ruta.chmod(0o755)
    return str(ruta)


CHATGPT = {"type": "chatgpt", "planType": "plus"}
LIMITES = {
    "primary": {"usedPercent": 37, "windowDurationMins": 300, "resetsAt": int(RESETS.timestamp())},
    "secondary": {"usedPercent": 81, "windowDurationMins": 10080, "resetsAt": None},
}


def go(semana: float, resets: datetime = RESETS) -> dict[str, Any]:
    return {"usage": {"weekly": {"status": "ok", "percent": semana, "resetsAt": iso(resets)}}}


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


@pytest.fixture
def claves(tmp_path: Path) -> opencode.Claves:
    c = opencode.Claves(tmp_path / "claves.json")
    c.guardar("opencode-go", "sk-go-de-prueba")
    return c


def por_id(estado: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in estado["suscripciones"]}


def test_codex_da_el_porcentaje_de_su_cli(tmp_path: Path) -> None:
    """Si se lee mal la respuesta de `codex app-server`, el anillo de Codex enseña otro %."""
    r = suscripciones.leer_codex(codex_falso(tmp_path, CHATGPT, LIMITES))
    assert r is not None and r["error"] is None
    assert [(w["id"], w["utilization"], w["resetsAt"]) for w in r["ventanas"]] == [
        ("five_hour", 0.37, iso(RESETS.replace(microsecond=0))),
        ("seven_day", 0.81, None),
    ]


@pytest.mark.parametrize("cuenta", [None, {"type": "apiKey"}], ids=["sin sesión", "clave de API"])
def test_codex_sin_suscripcion_no_tiene_anillo(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch, cuenta: Any
) -> None:
    """Si sin sesión de ChatGPT sale «conectada», aparece un anillo de una suscripción que no hay."""
    monkeypatch.setenv(suscripciones.ENV_CODEX, codex_falso(tmp_path, cuenta, LIMITES))
    s = suscripciones.Suscripciones(store, opencode.Claves(tmp_path / "no.json"))
    assert por_id(s.estado(esperar=10))["codex"]["conectada"] is False


def test_codex_colgado_no_cuelga_la_bandeja(tmp_path: Path) -> None:
    """Si el timeout no mata a `codex`, el hilo queda colgado para siempre."""
    with pytest.raises(TimeoutError):
        suscripciones.leer_codex(codex_falso(tmp_path, CHATGPT, mudo=True), timeout=0.5)


def test_sin_red_por_repintado_y_cada_fallo_por_separado(
    tmp_path: Path, store: Store, claves: opencode.Claves, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si cada GET llama a OpenCode, o su caída borra el dato o se lleva por delante a Codex."""
    llamadas: list[str] = []
    caido = False

    def fetch(url: str, clave: str | None, cuerpo: Any = None) -> Any:
        llamadas.append(url)
        if caido:
            raise OSError("caído")
        return go(42)

    reloj = [0.0]
    monkeypatch.setattr(suscripciones, "FETCH", fetch)
    monkeypatch.setenv(suscripciones.ENV_CODEX, codex_falso(tmp_path, CHATGPT, LIMITES))
    s = suscripciones.Suscripciones(store, claves, reloj=lambda: reloj[0])
    for _ in range(3):
        estado = s.estado(esperar=10)
    assert len(llamadas) == 1
    assert por_id(estado)["opencode-go"]["ventanas"][0]["utilization"] == 0.42
    caido, reloj[0] = True, suscripciones.TTL_S + 1.0
    fichas = por_id(s.estado(esperar=10))
    assert len(llamadas) == 2
    assert fichas["opencode-go"]["ventanas"][0]["utilization"] == 0.42  # el último dato real
    assert "OpenCode Go" in fichas["opencode-go"]["error"]
    assert fichas["codex"]["error"] is None and fichas["codex"]["ventanas"]


def test_historico_de_la_principal_sin_mezclar_con_claude(
    store: Store, claves: opencode.Claves, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el histórico de OpenCode cae en el de Claude, o un reinicio que baila unos segundos lo
    vacía, el gráfico de la principal miente o sale en blanco."""
    respuestas = [go(10), go(20, RESETS - timedelta(seconds=40))]
    monkeypatch.setattr(suscripciones, "FETCH", lambda *a, **k: respuestas.pop(0))
    reloj, hora = [0.0], [AHORA - timedelta(hours=1)]
    s = suscripciones.Suscripciones(store, claves, reloj=lambda: reloj[0], ahora=lambda: hora[0])
    s.guardar({"principal": "opencode-go"}, 0)
    s.estado(esperar=10)
    reloj[0], hora[0] = suscripciones.TTL_S + 1.0, AHORA
    estado = s.estado(esperar=10)
    assert [p["u"] for p in estado["historial"]["puntos"]] == [0.1, 0.2]
    assert store.get(uso.COLECCION, uso.HISTORIAL) is None


def test_api_principal(tmp_path: Path, store: Store) -> None:
    """Si el PUT pisa un cambio de otra pestaña, o una principal desconectada deja la cabecera
    sin principal."""
    crear_usuario(tmp_path / "auth.json", "ana", "una-contraseña-larga")
    cfg = Config(data_dir=tmp_path, auth_path=tmp_path / "auth.json")
    cfg.opencode_claves = tmp_path / "claves.json"
    opencode.Claves(cfg.opencode_claves).guardar("opencode-go", "sk-go-de-prueba")
    web = Path(__file__).parents[1] / "src" / "bandeja" / "web"
    app = crear_app(store, None, Auth(tmp_path / "auth.json"), cfg, static_dir=web)  # type: ignore[arg-type]
    with TestClient(app, base_url="http://127.0.0.1") as c:
        r = c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"})
        h = {"x-csrf": r.json()["csrf"]}
        assert c.get("/api/suscripciones").json()["principal"] == "claude"
        cambio = {"principal": "opencode-go", "if_version": 0}
        r = c.put("/api/suscripciones", json=cambio, headers=h)
        assert r.status_code == 200 and r.json()["principal"] == "opencode-go"
        assert [s["id"] for s in r.json()["suscripciones"]][:2] == ["opencode-go", "claude"]
        assert c.put("/api/suscripciones", json=cambio, headers=h).status_code == 409
        mal = {"principal": "otra", "if_version": 1}
        assert c.put("/api/suscripciones", json=mal, headers=h).status_code == 400
        oculta = {"ocultas": ["opencode-go"], "if_version": 1}
        assert c.put("/api/suscripciones", json=oculta, headers=h).status_code == 400
        opencode.Claves(cfg.opencode_claves).guardar("opencode-go", "")  # se quita la clave
        assert c.get("/api/suscripciones").json()["principal"] == "claude"


SEMANA = 10080
MES = 43200


def limites(*ventanas: tuple[int, int, datetime]) -> dict[str, Any]:
    return {
        hueco: {"usedPercent": p, "windowDurationMins": m, "resetsAt": int(r.timestamp())}
        for hueco, (m, p, r) in zip(("primary", "secondary"), ventanas, strict=False)
    }


def lector(store: Store, claves: opencode.Claves) -> Any:
    """Cada llamada es una lectura nueva, pasado el TTL."""
    reloj = [0.0]
    s = suscripciones.Suscripciones(store, claves, reloj=lambda: reloj[0])

    def leer() -> dict[str, Any]:
        reloj[0] += suscripciones.TTL_S + 1
        return s.estado(esperar=10)

    return s, leer


def test_codex_de_gratis_a_plus_empieza_el_historico_semanal(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si la curva mensual se queda al pasar a Plus, el gráfico la rotula «semana» y no entra ningún
    punto semanal hasta que el reinicio semanal supere al mensual guardado."""
    mes = AHORA + timedelta(days=30)
    monkeypatch.setenv(
        suscripciones.ENV_CODEX, codex_falso(tmp_path, CHATGPT, limites((MES, 1, mes)))
    )
    s, leer = lector(store, opencode.Claves(tmp_path / "no.json"))
    s.guardar({"principal": "codex"}, 0)
    leer()
    codex_falso(tmp_path, CHATGPT, limites((300, 5, RESETS), (SEMANA, 60, RESETS)))
    h = leer()["historial"]
    assert h["ventana"] == "Semana" and [p["u"] for p in h["puntos"]] == [0.6]


def test_una_lectura_sin_semanal_no_pisa_la_curva(
    store: Store, claves: opencode.Claves, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si una sola respuesta sin `weekly` apunta el mes, borra la semana y bloquea las siguientes."""
    mes = {"status": "ok", "percent": 5, "resetsAt": iso(AHORA + timedelta(days=25))}
    sin_semanal = {"usage": {"monthly": mes}}
    respuestas = [go(10), sin_semanal, go(20)]
    monkeypatch.setattr(suscripciones, "FETCH", lambda *a, **k: respuestas.pop(0))
    s, leer = lector(store, claves)
    s.guardar({"principal": "opencode-go"}, 0)
    leer()
    leer()
    puntos = leer()["historial"]["puntos"]
    assert [p["u"] for p in puntos] == [0.1, 0.2]


def test_otra_clave_no_hereda_la_curva_y_no_se_guarda_la_clave(
    store: Store, claves: opencode.Claves, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si dos cuentas con el mismo reinicio comparten histórico, la curva las mezcla en una línea."""
    respuestas = [go(90), go(3)]
    monkeypatch.setattr(suscripciones, "FETCH", lambda *a, **k: respuestas.pop(0))
    s, leer = lector(store, claves)
    s.guardar({"principal": "opencode-go"}, 0)
    leer()
    claves.guardar("opencode-go", "sk-go-otra-cuenta")
    assert [p["u"] for p in leer()["historial"]["puntos"]] == [0.03]
    doc = store.get(uso.COLECCION, f"{uso.HISTORIAL}-opencode-go")
    assert doc is not None and "sk-go" not in json.dumps(doc["data"])
