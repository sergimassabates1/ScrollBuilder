"""«Crear logo y marca»: las piezas, lo que llega tarde, los objetivos propuestos y el proyecto."""

import asyncio
import contextlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from navegador import CLAVE, USUARIO, WEB, RunnerFalso
from starlette.testclient import TestClient
from test_proyecto_hablado import Modelo, leido
from test_proyecto_nuevo import Equipo, casa

from bandeja import analisis, logo_dibujado, objetivos, proyecto_nuevo, uso
from bandeja.app import crear_app
from bandeja.auth import Auth
from bandeja.bienvenida import Bienvenida
from bandeja.config import cargar_config
from bandeja.extensiones import ErrorHttp, registro_de
from bandeja.instalar import preinstalar_plugins
from bandeja.plugins import Plugins
from bandeja.proyecto_nuevo import hablado, marca
from bandeja.proyecto_nuevo.hablado import Borrador
from bandeja.runner import Runner
from bandeja.store import VersionConflict

__all__ = ["casa"]
FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
COLORES = ["#1a2b3c", "#000000", "#ffffff"]
OTROS = ["#aa3300", "#111111", "#fafafa"]
TODO_LISTO = {"colores": "listo", "logo": "listo", "web": "listo"}


def svg(color: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        f'<rect width="100" height="100" fill="#1f5c38"/><circle cx="50" cy="50" r="24" '
        f'fill="{color}"/></svg>'
    )


def marca_dicha(
    colores: list[str] = OTROS, objetivos_: tuple[str, ...] = ("Abrir una lista de espera",)
) -> str:
    return json.dumps({"colores": colores, "fuente": "Inter", "objetivos": list(objetivos_)})


def pagina(titular: str = "Leer sin ruido", resto: str = "") -> str:
    """Lo que contesta Claude al pedirle la página."""
    return (
        "<!doctype html><html lang=es><head><meta charset=utf-8><title>Faro</title><style>"
        "body{color:var(--oscuro)}.boton{background:var(--principal);color:var(--sobre-principal)}"
        '</style></head><body><header><span class="logo"></span><span class="nombre"></span>'
        f'</header><main><h1>{titular}</h1><p>Un boletín.</p><a class="boton" href="#">'
        f'Apuntarme</a>{resto}<svg viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" '
        'fill="var(--principal)"/></svg></main></body></html>'
    )


class Pintor(Modelo):
    """Contesta a cada pieza lo que le toque; `parar` la deja en el aire hasta `soltar`."""

    def __init__(self, ficha: str | None = None) -> None:
        super().__init__()
        self.ficha = ficha or leido(nombre="Faro", idea="Un boletín", colores=COLORES)
        self.colores: list[str | None] = [marca_dicha()]
        self.logos: list[str | None] = [svg("#ffffff")]
        self.webs: list[str | None] = []  # vacía, contesta una que sirve
        self.pausas: dict[str, asyncio.Event] = {}
        self.pedidos: list[tuple[str, str, dict[str, Any]]] = []

    def parar(self, pieza: str) -> None:
        self.pausas[pieza] = asyncio.Event()

    def soltar(self, pieza: str) -> None:
        self.pausas.pop(pieza).set()

    async def resumir(
        self, texto: str, sistema: str, scope: str | None = None, **como: Any
    ) -> str | None:
        pieza = (
            "logo"
            if sistema == logo_dibujado.SISTEMA_LOGO
            else "colores"
            if sistema.startswith("Completas la marca")
            else "web"
            if sistema.startswith("Escribes la primera página")
            else "ficha"
        )
        self.pedidos.append((pieza, texto, como))
        como["medida"]["modelUsage"] = {"sonnet": {"inputTokens": 10, "outputTokens": 5}}
        cola = {
            "logo": self.logos,
            "colores": self.colores,
            "web": self.webs,
            "ficha": [self.ficha],
        }[pieza]
        # Lo que contesta se decide al pedirlo: lo que tarde no coge la respuesta del siguiente.
        dice = cola.pop(0) if cola else pagina() if pieza == "web" else None
        if pausa := self.pausas.get(pieza):
            await pausa.wait()
        return dice


def _motor(casa: Path, modelo: Pintor | None = None) -> tuple[Equipo, Borrador, Pintor]:
    equipo = Equipo(casa)
    modelo = modelo or Pintor()
    return equipo, Borrador(equipo.store, equipo.cfg, modelo, equipo.ruta), modelo


async def _listo(motor: Borrador) -> str:
    motor.contar("Faro, un boletín")
    await motor.esperar()
    visto = motor.leer()
    assert visto
    return str(visto["id"])


async def _girar(motor: Borrador, hasta: Any) -> None:
    for _ in range(400):
        visto = motor.leer()
        if hasta(visto):
            return
        await asyncio.sleep(0.01)
    raise AssertionError(motor.leer())


def _solo_falta_el_logo(visto: Any) -> bool:
    return [p["estado"] for p in visto["marca"]["piezas"]] == ["listo", "haciendo", "listo"]


def _estados(motor: Borrador) -> dict[str, str]:
    visto = motor.leer()
    assert visto and visto["marca"]
    return {p["id"]: p["estado"] for p in visto["marca"]["piezas"]}


def _logo(motor: Borrador) -> str:
    ruta = motor.logo_borrador()
    assert ruta
    return ruta.read_text()


