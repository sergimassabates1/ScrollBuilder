"""Recordatorios en el Feed y «una pregunta, una sola vez»."""

import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja, cli_tablero, piezas, recordatorios, repetidas
from bandeja.cli import main
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

AHORA = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
TEXTO = "¿Publicamos la landing de precios con el plan anual?"
PREGUNTA = [{"question": TEXTO, "options": [{"label": "Sí (Recomendada)"}, {"label": "No"}]}]


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    for sid in ("s1", "s2"):
        s.set("sessions", sid, {"scope": "proy-a", "title": sid}, None)
        s.set(
            "runs",
            f"r-{sid}",
            {"session": sid, "status": "running", "createdAt": "2026-01-01T00:00:00Z"},
            None,
        )
    return s


def _registro() -> Registro:
    return Registro([extension(Config())])


def _preguntar(store: Store, sid: str, novedad: str | None = None) -> str | None:
    nucleo = Nucleo(store=store, cfg=Config())
    return _registro().antes_de_preguntar(nucleo, sid, PREGUNTA, novedad)


def test_dos_preguntas_iguales_salen_una_vez(store: Store) -> None:
    assert _preguntar(store, "s1") is None
    aviso = _preguntar(store, "s2")
    assert aviso and "«s1»" in aviso
    assert _preguntar(store, "s2", "ha cambiado el precio") is None


