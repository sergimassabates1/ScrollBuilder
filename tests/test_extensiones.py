"""El punto de extensión: cargar, registrar y que cada pieza llegue a donde debe."""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient

from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import (
    ErrorHttp,
    Extension,
    Nucleo,
    Proveedor,
    Registro,
    Vista,
    cargar,
    registro_de,
)
from bandeja.runner import Runner, argv_claude
from bandeja.store import Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
PASS = "una-contraseña-larga"


# --- cargar por «modulo:objeto» -------------------------------------------------------------------


def test_cargar_un_objeto() -> None:
    ext = cargar("ext_de_prueba:cerrada", Config())
    assert isinstance(ext, Extension) and ext.nombre == "cerrada"


def test_cargar_una_fabrica_le_pasa_la_config() -> None:
    cfg = Config.model_validate({"ext": {"fabricada": {"regla": "hola"}}})
    ext = cargar("ext_de_prueba:fabrica", cfg)
    assert ext.nombre == "fabricada" and list(ext.reglas) == ["hola"]


@pytest.mark.parametrize("ref", ["sin_dos_puntos", ":objeto", "modulo:", ""])
def test_referencia_mal_escrita(ref: str) -> None:
    with pytest.raises(ValueError, match="modulo:objeto"):
        cargar(ref, Config())


def test_modulo_u_objeto_inexistente() -> None:
    with pytest.raises(ImportError):
        cargar("no_existe_este_modulo:x", Config())
    with pytest.raises(AttributeError):
        cargar("ext_de_prueba:no_existe", Config())


def test_lo_que_no_es_una_extension_se_rechaza() -> None:
    with pytest.raises(TypeError, match="no es una Extension"):
        cargar("ext_de_prueba:no_es_extension", Config())


def test_registro_de_carga_las_de_la_config_y_las_extra() -> None:
    cfg = Config(extensiones=["ext_de_prueba:cerrada", "ext_de_prueba:fabrica"])
    registro = registro_de(cfg, [Extension(nombre="a-mano")])
    assert [e.nombre for e in registro.extensiones] == ["cerrada", "fabricada", "a-mano"]


def test_una_extension_repetida_falla() -> None:
    cfg = Config(extensiones=["ext_de_prueba:cerrada", "ext_de_prueba:cerrada"])
    with pytest.raises(ValueError, match="repetida"):
        registro_de(cfg)


# --- ids inválidos o repetidos --------------------------------------------------------------------


@pytest.mark.parametrize("nombre", ["", "Mayus", "con espacio", "con.punto", "ñandú", "a/b"])
def test_nombre_de_extension_invalido(nombre: str) -> None:
    with pytest.raises(ValueError, match="id inválido"):
        Extension(nombre=nombre)


@pytest.mark.parametrize("id_", ["", "Mayus", "con espacio", "a/b"])
def test_id_de_vista_invalido(id_: str) -> None:
    with pytest.raises(ValueError, match="id inválido"):
        Vista(id=id_, nombre="X", script="x.js")


def test_grupo_de_vista_invalido() -> None:
    with pytest.raises(ValueError, match="grupo"):
        Vista(id="v", nombre="V", script="v.js", grupo="otro")


def test_una_extension_con_vistas_necesita_estaticos() -> None:
    with pytest.raises(ValueError, match="estaticos"):
        Extension(nombre="e", vistas=[Vista(id="v", nombre="V", script="v.js")])


def _con_vista(nombre: str, id_: str, tmp_path: Path) -> Extension:
    return Extension(
        nombre=nombre, vistas=[Vista(id=id_, nombre=id_, script="x.js")], estaticos=tmp_path
    )


def test_vista_repetida_entre_extensiones(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="vista repetida"):
        Registro([_con_vista("a", "panel", tmp_path), _con_vista("b", "panel", tmp_path)])


