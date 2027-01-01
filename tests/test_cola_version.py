"""La versión periódica (`cola_version`): qué sube, qué deja entrar sin revisor y cuándo calla."""

from datetime import datetime
from pathlib import Path

import pytest
from test_cola import Mundo, commit, config, git

from bandeja import cola, cola_version

AHORA = datetime(2026, 5, 4, 9, 0)
CABEZA = "# Cambios\n\n## Sin publicar\n\n"
VIEJA = "## 1.2.3 · 2026-05-01\n\n- Lo de la anterior.\n"


def _montar(tmp_path: Path) -> Mundo:
    m = Mundo(tmp_path, origen=True)
    commit(
        m.repo,
        {
            "pyproject.toml": '[project]\nname = "demo"\nversion = "1.2.3"\n',
            "uv.lock": 'name = "otro"\nversion = "1.2.3"\n\nname = "demo"\nversion = "1.2.3"\n',
            "src/demo/__init__.py": '__version__ = "1.2.3"\n',
            "CHANGELOG.md": CABEZA + VIEJA,
        },
        "1.2.3",
    )
    git(m.repo, "tag", "v1.2.3")
    git(m.repo, "push", "-q", "origin", "main", "v1.2.3")
    m.montar(config(tmp_path, m.pid))
    return m


def _cambiar(m: Mundo, ficheros: dict[str, str]) -> None:
    commit(m.repo, ficheros, "un cambio")
    git(m.repo, "push", "-q", "origin", "main")


def _en_main(m: Mundo, ruta: str) -> str:
    assert m.origen
    return git(m.origen, "show", f"main:{ruta}") + "\n"


def test_con_cambios_sube_la_version_y_entra_sin_revisor_una_sola_vez(tmp_path: Path) -> None:
    m = _montar(tmp_path)
    assert "nada nuevo" in cola_version.publicar(m.cola, "demo", AHORA)
    # La segunda línea cayó en la sección ya publicada (`merge=union`): es de la versión nueva.
    registro = CABEZA + "- Arriba.\n  Sigue.\n\n" + VIEJA + "- Llegó tarde.\n"
    _cambiar(m, {"CHANGELOG.md": registro})
    assert cola_version.publicar(m.cola, "demo", AHORA) == "Versión 1.2.4 en la cola"
    assert "esperando" in cola_version.publicar(m.cola, "demo", AHORA)
    assert m.cola.pasada("demo") == "hecho"
    assert m.main()[0] == "Versión 1.2.4"
    assert _en_main(m, "CHANGELOG.md") == (
        CABEZA + "## 1.2.4 · 2026-05-04\n\n- Arriba.\n  Sigue.\n- Llegó tarde.\n\n" + VIEJA
    )
    assert 'version = "1.2.4"' in _en_main(m, "pyproject.toml")
    assert _en_main(m, "src/demo/__init__.py") == '__version__ = "1.2.4"\n'
    assert _en_main(m, "uv.lock").count('"1.2.3"') == 1  # la de otro paquete no se toca


def test_con_una_pasada_en_marcha_la_version_se_apunta_igual(tmp_path: Path) -> None:
    """Si falla, en un día de mucho movimiento la cola está ocupada a las 9 y a las 21 y no sale
    ninguna versión."""
    m = _montar(tmp_path)
    _cambiar(m, {"a.txt": "a"})
    with m.cola._turno("demo") as libre:
        assert libre
        assert cola_version.publicar(m.cola, "demo", AHORA) == "Versión 1.2.4 en la cola"
    assert m.cola.pasada("demo") == "hecho"
    assert m.main()[0] == "Versión 1.2.4"
    with m.cola._turno("demo"):  # falta la etiqueta: eso sí usa el clon de la cola
        assert "otra pasada" in cola_version.publicar(m.cola, "demo", AHORA)


def test_sin_nada_que_contar_tambien_sale_y_sin_etiquetar_no_vuelve_a_subir(
    tmp_path: Path,
) -> None:
    m = _montar(tmp_path)
    _cambiar(m, {"a.txt": "a"})
    cola_version.publicar(m.cola, "demo", AHORA)
    m.cola.pasada("demo")
    assert "- Arreglos internos." in _en_main(m, "CHANGELOG.md")
    # Quedó sin etiqueta: se reintenta la etiqueta, no se sube a 1.2.5.
    assert "sin etiquetar" in cola_version.publicar(m.cola, "demo", AHORA)
    assert m.estados() == {"Versión 1.2.4": cola.DENTRO}


@pytest.mark.parametrize(
    "de_mas",
    [
        {"a.txt": "colado"},
        {"src/demo/__init__.py": '__version__ = "1.2.4"\nimport os\n'},
        {"CHANGELOG.md": CABEZA + "## 1.2.4 · 2026-05-04\n\n- Inventado.\n\n" + VIEJA},
        {"pyproject.toml": '[project]\nname = "demo"\nversion = "2.0.0"\n'},
        {},
    ],
)
def test_solo_se_salta_la_revision_un_commit_que_no_lleva_nada_mas(
    tmp_path: Path, de_mas: dict[str, str]
) -> None:
    m = _montar(tmp_path)
    _cambiar(m, {"b.txt": "b"})
    _, cambios = cola_version.transformar(m.repo, "HEAD", "v1.2.3", "2026-05-04")
    sha = commit(m.repo, cambios | de_mas, "Versión 1.2.4")
    assert cola_version.es_solo_version(m.repo, sha, "v1.2.3") is (not de_mas)


def test_apagada_no_mete_nada(tmp_path: Path) -> None:
    m = _montar(tmp_path)
    _cambiar(m, {"a.txt": "a"})
    m.cola.poner("demo", encendida=False)
    assert "apagada" in cola_version.publicar(m.cola, "demo", AHORA)
    assert m.estados() == {}
