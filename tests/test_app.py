from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import __version__, git_tareas, pesos
from bandeja.app import crear_app, nombre_cookie
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config, huella_instalacion
from bandeja.store import Store, VersionConflict
from bandeja.volcado import importar

FIX = Path(__file__).parent / "fixtures" / "tablero_min"
PASS = "una-contraseña-larga"


class RunnerFalso:
    def __init__(self, store: Store, falla: bool = False) -> None:
        self.store = store
        self.falla = falla
        self.starts: list[tuple[str, str]] = []
        self.paradas: list[str] = []
        self.n = 0
        self.adjuntos: list[Any] = []
        self.origenes: list[str | None] = []
        self.displays: list[str | None] = []

    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str:
        self.n += 1
        sid = f"s{self.n}"
        self.store.set(
            "sessions",
            sid,
            {
                "scope": scope,
                "title": title,
                "task": task_id,
                "owner": owner,
                "model": model or "opus",
                "createdAt": f"2026-11-19T10:0{self.n}:00Z",
            },
            None,
        )
        return sid

    async def start(
        self,
        session_id: str,
        prompt: str,
        display: str | None = None,
        adjuntos: list[dict[str, Any]] | None = None,
        responde_a: str | None = None,
        respuestas: list[dict[str, Any]] | None = None,
        origen: str | None = None,
        tambien_responde_a: list[str] | None = None,
    ) -> str:
        self.adjuntos.append(adjuntos)
        self.starts.append((session_id, prompt))
        self.origenes.append(origen)
        self.displays.append(display)
        rid = f"r{len(self.starts)}"
        estado = "failed" if self.falla else "queued"
        datos: dict[str, Any] = {
            "session": session_id,
            "status": estado,
            "prompt": prompt,
            "createdAt": "2026-11-19T10:00:00Z",
        }
        if responde_a:
            datos["respondeA"] = responde_a
            datos["respuestas"] = respuestas
            if tambien_responde_a:
                datos["tambienRespondeA"] = tambien_responde_a
        if self.falla:
            datos["error"] = "Claude Code no está instalado o no tiene sesión iniciada en el PC"
        self.store.set("runs", rid, datos, None)
        return rid

    async def stop(self, session_id: str) -> int:
        self.paradas.append(session_id)
        return 1

    async def subscribe(self, session_id: str) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "text", "delta": "hola"}


@pytest.fixture
def entorno(tmp_path: Path) -> tuple[Store, RunnerFalso, Auth, Config, Path]:
    store = Store(tmp_path / "t.db")
    importar(store, FIX)
    auth_path = tmp_path / "auth.json"
    crear_usuario(auth_path, "ana", PASS)
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "owner_chat": "{scope}-cos",
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Mi web"}},
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "visuales_dir": str(tmp_path / "visuales"),
        }
    )
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    return store, RunnerFalso(store), Auth(auth_path), cfg, static


def _cliente(entorno: Any, runner: Any = None) -> TestClient:
    store, r, auth, cfg, static = entorno
    app = crear_app(store, runner or r, auth, cfg, static_dir=static, usuario="ana")
    return TestClient(app, base_url="https://testserver")


def _login(c: TestClient) -> str:
    r = c.post("/login", json={"usuario": "ana", "password": PASS})
    assert r.status_code == 200
    return str(r.json()["csrf"])


def test_api_sin_cookie_401(entorno: Any) -> None:
    c = _cliente(entorno)
    assert c.get("/api/bandeja").status_code == 401
    assert c.get("/api/tareas").status_code == 401


