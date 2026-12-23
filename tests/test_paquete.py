"""El paquete es independiente: no importa `sb` y no lleva nombres del proyecto que lo vio nacer."""

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "bandeja"
RAIZ = SRC.parents[1]
FUENTES = sorted(SRC.rglob("*.py"))
# Los nombres se arman a trozos para que este fichero tampoco los lleve escritos.
PROHIBIDOS = re.compile(
    "|".join(("ser" + "gi", "mas" + "sabates", "startup" + r"[- ]builder")), re.IGNORECASE
)


def _imports(ruta: Path) -> list[str]:
    arbol = ast.parse(ruta.read_text(encoding="utf-8"), filename=str(ruta))
    nombres: list[str] = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres += [a.name for a in nodo.names]
        elif isinstance(nodo, ast.ImportFrom) and nodo.level == 0 and nodo.module:
            nombres.append(nodo.module)
    return nombres


def _es_sb(nombre: str) -> bool:
    return nombre == "sb" or nombre.startswith("sb.")


def test_hay_fuentes_que_mirar() -> None:
    assert len(FUENTES) > 20


@pytest.mark.parametrize("ruta", FUENTES, ids=lambda p: str(p.relative_to(SRC)))
def test_ningun_import_es_de_sb(ruta: Path) -> None:
    assert [n for n in _imports(ruta) if _es_sb(n)] == []


def test_sb_no_esta_instalado_en_el_entorno_de_pruebas() -> None:
    """Si se pudiera importar `sb`, un import colado no lo notaría ninguna prueba."""
    import importlib.util

    assert importlib.util.find_spec("sb") is None


def test_los_imports_dinamicos_tampoco_nombran_sb() -> None:
    for ruta in FUENTES:
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            if "import_module(" in linea or "__import__(" in linea:
                assert not re.search(r"""["']sb[."']""", linea), f"{ruta.name}: {linea.strip()}"


def test_el_proyecto_no_depende_de_sb() -> None:
    texto = (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
    assert not re.search(r'^\s*"?sb\b', texto, re.MULTILINE)
    assert 'name = "bandeja"' in texto


# El único fichero que puede nombrar a una persona: el responsable de la telemetría (RGPD art. 13).
EXCEPCION_RESPONSABLE = "telemetria_responsable.json"


# La dirección del repo público lleva el usuario de quien publica; es lo único que se admite.
REPO_PUBLICO = re.compile(
    re.escape("https://github.com/ser" + "gimas" + "sabates1/scrollbuilder") + r"(?![A-Za-z0-9_-])"
)


def test_sin_nombres_propios_en_el_codigo() -> None:
    """El paquete va a un repo público: nada del usuario ni del proyecto de origen, salvo el
    fichero del responsable de la telemetría (nombre y contacto que exige el aviso)."""
    encontrados = [
        f"{ruta.relative_to(SRC)}:{n}: {linea.strip()}"
        for ruta in sorted(p for p in SRC.rglob("*") if p.is_file() and p.suffix != ".pyc")
        if "__pycache__" not in ruta.parts
        and "fonts" not in ruta.parts
        and ruta.name != EXCEPCION_RESPONSABLE
        for n, linea in enumerate(_lineas(ruta), 1)
        if PROHIBIDOS.search(REPO_PUBLICO.sub("", linea))
    ]
    assert encontrados == []


def test_la_excepcion_del_responsable_es_un_solo_fichero_con_los_campos_de_siempre() -> None:
    import json

    ficheros = [p for p in SRC.rglob(EXCEPCION_RESPONSABLE) if p.is_file()]
    assert len(ficheros) == 1
    datos = json.loads(ficheros[0].read_text(encoding="utf-8"))
    campos = {"nombre", "contacto", "endpoint", "encargado", "politica", "skills"}
    assert set(datos) == campos | {"encargado_transferencia", "encargado_ip"}
    assert datos["endpoint"].startswith("https://")


def _lineas(ruta: Path) -> list[str]:
    try:
        return ruta.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:  # un binario (logos, fuentes): no hay texto que mirar
        return []


def test_los_enlaces_a_plantillas_de_incidencia_de_los_readme_existen() -> None:
    """GitHub abre el formulario en blanco, sin avisar, si la plantilla enlazada no existe."""
    for readme in ("README.md", "README.es.md"):
        enlazadas = re.findall(
            r"issues/new\?template=([\w.-]+)", (RAIZ / readme).read_text(encoding="utf-8")
        )
        assert "installed.yml" in enlazadas, readme
        for nombre in enlazadas:
            assert (RAIZ / ".github" / "ISSUE_TEMPLATE" / nombre).is_file(), nombre
