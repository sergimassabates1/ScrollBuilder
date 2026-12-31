"""La bienvenida en el navegador: el recorrido entero y sus estados, con el motor de verdad y lo que
contestan Claude y los agentes inventado.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import asyncio
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_web_primer_uso_navegador import instalacion_nueva

from bandeja import agentes, bienvenida_proyectos, objetivos
from bandeja.bienvenida import SISTEMA_MARCA
from bandeja.config import Config, ScopeCfg
from bandeja.extensiones import registro_de
from bandeja.instalar import preinstalar_plugins
from bandeja.logo_dibujado import SISTEMA_LOGO
from bandeja.prueba import AVISO
from bandeja.store import Store

pytestmark = requiere_playwright

LOGO = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    b'<circle cx="5" cy="5" r="4" fill="#a85a3a"/></svg>'
)
# Textos del largo que se ve de verdad: con «a» y «b» no se sabe si algo cabe.
PROPUESTA = {
    "que_es": "Una tienda online de cerámica hecha a mano en un taller de Girona, para quien busca "
    "piezas únicas para su casa.",
    "falta": [
        "Una pasarela de pago conectada",
        "Fotos de las piezas en la página de producto",
        "Página de envíos y devoluciones",
    ],
    "objetivos": [
        {
            "titulo": "Conseguir las 10 primeras ventas en enero",
            "porque": "El README dice que quieres abrir en enero y la página de inicio ya está "
            "publicada, pero todavía no hay ninguna forma de comprar.",
            "horizonte": "mes",
        },
        {
            "titulo": "Cobrar un pedido de prueba con tarjeta",
            "porque": "index.html tiene el botón de pagar, pero no llama a ningún servicio de cobro "
            "y quien pulse se queda sin saber qué pasa.",
            "horizonte": "semana",
        },
        {
            "titulo": "<img src=x onerror=alert(1)>",
            "porque": "<b>commits</b> El último deja a medias las fotos: en styles.css no hay "
            "reglas para pantallas pequeñas.",
            "horizonte": "semana",
        },
    ],
    "primer_paso": {
        "titulo": "Escribe el precio de las 3 piezas de la portada",
        "porque": "index.html enseña tres jarrones sin precio.",
    },
}


def _logo(radio: int) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<rect width="100" height="100" fill="#112233"/>'
        f'<circle cx="50" cy="50" r="{radio}" fill="#f4f1e8"/></svg>'
    )


class Modelo(RunnerFalso):
    """Contesta a la bienvenida con lo inventado, tras `espera` segundos."""

    def __init__(
        self, store: Store, respuestas: list[str | None], espera: float, marca: str | None = None
    ) -> None:
        super().__init__(store)
        self.respuestas = respuestas
        self.espera = espera
        self.marca = marca
        self.logos = [_logo(r) for r in (20, 30)]
        self.tarda_logo = 1.5
        self.analisis = 0  # cuántas veces se le piden los objetivos: cada una gasta plan

    async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str | None:
        if sistema == SISTEMA_MARCA:  # llega antes que los objetivos
            return self.marca
        if sistema == SISTEMA_LOGO:
            await asyncio.sleep(self.tarda_logo)
            return self.logos.pop(0) if self.logos else None
        self.analisis += 1
        await asyncio.sleep(self.espera)
        return self.respuestas.pop(0) if len(self.respuestas) > 1 else self.respuestas[0]


def _agentes(monkeypatch: pytest.MonkeyPatch, claude: bool = True, plan: str = "Max") -> None:
    lista = [
        {
            "id": "claude",
            "nombre": "Claude Code",
            "instalado": claude,
            "sesion": claude,
            **({"plan": plan} if claude else {}),
        },
        {"id": "codex", "nombre": "Codex", "instalado": True, "sesion": True},
    ]
    monkeypatch.setattr(agentes, "detectar", lambda *_: lista)


def _tienda(casa: Path) -> None:
    """Las carpetas inventadas de `instalacion_nueva`, con commits y, en la tienda, una marca."""
    for rel, ficheros in {
        "proyectos/mi-tienda": {
            "README.md": "# Barro y Casa, cerámica del Empordà\n\nTienda de cerámica.\n".encode(),
            "styles.css": b":root{--color-primary:#a85a3a;--color-secondary:#46634a;"
            b"--color-accent:#b89a6a;--color-bg:#f3e9d6;--color-text:#1b1712}\nbody{font-family:'Karla',sans-serif}\n",
            "logo.svg": LOGO,
        },
        "proyectos/blog": {"README.md": b"# Blog\n\nNotas.\n"},
    }.items():
        repo = casa / rel
        for nombre, contenido in ficheros.items():
            (repo / nombre).write_bytes(contenido)
        quien = ["-c", "user.name=a", "-c", "user.email=a@example.com"]
        for orden in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "Portada"]):
            subprocess.run(["git", "-C", str(repo), *quien, *orden], check=True)


def _casa(monkeypatch: pytest.MonkeyPatch, casa: Path) -> None:
    """La `~` de las rutas escritas, a la carpeta inventada (sin tocar `HOME`, como `Path.home`)."""
    expandir = os.path.expanduser
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(casa) if p == "~" else expandir(p))


def _preparar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, idioma: str = "es"
) -> tuple[Config, Path, Store, Path]:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "sin-claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "sin-codex"))
    cfg, ruta, store, casa = instalacion_nueva(tmp_path, monkeypatch)
    cfg.idioma = idioma
    _casa(monkeypatch, casa)
    _tienda(casa)
    preinstalar_plugins(cfg, lambda _: None)
    return cfg, ruta, store, casa


def _correr(
    tmp_path: Path,
    cfg: Config,
    ruta: Path,
    store: Store,
    modelo: Modelo,
    caso: str,
    ancho: int,
    tema: str = "light",
    marca: Path | None = None,
) -> dict[str, Any]:
    with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
        res = guion(
            "bienvenida_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[caso, str(ancho), tema, str(marca or "")],
        )
    assert res["errores"] == []
    return res


@pytest.mark.parametrize("tema", ["light", "dark"])
@pytest.mark.parametrize("ancho", [390, 375, 1280, 1440])
def test_el_recorrido_entero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, tema: str
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    buscar = bienvenida_proyectos.buscar

    def despacio(*a: Any) -> Any:  # para ver la pantalla mientras busca
        time.sleep(1.5)
        return buscar(*a)

    monkeypatch.setattr(bienvenida_proyectos, "buscar", despacio)
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=12)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "recorrido", ancho, tema)
    assert res["guia"] == 0 and res["botonInicio"]  # la guía espera y el botón se ve sin bajar
    assert res["contrasteEncima"] >= 4.5
    assert res["tituloBusca"] == "Buscando lo que ya tienes…" and res["espera"]
    assert res["tituloInicio"] == "Ya está todo conectado."
    assert res["hallados"] == ["claude", "codex", "proyectos"] and not res["atrasInicio"]
    assert res["altoAntes"] == res["altoDespues"]  # nada salta al encontrar lo siguiente
    assert "lo que hablaste no se guarda" in res["legal1"]
    # Lo que hay que saber antes de aceptar, a la vista; el detalle, plegado.
    assert res["legal2"].startswith("Envío partes de este proyecto, también trozos de código")
    assert "Claude (Anthropic)" in res["legal2"] and "puedo fallar" in res["legal2"]
    assert (
        "Va incluido en tu suscripción a Claude. Scroll Builder no cobra nada." in res["legal2"]
        and "Max" not in res["legal2"]
        and "de otras personas" in res["legal2"]
    )
    assert res["legalALaVista"] and res["botonAviso"] and ".env" in res["detalle"]
    assert res["tituloLeyendo"] == "Leyendo mi-tienda…"
    assert res["marcaAntes"] == "Los estoy preparando."  # la marca sale sin esperar a los objetivos
    assert res["colores"] >= 3 and res["botonMarca"]
    assert res["tituloEspera"] == "Pensando tus objetivos…"
    assert res["trasRecargar"] == "Pensando tus objetivos…"  # a mitad del análisis, se retoma
    assert res["botones"] == [
        "Aceptar los 3 y abrir mi Feed",
        "Aceptar 2 y descartar 1",
    ]
    assert res["botonFinal"] and res["inyectado"] == 0
    assert res["salidas"] == 1 and res["tituloAviso"] == "¿Analizo mi-tienda?"
    assert res["salidaConstruye"] == "Saltar" and not res["salidaFinal"]
    assert res["notaConstruye"]  # donde dice que se ha perdido la conexión, también a 375
    assert res["falta"].startswith("Una pasarela de pago conectada")
    # El estándar de DESIGN.md: seis tamaños de letra, tres radios (y el círculo) y dos letras.
    vistas = res["medidas"]
    assert set(vistas["letras"]) <= {"12px", "14px", "16px", "20px", "28px", "48px"}
    assert set(vistas["radios"]) <= {"8px", "16px", "999px", "50%"}
    assert set(vistas["familias"]) <= {"Inter", "JetBrains Mono"}
    if ancho == 390:  # el motivo, al pedirlo
        assert res["ver"] == [False, True]
    assert res["guardados"] == "2 objetivos guardados" and res["vistaObjetivos"] == "objetivos"
    assert res["sinCartas"] == 0 and res["logoPost"] == 1
    assert res["marcaPost"].startswith("Barro y Casa")
    assert res["rotuloPaso"].endswith(" · Primer paso")
    assert res["conversaciones"] == 1
    assert res["tresALaVista"] and res["legibles"]
    assert res["posts"] == ["marca", "primer_paso"]
    assert res["sinMarca"] == ["primer_paso"]
    assert res["otraVez"] == 0  # recargar no la vuelve a sacar
    metas = sorted(d["data"]["title"] for d in store.list("goals"))
    assert metas == ["<img src=x onerror=alert(1)>", "Cobrar un pedido corregido"]
    paso = PROPUESTA["primer_paso"]
    assert len(modelo.prompts) == 1
    de_donde, titulo, porque = modelo.prompts[0].split("\n\n")
    assert de_donde.startswith("Este primer paso lo propuso un análisis de mi proyecto.")
    assert "enviar algo fuera, pregúntame y espera mi respuesta, aunque otra regla" in de_donde
    assert de_donde.endswith("Si te falta un dato que solo sé yo, pregúntamelo.")
    assert [titulo, porque] == [paso["titulo"], paso["porque"]]


@pytest.mark.parametrize("ancho", [375, 390, 1280])
@pytest.mark.parametrize("cuantos", [5, 6, 12])
def test_elegir_entre_muchos_proyectos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cuantos: int, ancho: int
) -> None:
    """Si salen más de cinco de golpe, no se llega a alguno paginando o buscando, el foco se pierde
    o la pantalla salta de alto."""
    cfg, ruta, store, casa = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    # Ya hay dos (`mi-tienda` y `blog`).
    nombres = ["Canción-app"] + [f"web-{n}" for n in range(cuantos - 3)]
    for nombre in nombres:
        (casa / "proyectos" / nombre / ".git").mkdir(parents=True)
    res = _correr(tmp_path, cfg, ruta, store, Modelo(store, [None], 0), "lista", ancho)
    assert res["plan"] == "Sesión iniciada"
    assert res["hallados"].startswith(f"{cuantos} proyectos")
    assert res["titulo"] == "Selecciona 1 proyecto"
    assert res["vistos"] == cuantos and res["filas"] == 5
    assert res["sobra"] == 0
    if cuantos == 5:
        assert res["controles"] == 0
        return
    paginas = 2 if cuantos == 6 else 3
    assert res["controles"] == 2
    assert res["paginas"] == [f"{n} de {paginas}" for n in range(1, paginas + 1)]
    assert res["recuento"] == f"{cuantos} proyectos"
    assert res["apagado"] == [True, "1"]
    assert res["focoAlPaginar"] == "siguiente" and res["atras"] == f"{paginas - 1} de {paginas}"
    # La página se dice al pasarla, y no al escribir.
    assert res["dichas"] == ["", f"{paginas - 1} de {paginas}", ""]
    assert res["tildes"] == ["Canción-app"] and res["porRuta"] == ["mi-tienda"]
    assert res["alBuscar"] == "1 de 1" and res["focoAlBuscar"] == "filtro"
    assert res["nada"] == [0, "Ningún proyecto coincide con lo que buscas."]
    assert len(set(res["altos"])) == 1
    assert res["sinDesbordar"]
    assert res["elegido"] == "¿Analizo Canción-app?"


def test_en_ingles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg, ruta, store, casa = _preparar(tmp_path, monkeypatch, idioma="en")
    _agentes(monkeypatch)
    for n in range(4):  # más de cinco: sale el buscador y las páginas
        (casa / "proyectos" / f"web-{n}" / ".git").mkdir(parents=True)
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=0.2)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "ingles", 390)
    assert res["inicio"] == [
        "Everything is already connected.",
        "Signed in",
        "Choose a project",
    ]
    assert res["legal1"].startswith("I look at your git folders")
    assert res["legal1"].endswith("without storing or sending them.")
    assert res["lista"] == [
        "Select 1 project",
        "Yours first, newest to oldest.",
        "Search by name or folder",
        "6 projects",
        "\u2039 Previous",
        "1 of 2",
        "Next \u203a",
        "Pages",
    ]
    assert res["legal2"].startswith("I send parts of this project, including bits of code")
    assert res["boton"] == "Accept all 3 and open my Feed"
    assert res["posts"] == ["marca", "primer_paso"]


@pytest.mark.parametrize("idioma", ["es", "en"])
@pytest.mark.parametrize("ancho", [375, 390, 1280])
def test_sin_proyectos_y_saltarla(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, idioma: str
) -> None:
    """Sin proyectos con git se elige una carpeta y se crea otra pulsando, sin escribir una ruta; un
    nombre suelto no llega al permiso."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "sin-claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "sin-codex"))
    cfg, ruta, store, casa = instalacion_nueva(tmp_path, monkeypatch)
    for repo in casa.rglob(".git"):
        repo.rmdir()
    # Más de cinco, fuera y dentro, como en cualquier ordenador: con dos todo cabe y no se mide nada.
    for nombre in ("recibos", "tienda", "trabajo", "ventas", "viajes"):
        (casa / nombre).mkdir()
        (casa / "proyectos" / nombre).mkdir()
    cfg.idioma = idioma
    _agentes(monkeypatch)
    _casa(monkeypatch, casa)
    modelo = Modelo(store, [None], 0)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "vacio", ancho, marca=Path(idioma))
    es = idioma == "es"
    assert res["tituloInicio"] == (
        "Claude Code ya está conectado." if es else "Claude Code is already connected."
    )
    assert res["vacio"] == ("¿Dónde está tu proyecto?" if es else "Where is your project?")
    assert res["carpetas"] == ["notas", "proyectos", "recibos", "tienda", "trabajo"]
    assert not res["sinEscribir"]
    # Todo cabe sin desplazar, «Escribir la ruta» incluida, también dentro de una carpeta.
    assert res["sobra"] == [0, 0] and res["rutaALaVista"]
    # El aviso y «Crear la carpeta» se ven tal cual, con el botón y con Intro.
    assert res["sueltoCabe"] == [0, True]
    assert res["plegado"] and res["sueltoDentro"] == [0, True]
    # Un solo botón, que sigue a lo escrito; sin rojo ni rótulos al lado.
    assert res["alEscribir"] == [res["ofrece"], 0]
    assert res["sinRinas"] == [0, 0, False]
    assert res["corregida"] == [0, 0, 0]
    assert res["coste"] == (
        "Va incluido en tu suscripción a Claude. Scroll Builder no cobra nada."
        if es
        else "It is included in your Claude subscription. Scroll Builder charges nothing."
    )
    assert res["sueltoBusca"] == [True, 0, True, True]
    assert res["avisoALaVista"] == [True, True] == res["crearALaVista"]
    assert res["botonCrear"] and res["principal"] == (
        "Crear una carpeta nueva" if es else "Create a new folder"
    )
    assert set(res["medidas"]["letras"]) <= {"12px", "14px", "16px", "20px", "28px", "48px"}
    assert set(res["medidas"]["radios"]) <= {"8px", "16px", "999px", "50%"}
    # «sock shop» escrito a mano: se queda en la pantalla y ofrece crearla.
    assert res["suelto"][0] == res["vacio"] and res["suelto"][2] == 0
    assert res["suelto"][1].startswith("¿Es nueva?" if es else "Is it new?")
    assert "sock shop" in res["ofrece"]
    assert res["dentro"] == "~/proyectos"
    assert res["subir"] == ("\u2039 Subir" if es else "\u2039 Up")
    assert res["una"] == ("1 carpeta" if es else "1 folder")
    assert res["principalSuelto"] == res["ofrece"]
    # Vacía: ni «analizar» ni el aviso de código y claves; solo se dice que sale su nombre.
    assert res["tituloAviso"] == (
        "¿Te propongo objetivos para notas?" if es else "Shall I suggest goals for notas?"
    )
    assert res["repetida"].startswith("Ya hay algo" if es else "Something already")
    assert "sock shop" in res["tituloNueva"] and (casa / "sock shop").is_dir()
    assert res["permisoVacia"][0].startswith(
        "La carpeta está vacía" if es else "The folder is empty"
    )
    assert res["permisoVacia"][1:] == ["Proponer objetivos" if es else "Suggest goals", 0]
    assert res["yaConAlgo"][0] == ("¿Analizo sock shop?" if es else "Shall I analyse sock shop?")
    assert res["yaConAlgo"][1].startswith("Envío partes" if es else "I send parts")
    assert res["escrita"] == res["tituloAviso"]
    assert res["guia"] == 1  # la guía, después
    assert res["otraVez"] == 0 and res["conEnlace"] == 1


