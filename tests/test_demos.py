"""Las demos de los proyectos: procesos y guiones de verdad, sin systemd ni SSH reales."""

import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso
from starlette.testclient import TestClient

from bandeja import demos, demos_mcp
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.demos_ext import extension
from bandeja.extensiones import Extension, Nucleo, Registro
from bandeja.store import Store

CLAVE = "una-contraseña-larga"


def libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Caso:
    def __init__(self, tmp: Path) -> None:
        self.ahora = datetime(2026, 1, 1, 10, tzinfo=UTC)
        (tmp / "web").mkdir()
        (tmp / "web" / "index.html").write_text("<h1>mi demo</h1>")
        self.cfg = Config.model_validate(
            {
                "hosts": ["testserver"],
                "data_dir": str(tmp / "datos"),
                "auth_path": str(tmp / "auth.json"),
                "proyectos": {
                    "web": {"repo": str(tmp / "web"), "name": "Mi web"},
                    "tienda": {"repo": str(tmp / "web"), "name": "Tienda"},
                },
            }
        )
        self.store = Store(tmp / "t.db")
        self.procesos = demos.Procesos(tmp / "logs")
        self.procesos._systemd = False  # sin dejar unidades en el equipo que corre los tests
        self.d = demos.Demos(self.store, self.cfg, procesos=self.procesos, reloj=lambda: self.ahora)
        self.puerto = libre()
        self.receta = {
            "comando": f"{sys.executable} -m http.server $PORT --bind 127.0.0.1",
            "puerto": self.puerto,
        }


@pytest.fixture
def caso(tmp_path: Path) -> Iterator[Caso]:
    c = Caso(tmp_path)
    yield c
    c.d.apagar("web")


def test_un_comando_no_corre_hasta_que_el_usuario_lo_aprueba(caso: Caso) -> None:
    """Si una sesión pudiera encender lo que ella misma escribió, se saltaría sus permisos."""
    d = caso.d
    d.configurar("local")
    fila = d.guardar_receta("web", caso.receta)
    assert fila["estado"] == "apagada" and fila["aprobada"] is False
    with pytest.raises(demos.ErrorDemo) as e:
        d.encender("web")
    assert e.value.codigo == "aprobar"
    with pytest.raises(demos.ErrorDemo) as e:  # aprobó otra cosa: la receta cambió al vuelo
        d.encender("web", firma="lo-de-antes")
    assert e.value.codigo == "cambio"
    assert not demos.puerto_abierto(caso.puerto)

    d.encender("web", firma=fila["firma"])
    fila = d.esperar("web", 20)
    assert fila["estado"] == "encendida" and fila["url"] == f"http://localhost:{caso.puerto}"
    assert d.apagar("web")["estado"] == "apagada"
    assert not demos.puerto_abierto(caso.puerto)

    d.encender("web")  # ya aprobada: ahora la sesión sí puede
    assert d.esperar("web", 20)["estado"] == "encendida"
    d.apagar("web")
    d.guardar_receta("web", {**caso.receta, "comando": "echo otra cosa"})
    with pytest.raises(demos.ErrorDemo):
        d.encender("web")


def test_se_apaga_sola_y_dice_por_que_se_cayo(caso: Caso) -> None:
    """Si no se apagara al vencer, una demo olvidada quedaría abierta para siempre."""
    d = caso.d
    d.configurar("local")
    d.encender("web", horas=1, firma=d.guardar_receta("web", caso.receta)["firma"])
    d.esperar("web", 20)
    assert d.revisar() is False
    caso.ahora += timedelta(hours=1)
    assert d.revisar() is True
    assert d.estado("web")["estado"] == "apagada" and not demos.puerto_abierto(caso.puerto)

    rota = d.guardar_receta("web", {"comando": "echo falta-una-pieza; exit 3", "puerto": libre()})
    d.encender("web", firma=rota["firma"])
    fin = time.monotonic() + 10
    while not d.revisar() and time.monotonic() < fin:
        time.sleep(0.1)
    fila = d.estado("web")
    assert fila["estado"] == "fallo" and "falta-una-pieza" in fila["log"]