def test_las_tres_piezas_con_sonnet_bajo_sin_herramientas_y_con_consumo(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        motor.marca(bid, "crear")  # un segundo toque no la rehace
        await motor.esperar_marca()

    asyncio.run(ir())
    assert _estados(motor) == TODO_LISTO
    piezas = [p for p, _, _ in modelo.pedidos]
    assert sorted(piezas) == ["colores", "ficha", "logo", "web"]
    for _, _, como in modelo.pedidos:
        assert (como["modelo"], como["esfuerzo"]) == ("sonnet", "low")
    visto = motor.leer()
    # Los colores que ya se veían en el paso 2 no cambian solos.
    assert visto and visto["colores"] == COLORES
    assert [(p["texto"], p["aceptado"]) for p in visto["propuestos"]] == [
        ("Abrir una lista de espera", False)
    ]
    assert len(equipo.store.list("gastos")) == 4
    assert equipo.store.list("goals") == [] and list(equipo.cfg.scopes) == []


def test_el_runner_de_verdad_dibuja_sin_herramientas(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    apuntado = casa / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(apuntado))
    monkeypatch.setenv("FAKE_CLAUDE_RESULTADO", leido(nombre="Faro", idea="Un boletín"))
    equipo = Equipo(casa)
    motor = Borrador(equipo.store, equipo.cfg, Runner(equipo.store, equipo.cfg, claude_bin=FAKE))

    async def ir() -> None:
        bid = await _listo(motor)
        monkeypatch.setenv("FAKE_CLAUDE_RESULTADO", svg("#ffffff"))
        motor.marca(bid, "crear")
        await motor.esperar_marca()

    asyncio.run(ir())
    assert _estados(motor)["logo"] == "listo"
    for linea in apuntado.read_text().splitlines():
        argv = json.loads(linea)["argv"]
        assert argv[argv.index("--tools") + 1] == "" and "--allowedTools" not in argv
        assert argv[argv.index("--model") + 1] == "sonnet" and "--no-session-persistence" in argv


@pytest.mark.parametrize(
    "malo",
    [
        None,
        "no es un svg",
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><script/></svg>',
    ],
)
def test_si_una_pieza_falla_se_dice_y_solo_se_reintenta_esa(casa: Path, malo: str | None) -> None:
    _, motor, modelo = _motor(casa)
    modelo.logos = [malo, malo]

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        assert _estados(motor) == {**TODO_LISTO, "logo": "fallo"}
        assert motor.logo_borrador() is None
        modelo.logos, antes = [svg("#ffffff")], len(modelo.pedidos)
        motor.marca(bid, "reintentar")
        await motor.esperar_marca()
        assert [p for p, _, _ in modelo.pedidos[antes:]] == ["logo"]

    asyncio.run(ir())
    assert _estados(motor) == TODO_LISTO


def test_sin_cupo_no_se_pregunta(casa: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, motor, modelo = _motor(casa)

    async def ir() -> None:
        bid = await _listo(motor)
        vistos: list[str] = []
        monkeypatch.setattr(uso, "agotado", lambda _, m, *a: vistos.append(m) or True)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        assert vistos == ["sonnet"] * 3

    asyncio.run(ir())
    visto = motor.leer()
    assert visto and [p["motivo"] for p in visto["marca"]["piezas"]] == ["sin_cupo"] * 3
    assert [p for p, _, _ in modelo.pedidos] == ["ficha"]


def test_un_reinicio_a_mitad_se_dice_y_se_reintenta(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.parar("logo")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await _girar(motor, _solo_falta_el_logo)
        # Recargar: la misma app sigue dibujando.
        assert _estados(motor)["logo"] == "haciendo"
        nuevo = Borrador(equipo.store, equipo.cfg, Pintor(), equipo.ruta)
        assert _estados(nuevo) == {**TODO_LISTO, "logo": "fallo"}
        nuevo.marca(bid, "reintentar")
        await nuevo.esperar_marca()
        modelo.soltar("logo")
        await motor.esperar_marca()
        assert _estados(nuevo) == TODO_LISTO

    asyncio.run(ir())


def test_otra_marca_rehace_colores_y_un_logo_distinto(casa: Path) -> None:
    _, motor, modelo = _motor(casa)

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        primera, antes = motor.leer()["marca"]["id"], _logo(motor)  # type: ignore[index]
        modelo.colores = [marca_dicha(COLORES), marca_dicha(OTROS)]  # la primera repite
        modelo.logos = [svg("#ffffff"), svg("#000000")]  # y el logo también
        modelo.parar("colores")
        motor.marca(bid, "otra", primera)
        motor.marca(bid, "otra", primera)  # doble toque: con el id de la anterior no hace nada
        await asyncio.sleep(0.05)
        # La de antes sigue ahí mientras tanto.
        assert _logo(motor) == antes
        modelo.soltar("colores")
        await motor.esperar_marca()
        assert _logo(motor) != antes
        visto = motor.leer()
        assert visto and visto["colores"] == OTROS and visto["marca"]["id"] != primera
        pedidos = [(p, t) for p, t, _ in modelo.pedidos]
        assert sum(p == "logo" for p, _ in pedidos) == 3
        ultimo = pedidos[-1][1]
        # El logo nuevo se pide con los colores nuevos y sabiendo cuál no repetir.
        assert OTROS[0] in ultimo and "quiere otro" in ultimo

    asyncio.run(ir())


def test_lo_que_la_persona_toca_manda_sobre_lo_que_llega(casa: Path) -> None:
    _, motor, modelo = _motor(casa)
    mios = ["#123456", "#000000", "#ffffff"]

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        modelo.colores, modelo.logos = [marca_dicha(OTROS)], [svg("#000000")]
        modelo.parar("colores")
        motor.marca(bid, "otra", motor.leer()["marca"]["id"])  # type: ignore[index]
        await asyncio.sleep(0.05)
        motor.cambiar({"colores": mios})
        modelo.soltar("colores")
        await motor.esperar_marca()

    asyncio.run(ir())
    visto = motor.leer()
    assert visto and visto["colores"] == mios


def test_lo_que_llega_de_un_borrador_descartado_no_toca_el_nuevo(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.parar("logo")
    modelo.parar("colores")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await asyncio.sleep(0.05)
        motor.descartar()
        otro = await _listo(motor)
        assert otro != bid
        modelo.soltar("logo")
        modelo.soltar("colores")
        await motor.esperar_marca()

    asyncio.run(ir())
    visto = motor.leer()
    assert visto and visto["marca"] is None and visto["propuestos"] == []
    assert not list((equipo.cfg.data_dir / "proyecto_nuevo").glob("*"))


def test_al_crear_quedan_logo_colores_y_solo_los_objetivos_aceptados(casa: Path) -> None:
    ficha = leido(
        nombre="Faro", idea="Un boletín", objetivos=["publicar cada lunes"], colores=COLORES
    )
    equipo, motor, modelo = _motor(casa, Pintor(ficha))
    modelo.colores = [marca_dicha(objetivos_=("Abrir una lista de espera", "Elegir un tema"))]
    caja = Plugins(equipo.cfg.data_dir)

    preinstalar_plugins(equipo.cfg, lambda _: None)

    async def ir() -> str:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        return bid

    bid = asyncio.run(ir())
    visto = motor.leer()
    assert visto
    uno, dos = (p["id"] for p in visto["propuestos"])
    motor.cambiar({"propuesto": {"id": uno, "aceptado": True}})
    visto = motor.cambiar({"propuesto": {"id": dos, "aceptado": None}})  # descartado
    assert [p["id"] for p in visto["propuestos"]] == [uno]
    hecho = motor.crear(borrador=bid)
    assert hecho["faltan"] == [] and hecho["sinGuardar"] == []
    assert motor.crear(borrador=bid) == {**hecho, "creado": False}
    metas = sorted(equipo.store.list(objetivos.COLECCION), key=lambda g: g["data"]["order"])
    assert [g["data"]["title"] for g in metas] == [
        "publicar cada lunes",
        "Abrir una lista de espera",
    ]
    assert "Elegir un tema" not in json.dumps([equipo.store.get("proyecto_nuevo", f"creado-{bid}")])
    identidad = equipo.store.get("scopes", "faro")["data"]["identidad"]  # type: ignore[index]
    assert identidad["colores"] == COLORES and "Inter" in identidad["texto"]
    # En Ajustes se ve el logo; lo sirve la ruta aislada de la bienvenida.
    en_ajustes = equipo.ver("faro")["identidad"]["logo"]
    r = equipo.web.get(en_ajustes)
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert "sandbox" in r.headers["content-security-policy"]
    pieza = equipo.store.get("bienvenida", "faro")["data"]["piezas"][0]  # type: ignore[index]
    assert (pieza["estado"], pieza["marca"]["dibujado"]) == ("aceptada", True)
    assert pieza["marca"]["fuentes"] == ["Inter"]
    assert equipo.store.get("bienvenida", "faro")["data"]["descripcion"] == "Un boletín"  # type: ignore[index]
    assert [e["datos"]["para"] for e in caja.datos("lanza-tu-marca")["entregas"]] == ["faro"]
    assert {d["data"]["scope"] for d in equipo.store.list("gastos")} == {"faro"}
    assert not list((equipo.cfg.data_dir / "proyecto_nuevo").glob("*"))


def test_la_tarjeta_del_creado_se_completa_cuando_llega_el_logo(casa: Path) -> None:
    ficha = leido(nombre="Faro", idea="Un boletín", objetivos=["publicar", "crecer"])
    equipo, motor, modelo = _motor(casa, Pintor(ficha))

    async def ir() -> dict[str, Any]:
        await _creado_sin_logo(motor, modelo)
        a_medias = motor.tarjeta("faro")
        modelo.soltar("logo")
        await motor.esperar_marca()
        assert a_medias
        return a_medias

    a_medias = asyncio.run(ir())
    assert (a_medias["logo"], a_medias["esperando"]) == (None, True)
    entera = equipo.web.get("/api/proyecto-nuevo/tarjeta/faro").json()["recien"]
    assert (entera["name"], entera["objetivo"], entera["esperando"]) == ("Faro", "publicar", False)
    assert equipo.web.get(entera["logo"]).status_code == 200
    assert equipo.web.get(entera["web"]).status_code == 200
    # Con el primero hecho, el siguiente. Sin ninguno, sin objetivo.
    for queda in ("crecer", None):
        activos = [
            g for g in equipo.store.list(objetivos.COLECCION) if g["data"]["status"] == "activo"
        ]
        uno = min(activos, key=lambda g: g["data"]["order"])
        equipo.store.update(objetivos.COLECCION, uno["id"], {"status": "hecho"}, uno["version"])
        tarjeta = motor.tarjeta("faro")
        assert tarjeta and tarjeta["objetivo"] == queda


def test_sin_tarjeta_si_no_se_creo_hablando(casa: Path) -> None:
    equipo, motor, _ = _motor(casa)
    otro = {"nombre": "Tienda", "idea": "La tienda", "origen": "cero", "tipo": "empresa"}
    sid = proyecto_nuevo.crear(equipo.store, equipo.cfg, equipo.ruta, otro)["id"]
    assert motor.tarjeta(sid) is None
    r = equipo.web.get("/api/proyecto-nuevo/tarjeta/no-existe")
    assert (r.status_code, r.json()) == (200, {"recien": None})


def test_si_la_marca_no_se_guarda_el_proyecto_queda_y_se_completa(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    equipo, motor, _ = _motor(casa)
    bueno = Bienvenida._guardar_logo

    def roto(*_: Any) -> None:
        raise OSError("disco lleno")

    async def ir() -> str:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        return bid

    bid = asyncio.run(ir())
    monkeypatch.setattr(Bienvenida, "_guardar_logo", roto)
    hecho = motor.crear(borrador=bid)
    assert hecho["faltan"] == ["marca"] and "faro" in cargar_config(equipo.ruta).scopes
    monkeypatch.setattr(Bienvenida, "_guardar_logo", bueno)
    assert motor.completar(bid)["faltan"] == []
    assert Bienvenida(equipo.store, equipo.cfg, None).logo("faro")


def test_crear_mientras_dibuja_guarda_el_logo_cuando_llega(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.parar("logo")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await _girar(motor, lambda v: v["marca"]["piezas"][0]["estado"] == "listo")
        hecho = await asyncio.to_thread(motor.crear, False, bid)
        assert hecho["faltan"] == [] and motor.leer() is None
        assert not Bienvenida(equipo.store, equipo.cfg, None).logo("faro")
        otro = await _listo(motor)  # y empieza el siguiente
        modelo.soltar("logo")
        await motor.esperar_marca()
        assert motor.leer()["id"] == otro and motor.leer()["marca"] is None  # type: ignore[index]

    asyncio.run(ir())
    assert Bienvenida(equipo.store, equipo.cfg, None).logo("faro")
    assert equipo.ver("faro")["identidad"]["logo"]
    assert {d["data"]["scope"] for d in equipo.store.list("gastos")} == {"faro", ""}
    assert not list((equipo.cfg.data_dir / "proyecto_nuevo").glob("*"))


def test_un_proyecto_ya_quitado_no_se_da_por_bueno(casa: Path) -> None:
    equipo, motor, _ = _motor(casa)

    async def ir() -> str:
        return await _listo(motor)

    bid = asyncio.run(ir())
    motor.crear(borrador=bid)
    doc = equipo.store.get("scopes", "faro")
    assert doc
    equipo.store.update("scopes", "faro", {"fuera": True, "identidad": {}}, doc["version"])
    for intento in (lambda: motor.crear(borrador=bid), lambda: motor.completar(bid)):
        with pytest.raises(ErrorHttp) as e:
            intento()
        assert e.value.status == 409
    assert equipo.store.get("scopes", "faro")["data"]["identidad"] == {}  # type: ignore[index]


def test_un_proyecto_empezado_parte_de_la_marca_de_su_carpeta(casa: Path) -> None:
    mia = casa / "huerta"
    mia.mkdir()
    (mia / "logo.svg").write_text(svg("#abcdef"))
    (mia / "estilo.css").write_text(":root{--principal:#3f7d3a;--acento:#f0b429}\n")
    _, motor, modelo = _motor(
        casa, Pintor(leido(nombre="Huerta", idea="Cestas", origen="empezado", colores=COLORES))
    )

    async def ir() -> None:
        bid = await _listo(motor)
        motor.cambiar({"carpeta": "~/huerta"})
        motor.marca(bid, "crear")
        await motor.esperar_marca()

    asyncio.run(ir())
    visto = motor.leer()
    assert visto and visto["colores"][:2] == ["#3f7d3a", "#f0b429"]
    assert _logo(motor) == svg("#abcdef")
    assert "logo" not in [p for p, _, _ in modelo.pedidos]  # ya tenía: no se dibuja otro


def test_creado_antes_de_que_haya_colores_llegan_igual_que_el_logo(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa, Pintor(leido(nombre="Faro", idea="Un boletín")))
    modelo.parar("colores")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await asyncio.sleep(0.05)
        await asyncio.to_thread(motor.crear, False, bid)
        modelo.soltar("colores")
        await motor.esperar_marca()

    asyncio.run(ir())
    assert Bienvenida(equipo.store, equipo.cfg, None).logo("faro")
    identidad = equipo.store.get("scopes", "faro")["data"]["identidad"]  # type: ignore[index]
    assert identidad["logo"] and identidad["colores"] == OTROS
    assert "Inter" in identidad["texto"]
    pieza = equipo.store.get("bienvenida", "faro")["data"]["piezas"][0]  # type: ignore[index]
    assert pieza["marca"]["colores"] == OTROS and pieza["marca"]["logo"]
    pedido = next(t for p, t, _ in modelo.pedidos if p == "logo")
    assert OTROS[0] in pedido  # el logo se pide ya con ellos
    assert not list((equipo.cfg.data_dir / "proyecto_nuevo").glob("*"))


def test_los_colores_de_la_carpeta_quedan_aunque_claude_falle(casa: Path) -> None:
    mia = casa / "huerta"
    mia.mkdir()
    (mia / "estilo.css").write_text(":root{--principal:#3f7d3a;--acento:#f0b429}\n")
    _, motor, modelo = _motor(
        casa, Pintor(leido(nombre="Huerta", idea="Cestas", origen="empezado", colores=COLORES))
    )
    modelo.colores = [None]

    async def ir() -> None:
        bid = await _listo(motor)
        motor.cambiar({"carpeta": "~/huerta"})
        motor.marca(bid, "crear")
        await motor.esperar_marca()

    asyncio.run(ir())
    visto = motor.leer()
    assert visto and visto["colores"] == ["#3f7d3a", "#f0b429", COLORES[2]]
    pedido = next(t for p, t, _ in modelo.pedidos if p == "logo")
    assert "#3f7d3a" in pedido  # el logo se pide ya con los suyos


def test_los_propuestos_no_repiten_lo_dicho_ni_traen_cifras(casa: Path) -> None:
    _, motor, _ = _motor(casa)
    salen = motor._propuestos(
        ["Tener web", "Llegar a 500 lectores", "Publicar el primero", "Otro más", 3],
        ["tener web"],
        "<proyecto>\nNombre: Faro\n</proyecto>",
    )
    assert salen == ["Publicar el primero", "Otro más"]


@pytest.mark.parametrize(
    ("idioma", "con_letra", "sin_ella"),
    [
        ("es", ["Conseguir cien clientes", "Vender dos mil bicis", "Sumar una docena"], "Una web"),
        ("es", ["Llegar a veinticinco socios", "Juntar quinientas firmas"], "Abrir un taller"),
        ("en", ["Get one hundred readers", "Sell twenty bikes", "Sign fifteen shops"], "Ship one"),
    ],
)
def test_las_cifras_con_letra_tampoco_se_inventan(
    casa: Path,
    monkeypatch: pytest.MonkeyPatch,
    idioma: str,
    con_letra: list[str],
    sin_ella: str,
) -> None:
    _, motor, _ = _motor(casa)
    monkeypatch.setattr(marca.i18n, "idioma", lambda: idioma)
    material = "<proyecto>\nNombre: Faro\n</proyecto>"
    assert motor._propuestos([*con_letra, sin_ella], [], material) == [sin_ella]
    # Si la persona la dijo, se puede repetir.
    assert motor._propuestos([con_letra[0]], [], f"Objetivos: {con_letra[0]}") == [con_letra[0]]


def test_la_marca_pide_lo_suyo(casa: Path) -> None:
    equipo, motor, _ = _motor(casa, Pintor(leido(nombre="Faro")))

    async def ir() -> None:
        bid = await _listo(motor)
        for mal in (("otro", "crear"), (bid, "crear"), (bid, "otra")):
            with pytest.raises(ErrorHttp):  # otro borrador, sin idea, sin marca
                motor.marca(*mal)

    asyncio.run(ir())
    assert equipo.web.get("/api/proyecto-nuevo/logo").status_code == 404
    assert equipo.web.post("/api/proyecto-nuevo/marca", json={}).status_code == 403
    assert hablado.MODELO == marca.MODELO


async def _creado_sin_logo(motor: Borrador, modelo: Pintor) -> str:
    """Crea el proyecto con el logo en el aire; devuelve el borrador."""
    modelo.parar("logo")
    bid = await _listo(motor)
    motor.marca(bid, "crear")
    await _girar(motor, _solo_falta_el_logo)
    await asyncio.to_thread(motor.crear, False, bid)
    return bid


def _apuntado(equipo: Equipo, bid: str) -> dict[str, Any]:
    doc = equipo.store.get("proyecto_nuevo", f"creado-{bid}")
    assert doc
    return doc["data"]


def test_un_logo_cortado_por_un_reinicio_se_apunta_y_se_vuelve_a_pedir(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)

    async def ir() -> None:
        bid = await _creado_sin_logo(motor, modelo)
        assert _apuntado(equipo, bid)["marca"]["esperaLogo"]
        for t in list(motor._haciendo):  # el servidor se apaga
            t.cancel()
        await motor.esperar_marca()
        otro = Pintor()
        nuevo = Borrador(equipo.store, equipo.cfg, otro, equipo.ruta)
        nuevo.pendientes()
        nuevo.pendientes()  # abrir dos pestañas no lo pide dos veces
        await nuevo.esperar_marca()
        assert [p for p, _, _ in otro.pedidos] == ["logo"]
        assert not _apuntado(equipo, bid)["marca"]["esperaLogo"]
        nuevo.pendientes()
        await nuevo.esperar_marca()
        assert len(otro.pedidos) == 1

    asyncio.run(ir())
    assert Bienvenida(equipo.store, equipo.cfg, None).logo("faro")
    assert equipo.ver("faro")["identidad"]["logo"]
    assert {d["data"]["scope"] for d in equipo.store.list("gastos")} == {"faro"}


def test_un_logo_que_no_sale_no_se_pide_sin_fin(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.logos = [None]

    async def ir() -> None:
        bid = await _creado_sin_logo(motor, modelo)
        modelo.soltar("logo")
        await motor.esperar_marca()
        modelo.logos = ["no es un svg"] * 20
        antes = len(modelo.pedidos)
        for _ in range(marca.RETOMAR_MAX + 3):
            motor.pendientes()
            await motor.esperar_marca()
        assert len(modelo.pedidos) - antes == marca.RETOMAR_MAX * marca.INTENTOS
        assert _apuntado(equipo, bid)["marca"]["esperaLogo"]  # sigue apuntado que falta

    asyncio.run(ir())


def test_un_logo_tardio_que_no_se_guarda_queda_apuntado_y_se_reintenta(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    equipo, motor, modelo = _motor(casa)
    bueno = Bienvenida._guardar_logo

    def roto(*_: Any) -> None:
        raise OSError("disco lleno")

    async def ir() -> str:
        bid = await _creado_sin_logo(motor, modelo)
        monkeypatch.setattr(Bienvenida, "_guardar_logo", roto)
        modelo.soltar("logo")
        await motor.esperar_marca()
        return bid

    bid = asyncio.run(ir())
    assert _apuntado(equipo, bid)["respuesta"]["faltan"] == ["marca"]
    assert motor.completar(bid)["faltan"] == ["marca"]  # «Reintentar» lo ofrece
    motor.pendientes()  # sigue roto: no se pierde ni se vuelve a pedir
    monkeypatch.setattr(Bienvenida, "_guardar_logo", bueno)
    antes = len(modelo.pedidos)
    motor.pendientes()
    assert len(modelo.pedidos) == antes
    assert Bienvenida(equipo.store, equipo.cfg, None).logo("faro")
    assert _apuntado(equipo, bid)["respuesta"]["faltan"] == []
    assert not list((equipo.cfg.data_dir / "proyecto_nuevo").glob("*"))


def test_las_listas_de_proyectos_llevan_el_logo_con_el_que_nacio(casa: Path) -> None:
    equipo, motor, _ = _motor(casa)

    async def ir() -> str:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        return bid

    motor.crear(borrador=asyncio.run(ir()))
    # «Proyectos» y «Tus proyectos» los pone la extensión de objetivos.
    equipo.cfg.extensiones = ["bandeja.objetivos_ext:extension"]
    app = crear_app(
        equipo.store,
        RunnerFalso(equipo.store),
        Auth(equipo.cfg.auth_path),
        equipo.cfg,
        static_dir=WEB,
        config_ruta=equipo.ruta,
        registro=registro_de(equipo.cfg),
    )
    web = TestClient(app, base_url="https://testserver")
    web.post("/login", json={"usuario": USUARIO, "password": CLAVE})
    r = web.get("/api/proyectos-estado")
    assert r.status_code == 200, (r.status_code, r.text[:200], sorted(equipo.cfg.scopes))
    (uno,) = r.json()["proyectos"]
    assert uno["logo"] == equipo.ver("faro")["identidad"]["logo"]
    assert uno["logo"].startswith("/api/bienvenida/logo/faro?v=")
    assert equipo.web.post("/api/proyecto-nuevo/pendientes").status_code == 403


async def _otra_en_vuelo(motor: Borrador, modelo: Pintor) -> str:
    """«Otra marca» con el logo nuevo en el aire: se sigue y se crea."""
    bid = await _listo(motor)
    motor.marca(bid, "crear")
    await motor.esperar_marca()
    modelo.colores, modelo.logos = [marca_dicha(OTROS)], [svg("#00ff00")]
    modelo.parar("logo")
    motor.marca(bid, "otra", motor.leer()["marca"]["id"])  # type: ignore[index]
    await _girar(motor, _solo_falta_el_logo)
    motor.marca(bid, "seguir")
    await asyncio.to_thread(motor.crear, False, bid)
    return bid


def _puesto(equipo: Equipo) -> str:
    ruta = Bienvenida(equipo.store, equipo.cfg, None).logo("faro")
    assert ruta
    return ruta.read_text()


def test_otra_marca_que_tarda_sustituye_al_logo_viejo_al_llegar(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)

    async def ir() -> str:
        bid = await _otra_en_vuelo(motor, modelo)
        assert "#ffffff" in _puesto(equipo)  # mientras tanto, el de antes
        antes = equipo.ver("faro")["identidad"]["logo"]
        modelo.soltar("logo")
        await motor.esperar_marca()
        assert equipo.ver("faro")["identidad"]["logo"] != antes
        return bid

    bid = asyncio.run(ir())
    assert "#00ff00" in _puesto(equipo)
    assert not _apuntado(equipo, bid)["marca"]["esperaLogo"]
    assert not list((equipo.cfg.data_dir / "proyecto_nuevo").glob("*"))


@pytest.mark.parametrize("reinicio", [False, True])
def test_el_logo_que_la_persona_pone_despues_manda_sobre_el_que_tarda(
    casa: Path, reinicio: bool
) -> None:
    equipo, motor, modelo = _motor(casa)

    async def ir() -> None:
        await _otra_en_vuelo(motor, modelo)
        suyo = analisis.Logo(svg("#123456").encode(), ".svg", "")
        Bienvenida(equipo.store, equipo.cfg, None)._guardar_logo("faro", suyo)
        if not reinicio:
            modelo.soltar("logo")
            await motor.esperar_marca()
            return
        for t in list(motor._haciendo):
            t.cancel()
        await motor.esperar_marca()
        otro = Pintor()
        nuevo = Borrador(equipo.store, equipo.cfg, otro, equipo.ruta)
        nuevo.pendientes()
        await nuevo.esperar_marca()
        assert otro.pedidos == []  # ni se pide

    asyncio.run(ir())
    assert "#123456" in _puesto(equipo)


@pytest.mark.parametrize("error", ["Not logged in · Please run /login", "fetch failed", ""])
def test_sin_sesion_o_sin_red_no_se_abandona_el_logo(casa: Path, error: str) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.logos = [None]

    async def ir() -> None:
        bid = await _creado_sin_logo(motor, modelo)
        modelo.soltar("logo")
        await motor.esperar_marca()
        de_siempre = modelo.resumir

        async def caido(*_: Any, medida: dict[str, Any], **__: Any) -> None:
            medida["error"] = error

        modelo.resumir = caido  # type: ignore[method-assign,assignment]
        for _ in range(marca.RETOMAR_MAX + 2):
            assert motor.pendientes() == []
            await motor.esperar_marca()
        modelo.resumir = de_siempre  # type: ignore[method-assign]
        modelo.logos = [svg("#ffffff")]
        motor.pendientes()
        await motor.esperar_marca()
        assert not _apuntado(equipo, bid)["marca"]["esperaLogo"]

    asyncio.run(ir())
    assert "#ffffff" in _puesto(equipo)


def test_un_logo_agotado_se_dice_una_vez_y_se_puede_reintentar(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.logos = [None]

    async def ir() -> None:
        bid = await _creado_sin_logo(motor, modelo)
        modelo.soltar("logo")
        await motor.esperar_marca()
        modelo.logos = ["no es un svg"] * (marca.RETOMAR_MAX * marca.INTENTOS)
        for _ in range(marca.RETOMAR_MAX):
            assert motor.pendientes() == []
            await motor.esperar_marca()
        assert equipo.ver("faro")["identidad"]["sinSalir"] == "logo"
        assert motor.pendientes() == ["Faro"]
        assert motor.pendientes() == []  # una vez
        modelo.logos = [svg("#ffffff")]
        await motor.reintentar_pendiente("faro")
        assert not _apuntado(equipo, bid)["marca"]["esperaLogo"]

    asyncio.run(ir())
    assert "#ffffff" in _puesto(equipo)
    assert equipo.ver("faro")["identidad"]["sinSalir"] is None


def test_los_colores_cortados_por_un_reinicio_se_vuelven_a_pedir(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa, Pintor(leido(nombre="Faro", idea="Un boletín")))
    modelo.parar("colores")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await asyncio.sleep(0.05)
        await asyncio.to_thread(motor.crear, False, bid)
        for t in list(motor._haciendo):
            t.cancel()
        await motor.esperar_marca()
        otro = Pintor()
        nuevo = Borrador(equipo.store, equipo.cfg, otro, equipo.ruta)
        nuevo.pendientes()
        await nuevo.esperar_marca()
        assert [p for p, _, _ in otro.pedidos] == ["colores", "logo", "web"]
        assert OTROS[0] in otro.pedidos[1][1]

    asyncio.run(ir())
    assert equipo.store.get("scopes", "faro")["data"]["identidad"]["colores"] == OTROS  # type: ignore[index]
    assert _puesto(equipo)
    assert not list((equipo.cfg.data_dir / "proyecto_nuevo").glob("*"))


@pytest.mark.parametrize(
    "propuesto",
    [{"id": "x"}, {"id": "x", "aceptado": 1}, {"id": "x", "aceptado": 0}, {"aceptado": True}, "x"],
)
def test_un_propuesto_mal_formado_es_un_400(casa: Path, propuesto: object) -> None:
    equipo, motor, _ = _motor(casa)
    asyncio.run(_listo(motor))
    r = equipo.web.post(
        "/api/proyecto-nuevo/cambiar",
        json={"cambios": {"propuesto": propuesto}},
        headers=equipo.csrf,
    )
    assert r.status_code == 400 and "propuesto" in r.text, (r.status_code, r.text)


# --- lo que puede quedar en vuelo al crear ------------------------------------------------------
#
# Pieza (colores, logo y objetivos propuestos), primera marca u «Otra marca» y qué pasa después.
# Los propuestos llegan con los colores: si no estaban al crear, nadie los aceptó.

LOGO_1, LOGO_2 = svg("#ffffff"), svg("#00ff00")
SUYOS = ["#0000aa", "#000011", "#eeeeff"]
DICHO = "publicar cada lunes"
EN_VUELO = {"colores": "colores", "logo": "logo", "objetivos": "colores"}


def _ficha(colores: list[str]) -> str:
    return leido(nombre="Faro", idea="Un boletín", objetivos=[DICHO], colores=colores)


def _scope(equipo: Equipo) -> dict[str, Any]:
    doc = equipo.store.get("scopes", "faro")
    assert doc
    return doc["data"].get("identidad") or {}


def _metas(equipo: Equipo) -> list[str]:
    return sorted(g["data"]["title"] for g in equipo.store.list(objetivos.COLECCION))


def _pieza_marca(equipo: Equipo) -> dict[str, Any] | None:
    doc = equipo.store.get("bienvenida", "faro")
    piezas = doc["data"].get("piezas", []) if doc else []
    return next((p["marca"] for p in piezas if p["tipo"] == "marca"), None)


def _cambiar_identidad(equipo: Equipo, cambios: dict[str, Any]) -> None:
    """Lee y escribe como la app: una pieza que llega tarde puede guardar entre medias."""
    for _ in range(5):
        doc = equipo.store.get("scopes", "faro")
        assert doc
        identidad = {**(doc["data"].get("identidad") or {}), **cambios}
        with contextlib.suppress(VersionConflict):
            equipo.store.update("scopes", "faro", {"identidad": identidad}, doc["version"])
            return
    raise AssertionError("scopes/faro no deja de cambiar")


def _cambiar_despues(equipo: Equipo, pieza: str) -> None:
    """La persona cambia esa pieza con el proyecto ya creado."""
    if pieza == "logo":
        suyo = analisis.Logo(svg("#123456").encode(), ".svg", "")
        Bienvenida(equipo.store, equipo.cfg, None)._guardar_logo("faro", suyo)
    elif pieza == "colores":
        _cambiar_identidad(equipo, {"colores": SUYOS, "texto": "lo mío"})
    else:
        for meta in equipo.store.list(objetivos.COLECCION):
            cambio = {"title": f"{meta['data']['title']}, lo mío"}
            equipo.store.update(objetivos.COLECCION, meta["id"], cambio, meta["version"])


@pytest.mark.parametrize("suceso", ["llega", "falla", "reinicio", "cambiado"])
@pytest.mark.parametrize("vez", ["primera", "otra"])
@pytest.mark.parametrize("pieza", ["colores", "logo", "objetivos"])
def test_lo_que_queda_en_vuelo_al_crear(casa: Path, pieza: str, vez: str, suceso: str) -> None:
    # Sin colores en lo contado, la primera marca los pone; con ellos, ya se ven.
    sin_colores = pieza == "colores" and vez == "primera"
    equipo, motor, modelo = _motor(casa, Pintor(_ficha([] if sin_colores else COLORES)))
    otro_motor, otro_modelo = motor, modelo

    async def ir() -> list[str]:
        nonlocal otro_motor, otro_modelo
        hilos = ThreadPoolExecutor()
        asyncio.get_running_loop().set_default_executor(hilos)
        bid = await _listo(motor)
        espera = EN_VUELO[pieza]
        if vez == "otra":
            motor.marca(bid, "crear")
            await motor.esperar_marca()
            modelo.colores = [marca_dicha(OTROS, ("Elegir un tema",))]
            modelo.logos = [LOGO_2]
        if suceso == "falla":
            modelo.colores = ["x"] * 2 if espera == "colores" else modelo.colores
            modelo.logos = ["x"] * 2 if espera == "logo" else modelo.logos
        modelo.parar(espera)
        if vez == "otra":
            motor.marca(bid, "otra", motor.leer()["marca"]["id"])  # type: ignore[index]
        else:
            motor.marca(bid, "crear")
        if espera == "logo":
            await _girar(motor, lambda v: v["marca"]["piezas"][0]["estado"] == "listo")
        elif pieza == "objetivos" and vez == "primera":
            # El logo sale de los colores dichos, sin esperar a lo parado: si llega tarde, cambia el «antes».
            await _girar(motor, lambda _: _estados(motor)["logo"] == "listo")
        else:
            await asyncio.sleep(0.05)
        # Solo se puede aceptar una propuesta que ya estaba.
        aceptados = [p for p in motor.leer()["propuestos"]][:1]  # type: ignore[index]
        for p in aceptados:
            motor.cambiar({"propuesto": {"id": p["id"], "aceptado": True}})
        motor.marca(bid, "seguir")
        hecho = await asyncio.to_thread(motor.crear, False, bid)
        assert hecho["faltan"] == []
        metas = sorted([DICHO, *(p["texto"] for p in aceptados)])
        assert _metas(equipo) == metas
        if suceso == "reinicio":
            for t in list(motor._haciendo):
                t.cancel()
            await motor.esperar_marca()
            # Cancelar no para el hilo que ya está guardando, y un reinicio sí se lo lleva: se le espera
            # antes de arrancar el otro, que si no escriben los dos a la vez lo mismo.
            hilos.shutdown(wait=True)
            asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor())
            otro_modelo = Pintor()
            otro_modelo.colores = [marca_dicha(OTROS, ("Otra cosa",))]
            otro_modelo.logos = [LOGO_2 if vez == "otra" else LOGO_1]
            otro_motor = Borrador(equipo.store, equipo.cfg, otro_modelo, equipo.ruta)
            otro_motor.pendientes()
            await otro_motor.esperar_marca()
            return metas
        if suceso == "cambiado":
            _cambiar_despues(equipo, pieza)
            metas = _metas(equipo)
        antes = (_scope(equipo).get("colores"), _puesto_o_nada(equipo))
        modelo.soltar(espera)
        await motor.esperar_marca()
        if suceso == "falla":
            # Lo que no sale deja lo de antes, y el logo no se pide con colores rechazados.
            assert (_scope(equipo).get("colores"), _puesto_o_nada(equipo)) == antes
            modelo.colores = [marca_dicha(OTROS, ("Otra cosa",))]
            modelo.logos = [LOGO_2 if vez == "otra" else LOGO_1]
            motor.pendientes()
            await motor.esperar_marca()
        return metas

    metas = asyncio.run(ir())
    primera_marca = OTROS if sin_colores else COLORES
    colores = OTROS if vez == "otra" or sin_colores else primera_marca
    logo = LOGO_2 if vez == "otra" else LOGO_1
    if suceso == "cambiado" and pieza == "colores":
        colores = SUYOS
        assert _scope(equipo)["texto"] == "lo mío"
    else:
        assert _scope(equipo)["texto"] == marca.texto_identidad(colores, "Inter")
    if suceso == "cambiado" and pieza == "logo":
        logo = svg("#123456")
    assert _scope(equipo)["colores"] == colores
    # El que puso la persona está tal cual; el dibujado pasa por `limpiar`.
    suyo = suceso == "cambiado" and pieza == "logo"
    assert _puesto_o_nada(equipo) == (logo if suyo else logo_dibujado.limpiar(logo).decode())
    # La propuesta de la bienvenida dice lo mismo (con los colores de la persona, no se toca).
    ficha = _pieza_marca(equipo)
    assert ficha
    if not (suceso == "cambiado" and pieza == "colores"):
        assert ficha["colores"] == colores
    # Los objetivos son los dichos y los aceptados: lo que llega tarde no añade ninguno.
    assert _metas(equipo) == metas
    pedidos = [(p, t) for p, t, _ in otro_modelo.pedidos]
    if suceso in ("falla", "reinicio") and EN_VUELO[pieza] == "colores":
        ultimo = [t for p, t in pedidos if p == "colores"][-1]
        assert ("ya no quiere: " + ", ".join(COLORES) in ultimo) == (vez == "otra")
    # El logo se pide siempre con los colores que se quedan, salvo si ya iba antes que el cambio.
    dibujados = [t for p, t in pedidos if p == "logo"]
    if EN_VUELO[pieza] == "colores" and suceso != "cambiado" and dibujados:
        assert colores[0] in dibujados[-1]
    doc = next(d for d in equipo.store.list("proyecto_nuevo") if d["id"].startswith("creado-"))
    a_deber = doc["data"]["marca"]
    assert not (a_deber["esperaLogo"] or a_deber["esperaColores"] or a_deber.get("sinGuardar"))
    assert not list((equipo.cfg.data_dir / "proyecto_nuevo").glob("*"))


def _puesto_o_nada(equipo: Equipo) -> str | None:
    ruta = Bienvenida(equipo.store, equipo.cfg, None).logo("faro")
    return ruta.read_text() if ruta else None


@pytest.mark.parametrize("identidad", [True, False])
def test_los_colores_tardios_no_pisan_una_marca_aceptada_en_la_bienvenida(
    casa: Path, identidad: bool
) -> None:
    equipo, motor, modelo = _motor(casa, Pintor(_ficha([])))
    modelo.parar("colores")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await asyncio.sleep(0.05)
        await asyncio.to_thread(motor.crear, False, bid)
        if identidad:
            _cambiar_despues(equipo, "colores")
        ficha = {"nombre": "Faro", "colores": SUYOS, "fuentes": ["Lora"], "origen": "propuesta"}
        pieza = {"id": "pz-1", "tipo": "marca", "estado": "aceptada", "marca": ficha}
        doc = equipo.store.get("bienvenida", "faro")
        datos = {**(doc["data"] if doc else {"scope": "faro"}), "piezas": [pieza]}
        equipo.store.set("bienvenida", "faro", datos, doc["version"] if doc else None)
        modelo.soltar("colores")
        await motor.esperar_marca()

    asyncio.run(ir())
    ficha = _pieza_marca(equipo)
    assert ficha and (ficha["colores"], ficha["fuentes"]) == (SUYOS, ["Lora"])
    assert ficha["logo"]  # el logo, que no tenía, sí llega
    assert _scope(equipo).get("colores") == (SUYOS if identidad else None)
    assert SUYOS[0] in next(t for p, t, _ in modelo.pedidos if p == "logo")


@pytest.mark.parametrize(
    ("error", "motivo"),
    [("Not logged in · Please run /login", "sin_sesion"), (None, "no_valido")],
)
def test_reintentar_que_vuelve_a_fallar_se_sigue_diciendo(
    casa: Path, error: str | None, motivo: str
) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.logos = [None]

    async def ir() -> None:
        await _creado_sin_logo(motor, modelo)
        modelo.soltar("logo")
        await motor.esperar_marca()
        modelo.logos = ["x"] * (marca.RETOMAR_MAX * marca.INTENTOS)
        for _ in range(marca.RETOMAR_MAX):
            motor.pendientes()
            await motor.esperar_marca()
        de_siempre = modelo.resumir
        if error:

            async def caido(*_: Any, medida: dict[str, Any], **__: Any) -> None:
                medida["error"] = error

            modelo.resumir = caido  # type: ignore[method-assign,assignment]
        else:
            modelo.logos = ["x"] * marca.INTENTOS
        await motor.reintentar_pendiente("faro")
        identidad = equipo.ver("faro")["identidad"]
        assert (identidad["sinSalir"], identidad["sinSalirMotivo"]) == ("logo", motivo)
        modelo.resumir = de_siempre  # type: ignore[method-assign]
        modelo.logos = [LOGO_1]
        await motor.reintentar_pendiente("faro")  # lo que se ve se puede volver a pedir
        motor.pendientes()
        await motor.esperar_marca()

    asyncio.run(ir())
    assert equipo.ver("faro")["identidad"]["sinSalir"] is None
    assert _puesto_o_nada(equipo)


@pytest.mark.parametrize("tarde", [False, True], ids=["logo-antes", "logo-despues"])
def test_el_logo_dibujado_llega_a_lanza_tu_marca(casa: Path, tarde: bool) -> None:
    equipo, motor, modelo = _motor(casa)
    preinstalar_plugins(equipo.cfg, lambda _: None)
    if tarde:
        modelo.parar("logo")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        if tarde:  # se crea con los colores y el logo aún dibujándose
            await _girar(motor, lambda v: v["marca"]["piezas"][0]["estado"] == "listo")
        else:
            await motor.esperar_marca()
        await asyncio.to_thread(motor.crear, False, bid)
        if tarde:
            modelo.soltar("logo")
            await motor.esperar_marca()

    asyncio.run(ir())
    entregas = Plugins(equipo.cfg.data_dir).datos("lanza-tu-marca")["entregas"]
    logos = [e["datos"]["marca"].get("logo") for e in entregas]
    assert [x for x in logos if x] == ["faro-logo.svg"]
    assert len(entregas) == (2 if tarde else 1)


@pytest.mark.parametrize("antes", ["sin-marca", "con-marca"])
def test_el_logo_dibujado_llega_con_los_colores_de_la_persona(casa: Path, antes: str) -> None:
    equipo, motor, modelo = _motor(casa)
    preinstalar_plugins(equipo.cfg, lambda _: None)
    modelo.parar("logo")
    if antes == "sin-marca":
        modelo.parar("marca")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        if antes == "con-marca":
            await _girar(motor, lambda v: v["marca"]["piezas"][0]["estado"] == "listo")
        await asyncio.to_thread(motor.crear, False, bid)
        _cambiar_identidad(equipo, {"colores": ["#112233"]})
        if antes == "sin-marca":
            modelo.soltar("marca")
        modelo.soltar("logo")
        await motor.esperar_marca()

    asyncio.run(ir())
    entregas = Plugins(equipo.cfg.data_dir).datos("lanza-tu-marca")["entregas"]
    logos = [e["datos"]["marca"].get("logo") for e in entregas]
    assert [x for x in logos if x] == ["faro-logo.svg"]


def test_la_letra_de_otra_marca_que_tarda_llega_aunque_se_corrijan_los_colores(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)
    mios = ["#123123", "#000000", "#ffffff"]

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        modelo.colores = [marca_dicha(OTROS).replace("Inter", "Lora")]
        modelo.logos = [svg("#00ff00")]
        modelo.parar("colores")
        motor.marca(bid, "otra", motor.leer()["marca"]["id"])  # type: ignore[index]
        await asyncio.sleep(0.05)
        motor.marca(bid, "seguir")
        motor.cambiar({"colores": mios})
        await asyncio.to_thread(motor.crear, False, bid)
        modelo.soltar("colores")
        await motor.esperar_marca()

    asyncio.run(ir())
    identidad = equipo.store.get("scopes", "faro")["data"]["identidad"]  # type: ignore[index]
    assert identidad["colores"] == mios
    assert identidad["texto"] == marca.texto_identidad(mios, "Lora")


def test_una_letra_que_no_sale_tras_un_reinicio_se_dice_y_se_puede_reintentar(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.parar("colores")
    ficheros = equipo.cfg.data_dir / "proyecto_nuevo"

    async def ir() -> None:
        bid = await _listo(motor)  # con colores dichos: de lo que falta, solo la letra
        motor.marca(bid, "crear")
        await _girar(motor, lambda _: _estados(motor)["logo"] == "listo")
        await asyncio.to_thread(motor.crear, False, bid)
        for t in list(motor._haciendo):
            t.cancel()
        await motor.esperar_marca()
        otro = Pintor()
        otro.colores = ["x"] * 20
        nuevo = Borrador(equipo.store, equipo.cfg, otro, equipo.ruta)
        avisos = []
        for _ in range(marca.RETOMAR_MAX + 2):
            avisos += nuevo.pendientes()
            await nuevo.esperar_marca()
        assert avisos == ["Faro"]
        assert marca.sin_salir(equipo.store, "faro") == ("letra", "no_valido")
        otro.colores = [marca_dicha(OTROS).replace("Inter", "Lora")]
        await nuevo.reintentar_pendiente("faro")

    asyncio.run(ir())
    assert marca.sin_salir(equipo.store, "faro") is None
    assert "Lora" in equipo.ver("faro")["identidad"]["texto"]
    assert not list(ficheros.glob("*"))


def test_lo_apuntado_de_un_creado_viejo_sin_deudas_se_borra(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    equipo, motor, _ = _motor(casa)

    async def crear() -> str:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        await asyncio.to_thread(motor.crear, False, bid)
        return bid

    bid = asyncio.run(crear())
    doc = lambda x: equipo.store.get("proyecto_nuevo", f"creado-{x}")  # noqa: E731
    # Uno al que aún se le debe algo y otro de antes de apuntar la fecha.
    debido = {**doc(bid)["data"], "at": 0.0}  # type: ignore[index]
    debido["marca"] = {**debido["marca"], "esperaLogo": "x"}
    equipo.store.set("proyecto_nuevo", "creado-debe", debido, None)
    sin_fecha = {k: v for k, v in doc(bid)["data"].items() if k != "at"}  # type: ignore[index]
    equipo.store.set("proyecto_nuevo", "creado-antes", sin_fecha, None)
    carpeta = equipo.cfg.scopes["faro"].repo
    antes = sorted(carpeta.rglob("*"))

    motor._intentos.add("x")  # que no lo retome aquí
    motor.pendientes()
    assert doc(bid) and motor.crear(False, bid)["id"] == "faro"  # reciente: se puede repetir
    assert motor.completar(bid)["faltan"] == []
    ahora = marca.time.time()
    monkeypatch.setattr(marca.time, "time", lambda: ahora + marca.GUARDAR_HECHO_S + 1)
    motor.pendientes()
    assert doc(bid) is None and doc("antes") is None and doc("debe")
    assert sorted(carpeta.rglob("*")) == antes


@pytest.mark.parametrize("fuente", [None, "no vale; <x>"])
def test_una_letra_nula_o_no_valida_no_cierra_la_deuda(casa: Path, fuente: str | None) -> None:
    equipo, motor, modelo = _motor(casa)
    mala = json.dumps({"colores": OTROS, "fuente": fuente, "objetivos": []})
    modelo.colores = [mala]
    modelo.parar("colores")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await _girar(motor, lambda _: _estados(motor)["logo"] == "listo")
        await asyncio.to_thread(motor.crear, False, bid)
        modelo.soltar("colores")
        await motor.esperar_marca()
        assert _apuntado(equipo, bid)["marca"]["esperaFuente"]
        modelo.colores = [mala] * 10
        avisos = []
        for _ in range(marca.RETOMAR_MAX + 1):
            avisos += motor.pendientes()
            await motor.esperar_marca()
        assert avisos == ["Faro"]
        assert marca.sin_salir(equipo.store, "faro") == ("letra", "no_valido")
        modelo.colores = [marca_dicha(OTROS).replace("Inter", "Lora")]
        await motor.reintentar_pendiente("faro")

    asyncio.run(ir())
    assert marca.sin_salir(equipo.store, "faro") is None
    assert "Lora" in equipo.ver("faro")["identidad"]["texto"]


@pytest.mark.parametrize("colores_al_crear", [True, False])
@pytest.mark.parametrize("reinicio", [False, True])
def test_la_letra_de_su_carpeta_manda_sobre_la_que_llega_tarde(
    casa: Path, reinicio: bool, colores_al_crear: bool
) -> None:
    suya = casa / "mio"
    suya.mkdir()
    (suya / "index.html").write_text(
        "<link href='https://fonts.googleapis.com/css2?family=Merriweather' rel=stylesheet>"
        "<style>body{font-family:'Merriweather',serif}</style>"
    )
    dichos = COLORES if colores_al_crear else []  # sin ellos, llegan tarde y con letra
    ficha = leido(nombre="Faro", idea="Un boletín", origen="empezado", colores=dichos)
    equipo, motor, modelo = _motor(casa, Pintor(ficha))
    modelo.parar("colores")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.cambiar({"carpeta": str(suya)})
        motor.marca(bid, "crear")
        await asyncio.sleep(0.05)
        await asyncio.to_thread(motor.crear, False, bid)
        if not reinicio:
            modelo.soltar("colores")
            await motor.esperar_marca()
            return
        for t in list(motor._haciendo):
            t.cancel()
        await motor.esperar_marca()
        nuevo = Borrador(equipo.store, equipo.cfg, Pintor(), equipo.ruta)
        nuevo.pendientes()
        await nuevo.esperar_marca()

    asyncio.run(ir())
    texto = equipo.ver("faro")["identidad"]["texto"]
    assert "Merriweather" in texto and "Inter" not in texto


@pytest.mark.parametrize("at", ["ayer", None, float("nan")])
def test_una_fecha_que_no_es_un_numero_cuenta_como_sin_fecha(casa: Path, at: object) -> None:
    equipo, motor, _ = _motor(casa)

    async def crear() -> str:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        await asyncio.to_thread(motor.crear, False, bid)
        return bid

    bid = asyncio.run(crear())
    doc = equipo.store.get("proyecto_nuevo", f"creado-{bid}")
    assert doc
    equipo.store.set("proyecto_nuevo", doc["id"], {**doc["data"], "at": at}, doc["version"])
    motor.pendientes()
    assert isinstance(_apuntado(equipo, bid)["at"], float)
    assert _apuntado(equipo, bid)["at"] > 0


def test_el_texto_que_la_persona_guarda_mientras_llegan_los_colores_se_conserva(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    equipo, motor, modelo = _motor(casa, Pintor(_ficha([])))
    modelo.parar("colores")
    guardar = equipo.store.update
    suyo = "Tonos tierra, sin degradados."
    guardado = []

    def entre_medias(coll: str, doc_id: str, data: dict, if_version: int | None):
        # La persona guarda en Ajustes entre la lectura de la marca y su escritura.
        if coll == "scopes" and "colores" in data.get("identidad", {}) and not guardado:
            doc = equipo.store.get("scopes", doc_id)
            assert doc
            identidad = {**doc["data"].get("identidad", {}), "texto": suyo}
            guardar("scopes", doc_id, {"identidad": identidad}, doc["version"])
            guardado.append(True)
        return guardar(coll, doc_id, data, if_version)

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await asyncio.sleep(0.05)
        await asyncio.to_thread(motor.crear, False, bid)
        monkeypatch.setattr(equipo.store, "update", entre_medias)
        modelo.soltar("colores")
        await motor.esperar_marca()

    asyncio.run(ir())
    identidad = equipo.store.get("scopes", "faro")["data"]["identidad"]  # type: ignore[index]
    assert guardado and identidad["texto"] == suyo
    assert identidad["colores"] == OTROS


def test_los_colores_que_tardan_con_una_letra_no_valida_dejan_la_letra_a_deber(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa, Pintor(_ficha([])))
    mala = json.dumps({"colores": OTROS, "fuente": "no vale; <x>", "objetivos": []})
    modelo.colores = [mala]
    modelo.parar("colores")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await asyncio.sleep(0.05)
        await asyncio.to_thread(motor.crear, False, bid)
        modelo.soltar("colores")
        await motor.esperar_marca()
        assert _apuntado(equipo, bid)["marca"]["esperaFuente"]
        assert equipo.ver("faro")["identidad"]["texto"] == marca.texto_identidad(OTROS, None)
        modelo.colores = [mala] * 10
        avisos = []
        for _ in range(marca.RETOMAR_MAX + 1):
            avisos += motor.pendientes()
            await motor.esperar_marca()
        assert avisos == ["Faro"]
        assert marca.sin_salir(equipo.store, "faro") == ("letra", "no_valido")
        modelo.colores = [marca_dicha(OTROS).replace("Inter", "Lora")]
        await motor.reintentar_pendiente("faro")

    asyncio.run(ir())
    assert marca.sin_salir(equipo.store, "faro") is None
    identidad = equipo.ver("faro")["identidad"]
    assert identidad["texto"] == marca.texto_identidad(OTROS, "Lora")
