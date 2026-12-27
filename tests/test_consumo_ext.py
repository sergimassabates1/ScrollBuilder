"""La extensión «Consumo» y `bandeja consumo`: con transcripts y un tablero inventados."""

import asyncio
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import app as app_
from bandeja import (
    cli,
    consumo,
    consumo_ext,
    consumo_html,
    consumo_informe,
    consumo_semanal,
    i18n,
    reparto,
)
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro
from bandeja.reparto import Reparto
from bandeja.store import Store
from bandeja.transcripts import Msg

CLAVE = "una-contrasena-larga"


def _transcript(raiz: Path, sid: str, cuando: datetime, salida: int) -> None:
    (raiz / "-p").mkdir(parents=True, exist_ok=True)
    fila = {
        "type": "assistant",
        "timestamp": cuando.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "message": {"id": sid, "model": "claude-sonnet-5", "usage": {"output_tokens": salida}},
    }
    (raiz / "-p" / f"{sid}.jsonl").write_text(json.dumps(fila) + "\n")


def _cfg(tmp_path: Path, **extra: Any) -> Config:
    datos = {
        "data_dir": tmp_path,
        "auth_path": tmp_path / "auth.json",
        "proyectos": {"demo": {"repo": str(tmp_path), "name": "Demo"}},
    }
    return Config.model_validate({**datos, **extra})


def test_la_vista_reparte_lo_gastado_y_sirve_sus_graficos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiz = tmp_path / "claude"
    _transcript(raiz, "s1", datetime.now(UTC) - timedelta(minutes=1), 100)
    monkeypatch.setattr(reparto, "Reparto", lambda s, o: Reparto(s, o, raiz))
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s1", {"scope": "demo", "title": "Portada"}, None)
    cfg = _cfg(tmp_path)
    crear_usuario(cfg.auth_path, "ana", CLAVE)
    app = crear_app(
        store,
        None,  # type: ignore[arg-type]
        Auth(cfg.auth_path),
        cfg,
        static_dir=Path(consumo_ext.__file__).parent / "web",
        usuario="ana",
        registro=Registro([consumo_ext.extension(cfg)]),
    )
    c = TestClient(app, base_url="https://localhost")
    assert c.get("/api/uso/reparto").status_code == 401
    assert c.post("/login", json={"usuario": "ana", "password": CLAVE}).is_success
    r = c.get("/api/uso/reparto?espera=20").json()
    assert r["total"]["tokens"] == 100
    assert r["cubo"]["dims"]["proyecto"][0]["nombre"] == "Demo"
    assert [o["nombre"] for o in r["origen"]] == ["Tuyo", "Lanzado por ti", "Automático"]
    assert "BandejaConsumo" in c.get("/consumo/graficos.js").text
    assert c.get("/api/consumo").json() == {"semanas": [], "ultima": None}
    assert c.get("/api/consumo/informe?semana=../../auth").status_code == 404


@pytest.mark.parametrize("encendido", [False, True])
def test_el_informe_de_los_lunes_viene_apagado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encendido: bool
) -> None:
    hechos: list[str] = []

    def generar(fuente: Any, semana: str, salida: Path) -> dict[str, Any]:
        hechos.append(semana)
        return {"ponderados": 1, "cerradas": 0, "a_la_primera": 0, "norte": None}

    monkeypatch.setattr(consumo_ext.ci, "generar", generar)
    store = Store(tmp_path / "t.db")
    ext = {"consumo": {"informe_semanal": True}} if encendido else {}
    n = Nucleo(store, _cfg(tmp_path, ext=ext))
    miercoles = datetime(2026, 12, 16, 12, tzinfo=UTC)

    async def vuelta() -> bool:
        lanzado = await consumo_ext._informe_semanal(n, miercoles)
        await asyncio.gather(*consumo_ext._DE_FONDO)
        return lanzado

    assert asyncio.run(vuelta()) is encendido
    assert asyncio.run(vuelta()) is False  # una vez por semana
    assert hechos == (["2026-W50"] if encendido else [])
    if encendido:
        doc = store.get("config", consumo_semanal.DOC)
        assert doc and doc["data"]["estado"] == consumo_semanal.PUBLICADA