def test_puerto_ocupado_no_enciende_ni_ensena_el_programa_de_otro(caso: Caso) -> None:
    """Si no lo mirara, «encendida» enseñaría lo que hubiera ya en ese puerto."""
    caso.d.configurar("local")
    fila = caso.d.guardar_receta("web", caso.receta)
    with socket.create_server(("127.0.0.1", caso.puerto)):
        with pytest.raises(demos.ErrorDemo) as e:
            caso.d.encender("web", firma=fila["firma"])
        assert e.value.codigo == "puerto"


@pytest.mark.skipif(sys.platform != "linux", reason="el guion es para servidores Linux")
def test_en_un_servidor_enciende_una_vez_y_apaga_el_arbol_entero(
    caso: Caso, tmp_path: Path
) -> None:
    """Si el guion de SSH fallara, la demo quedaría corriendo en el servidor sin poder pararla.

    `ssh` se cambia por una shell local con otra carpeta personal: el guion es el de verdad."""
    casa = tmp_path / "servidor"
    (casa / "mi web").mkdir(parents=True)
    destinos: list[str] = []

    def ssh(argv: Any, *, input: str, timeout: float) -> subprocess.CompletedProcess[str]:
        assert argv[-1] == "sh -s"
        destinos.append(argv[-2])
        env = {**os.environ, "HOME": str(casa)}
        return subprocess.run(
            ["sh", "-s"], input=input, env=env, capture_output=True, text=True, check=False
        )

    caso.d.servidor_ = demos.Servidor(ssh)
    caso.d.configurar("servidor", "yo@mi-vps")
    receta = {**caso.receta, "carpeta": "~/mi web", "url": f"http://127.0.0.1:{caso.puerto}"}
    fila = caso.d.guardar_receta("web", receta)
    caso.d.encender("web", firma=fila["firma"])
    assert caso.d.esperar("web", 20)["estado"] == "encendida"
    pid = (casa / ".bandeja-demos" / "web.pid").read_text()
    caso.d.servidor_.encender("yo@mi-vps", "web", receta)  # otra vez: no lanza una segunda
    assert (casa / ".bandeja-demos" / "web.pid").read_text() == pid
    caso.d.apagar("web")
    assert not demos.puerto_abierto(caso.puerto)
    assert set(destinos) == {"yo@mi-vps"}

    with pytest.raises(demos.ErrorDemo, match="falta-algo"):
        caso.d.servidor_.encender(
            "yo@mi-vps", "web", {**receta, "comando": "echo falta-algo; exit 1"}
        )


@pytest.mark.parametrize("malo", ["-oProxyCommand=x", "a b", "yo@-x", "yo@h;ls", ""])
def test_el_servidor_no_puede_colar_opciones_de_ssh(caso: Caso, malo: str) -> None:
    """Si valiera cualquier texto, `-oProxyCommand=…` ejecutaría un programa en este equipo."""
    with pytest.raises(ValueError):
        caso.d.configurar("servidor", malo)


def test_sitio_externo_solo_guarda_una_web(caso: Caso) -> None:
    """Si aceptara un comando o `file://`, «externo» serviría para ejecutar o leer ficheros."""
    caso.d.configurar("externo")
    for mala in ({"url": "file:///etc/passwd"}, {"url": "https://x.dev", "comando": "ls"}):
        with pytest.raises(ValueError):
            caso.d.guardar_receta("web", mala)
    caso.d.responde = lambda url: url == "https://x.dev"
    assert caso.d.guardar_receta("web", {"url": "https://x.dev"})["estado"] == "encendida"


