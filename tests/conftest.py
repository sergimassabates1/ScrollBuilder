"""Los tests no escriben en el registro real de imágenes generadas (`/tmp/bandeja-imagen`) ni usan
el `opencode` ni las claves reales de la máquina."""

import os
import tempfile
from collections.abc import Generator, Iterator
from pathlib import Path

import casa
import pytest
import temporales
from agrupar import agrupar

# Temporales propios por sesión, antes de crear ninguno.
temporales.aislar()
# Antes de importar `bandeja`: carpeta personal de mentira y claves vedadas.
casa.aislar()

# Un agente corre los tests con el entorno del núcleo (`BANDEJA_DB`, `SB_DATA_DIR`…), que
# apunta a los datos reales. Ningún test los hereda, ni la config o los datos de la persona: lo que
# un test no fije cae en carpetas temporales. A nivel de módulo, por los servidores de navegador.
for _var in (
    "BANDEJA_DB",
    "BANDEJA_DATA_DIR",
    "BANDEJA_CONFIG",
    "BANDEJA_SCOPE",
    "BANDEJA_SESSION",
    "BANDEJA_COPIA",
    "SB_TABLERO_DB",
    "SB_SCOPE",
):
    os.environ.pop(_var, None)
_aislado = tempfile.mkdtemp(prefix="bandeja-aislado-")
os.environ["XDG_CONFIG_HOME"] = f"{_aislado}/config"
os.environ["XDG_DATA_HOME"] = f"{_aislado}/data"
# `sb` sin `SB_DATA_DIR` usa el repo de datos vecino del harness: se le da uno temporal.
os.environ["SB_DATA_DIR"] = _aislado
# Los Chromium de los tests no heredan el D-Bus de la sesión de escritorio del equipo: si esa
# sesión se reinicia (p. ej. un cuelgue de la GPU), abortan todos a la vez. A nivel de módulo porque
# los guiones los lanzan fixtures de módulo, que se crean antes que los de test.
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "disabled:"
# Ningún test escribe en el estado real (`~/.local/state/bandeja`: p. ej. las versiones de la web vistas). A nivel de
# módulo por lo mismo: los servidores de los tests de navegador nacen en fixtures de módulo.
os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(prefix="bandeja-estado-")


# Ningún test habla con los proveedores de las suscripciones de la máquina (el `codex` instalado o
# la clave real de OpenCode Go). A nivel de módulo: los servidores de navegador nacen antes que los
# fixtures de cada test.
os.environ["BANDEJA_CODEX_BIN"] = "/nonexistent/codex"
# Ni baja o carga el modelo de voz de verdad (0,5 GB); los tests que lo prueban lo encienden.
os.environ["BANDEJA_PARAKEET"] = "off"

from bandeja import coste, estrellas, github_estado, instalar, reunion, suscripciones, voz_prioridad  # noqa: E402


def _sin_red(*_: object, **__: object) -> None:
    raise OSError("sin red en los tests")


suscripciones.FETCH = _sin_red
# Ni lee las conversaciones reales de Claude Code (los reportes cuentan sus tokens).
coste.PROYECTOS_CLAUDE = Path(_aislado) / "claude"
estrellas.pedir_https = _sin_red  # ni suma estrellas en el servidor de verdad


_claves_vistas = 0


@pytest.fixture(autouse=True)
def _sin_tocar_claves() -> Generator[None]:
    """Falla la prueba durante la que alguien (ella, un fixture o un hilo) intente abrir claves."""
    global _claves_vistas
    yield
    nuevas = casa.accesos()[_claves_vistas:]
    _claves_vistas += len(nuevas)
    assert not nuevas, f"abre ficheros de claves: {sorted(set(nuevas))}"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    agrupar(config, items)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Lo que se abra fuera de una prueba (al importar o al cerrar) también la hace fallar."""
    if os.environ.get("PYTEST_XDIST_WORKER") or exitstatus:
        return
    if abiertas := casa.todos_los_accesos():
        print(f"\nSe intentó abrir ficheros de claves: {sorted(set(abiertas))}")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


# Ni baja los modelos de voces de las reuniones (46 MB de GitHub en cada pasada): con la red lenta el
# hilo de la reunión sobrevivía a su test y lanzaba el `claude` falso dentro del siguiente.
reunion.Voces._descargar = staticmethod(_sin_red)  # type: ignore[method-assign]


@pytest.fixture(autouse=True)
def _sin_el_servicio_del_equipo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dónde van los runs depende de la config del servicio instalado: nunca el de este equipo."""
    monkeypatch.setattr("bandeja.config._config_del_servicio", lambda: None)


@pytest.fixture(autouse=True)
def _config_no_se_hereda(monkeypatch: pytest.MonkeyPatch) -> None:
    """`main(["--config", …])` deja `BANDEJA_CONFIG` puesta y el test siguiente leía esa ruta (o la
    configuración real del equipo). Cada test empieza sin ella y al acabar se restaura."""
    monkeypatch.setenv("BANDEJA_CONFIG", "")
    monkeypatch.delenv("BANDEJA_CONFIG")


