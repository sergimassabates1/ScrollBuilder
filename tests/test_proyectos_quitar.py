"""Quitar un proyecto desde la app y recuperarlo (`bandeja.proyectos_quitar`)."""

import asyncio
import json
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import (
    CLAVE,
    USUARIO,
    WEB,
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)
from starlette.testclient import TestClient

from bandeja import (
    atascos,
    bandeja,
    circulo,
    directo,
    fichas,
    mazo_voz,
    proyectos,
    proyectos_quitar,
    recordatorios,
)
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config, cargar_config
from bandeja.extensiones import AjustesProyecto, Extension, Registro
from bandeja.runner import Runner
from bandeja.store import Store

AT = "2026-01-02T03:04:05+00:00"

TABLAS = """# la mía
port = 9001

[proyectos.uno]
repo = "{casa}/uno"
name = "Uno"  # suyo
[proyectos.uno.git]
merge = false

# este es el dos
[proyectos.dos]
repo = "{casa}/dos"
name = "Dos"

[ext.algo]
x = 1
"""
EN_LINEA = """# la mía
port = 9001
proyectos = {{ "uno" = {{ "repo" = "{casa}/uno", "name" = "Uno", git = {{ merge = false }} }}, "dos" = {{ "repo" = "{casa}/dos", "name" = "Dos" }} }}
idioma = "es"
ext = {{ "algo" = {{ "x" = 1 }} }}
"""


@pytest.fixture
def casa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    casa = tmp_path / "casa"
    for rel in ("uno", "dos", "tres"):
        (casa / rel).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(casa))
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "BANDEJA_CONFIG"):
        monkeypatch.delenv(var, raising=False)
    return casa


def _montar(casa: Path, texto: str) -> tuple[Store, Config, Path]:
    ruta = casa / ".config" / "bandeja" / "config.toml"
    ruta.parent.mkdir(parents=True)
    ruta.write_text(texto.format(casa=casa), encoding="utf-8")
    ruta.chmod(0o640)
    cfg = cargar_config(ruta)
    store = Store(casa.parent / "t.db")
    fichas.sincronizar(store, cfg)
    return store, cfg, ruta


def _trabajando(store: Store, scope: str, sesion: str = "s1", estado: str = "running") -> None:
    store.set("sessions", sesion, {"scope": scope, "title": "x"}, None)
    store.set("runs", f"r-{sesion}", {"session": sesion, "status": estado}, None)


def _visibles(cfg: Config, store: Store) -> list[str]:
    return [p["id"] for p in circulo.proyectos(cfg, store)]


@pytest.mark.parametrize("texto", [TABLAS, EN_LINEA], ids=["tablas", "en-linea"])
def test_quitar_y_recuperar_dejan_lo_demas_igual(casa: Path, texto: str) -> None:
    store, cfg, ruta = _montar(casa, texto)
    antes = cargar_config(ruta)
    assert proyectos_quitar.quitar(store, cfg, ruta, "uno", AT) == "Uno"
    fichas.sincronizar(store, cfg)
    leida = cargar_config(ruta)
    assert list(leida.scopes) == list(cfg.scopes) == ["dos"]
    assert leida.port == 9001 and leida.ext == {"algo": {"x": 1}}
    assert "# la mía" in ruta.read_text() and "Uno" not in ruta.read_text()
    assert ruta.stat().st_mode & 0o777 == 0o640
    guardado = ruta.parent / proyectos.QUITADOS
    assert guardado.stat().st_mode & 0o777 == 0o600
    assert _visibles(cfg, store) == ["dos"]
    assert proyectos_quitar.quitados(cfg, ruta) == [{"id": "uno", "name": "Uno"}]
    assert (casa / "uno").is_dir()

    assert proyectos_quitar.recuperar(store, cfg, ruta, "uno", AT) == "Uno"
    fichas.sincronizar(store, cfg)
    assert cargar_config(ruta).scopes == antes.scopes == cfg.scopes  # también su override de git
    assert sorted(_visibles(cfg, store)) == ["dos", "uno"]
    assert proyectos_quitar.quitados(cfg, ruta) == [] and json.loads(guardado.read_text()) == {}


