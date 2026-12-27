"""Traducir no cambia lo que el programa guarda, compara o configura (SB-18)."""

import ast
import json
import re
import tomllib
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from bandeja import consumo_informe, i18n, instalar, sesiones, tareas
from bandeja.i18n import pendientes
from bandeja.i18n.detectar import textos_js
from bandeja.i18n.js import literales

RAIZ = Path(i18n.__file__).resolve().parents[1]
INCLUIDOS = RAIZ / "plugins_incluidos"
_SCRIPT = re.compile(r"<script>(.*?)</script>", re.DOTALL)


@pytest.fixture(autouse=True)
def _idioma():
    yield
    i18n.fijar("es")


def test_las_dos_plantillas_de_config_dan_la_misma_configuracion() -> None:
    huecos = {"port": 8790, "cookie": '\ncookie = "x"'}
    es = tomllib.loads(instalar.PLANTILLA_CONFIG.format(idioma='idioma = "en"', **huecos))
    en = tomllib.loads(instalar.PLANTILLA_CONFIG_EN.format(idioma='idioma = "en"', **huecos))
    assert es == en


def test_una_instalacion_en_ingles_usa_la_plantilla_en_ingles(tmp_path: Path) -> None:
    ruta = tmp_path / "config.toml"
    instalar.crear_config(ruta, cookie="sb")
    texto = ruta.read_text(encoding="utf-8")
    assert "Scroll Builder settings" in texto
    assert tomllib.loads(texto)["cookie"] == "sb"


@pytest.mark.parametrize("estado", ["done", "running", "pending", "frontier"])
def test_el_motivo_no_depende_del_idioma(estado: str) -> None:
    """`automaticas` decide comparando este texto: traducido, la tarea cambia de grupo."""

    def motivo() -> str | None:
        tarea = {"id": "T", "status": estado, "owner": "claude", "blockedBy": []}
        vacio: set[str] = set()
        tablero = SimpleNamespace(
            tasks={"T": tarea}, esperando=vacio, pausadas=vacio, visuales_abiertos={}
        )
        return tareas.motivo_no_lista(tarea, tablero, datetime.now(UTC), date.today())

    i18n.fijar("es")
    es = motivo()
    i18n.fijar("en")
    assert motivo() == es


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_una_revision_se_cuenta_venga_del_idioma_que_venga(idioma: str) -> None:
    displays = ["Revisión · SB-1", "Review · SB-1"]
    i18n.fijar(idioma)
    etiqueta = i18n.t("Revisiones")
    assert [consumo_informe.actividad_de(d, "x", "tarea") for d in displays] == [etiqueta] * 2
    assert all(sesiones._era_auto({}, {"display": d}) for d in displays)


def _scripts() -> list[tuple[Path, str]]:
    return [
        (pagina, script)
        for pagina in sorted(RAIZ.glob("plugin*/**/index.html"))
        for script in _SCRIPT.findall(pagina.read_text(encoding="utf-8"))
    ]


def test_en_un_plugin_cada_texto_dice_si_se_traduce() -> None:
    """Solo se traduce lo marcado `/*tr*/`: un texto sin marcar saldría en español, y un valor
    se marca `/*id*/` para que conste que se queda."""
    sin_marcar = {
        str(pagina.relative_to(RAIZ)): sueltos
        for pagina, script in _scripts()
        if (
            sueltos := [
                x.texto
                for x in literales(script)
                if (
                    x.texto in textos_js(script) or x.texto == "es-ES"
                )  # el formato de fechas y cifras
                and not x.antes.endswith(("/*tr*/", "/*id*/"))
            ]
        )
    }
    assert not sin_marcar


def test_en_ingles_un_plugin_solo_cambia_en_lo_marcado() -> None:
    """Lo que la página guarda, compara o usa de clave es igual en los dos idiomas."""
    i18n.fijar("en")
    for pagina, script in _scripts():
        cat = i18n.catalogo_de(pagina.parent)
        salida = i18n.traducir_js(script, cat, solo_marcado=True)
        antes = [x.texto for x in literales(script) if not x.antes.endswith("/*tr*/")]
        ahora = [x.texto for x in literales(salida) if not x.antes.endswith("/*tr*/")]
        assert antes == ahora, pagina


