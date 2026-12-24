"""Los tests no escriben en el registro real de imágenes generadas (`/tmp/bandeja-imagen`) ni usan
el `opencode` ni las claves reales de la máquina."""

import os
import tempfile
from collections.abc import Iterator

import pytest

from bandeja import estrellas, github_estado, suscripciones

# PLU-25: un agente corre los tests con el entorno del núcleo (`BANDEJA_DB`, `SB_DATA_DIR`…), que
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


def _sin_red(*_: object, **__: object) -> None:
    raise OSError("sin red en los tests")


suscripciones.FETCH = _sin_red
estrellas.pedir_https = _sin_red  # ni suma estrellas en el servidor de verdad


@pytest.fixture(autouse=True)
def _idioma_de_serie() -> Iterator[None]:
    """El idioma es global del proceso (lo fija `crear_app`): que no pase al test siguiente."""
    yield
    from bandeja import i18n

    i18n.fijar("es")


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