@pytest.mark.parametrize("id_", ["bandeja", "chat", "ajustes", "todas", "directo"])
def test_una_vista_no_puede_quitarle_el_id_a_las_del_nucleo(id_: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="vista repetida"):
        Registro([_con_vista("a", id_, tmp_path)])


def _con_proveedor(nombre: str, capacidad: str, id_: str, **kw: Any) -> Extension:
    return Extension(
        nombre=nombre,
        proveedores=[Proveedor(id=id_, nombre=id_, capacidad=capacidad, crear=lambda c: c, **kw)],
    )


def test_proveedor_repetido_en_la_misma_capacidad() -> None:
    with pytest.raises(ValueError, match="proveedor repetido"):
        Registro([_con_proveedor("a", "voz", "p"), _con_proveedor("b", "voz", "p")])


def test_el_mismo_id_en_otra_capacidad_vale() -> None:
    Registro([_con_proveedor("a", "voz", "p"), _con_proveedor("b", "imagen", "p")])


# --- proveedores por capacidad ---------------------------------------------------------------------


def test_proveedores_por_capacidad_con_el_recomendado_primero() -> None:
    registro = Registro(
        [
            _con_proveedor("a", "voz", "normal"),
            _con_proveedor("b", "voz", "mejor", recomendado=True),
            _con_proveedor("c", "imagen", "otra-cosa"),
            _con_proveedor("d", "voz", "tercero"),
        ]
    )
    assert [p.id for p in registro.proveedores("voz")] == ["mejor", "normal", "tercero"]
    assert [p.id for p in registro.proveedores("imagen")] == ["otra-cosa"]
    assert registro.proveedores("nada") == []


def test_proveedor_por_id_y_desconocido() -> None:
    registro = Registro([_con_proveedor("a", "voz", "p")])
    assert registro.proveedor("voz", "p").nombre == "p"
    with pytest.raises(KeyError, match="voz/q"):
        registro.proveedor("voz", "q")


def test_el_nucleo_anade_sus_proveedores_y_no_repite() -> None:
    registro = Registro()
    p = Proveedor(id="local", nombre="Local", capacidad="voz", crear=lambda c: c)
    registro.anadir_proveedor(p)
    assert registro.proveedores("voz") == [p]
    with pytest.raises(ValueError, match="repetido"):
        registro.anadir_proveedor(p)


def test_el_proveedor_crea_con_su_configuracion_y_dice_si_esta_disponible() -> None:
    p = Proveedor(
        id="p",
        nombre="P",
        capacidad="voz",
        crear=lambda conf: ("creado", dict(conf)),
        disponible=lambda: False,
    )
    assert p.crear({"modelo": "x"}) == ("creado", {"modelo": "x"})
    assert p.disponible() is False
    assert Proveedor(id="q", nombre="Q", capacidad="voz", crear=lambda c: c).disponible()


# --- agregados del registro -------------------------------------------------------------------------


def test_el_registro_junta_lo_de_cada_extension() -> None:
    registro = Registro(
        [
            Extension(
                nombre="a",
                colecciones=["x", "y"],
                reglas=["regla A"],
                privadas=["x"],
                protegidos=[("y", "doc")],
                prompt_tarea="Nota A.",
            ),
            Extension(
                nombre="b",
                colecciones=["y", "z"],
                reglas=["regla B"],
                privadas=["z"],
                prompt_tarea="Nota B.",
            ),
        ]
    )
    assert registro.colecciones() == ("x", "y", "z")
    assert registro.reglas() == ["regla A", "regla B"]
    assert registro.privadas() == {"x", "z"}
    assert registro.protegidos() == {("y", "doc")}
    assert registro.prompt_tarea() == "Nota A. Nota B."


def test_registro_vacio() -> None:
    registro = Registro()
    assert registro.colecciones() == () and registro.reglas() == []
    assert registro.privadas() == set() and registro.protegidos() == set()
    assert registro.prompt_tarea() == "" and registro.vistas() == []
    assert registro.entorno_run({}) == {} and registro.trabajos() == []