def test_cada_texto_marcado_de_un_plugin_tiene_ingles() -> None:
    faltan = {
        str(pagina.relative_to(RAIZ)): x
        for pagina, script in _scripts()
        if (
            x := [
                t.texto
                for t in literales(script)
                if t.antes.endswith("/*tr*/") and t.texto not in i18n.catalogo_de(pagina.parent)
            ]
        )
    }
    assert not faltan


@pytest.mark.parametrize(
    "plugin", sorted(p.parent.name for p in INCLUIDOS.glob("*/bandeja-plugin.json"))
)
def test_el_manifiesto_en_ingles_solo_cambia_los_textos(plugin: str) -> None:
    def leer(nombre: str) -> object:
        ruta = INCLUIDOS / plugin / nombre
        return _sin_textos(json.loads(ruta.read_text(encoding="utf-8")))

    assert leer("bandeja-plugin.json") == leer("bandeja-plugin.en.json")


# Lo que la persona lee en un manifiesto. Lo demás (versión, ids, permisos, vistas, colores, claves
# de datos) es igual en los dos idiomas.
_TEXTOS = {"nombre", "descripcion", "cuando", "instrucciones", "que", "ejemplo"}


def _sin_textos(valor: object) -> object:
    if isinstance(valor, dict):
        return {k: "texto" if k in _TEXTOS else _sin_textos(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_sin_textos(v) for v in valor]
    return valor


# Lo comparado con una frase que tiene inglés, ya mirado: el valor de la otra parte es interno o
# sale en el mismo momento del mismo `i18n.t()`. Añadir aquí exige comprobarlo.
_MIRADO = {
    "automaticas.py: bloqueada por otra tarea",  # `motivo_no_lista` da el valor interno
    "llamada/gestion.py: el usuario",  # `quien`, de la config
    "llamada/live.py: el usuario",
    "editar_tarea.py: i18n.t()",  # la lista `que`, recién hecha con el mismo `t()`
    "llamada/registro.py: i18n.t()",  # acepta el nombre en los dos idiomas
    "runner.py: i18n.t()",  # el error se acaba de escribir en la línea de antes
}


def _comparados(nodo: ast.AST) -> list[str]:
    """Las frases y los `i18n.t()` que se comparan en `nodo`, sin entrar en otras llamadas."""
    if isinstance(nodo, ast.Compare):
        partes: list[ast.AST] = [nodo.left, *nodo.comparators]
    elif isinstance(nodo, ast.Call) and getattr(nodo.func, "attr", "") in (
        "startswith",
        "endswith",
    ):
        partes = list(nodo.args)
    else:
        return []
    out: list[str] = []
    while partes:
        x = partes.pop()
        if isinstance(x, ast.Constant) and isinstance(x.value, str):
            out.append(x.value)
        elif isinstance(x, ast.Call):
            f = x.func
            if isinstance(f, ast.Attribute) and f.attr == "t":
                out.append("i18n.t()")
            elif isinstance(f, ast.Attribute) and f.attr in ("partition", "format"):
                partes.append(f.value)
        else:
            partes += list(ast.iter_child_nodes(x))
    return out


def test_ningun_texto_traducible_se_compara_a_pelo() -> None:
    """Comparar con la frase en un solo idioma falla cuando la otra parte se guardó o se tradujo:
    usa `i18n.variantes()` o `i18n.prefijos()`, o decide con el valor interno."""
    cat = i18n.catalogo()
    malos = {
        f"{f.relative_to(RAIZ).as_posix()}: {x}"
        for f in pendientes.ficheros()
        if f.suffix == ".py"
        for nodo in ast.walk(ast.parse(f.read_text(encoding="utf-8")))
        for x in _comparados(nodo)
        if x == "i18n.t()" or (" " in x.strip() and cat.get(x) not in (None, x))
    }
    assert malos - _MIRADO == set()