def test_los_comentarios_que_siguen_se_quedan(casa: Path) -> None:
    texto = TABLAS.replace("# este es el dos", "# suelto\n\n# este es el dos")
    texto = texto.replace("[ext.algo]\nx = 1\n", "# al final\n\n# gpu_no_congelar = []\n")
    store, cfg, ruta = _montar(casa, texto)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    assert "# suelto\n\n# este es el dos\n[proyectos.dos]" in ruta.read_text()
    proyectos_quitar.quitar(store, cfg, ruta, "dos", AT)
    assert "# al final" in ruta.read_text() and "# gpu_no_congelar = []" in ruta.read_text()


@pytest.mark.parametrize("estado", ["running", "queued"])
def test_con_una_conversacion_en_marcha_o_en_cola_no_se_quita(casa: Path, estado: str) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    _trabajando(store, "dos", estado=estado)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)  # la de otro no cuenta
    original = ruta.read_text()
    with pytest.raises(proyectos_quitar.Trabajando, match="trabajando en «Dos»"):
        proyectos_quitar.quitar(store, cfg, ruta, "dos", AT)
    assert ruta.read_text() == original and _visibles(cfg, store) == ["dos"]
    assert not cfg.quitado("dos")  # y sigue aceptando mensajes


def test_si_la_config_no_se_puede_cambiar_no_cambia_nada(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    original = ruta.read_text()
    monkeypatch.setattr(proyectos_quitar, "_sin_tablas", lambda texto, *_: texto)
    with pytest.raises(ValueError, match="Borra a mano"):
        proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    assert ruta.read_text() == original and "uno" in cfg.scopes
    assert not store.get("scopes", "uno")["data"].get("fuera")
    assert not (ruta.parent / proyectos.QUITADOS).exists()


def test_uno_que_solo_esta_en_el_tablero(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    store.set("scopes", "viejo", {"name": "Viejo", "context": "algo"}, None)
    original = ruta.read_text()
    proyectos_quitar.quitar(store, cfg, ruta, "viejo", AT)
    assert "viejo" not in _visibles(cfg, store) and ruta.read_text() == original
    with pytest.raises(KeyError):  # ya está quitado
        proyectos_quitar.quitar(store, cfg, ruta, "viejo", AT)
    proyectos_quitar.recuperar(store, cfg, ruta, "viejo", AT)
    assert "viejo" in _visibles(cfg, store)
    assert store.get("scopes", "viejo")["data"]["context"] == "algo"


def test_lo_que_diga_el_tablero_no_da_acceso_a_una_carpeta(casa: Path) -> None:
    """Una sesión puede escribir en el tablero: recuperar solo usa lo guardado junto a la config."""
    store, cfg, ruta = _montar(casa, TABLAS)
    ficha = {"name": "X", "fuera": True, "quitado": AT, "config": {"repo": "/"}}
    store.set("scopes", "x", ficha, None)
    assert proyectos_quitar.quitados(cfg, ruta) == []
    with pytest.raises(KeyError):
        proyectos_quitar.recuperar(store, cfg, ruta, "x", AT)
    assert "x" not in cfg.scopes and "x" not in cargar_config(ruta).scopes


@pytest.mark.parametrize("texto", [TABLAS, EN_LINEA], ids=["tablas", "en-linea"])
def test_sin_poder_marcar_la_ficha_se_quita_y_se_recupera(
    casa: Path, monkeypatch: pytest.MonkeyPatch, texto: str
) -> None:
    store, cfg, ruta = _montar(casa, texto)
    with monkeypatch.context() as m:
        m.setattr(proyectos_quitar, "_marcar", lambda *_: 1 / 0)
        proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    fichas.sincronizar(store, cfg)
    assert _visibles(cfg, store) == ["dos"]
    store.delete("scopes", "uno", store.get("scopes", "uno")["version"])  # ni sin ficha
    assert proyectos_quitar.quitados(cfg, ruta) == [{"id": "uno", "name": "Uno"}]
    proyectos_quitar.recuperar(store, cfg, ruta, "uno", AT)
    fichas.sincronizar(store, cfg)
    assert sorted(_visibles(cfg, store)) == ["dos", "uno"]


def test_un_corte_al_recuperar_se_puede_repetir(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    antes = cargar_config(ruta).scopes
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    with monkeypatch.context() as m, pytest.raises(ZeroDivisionError):
        m.setattr(proyectos_quitar, "_marcar", lambda *_: 1 / 0)
        proyectos_quitar.recuperar(store, cfg, ruta, "uno", AT)
    proyectos_quitar.recuperar(store, cfg, ruta, "uno", AT)
    assert cargar_config(ruta).scopes == antes == cfg.scopes


def _app(
    casa: Path, store: Store, ruta: Path, *extensiones: Extension
) -> tuple[Config, TestClient]:
    """La app recién arrancada, con la sesión iniciada."""
    cfg = cargar_config(ruta)
    cfg.hosts = ["testserver"]
    if not cfg.auth_path.exists():
        crear_usuario(cfg.auth_path, USUARIO, CLAVE)
    app = crear_app(
        store,
        RunnerFalso(store),
        Auth(cfg.auth_path),
        cfg,
        static_dir=WEB,
        config_ruta=ruta,
        registro=Registro(list(extensiones)),
    )
    c = TestClient(app, base_url="https://testserver")
    assert c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).status_code == 200
    return cfg, c


def test_con_proyectos_del_tablero_un_corte_al_recuperar_no_lo_deja_oculto(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La config ya lo tiene y la ficha sigue marcada: sin limpiarla al arrancar, está activo
    pero no sale en Ajustes ni se puede recuperar."""
    store, cfg, ruta = _montar(casa, TABLAS)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    with monkeypatch.context() as m, pytest.raises(ZeroDivisionError):
        m.setattr(proyectos_quitar, "_marcar", lambda *_: 1 / 0)
        proyectos_quitar.recuperar(store, cfg, ruta, "uno", AT)
    solo = Extension(nombre="solo", ajustes_proyecto=AjustesProyecto(solo_tablero=True))
    _, c = _app(casa, store, ruta, solo)
    assert "uno" in [p["id"] for p in c.get("/api/proyectos").json()]
    ficha = store.get("scopes", "uno")
    assert ficha is not None and not {"fuera", "quitado"} & ficha["data"].keys()


def test_una_tarea_movida_no_sigue_en_la_conversacion_de_un_proyecto_quitado(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    pregunta = {"id": "Q1", "to": "yo", "text": "¿A o B?", "at": AT}
    tarea = {"title": "T", "scope": "dos", "owner": "dos", "status": "blocked-question"}
    store.set("tasks", "T1", {**tarea, "question": pregunta, "updatedAt": AT}, None)
    store.set("sessions", "s1", {"scope": "uno", "title": "T", "task": "T1"}, None)
    runner = Runner(store, cfg, casa / "runs", claude_bin="/no/se/lanza")
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    with pytest.raises(ValueError, match="está quitado"):
        asyncio.run(
            bandeja.responder(
                store,
                runner,
                "T1",
                if_version=1,
                option=None,
                texto="A",
                ahora=datetime.now(UTC),
                owner_de=cfg.owner_de,
                nota="",
            )
        )
    doc = store.get("tasks", "T1")
    assert doc is not None and doc["data"]["status"] == "blocked-question"
    assert doc["version"] == 1 and store.list("runs") == []


def test_lo_que_anaden_las_extensiones_y_lo_en_marcha_no_cuentan_lo_quitado(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    ahora = datetime.now(UTC).isoformat(timespec="seconds")
    for sid in ("uno", "dos"):
        lane = {"by": sid, "beatAt": ahora}
        tarea = {"title": sid, "scope": sid, "owner": sid, "status": "running", "lane": lane}
        store.set("tasks", f"T-{sid}", tarea, None)
    claves = ("resultados", "recordatorios", "objetivos_por_validar")
    cartas = [{"id": sid, "scope": sid} for sid in ("uno", "dos")]
    anade = Extension(
        nombre="anade",
        bandeja=lambda *_: {k: list(cartas) for k in claves},
        editar_bandeja=lambda _s, items, _a: {**items, "al_final": list(cartas)},
    )
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    _, c = _app(casa, store, ruta, anade)
    items = c.get("/api/bandeja").json()
    for clave in (*claves, "al_final"):
        assert [i["scope"] for i in items[clave]] == ["dos"], clave
    assert items["en_marcha_n"] == 1


def test_un_recordatorio_de_un_proyecto_quitado_no_avisa(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    ahora = datetime.now(UTC)
    for sid in ("uno", "dos"):
        rid, doc = recordatorios.nuevo(store, titulo=sid, cuando="2026-01-01", scope=sid)
        store.set("tasks", rid, doc, None)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    assert [a["title"] for _, a in recordatorios.avisos(store, ahora)] == ["Recordatorio: dos"]


def test_la_voz_y_las_atascadas_no_traen_lo_de_un_proyecto_quitado(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    for sid in ("uno", "dos"):
        rid, doc = recordatorios.nuevo(store, titulo=sid, cuando="2026-01-01", scope=sid)
        store.set("tasks", rid, doc, None)
        fallida = {"title": sid, "scope": sid, "owner": sid, "status": "failed"}
        store.set("tasks", f"T-{sid}", fallida, None)
    monkeypatch.setattr(mazo_voz, "_FUENTES", [])
    monkeypatch.setattr(mazo_voz, "_CONVERTIDORES", {})
    mazo_voz.registrar_fuente(recordatorios._voz_fuente)
    mazo_voz.registrar_cartas("recordatorios", recordatorios._voz_carta)
    # Resultados y objetivos por validar entran por la misma puerta: lo que añade una extensión
    otras = ("resultados", "objetivos_por_validar")

    def fuente(_store: Store, _ahora: datetime) -> dict[str, Any]:
        return {k: [{"id": sid, "scope": sid} for sid in ("uno", "dos")] for k in otras}

    def convertir(it: dict[str, Any], _ahora: datetime) -> tuple[mazo_voz.Carta, int]:
        t = mazo_voz.tarjeta_simple(
            key=f"x:{it['id']}",
            titulo=it["id"],
            tipo="x",
            clave="sin-opciones",
            proyecto=it["scope"],
            prioridad=None,
        )
        return mazo_voz.Carta(t, "resultado", it, resoluble=False), 2

    mazo_voz.registrar_fuente(fuente)
    for clave in otras:
        mazo_voz.registrar_cartas(clave, convertir)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    ahora = datetime.now(UTC)
    assert [c.crudo["scope"] for c in mazo_voz.cartas(store, ahora)] == ["dos"] * 3
    assert mazo_voz.fuera_de_la_voz(store, ahora, 3) == 0
    assert [a["s"] for a in atascos.lista(store, ahora, [])["atascadas"]] == ["dos"]


def test_una_tarea_con_el_proyecto_mal_escrito_no_tumba_el_feed_ni_en_directo(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    ahora = datetime.now(UTC)
    lane = {"by": "dos", "beatAt": ahora.isoformat(timespec="seconds")}
    rara = {"title": "R", "scope": ["uno"], "owner": "dos"}
    store.set("tasks", "R1", {**rara, "status": "running", "lane": lane}, None)
    store.set("tasks", "R2", {**rara, "status": "failed"}, None)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    _, c = _app(casa, store, ruta)
    assert c.get("/api/bandeja").status_code == 200
    atascos.lista(store, ahora, directo.sin_proceso(store, ahora))


def test_sus_conversaciones_no_siguen_con_los_permisos_de_todos(casa: Path) -> None:
    """Su `[proyectos.uno.git]` prohibía fusionar: quitado, un mensaje no puede ir sin él."""
    store, cfg, ruta = _montar(casa, TABLAS)
    store.set("sessions", "s1", {"scope": "uno", "title": "x"}, None)
    runner = Runner(store, cfg, casa / "runs")
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    with pytest.raises(ValueError, match="está quitado"):
        asyncio.run(runner.start("s1", "sigue"))
    assert store.list("runs") == []


def test_sin_saber_cuales_estan_quitados_se_cierran_los_que_faltan(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    guardado = ruta.parent / proyectos.QUITADOS
    bueno = guardado.read_text()
    guardado.write_text("{roto")
    otra = cargar_config(ruta)
    crear_usuario(otra.auth_path, USUARIO, CLAVE)
    crear_app(
        store, RunnerFalso(store), Auth(otra.auth_path), otra, static_dir=WEB, config_ruta=ruta
    )
    assert otra.quitado("uno") and not otra.quitado("dos") and not otra.quitado("")
    with pytest.raises(ValueError, match="No pude leer"):
        proyectos_quitar.quitar(store, otra, ruta, "dos", AT)
    guardado.write_text(bueno)  # arreglado a mano, sin reiniciar
    proyectos_quitar.recuperar(store, otra, ruta, "uno", AT)
    assert not otra.quitado("uno") and "uno" in otra.scopes


def test_un_mensaje_que_entra_mientras_se_quita_no_llega_a_claude(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    runner = Runner(store, cfg, casa / "runs", claude_bin="/no/se/lanza")
    sid = runner.new_session("uno", "x", None, "uno")
    pistas = runner._pistas

    def quitar_a_la_vez(*a: Any) -> str:  # entre la comprobación de `start` y su escritura
        proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
        return pistas(*a)

    monkeypatch.setattr(runner, "_pistas", quitar_a_la_vez)

    async def mandar() -> dict[str, Any]:
        rid = await runner.start(sid, "sigue")
        return dict((await asyncio.wait_for(runner.wait(rid), 20))["data"])

    run = asyncio.run(mandar())
    assert run["status"] == "failed" and "está quitado" in run["error"]


def test_su_pregunta_espera_con_el_y_vuelve_al_recuperarlo(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    ahora = datetime.now(UTC)
    pregunta = {"id": "Q1", "to": "yo", "text": "¿A o B?", "at": AT}
    tarea = {"title": "T", "scope": "uno", "owner": "uno", "status": "blocked-question"}
    store.set("tasks", "T1", {**tarea, "question": pregunta, "updatedAt": AT}, None)
    runner = Runner(store, cfg, casa / "runs", claude_bin="/no/se/lanza")
    en_el_feed = lambda: [i["id"] for i in bandeja.items(store, None, ahora)["preguntas"]]  # noqa: E731
    assert en_el_feed() == ["T1"]
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    assert en_el_feed() == []
    with pytest.raises(ValueError, match="está quitado"):  # desde otra pantalla abierta
        asyncio.run(
            bandeja.responder(
                store,
                runner,
                "T1",
                if_version=1,
                option=None,
                texto="A",
                ahora=ahora,
                owner_de=cfg.owner_de,
                nota="",
            )
        )
    assert store.get("tasks", "T1")["version"] == 1 and store.list("runs") == []
    proyectos_quitar.recuperar(store, cfg, ruta, "uno", AT)
    assert en_el_feed() == ["T1"]


def test_la_carpeta_de_uno_quitado_no_da_otro_proyecto(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    with pytest.raises(ValueError, match="la de «Uno», un proyecto que quitaste"):
        proyectos.anadir(cfg, ruta, str(casa / "uno"))


def test_una_tabla_ajena_con_el_mismo_nombre_no_estorba(casa: Path) -> None:
    _, cfg, ruta = _montar(casa, "[ext.algo]\nproyectos = {{ a = 1 }}\n")
    sid, _ = proyectos.anadir(cfg, ruta, str(casa / "tres"))
    leida = cargar_config(ruta)
    assert list(leida.scopes) == [sid] and leida.ext == {"algo": {"proyectos": {"a": 1}}}


def test_un_proyecto_nuevo_no_hereda_el_id_de_uno_quitado(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, TABLAS)
    proyectos_quitar.quitar(store, cfg, ruta, "uno", AT)
    assert proyectos.anadir(cfg, ruta, str(casa / "tres"), "Uno")[0] == "uno-2"


def test_se_puede_anadir_con_los_proyectos_en_una_linea(casa: Path) -> None:
    _, cfg, ruta = _montar(casa, EN_LINEA)
    antes = cargar_config(ruta)
    sid, _ = proyectos.anadir(cfg, ruta, str(casa / "tres"))
    leida = cargar_config(ruta)
    assert {k: v for k, v in leida.scopes.items() if k != sid} == antes.scopes
    assert leida.idioma == "es" and tomllib.loads(ruta.read_text())["port"] == 9001


def test_por_la_web(casa: Path) -> None:
    store, cfg, ruta = _montar(casa, 'hosts = ["testserver"]\n' + TABLAS)
    crear_usuario(cfg.auth_path, USUARIO, CLAVE)
    app = crear_app(
        store, RunnerFalso(store), Auth(cfg.auth_path), cfg, static_dir=WEB, config_ruta=ruta
    )
    c = TestClient(app, base_url="https://testserver")
    assert c.delete("/api/proyectos/uno").status_code == 401
    csrf = c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).json()["csrf"]
    assert c.delete("/api/proyectos/uno").status_code == 403
    cab = {"x-csrf": csrf}
    _trabajando(store, "uno")
    r = c.delete("/api/proyectos/uno", headers=cab)
    assert r.status_code == 409 and "trabajando" in r.json()["detalle"]
    store.update("runs", "r-s1", {"status": "done"}, 1)
    assert c.delete("/api/proyectos/uno", headers=cab).json() == {"id": "uno", "name": "Uno"}
    for lista in ("/api/scopes", "/api/proyectos"):
        assert [p["id"] for p in c.get(lista).json()] == ["dos"]  # sin reiniciar
    assert c.get("/api/proyectos/quitados").json() == [{"id": "uno", "name": "Uno"}]
    assert c.delete("/api/proyectos/uno", headers=cab).status_code == 404
    r = c.post("/api/sesiones/s1/mensajes", json={"texto": "sigue"}, headers=cab)
    assert r.status_code == 409 and "recupéralo" in r.json()["detalle"]
    otra = cargar_config(ruta)  # tras reiniciar sigue igual
    crear_app(
        store, RunnerFalso(store), Auth(cfg.auth_path), otra, static_dir=WEB, config_ruta=ruta
    )
    assert otra.quitado("uno") and not otra.quitado("dos")
    # Añadir otra vez su carpeta es recuperarlo, con su id.
    r = c.post("/api/proyectos", json={"ruta": "~/uno"}, headers=cab)
    assert r.json() == {"id": "uno", "name": "Uno"}
    assert c.delete("/api/proyectos/uno", headers=cab).status_code == 200
    assert c.post("/api/proyectos/quitados/uno", headers=cab).status_code == 200
    assert sorted(p["id"] for p in c.get("/api/scopes").json()) == ["dos", "uno"]


@requiere_playwright
@pytest.mark.parametrize("ancho", [390, 1280])
def test_en_ajustes_se_quita_y_se_deshace(tmp_path: Path, ancho: int) -> None:
    cfg = config(tmp_path)
    (tmp_path / "otro").mkdir()
    ruta = tmp_path / "config.toml"
    ruta.write_text(
        "".join(
            f'[proyectos.{sid}]\nrepo = "{repo}"\nname = "{nombre}"\n'
            for sid, repo, nombre in (
                ("demo", cfg.scopes["demo"].repo, "Demo"),
                ("otro", tmp_path / "otro", "Otro"),
            )
        )
    )
    cfg.scopes = cargar_config(ruta).scopes
    store = Store(tmp_path / "t.db")
    _trabajando(store, "demo")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg, config_ruta=ruta) as url:
        r = guion(
            "ajustes_proyecto_quitar_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho)],
        )
    assert r["errores"] == [] and r["sobra"] <= 0
    assert r["pregunta"] == "¿Quitar «Otro»?" and r["focoEnNo"]
    assert r["trasNo"] == r["trasDeshacer"] == ["demo", "otro"]
    assert r["trasQuitar"] == ["demo"] and r["enLaApp"] is False
    assert r["focoTrasQuitar"] == "aviso"  # también después de que la pantalla se ponga al día sola
    assert "trabajando en «Demo»" in r["trabajando"]
    assert sorted(cargar_config(ruta).scopes) == ["demo", "otro"]


@requiere_playwright
def test_al_quitar_el_ultimo_se_puede_deshacer_aunque_falle_una_vez(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    ruta = tmp_path / "config.toml"
    ruta.write_text(f'[proyectos.demo]\nrepo = "{cfg.scopes["demo"].repo}"\nname = "Demo"\n')
    cfg.scopes = cargar_config(ruta).scopes
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg, config_ruta=ruta) as url:
        r = guion(
            "ajustes_proyecto_quitar_ultimo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO],
        )
    assert r["errores"] == []
    assert "Todavía no hay proyectos" in r["vacio"]
    assert "Todavía no hay proyectos" in r["trasFallar"] and "no va" in r["trasFallar"]
    assert r["pestanas"] == ["demo"]