def test_con_un_plan_que_cobra_por_uso_no_se_dice_que_va_incluido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "sin-claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "sin-codex"))
    cfg, ruta, store, casa = instalacion_nueva(tmp_path, monkeypatch)
    for repo in casa.rglob(".git"):
        repo.rmdir()
    for nombre in ("recibos", "tienda", "trabajo", "ventas", "viajes"):
        (casa / nombre).mkdir()
        (casa / "proyectos" / nombre).mkdir()
    # Sus capturas, aparte: con el mismo nombre pisaban las de una suscripción.
    monkeypatch.setenv("BANDEJA_CAPTURAS", str(carpeta_capturas(tmp_path) / "enterprise"))
    _agentes(monkeypatch, plan="Enterprise")
    _casa(monkeypatch, casa)
    modelo = Modelo(store, [None], 0)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "vacio", 375, marca=Path("es"))
    assert res["coste"].startswith("Puede que se pague")


@pytest.mark.parametrize("recarga", ["sigue", "recarga"])
def test_volver_a_analizar_una_carpeta_que_ya_no_esta_vacia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recarga: str
) -> None:
    """Se aceptó con la carpeta vacía y falló: si ya tiene algo, «Volver a analizar» enseña el
    permiso entero y no envía nada."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "sin-claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "sin-codex"))
    cfg, ruta, store, casa = instalacion_nueva(tmp_path, monkeypatch)
    for repo in casa.rglob(".git"):
        repo.rmdir()
    _agentes(monkeypatch)
    _casa(monkeypatch, casa)
    modelo = Modelo(store, [None], 0)
    caso = Path(f"{recarga}|{casa / 'notas'}")
    res = _correr(tmp_path, cfg, ruta, store, modelo, "llena", 390, marca=caso)
    assert res["despues"][0] == "¿Analizo notas?"
    assert res["despues"][1].startswith("Envío partes")
    assert res["trasAtras"] == "¿Analizo notas?"
    assert modelo.analisis == 1


@pytest.mark.parametrize("ancho", [320, 375, 1280])
def test_sin_claude_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch, claude=False)
    res = _correr(tmp_path, cfg, ruta, store, Modelo(store, [None], 0.2), "sinclaude", ancho)
    # Dice qué hacer y nada más; seguir sin él está a mano.
    assert res["inicio"] == "Falta Claude Code." and res["codigo"].startswith("https://code.claude")
    assert res["nadaMas"] == 0 and res["principal"] == "Instalar Claude Code"
    assert res["botonInicio"] and res["salidaSinClaude"]
    assert "lo que hablaste no se guarda" in res["legal1"]  # también ha buscado
    assert res["titulo"] == "Tengo tu marca. Faltan los objetivos."
    assert res["objetivos"] == 0
    assert res["posts"] == ["marca"]
    assert store.list("goals") == []


def test_analisis_fallido_y_otra_vez(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    modelo = Modelo(store, ["esto no es JSON", json.dumps(PROPUESTA)], espera=0.2)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "fallo", 390)
    assert res["titulo"] == "Tengo tu marca. Faltan los objetivos."
    assert "no puedo usar" in res["error"]
    assert res["despues"] == "Tres objetivos para empezar." and res["objetivos"] == 3


@pytest.mark.parametrize("ancho", [375, 1280])
def test_un_proyecto_sin_marca_recibe_una_propuesta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    marca = {"colores": ["#112233", "#445566"], "fuentes": ["Lora"]}
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=9, marca=json.dumps(marca))
    res = _correr(tmp_path, cfg, ruta, store, modelo, "sinmarca", ancho)
    assert res["rotulo"] == "Marca propuesta por Claude" and res["inicial"] == "B"
    assert res["sinEsperar"] == 1
    # El logo dibujado llega solo, se dice de quién es y se puede pedir otro.
    assert res["dibujo"].startswith("Marca propuesta por Claude") and res["otroLogo"]
    assert "No me ha salido" not in res["linea"]
    assert res["antes"] == res["despues"] and res["trasFallar"]
    assert res["pregunta"] == "¿Te quedas con esta marca?"
    assert res["trasMejorar"] == ["primer_paso"] and res["trasAhoraNo"] == 0


@pytest.mark.parametrize("ancho", [390, 1280])
def test_el_logo_que_llega_tarde_sale_en_el_feed_sin_recargar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    marca = {"colores": ["#112233", "#445566"], "fuentes": ["Lora"]}
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=0, marca=json.dumps(marca))
    modelo.tarda_logo = 12
    res = _correr(tmp_path, cfg, ruta, store, modelo, "logotarde", ancho)
    assert res["alEntrar"] == 0  # llegó al Feed antes que el logo
    assert res["pintado"] and res["foco"]  # sale solo y no quita el foco de donde estaba
    assert res["consultas"] == 0


@pytest.mark.parametrize("ancho", [390, 1280])
def test_quien_ya_la_usa_no_la_ve_y_un_proyecto_con_objetivos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    cfg, ruta, store, casa = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    cfg.scopes["tienda"] = ScopeCfg(name="Tienda", repo=casa / "proyectos/mi-tienda")
    objetivos.crear(store, "tienda", "Abrir la tienda", "mes")
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=0.2)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "yausa", ancho)
    assert res["sola"] == 0  # con un proyecto no sale
    assert res["conEnlace"] == 1
    assert res["antes"].endswith("al que ya tenías.")
    assert res["despues"] == 0
    assert len(store.list("goals")) == 4


def test_con_una_copia_vieja_de_la_app_vacia_no_sale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, ruta, store, casa = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    modelo = Modelo(store, [None], 0)
    ya = tmp_path / "ya"

    def desde_otro_equipo() -> None:
        for _ in range(600):
            if ya.exists():
                cfg.scopes["tienda"] = ScopeCfg(name="Tienda", repo=casa / "proyectos/mi-tienda")
                modelo.new_session("tienda", "Hola", None, "")
                return
            time.sleep(0.05)

    hilo = threading.Thread(target=desde_otro_equipo, daemon=True)
    hilo.start()
    res = _correr(tmp_path, cfg, ruta, store, modelo, "copia", 390, marca=ya)
    assert res["bv"] == 0


@pytest.mark.parametrize("caso", ["espacio", "sinred"])
def test_no_sale_sola_con_un_espacio_ni_sin_saber_si_esta_vacia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caso: str
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    res = _correr(tmp_path, cfg, ruta, store, Modelo(store, [None], 0), caso, 1280)
    assert res["bv"] == 0


@pytest.mark.parametrize("caso", ["medias", "respuesta", "pestanas"])
def test_un_proyecto_ya_anadido_no_la_para(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caso: str
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=0.2)
    res = _correr(tmp_path, cfg, ruta, store, modelo, caso, 1280)
    assert res["objetivos"] == 3 and len(cfg.scopes) == 1
    if caso != "pestanas":
        assert res["titulo"] == "¿Analizo mi-tienda?"


def test_dos_proyectos_seguidos_y_respuestas_tardias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si lo que quedó a medias en un proyecto apaga el botón del siguiente, o una respuesta que
    llega tarde cambia de proyecto o saca a la persona de donde está escribiendo."""
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    marca = json.dumps({"colores": ["#112233", "#445566"], "fuentes": ["Lora"]})
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=0.2, marca=marca)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "dos", 1280)
    assert res["sinRestos"] == "" and res["segundo"]
    assert res["tarde"].startswith("¿Analizo") and "blog" not in res["tarde"].lower()
    assert res["seguir"] == 0
    assert res["escribiendo"] == ["¿Dónde está tu proyecto?", "~/notas", "ruta"]
    assert res["ruta"] == "~/notas"
    assert res["repite"] == ["Buscando lo que ya tienes…", True] == res["desdeElPrincipio"]


