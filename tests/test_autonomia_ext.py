"""La extensión «Autonomía»: las cifras son las que salen de contar a mano la base."""

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import autonomia_ext
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

AHORA = datetime(2026, 12, 20, 12, tzinfo=UTC)
CLAVE = "una-contrasena-larga"


@pytest.fixture
def zona(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    def poner(nombre: str) -> None:
        monkeypatch.setenv("TZ", nombre)
        time.tzset()

    poner("UTC")
    yield poner
    monkeypatch.undo()
    time.tzset()


def _iso(hace: int, hora: int = 10) -> str:
    return (AHORA - timedelta(days=hace)).replace(hour=hora).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run(store: Store, rid: str, hace: int, bloqueos: list[Any] | None, **mas: Any) -> None:
    datos = {"createdAt": _iso(hace), "session": rid, **mas}
    if bloqueos is not None:
        datos["permissionDenials"] = bloqueos
    store.set("runs", rid, datos, None)


def _bash(orden: str) -> dict[str, Any]:
    return {"tool_name": "Bash", "tool_input": {"command": orden}}


def _calcular(store: Store, **mas: Any) -> dict[str, Any]:
    return autonomia_ext.calcular(store, ahora=AHORA, **mas)


def test_las_cifras_cuadran_con_la_base(tmp_path: Path, zona: Any) -> None:
    store = Store(tmp_path / "t.db")
    escribir = {"tool_name": "Write", "tool_input": {"file_path": "/w/tienda/app.py"}}
    # Esta semana: 4 ejecuciones medidas, 2 con bloqueo; y 2 que no se pueden medir.
    secreto = "curl --token s3cr3t-de-mentira https://example.com"
    _run(store, "a", 1, [_bash("cd /w && git push origin x"), escribir])
    _run(store, "b", 2, [_bash("git push --force"), _bash(secreto)])
    _run(store, "c", 2, [])
    preguntar = {"type": "tool", "name": "mcp__bandeja__preguntar"}
    _run(store, "d", 3, [], steps=[preguntar, {"type": "tool", "name": "Read"}])
    _run(store, "codex", 3, [], motor="codex")
    _run(store, "en-marcha", 0, None)
    # La semana anterior: 2 medidas, 1 con bloqueo.
    _run(store, "e", 8, [_bash("npm install")])
    _run(store, "f", 9, [])
    # La pregunta de «d» consta además en su tarea (cuenta una vez); la de T-2 es solo del tablero;
    # la dirigida a otra persona no es para ti.
    store.set("sessions", "d", {"task": "T-1"}, None)
    store.set("tasks", "T-1", {"qlog": [{"to": "yo", "at": _iso(3, 11)}]}, None)
    pregunta = {"to": "yo", "at": _iso(4)}
    historial = [{"at": _iso(4), "status": "blocked-question", "to": "yo"}]
    store.set("tasks", "T-2", {"question": pregunta, "timeline": historial}, None)
    store.set("tasks", "T-3", {"question": {"to": "ana", "at": _iso(1)}}, None)

    d = _calcular(store, proyectos={"/w/tienda": "Tienda"}, home="/home/x")

    r = d["resumen"]
    assert (r["n7"], r["conBloqueo7"], r["pct7"]) == (4, 2, 50.0)
    assert (r["nAntes"], r["pctAntes"]) == (2, 50.0)
    assert (r["preguntas7"], r["preguntasPorDia7"]) == (2, 0.3)
    assert r["veredicto"] == "sin-datos"  # con 4 y 2 ejecuciones no se saca conclusión
    assert len(d["serie"]) == 14
    assert sum(x["ejecuciones"]["sinMedir"] for x in d["serie"]) == 2
    assert [x["preguntas"]["total"] for x in d["serie"][-5:]] == [1, 1, 0, 0, 0]
    assert {a["accion"]: (a["n"], a["ejecuciones"]) for a in d["acciones"]} == {
        "Bash git push": (2, 2),
        "Bash curl": (1, 1),
        "Bash npm install": (1, 1),
        "Write Tienda": (1, 1),
    }
    assert "s3cr3t" not in str(d)


def test_con_muestra_en_las_dos_semanas_hay_veredicto(tmp_path: Path, zona: Any) -> None:
    store = Store(tmp_path / "t.db")
    for i in range(20):
        _run(store, f"n{i}", 1, [_bash("ls")] if i < 2 else [])
        _run(store, f"v{i}", 8, [_bash("ls")] if i < 10 else [])
    r = _calcular(store, dias=7)["resumen"]
    assert (r["pct7"], r["pctAntes"], r["veredicto"]) == (10.0, 50.0, "mejor")


def test_el_dia_es_el_de_la_hora_del_equipo(tmp_path: Path, zona: Any) -> None:
    store = Store(tmp_path / "t.db")
    store.set("runs", "a", {"createdAt": "2026-12-18T23:30:00Z", "permissionDenials": []}, None)

    def dia() -> list[str]:
        return [x["fecha"] for x in _calcular(store)["serie"] if x["ejecuciones"]["n"]]

    assert dia() == ["2026-12-18"]
    zona("Asia/Tokyo")
    assert dia() == ["2026-12-19"]


def test_la_ruta_pide_sesion_y_sin_datos_no_inventa(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate({"data_dir": tmp_path, "auth_path": tmp_path / "auth.json"})
    crear_usuario(cfg.auth_path, "ana", CLAVE)
    app = crear_app(
        store,
        None,  # type: ignore[arg-type]
        Auth(cfg.auth_path),
        cfg,
        static_dir=Path(autonomia_ext.__file__).parent / "web",
        usuario="ana",
        registro=Registro([autonomia_ext.extension(cfg)]),
    )
    c = TestClient(app, base_url="https://localhost")
    assert c.get("/api/autonomia").status_code == 401
    assert c.post("/login", json={"usuario": "ana", "password": CLAVE}).is_success
    d = c.get("/api/autonomia?dias=x").json()
    assert d["dias"] == 14 and d["acciones"] == []
    r = d["resumen"]
    assert (r["n7"], r["pct7"], r["preguntas7"], r["veredicto"]) == (0, None, 0, "sin-datos")
    assert c.get("/api/autonomia?dias=999").json()["dias"] == 60


@pytest.mark.parametrize(
    ("herramienta", "entrada", "nombre"),
    [
        ("Bash", {"command": "npm --otp supersecreto publish"}, "Bash npm"),
        ("Bash", {"command": "git --no-pager -C /x log"}, "Bash git log"),
        ("WebFetch", {"url": "https://[tu-proyecto].example.com"}, "WebFetch"),
        ("Write", {"file_path": r"C:\Users\ana\nota.txt"}, "Write C:"),
        ("Write", {"file_path": f"/{'a' * 500}/x"}, f"Write /{'a' * 40}"),
    ],
)
def test_la_accion_no_ensena_argumentos_ni_se_cae(
    herramienta: str, entrada: dict[str, str], nombre: str
) -> None:
    dicho = autonomia_ext.normalizar_accion(herramienta, entrada, home="/home/ana", proyectos={})
    assert dicho == nombre


def test_las_opciones_de_systemctl_y_docker_no_tapan_el_subcomando_y_los_nombres_se_recortan() -> (
    None
):
    def accion(herramienta: str, **entrada: str) -> str:
        return autonomia_ext.normalizar_accion(herramienta, entrada, home="/h", proyectos={})

    assert accion("Bash", command="systemctl --user restart x") == "Bash systemctl restart"
    assert accion("Bash", command="docker --context x ps") == "Bash docker ps"
    assert accion("Bash", command="kubectl --user ana get pods") == "Bash kubectl"
    assert accion("Read", file_path="\\\\equipo\\carpeta\\nota.txt") == "Read \\\\equipo"
    assert accion("Read", file_path="\\\\srv/c/x/secreto") == "Read \\\\srv"
    url = f"https://accounts.google.com.{'a' * 40}.evil.com"
    assert accion("WebFetch", url=url) == f"WebFetch {'a' * 31}.evil.com"