def test_una_tarea_no_repite_en_el_tablero_lo_que_ya_espera(
    store: Store, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("BANDEJA_DB", str(store.path))
    monkeypatch.setattr("bandeja.config.cargar_config", lambda: _config())
    assert _preguntar(store, "s1") is None
    piezas.marcar(store, True)  # lo que deja el servidor al arrancar con las piezas del Feed
    tarea = {
        "scope": "proy-a",
        "status": "blocked-question",
        "question": {"to": "yo", "text": TEXTO, "options": ["A) Sí", "B) No"]},
    }
    orden = ["tablero", "set", "--coll", "tasks", "--id", "T-1", "--data"]
    assert main([*orden, __import__("json").dumps(tarea)]) == cli_tablero.INVALIDO
    assert store.get("tasks", "T-1") is None and "«s1»" in capsys.readouterr().err


def test_el_modelo_frena_la_reescrita_solo_con_el_editor_encendido(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    vistas: list[str] = []

    async def claude(argv: list[str], entrada: bytes, env: dict[str, str], t: float) -> str:
        vistas.append(entrada.decode())
        return '{"misma": 1}' if "<nueva>" in vistas[-1] else '{"misma": true}'

    monkeypatch.setattr("bandeja.titulos.preguntar", claude)
    nucleo = Nucleo(store=store, cfg=Config())
    otra = [{"question": "¿Sacamos ya la web de tarifas?", "options": [{"label": "Adelante"}]}]

    def preguntar(sid: str, preguntas: list[dict[str, Any]]) -> str | None:
        return _registro().antes_de_preguntar(nucleo, sid, preguntas, None)

    assert preguntar("s1", PREGUNTA) is None
    assert preguntar("s2", otra) is None and not vistas  # apagado: ni una llamada
    store.set("config", "editor", {"activo": True}, None)
    store.set(
        "tarjetas_vivas", "s2", {"preguntas": []}, store.get("tarjetas_vivas", "s2")["version"]
    )
    store.set(
        "tarjetas_vivas", "s1", {"preguntas": []}, store.get("tarjetas_vivas", "s1")["version"]
    )
    assert preguntar("s1", PREGUNTA) is None and not vistas  # sin otras abiertas, tampoco
    aviso = preguntar("s2", otra)
    assert aviso and "«s1»" in aviso and TEXTO in vistas[0]

    async def roto(*_: Any) -> str:
        return "no sé"

    monkeypatch.setattr("bandeja.titulos.preguntar", roto)
    assert preguntar("s2", otra) is None  # ante un fallo, la pregunta sale


def _config() -> Config:
    return Config.model_validate({"extensiones": ["bandeja.mazo_ext:extension"]})


def _bandeja(store: Store, ahora: datetime) -> dict[str, Any]:
    return bandeja.items(store, None, ahora, registro=_registro())


def test_un_recordatorio_sale_cuando_toca_y_se_cierra(store: Store) -> None:
    cuando = (AHORA + timedelta(days=1)).isoformat()
    tid, datos = recordatorios.nuevo(store, titulo="Renovar el dominio", cuando=cuando)
    store.set("tasks", tid, datos, None)
    piezas.marcar(store, True)
    antes = _bandeja(store, AHORA)
    assert antes["recordatorios"] == [] and antes["acciones_tuyas"] == []

    luego = AHORA + timedelta(days=2)
    b = _bandeja(store, luego)
    (carta,) = b["recordatorios"]
    assert carta["id"] == tid and b["acciones_tuyas"] == []
    assert [a["mazo"] for _, a in recordatorios.avisos(store, luego)] == [carta["key"]]

    bandeja.posponer(
        store, tid, if_version=carta["version"], hasta=luego + timedelta(days=3), ahora=luego
    )
    b = _bandeja(store, luego)
    assert b["recordatorios"] == [] and [p["tipo"] for p in b["pospuestas"]] == ["recordatorio"]
    version = b["pospuestas"][0]["version"]
    recordatorios.cerrar(store, tid, if_version=version, hecho=True, ahora=luego)
    assert _bandeja(store, luego + timedelta(days=9))["recordatorios"] == []


def test_importar_la_llamada_primero_no_hace_un_ciclo() -> None:
    # `llamada.encargo` → `bandeja.bandeja` → `recordatorios`: así lo importa una extensión ajena.
    subprocess.run([sys.executable, "-c", "import bandeja.llamada.encargo"], check=True)


@pytest.mark.parametrize(
    ("una", "otra"),
    [
        ("¿Subimos el plan mensual a 9 €?", "¿Subimos el plan mensual a 12 €?"),
        (
            "¿Fusionamos el PR 12 en la rama principal?",
            "¿Fusionamos el PR 15 en la rama principal?",
        ),
        ("¿Publicamos la versión 0.5 del paquete?", "¿Publicamos la versión 0.6 del paquete?"),
    ],
)
def test_preguntas_que_solo_cambian_en_una_cifra_salen_las_dos(
    store: Store, una: str, otra: str
) -> None:
    def preguntar(sid: str, texto: str) -> str | None:
        q = [{**PREGUNTA[0], "question": texto}]
        return _registro().antes_de_preguntar(Nucleo(store=store, cfg=Config()), sid, q, None)

    assert preguntar("s1", una) is None
    assert preguntar("s1", otra) is None  # ni en la misma conversación
    assert preguntar("s2", otra)  # la misma cifra sí es repetida


def test_repetir_una_cifra_o_reordenar_las_opciones_no_la_hace_otra() -> None:
    """Visto con Claude real: la segunda vez nombra las cifras en el enunciado o pone
    delante la recomendada. «De 9 a 12» y «de 12 a 9» siguen siendo dos preguntas."""

    def h(texto: str, *opciones: str) -> repetidas.Huella:
        return repetidas.huella({"question": texto, "options": list(opciones)})

    corta = h("¿Qué importe mensual ponemos al plan?", "9 €", "12 €")
    for otra in (
        h("¿Qué importe mensual ponemos al plan: 9 € o 12 €?", "9 €", "12 €"),
        h("¿Qué importe mensual ponemos al plan?", "12 €", "9 €"),
    ):
        assert repetidas.iguales(corta, otra, cerca=True)
    subir = h("¿Cambiamos el precio del plan de 9 € a 12 €?", "Sí", "No")
    bajar = h("¿Cambiamos el precio del plan de 12 € a 9 €?", "Sí", "No")
    assert not repetidas.iguales(subir, bajar, cerca=True)


def test_las_mismas_cifras_repartidas_de_otra_forma_son_otra_pregunta() -> None:
    def h(*opciones: str) -> repetidas.Huella:
        texto = "¿Qué par de precios ponemos al plan básico?"
        return repetidas.huella({"question": texto, "options": list(opciones)})

    una = h("12 € al mes y 29 € el extra", "9 € al mes y 39 € el extra")
    cruzada = h("12 € al mes y 39 € el extra", "9 € al mes y 29 € el extra")
    reordenada = h("9 € al mes y 39 € el extra", "12 € al mes y 29 € el extra")
    assert not repetidas.iguales(una, cruzada, cerca=True)
    assert repetidas.iguales(una, reordenada, cerca=True)
