"""La extensión «Mazo»: sus rutas con sesión y CSRF, su pestaña y sus estáticos, y los
ganchos para quien añade clases de carta (`mazo_voz`, `mazo_preferencias`, `mazo_plantillas`)."""

import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import mazo_ext, mazo_plantillas, mazo_preferencias, mazo_voz
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store
from bandeja.volcado import importar

FIX = Path(__file__).parent / "fixtures" / "tablero_min"
PASS = "una-contraseña-larga"
AVISO = [{"question": "El preview ya sale en la bandeja.", "header": "Aviso", "informativo": True}]
PREGUNTA = [
    {
        "question": "¿Qué precio?",
        "header": "Precio",
        "multiSelect": False,
        "options": [
            {"label": "9 €/mes (Recomendada)", "description": "Más altas, menos margen."},
            {"label": "12 €/mes", "description": "Equilibrio entre altas y margen."},
        ],
        "por_que": {"tipo": "estrategia", "texto": "Gasta dinero y cambia lo decidido."},
        "desbloquea": "Las pruebas de impresión.",
        "si_no": "Nada se rompe: siguen paradas.",
    }
]


def _chat(store: Store, sid: str, tool: str, preguntas: list[dict[str, Any]], at: str) -> None:
    store.set("sessions", sid, {"scope": "proy-a", "title": "Charla", "createdAt": at}, None)
    paso = {"id": tool, "pregunta": preguntas}
    store.set("runs", f"run-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"run-{sid}", "tool": tool, "at": at}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    importar(s, FIX)
    return s


@pytest.fixture
def cliente(tmp_path: Path, store: Store) -> TestClient:
    crear_usuario(tmp_path / "auth.json", "ana", PASS)
    cfg = Config.model_validate({"hosts": ["testserver"], "data_dir": str(tmp_path / "datos")})
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    app = crear_app(
        store,
        None,  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=static,
        usuario="ana",
        registro=Registro([extension(cfg)]),
    )
    c = TestClient(app, base_url="https://testserver")
    r = c.post("/login", json={"usuario": "ana", "password": PASS})
    assert r.status_code == 200
    c.headers["x-csrf"] = r.json()["csrf"]
    return c


# --- la extensión: pestaña y estáticos --------------------------------------------------------


def test_la_pestana_mazo_va_tras_la_bandeja_con_su_script_y_su_css(tmp_path: Path) -> None:
    cfg = Config.model_validate({"hosts": ["testserver"], "data_dir": str(tmp_path)})
    ext = extension(cfg)
    vista = ext.vistas[0]
    assert (vista.id, vista.nombre, vista.despues) == ("cartas", "Feed", "bandeja")
    assert vista.script == "cartas.js" and vista.css == ("cartas.css",)
    assert vista.demanda is None  # carga al entrar: aporta las cartas de la Bandeja y la cuenta
    for nombre in (vista.script, *vista.css, "cartas-puro.js", "mazo-puro.js"):
        assert (ext.estaticos / nombre).is_file(), nombre


def test_los_estaticos_del_mazo_se_sirven_en_ext_mazo(cliente: TestClient) -> None:
    for nombre in ("cartas.js", "cartas-puro.js", "mazo-puro.js", "cartas.css"):
        r = cliente.get(f"/ext/mazo/{nombre}")
        assert r.status_code == 200 and len(r.content) > 500, nombre


def test_la_fuente_del_mazo_va_en_su_carpeta_y_no_en_la_de_otra_extension(
    cliente: TestClient,
) -> None:
    css = cliente.get("/ext/mazo/cartas.css").text
    assert "/ext/mazo/fonts/archivo-latin.woff2" in css
    assert "/ext/" not in css.replace("/ext/mazo/", "")  # ni una ruta de otra extensión
    assert cliente.get("/ext/mazo/fonts/archivo-latin.woff2").status_code == 200


def test_la_bandeja_trae_los_tipos_que_el_usuario_no_quiere_ver(
    cliente: TestClient, store: Store
) -> None:
    assert cliente.get("/api/bandeja").json()["mazo_prefs"] == {"no_preguntar": []}
    ahora = datetime.now(UTC)
    mazo_preferencias.cambiar(store, {"no_preguntar": ["informativo"]}, ahora=ahora, que="prueba")
    assert cliente.get("/api/bandeja").json()["mazo_prefs"] == {"no_preguntar": ["informativo"]}


# --- las rutas ---------------------------------------------------------------------------------


def test_http_descartar_y_restaurar(cliente: TestClient) -> None:
    clave = cliente.get("/api/bandeja").json()["preguntas"][0]["key"]
    assert cliente.post("/api/mazo/descartar", json={"key": clave}).status_code == 200
    assert cliente.get("/api/bandeja").json()["preguntas"] == []
    r = cliente.post("/api/mazo/restaurar", json={"key": clave})
    assert r.status_code == 200 and r.json() == {"ok": True, "quitada": True}
    assert len(cliente.get("/api/bandeja").json()["preguntas"]) == 1


def test_http_clave_mala_es_400_y_sin_csrf_es_403(cliente: TestClient) -> None:
    assert cliente.post("/api/mazo/descartar", json={"key": "../x"}).status_code == 400
    del cliente.headers["x-csrf"]
    assert cliente.post("/api/mazo/descartar", json={"key": "c:t1"}).status_code == 403


def test_http_sin_sesion_no_hay_mazo(cliente: TestClient) -> None:
    cliente.cookies.clear()
    assert cliente.post("/api/mazo/descartar", json={"key": "c:t1"}).status_code in (401, 403)


def test_http_posponer_pide_hora_futura(cliente: TestClient, store: Store) -> None:
    _chat(store, "s1", "t1", PREGUNTA, "2026-11-29T09:00:00Z")
    futuro = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    assert (
        cliente.post("/api/mazo/posponer", json={"key": "c:t1", "hasta": futuro}).status_code == 200
    )
    b = cliente.get("/api/bandeja").json()
    assert b["preguntas_chat"] == [] and [p["key"] for p in b["pospuestas_mazo"]] == ["c:t1"]
    pasado = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    malo = cliente.post("/api/mazo/posponer", json={"key": "c:t1", "hasta": pasado})
    assert malo.status_code == 400


def test_http_devolver_y_descartar_la_tarea_al_equipo(cliente: TestClient) -> None:
    it = cliente.get("/api/bandeja").json()["preguntas"][0]
    r = cliente.post(f"/api/tareas/{it['id']}/devolver", json={"if_version": it["version"]})
    assert r.status_code == 200
    assert cliente.get("/api/bandeja").json()["preguntas"] == []
    viejo = cliente.post(f"/api/tareas/{it['id']}/devolver", json={"if_version": it["version"]})
    assert viejo.status_code in (409, 400)


def test_http_registrar_un_aviso_no_escribe_en_la_conversacion(
    cliente: TestClient, store: Store
) -> None:
    _chat(store, "s1", "t1", AVISO, "2026-11-29T09:00:00Z")
    r = cliente.post(
        "/api/mazo/registrar",
        json={"key": "c:t1", "sesion": "s1", "respuesta": "visto", "titulo": "Aviso"},
    )
    assert r.status_code == 200, r.text
    assert cliente.get("/api/bandeja").json()["preguntas_chat"] == []
    s = store.get("sessions", "s1")["data"]  # type: ignore[index]
    assert "preguntaPendiente" not in s and "usuarioAt" not in s  # sin mensaje: no es suya
    malo = {"key": "c:t1", "sesion": "s1", "respuesta": "x"}
    assert cliente.post("/api/mazo/registrar", json=malo).status_code == 400


def test_http_vista_apunta_la_vista_el_gesto_y_el_dia(cliente: TestClient, store: Store) -> None:
    r = cliente.post(
        "/api/mazo/vista",
        json={"vista": "mazo", "accion": "descartar", "gesto": "arrastre", "key": "c:t1"},
    )
    assert r.status_code == 200, r.text
    (doc,) = store.list("mazo_uso")
    d = doc["data"]
    assert (d["vista"], d["accion"], d["gesto"], d["key"]) == (
        "mazo",
        "descartar",
        "arrastre",
        "c:t1",
    )
    assert len(d["dia"]) == 10 and d["at"].endswith("Z")
    for malo in ({"vista": "lista", "accion": "respuesta"}, {"vista": "mazo", "gesto": "pellizco"}):
        assert cliente.post("/api/mazo/vista", json=malo).status_code == 400


# --- los ganchos para quien añade clases de carta -------------------------------------------


def test_el_mazo_sin_extensiones_solo_lee_las_cartas_del_nucleo(store: Store) -> None:
    ahora = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    _chat(store, "s1", "t1", PREGUNTA, "2026-11-29T09:00:00Z")
    tipos = {c.tipo for c in mazo_voz.cartas(store, ahora)}
    assert tipos == {"pregunta", "chat"}  # la de la tarea y la de la conversación


def test_una_extension_registra_su_clase_de_carta_en_la_voz_y_en_las_preferencias(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    ahora = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    monkeypatch.setattr(mazo_voz, "_FUENTES", [*mazo_voz._FUENTES])
    monkeypatch.setattr(mazo_voz, "_CONVERTIDORES", dict(mazo_voz._CONVERTIDORES))
    monkeypatch.setattr(mazo_voz, "_FUERA", dict(mazo_voz._FUERA))
    monkeypatch.setattr(mazo_preferencias, "TIPOS", dict(mazo_preferencias.TIPOS))
    monkeypatch.setattr(mazo_preferencias, "_TIPOS_DE_EXTENSION", set())

    def nota(it: dict[str, Any], ahora: datetime) -> tuple[mazo_voz.Carta, int]:
        nivel = mazo_voz.nivel_cubo(ahora)
        t = mazo_voz.tarjeta_simple(
            key=it["key"],
            titulo=it["texto"],
            tipo="nota",
            clave="nota",
            proyecto="proy-a",
            prioridad=mazo_voz.prioridad_de(nivel),
        )
        return mazo_voz.Carta(t, "nota", it, resoluble=False), nivel

    mazo_voz.registrar_fuente(
        lambda _s, _a: {"notas_por_ver": [{"key": "n:1", "texto": "Una nota"}]}
    )
    mazo_voz.registrar_cartas("notas_por_ver", nota)
    mazo_voz.registrar_fuera("nota", "Una nota que se lee en pantalla.")
    mazo_preferencias.registrar_tipo("nota", "las notas")
    cartas = mazo_voz.cartas(store, ahora)
    (la_nota,) = [c for c in cartas if c.tipo == "nota"]
    assert la_nota.tarjeta.titulo == "Una nota" and not la_nota.resoluble
    assert mazo_preferencias.tipo_de_carta(la_nota) == "nota"
    assert mazo_preferencias.nombre_tipo("nota") == "las notas"


def test_los_prefijos_de_codigo_de_tarea_los_trae_cada_instalacion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mazo_plantillas, "PREFIJOS_TAREA", set())
    mazo_plantillas._regex_codigos.cache_clear()
    assert mazo_plantillas.sin_codigos("IVA 21 al mes") == "IVA 21 al mes"  # no es un código
    assert mazo_plantillas.sin_codigos("PRA-12 · hecha") == "hecha"  # con guion vale cualquiera
    mazo_plantillas.registrar_prefijos("tar")
    assert mazo_plantillas.sin_codigos("TAR 218 hecha") == "hecha"
    mazo_plantillas._regex_codigos.cache_clear()


def test_con_otra_extension_que_trae_su_feed_no_se_duplica(monkeypatch: pytest.MonkeyPatch) -> None:
    propia = types.ModuleType("mi_feed")
    propia.TRAE_SU_FEED = True  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "mi_feed", propia)
    cfg = Config.model_validate(
        {"extensiones": ["mi_feed:extension", "bandeja.mazo_ext:extension"]}
    )
    suya = mazo_ext.extension(cfg)
    assert [v.id for v in suya.vistas] == ["cartas"]
    assert not suya.editar_bandeja and not suya.herramientas_mcp and not suya.reglas
    assert "aprendizajes" in [v.id for v in mazo_ext.extension(Config()).vistas]


