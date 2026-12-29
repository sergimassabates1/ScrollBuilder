"""Idioma de la app (ADR-045): ningún texto nuevo sin traducir y el español, intacto."""

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from bandeja import i18n, telemetria, titulos
from bandeja.claves import Claves
from bandeja.config import Config, cargar_config
from bandeja.extensiones import Registro
from bandeja.i18n import ordenar, pendientes
from bandeja.i18n.detectar import es_forma_plural, es_texto, textos_js, textos_py
from bandeja.i18n.js import literales
from bandeja.i18n.web import guardar
from bandeja.instalar import crear_config
from bandeja.store import Store
from bandeja.voz_config import GestorVoz, registrar_nucleo

WEB = Path(i18n.__file__).resolve().parents[1]
# Las pantallas ya traducidas. Lo único que les puede faltar es lo que la app manda a Claude.
TRADUCIDAS = {
    "web/index.html": 0,
    "integraciones_web/redes.js": 0,
    "web/app.js": 0,
    "web/areas.js": 0,
    "web/ajustes-automaticas.js": 0,
    "web/nav-movil.js": 0,
    "web/barra.js": 0,
    "web/suscripciones.js": 0,
    "web/visuales.js": 0,
    "demos_web/demos-sitio.js": 0,
    "github_estado.py": 0,
    "instalar.py": 1,  # la expresión regular del informe
    "desde_movil.py": 0,
    "web/pasos.js": 0,
    "web/carriles.js": 0,
    "web/primer-herramientas.js": 0,
    "web/bienvenida.js": 0,
    "web/proyecto-nuevo.js": 0,
    "web/preguntas.js": 3,
    "web/tablero.js": 14,
    "mazo_web/cartas.js": 0,
    "mazo_web/recordatorios.js": 0,
    "mazo_web/editor.js": 0,
    "mazo_web/cartas-puro.js": 0,
    "mazo_web/mazo-puro.js": 0,
    "mazo_web/valorar.js": 0,
    "circulo_web/circulo.js": 0,
    "autonomia_ext.py": 0,
    "autonomia_web/autonomia.js": 0,
    "objetivos_web/objetivos.js": 0,
    "reportes_web/reportes.js": 0,
    "web/ajustes-acceso.js": 0,
    "web/cuenta.js": 0,
    "web/cuenta.html": 0,
    "web/movil.js": 0,
    "web/movil.html": 0,
    "web/movil-canje.js": 0,
    "web/voz-proveedores.js": 0,
    "web/ajustes-modelos.js": 0,
    "web/ajustes-permisos.js": 0,
    "web/ajustes-brevedad.js": 0,
    "web/asesor.js": 0,
    "web/pareto.js": 0,
    "web/telemetria.js": 0,
    "web/espacios.js": 0,
    "integraciones_web/integraciones.js": 0,
    "integraciones_web/primer.js": 0,
    "plugins_web/plugins.js": 0,
    "web_terminal/terminal.js": 0,
    "demos_web/demos.js": 0,
    "reunion_web/reunion.js": 0,
    "reunion_web/grabadora.js": 0,
}


def revisar(faltan: dict[str, list[str]], pendiente: dict[str, list[str]]) -> dict[str, list[str]]:
    """Los textos sin inglés que no estaban ya apuntados en `pendientes.json`."""
    nuevos = {
        f: [x for x in textos if pendientes.huella(x) not in pendiente.get(f, [])]
        for f, textos in faltan.items()
    }
    return {f: x for f, x in nuevos.items() if x}


def test_ningun_texto_nuevo_sin_traducir() -> None:
    fallan = revisar(pendientes.sin_traducir(), pendientes.leer())
    assert not fallan, (
        "Textos nuevos sin inglés. Añade cada uno como clave a src/bandeja/i18n/en.json con su "
        "inglés (null si no se traduce; si es un identificador que parece texto, márcalo "
        "`/*id*/` en el código) y ordena con `uv run python -m bandeja.i18n.ordenar`. En Python, "
        "además, el texto tiene que pasar por `i18n.t()`:\n"
        + json.dumps(fallan, ensure_ascii=False, indent=1)
    )


def test_falla_el_texto_nuevo_de_cualquier_fichero() -> None:
    faltan = {"web/app.js": ["Nuevo botón", "Ya apuntado"], "nuevo.py": ["Otra cosa nueva"]}
    fallan = revisar(faltan, {"web/app.js": [pendientes.huella("Ya apuntado")]})
    assert fallan == {"web/app.js": ["Nuevo botón"], "nuevo.py": ["Otra cosa nueva"]}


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


def test_lo_que_el_codigo_pide_traducido_tiene_ingles() -> None:
    """Un `i18n.t("…")` sin su clave sale en español sin avisar."""
    raiz, catalogo = Path(i18n.__file__).resolve().parents[1], i18n.catalogo()
    faltan = [
        f"{f.relative_to(raiz)}:{n.lineno} {n.args[0].value}"
        for f in sorted(raiz.rglob("*.py"))
        for n in ast.walk(ast.parse(f.read_text()))
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "t"
        and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "i18n"
        and n.args
        and isinstance(n.args[0], ast.Constant)
        and n.args[0].value not in catalogo
    ]
    assert not faltan


def test_ningun_texto_en_ingles_ensena_llaves_dobles() -> None:
    """`{{` solo tiene sentido en un texto que pasa por `.format`, y ahí el español también
    lo lleva."""
    dobles = [
        es
        for es, en in i18n.catalogo().items()
        if en and any(x in en and x not in es for x in ("{{", "}}"))
    ]
    assert not dobles


