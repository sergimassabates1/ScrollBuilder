"""«Crear logo y marca»: las piezas, lo que llega tarde, los objetivos propuestos y el proyecto."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from test_proyecto_hablado import Modelo, leido
from test_proyecto_nuevo import Equipo, casa

from bandeja import logo_dibujado, objetivos, uso
from bandeja.bienvenida import Bienvenida
from bandeja.config import cargar_config
from bandeja.extensiones import ErrorHttp
from bandeja.plugins import Plugins
from bandeja.proyecto_nuevo import hablado, marca
from bandeja.proyecto_nuevo.hablado import Borrador
from bandeja.runner import Runner

__all__ = ["casa"]
FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
COLORES = ["#1a2b3c", "#000000", "#ffffff"]
OTROS = ["#aa3300", "#111111", "#fafafa"]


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


class Pintor(Modelo):
    """Contesta a cada pieza lo que le toque; `parar` la deja en el aire hasta `soltar`."""

    def __init__(self, ficha: str | None = None) -> None:
        super().__init__()
        self.ficha = ficha or leido(nombre="Faro", idea="Un boletín", colores=COLORES)
        self.colores: list[str | None] = [marca_dicha()]
        self.logos: list[str | None] = [svg("#ffffff")]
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
            else "ficha"
        )
        self.pedidos.append((pieza, texto, como))
        como["medida"]["modelUsage"] = {"sonnet": {"inputTokens": 10, "outputTokens": 5}}
        cola = {"logo": self.logos, "colores": self.colores, "ficha": [self.ficha]}[pieza]
        # Lo que contesta se decide al pedirlo: lo que tarde no coge la respuesta del siguiente.
        dice = cola.pop(0) if cola else None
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


def _estados(motor: Borrador) -> dict[str, str]:
    visto = motor.leer()
    assert visto and visto["marca"]
    return {p["id"]: p["estado"] for p in visto["marca"]["piezas"]}


def _logo(motor: Borrador) -> str:
    ruta = motor.logo_borrador()
    assert ruta
    return ruta.read_text()


def test_las_dos_piezas_con_sonnet_bajo_sin_herramientas_y_con_consumo(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        motor.marca(bid, "crear")  # un segundo toque no la rehace
        await motor.esperar_marca()

    asyncio.run(ir())
    assert _estados(motor) == {"colores": "listo", "logo": "listo"}
    piezas = [p for p, _, _ in modelo.pedidos]
    assert sorted(piezas) == ["colores", "ficha", "logo"]
    for _, _, como in modelo.pedidos:
        assert (como["modelo"], como["esfuerzo"]) == ("sonnet", "low")
    visto = motor.leer()
    # Los colores que ya se veían en el paso 2 no cambian solos.
    assert visto and visto["colores"] == COLORES
    assert [(p["texto"], p["aceptado"]) for p in visto["propuestos"]] == [
        ("Abrir una lista de espera", False)
    ]
    assert len(equipo.store.list("gastos")) == 3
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
        assert _estados(motor) == {"colores": "listo", "logo": "fallo"}
        assert motor.logo_borrador() is None
        modelo.logos, antes = [svg("#ffffff")], len(modelo.pedidos)
        motor.marca(bid, "reintentar")
        await motor.esperar_marca()
        assert [p for p, _, _ in modelo.pedidos[antes:]] == ["logo"]

    asyncio.run(ir())
    assert _estados(motor) == {"colores": "listo", "logo": "listo"}


def test_sin_cupo_no_se_pregunta(casa: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, motor, modelo = _motor(casa)

    async def ir() -> None:
        bid = await _listo(motor)
        vistos: list[str] = []
        monkeypatch.setattr(uso, "agotado", lambda _, m, *a: vistos.append(m) or True)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        assert vistos == ["sonnet", "sonnet"]

    asyncio.run(ir())
    visto = motor.leer()
    assert visto and [p["motivo"] for p in visto["marca"]["piezas"]] == ["sin_cupo"] * 2
    assert [p for p, _, _ in modelo.pedidos] == ["ficha"]


def test_un_reinicio_a_mitad_se_dice_y_se_reintenta(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.parar("logo")

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await _girar(motor, lambda v: v["marca"]["piezas"][0]["estado"] == "listo")
        # Recargar: la misma app sigue dibujando.
        assert _estados(motor)["logo"] == "haciendo"
        nuevo = Borrador(equipo.store, equipo.cfg, Pintor(), equipo.ruta)
        assert _estados(nuevo) == {"colores": "listo", "logo": "fallo"}
        nuevo.marca(bid, "reintentar")
        await nuevo.esperar_marca()
        modelo.soltar("logo")
        await motor.esperar_marca()
        assert _estados(nuevo) == {"colores": "listo", "logo": "listo"}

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
    from bandeja.instalar import preinstalar_plugins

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


def test_creado_antes_de_que_haya_colores_el_logo_llega_igual(casa: Path) -> None:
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
    assert identidad["logo"] and "colores" not in identidad  # no se habían visto: no se ponen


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