@pytest.fixture(autouse=True)
def _sin_el_idioma_del_equipo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Una instalación nueva mira el idioma del sistema: que no dependa de quién pase los tests."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture(autouse=True)
def _idioma_de_serie() -> Iterator[None]:
    """El idioma es global del proceso (lo fija `crear_app`): que no pase al test siguiente."""
    yield
    from bandeja import i18n

    i18n.fijar("es")


@pytest.fixture(autouse=True)
def _claves_de_api_de_serie() -> Iterator[None]:
    """El filtro de claves también es global del proceso."""
    yield
    from bandeja.entorno import quitar_claves_api

    quitar_claves_api(False)


@pytest.fixture(autouse=True)
def _salida_de_imagenes_aislada(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    carpeta = tmp_path_factory.mktemp("bandeja-imagen")
    monkeypatch.setenv("BANDEJA_IMAGEN_SALIDA", str(carpeta))
    # El gasto de imágenes tampoco va al registro real (`<datos>/imagenes`).
    monkeypatch.setenv("BANDEJA_IMAGEN_REGISTRO", str(carpeta / "gasto"))


@pytest.fixture(autouse=True)
def _opencode_apagado_por_defecto(monkeypatch: pytest.MonkeyPatch) -> None:
    """Por defecto no hay `opencode` (un test no usa el instalado en la máquina); los
    tests que lo prueban ponen `BANDEJA_OPENCODE_BIN` con su falso."""
    monkeypatch.setenv("BANDEJA_OPENCODE_BIN", "/nonexistent/opencode")
    monkeypatch.setenv("BANDEJA_ATOMIC_URL", "http://127.0.0.1:9/v1")  # nadie escucha
    monkeypatch.setenv("BANDEJA_OLLAMA_URL", "http://127.0.0.1:9/v1")


@pytest.fixture(autouse=True)
def _codex_apagado_por_defecto(monkeypatch: pytest.MonkeyPatch) -> None:
    """Igual con `codex`: los tests que lo prueban ponen `BANDEJA_CODEX_BIN` con su falso."""
    monkeypatch.setenv("BANDEJA_CODEX_BIN", "/nonexistent/codex")


@pytest.fixture(autouse=True)
def _sin_oido_de_gpu_del_equipo(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un test no usa el oído de la GPU instalado en la máquina (`~/.local/share/bandeja/
    oido`); los que lo prueban ponen `BANDEJA_OIDO_DIR` con su falso."""
    monkeypatch.setenv("BANDEJA_OIDO_DIR", str(tmp_path_factory.mktemp("sin-oido")))
    monkeypatch.delenv("BANDEJA_OIDO", raising=False)


@pytest.fixture(autouse=True)
def _sin_congelar_procesos_del_equipo(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un test no congela los procesos reales del equipo que tengan la GPU abierta (un
    trabajo de otra tarea): `voz_gpu` queda apagado y, si un test lo enciende, apunta aparte."""
    monkeypatch.delenv("BANDEJA_OIDO_CEDER_GPU", raising=False)
    monkeypatch.setenv("BANDEJA_GPU_CEDIDA_DIR", str(tmp_path_factory.mktemp("gpu-cedida")))


@pytest.fixture(autouse=True)
def _sin_dictado_a_medias() -> Iterator[None]:
    """La prioridad del dictado es de todo el proceso y dura unos segundos: que no pase a otra."""
    yield
    if voz_prioridad.activa():
        voz_prioridad.soltar()


@pytest.fixture(autouse=True)
def _sin_registro_por_defecto_residual() -> Iterator[None]:
    """`crear_app` y los tests fijan `bandeja.registro_defecto`: que no pase al test siguiente."""
    yield
    from bandeja import bandeja

    bandeja.registro_defecto(None)


@pytest.fixture(autouse=True)
def _dictado_log_aislado(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un test no escribe en el registro mensual real del dictado en vivo."""
    monkeypatch.setenv("BANDEJA_DICTADO_LOG_DIR", str(tmp_path_factory.mktemp("dictado-log")))


@pytest.fixture(autouse=True)
def _github_del_equipo_fuera(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un test no mira la sesión de `gh` ni las credenciales de git de la máquina."""
    monkeypatch.setattr(github_estado, "ejecutar", lambda *_a, **_k: (127, ""))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Con `SB_EXIGIR_NAVEGADOR=1` (el job `navegador` de la CI), saltarse un test por falta
    de Playwright es un fallo (salía verde saltándose 300 de 311)."""
    report = yield
    exigido = os.environ.get("SB_EXIGIR_NAVEGADOR") == "1"
    if exigido and report.skipped and "playwright" in str(report.longrepr).lower():
        report.outcome = "failed"
    return report


@pytest.fixture(autouse=True)
def _ningun_puerto_de_verdad(monkeypatch: pytest.MonkeyPatch) -> None:
    """`init` mira si el puerto está ocupado: en los tests, sin asomarse a los del equipo. El que
    lo prueba pone de vuelta la función de verdad con un puerto suyo."""
    monkeypatch.setattr(instalar, "puerto_ocupado", lambda puerto: False)