def test_systemd_ejecuta_justo_lo_aprobado_y_sin_claves(tmp_path: Path) -> None:
    """Si systemd cambiara los `$` por su cuenta, `rm -rf ${D}/x` se aprobaría así y correría como
    `rm -rf /x`; y si la unidad heredara el entorno de systemd, la demo vería las claves de él."""
    p = demos.Procesos(tmp_path / "logs")
    if not p.con_systemd():
        pytest.skip("sin systemd de usuario")
    nombre = f"prueba-{tmp_path.name}-{os.getpid()}"
    llamadas: list[list[str]] = []

    def ejecutor(argv: Any, **kw: Any) -> subprocess.CompletedProcess[str]:
        llamadas.append(list(argv))
        return demos._ejecutar(argv, **kw)

    p.ejecutor = ejecutor
    marca = p.lanzar(nombre, 'X=hola; echo "[${X}] [${X%a}] [$PORT] [${NADA:-si}]"', tmp_path, 4321)
    fin = time.monotonic() + 15
    while p.vivo(marca) and time.monotonic() < fin:
        time.sleep(0.1)
    assert p.cola(nombre).splitlines()[-1] == "[hola] [hol] [4321] [si]"
    orden = llamadas[0][llamadas[0].index("--") + 1 :]
    assert orden[:2] == ["env", "-i"]


@pytest.mark.parametrize("mala", ["https://x.dev/mi demo", "http://h:abc/", "https://x.dev/\u202e"])
def test_una_direccion_que_no_vale_no_se_guarda(caso: Caso, mala: str) -> None:
    """Si se guardara, comprobarla fallaría siempre y la vista entera dejaría de cargar."""
    caso.d.configurar("externo")
    with pytest.raises(ValueError):
        caso.d.guardar_receta("web", {"url": mala})


def test_una_fila_rota_no_tumba_la_lista(caso: Caso) -> None:
    """Si el fallo de un proyecto subiera, no se vería la demo de ninguno."""
    caso.d.configurar("externo")
    caso.d.responde = lambda url: False
    caso.d.guardar_receta("web", {"url": "https://x.dev"})
    caso.d._urls.clear()

    def revienta(url: str) -> bool:
        raise RuntimeError("raro")

    caso.d.responde = revienta
    filas = {f["id"]: f["estado"] for f in caso.d.todas()["demos"]}
    caso.d.responde = lambda url: False
    assert filas == {"web": "fallo", "tienda": "sin_preparar"}


class SshFalso:
    """Apunta qué se pidió; `codigo` es lo que devuelve la siguiente vez."""

    def __init__(self) -> None:
        self.codigo, self.salida, self.guiones = 0, "", list[str]()

    def __call__(self, argv: Any, *, input: str, timeout: float) -> Any:
        self.guiones.append(input)
        return subprocess.CompletedProcess(argv, self.codigo, self.salida, "corte")


@pytest.fixture
def remota(caso: Caso) -> tuple[Caso, SshFalso, str]:
    ssh = SshFalso()
    caso.d.servidor_, caso.d.responde = demos.Servidor(ssh), lambda url: False
    caso.d.configurar("servidor", "yo@mi-vps")
    fila = caso.d.guardar_receta("web", {**caso.receta, "carpeta": "~/web", "url": "https://x.dev"})
    return caso, ssh, fila["firma"]


@pytest.mark.parametrize(
    ("codigo", "salida", "consta"), [(124, "", True), (255, "dentro", True), (255, "", False)]
)
def test_si_ssh_se_corta_a_medias_la_demo_consta(
    remota: Any, codigo: int, salida: str, consta: bool
) -> None:
    """Si no constara, quedaría corriendo en el servidor y nadie la apagaría. Si no llegó a entrar,
    decir «encendida» sería mentira."""
    caso, ssh, firma = remota
    ssh.codigo, ssh.salida = codigo, salida
    with pytest.raises(demos.ErrorDemo):
        caso.d.encender("web", firma=firma)
    assert bool(caso.d.estado("web")["until"]) is consta
    ssh.codigo = 0


