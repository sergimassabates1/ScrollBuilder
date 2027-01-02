"""Crear un proyecto hablando, en el navegador: cada paso cabe y su botón se ve, en los anchos,
temas e idiomas, con teclado, sin movimiento, sin conexión y con Claude fallando.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import asyncio
import shutil
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_proyecto_hablado import leido
from test_proyecto_marca import marca_dicha, pagina, svg
from test_web_bienvenida_navegador import _preparar
from test_web_dictado_repaso_navegador import OidoConRepaso

from bandeja import analisis, i18n, logo_dibujado, objetivos, proyecto_nuevo
from bandeja.config import Config
from bandeja.extensiones import registro_de
from bandeja.proyecto_nuevo.hablado import Borrador
from bandeja.store import Store

pytestmark = requiere_playwright

COLORES = ["#1f5c38", "#f2ead8", "#a63a0a"]
TEXTOS = {
    "es": (
        "Taller Norte",
        "Bicis hechas a mano en el barrio",
        "vender veinte bicis hechas a mano cada mes",
        "tener una web donde reservar la revisión",
        "abrir el taller del barrio los sábados",
    ),
    "en": (
        "North Workshop",
        "Handmade bikes for the neighbourhood",
        "sell twenty handmade bikes every month",
        "have a website where people book a check-up",
        "open the neighbourhood workshop on Saturdays",
    ),
}


class Modelo(RunnerFalso):
    def __init__(self, store: Store, respuestas: list[str | None]) -> None:
        super().__init__(store)
        self.respuestas = respuestas

    async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str | None:
        await asyncio.sleep(1.2)
        if sistema == logo_dibujado.SISTEMA_LOGO:
            return svg("#f2ead8")
        if sistema.startswith("Completas la marca"):
            return marca_dicha()
        if sistema.startswith("Escribes la primera página"):
            return pagina()
        return self.respuestas.pop(0)


def _probar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, tema: str, idioma: str
) -> tuple[dict[str, Any], Config, Store]:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, idioma)
    nombre, idea, *metas = TEXTOS[idioma]
    otro = {"nombre": "Tienda", "idea": "La tienda", "origen": "cero", "tipo": "empresa"}
    proyecto_nuevo.crear(store, cfg, ruta, otro)  # para que haya a qué unirlo
    primero = leido(nombre=nombre, idea=idea, colores=COLORES)
    modelo = Modelo(store, [primero, leido(objetivos=metas), None, leido(idea=idea)])
    try:
        with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
            res = guion(
                "proyecto_nuevo_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=150,
                extra=[str(ancho), tema, idioma],
            )
    finally:
        i18n.fijar("es")
    assert res["errores"] == []
    return res, cfg, store


@pytest.mark.parametrize("idioma", ["es", "en"])
@pytest.mark.parametrize("tema", ["light", "dark"])
@pytest.mark.parametrize("ancho", [390, 375, 1280])
def test_de_la_pregunta_al_proyecto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, tema: str, idioma: str
) -> None:
    res, cfg, store = _probar(tmp_path, monkeypatch, ancho, tema, idioma)
    es = idioma == "es"
    nombre, _, meta, *_ = TEXTOS[idioma]
    # Paso 1: solo la pregunta, la línea de apoyo y la caja.
    assert res["botones1"] == 0
    assert res["paso1"].split("\n")[0] == (
        "¿Qué quieres crear?" if es else "What do you want to create?"
    )
    assert len([x for x in res["paso1"].split("\n") if x]) == 2
    casa = "tu carpeta personal" if es else "your home folder"
    inicio = "Se guardará en" if es else "It will be saved in"
    assert res["destino"] == f"{inicio} {casa}, {'en' if es else 'in'} “{nombre}”"
    assert res["destinoLinea"]
    assert res["vistos"] == [2, "1 más" if es else "1 more"] and res["botonConTodos"]
    assert ("Unido a Tienda" if es else "Linked to Tienda") in res["unido"]
    assert res["pequenos"] == [] and res["opciones"] == [2, True] and res["centrado"] < 3
    # Con sitio, el objetivo se lee entero (dos líneas); sin él, una.
    assert ancho != 390 or res["lineas"] == [2, False], res["lineas"]
    for clave in (
        "cabeUnido",
        "cabe1",
        "cabe2",
        "cabe2b",
        "cabeFallo",
        "cabeElegir",
        "cabeHoja",
        "cabe2e",
        "sinLogo",
        "cabe4",
        "plegada",
    ):
        assert res[clave], clave
    assert res["sinRed"][1] == "Taller Norte" and res["sinRed"][0]
    assert res["boton2"] == ("Crear logo y marca" if es else "Create logo and brand")
    assert res["boton4"] == ("Crear proyecto" if es else "Create project")
    assert res["nombre"] == nombre and res["muestras"] == 3
    assert ("supuesto" if es else "assumed") in res["pildoras"]
    assert res["pregunta1"].startswith("¿Qué quieres conseguir" if es else "What do you want")
    assert res["pregunta2"].startswith("¿Es una empresa" if es else "Is it a business")
    assert res["tipo"] == ("Empresa" if es else "Company")
    assert res["movimiento"] != "none" and res["quieto"] == "none"
    assert res["sigueAbierta"] == 1 and res["foco"]
    assert res["recargado"] == [
        "Taller Sur" if es else "South Workshop",
        res["tipo"],
        2,
    ]  # el objetivo y la unión
    assert res["fallo"] and res["sinCarpeta"] and "mi-tienda" in res["carpeta"]
    assert res["limpio"] and not res["inerte"]
    sid = next(i for i, s in cfg.scopes.items() if s.name == res["recargado"][0])
    assert res["elegido"] == res["recargado"][0]
    # La tarjeta: el nombre, el primer objetivo y un botón que empieza por él.
    assert res["recargado"][0] in res["tarjeta"] and meta in res["tarjeta"]
    assert ("Empezar por aquí" if es else "Start here") in res["tarjeta"]
    assert not res["repo"] and res["cabeTarjeta"] <= 1 and res["contar"], res["cabeTarjeta"]
    assert "Tienda" in res["otra"] and "repo" not in res["otra"]
    assert res["sigue"] == [1, 1]
    assert res["envio"]["scope"] == sid and meta in res["envio"]["texto"]
    assert meta in res["hilo"]
    assert cfg.scopes[sid].repo.name == "mi-tienda"
    ficha = store.get("scopes", sid)
    assert ficha and ficha["data"]["origen"] == "empezado"
    # Pasa a «ya empezado» con su carpeta: la marca parte de la que la carpeta ya tiene.
    # La página recién guardada se aparta: aquí se compara con lo que la carpeta ya tenía.
    shutil.rmtree(cfg.scopes[sid].repo / "web")
    suyos = analisis.mirar(cfg.scopes[sid].repo).marca.colores
    assert suyos and ficha["data"]["identidad"]["colores"][: len(suyos[:3])] == suyos[:3]
    assert [g["data"]["title"] for g in store.list(objetivos.COLECCION)] == [meta]


def test_la_tarjeta_no_se_mueve_al_repintar_ni_envia_dos_veces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, "es")
    dicho = leido(nombre="Faro", idea="Un boletín", origen="cero", tipo="personal")
    motor = Borrador(store, cfg, Modelo(store, [dicho]), ruta)

    async def contar() -> None:
        motor.contar("Faro, un boletín")
        await motor.esperar()

    asyncio.run(contar())
    sid = motor.crear()["id"]
    with servidor(tmp_path, store, Modelo(store, []), registro_de(cfg), cfg=cfg) as url:
        res = guion(
            "proyecto_nuevo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=90,
            extra=["390", "light", "es", "recien"],
        )
    assert res["errores"] == []
    # Sin logo, web ni objetivo: el nombre y los dos botones.
    assert [x for x in res["texto"].split("\n") if x.strip()] == [
        "Faro",
        "Empezar por aquí",
        "Prefiero contarlo yo",
    ]
    assert res["quieta"] and res["pedidas"] == 0 and res["vuelta"]
    assert [e["scope"] for e in res["envios"]] == [sid]
    assert "abrir en mayo" in res["envios"][0]["texto"]


@pytest.mark.parametrize("ancho", [390, 375])
def test_creado_a_medias_se_dice_y_se_puede_abrir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, "es")

    bueno = Borrador._objetivos
    intentos: list[int] = []

    def roto(*args: Any) -> None:
        intentos.append(1)
        if len(intentos) < 3:  # al crear y al primer reintento
            raise OSError("disco lleno")
        bueno(*args)

    monkeypatch.setattr(Borrador, "_objetivos", roto)
    dicho = leido(nombre="Taller Norte", idea="Bicis", objetivos=["tener web"], colores=COLORES)
    modelo = Modelo(store, [dicho])
    with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
        res = guion(
            "proyecto_nuevo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[str(ancho), "light", "es", "medias"],
        )
    assert res["errores"] == [] and res["cabe"]
    assert "ya está creado" in res["dicho"] and "los objetivos" in res["dicho"]
    assert "tener web" in res["dicho"] and res["elegido"] == "Taller Norte"
    assert "Sigue sin poder guardarse." in res["sigue"] and "tener web" in res["sigue"]
    assert [g["data"]["title"] for g in store.list(objetivos.COLECCION)] == ["tener web"]


@pytest.mark.parametrize("ancho", [390, 1280])
def test_se_cuenta_hablando(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int) -> None:
    """El dictado del chat en esta pantalla; en el paso 1 el micro es la acción principal."""
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, "es")
    modelo = Modelo(store, [leido(nombre="Taller Norte", idea="Bicis", colores=COLORES)])
    registro = registro_de(cfg)
    with servidor(
        tmp_path,
        store,
        modelo,
        registro,
        cfg=cfg,
        config_ruta=ruta,
        transcriptor=OidoConRepaso(),
    ) as url:
        res = guion(
            "proyecto_nuevo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=180,
            extra=[str(ancho), "light", "es", "dictado"],
        )
    assert res["errores"] == []
    assert res["sinTexto"] == {"micro": res["acento"], "enviar": False}
    assert res["conTexto"]["micro"] != res["acento"] and res["conTexto"]["enviar"]
    assert res["anchoGrabando"] > 0.75
    assert res["dictado"] == "Hola, equipo. seguimos"
    assert res["paso2Micro"] != res["acento"] and "ola equipo" in res["paso2Dictado"]


@pytest.mark.parametrize("ancho", [390, 375])
def test_un_dictado_largo_se_repasa_por_lineas_enteras(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, "es")
    ficha = leido(
        nombre="Taller Norte",
        idea="Una empresa de bicis hechas a mano en el barrio.",
        objetivos=["Vender 20 bicis al mes"],
        colores=COLORES,
    )
    with servidor(
        tmp_path, store, Modelo(store, [ficha]), registro_de(cfg), cfg=cfg, config_ruta=ruta
    ) as url:
        res = guion(
            "proyecto_nuevo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[str(ancho), "light", "es", "largo"],
        )
    assert res["errores"] == []
    assert res["paso1"]["lineasEnteras"] and res["paso1"]["entero"]
    assert res["paso2"]["lineasEnteras"] and res["paso2"]["lineas"] >= 2
    assert res["paso2"]["sobra"] <= 1 and res["cabe"]


class SinSesion(Modelo):
    """Dos lecturas sin nada que sacar y, después, Claude Code sin la sesión iniciada."""

    async def resumir(self, texto: str, sistema: str, *_: Any, **kw: Any) -> str | None:
        if self.respuestas:
            return self.respuestas.pop(0)
        kw["medida"]["error"] = "Invalid API key · Please run /login"
        return None


def test_lo_que_atasca_se_dice_sin_callejones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, "es")
    modelo = SinSesion(store, ["{}", "{}"])
    with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
        res = guion(
            "proyecto_nuevo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=["390", "light", "es", "atascos"],
        )
    assert res["errores"] == []
    # Sin nada que sacar no se ofrece releer lo mismo: se cuenta más.
    assert res["sinDatos"] == {"reintentar": 0}
    # La orden va aparte, sin las comillas de escribir código a la vista.
    assert res["sinSesion"]["orden"] == "claude auth login"
    assert "`" not in res["sinSesion"]["texto"] and res["sinSesion"]["reintentar"] == 1
    assert res["cabe"]


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_sin_sesion_con_dos_objetivos_tambien_cabe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, idioma: str
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, idioma)
    nombre, idea, *metas = TEXTOS[idioma]
    ficha = leido(nombre=nombre, idea=idea, colores=COLORES, objetivos=metas[:2])
    modelo = SinSesion(store, [ficha])
    try:
        with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
            res = guion(
                "proyecto_nuevo_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=120,
                extra=["375", "light", idioma, "sesion"],
            )
    finally:
        i18n.fijar("es")
    assert res["errores"] == []
    assert res["objetivos"] == 2 and res["sobra"] <= 1 and res["cabe"], res


@pytest.mark.parametrize("ancho", [390, 375])
def test_nada_sin_leer_o_sin_enviar_se_pierde_al_crear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, "es")
    ficha = leido(nombre="Faro", idea="Un boletín", colores=COLORES)
    # El primero se lee; lo segundo (escrito sin enviar) falla por dos veces.
    modelo = Modelo(store, [ficha, None, None])
    with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
        res = guion(
            "proyecto_nuevo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[str(ancho), "light", "es", "pendiente"],
        )
    assert res["errores"] == []
    assert res["antes"] == {"creado": False, "dicho": "y mil suscriptores", "caja": ""}
    assert res["cabe"] and res["crear"] == 0
    assert res["elegido"] == "Faro" and res["siguiente"] == ""
    assert store.list(objetivos.COLECCION) == []


@pytest.mark.parametrize(
    ("modo", "nombre"), [("vuelo", "Marea"), ("perdida", "Faro"), ("perdida-recarga", "Faro")]
)
def test_crear_espera_los_cambios_y_no_se_pierde_la_respuesta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, modo: str, nombre: str
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, "es")
    modelo = Modelo(store, [leido(nombre="Faro", idea="Un boletín", colores=COLORES)])
    with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
        res = guion(
            "proyecto_nuevo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=["390", "light", "es", modo],
        )
    assert res["errores"] == [] and res["elegido"] == nombre
    assert [s.name for s in cfg.scopes.values()] == [nombre]


@pytest.mark.parametrize("ancho", [390, 375])
def test_los_objetivos_que_no_caben_se_dicen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, "es")
    metas = [*(f"meta {n}" for n in range(20)), "abrir los sábados"]
    modelo = Modelo(store, [leido(nombre="Faro", idea="Un boletín", objetivos=metas)])
    with servidor(tmp_path, store, modelo, registro_de(cfg), cfg=cfg, config_ruta=ruta) as url:
        res = guion(
            "proyecto_nuevo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[str(ancho), "light", "es", "tope"],
        )
    assert res["errores"] == []
    assert res["dicho"] == "Caben 20 objetivos. No he apuntado: abrir los sábados"
    assert res["destinoLinea"]


@pytest.mark.parametrize("caso", ["objetivo", "descartar", "volver", "a-mano"])
def test_la_tarjeta_envia_lo_que_ensena_y_una_sola_vez(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caso: str
) -> None:
    cfg, ruta, store, _ = _preparar(tmp_path, monkeypatch, "es")
    dicho = leido(nombre="Faro", idea="Un boletín", origen="cero", tipo="personal")
    motor = Borrador(store, cfg, Modelo(store, [dicho]), ruta)

    async def contar() -> None:
        motor.contar("Faro, un boletín")
        await motor.esperar()

    asyncio.run(contar())
    sid = motor.crear()["id"]
    with servidor(tmp_path, store, Modelo(store, []), registro_de(cfg), cfg=cfg) as url:
        res = guion(
            "proyecto_nuevo_tarjeta_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=90,
            extra=[caso],
        )
    assert res["errores"] == []
    if caso == "objetivo":
        assert "Objetivo: abrir en mayo" in res["visto"]
        assert "abrir en mayo" in res["envios"][0]["texto"]
    elif caso == "descartar":
        assert res["guardado"] and res["alVolver"] and not res["trasDescartar"]
    else:
        assert [e["scope"] for e in res["envios"]] == [sid]
        assert res["alVolver"] if caso == "volver" else res["caja"] == ""


@pytest.mark.parametrize("con_tarjeta", [True, False])
def test_mientras_llega_la_tarjeta_el_texto_no_parpadea(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, con_tarjeta: bool
) -> None:
    cfg, ruta, store, casa = _preparar(tmp_path, monkeypatch, "es")
    if con_tarjeta:
        dicho = leido(nombre="Faro", idea="Un boletín", origen="cero", tipo="personal")
        motor = Borrador(store, cfg, Modelo(store, [dicho]), ruta)

        async def contar() -> None:
            motor.contar("Faro, un boletín")
            await motor.esperar()

        asyncio.run(contar())
        motor.crear()
    else:
        cuerpo = {"nombre": "Faro", "origen": "cero", "tipo": "personal", "idea": "Un boletín"}
        proyecto_nuevo.crear(store, cfg, ruta, {**cuerpo, "madre": str(casa)})
    with servidor(tmp_path, store, Modelo(store, []), registro_de(cfg), cfg=cfg) as url:
        res = guion(
            "proyecto_nuevo_tarjeta_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=90,
            extra=["retenida-con" if con_tarjeta else "retenida-sin"],
        )
    assert res["errores"] == []
    vistos = [res["antes"], res["alRepintar"]]
    if con_tarjeta:
        assert vistos == ["", ""]  # el texto no asoma antes que la tarjeta
    else:
        assert all("Claude trabajará en Faro" in v for v in vistos)
