"""La semana por proyecto de «En directo»: el % es el del uso y el límite frena donde se ve."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from test_consumo_ext import CLAVE, _transcript

from bandeja import automaticas, circulo, directo_semana, reparto
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.circulo_ext import extension
from bandeja.config import Config
from bandeja.extensiones import Directo, Extension, Nucleo, Registro, Semana
from bandeja.proyecto_nuevo import atender
from bandeja.store import Store

AHORA = datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def usar(store: Store, u: float) -> None:
    ventana = {"utilization": u, "resetsAt": _iso(AHORA + timedelta(days=2))}
    doc = store.get("uso", "claude")
    datos = {"at": _iso(AHORA), "windows": {"seven_day": ventana}}
    store.set("uso", "claude", datos, doc["version"] if doc else None)


@pytest.fixture
def montar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    raiz = tmp_path / "claude"
    # 500, 300 y 200 k: la mitad, el 30 % y, fuera de los proyectos, el 20 % de lo usado
    for sid, salida, hace in (("t", 500_000, 30), ("b", 300_000, 1), ("pc", 200_000, 1)):
        _transcript(raiz, sid, AHORA - timedelta(hours=hace), salida)
    real = reparto.Reparto
    monkeypatch.setattr(reparto, "Reparto", lambda s, o: real(s, o, raiz))
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "proyectos": {
                "tienda": {"repo": str(tmp_path / "x"), "name": "Tienda"},
                "blog": {"repo": str(tmp_path / "y"), "name": "Blog"},
            },
        }
    )
    store = Store(tmp_path / "t.db")
    crear_usuario(cfg.auth_path, "ana", CLAVE)
    for sid, pid, salida, hace in (("t", "tienda", 500_000, 30), ("b", "blog", 300_000, 1)):
        store.set("sessions", sid, {"scope": pid, "title": pid}, None)
        tokens = {"claude-sonnet-5": {"output": salida}}
        creado = _iso(AHORA - timedelta(hours=hace))
        run = {"session": sid, "status": "done", "createdAt": creado, "tokens": tokens}
        store.set("runs", sid, run, None)

    def crear(*extensiones: Extension) -> tuple[TestClient, Store, Config]:
        app = crear_app(
            store,
            None,  # type: ignore[arg-type]
            Auth(cfg.auth_path),
            cfg,
            static_dir=Path(circulo.__file__).parent / "web",
            usuario="ana",
            registro=Registro(list(extensiones) or [extension(cfg)]),
        )
        c = TestClient(app, base_url="https://localhost")
        assert c.get("/api/directo/semana").status_code == 401
        entrada = c.post("/login", json={"usuario": "ana", "password": CLAVE})
        c.headers["x-csrf"] = entrada.json()["csrf"]
        reparto.compartido(store, cfg).indice.refrescar(AHORA - timedelta(days=30))
        reparto.compartido(store, cfg)._listo_desde = AHORA - timedelta(days=30)
        return c, store, cfg

    yield crear


def test_sin_dato_de_uso_no_sale(montar: Any) -> None:
    c, _, _ = montar()
    assert c.get("/api/directo/semana").json() == {}


def test_reparte_el_uso_y_dice_lo_de_fuera(montar: Any) -> None:
    c, store, _ = montar()
    usar(store, 0.5)
    d = c.get("/api/directo/semana").json()
    assert [(p["id"], p["pct"], p["dia"]) for p in d["proyectos"]] == [
        ("tienda", 25.0, 0.0),
        ("blog", 15.0, 15.0),
    ]
    assert (d["u"], d["resto"], d["limitable"]) == (50.0, 10.0, True)


def test_un_proyecto_recien_creado_sale_y_se_le_pone_limite(montar: Any) -> None:
    """Sin gasto y solo en el tablero: si no sale, no hay dónde ponerle un límite antes de que gaste."""
    c, store, _ = montar()
    usar(store, 0.5)
    store.set("scopes", "nuevo", {"name": "Nuevo"}, None)
    store.set("scopes", "quitado", {"name": "Quitado", "fuera": True}, None)

    def nuevo() -> dict[str, Any]:
        d = c.get("/api/directo/semana").json()
        assert [p["id"] for p in d["proyectos"]] == ["tienda", "blog", "nuevo"]
        return dict(d["proyectos"][-1])

    assert (nuevo()["pct"], nuevo()["limite"], nuevo()["sinCarpeta"]) == (0, None, True)
    assert c.put("/api/directo/semana/nuevo", json={"limite": 10}).status_code == 200
    # Con 10 % asignado y los demás sin nada, pasa a ser el primero, también en el selector del chat.
    primero = c.get("/api/directo/semana").json()["proyectos"][0]
    assert (primero["id"], primero["limite"]) == ("nuevo", 10)
    assert [(p["id"], p["asignado"]) for p in c.get("/api/scopes").json()] == [
        ("nuevo", 10),
        ("tienda", 0),
        ("blog", 0),
    ]
    assert "nuevo" in c.get("/api/circulo").json()["conLimite"]
    c.put("/api/directo/semana/nuevo", json={"limite": None})
    assert nuevo()["limite"] is None
    assert c.put("/api/directo/semana/quitado", json={"limite": 10}).status_code == 404


def test_un_proyecto_creado_desde_el_chat_nace_con_su_limite(montar: Any, tmp_path: Path) -> None:
    """Si se rompe, el «10 % de la semana» que pediste no frena nada; tampoco donde la instalación
    trae su propio reparto, cuyo punto no es un límite."""
    c, store, cfg = montar()
    propia = Semana(ver=lambda _n, _a: {"limitable": True, "partes": True}, guardar=lambda *_: None)
    suya = Extension(nombre="suya", directo=Directo(semana=propia))
    nucleo = Nucleo(store=store, cfg=cfg, registro=Registro([extension(cfg), suya]))
    creador = atender.Creador(nucleo, None, al_anadir=lambda: None, abrir=None)  # type: ignore[arg-type]
    usar(store, 0.05)
    assert not creador._se_puede_limitar()  # poco uso para calcularlo
    usar(store, 0.5)
    assert creador._se_puede_limitar()
    cfg.scopes["club"] = cfg.scopes["blog"].model_copy(update={"name": "Club"})
    creador._limitar("club", 10.0)
    d = c.get("/api/directo/semana").json()
    assert [p["limite"] for p in d["proyectos"] if p["id"] == "club"] == [10.0]
    assert circulo.limites(store)["club"] > 0  # lo que mira el run antes de arrancar
    nucleo.registro = Registro([suya])
    assert not creador._se_puede_limitar()  # sin lo que lo frena no se promete


def test_el_limite_en_pct_frena_al_llegar_a_ese_pct(montar: Any) -> None:
    c, store, cfg = montar()
    usar(store, 0.5)
    r = c.put("/api/directo/semana/tienda", json={"limite": 40})
    assert r.json()["proyectos"][0]["limite"] == 40
    assert circulo.frena(cfg, store, "tienda", AHORA) is None
    # por debajo de lo que ya lleva: no se lanza nada más
    c.put("/api/directo/semana/tienda", json={"limite": 24})
    assert circulo.frena(cfg, store, "tienda", AHORA)
    c.put("/api/directo/semana/tienda", json={"limite": None})
    assert circulo.limites(store) == {}


@pytest.mark.parametrize("malo", [{}, {"limite": 101}, {"limite": -1}, {"limite": True}])
def test_un_limite_que_no_vale_no_se_guarda(montar: Any, malo: dict[str, Any]) -> None:
    c, store, _ = montar()
    usar(store, 0.5)
    assert c.put("/api/directo/semana/tienda", json=malo).status_code == 400
    assert circulo.limites(store) == {}


def test_con_la_semana_recien_empezada_no_se_inventa_la_escala(montar: Any) -> None:
    c, store, _ = montar()
    usar(store, 0.02)
    assert c.get("/api/directo/semana").json()["limitable"] is False
    assert c.put("/api/directo/semana/tienda", json={"limite": 40}).status_code == 400


def test_una_instalacion_pone_su_propio_reparto(montar: Any) -> None:
    puesto: list[Any] = []
    propia = Semana(lambda n, a: {"u": 7}, lambda n, pid, v, a: puesto.append((pid, v)))
    c, _, _ = montar(Extension("mia", directo=Directo(semana=propia)))
    assert c.put("/api/directo/semana/tienda", json={"limite": 30}).json() == {"u": 7}
    assert puesto == [("tienda", 30)]


def _nucleo(store: Store, cfg: Config) -> Nucleo:
    return Nucleo(store=store, runner=None, cfg=cfg)  # type: ignore[arg-type]


def test_gastado_fuera_de_la_app_el_limite_se_recupera_al_renovarse(montar: Any) -> None:
    """Con casi todo gastado desde el terminal, un límite por debajo son 0 M: la semana nueva tiene
    que volver a dejar trabajar, y hasta el mismo %."""
    c, store, cfg = montar()
    run = store.get("runs", "t")
    assert run
    poco = {"claude-sonnet-5": {"output": 1000}}
    store.set("runs", "t", {**run["data"], "tokens": poco}, run["version"])
    usar(store, 0.5)
    c.put("/api/directo/semana/tienda", json={"limite": 20})
    assert circulo.frena(cfg, store, "tienda", AHORA)
    nueva = AHORA + timedelta(days=2, minutes=5)
    directo_semana.poner_al_dia(_nucleo(store, cfg), nueva)
    assert circulo.frena(cfg, store, "tienda", nueva) is None
    punto = circulo.en_pct(store)["tienda"]["punto"]
    assert circulo.limites(store)["tienda"] == pytest.approx(20 * punto, abs=0.001)


def test_al_seguir_gastando_fuera_el_limite_frena_en_su_pct(montar: Any, tmp_path: Path) -> None:
    c, store, cfg = montar()
    usar(store, 0.5)
    c.put("/api/directo/semana/tienda", json={"limite": 40})
    _transcript(tmp_path / "claude", "t2", AHORA - timedelta(minutes=5), 1_500_000)
    store.set("sessions", "t2", {"scope": "tienda", "title": "terminal"}, None)
    reparto.compartido(store, cfg)._ultimo = 0  # la lectura ya tiene más de un minuto
    usar(store, 0.9)
    directo_semana.poner_al_dia(_nucleo(store, cfg), AHORA)
    d = c.get("/api/directo/semana").json()["proyectos"][0]
    assert (d["id"], d["pct"], d["limite"]) == ("tienda", 72.0, 40)
    assert circulo.frena(cfg, store, "tienda", AHORA)


def test_un_limite_que_no_se_puede_traducir_se_dice(montar: Any) -> None:
    c, store, cfg = montar()
    usar(store, 0.02)
    circulo.fijar(cfg, store, "tienda", 0)
    p = c.get("/api/directo/semana").json()["proyectos"][0]
    assert (p["id"], p["limite"], p["conLimite"]) == ("tienda", None, True)


def test_cambiar_un_limite_en_tokens_no_toca_los_de_pct(montar: Any) -> None:
    c, store, cfg = montar()
    usar(store, 0.5)
    c.put("/api/directo/semana/tienda", json={"limite": 40})
    circulo.fijar(cfg, store, "blog", 3)
    assert list(circulo.en_pct(store)) == ["tienda"]
    circulo.fijar(cfg, store, "tienda", 3)
    assert circulo.en_pct(store) == {}


def test_los_proyectos_salen_por_lo_que_tienen_asignado(montar: Any) -> None:
    """Con el reparto propio de la instalación, aunque el que menos tiene sea el que más gasta, y
    con lo guardado ilegible la lista sigue saliendo."""
    filas = [{"id": "tienda", "pct": 40, "limite": 20}, {"id": "blog", "pct": 1, "limite": 70}]
    propia = Semana(ver=lambda _n, _a: {"u": 41, "proyectos": filas}, guardar=lambda *_: None)
    c, store, _ = montar(Extension(nombre="mia", directo=Directo(semana=propia)))

    def ids(ruta: str) -> list[str]:
        d = c.get(ruta).json()
        return [p["id"] for p in (d if isinstance(d, list) else d["proyectos"])]

    store.set("config", "main", {"focus": ["blog"]}, None)
    assert ids("/api/scopes") == ["blog", "tienda"]  # sin reparto guardado, los que están en foco
    reparto_ = {"vigente": {"pct": {"tienda": 0.2, "blog": 0.8}}}
    store.set("config", "reparto", reparto_, None)
    assert ids("/api/scopes") == ids("/api/directo/semana") == ["blog", "tienda"]
    store.set("config", "reparto", {"vigente": "roto"}, 1)
    assert ids("/api/scopes") == ["tienda", "blog"]


def test_sin_limites_manda_el_reparto_de_las_automaticas(montar: Any) -> None:
    c, store, cfg = montar()
    ids = ["tienda", "blog"]
    automaticas.guardar(
        store, proyectos=ids, a_la_vez=3, limite=90, if_version=0, conocidos=cfg.scopes
    )
    store.set("config", "reparto", {"vigente": {"pct": {"tienda": 0.3, "blog": 0.7}}}, None)
    assert [(p["id"], p["asignado"]) for p in c.get("/api/scopes").json()] == [
        ("blog", 70),
        ("tienda", 30),
    ]
