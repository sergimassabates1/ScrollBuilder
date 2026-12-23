"""Idioma de la app (ADR-045): ningún texto nuevo sin traducir y el español, intacto."""

import json
import re
import shutil
import subprocess
import warnings
from pathlib import Path

import pytest

from bandeja import i18n
from bandeja.config import Config, cargar_config
from bandeja.i18n import pendientes
from bandeja.i18n.detectar import es_forma_plural, es_texto, textos_js, textos_py
from bandeja.i18n.js import literales
from bandeja.i18n.web import guardar
from bandeja.instalar import crear_config

WEB = Path(i18n.__file__).resolve().parents[1]
# Las pantallas ya traducidas. Lo único que les puede faltar es lo que la app manda a Claude.
TRADUCIDAS = {
    "web/index.html": 0,
    "web/app.js": 0,
    "web/areas.js": 0,
    "web/nav-movil.js": 0,
    "web/suscripciones.js": 0,
    "web/visuales.js": 0,
    "demos_web/demos-sitio.js": 0,
    "github_estado.py": 0,
    "web/preguntas.js": 3,
    "web/tablero.js": 14,
    "mazo_web/cartas.js": 0,
    "mazo_web/cartas-puro.js": 0,
    "mazo_web/mazo-puro.js": 0,
    "circulo_web/circulo.js": 0,
    "objetivos_web/objetivos.js": 0,
    "reportes_web/reportes.js": 0,
}