def test_servidor_caido_se_reenciende_y_si_no_vuelve_se_puede_olvidar(remota: Any) -> None:
    """Si solo alargara el plazo, una demo caída no volvería; y con el servidor dado de baja, la
    fila se quedaría «encendida» para siempre."""
    caso, ssh, firma = remota
    caso.d.encender("web", firma=firma)
    caso.ahora += demos.ARRANQUE
    assert caso.d.estado("web")["estado"] == "fallo"
    antes = len(ssh.guiones)
    assert caso.d.encender("web")["estado"] == "arrancando"
    assert len(ssh.guiones) == antes + 2  # la para y la lanza
    ssh.codigo = 255
    with pytest.raises(demos.ErrorDemo) as e:
        caso.d.apagar("web")
    assert e.value.codigo == "parada" and caso.d.estado("web")["until"]
    assert caso.d.apagar("web", olvidar=True)["estado"] == "apagada"


def test_no_se_da_por_apagada_mientras_arranca_en_el_servidor(remota: Any) -> None:
    """Si «Apagar» llegara antes de que el servidor apunte el proceso, la fila diría «apagada» y la
    demo seguiría publicada."""
    caso, ssh, firma = remota
    otra = demos.Demos(caso.store, caso.cfg, servidor=demos.Servidor(ssh), reloj=caso.d.reloj)
    lanzar = caso.d.servidor_.encender

    def lento(*a: Any) -> None:
        with pytest.raises(demos.ErrorDemo) as e:
            otra.apagar("web", olvidar=True)
        assert e.value.codigo == "a_la_vez"
        lanzar(*a)

    caso.d.servidor_.encender = lento
    caso.d.encender("web", firma=firma)
    otra.responde = lambda url: False
    assert otra.apagar("web")["estado"] == "apagada"


def test_dos_procesos_a_la_vez_solo_lanzan_una(caso: Caso) -> None:
    """Si la web y la herramienta la encendieran a la vez, quedaría un proceso sin apagar."""
    caso.d.configurar("local")
    firma = caso.d.guardar_receta("web", caso.receta)["firma"]
    otra = demos.Demos(caso.store, caso.cfg, procesos=caso.procesos, reloj=lambda: caso.ahora)
    lanzar, errores = caso.procesos.lanzar, []

    def lento(*a: Any) -> dict[str, Any]:
        with pytest.raises(demos.ErrorDemo) as e:  # mientras una lanza, la otra ni enciende ni para
            otra.apagar("web")
        errores.append(e.value.codigo)
        assert otra.revisar() is False
        assert otra.encender("web")["estado"] == "arrancando"
        return lanzar(*a)

    caso.procesos.lanzar = lento  # type: ignore[method-assign]
    caso.d.encender("web", firma=firma)
    assert errores == ["a_la_vez"] and caso.d.esperar("web", 20)["estado"] == "encendida"


def test_parar_espera_a_los_hijos(caso: Caso) -> None:
    """Si bastara con que muriera el principal, un hijo que ignora la señal quedaría vivo."""
    caso.d.configurar("local")
    hijo = (
        f"{sys.executable} -c 'import signal,time;signal.signal(15,signal.SIG_IGN);time.sleep(99)'"
    )
    fila = caso.d.guardar_receta("web", {"comando": f"{hijo} & wait", "puerto": caso.puerto})
    caso.d.encender("web", firma=fila["firma"])
    time.sleep(1)
    doc = caso.store.get(demos.COLECCION, "web")
    assert doc is not None
    grupo = doc["data"]["activo"]["proceso"]["pid"]
    caso.d.apagar("web")
    assert not demos.Procesos._grupo_vivo(grupo)


class Propia:
    id, nombre, proyecto = "p", "Propia", "tienda"
    on = False

    def horas(self) -> dict[str, int]:
        return {"min": 1, "max": 4, "defecto": 2}

    def estado(self) -> dict[str, Any]:
        return {"on": self.on, "until": None, "url": "https://p.dev"}

    def encender(self, horas: int, forzar: bool) -> None:
        if not forzar:
            raise demos.ErrorDemo("la GPU está ocupada", "ocupada")
        self.on = True

    def apagar(self) -> None:
        self.on = False