def test_bandeja_consumo_informe(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    raiz = tmp_path / "claude"
    _transcript(raiz, "s1", datetime(2026, 12, 15, 10, tzinfo=UTC), 100)
    config = tmp_path / "config.toml"
    config.write_text(f'data_dir = "{tmp_path}"\n')
    orden = ["--config", str(config), "consumo", "informe", "--semana", "2026-W51"]
    assert cli.main([*orden, "--proyectos", str(raiz), "--verificar"]) == 0
    resumen = json.loads(capsys.readouterr().out)
    assert resumen["ponderados"] == 100 and resumen["verificacion"]["cuadra"]
    html = (tmp_path / "consumo" / "ultimo.html").read_text()
    assert "Qué significa cada concepto" in html
    assert "Qué recortar" not in html  # las palancas las pone quien las tenga


def test_el_informe_en_ingles_sale_entero(tmp_path: Path) -> None:
    """Con todo lo que el informe pone de relleno: sin proyecto, chat suelto, entre ejecuciones,
    un modelo desconocido y una tarea cerrada."""
    lunes = datetime(2026, 12, 14, 10, tzinfo=UTC)

    def msg(minutos: int, modelo: str = "claude-sonnet-5") -> Msg:
        ts = (lunes + timedelta(minutes=minutos)).timestamp()
        return Msg(ts, modelo, (1, 100, 10, 5), False)

    i18n.fijar("en")  # como la orden: el idioma se fija antes de calcular
    try:
        run = {
            "session": "s1",
            "startedAt": "2026-12-14T10:00:00Z",
            "endedAt": "2026-12-14T10:05:00Z",
            "seconds": 300,
        }
        mensajes = {"s1": {"a": msg(1), "b": msg(200)}, "pc": {"c": msg(2, "other-model")}}
        tareas = {"AB-1": {"scope": "x", "status": "done", "doneOn": "2026-12-15", "title": "Cart"}}
        previa, actual = (
            consumo.calcular_periodo(
                etiqueta,
                (lunes - timedelta(days=1)).timestamp(),
                (lunes + timedelta(days=6)).timestamp(),
                mensajes=mensajes,
                runs=consumo.ejecuciones([("r1", run)], {}, consumo_informe.actividad_de),
                runs_dump=[],
                sesiones={"s1": {}},
                tareas=tareas,
                proyecto_carpeta=lambda sid: "",
                cierre=consumo_informe.cierre,
                cuota_u=0.5,
            )
            for etiqueta in ("2026-W50", "2026-W51")
        )
        actual.update(en_curso=True, dias_con_datos=3.0)
        palancas = consumo_html.Textos(
            palancas=lambda p: [
                {"nombre": "A", "supuesto": "B", "ahorro": 1.0, "pct_total": 1.0, "pct_cuota": 1.0}
            ]
        )
        pagina = consumo_html.renderizar(actual, [previa, actual], [], [], palancas)
    finally:
        i18n.fijar("es")
    visible = re.sub(r"<style>.*?</style>|<[^>]+>", " ", pagina, flags=re.S)
    sobra = re.findall(
        r"\b(?:de|del|que|la|los|sin|por|una|con|Sin|Otros|Token ponderado|Ponderados|Medida|Salida|"
        r"Palanca|Chat del|Entre|Fuera|tarea)\b|[áéíóúñ¿]",
        visible,
    )
    assert sobra == []


def test_dos_extensiones_con_la_misma_ruta_se_avisa(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    cfg = _cfg(tmp_path)
    crear_usuario(cfg.auth_path, "ana", CLAVE)
    propia = Extension(nombre="la-mia", rutas=consumo_ext.rutas)
    with caplog.at_level(logging.WARNING, "bandeja.app"):
        crear_app(
            Store(tmp_path / "t.db"),
            None,  # type: ignore[arg-type]
            Auth(cfg.auth_path),
            cfg,
            usuario="ana",
            static_dir=Path(consumo_ext.__file__).parent / "web",
            registro=Registro([propia, consumo_ext.extension(cfg)]),
        )
    (aviso,) = [r.getMessage() for r in caplog.records if "repite rutas" in r.getMessage()]
    assert "«consumo»" in aviso and "«la-mia»" in aviso and "/api/uso/reparto" in aviso


def test_un_arreglo_de_los_graficos_cambia_la_huella_de_la_web(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otra extensión monta los gráficos sin cargar la suya: la URL tiene que cambiar igual."""
    web, graficos = tmp_path / "web", tmp_path / "graficos"
    web.mkdir()
    graficos.mkdir()
    (graficos / "graficos.js").write_text("antes")
    monkeypatch.setattr(app_, "COMUNES", (("consumo/", graficos),))
    antes = app_.huella_web(web)
    (graficos / "graficos.js").write_text("después")
    assert app_.huella_web(web) != antes
    assert "consumo/graficos.js" in app_.mapa_web(web)