def revisar(
    faltan: dict[str, list[str]], pendiente: dict[str, list[str]]
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Los textos sin inglés ni huella: (los de pantallas traducidas, que fallan; el resto)."""
    fallan: dict[str, list[str]] = {}
    avisan: dict[str, list[str]] = {}
    for f, textos in faltan.items():
        if nuevos := [x for x in textos if pendientes.huella(x) not in pendiente.get(f, [])]:
            (fallan if f in TRADUCIDAS else avisan)[f] = nuevos
    return fallan, avisan


def test_ningun_texto_nuevo_sin_traducir() -> None:
    fallan, avisan = revisar(pendientes.sin_traducir(), pendientes.leer())
    if avisan:
        warnings.warn(
            f"Textos sin inglés en pantallas aún sin traducir: {sum(map(len, avisan.values()))} "
            f"en {', '.join(avisan)}. No bloquea; tradúcelos en en.json cuando toque la pantalla.",
            stacklevel=1,
        )
    assert not fallan, (
        "Textos nuevos sin inglés en pantallas ya traducidas. Añade cada uno como clave a "
        "bandeja/src/bandeja/i18n/en.json con su inglés (null si no se traduce; si es un "
        "identificador que parece texto, márcalo `/*id*/` en el código). En Python, además, el "
        "texto tiene que pasar por `i18n.t()`:\n" + json.dumps(fallan, ensure_ascii=False, indent=1)
    )


def test_solo_falla_el_texto_nuevo_de_una_pantalla_traducida() -> None:
    faltan = {"web/app.js": ["Nuevo botón", "Ya apuntado"], "web/otra.js": ["Otra cosa nueva"]}
    fallan, avisan = revisar(faltan, {"web/app.js": [pendientes.huella("Ya apuntado")]})
    assert fallan == {"web/app.js": ["Nuevo botón"]}
    assert avisan == {"web/otra.js": ["Otra cosa nueva"]}


def test_las_pantallas_traducidas_siguen_traducidas() -> None:
    faltan = pendientes.sin_traducir()
    crecen = {f: len(faltan[f]) for f, n in TRADUCIDAS.items() if len(faltan.get(f, [])) > n}
    assert not crecen, f"Pantallas traducidas con más textos sin inglés que antes: {crecen}"


def sin_marcar(src: str) -> list[str]:
    """Palabras sueltas en minúscula que se traducirían al servir y no dicen qué son: una así
    suele ser también un identificador (`ponerVista("lista")`), y traducido deja de funcionar."""
    cat = i18n.catalogo()
    return [
        f"línea {src.count(chr(10), 0, x.inicio) + 1}: «{x.texto}»"
        for x in literales(src)
        if (en := cat.get(x.texto))
        and en != x.texto
        and x.texto.isalpha()
        and x.texto.islower()
        and es_texto(x)
        and not es_forma_plural(x)
        and not x.antes.endswith("/*tr*/")
    ]


def test_ningun_identificador_se_traduce() -> None:
    dudosos = {
        f.name: hay
        for f in pendientes.ficheros()
        if f.suffix == ".js" and (hay := sin_marcar(f.read_text(encoding="utf-8")))
    }
    assert not dudosos, (
        "Marca cada palabra en el código, justo antes de las comillas: `/*id*/` si es un "
        "identificador (se queda en español) o `/*tr*/` si es texto que se lee:\n"
        + json.dumps(dudosos, ensure_ascii=False, indent=1)
    )
    assert sin_marcar('ponerVistaB("lista")') == ["línea 1: «lista»"]
    assert sin_marcar('ponerVistaB(/*id*/"lista"); x = /*tr*/"lista"') == []


def test_un_texto_nuevo_se_detecta() -> None:
    src = 'h("button", { class: "btn pri" }, "Borrar todo"); x = `Quedan ${n} días`;'
    assert textos_js(src) == ["Borrar todo", "Quedan {0} días"]
    assert textos_js('plural(n, "carta", "cartas")') == ["carta", "cartas"]
    assert (
        textos_js('if (v === "Hoy") el.classList.add("sin-nada"); y = { tipo: /*id*/"tarea" };')
        == []
    )
    assert textos_py('"""Docstring en español."""\nraise ValueError("No existe la tarea")') == [
        "No existe la tarea"
    ]


def test_el_catalogo_conserva_huecos_y_marcado() -> None:
    def marcas(s: str) -> list[str]:
        return sorted(re.findall(r"</?[a-z]+|(?:class|data-[a-z]+|type|id)=", s))

    for es, en in i18n.catalogo().items():
        if en is not None:
            assert set(re.findall(r"\{\d+\}", en)) <= set(re.findall(r"\{\d+\}", es)), es
            assert marcas(es) == marcas(en), es


def test_traducir_js() -> None:
    i18n.fijar("en")
    out = i18n.traducir_js(
        'a("Cargando…"); b(`hace ${n} min`); c(x === "tarea"); d(/"Hoy"/, "es-ES"); // "Hoy"'
    )
    assert out == (
        'a("Loading…"); b(`${n} min ago`); c(x === "tarea"); d(/"Hoy"/, "en-US"); // "Hoy"'
    )


@pytest.mark.skipif(not shutil.which("node"), reason="sin node")
def test_todo_lo_traducido_sigue_siendo_javascript() -> None:
    i18n.fijar("en")
    for f in pendientes.ficheros():
        if f.suffix == ".js":
            r = subprocess.run(
                ["node", "--check", "-"],
                input=i18n.traducir(f),
                capture_output=True,
                text=True,
                check=False,
            )
            assert not r.returncode, f"{f.name}: {r.stderr[:500]}"


def test_en_espanol_las_huellas_son_las_de_siempre() -> None:
    assert i18n.idioma() == "es" and i18n.sello() == ""
    assert i18n.t("Objetivos") == "Objetivos"


def test_una_instalacion_nueva_nace_en_ingles_y_una_usada_no(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "datos"))
    assert Config().idioma == "es"
    crear_config(tmp_path / "nueva" / "config.toml")
    assert cargar_config(tmp_path / "nueva" / "config.toml").idioma == "en"
    usada = tmp_path / "usada"
    usada.mkdir()
    (usada / "auth.json").write_text("{}")
    crear_config(usada / "config.toml")
    assert cargar_config(usada / "config.toml").idioma == "es"


def test_guardar_el_idioma_no_toca_lo_demas(tmp_path: Path) -> None:
    ruta = tmp_path / "config.toml"
    original = (
        'port = 8790\nextensiones = [\n  "a:b",\n]\n[proyectos.web]\nrepo = "/x"\nname = "W"\n'
    )
    ruta.write_text(original)
    ruta.chmod(0o600)
    guardar(ruta, "en")
    assert ruta.read_text() == f'idioma = "en"\n{original}'
    guardar(ruta, "es")
    assert ruta.read_text() == f'idioma = "es"\n{original}'
    assert ruta.stat().st_mode & 0o777 == 0o600
