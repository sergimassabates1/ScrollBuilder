"""La página web de la marca: lo que se admite, cómo llega a la carpeta y lo que llega tarde."""

import asyncio
import base64
import json
import re
from pathlib import Path
from typing import Any

import pytest
from test_proyecto_marca import (
    COLORES,
    OTROS,
    Pintor,
    _apuntado,
    _cambiar_despues,
    _ficha,
    _girar,
    _listo,
    _motor,
    _scope,
    marca_dicha,
    pagina,
    svg,
)
from test_proyecto_nuevo import Equipo, casa

from bandeja import analisis, logo_dibujado
from bandeja.bienvenida import Bienvenida
from bandeja.proyecto_nuevo import web_marca
from bandeja.proyecto_nuevo.hablado import Borrador

__all__ = ["casa"]


# --- la limpieza --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "malo",
    [
        "<script>alert(1)</script>",
        '<p onclick="x()">a</p>',
        '<iframe src="https://ejemplo.invalid"></iframe>',
        '<form action="/x"></form>',
        '<object data="x"></object>',
        '<embed src="x">',
        '<link rel="stylesheet" href="https://ejemplo.invalid/a.css">',
        '<base href="https://ejemplo.invalid/">',
        '<meta http-equiv="refresh" content="0;url=https://ejemplo.invalid">',
        '<img src="https://ejemplo.invalid/a.png">',
        '<a href="https://ejemplo.invalid">ir</a>',
        '<a href="javascript:alert(1)">ir</a>',
        "<style>p{background:url(https://ejemplo.invalid/a)}</style>",
        "<style>@import 'https://ejemplo.invalid/a.css';</style>",
        '<style>p{background:image-set("https://ejemplo.invalid/a" 1x)}</style>',
        "<style>p{background:u\\72l(x)}</style>",
        "<style>p::after{content:'500 clientes'}</style>",
        "<style>p{color:#123456}</style>",
        '<p style="color:#ff0000">a</p>',
        '<svg><circle r="1" fill="#ff0000"/></svg>',
        '<svg><circle r="1" fill="url(https://ejemplo.invalid/a)"/></svg>',
        '<svg><use href="#a"/></svg>',
        "<svg><style>*{}</style></svg>",
        "<svg><foreignObject><p>a</p></foreignObject></svg>",
        "<svg><text>Faro</text></svg>",
        "<svg><p>a</p></svg>",
        '<div data-x="1">a</div>',
    ],
)
def test_lo_que_no_esta_en_la_lista_tira_la_pagina(malo: str) -> None:
    with pytest.raises(ValueError):
        web_marca.limpiar(pagina(resto=malo), "Faro")


@pytest.mark.parametrize(
    "bruto",
    [
        None,
        "no es html",
        pagina().replace('<span class="logo"></span>', ""),
        pagina() + "x" * 40000,
    ],
)
def test_sin_pagina_o_sin_huecos_no_sirve(bruto: str | None) -> None:
    with pytest.raises(ValueError):
        web_marca.limpiar(None if bruto is None else bruto[:40_000], "Otro")


def test_se_reescribe_con_huecos_y_todo_escapado() -> None:
    bruto = "```html\n" + pagina(resto="<!-- c --><p>Con Faro &lt;script&gt;</p>") + "\n```"
    plantilla, visible = web_marca.limpiar(bruto, "Faro")
    assert "```" not in plantilla and "<!-- c" not in plantilla
    assert "&lt;script&gt;" in plantilla and "Faro" not in plantilla  # el nombre, solo en su hueco
    assert "Leer sin ruido" in visible
    nombre = 'A<b>&"'
    hecho = web_marca.montar(plantilla, nombre, COLORES, None).decode()
    assert "A&lt;b&gt;&amp;&quot;" in hecho and "<b>" not in hecho
    assert f'content="{web_marca.CSP}"' in hecho and "default-src 'none'" in web_marca.CSP