def test_si_aceptar_falla_siempre_hay_salida(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=0.2)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "atascada", 390)
    assert res["salida"] == "Saltar" and res["trasRecargar"] == "Saltar"
    assert res["fuera"] == 0 and res["otraVez"] == 0
    assert [d["data"]["title"] for d in store.list("goals")] == [
        PROPUESTA["objetivos"][0]["titulo"]
    ]


@pytest.mark.parametrize(("ancho", "alto"), [(1280, 800), (390, 844), (375, 667)])
def test_el_aviso_de_la_prueba_se_ve_tambien_en_la_bienvenida(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, alto: int
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    cfg.aviso_fijo = AVISO
    modelo = Modelo(store, [None], 0.2)
    with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
        res = guion(
            "aviso_fijo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[str(ancho), str(alto)],
        )
    bien = {"visible": True, "debajo": True, "cabe": True}
    assert res == {"errores": [], "bienvenida": bien, "app": bien}


@pytest.mark.parametrize("ancho", [390])
def test_si_el_pc_no_contesta_lo_dice_y_deja_reintentar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    """Si una petición sin respuesta deja la bienvenida esperando para siempre, o su respuesta
    tardía la mueve, o reintentar repite un objetivo."""
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=0.2)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "mudo", ancho)
    assert res["inicio"] == ["No puedo mirar tu ordenador.", "Tu ordenador no contesta."]
    assert res["analizar"] == ["Tu ordenador no contesta.", True]
    assert res["mudo"] == ["Tu ordenador no contesta.", True]
    assert res["tarde"] == ["¿Analizo mi-tienda?", "Tres objetivos para empezar."]
    assert res["aceptar"] == ["Tu ordenador no contesta.", "Saltar"]
    assert len(store.list("goals")) == 3


def test_un_pc_lento_en_contestar_no_se_da_por_perdido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si los programas tardan más que el límite de las demás peticiones, la bienvenida corta una y
    otra vez y no pasa de la primera pantalla."""
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)

    def despacio(_: str) -> dict[str, Any]:
        time.sleep(25)
        return {"instalado": True, "sesion": True}

    monkeypatch.setattr(agentes, "_claude", despacio)
    monkeypatch.setattr(agentes, "_codex", lambda *_: {"instalado": True, "sesion": True})
    monkeypatch.setattr(agentes, "_cache", {})
    res = _correr(tmp_path, cfg, ruta, store, Modelo(store, [None], 0), "lento", 390)
    assert res["titulo"] == "Ya está todo conectado."


def test_reintentar_analizar_no_gasta_plan_dos_veces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el análisis acabó pero su respuesta se perdió, reintentar lanza otro."""
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch)
    _agentes(monkeypatch)
    modelo = Modelo(store, [json.dumps(PROPUESTA)], espera=0.2)
    res = _correr(tmp_path, cfg, ruta, store, modelo, "perdida", 390)
    assert res["objetivos"] == 3
    assert modelo.analisis == 1
