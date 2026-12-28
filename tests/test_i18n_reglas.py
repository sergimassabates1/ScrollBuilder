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
from bandeja.i18n.detectar import es_texto, textos_js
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


# Cada salida de `motivo_no_lista` por la que se decide: (tarea, lo que cambia del tablero, motivo)
_MOTIVOS = {
    "done": ({"status": "done"}, {}, "estado done"),
    "running": ({"status": "running"}, {}, "estado running"),
    "pending": ({"status": "pending"}, {}, "pending sin bloqueo"),
    "lista": ({}, {}, None),
    "bloqueada": (
        {"status": "pending", "blockedBy": ["B"]},
        {"tasks": {"B": {"id": "B", "status": "frontier"}}},
        "bloqueada por otra tarea",
    ),
    "pausada": ({}, {"pausadas": {"T"}}, "pausada"),
    "esperando": ({}, {"esperando": {"T"}}, "espera tu respuesta"),
    "visual": ({}, {"visuales_abiertos": {"T": "2999-01-01T00:00:00Z"}}, "espera visual"),
    "tuya": ({"owner": "yo"}, {}, "es tuya"),
    "aparcada": ({"later": True}, {}, "later (aparcada)"),
    "inicio futuro": ({"start": "2999-01-01"}, {}, "empieza más tarde"),
}


@pytest.mark.parametrize("caso", _MOTIVOS)
def test_el_motivo_no_depende_del_idioma(caso: str) -> None:
    """`automaticas` decide comparando este texto: traducido, la tarea cambia de grupo."""
    cambios, del_tablero, esperado = _MOTIVOS[caso]
    tarea = {"id": "T", "status": "frontier", "owner": "claude", "blockedBy": [], **cambios}
    tablero = SimpleNamespace(
        **{"esperando": set(), "pausadas": set(), "visuales_abiertos": {}, **del_tablero}
    )
    tablero.tasks = {"T": tarea, **del_tablero.get("tasks", {})}
    for idioma in ("es", "en"):
        i18n.fijar(idioma)
        motivo = tareas.motivo_no_lista(tarea, tablero, datetime.now(UTC), date.today())
        assert motivo == esperado, idioma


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


# Lo comparado con un texto que tiene inglés, o usado de clave, ya mirado: el valor de la otra parte
# es interno o sale en el mismo momento del mismo `i18n.t()`. Añadir aquí exige comprobarlo.
_MIRADO = {
    "automaticas.py: bloqueada por otra tarea",  # `motivo_no_lista` da el valor interno
    "llamada/gestion.py: el usuario",  # `quien`, de la config
    "llamada/live.py: el usuario",
    "editar_tarea.py: i18n.t()",  # la lista `que`, recién hecha con el mismo `t()`
    "llamada/registro.py: i18n.t()",  # acepta el nombre en los dos idiomas
    "runner.py: i18n.t()",  # el error se acaba de escribir en la línea de antes
    "web/suscripciones.js: sin dato",  # `suscripciones.py` lo manda sin traducir
    "mazo_web/cartas.js: Ahora no",  # `bloqueo_pc.py` manda la opción sin traducir
    # Identificadores (tipo, vista, horizonte, estado): la etiqueta que se lee va aparte
    "integraciones_web/integraciones.js: modelos",
    "llamada_web/llamada-live.js: flotante",
    "objetivos_web/cartas-objetivos.js: objetivo",
    "objetivos_web/objetivos.js: mes",
    "objetivos_web/objetivos.js: semana",
    "web/app.js: mensaje",
    "web/app.js: terminado",
    "web/tablero.js: empresa",
    "web/tablero.js: empresas",
    "web/tablero.js: fusionado",
    "web/tablero.js: reabierta",
}
# Palabras que además de leerse son identificadores en media app (tipos, claves de los datos): que
# se traduzcan en un sitio no hace sospechoso cada otro uso.
_IDENTIFICADORES = {
    "aparcada",
    "carta",
    "cartas",
    "conectando",
    "gratis",
    "hoy",
    "incluido",
    "sí",
    "tarea",
    "tareas",
}


def _cadenas(partes: list[ast.AST]) -> list[str]:
    """Las frases y los `i18n.t()` de `partes`, sin entrar en otras llamadas."""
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


def _comparados(nodo: ast.AST) -> list[str]:
    """Lo que `nodo` compara o usa de clave de un diccionario."""
    if isinstance(nodo, ast.Compare):
        return _cadenas([nodo.left, *nodo.comparators])
    if isinstance(nodo, ast.Call) and getattr(nodo.func, "attr", "") in (
        "startswith",
        "endswith",
    ):
        return _cadenas(list(nodo.args))
    if isinstance(nodo, ast.Dict):
        return _cadenas([k for k in nodo.keys if k is not None])
    return []