def test_los_proveedores_de_voz_cambian_de_idioma_en_caliente(tmp_path: Path) -> None:
    registro = Registro()
    i18n.fijar("es")
    registrar_nucleo(registro)
    voz = GestorVoz(Store(tmp_path / "t.db"), Claves(tmp_path / "claves.json"), registro)

    def nombres() -> dict[str, str]:
        return {o["id"]: o["nombre"] for o in voz.estado()["opciones"]}

    assert nombres()["local"] == "En este equipo"
    i18n.fijar("en")
    assert nombres()["local"] == "On this computer"
    assert nombres()["otro"] == "Other OpenAI-compatible"
    i18n.fijar("es")
    assert nombres()["otro"] == "Otro compatible con OpenAI"


def test_los_estados_de_acceso_de_una_palabra_salen_en_ingles() -> None:
    """Si el detector no ve como texto un rótulo en mayúsculas, la pantalla de Acceso en inglés dice
    «ACTIVO» o «CONECTANDO»."""
    i18n.fijar("en")
    js = i18n.traducir(WEB / "web" / "ajustes-acceso.js")
    assert not re.findall(r"""txt: (?:/\*tr\*/)?["`](?:ACTIVO|ACTIVANDO|CONECTANDO)""", js)


def test_el_primer_uso_en_ingles_pide_y_ensena_ingles() -> None:
    """Si el aviso de datos o la instrucción del título automático se quedan sin traducción, una
    instalación nueva en inglés los enseña en español."""
    i18n.fijar("en")
    aviso = telemetria.aviso(telemetria.cargar_responsable())
    assert aviso["titulo"] == "Will you help me improve Scroll Builder?"
    assert "words in English" in titulos.argv_titulo("claude")[-1]


def test_el_catalogo_va_ordenado() -> None:
    """Si una clave se añade al final, el siguiente PR choca con este y vuelve a la cola."""
    texto = i18n.CATALOGO.read_text(encoding="utf-8")
    assert texto == ordenar.formatear(json.loads(texto)), "uv run python -m bandeja.i18n.ordenar"


def test_unir_no_pierde_textos_ni_elige_por_nadie() -> None:
    """Si al resolver un conflicto se pierde un texto o revive uno borrado, la app sale sin él."""
    base = {"a": "1", "borrado": "x", "cambiado": "v", "choca": "v"}
    mia = {"a": "1", "cambiado": "v", "choca": "m", "mio": "m"}
    suya = {"a": "1", "borrado": "x", "cambiado": "w", "choca": "s", "suyo": None}
    fin, chocan = ordenar.unir(base, mia, suya)
    assert fin == {"a": "1", "cambiado": "w", "mio": "m", "suyo": None}
    assert chocan == ["choca"]


def test_la_lista_de_pendientes_no_guarda_textos_ya_traducidos_o_borrados() -> None:
    """Una huella que sobra dejaría volver ese texto sin inglés."""
    ahora = pendientes.sin_traducir()
    sobran = {
        f: s
        for f, huellas in pendientes.leer().items()
        if (s := set(huellas) - {pendientes.huella(x) for x in ahora.get(f, [])})
    }
    assert not sobran, f"uv run python -m bandeja.i18n.pendientes: {sobran}"


def test_lo_bilingue_de_las_guardas_exige_las_dos_versiones() -> None:
    """Las guardas llevan los dos idiomas en el código: se reconocen solo si están los dos."""
    completo = """
X = {"es": "ningún push aquí", "en": "no push here"}
tr("no pude leer la rama", "could not read the branch")
tr(f"la rama «{r}» no se borra", f"branch «{r}» stays")
"""
    assert textos_py(completo, bilingue=True) == []
    a_medias = """
X = {"es": "ningún push aquí"}
Y = {"es": "sin inglés todavía", "en": ""}
tr("la ruta llega aquí", "la ruta llega aquí")
raise NoPude("no pude leer la rama")
"""
    assert sorted(textos_py(a_medias, bilingue=True)) == [
        "la ruta llega aquí",
        "la ruta llega aquí",
        "ningún push aquí",
        "no pude leer la rama",
        "sin inglés todavía",
    ]


def test_el_aviso_de_privacidad_en_ingles_lleva_a_la_version_inglesa() -> None:
    """Si el enlace «Privacy» no cambia con el idioma (o el ancla no existe), quien usa la app en
    inglés acaba en el aviso en español."""
    js = (WEB / "plugins_web" / "plugins.js").read_text(encoding="utf-8")
    en = i18n.traducir_js(js)
    assert "docs/privacy.md#plugin-stars" in en and "docs/privacidad.md" not in en
    # Desde el repo de las pruebas, no desde el paquete: instalado, `docs/` no va a su lado.
    aviso = (Path(__file__).resolve().parents[1] / "docs" / "privacy.md").read_text(
        encoding="utf-8"
    )
    assert "\n## Plugin stars\n" in aviso


def test_la_linea_de_un_objetivo_no_mezcla_idiomas() -> None:
    from bandeja.objetivos_arbol import Arbol

    meta = {"title": "Ship it", "scope": "demo", "horizon": "destino", "due": "2030-01-31"}
    i18n.fijar("en")
    linea = Arbol({"g": meta}, {}, "demo").linea("g")
    assert "no tasks" in linea and "due 2030-01-31" in linea and "rank " in linea
    assert not any(p in linea for p in ("tareas", "vence", "rango", "de la persona", "de Claude"))