@pytest.mark.parametrize("ruta", ["/api/mazo/preferencias", "/api/decisor/preferencias"])
def test_preferencias_se_leen_se_validan_y_se_guardan(cliente: TestClient, ruta: str) -> None:
    """La segunda ruta es la de antes: la piden las pestañas abiertas con la web anterior."""
    assert cliente.get(ruta).json() == {
        "mira_pantalla": False,
        "detalle": "normal",
        "no_preguntar": [],
        "presupuesto_tarjetas": None,
    }
    cambio = {"mira_pantalla": True, "detalle": "menos", "presupuesto_tarjetas": 8}
    assert cliente.put(ruta, json={**cambio, "no_preguntar": ["b", "a", "a"]}).status_code == 200
    despues = cliente.get(ruta).json()
    assert despues.pop("at")  # cuándo se cambió
    assert despues == {**cambio, "no_preguntar": ["a", "b"]}
    for malo in ({"detalle": "mucho"}, {"mira_pantalla": "si"}, {"presupuesto_tarjetas": 0}, {}):
        assert cliente.put(ruta, json=malo).status_code == 400


def test_preferencias_piden_sesion_y_csrf(cliente: TestClient) -> None:
    ruta = "/api/mazo/preferencias"
    del cliente.headers["x-csrf"]
    assert cliente.put(ruta, json={"no_preguntar": []}).status_code == 403
    cliente.cookies.clear()
    assert cliente.get(ruta).status_code == 401
