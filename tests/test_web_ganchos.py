"""Los ganchos de la web para extensiones: secciones dentro de Ajustes y En directo, elementos
de la Bandeja, valorador, control de pregunta y conversaciones propias.

Se ejecutan con Node y un DOM de mentira (`fixtures/app_ext_render.mjs` para app.js y
`fixtures/tablero_render.mjs` para tablero.js). Sin node, se saltan.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "bandeja" / "web"
FIX = Path(__file__).parent / "fixtures"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="sin node")

YO = {"usuario": "ana", "csrf": "x", "modelos": [], "web": "", "vistas": []}


def _con_script(codigo: str, **extra: Any) -> dict[str, Any]:
    """Escenario con una vista cuyo script ejecuta `codigo` al cargar (antes de pintar el tablero)."""
    vista = {
        "id": "uno",
        "nombre": "Uno",
        "script": "/ext/e/uno.js",
        "css": [],
        "grupo": "principal",
        "icono": None,
        "extension": "e",
    }
    return {"yo": {**YO, "vistas": [vista]}, "scripts": {"/ext/e/uno.js": codigo}, **extra}


def _ejecuta(tmp_path: Path, codigo: str, **extra: Any) -> dict[str, Any]:
    ruta = tmp_path / "escenario.json"
    ruta.write_text(json.dumps(_con_script(codigo, **extra)), encoding="utf-8")
    r = subprocess.run(
        [str(NODE), str(FIX / "app_ext_render.mjs"), str(WEB / "app.js"), str(ruta)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)  # type: ignore[no-any-return]


def _seccion(lugar: str, id_: str, extra: str = "") -> str:
    return (
        f"BandejaExt.seccion({lugar!r}, {{id: {id_!r}, {extra} "
        f"montar(donde, ctx) {{ __log.push('montar {lugar}/{id_} ' + (donde && donde.tag) + ' ' + JSON.stringify(ctx)); }},"
        f"cambios(l) {{ __log.push('cambios {id_} ' + JSON.stringify(l)); }} }});"
    )


# --- BandejaExt.seccion ----------------------------------------------------------------------


def test_una_seccion_registrada_se_monta_en_su_host_con_su_caja(tmp_path: Path) -> None:
    out = _ejecuta(
        tmp_path,
        _seccion("ajustes", "uso") + _seccion("ajustes", "otra"),
        ordenes=[["secciones", "ajustes", False]],
    )
    assert out["hosts"] == [{"lugar": "ajustes", "hijos": ["uso", "otra"]}]
    assert out["log"] == [
        'montar ajustes/uso section {"dato":1}',  # el ctx de la vista llega a `montar`
        'montar ajustes/otra section {"dato":1}',
    ]


def test_las_secciones_son_de_su_lugar(tmp_path: Path) -> None:
    out = _ejecuta(
        tmp_path,
        _seccion("ajustes", "a") + _seccion("directo", "d"),
        ordenes=[["secciones", "directo", False]],
    )
    assert out["hosts"] == [{"lugar": "directo", "hijos": ["d"]}]


def test_un_host_persistente_monta_tambien_las_que_llegan_despues(tmp_path: Path) -> None:
    # Ajustes se pinta una vez y los scripts de extensión pueden llegar después: las monta al llegar.
    out = _ejecuta(
        tmp_path,
        _seccion("ajustes", "temprana"),
        ordenes=[
            ["secciones", "ajustes", True],
            ["ejecutar", _seccion("ajustes", "tardia")],
            [
                "secciones",
                "ajustes",
                False,
            ],  # uno que no es persistente no se entera de las tardías
            ["ejecutar", _seccion("ajustes", "ultima")],
        ],
    )
    assert out["hosts"][0]["hijos"] == ["temprana", "tardia", "ultima"]
    assert out["hosts"][1]["hijos"] == ["temprana", "tardia"]


def test_el_sitio_lado_separa_los_bloques_de_ajustes(tmp_path: Path) -> None:
    out = _ejecuta(
        tmp_path,
        _seccion("ajustes", "grafico", "sitio: 'lado',") + _seccion("ajustes", "debajo"),
        ordenes=[["secciones", "ajustes", False, True], ["secciones", "ajustes", False, False]],
    )
    assert [h["hijos"] for h in out["hosts"]] == [["grafico"], ["debajo"]]


def test_una_seccion_que_falla_no_rompe_a_las_demas(tmp_path: Path) -> None:
    roto = "BandejaExt.seccion('ajustes', {id: 'roto', montar() { throw new Error('boom'); }});"
    out = _ejecuta(
        tmp_path, roto + _seccion("ajustes", "sana"), ordenes=[["secciones", "ajustes", False]]
    )
    assert out["hosts"][0]["hijos"] == ["sana"]  # la rota se quita de la vista
    assert any(
        linea.startswith("console.error: bandeja: falló la sección roto") for linea in out["log"]
    )


@pytest.mark.parametrize(
    "codigo",
    [
        "BandejaExt.seccion('otro-sitio', {id: 'x', montar() {}});",  # lugar desconocido
        "BandejaExt.seccion('ajustes', {id: 'X mal', montar() {}});",  # id inválido
        "BandejaExt.seccion('ajustes', {id: 'sin-montar'});",  # sin montar
        "BandejaExt.seccion('ajustes');",  # sin nada
    ],
)
def test_secciones_mal_declaradas_se_rechazan_sin_romper(tmp_path: Path, codigo: str) -> None:
    out = _ejecuta(tmp_path, codigo, ordenes=[["secciones", "ajustes", False]])
    assert out["hosts"] == [{"lugar": "ajustes", "hijos": []}]
    assert any(linea.startswith("console.error: bandeja:") for linea in out["log"])


def test_una_seccion_repetida_no_se_pisa(tmp_path: Path) -> None:
    out = _ejecuta(
        tmp_path,
        _seccion("ajustes", "dup") + _seccion("ajustes", "dup"),
        ordenes=[["secciones", "ajustes", False]],
    )
    assert out["hosts"][0]["hijos"] == ["dup"]
    assert any("sección repetida" in linea for linea in out["log"])


def test_las_secciones_oyen_los_cambios(tmp_path: Path) -> None:
    out = _ejecuta(tmp_path, _seccion("directo", "d"), ordenes=[["cambios", [["tasks", "A-1"]]]])
    assert out["log"] == ['cambios d [["tasks","A-1"]]']


def test_una_seccion_de_directo_registrada_tarde_repinta_el_tablero(tmp_path: Path) -> None:
    # El host de «En directo» se rehace en cada pintado: la sección tardía pide uno nuevo (y una de Ajustes, no).
    def registra(lugar: str) -> list[str]:
        out = _ejecuta(
            tmp_path,
            "",
            ordenes=[
                [
                    "ejecutar",
                    "window.SBT = {render() { __log.push('render'); }};"
                    f"BandejaExt.seccion({lugar!r}, {{id: 'tarde', montar() {{}}}});",
                ]
            ],
        )
        return [x for x in out["log"] if x == "render"]

    assert registra("directo") == ["render"]
    assert registra("ajustes") == []


# --- BandejaExt.itemBandeja -------------------------------------------------------------------


def _bandeja(**extra: Any) -> dict[str, Any]:
    # La forma de `/api/bandeja`: el servidor manda siempre todos los grupos, vacíos si no hay nada.
    vacio = {
        "preguntas": [],
        "preguntas_chat": [],
        "esperando": {},
        "en_marcha": [],
        "acciones_tuyas": [],
        "pospuestas": [],
    }
    return {"bandeja": {**vacio, **extra}}


ITEM = (
    "BandejaExt.itemBandeja('reparto', {contar: (d) => d.pct ? 1 : 0, "
    "tarjeta(d, b) { __log.push('tarjeta ' + JSON.stringify(d)); return document.createElement('div'); }});"
)


def test_un_item_de_la_bandeja_suma_a_lo_pendiente_y_pinta_su_tarjeta(tmp_path: Path) -> None:
    out = _ejecuta(
        tmp_path, ITEM, **_bandeja(reparto={"pct": {"a": 1}}), ordenes=[["montar-bandeja"]]
    )
    assert out["pendientes"] == 1
    assert out["log"] == ['tarjeta {"pct":{"a":1}}']


def test_sin_el_dato_en_la_bandeja_el_item_no_cuenta_ni_se_pinta(tmp_path: Path) -> None:
    out = _ejecuta(tmp_path, ITEM, **_bandeja(), ordenes=[["montar-bandeja"]])
    assert out["pendientes"] == 0
    assert out["log"] == []


def test_un_item_que_falla_no_rompe_la_bandeja(tmp_path: Path) -> None:
    roto = "BandejaExt.itemBandeja('reparto', {tarjeta() { throw new Error('boom'); }});"
    out = _ejecuta(tmp_path, roto, **_bandeja(reparto={"pct": {}}), ordenes=[["montar-bandeja"]])
    assert out["pendientes"] == 0  # sin `contar`, no suma
    assert any("falló el elemento reparto" in linea for linea in out["log"])


def test_item_mal_declarado_se_rechaza(tmp_path: Path) -> None:
    out = _ejecuta(tmp_path, "BandejaExt.itemBandeja('x', {});", **_bandeja(x=1))
    assert any(
        linea.startswith("console.error: bandeja: itemBandeja necesita") for linea in out["log"]
    )


# --- valorador, control de pregunta, hablarDe -------------------------------------------------


def test_sin_valorador_no_se_pinta_nada_y_con_el_se_pinta(tmp_path: Path) -> None:
    sin = _ejecuta(
        tmp_path, "", ordenes=[["ejecutar", "__log.push(String(SBN.valorador({que: {}})))"]]
    )
    assert sin["log"] == ["null"]
    con = _ejecuta(
        tmp_path,
        "BandejaExt.valorador((o) => ({sello: 1, lineas: 2, tira: 3, tipo: o.que.tipo}), () => true);",
        ordenes=[["ejecutar", "__log.push(JSON.stringify(SBN.valorador({que: {tipo: 'turno'}})))"]],
    )
    assert con["log"] == ['{"sello":1,"lineas":2,"tira":3,"tipo":"turno"}']


def test_un_valorador_que_escribe_cuenta_como_borrador(tmp_path: Path) -> None:
    out = _ejecuta(
        tmp_path,
        "BandejaExt.valorador(() => null, () => true);",
        ordenes=[["ejecutar", "__log.push(String(SBN.escribiendo()))"]],
    )
    assert out["log"] == ["true"]


@pytest.mark.parametrize(
    "campo", ["task", "texto", "adjuntos", "scope", "model", "1mal", "con espacio"]
)
def test_hablar_de_rechaza_campos_que_pisarian_el_cuerpo(tmp_path: Path, campo: str) -> None:
    out = _ejecuta(
        tmp_path,
        "",
        ordenes=[["ejecutar", f"BandejaExt.hablarDe({{campo: {campo!r}, id: 'x'}})"]],
    )
    assert any("hablarDe necesita campo e id" in linea for linea in out["log"])


def test_hablar_de_pide_un_id(tmp_path: Path) -> None:
    out = _ejecuta(tmp_path, "", ordenes=[["ejecutar", "BandejaExt.hablarDe({campo: 'reporte'})"]])
    assert any("hablarDe necesita campo e id" in linea for linea in out["log"])


def test_la_conversacion_propia_manda_su_campo_al_crear_la_sesion() -> None:
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "{ texto, [ext.ext.campo]: ext.id, adjuntos: ids }" in js
    assert "s.data[o.campo] === o.id" in js  # reabre la que ya existe


def test_el_control_de_pregunta_es_opcional_y_se_guarda_antes_de_enviar() -> None:
    js = (WEB / "app.js").read_text(encoding="utf-8")
    # Sin extensión, el control no pinta nada y no frena el envío.
    assert (
        "{ caja: null, pendiente: () => false, guardar: async () => true, it, ...(c || {}) }" in js
    )
    assert js.count("npq.pendiente()") == 2 and js.count("await npq.guardar()") == 2


# --- tablero.js: «En directo» ------------------------------------------------------------------


def test_directo_da_a_sus_secciones_el_host_y_el_contexto(tmp_path: Path) -> None:
    datos = {
        "scopes": [{"id": "proy-a", "name": "Proyecto A", "color": "#112233"}],
        "roles": [],
        "goals": [],
        "config": [],
        "gpu": [],
        "tasks": [{"id": "T-1", "scope": "proy-a", "status": "frontier", "title": "Una"}],
        "vistas": [],
    }
    ruta = tmp_path / "datos.json"
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    r = subprocess.run(
        [str(NODE), str(FIX / "tablero_render.mjs"), str(WEB / "tablero.js"), str(ruta)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout)
    pedidas = out["secciones"]
    assert pedidas and all(p["lugar"] == "directo" and p["conHost"] for p in pedidas)
    assert {p["vista"] for p in pedidas} == {"directo"}  # solo al abrir «En directo»
    assert pedidas[0]["scopes"] == ["proy-a"]
    assert pedidas[0]["yo"]["name"] == "Tú" and pedidas[0]["yo"]["cos"] is False
    assert pedidas[0]["cos"]["name"] == "Coordinación" and pedidas[0]["cos"]["cos"] is True
    assert (
        'id="dx-ext"' in out["vistas"]["directo"] and 'id="dx-ext-top"' in out["vistas"]["directo"]
    )
    # Lo de arriba (controles y gráfico) va antes del resumen, y el resto después.
    vista = out["vistas"]["directo"]
    assert vista.index('id="dx-ext-top"') < vista.index("dx-sum") < vista.index('id="dx-ext"')
    assert "dx-ext" not in out["vistas"]["silla"]


# --- ajustes-modelos.js -------------------------------------------------------------------------


def test_ajustes_cuelga_dos_huecos_para_las_secciones_de_extension() -> None:
    js = (WEB / "ajustes-modelos.js").read_text(encoding="utf-8")
    assert 'window.SBN.secciones("ajustes", lado, {}, true, (d) => d.sitio === "lado")' in js
    assert 'window.SBN.secciones("ajustes", debajo, {}, true, (d) => d.sitio !== "lado")' in js
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert ".aj-lado:empty{display:none}" in css and ".aj-ext:empty{display:none}" in css
    assert not re.search(r"sb\.nucleo|sb\.", js)


def test_una_seccion_de_la_bandeja_se_monta_bajo_ella(tmp_path: Path) -> None:
    """`BandejaExt.seccion("bandeja", …)`: un bloque que va debajo de la Bandeja."""
    out = _ejecuta(
        tmp_path,
        _seccion("bandeja", "cartas") + _seccion("ajustes", "uso"),
        ordenes=[["secciones", "bandeja", False]],
    )
    assert out["hosts"] == [{"lugar": "bandeja", "hijos": ["cartas"]}]
    assert out["log"] == ['montar bandeja/cartas section {"dato":1}']