# --- la app con una extensión: rutas protegidas, errores, vistas, estáticos -------------------------


@pytest.fixture
def estaticos(tmp_path: Path) -> Path:
    d = tmp_path / "estaticos"
    d.mkdir()
    (d / "panel.js").write_text("BandejaExt.vista('panel', {});", encoding="utf-8")
    (d / "panel.css").write_text(".panel {}", encoding="utf-8")
    return d


def _extension(estaticos: Path, **kw: Any) -> Extension:
    async def leer(request: Request) -> Response:
        return JSONResponse({"hola": "mundo"})

    async def escribir(request: Request) -> Response:
        return JSONResponse({"escrito": True})

    async def falla(request: Request) -> Response:
        raise ErrorHttp(418, {"error": "tetera", "detalle": "soy una tetera"})

    def rutas(nucleo: Nucleo) -> list[Route]:
        assert nucleo.protegido is not None and nucleo.leer_json is not None
        p = nucleo.protegido
        return [
            Route("/api/mi-ext/leer", p(False)(leer)),
            Route("/api/mi-ext/escribir", p(True)(escribir), methods=["POST"]),
            Route("/api/mi-ext/falla", p(False)(falla)),
            Route("/api/mi-ext/sin-proteger", leer),
        ]

    base: dict[str, Any] = {
        "nombre": "mi-ext",
        "rutas": rutas,
        "vistas": [Vista(id="panel", nombre="Panel", script="panel.js", css=("panel.css",))],
        "estaticos": estaticos,
        "colecciones": ["mis-cosas"],
    }
    base.update(kw)
    return Extension(**base)


class RunnerFalso:
    def new_session(self, *a: Any, **k: Any) -> str:
        return "s1"