def test_gpu_no_congelar_de_la_config_llega_al_dictado(
    entorno: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Los servicios que el dictado no congela salen de la config del usuario."""
    from bandeja import voz_gpu

    monkeypatch.setattr(voz_gpu, "NO_CONGELAR_CONFIG", [])
    store, runner, auth, cfg, static = entorno
    cfg = cfg.model_copy(update={"gpu_no_congelar": ["mi-demo"]})
    _cliente((store, runner, auth, cfg, static))
    assert voz_gpu.NO_CONGELAR_CONFIG == ["mi-demo"]
    assert voz_gpu.protegido({"comm": "python", "unidad": "mi-demo.service"})


def test_una_cookie_de_antes_del_cambio_de_nombre_sigue_valiendo(entorno: Any) -> None:
    """Una instalación que ya tenía sesiones abiertas con otro nombre de cookie (`cookie_legado`)
    no las pierde al actualizar: la vieja vale, y al salir se borran las dos."""
    store, runner, auth, cfg, static = entorno
    cfg = cfg.model_copy(update={"cookie_legado": ["sesion_antigua"]})
    c = _cliente((store, runner, auth, cfg, static))
    _login(c)
    token = c.cookies.get("bandeja_sesion")
    assert token
    viejo = TestClient(
        crear_app(store, runner, auth, cfg, static_dir=static, usuario="ana"),
        base_url="https://testserver",
    )
    r = viejo.get("/api/yo", headers={"cookie": f"sesion_antigua={token}"})
    assert r.status_code == 200 and r.json()["usuario"] == "ana"
    assert viejo.get("/api/yo").status_code == 401  # sin ninguna cookie, no


def test_index_sin_login(entorno: Any) -> None:
    c = _cliente(entorno)
    r = c.get("/")
    assert r.status_code == 200
    assert "Bandeja" in r.text


def test_login_malo_401_y_bloqueo_429(entorno: Any) -> None:
    c = _cliente(entorno)
    for _ in range(5):
        assert c.post("/login", json={"usuario": "ana", "password": "x"}).status_code == 401
    r = c.post(
        "/login",
        json={"usuario": "ana", "password": PASS},
        headers={"cf-connecting-ip": "testclient"},
    )
    assert r.status_code == 429


def test_cookie_flags(entorno: Any) -> None:
    c = _cliente(entorno)
    r = c.post("/login", json={"usuario": "ana", "password": PASS})
    cookie = r.headers["set-cookie"]
    assert "bandeja_sesion=" in cookie
    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie


def test_cookie_sin_secure_solo_en_loopback(entorno: Any) -> None:
    """Safari descarta una cookie Secure por http://127.0.0.1: ahí va sin `Secure`."""
    store, r, auth, cfg, static = entorno
    cfg.hosts.append("127.0.0.1")
    app = crear_app(store, r, auth, cfg, static_dir=static, usuario="ana")
    local = TestClient(app, base_url="http://127.0.0.1:8790")
    cookie = local.post("/login", json={"usuario": "ana", "password": PASS}).headers["set-cookie"]
    assert "bandeja_sesion=" in cookie
    assert "HttpOnly" in cookie
    assert "Secure" not in cookie
    assert local.get("/api/bandeja").status_code == 200  # y el cliente la reenvía por http
    fuera = TestClient(app, base_url="https://testserver")
    cookie = fuera.post("/login", json={"usuario": "ana", "password": PASS}).headers["set-cookie"]
    assert "Secure" in cookie


@pytest.mark.parametrize(
    "cabecera",
    [
        {"X-Forwarded-For": "203.0.113.7"},
        {"X-Forwarded-Proto": "https"},
        {"Forwarded": "for=203.0.113.7;proto=https"},
        {"Cf-Connecting-IP": "203.0.113.7"},
    ],
)
def test_cookie_secure_tras_un_proxy_que_reescribe_el_host(
    entorno: Any, cabecera: dict[str, str]
) -> None:
    """Un nginx por defecto pasa el Host a 127.0.0.1 aunque fuera se entre por https."""
    store, r, auth, cfg, static = entorno
    cfg.hosts.append("127.0.0.1")
    app = crear_app(store, r, auth, cfg, static_dir=static, usuario="ana")
    local = TestClient(app, base_url="http://127.0.0.1:8790")
    resp = local.post("/login", json={"usuario": "ana", "password": PASS}, headers=cabecera)
    assert "Secure" in resp.headers["set-cookie"]


def test_login_y_bandeja(entorno: Any) -> None:
    c = _cliente(entorno)
    _login(c)
    r = c.get("/api/bandeja")
    assert r.status_code == 200
    assert [i["id"] for i in r.json()["preguntas"]] == ["T-1"]
    assert c.get("/api/bandeja?scope=otra").json()["preguntas"] == []


def test_salud_es_publica_y_trae_la_huella_de_la_instalacion(entorno: Any) -> None:
    """`bandeja doctor` la compara con la de su config; `/api/yo` no cambia."""
    c = _cliente(entorno)
    r = c.get("/api/salud")
    assert r.status_code == 200
    assert r.json()["bandeja"] is True
    assert r.json()["instalacion"] == huella_instalacion(entorno[3].data_dir)
    assert r.json()["version"] == __version__ and r.json()["ocupada"] is False
    assert c.get("/api/yo").status_code == 401


def test_yo_devuelve_csrf(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    assert c.get("/api/yo").json() == {
        "usuario": "ana",
        "csrf": csrf,
        "modelos": ["opus", "sonnet", "haiku", "fable"],
        "modeloSinProyecto": "sonnet",
        "pesos": pesos.para_web(),
        "web": c.get("/api/yo").json()["web"],
        "cambios": [],
        "puedeAnadirProyectos": False,  # sin fichero de config no se ofrece
        "vistas": [],  # sin extensiones, la web no enseña más pestañas que las suyas
        "logo": None,  # y la «B» genérica
        "idioma": "es",
        "tareasDeClaude": True,  # sin otro lanzador, la ficha deja dar tareas a Claude
    }


def test_escritura_sin_csrf_403(entorno: Any) -> None:
    c = _cliente(entorno)
    _login(c)
    r = c.post("/api/tareas/T-1/responder", json={"if_version": 1, "option": 0})
    assert r.status_code == 403


def test_responder(entorno: Any) -> None:
    store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post(
        "/api/tareas/T-1/responder",
        json={"if_version": 1, "option": 0, "minutos": 5},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 200
    assert r.json()["run"]["id"] == "r1"
    assert store.get("tasks", "T-1")["data"]["status"] == "running"
    assert len(runner.starts) == 1


def test_la_pregunta_de_una_tarea_se_lee_aunque_no_este_en_la_bandeja(entorno: Any) -> None:
    store = entorno[0]
    c = _cliente(entorno)
    _login(c)
    q = {"id": "q1", "to": "yo", "text": "¿A o B?", "options": ["A", "B"]}
    base = {"scope": "web", "title": "Pago", "status": "blocked-question", "question": q}
    store.set("tasks", "DEM-9", {**base, "snoozeUntil": "2099-01-01T00:00:00Z"}, None)
    store.set("tasks", "DEM-10", {**base, "status": "running"}, None)
    r = c.get("/api/tareas/DEM-9/pregunta")
    assert r.status_code == 200
    assert r.json()["options"] == ["A", "B"] and r.json()["version"] == 1
    assert c.get("/api/tareas/DEM-10/pregunta").status_code == 400
    assert c.get("/api/tareas/NO-1/pregunta").status_code == 404


def test_responder_409_en_conflicto(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    h = {"x-csrf": csrf}
    assert (
        c.post(
            "/api/tareas/T-1/responder", json={"if_version": 1, "option": 0}, headers=h
        ).status_code
        == 200
    )
    r = c.post("/api/tareas/T-1/responder", json={"if_version": 1, "option": 1}, headers=h)
    assert r.status_code == 409
    assert r.json()["current"] == 2


def test_responder_400_sin_respuesta(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post("/api/tareas/T-1/responder", json={"if_version": 1}, headers={"x-csrf": csrf})
    assert r.status_code == 400


def test_posponer_y_algun_dia(entorno: Any) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    h = {"x-csrf": csrf}
    r = c.post(
        "/api/tareas/T-1/posponer",
        json={"if_version": 1, "hasta": (datetime.now(UTC) + timedelta(days=30)).isoformat()},
        headers=h,
    )
    assert r.status_code == 200
    assert [i["id"] for i in c.get("/api/bandeja").json()["pospuestas"]] == ["T-1"]
    assert c.post("/api/tareas/T-2/algun-dia", json={"if_version": 1}, headers=h).status_code == 200
    assert store.get("tasks", "T-2")["data"]["later"] is True


def test_posponer_no_admite_una_fecha_que_no_sea_futura_y_una_mala_no_tumba_la_bandeja(
    entorno: Any,
) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    h = {"x-csrf": _login(c)}
    ruta = "/api/tareas/T-1/posponer"
    for hasta in ("0002-12-31T08:00:00.000Z", "2020-01-01T09:00:00Z", "2099-01-01T09:00:00Z",
                  "mañana", ""):  # fmt: skip
        r = c.post(ruta, json={"if_version": 1, "hasta": hasta}, headers=h)
        assert r.status_code == 400, hasta
    assert c.post(ruta, json={"if_version": 1}, headers=h).status_code == 400
    assert "snoozeUntil" not in store.get("tasks", "T-1")["data"]
    # La que ya se guardó con el año a medias: se ve como no pospuesta.
    store.update("tasks", "T-1", {"snoozeUntil": "2-12-31T08:00:00Z"}, 1)
    r = c.get("/api/bandeja")
    assert r.status_code == 200 and r.json()["pospuestas"] == []
    assert "T-1" in [i["id"] for i in r.json()["preguntas"]]
    # y el «deshaz» (`null`) la quita
    assert c.post(ruta, json={"if_version": 2, "hasta": None}, headers=h).status_code == 200
    tarea = store.get("tasks", "T-1")["data"]
    assert "snoozeUntil" not in tarea and tarea["lastAction"]["summary"] == "Ya no está pospuesta"
    # Una pestaña con la web de antes manda «ahora» para traerla ya: también la quita.
    store.update("tasks", "T-1", {"snoozeUntil": "2999-01-01T09:00:00Z"}, 3)
    ahora = (datetime.now(UTC) - timedelta(seconds=30)).isoformat()
    assert c.post(ruta, json={"if_version": 4, "hasta": ahora}, headers=h).status_code == 200
    assert "snoozeUntil" not in store.get("tasks", "T-1")["data"]


def test_tu_decides(entorno: Any) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post("/api/tareas/T-1/tu-decides", json={"if_version": 1}, headers={"x-csrf": csrf})
    assert r.status_code == 200
    assert store.get("tasks", "T-1")["data"]["question"]["delegated"] is True


def test_tareas_y_ficha(entorno: Any) -> None:
    c = _cliente(entorno)
    _login(c)
    ids = [t["id"] for t in c.get("/api/tareas?scope=web&status=done").json()]
    assert ids == ["T-3"]
    assert c.get("/api/tareas/T-1").json()["data"]["title"] == "Pregunta para el usuario"
    assert c.get("/api/tareas/NO").status_code == 404


def test_scopes(entorno: Any) -> None:
    c = _cliente(entorno)
    _login(c)
    (web,) = c.get("/api/scopes").json()
    assert web.pop("creado")
    assert web.pop("asignado") == 0
    assert web == {
        "id": "web",
        "name": "Mi web",
        "color": "#2a78d6",
        "pendientes": 1,
        "modelo": "sonnet",
    }


def test_nueva_sesion_lanza_run(entorno: Any) -> None:
    _store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post(
        "/api/sesiones",
        json={"scope": "web", "texto": "¿Cómo va la demo?"},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["session"]["id"] == "s1"
    assert body["session"]["data"]["owner"] == "web-cos"
    assert runner.starts == [("s1", "¿Cómo va la demo?")]
    r2 = c.post("/api/sesiones/s1/mensajes", json={"texto": "otra"}, headers={"x-csrf": csrf})
    assert r2.status_code == 200
    sesiones = c.get("/api/sesiones?scope=web").json()
    assert [s["id"] for s in sesiones] == ["s1"]
    runs = c.get("/api/sesiones/s1/runs").json()
    assert [x["data"]["prompt"] for x in runs] == ["¿Cómo va la demo?", "otra"]


def test_nueva_sesion_sin_proyecto_solo_si_se_pide(entorno: Any) -> None:
    """`scope: ""` es a propósito; sin `scope` sigue siendo un error (un cliente mal hecho no debe
    acabar en una conversación sin contexto)."""
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post("/api/sesiones", json={"scope": "", "texto": "hola"}, headers={"x-csrf": csrf})
    assert r.status_code == 200
    assert r.json()["session"]["data"]["scope"] == ""
    assert c.post("/api/sesiones", json={"texto": "x"}, headers={"x-csrf": csrf}).status_code == 400


def test_la_lista_dice_si_la_pregunta_sigue_viva_y_si_hay_cola(entorno: Any) -> None:
    """El chat agrupa con esto: una pregunta de una tarea cancelada no puede quedarse para siempre."""
    store, runner, *_ = entorno
    paso = {"id": "t", "pregunta": [{"question": "¿A o B?", "options": []}]}
    store.set("runs", "rq", {"session": "q", "status": "done", "steps": [paso]}, None)
    pend = {"run": "rq", "tool": "t", "at": "2026-12-21T10:00:00Z"}
    q = {"scope": "web", "title": "Q", "task": "T-90", "preguntaPendiente": pend}
    store.set("sessions", "q", q, None)
    store.set("sessions", "c", {"scope": "web", "title": "C"}, None)
    tarea = store.set("tasks", "T-90", {"title": "x", "scope": "web", "status": "running"}, None)
    runner.esperando_plaza = {"c"}
    c = _cliente(entorno)
    _login(c)

    def estados() -> dict[str, Any]:
        return {s["id"]: s["estado"] for s in c.get("/api/sesiones").json() if s["id"] in "qc"}

    assert estados() == {
        "q": {"pregunta": True, "enCola": False},
        "c": {"pregunta": False, "enCola": True},
    }
    store.update("tasks", "T-90", {"status": "cancelled"}, tarea["version"])
    assert estados()["q"]["pregunta"] is False


def test_sin_proyecto_no_admite_modelos_de_opencode(entorno: Any) -> None:
    """Correría Claude mientras la web enseña otro modelo."""
    oc = "opencode-go/glm"
    entorno[3].chat_models = ["sonnet", oc]
    c = _cliente(entorno)
    h = {"x-csrf": _login(c)}
    nueva = {"scope": "", "texto": "hola"}
    assert c.post("/api/sesiones", json={**nueva, "model": oc}, headers=h).status_code == 400
    sid = c.post("/api/sesiones", json=nueva, headers=h).json()["session"]["id"]
    assert c.patch(f"/api/sesiones/{sid}", json={"model": oc}, headers=h).status_code == 400
    assert c.patch(f"/api/sesiones/{sid}", json={"model": "sonnet"}, headers=h).status_code == 200


def test_reenviar_un_mensaje_con_el_mismo_cid_no_lo_duplica(entorno: Any) -> None:
    """Si el PC recibe el mensaje pero se reinicia antes de contestar, el móvil lo reenvía.
    Si el reenvío creara un segundo run, Claude contestaría dos veces lo mismo."""
    _store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    c.post("/api/sesiones", json={"scope": "web", "texto": "hola"}, headers={"x-csrf": csrf})
    cuerpo = {"texto": "otra", "cid": "msg-0001-abcdef"}
    a = c.post("/api/sesiones/s1/mensajes", json=cuerpo, headers={"x-csrf": csrf})
    b = c.post("/api/sesiones/s1/mensajes", json=cuerpo, headers={"x-csrf": csrf})
    assert a.status_code == b.status_code == 200
    assert a.json()["run"]["id"] == b.json()["run"]["id"]
    assert runner.starts == [("s1", "hola"), ("s1", "otra")]  # un solo run por el reenvío
    # otro cid es otro mensaje, aunque el texto sea el mismo
    c.post(
        "/api/sesiones/s1/mensajes",
        json={"texto": "otra", "cid": "msg-0002-abcdef"},
        headers={"x-csrf": csrf},
    )
    assert len(runner.starts) == 3


def test_reenviar_una_conversacion_nueva_con_el_mismo_cid_no_abre_otra(entorno: Any) -> None:
    """Igual con el primer mensaje: sin el cid, el reenvío dejaría dos conversaciones iguales."""
    _store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    cuerpo = {"scope": "web", "texto": "hola", "cid": "msg-0003-abcdef"}
    a = c.post("/api/sesiones", json=cuerpo, headers={"x-csrf": csrf})
    b = c.post("/api/sesiones", json=cuerpo, headers={"x-csrf": csrf})
    assert a.json()["session"]["id"] == b.json()["session"]["id"] == "s1"
    assert a.json()["run"]["id"] == b.json()["run"]["id"]
    assert runner.starts == [("s1", "hola")]
    assert len(c.get("/api/sesiones?scope=web").json()) == 1


def test_un_cid_raro_es_400(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    for cid in ("x", "a b c d e f g h", 7, "a" * 65):
        r = c.post(
            "/api/sesiones",
            json={"scope": "web", "texto": "hola", "cid": cid},
            headers={"x-csrf": csrf},
        )
        assert r.status_code == 400, cid


def test_mensaje_vacio_400(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post("/api/sesiones", json={"scope": "web", "texto": "  "}, headers={"x-csrf": csrf})
    assert r.status_code == 400
    r = c.post("/api/sesiones", json={"scope": "x", "texto": "hola"}, headers={"x-csrf": csrf})
    assert r.status_code == 400


def test_run_fallido_es_200(entorno: Any) -> None:
    store, _r, *_ = entorno
    c = _cliente(entorno, runner=RunnerFalso(store, falla=True))
    csrf = _login(c)
    r = c.post("/api/sesiones", json={"scope": "web", "texto": "hola"}, headers={"x-csrf": csrf})
    assert r.status_code == 200
    assert r.json()["run"]["data"]["status"] == "failed"


def test_eventos_sse(entorno: Any) -> None:
    _store, runner, *_ = entorno
    runner.new_session("web", "x", None, "web-cos")
    c = _cliente(entorno)
    _login(c)
    with c.stream("GET", "/api/sesiones/s1/eventos") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        cuerpo = "".join(r.iter_text())
    assert 'data: {"type": "text", "delta": "hola"}' in cuerpo


def test_cambios(entorno: Any) -> None:
    c = _cliente(entorno)
    _login(c)
    r = c.get("/api/cambios?desde=0").json()
    assert r["seq"] >= 5
    assert ["tasks", "T-1"] in r["cambios"]


def test_logout(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    assert c.post("/logout", headers={"x-csrf": csrf}).status_code == 200
    assert c.get("/api/bandeja").status_code == 401


def test_host_desconocido_rechazado(entorno: Any) -> None:
    store, r, auth, cfg, static = entorno
    app = crear_app(store, r, auth, cfg, static_dir=static, hosts=["bandeja.example.com"])
    c = TestClient(app, base_url="https://evil.example.net")
    assert c.get("/").status_code == 400


def test_hosts_extra_por_entorno(entorno: Any, monkeypatch: Any) -> None:
    """La entrada por Tailscale (si Cloudflare no responde) se añade sin tocar el repo."""
    store, r, auth, cfg, static = entorno
    monkeypatch.setenv("BANDEJA_HOSTS_EXTRA", " pc.tailnet.ts.net , ,otro.ts.net")
    app = crear_app(store, r, auth, cfg, static_dir=static)
    assert TestClient(app, base_url="https://pc.tailnet.ts.net").get("/").status_code == 200
    assert TestClient(app, base_url="https://otro.ts.net").get("/").status_code == 200
    assert (
        TestClient(app, base_url="https://testserver").get("/").status_code == 200
    )  # el de la config
    assert TestClient(app, base_url="https://evil.example.net").get("/").status_code == 400


def test_cookie_no_ascii_401(entorno: Any) -> None:
    c = _cliente(entorno)
    r = c.get("/api/bandeja", headers={b"cookie": "bandeja_sesion=1.ñ.x".encode()})
    assert r.status_code == 401


def test_scope_desconocido_400(entorno: Any) -> None:
    store, *_ = entorno
    v = store.get("tasks", "T-1")["version"]
    store.update("tasks", "T-1", {"scope": "no-configurado"}, v)

    class SinScope(RunnerFalso):
        def new_session(self, scope: str, title: str, task_id: str | None, owner: str) -> str:
            raise KeyError(f"scope desconocido: {scope}")

    c = _cliente(entorno, runner=SinScope(store))
    csrf = _login(c)
    r = c.post(
        "/api/tareas/T-1/responder",
        json={"if_version": v + 1, "option": 0},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 400
    assert "proyecto sin configurar" in r.json()["detalle"]


def test_login_en_paralelo_respeta_el_limite(entorno: Any) -> None:
    import asyncio

    import httpx

    store, r, auth, cfg, static = entorno
    app = crear_app(store, r, auth, cfg, static_dir=static)
    llamadas = 0
    original = auth.check

    def contar(*a: Any, **k: Any) -> bool:
        nonlocal llamadas
        llamadas += 1
        return original(*a, **k)

    auth.check = contar  # type: ignore[method-assign]

    async def lote() -> list[int]:
        transporte = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transporte, base_url="https://testserver") as c:
            rs = await asyncio.gather(
                *[c.post("/login", json={"usuario": "ana", "password": "mal"}) for _ in range(30)]
            )
        return [x.status_code for x in rs]

    codigos = asyncio.run(lote())
    assert llamadas <= 5
    assert codigos.count(401) <= 5
    assert codigos.count(429) >= 25


# --- Datos del tablero e historial del chat ------------------------------------------

COLECCIONES_TABLERO = {"scopes", "roles", "goals", "tasks", "config", "gpu"}


def test_datos_sin_cookie_401(entorno: Any) -> None:
    c = _cliente(entorno)
    assert c.get("/api/datos").status_code == 401


def test_datos_devuelve_solo_las_colecciones_del_tablero(entorno: Any) -> None:
    store, runner, *_ = entorno
    sid = runner.new_session("web", "x", None, "web-cos")
    store.set("runs", "r9", {"session": sid, "status": "done", "prompt": "secreto"}, None)
    c = _cliente(entorno)
    _login(c)
    r = c.get("/api/datos")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == COLECCIONES_TABLERO | {"seq"}
    assert isinstance(body["seq"], int) and body["seq"] > 0
    assert [d["id"] for d in body["tasks"]] == ["T-1", "T-2", "T-3"]
    t1 = body["tasks"][0]
    assert set(t1) == {"id", "version", "data"}
    assert t1["data"]["title"] == "Pregunta para el usuario"
    assert body["gpu"][0]["id"] == "main"
    assert "secreto" not in r.text


def test_datos_solo_algunos_documentos(entorno: Any) -> None:
    c = _cliente(entorno)
    _login(c)
    r = c.get("/api/datos?docs=tasks/T-2,tasks/NO-EXISTE,runs/r1,gpu/main")
    assert r.status_code == 200
    body = r.json()
    assert [d["id"] for d in body["tasks"]] == ["T-2"]
    assert [d["id"] for d in body["gpu"]] == ["main"]
    assert body["scopes"] == []
    assert "runs" not in body
    assert body["borrados"] == ["tasks/NO-EXISTE"]


def test_mensajes_del_historial_con_herramientas(entorno: Any) -> None:
    store, runner, *_ = entorno
    sid = runner.new_session("web", "x", None, "web-cos")
    pasos = [
        {"type": "text", "text": "Miro"},
        {
            "type": "tool",
            "id": "t1",
            "name": "Bash",
            "summary": "git status",
            "input": "git status",
            "parent": None,
            "output": "limpio",
            "isError": False,
        },
    ]
    store.set(
        "runs",
        "rA",
        {
            "session": sid,
            "status": "done",
            "prompt": "hola",
            "createdAt": "2026-11-20T10:00:00Z",
            "seconds": 3.2,
            "tokens": {},
            "result": "Miro",
            "steps": pasos,
        },
        None,
    )
    store.set("runs", "rOtra", {"session": "otra", "status": "done", "prompt": "x"}, None)
    c = _cliente(entorno)
    assert c.get(f"/api/sesiones/{sid}/mensajes").status_code == 401
    _login(c)
    r = c.get(f"/api/sesiones/{sid}/mensajes")
    assert r.status_code == 200
    out = r.json()
    assert [m["run"] for m in out] == ["rA"]
    assert out[0]["steps"] == pasos
    assert out[0]["status"] == "done"
    assert c.get("/api/sesiones/no-existe/mensajes").status_code == 404


def test_nueva_sesion_de_una_tarea_lleva_su_contexto_y_su_dueno(entorno: Any) -> None:
    _store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post(
        "/api/sesiones",
        json={"texto": "¿Qué te falta?", "task": "T-1"},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 200
    sesion = r.json()["session"]["data"]
    assert sesion["task"] == "T-1"
    assert sesion["scope"] == "web"
    assert sesion["owner"] == "web-cto"  # la ejecuta el dueño, como al responder
    assert sesion["title"].startswith("T-1 · Pregunta para el usuario")
    ((_sid, prompt),) = runner.starts
    assert "T-1" in prompt and "¿Publico el post?" in prompt and "¿Qué te falta?" in prompt
    # Una tarea del usuario la lleva el Chief of Staff de su empresa.
    r2 = c.post("/api/sesiones", json={"texto": "x", "task": "T-2"}, headers={"x-csrf": csrf})
    assert r2.json()["session"]["data"]["owner"] == "web-cos"
    r3 = c.post("/api/sesiones", json={"texto": "x", "task": "NO"}, headers={"x-csrf": csrf})
    assert r3.status_code == 404


def test_hablar_reutiliza_la_sesion_de_la_tarea(entorno: Any) -> None:
    store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    h = {"x-csrf": csrf}
    a = c.post("/api/sesiones", json={"texto": "uno", "task": "T-1"}, headers=h).json()
    b = c.post("/api/sesiones", json={"texto": "dos", "task": "T-1"}, headers=h).json()
    assert a["session"]["id"] == b["session"]["id"]
    assert len([d for d in store.list("sessions") if d["data"].get("task") == "T-1"]) == 1
    assert [sid for sid, _ in runner.starts] == [a["session"]["id"]] * 2


def test_csp_en_las_respuestas_html(entorno: Any) -> None:
    c = _cliente(entorno)
    for ruta in ("/", "/static/index.html"):
        r = c.get(ruta)
        assert r.status_code == 200, ruta
        csp = r.headers.get("content-security-policy", "")
        for directiva in (
            "script-src 'self'",
            "object-src 'none'",
            "base-uri 'none'",
            "frame-ancestors 'none'",
            "font-src 'self';",
        ):
            assert directiva in csp, (ruta, directiva)
        assert "https://" not in csp  # las fuentes van en /static: nada se pide a terceros
        assert "'unsafe-eval'" not in csp
        assert "script-src 'self' 'unsafe-inline'" not in csp


def test_runs_sin_pasos(entorno: Any) -> None:
    store, runner, *_ = entorno
    sid = runner.new_session("web", "x", None, "web-cos")
    store.set("runs", "rP", {"session": sid, "status": "done", "steps": [{"type": "text"}]}, None)
    c = _cliente(entorno)
    _login(c)
    runs = c.get(f"/api/sesiones/{sid}/runs").json()
    assert [r["id"] for r in runs] == ["rP"]
    assert "steps" not in runs[0]["data"]


def test_datos_con_gzip_y_sse_sin_gzip(entorno: Any) -> None:
    _store, runner, *_ = entorno
    runner.new_session("web", "x", None, "web-cos")
    c = _cliente(entorno)
    _login(c)
    r = c.get("/api/datos", headers={"accept-encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"
    assert r.json()["tasks"]
    with c.stream("GET", "/api/sesiones/s1/eventos", headers={"accept-encoding": "gzip"}) as e:
        assert "content-encoding" not in e.headers
        assert "hola" in "".join(e.iter_text())


# --- adjuntos ---------------------------------------------------------------


def _subir(c: TestClient, csrf: str, nombre: str, tipo: str, cuerpo: bytes) -> Any:
    return c.post(
        f"/api/adjuntos?nombre={nombre}",
        content=cuerpo,
        headers={"x-csrf": csrf, "content-type": tipo},
    )


def test_subir_y_ver_imagen(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    r = _subir(c, csrf, "foto.png", "image/png", b"\x89PNG-datos")
    assert r.status_code == 200
    meta = r.json()
    assert meta["nombre"] == "foto.png" and meta["tamano"] == 10 and "ruta" not in meta
    v = c.get(f"/api/adjuntos/{meta['id']}")
    assert v.status_code == 200
    assert v.content == b"\x89PNG-datos"
    assert v.headers["content-type"] == "image/png"
    assert v.headers["content-disposition"].startswith("inline")
    assert "sandbox" in v.headers["content-security-policy"]
    assert v.headers["x-content-type-options"] == "nosniff"


def test_lo_que_no_es_imagen_se_descarga(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    for nombre, tipo in (("notas.html", "text/html"), ("logo.svg", "image/svg+xml")):
        meta = _subir(c, csrf, nombre, tipo, b"<script>alert(1)</script>").json()
        v = c.get(f"/api/adjuntos/{meta['id']}")
        assert v.headers["content-type"] == "application/octet-stream"
        assert v.headers["content-disposition"].startswith("attachment")


def test_subir_pide_sesion_y_csrf(entorno: Any) -> None:
    c = _cliente(entorno)
    assert _subir(c, "x", "a.txt", "text/plain", b"a").status_code == 401
    _login(c)
    assert _subir(c, "malo", "a.txt", "text/plain", b"a").status_code == 403
    assert c.get("/api/adjuntos/" + "0" * 32).status_code == 404
    assert c.get("/api/adjuntos/..%2Fauth.json").status_code == 404


def test_subir_demasiado_grande_413(entorno: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    import bandeja.adjuntos as adj
    import bandeja.app as app_mod

    monkeypatch.setattr(adj, "TAMANO_MAX", 4)
    monkeypatch.setattr(app_mod, "TAMANO_MAX", 4)
    c = _cliente(entorno)
    csrf = _login(c)
    assert _subir(c, csrf, "a.txt", "text/plain", b"12345").status_code == 413


# --- imágenes en la respuesta «Otro» de la bandeja ----------------------------


def test_responder_con_imagen_la_guarda_con_la_pregunta_y_se_la_pasa_al_run(entorno: Any) -> None:
    store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    meta = _subir(c, csrf, "captura.png", "image/png", b"\x89PNG-datos").json()
    r = c.post(
        "/api/tareas/T-1/responder",
        json={"if_version": 1, "texto": "mira esto", "adjuntos": [meta["id"]]},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 200
    t = store.get("tasks", "T-1")["data"]
    assert t["question"]["adjuntos"] == [meta]  # sin la ruta del PC
    assert t["qlog"][-1]["adjuntos"] == [meta]
    assert t["qlog"][-1]["answer"] == "mira esto"
    assert [a["id"] for a in runner.adjuntos[-1]] == [meta["id"]]
    assert runner.adjuntos[-1][0]["ruta"].endswith(".png")  # quien la recibe la lee con Read


def test_responder_solo_con_imagen_vale(entorno: Any) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    meta = _subir(c, csrf, "a.png", "image/png", b"x").json()
    r = c.post(
        "/api/tareas/T-1/responder",
        json={"if_version": 1, "adjuntos": [meta["id"]]},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 200
    assert store.get("tasks", "T-1")["data"]["question"]["answer"] == "(solo adjuntos)"


def test_responder_rechaza_adjunto_que_no_es_imagen_o_no_existe(entorno: Any) -> None:
    store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    h = {"x-csrf": csrf}
    pdf = _subir(c, csrf, "a.pdf", "application/pdf", b"x").json()
    r = c.post(
        "/api/tareas/T-1/responder",
        json={"if_version": 1, "texto": "x", "adjuntos": [pdf["id"]]},
        headers=h,
    )
    assert r.status_code == 400
    r = c.post(
        "/api/tareas/T-1/responder",
        json={"if_version": 1, "texto": "x", "adjuntos": ["0" * 32]},
        headers=h,
    )
    assert r.status_code == 400
    assert store.get("tasks", "T-1")["data"]["status"] == "blocked-question"  # nada se escribió
    assert not runner.starts


def test_la_csp_deja_las_vistas_previas_locales_de_imagen(entorno: Any) -> None:
    """`blob:` en img-src: la vista previa de la imagen que se está subiendo."""
    c = _cliente(entorno)
    csp = c.get("/").headers["content-security-policy"]
    assert "img-src 'self' data: blob:" in csp and "script-src 'self'" in csp


# --- visuales ---------------------------------------------------------------


def _visual(entorno: Any, nombre: str, datos: bytes, **extra: str) -> dict[str, Any]:
    """Un visual guardado como lo haría el servidor MCP (`mcp__bandeja__mostrar`)."""
    from bandeja.visuales import Visuales

    cfg = entorno[3]
    trabajo = cfg.visuales.parent / "trabajo"
    trabajo.mkdir(exist_ok=True)
    (trabajo / nombre).write_bytes(datos)
    alm = Visuales(cfg.visuales_dir, [trabajo])
    return alm.guardar({"ruta": str(trabajo / nombre), "titulo": "Visual", **extra})


def test_ver_visual_pide_sesion(entorno: Any) -> None:
    meta = _visual(entorno, "a.png", b"\x89PNG-datos")
    c = _cliente(entorno)
    assert c.get(f"/api/visuales/{meta['id']}").status_code == 401
    _login(c)
    assert c.get(f"/api/visuales/{meta['id']}").status_code == 200
    for malo in ("0" * 32, "..%2Fauth.json", "ABC"):
        assert c.get(f"/api/visuales/{malo}").status_code == 404, malo
        assert c.get(f"/api/visuales/{malo}/vista").status_code == 404, malo
        assert c.get(f"/api/visuales/{malo}/paginas").status_code == 404, malo
        assert c.get(f"/api/visuales/{malo}/pagina/1").status_code == 404, malo


def test_ver_imagen_y_video_en_linea(entorno: Any) -> None:
    c = _cliente(entorno)
    _login(c)
    for nombre, tipo in (("a.png", "image/png"), ("b.mp4", "video/mp4")):
        meta = _visual(entorno, nombre, b"datos-del-visual")
        v = c.get(f"/api/visuales/{meta['id']}")
        assert v.status_code == 200 and v.content == b"datos-del-visual"
        assert v.headers["content-type"] == tipo
        assert v.headers["content-disposition"].startswith("inline")
        assert "sandbox" in v.headers["content-security-policy"]
        assert v.headers["x-content-type-options"] == "nosniff"
        # Con id aleatorio y copia fija, el navegador lo guarda (pero nunca Cloudflare).
        assert "private" in v.headers["cache-control"] and "max-age" in v.headers["cache-control"]


def test_un_html_lleva_el_guion_de_dia_y_noche_y_se_descarga_tal_cual(entorno: Any) -> None:
    meta = _visual(entorno, "informe año.html", b"<style></style><p>Hola</p>")
    c = _cliente(entorno)
    _login(c)
    visto = c.get(f"/api/visuales/{meta['id']}")
    assert b"sbtema" in visto.content and "sandbox" in visto.headers["content-security-policy"]
    baja = c.get(f"/api/visuales/{meta['id']}?descargar=1")
    assert b"sbtema" not in baja.content and visto.content.startswith(baja.content)
    esperado = "attachment; filename*=UTF-8''informe%20a%C3%B1o.html"
    assert baja.headers["content-disposition"] == esperado
    assert "sandbox" in baja.headers["content-security-policy"]


def test_video_admite_rangos(entorno: Any) -> None:
    meta = _visual(entorno, "b.webm", b"0123456789")
    c = _cliente(entorno)
    _login(c)
    v = c.get(f"/api/visuales/{meta['id']}", headers={"range": "bytes=2-5"})
    assert v.status_code == 206 and v.content == b"2345"


def test_pdf_en_linea_y_su_vista_previa(entorno: Any) -> None:
    meta = _visual(entorno, "informe.pdf", b"%PDF-1.4 roto")
    c = _cliente(entorno)
    _login(c)
    v = c.get(f"/api/visuales/{meta['id']}")
    assert v.headers["content-type"] == "application/pdf"
    assert v.headers["content-disposition"].startswith("inline")
    assert v.headers["x-content-type-options"] == "nosniff"
    if not meta.get("vista"):
        assert c.get(f"/api/visuales/{meta['id']}/vista").status_code == 404
    png = _visual(entorno, "a.png", b"\x89PNG")
    assert c.get(f"/api/visuales/{png['id']}/vista").status_code == 404


def test_pdf_con_enlace_firmado_se_lee_sin_cookie(entorno: Any) -> None:
    """El visor de PDF del navegador vuelve a pedir el archivo sin la cookie (`SameSite=Strict`) y
    daba «sin sesión»: el enlace firmado deja leer ESE visual, y nada más."""
    pdf = _visual(entorno, "informe.pdf", b"%PDF-1.4 roto")
    otro = _visual(entorno, "otro.pdf", b"%PDF-1.4 otro")
    c = _cliente(entorno)
    assert c.get(f"/api/visuales/{pdf['id']}/enlace").status_code == 401  # pedirlo exige sesión
    _login(c)
    url = c.get(f"/api/visuales/{pdf['id']}/enlace").json()["url"]
    assert url.startswith(f"/api/visuales/{pdf['id']}?t=")
    assert c.get(f"/api/visuales/{'0' * 32}/enlace").status_code == 404
    sin_cookie = _cliente(entorno)
    v = sin_cookie.get(url)
    assert v.status_code == 200 and v.content == b"%PDF-1.4 roto"
    assert (
        sin_cookie.get(url, headers={"range": "bytes=0-3"}).content == b"%PDF"
    )  # el visor pide rangos
    firma = url.split("?t=")[1]
    assert (
        sin_cookie.get(f"/api/visuales/{otro['id']}?t={firma}").status_code == 401
    )  # de otro visual
    retocada = firma[:-1] + ("1" if firma[-1] == "0" else "0")
    assert sin_cookie.get(f"/api/visuales/{pdf['id']}?t={retocada}").status_code == 401
    assert sin_cookie.get(f"/api/visuales/{pdf['id']}").status_code == 401  # sin enlace, nada
    assert sin_cookie.get(f"/api/visuales/{pdf['id']}/enlace?t={firma}").status_code == 401
    for resto in ("paginas", "pagina/1"):
        assert sin_cookie.get(f"/api/visuales/{pdf['id']}/{resto}").status_code == 401
    assert sin_cookie.get("/api/tareas?t=" + firma).status_code == 401  # solo vale para el visual


def test_veredicto_con_comentario_largo_no_se_recorta(entorno: Any) -> None:
    store, runner, *_ = entorno
    sid = runner.new_session("web", "Visual", None, "web-cos")
    meta = _visual(entorno, "a.png", b"\x89PNG-datos")
    c = _cliente(entorno)
    csrf = _login(c)
    largo = "x" * 5000
    r = c.post(
        f"/api/visuales/{meta['id']}/veredicto",
        json={"sesion": sid, "tipo": "ajustar", "comentario": largo},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 200, r.text
    assert store.get("veredictos", meta["id"])["data"]["comentario"] == largo
    assert largo in runner.starts[0][1]


def test_mensaje_con_adjuntos_llega_al_runner(entorno: Any) -> None:
    _store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    meta = _subir(c, csrf, "captura.png", "image/png", b"png").json()
    r = c.post(
        "/api/sesiones",
        json={"scope": "web", "texto": "", "adjuntos": [meta["id"]]},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 200
    assert r.json()["session"]["data"]["title"] == "1 adjunto"  # nunca el nombre: va a GitHub
    (enviado,) = runner.adjuntos
    assert enviado[0]["id"] == meta["id"] and enviado[0]["ruta"].endswith(".png")
    r2 = c.post(
        "/api/sesiones/s1/mensajes",
        json={"texto": "y esta", "adjuntos": [meta["id"]]},
        headers={"x-csrf": csrf},
    )
    assert r2.status_code == 200
    assert len(runner.adjuntos) == 2


def test_mensaje_con_adjunto_desconocido_400(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    for adjuntos in (["f" * 32], "x", ["../x"]):
        r = c.post(
            "/api/sesiones",
            json={"scope": "web", "texto": "hola", "adjuntos": adjuntos},
            headers={"x-csrf": csrf},
        )
        assert r.status_code == 400, adjuntos


def test_hablar_de_tarea_con_adjuntos(entorno: Any) -> None:
    _store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    meta = _subir(c, csrf, "error.txt", "text/plain", b"traza").json()
    r = c.post(
        "/api/sesiones",
        json={"task": "T-1", "texto": "", "adjuntos": [meta["id"]]},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 200
    assert runner.adjuntos[0][0]["nombre"] == "error.txt"
    assert "(solo adjuntos)" in runner.starts[0][1]


def test_historial_lleva_los_adjuntos(entorno: Any) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    c.post("/api/sesiones", json={"scope": "web", "texto": "hola"}, headers={"x-csrf": csrf})
    adj = [{"id": "a" * 32, "nombre": "f.png", "tipo": "image/png", "tamano": 3}]
    store.update("runs", "r1", {"adjuntos": adj, "display": ""}, store.get("runs", "r1")["version"])  # type: ignore[index]
    (m,) = c.get("/api/sesiones/s1/mensajes").json()
    assert m["adjuntos"] == adj
    assert m["texto"] == ""


def test_uso_pide_sesion_y_sondea_si_es_viejo(entorno: Any) -> None:
    from bandeja.uso import registrar

    store, r, auth, cfg, static = entorno
    sondeos: list[int] = []

    def sondeo() -> bool:
        sondeos.append(1)
        return True

    app = crear_app(store, r, auth, cfg, static_dir=static, sondeo_uso=sondeo)
    c = TestClient(app, base_url="https://testserver")
    assert c.get("/api/uso").status_code == 401
    _login(c)
    d = c.get("/api/uso").json()
    assert d["windows"] == {} and d["sondeando"] is True and sondeos == [1]
    semana = {"seven_day": {"utilization": 0.5, "resetsAt": 4102444800}}
    registrar(store, {"unifiedWindows": semana}, "run")
    d = c.get("/api/uso").json()
    assert d["windows"]["seven_day"]["utilization"] == 0.5
    assert d["sondeando"] is False and sondeos == [1]  # dato fresco: no se sondea


def test_uso_sin_sondeo(entorno: Any) -> None:
    c = _cliente(entorno)
    _login(c)
    assert c.get("/api/uso").json()["sondeando"] is False


def test_parar_sesion(entorno: Any) -> None:
    _store, runner, *_ = entorno
    runner.new_session("web", "x", None, "web-cos")
    c = _cliente(entorno)
    csrf = _login(c)
    assert c.post("/api/sesiones/s1/parar").status_code == 403  # sin CSRF no se para nada
    r = c.post("/api/sesiones/s1/parar", headers={"x-csrf": csrf})
    assert (r.status_code, r.json()) == (200, {"parados": 1})
    assert runner.paradas == ["s1"]
    assert c.post("/api/sesiones/nada/parar", headers={"x-csrf": csrf}).status_code == 404


def test_compactar_lanza_compact_en_la_sesion(entorno: Any) -> None:
    store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    c.post("/api/sesiones", json={"scope": "web", "texto": "hola"}, headers={"x-csrf": csrf})
    r = c.post("/api/sesiones/s1/compactar", json={}, headers={"x-csrf": csrf})
    assert r.status_code == 400  # aún no arrancó: nada que compactar
    store.update("sessions", "s1", {"started": True}, store.get("sessions", "s1")["version"])  # type: ignore[index]
    r = c.post("/api/sesiones/s1/compactar", json={}, headers={"x-csrf": csrf})
    assert r.status_code == 200
    assert runner.starts[-1] == ("s1", "/compact")
    assert c.post("/api/sesiones/s1/compactar", json={}).status_code == 403
    assert (
        c.post("/api/sesiones/nada/compactar", json={}, headers={"x-csrf": csrf}).status_code == 404
    )


# --- fijar, ocultar y modelo de una conversación -------------------------------------


def _nueva(c: TestClient, csrf: str, **extra: Any) -> str:
    r = c.post(
        "/api/sesiones",
        json={"scope": "web", "texto": "hola", **extra},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["session"]["id"])


def _patch(c: TestClient, csrf: str, sid: str, cuerpo: dict[str, Any]) -> Any:
    return c.patch(f"/api/sesiones/{sid}", json=cuerpo, headers={"x-csrf": csrf})


def test_renombrar_una_conversacion(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf)
    r = _patch(c, csrf, sid, {"title": "  Plan   de lanzamiento \n"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["title"] == "Plan de lanzamiento"
    assert _patch(c, csrf, sid, {"title": "x" * 500}).json()["data"]["title"] == "x" * 120
    for malo in ("", "   ", 5, None):
        assert _patch(c, csrf, sid, {"title": malo}).status_code == 400
    assert _patch(c, csrf, "nadie", {"title": "a"}).status_code == 404


def test_fijar_y_desfijar_una_conversacion(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf)
    r = _patch(c, csrf, sid, {"pinned": True})
    assert r.status_code == 200
    assert r.json()["data"]["pinnedAt"].endswith("Z")
    r = _patch(c, csrf, sid, {"pinned": False})
    assert "pinnedAt" not in r.json()["data"]


def test_ocultar_quita_la_fijacion_y_fijar_la_muestra(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf)
    _patch(c, csrf, sid, {"pinned": True})
    d = _patch(c, csrf, sid, {"hidden": True}).json()["data"]
    assert d["hiddenAt"] and "pinnedAt" not in d
    d = _patch(c, csrf, sid, {"pinned": True}).json()["data"]
    assert d["pinnedAt"] and "hiddenAt" not in d
    d = _patch(c, csrf, sid, {"hidden": True}).json()["data"]
    d = _patch(c, csrf, sid, {"hidden": False}).json()["data"]
    assert "hiddenAt" not in d and "pinnedAt" not in d


def test_escribir_en_una_oculta_la_devuelve_a_la_lista(entorno: Any) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf)
    _patch(c, csrf, sid, {"hidden": True})
    r = c.post(f"/api/sesiones/{sid}/mensajes", json={"texto": "otra"}, headers={"x-csrf": csrf})
    assert r.status_code == 200
    assert "hiddenAt" not in store.get("sessions", sid)["data"]


def test_hablar_de_una_tarea_oculta_la_devuelve(entorno: Any) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    h = {"x-csrf": csrf}
    sid = c.post("/api/sesiones", json={"texto": "uno", "task": "T-1"}, headers=h).json()
    sid = sid["session"]["id"]
    _patch(c, csrf, sid, {"hidden": True})
    c.post("/api/sesiones", json={"texto": "dos", "task": "T-1"}, headers=h)
    assert "hiddenAt" not in store.get("sessions", sid)["data"]


def test_cambiar_el_modelo_de_una_conversacion(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf)
    assert _patch(c, csrf, sid, {"model": "haiku"}).json()["data"]["model"] == "haiku"
    assert _patch(c, csrf, sid, {"model": "gpt-9"}).status_code == 400
    assert _patch(c, csrf, sid, {"model": 3}).status_code == 400


def test_nueva_conversacion_con_modelo_elegido(entorno: Any) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf, model="sonnet")
    assert store.get("sessions", sid)["data"]["model"] == "sonnet"
    r = c.post(
        "/api/sesiones",
        json={"scope": "web", "texto": "x", "model": "nada"},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 400


def test_patch_valida_campos_csrf_y_existencia(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf)
    assert _patch(c, csrf, sid, {"pinned": "sí"}).status_code == 400
    assert _patch(c, csrf, sid, {"scope": "otro"}).status_code == 400
    assert _patch(c, csrf, sid, {}).status_code == 400
    assert _patch(c, csrf, "nadie", {"pinned": True}).status_code == 404
    assert c.patch(f"/api/sesiones/{sid}", json={"pinned": True}).status_code == 403


def test_modelos_del_chat_y_el_de_cada_empresa(entorno: Any) -> None:
    c = _cliente(entorno)
    _login(c)
    assert c.get("/api/yo").json()["modelos"] == ["opus", "sonnet", "haiku", "fable"]
    (web,) = c.get("/api/scopes").json()
    assert web["modelo"] == "sonnet"  # el tipo «conversación» de Ajustes


def test_el_titulo_de_una_conversacion_local_no_se_pide_a_claude(entorno: Any) -> None:
    """Si se titula con Haiku, el primer mensaje de una conversación local sale a la nube."""
    store, r, auth, cfg, static = entorno
    pedidos: list[str] = []

    class Titulador:
        def lanzar(self, sid: str, texto: str, provisional: str) -> None:
            pedidos.append(texto)

    app = crear_app(
        store,
        r,
        auth,
        cfg,
        static_dir=static,
        usuario="ana",
        titulador=Titulador(),  # type: ignore[arg-type]
    )
    c = TestClient(app, base_url="https://testserver")
    csrf = _login(c)
    _nueva(c, csrf, model="ollama/qwen3:8b", texto="privado")
    _nueva(c, csrf, model="sonnet", texto="publico")
    assert pedidos == ["publico"]


def test_el_modelo_de_una_conversacion_empezada_no_cambia_de_motor(entorno: Any) -> None:
    """Si una conversación empezada con Claude acepta un modelo local (o al revés), la pantalla
    enseña un modelo y contesta otro, o se pierde el historial."""
    store, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf)
    doc = store.get("sessions", sid)
    store.update("sessions", sid, {"started": True}, doc["version"])
    assert _patch(c, csrf, sid, {"model": "ollama/qwen3:8b"}).status_code == 400
    assert _patch(c, csrf, sid, {"model": "opus"}).status_code == 200
    doc = store.get("sessions", sid)
    store.update("sessions", sid, {"motor": "opencode"}, doc["version"])
    assert _patch(c, csrf, sid, {"model": "opus"}).status_code == 400
    assert _patch(c, csrf, sid, {"model": "atomic/qwen3"}).status_code == 200
    assert _patch(c, csrf, sid, {"model": "opencode-go/kimi-k3"}).status_code == 400  # sin clave


def test_conflictos_de_version_agotados_son_409_y_no_rompen_el_mensaje(
    entorno: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, runner, *_ = entorno
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf)
    _patch(c, csrf, sid, {"hidden": True})
    original = store.update

    def siempre_choca(coll: str, doc_id: str, *a: Any, **k: Any) -> Any:
        if coll == "sessions":
            raise VersionConflict(coll, doc_id, 1)
        return original(coll, doc_id, *a, **k)

    monkeypatch.setattr(store, "update", siempre_choca)
    assert _patch(c, csrf, sid, {"pinned": True}).status_code == 409
    r = c.post(f"/api/sesiones/{sid}/mensajes", json={"texto": "x"}, headers={"x-csrf": csrf})
    assert r.status_code == 200  # el run ya va: no mostrarla no tumba la respuesta
    assert len(runner.starts) == 2


# --- lista por último mensaje, buscador y versión de la web ---------------------------


def test_sesiones_por_ultimo_mensaje(entorno: Any) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    _login(c)
    store.set("sessions", "a", {"title": "a", "createdAt": "2026-11-20T09:00:00Z"}, None)
    store.set(
        "sessions",
        "b",
        {"title": "b", "createdAt": "2026-11-01T09:00:00Z", "lastMessageAt": "2026-11-20T12:00Z"},
        None,
    )
    ids = [s["id"] for s in c.get("/api/sesiones").json()]
    assert ids.index("b") < ids.index("a")  # b es más vieja pero tuvo un mensaje después


def test_buscar_sesiones(entorno: Any) -> None:
    store, *_ = entorno
    c = _cliente(entorno)
    _login(c)
    store.set(
        "sessions", "s9", {"title": "Dominio de Mi web", "createdAt": "2026-11-20T09:00Z"}, None
    )
    (r,) = c.get("/api/sesiones/buscar?q=dominio+de+mi").json()
    assert r["id"] == "s9" and r["en"] == "titulo"
    assert c.get("/api/sesiones/buscar?q=").json() == []
    c2 = _cliente(entorno)
    assert c2.get("/api/sesiones/buscar?q=x").status_code == 401


def test_huella_de_la_web_en_el_index_y_en_yo(entorno: Any) -> None:
    *_, static = entorno
    (static / "index.html").write_text('<meta name="bandeja-web" content=""><title>Bandeja</title>')
    c = _cliente(entorno)
    _login(c)
    v = c.get("/api/yo").json()["web"]
    assert f'<meta name="bandeja-web" content="{v}">' in c.get("/").text
    (static / "app.js").write_text("// cambia")
    assert c.get("/api/yo").json()["web"] != v  # un despliegue cambia la huella


def test_huella_de_la_web_incluye_los_ficheros_de_las_extensiones(tmp_path: Path) -> None:
    """Sin esto, desplegar solo `/ext/terminal/terminal.js` no hacía salir el aviso «Recargar»."""
    from bandeja.app import huella_web

    web, ext = tmp_path / "web", tmp_path / "ext"
    web.mkdir()
    ext.mkdir()
    (web / "app.js").write_text("a")
    (ext / "terminal.js").write_text("v1")
    v = huella_web(web, [("terminal", ext)])
    assert v != huella_web(web)
    (ext / "terminal.js").write_text("v2")
    assert huella_web(web, [("terminal", ext)]) != v


def test_yo_dice_que_ficheros_cambiaron_desde_la_web_abierta(entorno: Any) -> None:
    """El aviso «versión nueva» enseña qué cambia: `/api/yo?desde=<huella de la página>` lista los ficheros distintos."""
    *_, static = entorno
    (static / "index.html").write_text('<meta name="bandeja-web" content=""><title>Bandeja</title>')
    (static / "app.js").write_text("// v1")
    (static / "tablero.js").write_text("// t1")
    c = _cliente(entorno)
    _login(c)
    c.get("/")  # la página se abre: el núcleo recuerda esta versión
    v1 = c.get("/api/yo").json()["web"]
    assert c.get(f"/api/yo?desde={v1}").json()["cambios"] == []  # nada cambió
    (static / "tablero.js").write_text("// t2")
    (static / "nuevo.js").write_text("// n")
    r = c.get(f"/api/yo?desde={v1}").json()
    assert r["web"] != v1
    assert r["cambios"] == ["nuevo.js", "tablero.js"]
    assert (
        c.get("/api/yo?desde=desconocida").json()["cambios"] == []
    )  # versión que no recuerda: sin detalle
    assert c.get("/api/yo").json()["cambios"] == []


def test_los_cambios_sobreviven_al_reinicio_del_nucleo(entorno: Any) -> None:
    """Cada despliegue reinicia el núcleo: la página abierta pregunta por una versión que el proceso nuevo no sirvió."""
    *_, static = entorno
    (static / "index.html").write_text('<meta name="bandeja-web" content=""><title>Bandeja</title>')
    (static / "tablero.js").write_text("// t1")
    c = _cliente(entorno)
    _login(c)
    c.get("/")
    v1 = c.get("/api/yo").json()["web"]
    (static / "tablero.js").write_text("// t2")  # el despliegue cambia los ficheros...
    c2 = _cliente(entorno)  # ...y reinicia: otra app, la misma carpeta de datos
    _login(c2)
    r = c2.get(f"/api/yo?desde={v1}").json()
    assert r["web"] != v1
    assert r["cambios"] == ["tablero.js"]


def test_ficheros_cambiados_nuevos_quitados_y_distintos() -> None:
    from bandeja.app import ficheros_cambiados

    antes = {"a.js": "1", "b.js": "1", "c.js": "1"}
    ahora = {"a.js": "1", "b.js": "2", "d.js": "1"}
    assert ficheros_cambiados(antes, ahora) == ["b.js", "c.js", "d.js"]


# --- preguntas con botones ------------------------------------------------------------

PREGUNTA = [
    {
        "question": "¿Qué color?",
        "header": "Color",
        "multiSelect": False,
        "options": [
            {"label": "Azul (Recomendada)", "description": "Confianza"},
            {"label": "Verde", "description": "Crecimiento"},
        ],
    }
]
RESPUESTAS = [{"header": "Color", "elegidas": ["Azul"], "otra": "", "nota": "el de siempre"}]


def _con_pregunta(entorno: Any, scope: str = "web", n: int = 1) -> str:
    """Una conversación cuyo último run acabó con `n` preguntas con botones sin contestar (`q1`…
    `q<n>`), como las deja el runner: la última en `tool` y las anteriores en `tambien`."""
    store, runner, *_ = entorno
    sid = runner.new_session(scope, "Logo de Mi web", None, f"{scope}-cos")
    ids = [f"q{k}" for k in range(1, n + 1)]
    store.set(
        "runs",
        "rQ",
        {
            "session": sid,
            "status": "done",
            "prompt": "elige",
            "createdAt": "2026-11-20T10:00:00Z",
            "endedAt": "2026-11-20T10:01:00Z",
            "steps": [
                {"type": "tool", "id": i, "name": "mcp__bandeja__preguntar", "pregunta": PREGUNTA}
                for i in ids
            ],
        },
        None,
    )
    doc = store.get("sessions", sid)
    store.update(
        "sessions",
        sid,
        {
            "preguntaPendiente": {
                "run": "rQ",
                "tool": ids[-1],
                **({"tambien": ids[:-1]} if n > 1 else {}),
                "at": "2026-11-20T10:01:00Z",
            }
        },
        doc["version"],
    )
    return str(sid)


def test_bandeja_lleva_las_preguntas_de_chat_sin_responder(entorno: Any) -> None:
    sid = _con_pregunta(entorno)
    c = _cliente(entorno)
    _login(c)
    (p,) = c.get("/api/bandeja").json()["preguntas_chat"]
    assert p["id"] == "q1" and p["session"] == sid and p["run"] == "rQ"
    assert p["scope"] == "web" and p["title"] == "Logo de Mi web"
    assert p["since"] == "2026-11-20T10:01:00Z" and p["questions"] == PREGUNTA
    # Cuenta en el contador de su empresa y respeta el filtro de empresa.
    (esc,) = [x for x in c.get("/api/scopes").json() if x["id"] == "web"]
    antes = esc["pendientes"]
    assert antes >= 1
    assert c.get("/api/bandeja?scope=otra").json()["preguntas_chat"] == []


def test_responder_a_la_pregunta_guarda_respondeA_y_la_quita_de_la_bandeja(entorno: Any) -> None:
    store, runner, *_ = entorno
    sid = _con_pregunta(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    cuerpo = {
        "texto": "Respuestas del usuario:\n- Color: Azul — el de siempre",
        "respondeA": "q1",
        "respuestas": RESPUESTAS,
    }
    r = c.post(f"/api/sesiones/{sid}/mensajes", json=cuerpo, headers={"x-csrf": csrf})
    assert r.status_code == 200, r.text
    assert runner.starts[-1] == (sid, cuerpo["texto"])
    run = r.json()["run"]["data"]
    assert run["respondeA"] == "q1" and run["respuestas"] == RESPUESTAS
    # El historial lo conserva (así la tarjeta sale respondida al recargar).
    hist = c.get(f"/api/sesiones/{sid}/mensajes").json()
    resp = next(m for m in hist if m.get("respondeA") == "q1")
    assert resp["respuestas"] == RESPUESTAS and resp["texto"] == cuerpo["texto"]
    assert next(m for m in hist if m["run"] == "rQ")["respondeA"] is None
    # El runner de verdad borra `preguntaPendiente` al recibir el mensaje; aquí lo hace el falso.
    doc = store.get("sessions", sid)
    store.update("sessions", sid, {"preguntaPendiente": {"__delete__": True}}, doc["version"])
    assert c.get("/api/bandeja").json()["preguntas_chat"] == []


def test_responder_dos_veces_a_la_misma_pregunta_es_409(entorno: Any) -> None:
    _, runner, *_ = entorno
    sid = _con_pregunta(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    cuerpo = {"texto": "Azul", "respondeA": "q1"}
    assert (
        c.post(f"/api/sesiones/{sid}/mensajes", json=cuerpo, headers={"x-csrf": csrf}).status_code
        == 200
    )
    r = c.post(f"/api/sesiones/{sid}/mensajes", json=cuerpo, headers={"x-csrf": csrf})
    assert r.status_code == 409 and r.json()["error"] == "respondida"
    assert len(runner.starts) == 1  # el segundo no lanzó nada
    # Otra pregunta distinta de la misma conversación sí se puede contestar.
    cuerpo2 = {"texto": "Verde", "respondeA": "q2"}
    assert (
        c.post(f"/api/sesiones/{sid}/mensajes", json=cuerpo2, headers={"x-csrf": csrf}).status_code
        == 200
    )


def test_un_grupo_de_preguntas_se_contesta_con_un_solo_mensaje(entorno: Any) -> None:
    """`respondeA` con la lista de ids cierra varias preguntas de la conversación a la vez."""
    _, runner, *_ = entorno
    sid = _con_pregunta(entorno, n=3)
    c = _cliente(entorno)
    csrf = _login(c)
    cuerpo = {
        "texto": "Respuestas del usuario:\n- A: x\n- B: y\n- C: z",
        "respondeA": ["q1", "q2", "q3"],
        "respuestas": RESPUESTAS * 3,
    }
    r = c.post(f"/api/sesiones/{sid}/mensajes", json=cuerpo, headers={"x-csrf": csrf})
    assert r.status_code == 200, r.text
    assert len(runner.starts) == 1  # un solo mensaje a la conversación
    run = r.json()["run"]["data"]
    assert (
        run["respondeA"] == "q1"
        and run["tambienRespondeA"] == ["q2", "q3"]
        and len(run["respuestas"]) == 3
    )
    # el historial lo conserva: así las tres tarjetas salen respondidas al recargar
    hist = c.get(f"/api/sesiones/{sid}/mensajes").json()
    resp = next(m for m in hist if m.get("respondeA") == "q1")
    assert resp["tambienRespondeA"] == ["q2", "q3"]
    # ninguna de las tres se puede volver a contestar, ni suelta ni en otro grupo
    for otro in ("q2", ["q3", "q1"]):
        r2 = c.post(
            f"/api/sesiones/{sid}/mensajes",
            json={"texto": "x", "respondeA": otro},
            headers={"x-csrf": csrf},
        )
        assert r2.status_code == 409 and r2.json()["error"] == "respondida"
    assert len(runner.starts) == 1


@pytest.mark.parametrize(
    "responde_a",
    [["q1"], ["q1", "q1"], ["q1", ""], ["q1", 5], [f"q{k}" for k in range(7)], ["q1", "x" * 101]],
)
def test_un_grupo_invalido_es_400(entorno: Any, responde_a: Any) -> None:
    _, runner, *_ = entorno
    sid = _con_pregunta(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post(
        f"/api/sesiones/{sid}/mensajes",
        json={"texto": "x", "respondeA": responde_a},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 400, r.text
    assert runner.starts == []


def test_un_grupo_admite_hasta_seis_respuestas_y_una_pregunta_sola_sigue_con_cuatro(
    entorno: Any,
) -> None:
    _, runner, *_ = entorno
    sid = _con_pregunta(entorno, n=6)
    c = _cliente(entorno)
    csrf = _login(c)
    seis = {"texto": "x", "respondeA": [f"q{k}" for k in range(1, 7)], "respuestas": RESPUESTAS * 6}
    assert (
        c.post(f"/api/sesiones/{sid}/mensajes", json=seis, headers={"x-csrf": csrf}).status_code
        == 200
    )
    cinco_sueltas = {"texto": "x", "respondeA": "qz", "respuestas": RESPUESTAS * 5}
    assert (
        c.post(
            f"/api/sesiones/{sid}/mensajes", json=cinco_sueltas, headers={"x-csrf": csrf}
        ).status_code
        == 400
    )
    assert len(runner.starts) == 1


@pytest.mark.parametrize(
    "extra",
    [
        {"respondeA": ""},
        {"respondeA": 5},
        {"respondeA": "x" * 101},
        {"respondeA": "q1", "respuestas": "Azul"},
        {"respondeA": "q1", "respuestas": [{"header": "C"}]},
        {"respondeA": "q1", "respuestas": [{"header": "C", "elegidas": [3]}]},
        {"respondeA": "q1", "respuestas": [{"header": "C", "elegidas": [], "nota": 3}]},
        {"respondeA": "q1", "respuestas": [{"header": "C", "elegidas": ["a"] * 5}]},
    ],
)
def test_respondeA_o_respuestas_invalidos_son_400(entorno: Any, extra: dict[str, Any]) -> None:
    _, runner, *_ = entorno
    sid = _con_pregunta(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post(
        f"/api/sesiones/{sid}/mensajes", json={"texto": "x", **extra}, headers={"x-csrf": csrf}
    )
    assert r.status_code == 400, r.text
    assert runner.starts == []


def test_mensaje_normal_no_lleva_respondeA(entorno: Any) -> None:
    sid = _con_pregunta(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post(
        f"/api/sesiones/{sid}/mensajes", json={"texto": "otra cosa"}, headers={"x-csrf": csrf}
    )
    assert r.status_code == 200
    assert "respondeA" not in r.json()["run"]["data"]
    hist = c.get(f"/api/sesiones/{sid}/mensajes").json()
    assert all(m["respondeA"] is None for m in hist)


def test_las_opciones_se_recortan_y_el_comentario_no(entorno: Any) -> None:
    sid = _con_pregunta(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    larga = [{"header": "C" * 100, "elegidas": ["a" * 900], "otra": "o" * 5000, "nota": "n" * 5000}]
    r = c.post(
        f"/api/sesiones/{sid}/mensajes",
        json={"texto": "x", "respondeA": "q1", "respuestas": larga},
        headers={"x-csrf": csrf},
    )
    (g,) = r.json()["run"]["data"]["respuestas"]
    assert (len(g["header"]), len(g["elegidas"][0]), len(g["otra"]), len(g["nota"])) == (
        40,
        500,
        5000,
        5000,
    )


def test_editar_tarea_mia(entorno: Any) -> None:
    """El usuario mueve de día y cambia el estado de sus tareas desde la web."""
    store, *_ = entorno
    store.set("scopes", "personal", {"name": "Personal", "type": "personal"}, None)
    store.set("tasks", "P-1", {"title": "Mía", "scope": "personal", "status": "frontier"}, None)
    store.set("tasks", "A-1", {"title": "De un agente", "scope": "web", "owner": "cto"}, None)
    c = _cliente(entorno)
    csrf = _login(c)
    h = {"x-csrf": csrf}
    cambios = {"status": "done", "due": "2026-11-30"}
    assert c.patch("/api/tareas/P-1", json={"if_version": 1, "cambios": cambios}).status_code == 403
    r = c.patch("/api/tareas/P-1", json={"if_version": 1, "cambios": cambios}, headers=h)
    assert r.status_code == 200
    assert r.json()["version"] == 2
    assert store.get("tasks", "P-1")["data"]["status"] == "done"
    r = c.patch("/api/tareas/P-1", json={"if_version": 1, "cambios": cambios}, headers=h)
    assert (r.status_code, r.json()["current"]) == (409, 2)
    r = c.patch("/api/tareas/A-1", json={"if_version": 1, "cambios": cambios}, headers=h)
    assert r.status_code == 403
    r = c.patch("/api/tareas/P-1", json={"if_version": 2, "cambios": {"owner": "x"}}, headers=h)
    assert r.status_code == 400
    r = c.patch("/api/tareas/NO-1", json={"if_version": 1, "cambios": cambios}, headers=h)
    assert r.status_code == 404


def test_escribir_en_una_automatica_la_hace_del_usuario(entorno: Any) -> None:
    # Un mensaje del usuario apunta `usuarioAt`; la lista deja de tratarla como automática.
    store, *_ = entorno
    store.set("sessions", "auto1", {"scope": "web", "title": "Triaje", "auto": True}, None)
    c = _cliente(entorno)
    csrf = _login(c)
    assert "usuarioAt" not in store.get("sessions", "auto1")["data"]
    r = c.post("/api/sesiones/auto1/mensajes", json={"texto": "¿y esto?"}, headers={"x-csrf": csrf})
    assert r.status_code == 200
    d = store.get("sessions", "auto1")["data"]
    assert d["auto"] is True and d["usuarioAt"]


def test_vistas_en_el_nucleo_solo_avanzan(entorno: Any) -> None:
    # Lo visto va en la sesión (`seenAt`), igual en el PC y en el móvil.
    store, *_ = entorno
    store.set("sessions", "v1", {"scope": "web", "title": "x"}, None)
    c = _cliente(entorno)
    csrf = _login(c)
    h = {"x-csrf": csrf}
    r = c.post(
        "/api/sesiones/vistas",
        json={"vistas": {"v1": "2026-11-23T10:00:00Z", "no-existe": "2026-11-23T10:00:00Z"}},
        headers=h,
    )
    assert r.status_code == 200 and r.json() == {"cambiadas": 1}
    assert store.get("sessions", "v1")["data"]["seenAt"] == "2026-11-23T10:00:00Z"
    # Un dispositivo con lo visto de antes no deshace lo que vio otro después.
    r = c.post(
        "/api/sesiones/vistas", json={"vistas": {"v1": "2026-11-23T09:00:00.000Z"}}, headers=h
    )
    assert r.json() == {"cambiadas": 0}
    assert store.get("sessions", "v1")["data"]["seenAt"] == "2026-11-23T10:00:00Z"
    for malo in ({}, {"vistas": {}}, {"vistas": {"v1": "ayer"}}, {"vistas": ["v1"]}):
        assert c.post("/api/sesiones/vistas", json=malo, headers=h).status_code == 400
    assert c.post(
        "/api/sesiones/vistas", json={"vistas": {"v1": "2026-11-23T11:00:00Z"}}
    ).status_code in (401, 403)


class TituladorFalso:
    def __init__(self) -> None:
        self.pedidos: list[tuple[str, str, str]] = []

    def lanzar(self, sid: str, texto: str, provisional: str) -> None:
        self.pedidos.append((sid, texto, provisional))


def test_conversacion_nueva_pide_titulo_y_la_de_una_tarea_no(entorno: Any) -> None:
    """Solo las conversaciones libres piden su título a Haiku; las de una tarea ya
    llevan el de la tarea."""
    store, r, auth, cfg, static = entorno
    titulador = TituladorFalso()
    app = crear_app(store, r, auth, cfg, static_dir=static, titulador=titulador)  # type: ignore[arg-type]
    c = TestClient(app, base_url="https://testserver")
    h = {"x-csrf": _login(c)}
    r1 = c.post("/api/sesiones", json={"scope": "web", "texto": "¿Cómo va la demo?"}, headers=h)
    r2 = c.post("/api/sesiones", json={"texto": "x", "task": "T-1"}, headers=h)
    assert (r1.status_code, r2.status_code) == (200, 200)
    assert titulador.pedidos == [("s1", "¿Cómo va la demo?", "¿Cómo va la demo?")]


def test_la_bandeja_ensena_los_visuales_de_la_pregunta_de_la_tarea(entorno: Any) -> None:
    """`question.visuales` lleva ids del almacén; la Bandeja los devuelve como fichas
    (sin ruta del PC), se saltan los que ya no están y el visual se sirve por /api/visuales."""
    store: Store = entorno[0]
    meta = _visual(entorno, "c8.png", b"\x89PNG-datos", titulo="Galería C8")
    doc = store.get("tasks", "T-1")
    assert doc is not None
    q = {**doc["data"]["question"], "visuales": [meta["id"], "0" * 32]}
    store.update("tasks", "T-1", {"question": q}, doc["version"])
    c = _cliente(entorno)
    _login(c)
    (item,) = c.get("/api/bandeja").json()["preguntas"]
    assert [(v["id"], v["titulo"], v["clase"]) for v in item["visuales"]] == [
        (meta["id"], "Galería C8", "imagen")
    ]
    assert "ruta" not in item["visuales"][0]
    assert c.get(f"/api/visuales/{meta['id']}").status_code == 200


# --- peticiones de permiso -----------------------------------------------------------

REGLA = "Bash(rm /tmp/mi-nucleo/viejo-a.log)"
PETICION = {
    "herramienta": "Bash",
    "regla": REGLA,
    "accion": "Borrar las carpetas viejas de /tmp/mi-nucleo",
    "por_que": "Ocupan 3 GB y ya no las usa nadie.",
    "si_no": "Nada se rompe: se quedan ocupando disco.",
}


def _con_permiso(entorno: Any, peticion: dict[str, str] | None = None, tool: str = "p1") -> str:
    """Una conversación cuyo último run acabó pidiendo un permiso (la tarjeta que guarda `hilo`)."""
    from bandeja import pedir_permiso

    store, runner, *_ = entorno
    sid = runner.new_session("web", "Limpieza", None, "web-cos")
    (q,) = pedir_permiso.pregunta_web(peticion or PETICION)
    store.set(
        "runs",
        f"rP-{sid}",
        {
            "session": sid,
            "status": "done",
            "prompt": "limpia",
            "createdAt": "2026-11-20T10:00:00Z",
            "endedAt": "2026-11-20T10:01:00Z",
            "steps": [
                {"type": "tool", "id": tool, "name": "mcp__bandeja__pedir_permiso", "pregunta": [q]}
            ],
        },
        None,
    )
    doc = store.get("sessions", sid)
    store.update(
        "sessions",
        sid,
        {"preguntaPendiente": {"run": f"rP-{sid}", "tool": tool, "at": "2026-11-20T10:01:00Z"}},
        doc["version"],
    )
    return str(sid)


def _contestar(c: TestClient, csrf: str, sid: str, *elegidas: str, otra: str = "") -> Any:
    cuerpo = {
        "texto": f"Respuestas del usuario:\n- Permiso: {', '.join(elegidas)}",
        "respondeA": "p1",
        "respuestas": [{"header": "Permiso", "elegidas": list(elegidas), "otra": otra}],
    }
    return c.post(f"/api/sesiones/{sid}/mensajes", json=cuerpo, headers={"x-csrf": csrf})


def test_la_peticion_de_permiso_sale_en_la_bandeja_como_pregunta_de_chat(entorno: Any) -> None:
    sid = _con_permiso(entorno)
    c = _cliente(entorno)
    _login(c)
    (p,) = c.get("/api/bandeja").json()["preguntas_chat"]
    assert p["id"] == "p1" and p["session"] == sid and p["title"] == "Limpieza"
    (q,) = p["questions"]
    assert q["header"] == "Permiso" and q["permiso"]["regla"] == REGLA
    assert [o["label"] for o in q["options"]] == ["Sí, esta vez", "Sí, siempre", "No"]
    assert p["calidad"]["ok"] is True  # se entiende sola: la Bandeja no la marca como floja


def test_esta_vez_concede_a_la_sesion_y_reanuda_con_el_mensaje_fijo(entorno: Any) -> None:
    store, runner, *_ = entorno
    sid = _con_permiso(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    r = _contestar(c, csrf, sid, "Sí, esta vez")
    assert r.status_code == 200, r.text
    assert runner.starts[-1] == (
        sid,
        f"Permiso concedido para {REGLA} (esta vez): sigue con lo que estabas haciendo.",
    )
    assert runner.origenes[-1] == "permiso"  # no entra en el `claude` en marcha (reglas viejas)
    assert runner.displays[-1] is not None and "Sí, esta vez" in runner.displays[-1]
    doc = store.get("sessions", sid)
    assert doc is not None
    assert [x["regla"] for x in doc["data"]["permisosConcedidos"]] == [REGLA]
    assert store.get("config", "permisos") is None  # no es «siempre»
    run = r.json()["run"]["data"]
    assert run["respondeA"] == "p1" and run["respuestas"][0]["elegidas"] == ["Sí, esta vez"]


def test_siempre_la_guarda_para_todas_y_se_lista_y_se_quita(entorno: Any) -> None:
    store, runner, *_ = entorno
    sid = _con_permiso(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    assert c.get("/api/permisos").json() == {"siempre": []}
    r = _contestar(c, csrf, sid, "Sí, siempre")
    assert r.status_code == 200, r.text
    assert runner.starts[-1][1].endswith("(siempre): sigue con lo que estabas haciendo.")
    (x,) = c.get("/api/permisos").json()["siempre"]
    assert x["regla"] == REGLA and x["sesion"] == sid and x["titulo"] == "Limpieza" and x["at"]
    from bandeja import pedir_permiso

    assert REGLA in pedir_permiso.concedidas(store, "otra-sesion")
    # quitar: protegido como las demás escrituras
    assert c.post("/api/permisos/quitar", json={"regla": REGLA}).status_code == 403  # sin CSRF
    cabeceras = {"x-csrf": csrf}
    assert (
        c.post("/api/permisos/quitar", json={"regla": "no existe"}, headers=cabeceras).status_code
        == 404
    )
    assert c.post("/api/permisos/quitar", json={}, headers=cabeceras).status_code == 400
    r = c.post("/api/permisos/quitar", json={"regla": REGLA}, headers=cabeceras)
    assert r.status_code == 200 and r.json() == {"siempre": []}
    assert pedir_permiso.concedidas(store, "otra-sesion") == []


def test_la_gestion_de_permisos_pide_sesion(entorno: Any) -> None:
    c = _cliente(entorno)
    assert c.get("/api/permisos").status_code == 401
    assert c.post("/api/permisos/quitar", json={"regla": REGLA}).status_code == 401


@pytest.mark.parametrize(
    ("elegidas", "otra"),
    [
        (("No",), ""),
        (("Que decida el equipo",), ""),
        ((), "mejor hazlo a mano"),
    ],
)
def test_no_concede_nada_y_se_lo_dice_a_la_sesion(
    entorno: Any, elegidas: tuple[str, ...], otra: str
) -> None:
    store, runner, *_ = entorno
    sid = _con_permiso(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    r = _contestar(c, csrf, sid, *elegidas, otra=otra)
    assert r.status_code == 200, r.text
    texto = runner.starts[-1][1]
    assert texto.startswith(f"Permiso denegado para {REGLA}: busca otra vía o deja la tarea")
    assert ("mejor hazlo a mano" in texto) == bool(otra)
    doc = store.get("sessions", sid)
    assert doc is not None and "permisosConcedidos" not in doc["data"]
    assert store.get("config", "permisos") is None


def test_una_peticion_con_regla_sin_acotar_en_el_store_no_se_concede(entorno: Any) -> None:
    """La regla sale del paso guardado, pero se revalida: nada sin acotar ni cubierto por una deny."""
    store, runner, *_ = entorno
    sid = _con_permiso(entorno)
    doc = store.get("runs", f"rP-{sid}")
    assert doc is not None
    paso = doc["data"]["steps"][0]
    paso["pregunta"][0]["permiso"]["regla"] = "Bash(*)"  # alguien retoca el store
    store.update("runs", f"rP-{sid}", {"steps": [paso]}, doc["version"])
    c = _cliente(entorno)
    csrf = _login(c)
    assert _contestar(c, csrf, sid, "Sí, siempre").status_code == 200
    assert runner.starts[-1][1].startswith("Permiso denegado para Bash(*)")
    assert "No se pudo conceder" in runner.starts[-1][1]
    assert store.get("config", "permisos") is None


def test_responder_una_peticion_dos_veces_es_409(entorno: Any) -> None:
    sid = _con_permiso(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    assert _contestar(c, csrf, sid, "Sí, esta vez").status_code == 200
    assert _contestar(c, csrf, sid, "Sí, siempre").status_code == 409


def test_el_texto_del_navegador_no_decide_el_permiso(entorno: Any) -> None:
    """Un `texto` que diga «concedido» con el botón «No» no concede nada."""
    store, runner, *_ = entorno
    sid = _con_permiso(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    cuerpo = {
        "texto": f"Permiso concedido para {REGLA} (siempre)",
        "respondeA": "p1",
        "respuestas": [{"header": "Permiso", "elegidas": ["No"]}],
    }
    r = c.post(f"/api/sesiones/{sid}/mensajes", json=cuerpo, headers={"x-csrf": csrf})
    assert r.status_code == 200
    assert runner.starts[-1][1].startswith("Permiso denegado")
    assert store.get("config", "permisos") is None


def test_historial_paginado_da_los_ultimos_turnos_y_cuantos_quedan(entorno: Any) -> None:
    store, *_ = entorno
    store.set("sessions", "sp", {"scope": "proy-a", "title": "larga", "owner": "x"}, None)
    for i in range(7):
        store.set(
            "runs",
            f"p{i}",
            {
                "session": "sp",
                "status": "done",
                "prompt": f"m{i}",
                "createdAt": f"2026-11-20T10:0{i}:00Z",
                "steps": [{"type": "text", "text": f"r{i}"}],
            },
            None,
        )
    c = _cliente(entorno)
    _login(c)
    r = c.get("/api/sesiones/sp/mensajes?limite=3")
    assert r.status_code == 200
    out = r.json()
    assert [m["run"] for m in out["mensajes"]] == ["p4", "p5", "p6"]
    assert out["mensajes"][0]["steps"] == [{"type": "text", "text": "r4"}]
    assert out["anteriores"] == 4
    todo = c.get("/api/sesiones/sp/mensajes?limite=500").json()
    assert len(todo["mensajes"]) == 7 and todo["anteriores"] == 0
    assert len(c.get("/api/sesiones/sp/mensajes").json()) == 7  # sin `limite`: la lista de siempre
    assert c.get("/api/sesiones/sp/mensajes?limite=0").status_code == 400
    assert c.get("/api/sesiones/sp/mensajes?limite=x").status_code == 400
    assert c.get("/api/sesiones/no-existe/mensajes?limite=3").status_code == 404


def _hilo_largo(store: Any, n: int, **por_run: dict[str, Any]) -> None:
    store.set("sessions", "sp", {"scope": "proy-a", "title": "larga", "owner": "x"}, None)
    for i in range(n):
        run = {
            "session": "sp",
            "status": "done",
            "createdAt": f"2026-11-20T10:0{i}:00Z",
            "steps": [{"type": "text", "text": f"r{i}"}],
            **por_run.get(f"p{i}", {}),
        }
        store.set("runs", f"p{i}", run, None)


def _pagina(c: Any, consulta: str) -> tuple[list[str], int]:
    out = c.get(f"/api/sesiones/sp/mensajes?{consulta}").json()
    return [m["run"] for m in out["mensajes"]], out["anteriores"]


def test_historial_antes_y_desde_un_turno(entorno: Any) -> None:
    _hilo_largo(entorno[0], 7)
    c = _cliente(entorno)
    _login(c)
    assert _pagina(c, "limite=3&antes=p4") == (["p1", "p2", "p3"], 1)
    assert _pagina(c, "limite=3&antes=p1") == (["p0"], 0)
    assert _pagina(c, "limite=3&antes=p0") == ([], 0)
    assert _pagina(c, "desde=p5") == (["p5", "p6"], 5)
    for consulta in ("limite=3&antes=nada", "desde=nada"):
        assert c.get(f"/api/sesiones/sp/mensajes?{consulta}").status_code == 404


def test_historial_con_turnos_del_mismo_instante_no_los_repite_ni_invierte(entorno: Any) -> None:
    igual = {"createdAt": "2026-11-20T10:03:00Z"}
    _hilo_largo(entorno[0], 6, p2=igual, p3=igual, p4=igual)
    c = _cliente(entorno)
    _login(c)
    assert _pagina(c, "limite=3") == (["p3", "p4", "p5"], 3)
    assert _pagina(c, "limite=3&antes=p3") == (["p0", "p1", "p2"], 0)


def test_historial_corta_la_pagina_por_peso_pero_siempre_da_un_turno(entorno: Any) -> None:
    pesado = {"steps": [{"type": "text", "text": "x" * 500_000}]}
    _hilo_largo(entorno[0], 7, p5=pesado, p3=pesado)
    c = _cliente(entorno)
    _login(c)
    assert _pagina(c, "limite=6") == (["p5", "p6"], 5)
    assert _pagina(c, "limite=6&antes=p4") == (["p3"], 3)


def test_historial_incluye_el_turno_sin_acabar_aunque_no_quepa(entorno: Any) -> None:
    _hilo_largo(entorno[0], 7, p2={"status": "running"})
    c = _cliente(entorno)
    _login(c)
    assert _pagina(c, "limite=2") == (["p2", "p3", "p4", "p5", "p6"], 2)
    assert _pagina(c, "limite=1&antes=p2") == (["p1"], 1)


# --- acciones reenviadas por la cola del móvil: `X-Cid` (idempotencia) ----------------------------


def test_reenviar_una_respuesta_con_el_mismo_cid_da_la_misma_respuesta_y_no_repite(
    entorno: Any,
) -> None:
    """El PC contestó pero la respuesta se perdió (reinicio de ~6 s): sin esto el reintento daba 409
    «la tarea cambió» y la respuesta del usuario parecía perdida, aunque ya estaba aplicada."""
    store, runner, *_ = entorno
    c = _cliente(entorno)
    h = {"x-csrf": _login(c), "x-cid": "accion-0001-abcdef"}
    cuerpo = {"if_version": 1, "option": 0}
    primera = c.post("/api/tareas/T-1/responder", json=cuerpo, headers=h)
    assert primera.status_code == 200
    segunda = c.post("/api/tareas/T-1/responder", json=cuerpo, headers=h)
    assert segunda.status_code == 200 and segunda.json() == primera.json()
    assert len(runner.starts) == 1  # no lanzó un segundo run
    assert store.get("tasks", "T-1")["version"] == 2  # ni subió la versión otra vez
    # Sin cid, el mismo reenvío sigue siendo un conflicto de versión (el comportamiento de siempre).
    sin = c.post("/api/tareas/T-1/responder", json=cuerpo, headers={"x-csrf": h["x-csrf"]})
    assert sin.status_code == 409


def test_un_cid_distinto_es_otra_accion_y_un_cid_de_otra_ruta_se_rechaza(entorno: Any) -> None:
    c = _cliente(entorno)
    csrf = _login(c)
    ok = c.post(
        "/api/tareas/T-2/algun-dia",
        json={"if_version": 1},
        headers={"x-csrf": csrf, "x-cid": "accion-0002-abcdef"},
    )
    assert ok.status_code == 200
    # El mismo cid en otra ruta no puede leer la respuesta de la primera.
    raro = c.post(
        "/api/tareas/T-1/posponer",
        json={"if_version": 1, "hasta": "2099-01-01T09:00:00Z"},
        headers={"x-csrf": csrf, "x-cid": "accion-0002-abcdef"},
    )
    assert raro.status_code == 400
    # Un cid malformado es un 400, no se ignora en silencio.
    for malo in ("x", "a b c d e f g h", "a" * 65):
        r = c.post(
            "/api/tareas/T-1/algun-dia",
            json={"if_version": 1},
            headers={"x-csrf": csrf, "x-cid": malo},
        )
        assert r.status_code == 400, malo


def test_un_fallo_con_cid_no_se_guarda_y_el_reintento_vuelve_a_intentarlo(entorno: Any) -> None:
    """Solo se repite la respuesta de lo que salió bien: un 409 o un 400 se vuelve a evaluar."""
    c = _cliente(entorno)
    csrf = _login(c)
    h = {"x-csrf": csrf, "x-cid": "accion-0003-abcdef"}
    assert c.post("/api/tareas/T-1/responder", json={"if_version": 1}, headers=h).status_code == 400
    ok = c.post("/api/tareas/T-1/responder", json={"if_version": 1, "option": 0}, headers=h)
    assert ok.status_code == 200


def test_dos_envios_a_la_vez_con_el_mismo_cid_solo_ejecutan_una_vez(entorno: Any) -> None:
    """La cola reintenta mientras el primer intento aún corre (el cliente cortó por tiempo)."""
    import asyncio

    import httpx

    store, runner, auth, cfg, static = entorno
    app = crear_app(store, runner, auth, cfg, static_dir=static, usuario="ana")

    async def guion() -> list[int]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://testserver"
        ) as c:
            r = await c.post("/login", json={"usuario": "ana", "password": PASS})
            h = {"x-csrf": r.json()["csrf"], "x-cid": "accion-0004-abcdef"}
            cuerpo = {"if_version": 1, "option": 0}
            rs = await asyncio.gather(
                *(c.post("/api/tareas/T-1/responder", json=cuerpo, headers=h) for _ in range(4))
            )
            return [x.status_code for x in rs]

    assert asyncio.run(guion()) == [200, 200, 200, 200]
    assert len(runner.starts) == 1


def test_reenviar_la_respuesta_a_una_pregunta_con_cid_no_da_409(entorno: Any) -> None:
    """`responderPregunta`, «Reintentar» y «Reanudar» pasan ahora por la cola con su `cid`: el reenvío
    de una respuesta que el PC ya aplicó devuelve el mismo run, no «esa pregunta ya tiene respuesta»."""
    _, runner, *_ = entorno
    sid = _con_pregunta(entorno)
    c = _cliente(entorno)
    csrf = _login(c)
    cuerpo = {
        "texto": "Azul",
        "respondeA": "q1",
        "respuestas": RESPUESTAS,
        "cid": "resp-0001-abcdef",
    }
    a = c.post(f"/api/sesiones/{sid}/mensajes", json=cuerpo, headers={"x-csrf": csrf})
    b = c.post(f"/api/sesiones/{sid}/mensajes", json=cuerpo, headers={"x-csrf": csrf})
    assert a.status_code == 200 and b.status_code == 200
    assert a.json()["run"]["id"] == b.json()["run"]["id"]
    assert len(runner.starts) == 1


def test_el_mismo_cid_con_otro_cuerpo_no_devuelve_la_respuesta_vieja(entorno: Any) -> None:
    """Un cid reutilizado con un cuerpo distinto es otra acción: se rechaza, no se pierde en silencio."""
    c = _cliente(entorno)
    h = {"x-csrf": _login(c), "x-cid": "accion-0009-abcdef"}
    ok = c.post("/api/tareas/T-2/algun-dia", json={"if_version": 1}, headers=h)
    assert ok.status_code == 200
    otro = c.post("/api/tareas/T-2/algun-dia", json={"if_version": 2}, headers=h)
    assert otro.status_code == 400
    # El mismo cuerpo exacto sí devuelve lo de la primera vez.
    igual = c.post("/api/tareas/T-2/algun-dia", json={"if_version": 1}, headers=h)
    assert igual.status_code == 200 and igual.json() == ok.json()


def test_dos_tarjetas_pendientes_de_una_conversacion_salen_como_dos_cartas_sueltas(
    entorno: Any,
) -> None:
    """Cada llamada a `preguntar` sin contestar es una carta de `preguntas_chat`, en orden."""
    sid = _con_pregunta(entorno, n=2)
    c = _cliente(entorno)
    _login(c)
    cartas = c.get("/api/bandeja").json()["preguntas_chat"]
    assert [p["id"] for p in cartas] == ["q1", "q2"]
    assert {p["session"] for p in cartas} == {sid} and {p["run"] for p in cartas} == {"rQ"}
    assert [p["key"] for p in cartas] == ["c:q1", "c:q2"]


def test_un_grupo_con_una_pregunta_de_otra_conversacion_es_400(entorno: Any) -> None:
    _, runner, *_ = entorno
    sid = _con_pregunta(entorno, n=2)
    c = _cliente(entorno)
    csrf = _login(c)
    r = c.post(
        f"/api/sesiones/{sid}/mensajes",
        json={"texto": "x", "respondeA": ["q1", "ajena"], "respuestas": RESPUESTAS * 2},
        headers={"x-csrf": csrf},
    )
    assert r.status_code == 400 and runner.starts == []


def test_el_espacio_se_guarda_al_abrir_el_chat_y_solo_se_puede_quitar(entorno: Any) -> None:
    store = entorno[0]
    c = _cliente(entorno)
    h = {"x-csrf": _login(c)}
    assert (
        c.post("/api/sesiones", json={"texto": "a", "espacio": "../x"}, headers=h).status_code
        == 400
    )
    sid = _nueva(c, h["x-csrf"], espacio="mi-negocio")
    assert store.get("sessions", sid)["data"]["espacio"] == "mi-negocio"
    ruta = f"/api/sesiones/{sid}"
    assert c.patch(ruta, json={"espacio": "otro"}, headers=h).status_code == 400
    assert c.patch(ruta, json={"espacio": None}, headers=h).status_code == 200
    assert "espacio" not in store.get("sessions", sid)["data"]


def test_el_esfuerzo_se_guarda_por_modelo_y_no_admite_inventos(entorno: Any) -> None:
    """Si poner el de un modelo borrara el de otro, o entrara un nivel que el CLI no conoce, el
    mensaje siguiente saldría con otro esfuerzo del que se ve, o fallaría."""
    c = _cliente(entorno)
    csrf = _login(c)
    sid = _nueva(c, csrf, effort={"opus": "high"})
    assert _patch(c, csrf, sid, {"effort": {"sonnet": "low"}}).status_code == 200
    r = _patch(c, csrf, sid, {"model": "opus", "effort": {"sonnet": None}})
    assert r.json()["data"]["esfuerzo"] == {"opus": "high"}
    for mal in ({"opus": "none"}, {"opus": "--x"}, {"nadie": "low"}, {}, "high"):
        assert _patch(c, csrf, sid, {"effort": mal}).status_code == 400, mal


def test_cerrar_desde_la_web_con_el_pr_abierto_se_rechaza(
    entorno: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = entorno[0]
    store.set("tasks", "P-1", {"status": "frontier", "owner": "yo", "scope": "x"}, None)
    motivo = "P-1: el PR #7 sigue sin fusionar"
    monkeypatch.setattr(git_tareas, "motivo_no_cerrar", lambda *a: motivo)
    c = _cliente(entorno)
    h = {"x-csrf": _login(c)}
    cuerpo = {"if_version": 1, "cambios": {"status": "done"}}
    r = c.patch("/api/tareas/P-1", json=cuerpo, headers=h)
    assert r.status_code == 400 and motivo in r.text
    assert store.get("tasks", "P-1")["data"]["status"] == "frontier"


def test_con_cookie_propia_las_demas_cookies_tampoco_se_comparten() -> None:
    """Dos apps en 127.0.0.1 comparten las cookies: con la de serie no cambian (nadie pierde nada
    al actualizar) y con una propia ninguna coincide."""
    propia = Config(cookie="bandeja_sesion_abc")
    for base in ("bandeja_dispositivo", "bandeja_cuenta"):
        assert nombre_cookie(Config(), base) == base
        assert nombre_cookie(propia, base) == f"{base}_bandeja_sesion_abc"