class RunnerEnMarcha(RunnerFalso):
    """El run sigue corriendo, como el de verdad mientras Claude trabaja."""

    def estado_run(self, rid: str, estado: str) -> None:
        doc = self.store.get("runs", rid)
        assert doc is not None
        self.store.update("runs", rid, {"status": estado}, doc["version"])

    async def start(self, session_id: str, prompt: str, *a: Any, **kw: Any) -> str:
        rid = await super().start(session_id, prompt, *a, **kw)
        self.estado_run(rid, "running")
        return rid


@pytest.fixture
def web(caso: Caso, tmp_path: Path) -> Iterator[tuple[TestClient, RunnerFalso, dict[str, str]]]:
    """La app entera, con un solo bucle de eventos (como en producción), y el CSRF puesto."""
    crear_usuario(tmp_path / "auth.json", "ana", CLAVE)
    runner = RunnerEnMarcha(caso.store)
    propia = Extension(nombre="otra", demos=lambda n: [Propia()])
    app = crear_app(
        caso.store,
        runner,
        Auth(tmp_path / "auth.json"),
        caso.cfg,
        static_dir=tmp_path / "web",
        usuario="ana",
        registro=Registro([extension(caso.cfg), propia]),
    )
    with TestClient(app, base_url="https://testserver") as c:
        r = c.post("/login", json={"usuario": "ana", "password": CLAVE})
        yield c, runner, {"x-csrf": r.json()["csrf"]}


def test_api_preparar_abre_una_sola_conversacion(web: Any) -> None:
    """Si un doble toque abriera dos, Claude prepararía la misma demo dos veces y a la vez."""
    c, runner, csrf = web
    r = c.post("/api/demos/web/preparar", headers=csrf)
    assert r.status_code == 409 and r.json()["error"] == "sitio"
    assert c.put("/api/demos-sitio", json={"sitio": "local"}).status_code == 403  # sin CSRF
    c.put("/api/demos-sitio", json={"sitio": "local"}, headers=csrf)
    largo = "cambio " * 1000
    hilos = [
        threading.Thread(
            target=lambda: c.post("/api/demos/web/preparar", json={"nota": largo}, headers=csrf)
        )
        for _ in range(2)
    ]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert len(runner.prompts) == 1 and "demo_proyecto" in runner.prompts[0]
    assert largo.strip() in runner.prompts[0]
    assert c.get("/api/demos").json()["demos"][0]["estado"] == "preparando"


def test_api_demo_de_otra_extension(web: Any) -> None:
    """Si la fila no pasara por la extensión, se encendería sin su control de GPU."""
    c, _, csrf = web
    r = c.post("/api/demos/tienda/encender", json={}, headers=csrf)
    assert (r.status_code, r.json()["error"]) == (409, "ocupada")
    r = c.post("/api/demos/tienda/encender", json={"forzar": True}, headers=csrf)
    assert r.json()["estado"] == "encendida"
    assert c.post("/api/demos/tienda/encender", json={"horas": 9}, headers=csrf).status_code == 400


def test_mcp_prepara_pero_no_enciende_sin_aprobar(
    caso: Caso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si la herramienta no usara el proyecto de su conversación, prepararía el de otro."""
    n = Nucleo(caso.store, caso.cfg, extra={demos.COLECCION: caso.d})
    monkeypatch.setattr(demos_mcp, "_nucleo", lambda: n)
    monkeypatch.setenv("BANDEJA_SESION", "s1")
    caso.store.set("sessions", "s1", {"scope": "web"}, None)
    caso.d.configurar("local")

    def llamar(**args: Any) -> tuple[bool, str]:
        r = demos_mcp.HERRAMIENTAS.llamar(demos_mcp.HERRAMIENTA, args)
        assert r is not None
        return r["isError"], r["content"][0]["text"]

    error, texto = llamar(accion="preparar", **caso.receta)
    assert not error and "pulse «Activar»" in texto
    error, texto = llamar(accion="encender")
    assert error and "Activar" in texto
    assert llamar(accion="estado", proyecto="no-existe")[0]