@pytest.mark.parametrize(
    "colores",
    [
        COLORES,
        ["#ffff00", "#fffff0", "#ffffff"],
        ["#000000", "#000001", "#000002"],
        ["#f1c84b"],
        [],
    ],
)
def test_sean_cuales_sean_los_colores_se_lee(colores: list[str]) -> None:
    v = web_marca.variables(colores)
    assert web_marca.contraste(v["oscuro"], v["claro"]) >= 7
    assert web_marca.contraste(v["principal"], v["claro"]) >= 3
    assert web_marca.contraste(v["sobre-principal"], v["principal"]) >= 4.5


# --- la carpeta ---------------------------------------------------------------------------------


def test_nunca_pisa_nada_ni_sigue_enlaces(tmp_path: Path) -> None:
    repo, fuera = tmp_path / "repo", tmp_path / "fuera"
    repo.mkdir()
    fuera.mkdir()
    (fuera / "index.html").write_text("ajeno")
    (repo / "web").symlink_to(fuera)
    (repo / "web-2").write_text("un fichero mío")
    (repo / "web-3").symlink_to(tmp_path / "no-existe")
    puesta = web_marca.guardar(repo, b"nueva", None)
    assert puesta["ruta"] == "web-4/index.html"
    assert (fuera / "index.html").read_text() == "ajeno" and list(fuera.iterdir()) == [
        fuera / "index.html"
    ]
    assert (repo / "web-2").read_text() == "un fichero mío"
    assert not (tmp_path / "no-existe").exists()
    assert web_marca.guardar(repo, b"nueva", None) == puesta  # repetir no la duplica
    assert web_marca.leer(repo, puesta["ruta"]) == b"nueva"
    for mala in ("web/index.html", "../fuera/index.html", "web-4/otro", None):
        assert web_marca.leer(repo, mala) is None


@pytest.mark.parametrize("que", ["igual", "tocada", "borrada", "enlazada"])
def test_solo_se_rehace_si_nadie_la_ha_tocado(tmp_path: Path, que: str) -> None:
    puesta = web_marca.guardar(tmp_path, b"una", None)
    fichero, fuera = tmp_path / puesta["ruta"], tmp_path / "fuera.html"
    fuera.write_bytes(b"una")
    if que == "tocada":
        fichero.write_bytes(b"lo mio")
    elif que in ("borrada", "enlazada"):
        fichero.unlink()
        if que == "enlazada":
            fichero.symlink_to(fuera)
    web_marca.guardar(tmp_path, b"dos", puesta)
    assert fuera.read_bytes() == b"una"
    if que == "borrada":
        assert not fichero.exists()
    else:
        esperado = {"igual": b"dos", "tocada": b"lo mio", "enlazada": b"una"}[que]
        assert fichero.read_bytes() == esperado
    assert sorted(f.name for f in (tmp_path / "web").iterdir()) == (
        [] if que == "borrada" else ["index.html"]
    )


# --- la pieza -----------------------------------------------------------------------------------


def _carpetas(equipo: Equipo) -> list[str]:
    return sorted(f.name for f in equipo.cfg.scopes["faro"].repo.iterdir())


def _web(equipo: Equipo) -> str:
    return (equipo.cfg.scopes["faro"].repo / "web" / "index.html").read_text()


def _logo_de(html: str) -> str | None:
    m = re.search(r'src="data:image/svg\+xml;base64,([^"]+)"', html)
    return base64.b64decode(m[1]).decode() if m else None


def _principal(html: str) -> str:
    return re.search(r"--principal:(#\w{6})", html)[1]  # type: ignore[index]