def _dichas() -> set[str]:
    """Lo que algún módulo pasa tal cual a `i18n.t()`: sale en inglés hacia fuera."""
    return {
        n.args[0].value
        for f in pendientes.ficheros()
        if f.suffix == ".py"
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8")))
        if isinstance(n, ast.Call)
        and getattr(n.func, "attr", "") == "t"
        and n.args
        and isinstance(n.args[0], ast.Constant)
        and isinstance(n.args[0].value, str)
    }


def _sospechosos_py(src: str, cat: dict[str, str | None], dichas: set[str]) -> set[str]:
    out: set[str] = set()
    for nodo in ast.walk(ast.parse(src)):
        # Una clave suele ser un valor interno: solo cuenta si además ese texto se traduce.
        clave = isinstance(nodo, ast.Dict)
        for x in _comparados(nodo):
            traducible = cat.get(x) not in (None, x)
            dicha = x in dichas and x not in _IDENTIFICADORES
            frase = " " in x.strip() and not clave
            if x == "i18n.t()" or (traducible and (frase or dicha)):
                out.add(x)
    return out


_COMPARA_ANTES = re.compile(r"(?:[=!]==?|\bcase|\.(?:startsWith|endsWith|includes|indexOf)\()$")


def _sospechosos_js(
    src: str, cat: dict[str, str | None], dichas: set[str], *, solo_marcado: bool = False
) -> set[str]:
    """Lo comparado o usado de clave (y por eso sin traducir) que en otro sitio sí se traduce."""
    lits = literales(src)
    traducidos = {
        x.texto
        for x in lits
        if (x.antes.endswith("/*tr*/") if solo_marcado else es_texto(x))
        and cat.get(x.texto) not in (None, x.texto)
    }
    return {
        x.texto
        for x in lits
        if not x.antes.endswith(("/*tr*/", "/*id*/"))
        and cat.get(x.texto) not in (None, x.texto)
        and (
            x.despues.startswith(("===", "!==", "==", "!="))
            or _COMPARA_ANTES.search(x.antes)
            or (x.despues.startswith(":") and x.antes.endswith(("{", ",")))
        )
        and (
            " " in x.texto.strip()
            or (x.texto in traducidos | dichas and x.texto not in _IDENTIFICADORES)
        )
    }


def test_ningun_texto_traducible_se_compara_a_pelo() -> None:
    """Comparar con el texto en un solo idioma falla cuando la otra parte se guardó o se tradujo:
    usa `i18n.variantes()` o `i18n.prefijos()`, márcalo `/*tr*/` en JS, o decide con el valor
    interno."""
    dichas, malos = _dichas(), set()
    for f in pendientes.ficheros():
        src, rel = f.read_text(encoding="utf-8"), f.relative_to(RAIZ).as_posix()
        if f.suffix == ".py":
            hay = _sospechosos_py(src, i18n.catalogo(), dichas)
        elif f.suffix == ".js":
            hay = _sospechosos_js(src, i18n.catalogo(), dichas)
        else:
            cat = i18n.catalogo_de(f.parent)
            hay = {
                x
                for script in _SCRIPT.findall(src)
                for x in _sospechosos_js(script, cat, dichas, solo_marcado=True)
            }
        malos |= {f"{rel}: {x}" for x in hay}
    assert malos - _MIRADO == set()


@pytest.mark.parametrize(
    ("src", "malo"),
    [
        ('x = motivo == "pausada"', "pausada"),
        ('x = {"pausada": 1}', "pausada"),
        ('x = {"bloqueada por otra tarea": 1}', "bloqueada por otra tarea"),
        ('x = motivo == "bloqueada por otra tarea"', "bloqueada por otra tarea"),
    ],
)
def test_la_regla_caza_en_python(src: str, malo: str) -> None:
    cat = {"pausada": "paused", "bloqueada por otra tarea": "blocked by another task"}
    assert _sospechosos_py(src, cat, set(cat)) == {malo}


@pytest.mark.parametrize(
    ("src", "malo"),
    [
        ('if (m === "bloqueada por otra tarea") x()', "bloqueada por otra tarea"),
        ('if (m.startsWith("bloqueada por otra tarea")) x()', "bloqueada por otra tarea"),
        ('const g = { "bloqueada por otra tarea": 1 }', "bloqueada por otra tarea"),
        ('switch (m) { case "pausada": break }', "pausada"),
    ],
)
def test_la_regla_caza_en_js(src: str, malo: str) -> None:
    cat = {"pausada": "paused", "bloqueada por otra tarea": "blocked by another task"}
    assert _sospechosos_js(src, cat, set(cat)) == {malo}
    assert _sospechosos_js('if (m === /*tr*/"pausada") x()', cat, set(cat)) == set()