def _cliente(tmp_path: Path, *extensiones: Extension) -> tuple[TestClient, Store]:
    store = Store(tmp_path / "t.db")
    auth_path = tmp_path / "auth.json"
    crear_usuario(auth_path, "ana", PASS)
    cfg = Config(hosts=["testserver"], data_dir=tmp_path)
    web = tmp_path / "web"
    web.mkdir(exist_ok=True)
    (web / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    app = crear_app(
        store,
        RunnerFalso(),  # type: ignore[arg-type]
        Auth(auth_path),
        cfg,
        static_dir=web,
        usuario="ana",
        registro=Registro(list(extensiones)),
    )
    return TestClient(app, base_url="https://testserver"), store


def _login(c: TestClient) -> str:
    r = c.post("/login", json={"usuario": "ana", "password": PASS})
    assert r.status_code == 200
    return str(r.json()["csrf"])


def test_la_ruta_de_una_extension_pide_sesion(tmp_path: Path, estaticos: Path) -> None:
    c, _ = _cliente(tmp_path, _extension(estaticos))
    assert c.get("/api/mi-ext/leer").status_code == 401  # sin cookie
    assert c.post("/api/mi-ext/escribir", json={}).status_code == 401
    _login(c)
    r = c.get("/api/mi-ext/leer")
    assert r.status_code == 200 and r.json() == {"hola": "mundo"}


def test_la_escritura_de_una_extension_pide_csrf(tmp_path: Path, estaticos: Path) -> None:
    c, _ = _cliente(tmp_path, _extension(estaticos))
    csrf = _login(c)
    assert c.post("/api/mi-ext/escribir", json={}).status_code == 403  # sin token
    assert c.post("/api/mi-ext/escribir", json={}, headers={"x-csrf": "otro"}).status_code == 403
    r = c.post("/api/mi-ext/escribir", json={}, headers={"x-csrf": csrf})
    assert r.status_code == 200 and r.json() == {"escrito": True}


def test_error_http_de_una_ruta_devuelve_su_codigo_y_su_cuerpo(
    tmp_path: Path, estaticos: Path
) -> None:
    c, _ = _cliente(tmp_path, _extension(estaticos))
    _login(c)
    r = c.get("/api/mi-ext/falla")
    assert r.status_code == 418
    assert r.json() == {"error": "tetera", "detalle": "soy una tetera"}


def test_error_http_lleva_el_mensaje_en_la_excepcion() -> None:
    e = ErrorHttp(409, {"detalle": "choque"})
    assert (e.status, e.cuerpo, str(e)) == (409, {"detalle": "choque"}, "choque")
    assert ErrorHttp(500, {"error": "x"}).status == 500


def test_las_vistas_de_la_extension_salen_en_api_yo(tmp_path: Path, estaticos: Path) -> None:
    c, _ = _cliente(tmp_path, _extension(estaticos))
    assert c.get("/api/yo").status_code == 401
    _login(c)
    (vista,) = c.get("/api/yo").json()["vistas"]
    # `?v=` con la huella de los ficheros: un despliegue cambia la URL (un proxy puede cachear horas).
    v = vista["script"].partition("?v=")[2]
    assert len(v) == 12
    assert vista == {
        "id": "panel",
        "nombre": "Panel",
        "script": f"/ext/mi-ext/panel.js?v={v}",
        "css": [f"/ext/mi-ext/panel.css?v={v}"],
        "grupo": "principal",
        "icono": None,
        "extension": "mi-ext",
    }


def test_una_vista_con_despues_lo_dice_en_api_yo(tmp_path: Path, estaticos: Path) -> None:
    ext = Extension(
        nombre="mi-ext",
        vistas=[Vista(id="mazo", nombre="Mazo", script="panel.js", despues="bandeja")],
        estaticos=estaticos,
    )
    c, _ = _cliente(tmp_path, ext)
    _login(c)
    (vista,) = c.get("/api/yo").json()["vistas"]
    assert vista["despues"] == "bandeja"
    with pytest.raises(ValueError, match="despues"):
        Vista(id="mazo", nombre="Mazo", script="panel.js", despues="Mala Id")


def test_sin_extensiones_api_yo_no_trae_vistas(tmp_path: Path) -> None:
    c, _ = _cliente(tmp_path)
    _login(c)
    assert c.get("/api/yo").json()["vistas"] == []


def test_los_estaticos_de_la_extension_se_sirven_en_ext_nombre(
    tmp_path: Path, estaticos: Path
) -> None:
    c, _ = _cliente(tmp_path, _extension(estaticos))
    r = c.get("/ext/mi-ext/panel.js")
    assert r.status_code == 200 and "BandejaExt.vista" in r.text
    assert r.headers["cache-control"] == "no-cache"  # la web revalida siempre
    assert c.get("/ext/mi-ext/panel.css").status_code == 200
    assert c.get("/ext/mi-ext/no-existe.js").status_code == 404
    assert c.get("/ext/otra/panel.js").status_code == 404


def test_los_estaticos_no_salen_de_su_carpeta(tmp_path: Path, estaticos: Path) -> None:
    (tmp_path / "secreto.txt").write_text("no", encoding="utf-8")
    c, _ = _cliente(tmp_path, _extension(estaticos))
    assert c.get("/ext/mi-ext/../secreto.txt").status_code == 404
    assert c.get("/ext/mi-ext/%2e%2e/secreto.txt").status_code == 404


def test_las_colecciones_de_la_extension_se_refrescan_por_datos_docs(
    tmp_path: Path, estaticos: Path
) -> None:
    c, store = _cliente(tmp_path, _extension(estaticos))
    store.set("mis-cosas", "uno", {"v": 1}, None)
    store.set("otra-cosa", "dos", {"v": 2}, None)
    _login(c)
    r = c.get("/api/datos?docs=mis-cosas/uno,mis-cosas/nada,otra-cosa/dos")
    assert r.status_code == 200
    cuerpo = r.json()
    assert [d["id"] for d in cuerpo["mis-cosas"]] == ["uno"]
    assert cuerpo["borrados"] == ["mis-cosas/nada"]
    assert "otra-cosa" not in cuerpo  # lo que nadie declara no se sirve


def test_sin_la_extension_esa_coleccion_no_se_refresca(tmp_path: Path) -> None:
    c, store = _cliente(tmp_path)
    store.set("mis-cosas", "uno", {"v": 1}, None)
    _login(c)
    cuerpo = c.get("/api/datos?docs=mis-cosas/uno").json()
    assert "mis-cosas" not in cuerpo


def test_la_extension_anade_claves_a_api_bandeja(tmp_path: Path, estaticos: Path) -> None:
    visto: list[tuple[str | None, datetime]] = []

    def extra(_store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
        visto.append((scope, ahora))
        return {"mis_avisos": [{"id": "a"}]}

    c, _ = _cliente(tmp_path, _extension(estaticos, bandeja=extra))
    _login(c)
    cuerpo = c.get("/api/bandeja").json()
    assert cuerpo["mis_avisos"] == [{"id": "a"}]
    assert "preguntas" in cuerpo and "acciones_tuyas" in cuerpo  # lo del núcleo, intacto
    assert visto[-1][0] is None
    c.get("/api/bandeja?scope=web")
    assert visto[-1][0] == "web"


def test_el_nucleo_pasa_su_caja_de_herramientas_a_la_extension(
    tmp_path: Path, estaticos: Path
) -> None:
    visto: list[Nucleo] = []

    def rutas(nucleo: Nucleo) -> list[Route]:
        visto.append(nucleo)
        return []

    _, store = _cliente(tmp_path, _extension(estaticos, rutas=rutas))
    (nucleo,) = visto
    assert nucleo.store is store and nucleo.cfg.hosts == ["testserver"]
    assert callable(nucleo.protegido) and callable(nucleo.leer_json) and callable(nucleo.version)
    assert nucleo.ahora is not None and nucleo.ahora().tzinfo is not None
    assert nucleo.registro is not None and nucleo.registro.extensiones[0].nombre == "mi-ext"
    assert nucleo.version({"if_version": 3}) == 3
    with pytest.raises(ValueError, match="if_version"):
        nucleo.version({})


def test_nucleo_ajustes_lee_la_seccion_ext_de_la_config(tmp_path: Path) -> None:
    cfg = Config.model_validate({"ext": {"mi-ext": {"limite": 3}}, "data_dir": str(tmp_path)})
    nucleo = Nucleo(store=Store(tmp_path / "t.db"), cfg=cfg)
    assert nucleo.ajustes("mi-ext") == {"limite": 3}
    assert nucleo.ajustes("otra") == {}
    nucleo.ajustes("mi-ext")["limite"] = 99  # una copia: no se cambia la config
    assert cfg.ext["mi-ext"]["limite"] == 3


# --- prompt de tarea ----------------------------------------------------------------------------


class RunnerQueArranca:
    """Un runner mínimo que apunta el prompt con el que se arranca cada run."""

    def __init__(self) -> None:
        self.arranques: list[str] = []

    def new_session(self, scope: str, title: str, task_id: str | None, owner: str) -> str:
        return "s1"

    async def start(self, sid: str, prompt: str, **_k: Any) -> str:
        self.arranques.append(prompt)
        return "r1"


def _responder_a_t1(tmp_path: Path, estaticos: Path, **kw: Any) -> str:
    """Responde a una pregunta abierta con una app con (o sin) `prompt_tarea`; da el prompt."""
    store = Store(tmp_path / "t.db")
    store.set(
        "tasks",
        "T-1",
        {
            "title": "Pregunta",
            "scope": "web",
            "owner": "yo",
            "status": "blocked-question",
            "question": {"id": "q1", "to": "yo", "text": "¿Sí?", "options": ["A", "B"]},
        },
        None,
    )
    auth_path = tmp_path / "auth.json"
    crear_usuario(auth_path, "ana", PASS)
    web = tmp_path / "web"
    web.mkdir(exist_ok=True)
    (web / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "data_dir": str(tmp_path),
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Web"}},
        }
    )
    runner = RunnerQueArranca()
    app = crear_app(
        store,
        runner,  # type: ignore[arg-type]
        Auth(auth_path),
        cfg,
        static_dir=web,
        usuario="ana",
        registro=Registro([_extension(estaticos, **kw)]),
    )
    cli = TestClient(app, base_url="https://testserver")
    csrf = _login(cli)
    r = cli.post(
        "/api/tareas/T-1/responder", json={"if_version": 1, "option": 0}, headers={"x-csrf": csrf}
    )
    assert r.status_code == 200, r.text
    return runner.arranques[0]


def test_prompt_tarea_cambia_la_nota_al_responder(tmp_path: Path, estaticos: Path) -> None:
    prompt = _responder_a_t1(
        tmp_path, estaticos, prompt_tarea="Usa la skill `gestionar-tarea` para el tablero."
    )
    assert "Usa la skill `gestionar-tarea` para el tablero." in prompt
    assert "bandeja tablero" not in prompt  # la nota por defecto ya no está


def test_sin_prompt_tarea_la_nota_es_la_del_nucleo(tmp_path: Path, estaticos: Path) -> None:
    assert "`bandeja tablero`" in _responder_a_t1(tmp_path, estaticos)


# --- reglas y entorno al lanzar claude -----------------------------------------------------------------


@pytest.fixture
def cfg_runner(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Config:
    repo = tmp_path / "repo"
    repo.mkdir()
    return Config.model_validate(
        {
            "proyectos": {"web": {"repo": str(repo), "name": "Web"}},
            "run_timeout_s": 5,
            "data_dir": str(tmp_path / "datos"),
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path_factory.mktemp("estado") / "runs"),
        }
    )


def test_las_reglas_de_la_extension_llegan_al_system_prompt(
    cfg_runner: Config, tmp_path: Path
) -> None:
    argv = argv_claude(
        session_id="s",
        resume=False,
        model="sonnet",
        agent=None,
        cfg=cfg_runner,
        data=tmp_path,
        repo=cfg_runner.scope("web").repo,
        reglas_extra=["REGLA-UNO de la extensión", "REGLA-DOS de la extensión"],
    )
    sistema = argv[argv.index("--append-system-prompt") + 1]
    assert "REGLA-UNO de la extensión" in sistema and "REGLA-DOS de la extensión" in sistema
    # van después de las del núcleo
    assert sistema.index("REGLA-UNO") > sistema.index("mcp__bandeja__preguntar")


def test_sin_reglas_de_extension_el_system_prompt_no_cambia(
    cfg_runner: Config, tmp_path: Path
) -> None:
    kw: dict[str, Any] = {
        "session_id": "s",
        "resume": False,
        "model": "sonnet",
        "agent": None,
        "cfg": cfg_runner,
        "data": tmp_path,
        "repo": cfg_runner.scope("web").repo,
    }
    a = argv_claude(**kw)
    b = argv_claude(**kw, reglas_extra=[])
    assert a == b


def _correr(runner: Runner, sid: str) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        rid = await runner.start(sid, "hola")
        return dict((await runner.wait(rid))["data"])

    return asyncio.run(go())


def test_el_runner_pasa_las_reglas_y_el_entorno_de_las_extensiones(
    cfg_runner: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    vistas: list[dict[str, Any]] = []

    def entorno(sesion: Any) -> dict[str, str]:
        vistas.append(dict(sesion))
        return {"BANDEJA_PRUEBA": f"scope={sesion['scope']}"}

    ext = Extension(nombre="e", reglas=["REGLA-DE-E"], entorno_run=entorno)
    runner = Runner(Store(tmp_path / "t.db"), cfg_runner, claude_bin=FAKE, registro=Registro([ext]))
    sid = runner.new_session("web", "Charla", None, "web")
    assert _correr(runner, sid)["status"] == "done"
    (llamada,) = [json.loads(x) for x in log.read_text().splitlines()]
    argv = llamada["argv"]
    assert "REGLA-DE-E" in argv[argv.index("--append-system-prompt") + 1]
    assert vistas and vistas[0]["scope"] == "web"  # la extensión ve la sesión del run
    # el entorno de la extensión llega al proceso (el fake solo vuelca unas variables conocidas)
    assert llamada["env"]["BANDEJA_SCOPE"] == "web"


def test_el_entorno_de_la_extension_llega_al_proceso(
    cfg_runner: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    salida = tmp_path / "env.json"
    script = tmp_path / "claude_espia.py"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"json.dump({{k: v for k, v in os.environ.items() if k.startswith('BANDEJA_')}},"
        f" open({str(salida)!r}, 'w'))\n"
        "sys.stdin.readline()\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'result': 'ok',"
        " 'session_id': 'x', 'modelUsage': {}}), flush=True)\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    ext = Extension(nombre="e", entorno_run=lambda s: {"BANDEJA_PRUEBA": "valor-de-la-extension"})
    runner = Runner(
        Store(tmp_path / "t.db"), cfg_runner, claude_bin=str(script), registro=Registro([ext])
    )
    sid = runner.new_session("web", "Charla", None, "web")
    _correr(runner, sid)
    env = json.loads(salida.read_text())
    assert env["BANDEJA_PRUEBA"] == "valor-de-la-extension"
    assert env["BANDEJA_SCOPE"] == "web"  # y lo del núcleo sigue


def test_el_entorno_de_varias_extensiones_se_junta() -> None:
    registro = Registro(
        [
            Extension(nombre="a", entorno_run=lambda s: {"A": "1", "X": "a"}),
            Extension(nombre="b", entorno_run=lambda s: {"B": "2", "X": "b"}),
            Extension(nombre="c"),
        ]
    )
    assert registro.entorno_run({}) == {"A": "1", "B": "2", "X": "b"}  # la última gana


# --- privadas y protegidos rechazados por `bandeja tablero` -----------------------------------------
# (el comportamiento de la CLI está en test_cli_tablero.py; aquí, que lo declara el registro)


def test_privadas_y_protegidos_vienen_de_la_extension() -> None:
    ext = cargar("ext_de_prueba:cerrada", Config())
    registro = Registro([ext])
    assert registro.privadas() == {"secretos"}
    assert registro.protegidos() == {("cuentas", "saldo")}


def test_logo_de_extension(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="logo"):
        Extension(nombre="e", logo="marca.svg")  # sin `estaticos`
    with pytest.raises(ValueError, match="logo"):
        Extension(nombre="e", logo="../x.svg", estaticos=tmp_path)
    with pytest.raises(ValueError, match="logo"):
        Extension(nombre="e", logo="x.js", estaticos=tmp_path)
    with pytest.raises(ValueError, match="logo"):
        Extension(nombre="e", logo="marça.svg", estaticos=tmp_path)
    assert Registro().logo() is None
    assert Registro([Extension(nombre="e")]).logo() is None
    r = Registro([Extension(nombre="e", logo="marca.svg", estaticos=tmp_path)])
    assert r.logo() == "/ext/e/marca.svg"


def test_registro_de_tolerante_se_salta_la_que_no_carga_y_la_anota() -> None:
    cfg = Config(extensiones=["no_existe_este_modulo:x", "ext_de_prueba:cerrada"])
    registro = registro_de(cfg, tolerante=True)
    assert [e.nombre for e in registro.extensiones] == ["cerrada"]
    assert [ref for ref, _ in registro.omitidas] == ["no_existe_este_modulo:x"]
    assert "ModuleNotFoundError" in registro.omitidas[0][1]
    with pytest.raises(ModuleNotFoundError):  # sin `tolerante`, el servidor sigue abortando
        registro_de(cfg)