def _al_dia(equipo: Equipo) -> None:
    """La página lleva el logo y los colores que tiene el proyecto, y ya no se debe nada."""
    html = _web(equipo)
    ruta = Bienvenida(equipo.store, equipo.cfg, None).logo("faro")
    assert ruta and _logo_de(html) == ruta.read_text()
    assert _principal(html) == web_marca.variables(_scope(equipo)["colores"])["principal"]
    assert "<title>Faro</title>" in html and "Leer sin ruido" in html
    assert _carpetas(equipo) == ["web"]
    doc = next(d for d in equipo.store.list("proyecto_nuevo") if d["id"].startswith("creado-"))
    deuda = doc["data"]["marca"]
    assert not any(deuda.get(k) for k in ("esperaWeb", "esperaLogo", "esperaColores"))
    assert not deuda.get("webSinGuardar") and doc["data"]["respuesta"]["faltan"] == []
    assert not list((equipo.cfg.data_dir / "proyecto_nuevo").glob("*"))


@pytest.mark.parametrize(
    "vuelo",
    [["web"], ["logo"], ["web", "logo"], ["logo", "web"], ["colores"]],
    ids=["web", "logo", "web-antes-que-logo", "logo-antes-que-web", "colores"],
)
@pytest.mark.parametrize("vez", ["primera", "otra"])
@pytest.mark.parametrize(
    "suceso", ["llega", "falla", "reinicio", "color-en-el-borrador", "color-creado", "logo-suyo"]
)
def test_lo_que_llega_tarde_a_la_pagina(
    casa: Path, vuelo: list[str], vez: str, suceso: str
) -> None:
    # Sin colores en lo contado, la primera marca los pone y el logo y la página los esperan.
    sin_colores = vuelo == ["colores"] and vez == "primera"
    equipo, motor, modelo = _motor(casa, Pintor(_ficha([] if sin_colores else COLORES)))
    mios = ["#7a1f7a", "#220022", "#fff0ff"]

    async def ir() -> None:
        bid = await _listo(motor)
        if vez == "otra":
            motor.marca(bid, "crear")
            await motor.esperar_marca()
            modelo.colores, modelo.logos = [marca_dicha(OTROS)], [svg("#00ff00")]
        if suceso == "falla":
            for pieza in vuelo:
                setattr(modelo, f"{pieza.replace('colores', 'colore')}s", ["x", "x"])
        for pieza in vuelo:
            modelo.parar(pieza)
        if vez == "otra":
            motor.marca(bid, "otra", motor.leer()["marca"]["id"])  # type: ignore[index]
        else:
            motor.marca(bid, "crear")
        if vuelo == ["colores"]:
            await asyncio.sleep(0.05)
        else:
            await _girar(
                motor,
                lambda v: all(
                    p["estado"] == ("haciendo" if p["id"] in vuelo else "listo")
                    for p in v["marca"]["piezas"]
                ),
            )
        if suceso == "color-en-el-borrador":
            motor.cambiar({"colores": mios})
        motor.marca(bid, "seguir")
        hecho = await asyncio.to_thread(motor.crear, False, bid)
        assert hecho["faltan"] == []
        assert await asyncio.to_thread(motor.crear, False, bid) == {**hecho, "creado": False}
        if suceso == "color-creado":
            _cambiar_despues(equipo, "colores")
        elif suceso == "logo-suyo":
            suyo = analisis.Logo(svg("#123456").encode(), ".svg", "")
            Bienvenida(equipo.store, equipo.cfg, None)._guardar_logo("faro", suyo)
        if suceso == "reinicio":
            for t in list(motor._haciendo):
                t.cancel()
            await motor.esperar_marca()
        else:
            for pieza in vuelo:
                modelo.soltar(pieza)
                await asyncio.sleep(0.05)
            await motor.esperar_marca()
        if suceso in ("falla", "reinicio"):
            otro = Pintor()
            otro.colores, otro.logos = [marca_dicha(OTROS)], [svg("#00ff00")]
            nuevo = Borrador(equipo.store, equipo.cfg, otro, equipo.ruta)
            nuevo.pendientes()
            await nuevo.esperar_marca()
            antes = len(otro.pedidos)
            nuevo.pendientes()
            await nuevo.esperar_marca()
            assert len(otro.pedidos) == antes

    asyncio.run(ir())
    # Lo que la persona puso después de crear solo llega a la página si algo llegó tras ello; lo
    # que se le debía al proyecto, siempre.
    if suceso in ("color-creado", "logo-suyo"):
        assert _carpetas(equipo) == ["web"]
        html = _web(equipo)
        if suceso == "color-creado":
            assert _scope(equipo)["colores"] == ["#0000aa", "#000011", "#eeeeff"]
        assert _principal(html) == web_marca.variables(_scope(equipo)["colores"])["principal"]
        ruta = Bienvenida(equipo.store, equipo.cfg, None).logo("faro")
        assert ruta and _logo_de(html) == ruta.read_text()
    else:
        _al_dia(equipo)


