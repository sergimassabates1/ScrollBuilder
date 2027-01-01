"""`probar.py` elige las pruebas que tocan un cambio, sin dejarse las que ya pararon la cola."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("probar", RAIZ / "probar.py")
assert _spec is not None and _spec.loader is not None
probar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probar)

WEB = "src/bandeja/web/"
# Tres cambios que la cola tiró por pruebas que nadie había pasado: sus ficheros y esas pruebas.
PARADOS = {
    "54a5cebf": (
        [
            "CHANGELOG.md",
            WEB + "ajustes-ci.js",
            WEB + "ajustes-proyecto.js",
            WEB + "app.js",
            "tests/fixtures/ajustes_proyecto_recarga_navegador.js",
            "tests/test_web_ajustes_proyecto_navegador.py",
        ],
        ["tests/test_web.py"],
    ),
    "5b688f2a": (
        [
            "CHANGELOG.md",
            "docs/diseno/versiones-brief.md",
            "docs/diseno/versiones-maqueta.html",
            "src/bandeja/i18n/en.json",
            "src/bandeja/versiones.py",
            WEB + "ajustes-versiones.js",
            "tests/fixtures/ajustes_versiones_cortada_navegador.js",
            "tests/fixtures/ajustes_versiones_estados_navegador.js",
            "tests/test_versiones.py",
            "tests/test_web_ajustes_versiones_navegador.py",
        ],
        ["tests/test_web.py", "tests/test_ajustes_proyecto.py"],
    ),
    "d7ae387c": (
        [
            "CHANGELOG.md",
            "src/bandeja/bandeja.py",
            "src/bandeja/consumo.py",
            "src/bandeja/esperan.py",
            "src/bandeja/i18n/en.json",
            "src/bandeja/juntar.py",
            "src/bandeja/mazo_ext.py",
            "tests/test_juntar.py",
        ],
        ["tests/test_errores.py"],
    ),
}


@pytest.mark.parametrize("cambio", PARADOS)
def test_elige_las_pruebas_que_pararon_la_cola(cambio: str) -> None:
    ficheros, pararon = PARADOS[cambio]
    assert set(pararon) <= set(probar.elegir(RAIZ, ficheros))


def test_solo_documentacion_no_elige_navegador() -> None:
    elegidas = probar.elegir(RAIZ, ["README.md", "CHANGELOG.md", "docs/cola.md", "CLAUDE.md"])
    assert [r for r in elegidas if r.endswith("_navegador.py")] == []
    assert set(probar.SIEMPRE) <= set(elegidas)


def test_navegador_solo_el_relacionado() -> None:
    propia = "tests/test_web_ajustes_versiones_navegador.py"
    assert propia in probar.elegir(RAIZ, [WEB + "ajustes-versiones.js"])
    # `store` lo importan todas para montar el servidor: eso no las hace relacionadas
    elegidas = probar.elegir(RAIZ, ["src/bandeja/store.py"])
    assert len([r for r in elegidas if r.endswith("_navegador.py")]) < 20


def test_la_lista_fija_existe() -> None:
    assert [r for r in probar.SIEMPRE if not (RAIZ / r).is_file()] == []


def _repo(tmp_path: Path, ficheros: dict[str, str]) -> Path:
    for nombre, texto in ficheros.items():
        ruta = tmp_path / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(texto, encoding="utf-8")
    return tmp_path


def test_por_import_nombre_y_guion(tmp_path: Path) -> None:
    raiz = _repo(
        tmp_path,
        {
            "tests/test_importa.py": "from bandeja import cosa\n",
            "tests/test_otra.py": "from bandeja import cosa_larga\nX = 'mi-app.js'\n",
            "tests/test_guion.py": "G = 'pinta_algo'\n",
            "tests/test_ayuda.py": "from ayuda import x\n",
            "tests/fixtures/pinta_algo.js": "require('../../web/app.js')\n",
            "tests/ayuda.py": "import bandeja.cosa\n",
        },
    )
    assert set(probar.elegir(raiz, ["src/bandeja/cosa.py"])) == {
        "tests/test_importa.py",
        "tests/test_ayuda.py",
    }
    assert set(probar.elegir(raiz, [WEB + "app.js"])) == {"tests/test_guion.py"}


def test_cambiados_cuenta_lo_commiteado_y_lo_suelto_pero_no_lo_de_la_base(tmp_path: Path) -> None:
    def g(*args: str) -> None:
        quien = ["-c", "user.name=ana", "-c", "user.email=ana@example.com"]
        subprocess.run(["git", "-C", str(tmp_path), *quien, *args], check=True)

    def commit(nombre: str) -> None:
        (tmp_path / nombre).write_text("x\n", encoding="utf-8")
        g("add", nombre)
        g("commit", "-qm", nombre)

    g("init", "-qb", "base")
    commit("inicial")
    g("checkout", "-qb", "rama")
    commit("mio")
    g("checkout", "-q", "base")
    commit("ajeno")
    g("checkout", "-q", "rama")
    (tmp_path / "sin_añadir").write_text("x\n", encoding="utf-8")
    assert probar.cambiados(tmp_path, "base") == ["mio", "sin_añadir"]