@pytest.mark.parametrize("primero", ["web", "logo"])
def test_la_pagina_que_la_persona_toco_no_se_rehace(casa: Path, primero: str) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.parar("logo")

    async def ir() -> str:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await _girar(motor, lambda v: v["marca"]["piezas"][2]["estado"] == "listo")
        await asyncio.to_thread(motor.crear, False, bid)
        assert "<img" not in _web(equipo)  # el logo aún no está
        (equipo.cfg.scopes["faro"].repo / "web" / "index.html").write_text("la he cambiado")
        modelo.soltar("logo")
        await motor.esperar_marca()
        return bid

    asyncio.run(ir())
    assert _web(equipo) == "la he cambiado" and _carpetas(equipo) == ["web"]


def test_si_no_se_puede_escribir_se_dice_y_se_completa_sin_duplicar(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    equipo, motor, _ = _motor(casa)
    bueno = web_marca.guardar

    def roto(*_: Any) -> None:
        raise OSError("disco lleno")

    async def ir() -> str:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        return bid

    bid = asyncio.run(ir())
    monkeypatch.setattr(web_marca, "guardar", roto)
    assert motor.crear(borrador=bid)["faltan"] == ["web"]
    assert motor.completar(bid)["faltan"] == ["web"]
    monkeypatch.setattr(web_marca, "guardar", bueno)
    assert motor.completar(bid)["faltan"] == []
    assert motor.completar(bid)["faltan"] == [] and motor.crear(borrador=bid)["faltan"] == []
    _al_dia(equipo)


def test_cambiar_de_nombre_o_color_se_ve_sin_rehacerla_y_al_crear_se_guarda(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)

    async def ir() -> str:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        return bid

    bid = asyncio.run(ir())
    antes = motor.leer()["marca"]["web"]  # type: ignore[index]
    primera = equipo.web.get(antes)
    assert primera.headers["content-security-policy"] == f"{web_marca.CSP}; sandbox"
    assert primera.headers["x-content-type-options"] == "nosniff"
    assert primera.headers["cache-control"] == "no-store"
    motor.cambiar({"nombre": "Farola"})
    despues = motor.cambiar({"colores": OTROS})["marca"]["web"]
    html = equipo.web.get(despues).text
    assert despues != antes and "Farola" in html and OTROS[0] in html
    assert [p for p, _, _ in modelo.pedidos].count("web") == 1
    assert equipo.web.get("/api/proyecto-nuevo/web/farola").status_code == 404
    sid = motor.crear(borrador=bid)["id"]
    guardada = equipo.ver(sid)["identidad"]["web"]
    assert guardada == f"/api/proyecto-nuevo/web/{sid}"
    r = equipo.web.get(guardada)
    assert r.text == (equipo.cfg.scopes[sid].repo / "web" / "index.html").read_text()
    assert "sandbox" in r.headers["content-security-policy"]
    equipo.web.cookies.clear()
    assert equipo.web.get(guardada).status_code == 401


def test_lo_personal_no_la_lleva(casa: Path) -> None:
    ficha = json.loads(_ficha(COLORES)) | {"tipo": "personal"}
    equipo, motor, modelo = _motor(casa, Pintor(json.dumps(ficha)))

    async def ir() -> str:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        return bid

    bid = asyncio.run(ir())
    visto = motor.leer()
    assert visto and [p["id"] for p in visto["marca"]["piezas"]] == ["colores", "logo"]
    assert visto["marca"]["web"] is None and not visto["marca"]["sinWeb"]
    assert "web" not in [p for p, _, _ in modelo.pedidos]
    assert motor.crear(borrador=bid)["faltan"] == [] and _carpetas(equipo) == []


def test_al_pasar_a_personal_y_volver(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)

    async def ir() -> str:
        bid = await _listo(motor)
        motor.cambiar({"tipo": "personal"})
        motor.marca(bid, "crear")
        await motor.esperar_marca()
        # A empresa: aún no hay página y se ofrece pedirla.
        marca = motor.cambiar({"tipo": "empresa"})["marca"]
        assert marca["sinWeb"] and marca["web"] is None
        motor.marca(bid, "reintentar")
        await motor.esperar_marca()
        assert motor.leer()["marca"]["web"]  # type: ignore[index]
        marca = motor.cambiar({"tipo": "personal"})["marca"]
        assert marca["web"] is None and equipo.web.get("/api/proyecto-nuevo/web").status_code == 404
        assert motor.cambiar({"tipo": "empresa"})["marca"]["web"]
        return bid

    bid = asyncio.run(ir())
    assert [p for p, _, _ in modelo.pedidos].count("web") == 1
    motor.cambiar({"tipo": "personal"})
    assert motor.crear(borrador=bid)["faltan"] == [] and _carpetas(equipo) == []


def test_una_pagina_con_cifras_inventadas_u_objetivos_no_sirve(casa: Path) -> None:
    _, motor, modelo = _motor(casa, Pintor(_ficha(COLORES)))
    modelo.webs = [pagina(titular="500 lectores ya"), pagina(titular="Dos mil lectores")]

    async def ir() -> None:
        bid = await _listo(motor)
        motor.marca(bid, "crear")
        await motor.esperar_marca()

    asyncio.run(ir())
    visto = motor.leer()
    assert visto and visto["marca"]["piezas"][2] == {
        "id": "web",
        "estado": "fallo",
        "motivo": "no_valido",
    }
    pedidos = [t for p, t, _ in modelo.pedidos if p == "web"]
    assert len(pedidos) == 2 and "publicar cada lunes" not in pedidos[0]  # el objetivo, no


def test_una_pagina_que_no_sale_se_dice_en_ajustes_y_se_reintenta(casa: Path) -> None:
    equipo, motor, modelo = _motor(casa)
    modelo.webs = ["x"] * 2

    async def ir() -> None:
        bid = await _listo(motor)
        modelo.parar("web")
        motor.marca(bid, "crear")
        await _girar(motor, lambda v: v["marca"]["piezas"][1]["estado"] == "listo")
        await asyncio.to_thread(motor.crear, False, bid)
        modelo.soltar("web")
        await motor.esperar_marca()
        modelo.webs = ["x"] * 6
        for _ in range(3):
            motor.pendientes()
            await motor.esperar_marca()
        assert equipo.ver("faro")["identidad"]["sinSalir"] == "web"
        assert motor.pendientes() == ["Faro"]
        modelo.webs = []
        await motor.reintentar_pendiente("faro")

    asyncio.run(ir())
    _al_dia(equipo)
    assert equipo.ver("faro")["identidad"]["sinSalir"] is None
    assert logo_dibujado.limpiar(svg("#ffffff")).decode() == _logo_de(_web(equipo))
    assert _apuntado(equipo, equipo.store.list("proyecto_nuevo")[0]["id"].removeprefix("creado-"))
