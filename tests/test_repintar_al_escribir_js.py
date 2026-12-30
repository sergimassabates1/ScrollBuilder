"""Los repintados en segundo plano de la Bandeja no pisan a quien escribe.

`app.js` es un solo bloque: con Node se sacan sus funciones y se corren con un DOM de mentira.
"""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

JS = Path(__file__).parents[1] / "src/bandeja/web/app.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="sin node")

GUION = r"""
const src = require("fs").readFileSync(process.argv[1], "utf8");
const fuente = (n) =>
  src.match(new RegExp(`\n  (async )?function ${n}\\([^]*?\n  }\n`))[0];
const el = (tagName, type, padre) => ({ tagName, type, padre, attrs: {}, isConnected: true,
  classList: { contains: () => false },
  setAttribute(k, v) { this.attrs[k] = v; },
  closest(s) { let n = this; while (n && !(s.slice(1, -1) in n.attrs)) n = n.padre; return n; } });
const document = { activeElement: null, querySelector: () => null };
const S = { dictando: 0, alSoltar: new Set(), push: false, scopes: [] };
const caja = el("DETAILS");
const EXT = { control: () => ({ caja }) };
let permiso = "default", pintadas = 0;
const deps = {
  S, EXT, document, buscadorEl: null, nodoB: { contains: () => true },
  nodoC: { contains: () => false }, PUSH: true, permiso: () => permiso,
  navigator: { serviceWorker: { register: async () => {}, addEventListener: () => {} } },
  suscribirPush: async () => { S.push = true; }, location: { search: "" },
  history: {}, abrirDeAviso: () => {}, pintarBandeja: () => { pintadas++; },
  seccionesOcupadas: () => false, pintarBarra: () => {}, avisosCambio: () => {}, avisosApagados: () => false,
  quitarAviso: () => {}, window: { dispatchEvent: () => {} },
};
deps.api = async () => [{ id: "p", name: "Proyecto" }];
const tablero = require("fs").readFileSync(process.argv[2], "utf8");
const trozo = (inicio, fin) => tablero.slice(tablero.indexOf(inicio), tablero.indexOf(fin));
// `setView` hasta donde suelta el campo, y `cargar` entera.
const soltar = tablero.match(/\n  const ae=document\.activeElement; if\(ae&&ae\.blur.*\n/)[0];
// Un método de `window.BandejaExt`, tal cual.
const metodo = (n) => src.match(new RegExp(`\n    ${n}\\([a-z, ]*\\) \\{[^]*?\n    },\n`))[0];
const scopes = fuente("cargarScopes");
const f = new Function(...Object.keys(deps),
  ["escribiendo", "campoEnUso", "controlPregunta", "iniciarPush", "pushCambiado"].map(fuente).join("")
  + (src.match(/\n  const SIN_CURSOR = .*\n/) || [""])[0] + scopes
  + "return { escribiendo, campoEnUso, controlPregunta, iniciarPush, cargarScopes };")(...Object.values(deps));
(async () => {
  f.controlPregunta({ id: "X-1" });
  const conCursor = (tag, type, padre) => {
    document.activeElement = el(tag, type, padre);
    return f.escribiendo();
  };
  const r = { nota: conCursor("INPUT", "text", caja), quien: conCursor("SELECT", "", caja),
    boton: conCursor("BUTTON", "button", caja), filtro: conCursor("SELECT", "", null) };
  r.ajuste = [false, true].map((disabled) => {
    const a = el("INPUT", "text");
    a.disabled = disabled;
    a.classList = { contains: (c) => c === "vis-juicio-campo" };
    document.activeElement = a;
    return f.escribiendo();
  });
  // Campos de escribir sin marca propia (la «Nota opcional», el título de una conversación, el
  // buscador del tablero, una fecha) y lo que no tiene cursor.
  r.campos = [["text", ""], ["search", ""], ["text", "q"], ["checkbox", ""], ["date", ""]]
    .map(([type, id]) => {
      const a = el("INPUT", type);
      a.id = id;
      document.activeElement = a;
      return f.escribiendo();
    });
  const arranque = async () => { pintadas = 0; await f.iniciarPush(); return pintadas; };
  document.activeElement = null;
  r.sinPermiso = await arranque();
  permiso = "granted";
  r.suscrito = await arranque();
  document.activeElement = el("TEXTAREA");
  r.escribiendo = await arranque();
  r.pendientes = S.alSoltar.size;
  S.sucioB = false;
  await f.cargarScopes();
  r.porRepintar = S.sucioB;
  const suelta = new Function("document", "SBN", soltar);
  r.soltados = [["INPUT", "text", caja], ["SELECT", "", caja], ["TEXTAREA", ""],
    ["BUTTON", "button", caja]].map(([tag, type, padre]) => {
    const a = el(tag, type, padre);
    let suelto = false;
    a.blur = () => { suelto = true; };
    document.activeElement = a;
    suelta(document, f);
    return suelto;
  });
  let marcas = 0, datos = {};
  const cargar = new Function("SBN", "D", "COLS", "got", "VER", "SRV", "window", "Event",
    trozo("async function cargar(refs){", "let sondeando") + "return cargar;")(
    { api: async () => datos, listaPorRepintar: () => { marcas++; } },
    { scopes: {}, tasks: {} }, ["scopes", "tasks"], {}, {}, {}, { dispatchEvent: () => {} },
    class {});
  const marca = async (refs, resp) => { marcas = 0; datos = resp; await cargar(refs); return marcas; };
  r.datos = [await marca(null, {}), await marca(["scopes/p"], { scopes: [{ id: "p", data: {} }] }),
    await marca(["scopes/p"], { borrados: ["scopes/p"] }),
    await marca(["tasks/X-1"], { tasks: [{ id: "X-1", data: {} }] })];
  r.tarde = [];
  for (const registrar of [(x) => x.itemBandeja("k", { tarjeta: () => null }),
    (x) => x.controlPregunta(() => ({})), (x) => x.bandeja({ nombre: "Otra", pintar() {} })]) {
    const s = { sucioB: false, listo: false, npqs: { "X-1": {} } };
    const api = new Function("S", "EXT", "return {" + ["itemBandeja", "controlPregunta", "bandeja"]
      .map(metodo).join("") + "};")(s, { items: new Map() });
    registrar(api);
    r.tarde.push(s.sucioB);
    if (s.npqs["X-1"] === undefined) r.huecosFuera = (r.huecosFuera || 0) + 1;
  }
  process.stdout.write(JSON.stringify(r));
})();
"""


@pytest.fixture(scope="module")
def res() -> dict[str, Any]:
    r = subprocess.run(
        [str(NODE), "-e", GUION, str(JS), str(JS.with_name("tablero.js"))],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    d: dict[str, Any] = json.loads(r.stdout)
    return d


def test_el_cursor_en_esto_no_me_lo_preguntes_frena_el_repintado(res: dict[str, Any]) -> None:
    """Si el sondeo repinta con el cursor en «Esto no me lo preguntes», la tarjeta sale del DOM:
    se pierde el foco y el móvil cierra el teclado a media línea."""
    assert (res["nota"], res["quien"]) == (True, True)
    # Un botón o el filtro de proyecto con el foco no dejan la Bandeja congelada.
    assert (res["boton"], res["filtro"]) == (False, False)


def test_el_cursor_en_que_cambiarias_frena_el_repintado(res: dict[str, Any]) -> None:
    """Si el sondeo repinta con el cursor en «Qué cambiarías» de una imagen por juzgar, la tarjeta
    se rehace: se borra lo escrito y el campo vuelve a esconderse."""
    # apagado (el veredicto ya se está enviando) no frena: la tarjeta se tiene que poner al día
    assert res["ajuste"] == [True, False]


def test_el_cursor_en_cualquier_campo_de_escribir_frena_el_repintado(res: dict[str, Any]) -> None:
    """La «Nota opcional» de una pregunta no tenía marca: el sondeo le quitaba el cursor. Igual
    el buscador del tablero y una fecha a medias; una casilla no tiene qué perder."""
    assert res["campos"] == [True, True, True, False, True]


def test_registrar_el_push_no_repinta_por_las_buenas(res: dict[str, Any]) -> None:
    """Si al acabar de registrar el service worker (un rato después de abrir) se repinta sin mirar,
    la tarjeta se sustituye bajo los dedos: se corta lo que se escribe o se toca."""
    assert res["sinPermiso"] == 0  # nada cambió: no hay nada que repintar
    assert res["suscrito"] == 1  # ya suscrito, el botón «Avisarme» tiene que irse
    assert (res["escribiendo"], res["pendientes"]) == (0, 1)  # espera a que suelte el cuadro


def test_los_proyectos_que_llegan_tarde_piden_repintar(res: dict[str, Any]) -> None:
    """Si la lista se pinta antes de llegar `/api/scopes` y nada la marca para repintar, las filas
    enseñan el id del proyecto («mi-web») en vez de su nombre hasta el siguiente cambio."""
    assert res["porRepintar"] is True


def test_cambiar_de_vista_suelta_el_campo_que_frena_el_repintado(res: dict[str, Any]) -> None:
    """Si `setView` deja el cursor en el control de una pregunta, `render()` se aplaza: tocar un
    aviso cambia de vista por dentro y la pantalla sigue en la Bandeja."""
    assert res["soltados"] == [True, True, True, False]


def test_los_datos_del_tablero_piden_repintar_la_lista(res: dict[str, Any]) -> None:
    """Si la lista se pinta antes de `/api/datos` y nada la marca, los proyectos se quedan en gris
    hasta recargar."""
    # todo, un proyecto cambiado y uno borrado marcan; una tarea suelta no
    assert res["datos"] == [1, 1, 1, 0]


def test_lo_que_una_extension_registra_antes_de_estar_listo_se_pinta(res: dict[str, Any]) -> None:
    """Si una tarjeta, el control de las preguntas o la vista alternativa llegan con la lista ya
    pintada y aún cargando, sin marca no salen hasta el siguiente cambio."""
    assert res["tarde"] == [True, True, True]
    assert res["huecosFuera"] == 1  # el control tira los huecos vacíos que guardaron las tarjetas


# `visuales.js` con lo justo de DOM: se escribe en «Qué cambiarías», la tarjeta se rehace y se mira.
BORRADOR = r"""
const vm = require("vm");
const h = (tag, attrs, ...hijos) => {
  const e = { tag, value: "", oir: {}, hidden: !!(attrs || {}).hidden, class: (attrs || {}).class,
    hijos: hijos.flat().filter((c) => c && typeof c === "object"), setAttribute() {}, focus() {},
    addEventListener(t, f) { e.oir[t] = f; }, append(...x) { e.hijos.push(...x); },
    replaceChildren(...x) { e.hijos = x; } };
  return e;
};
const window = { SBN: { h, poner: (e, ...x) => e.replaceChildren(...x.flat()) }, addEventListener() {} };
vm.runInNewContext(require("fs").readFileSync(process.argv[1], "utf8"),
  { window, document: { addEventListener() {} }, history: {}, console });
const busca = (e, c) => e.class === c ? e : e.hijos.map((x) => busca(x, c)).find(Boolean);
const tarjeta = (id) => busca(window.SBV.juicio({ id, clase: "imagen" }, { juzgar: async () => {} }),
  "vis-juicio-campo");
const id = "a".repeat(32);
const campo = tarjeta(id);
campo.value = "el título más grande";
campo.oir.input && campo.oir.input();
const otra = tarjeta(id);
process.stdout.write(JSON.stringify([otra.value, otra.hidden, tarjeta("b".repeat(32)).value]));
"""


def test_lo_escrito_en_que_cambiarias_sigue_al_rehacerse_la_tarjeta() -> None:
    r = subprocess.run(
        [str(NODE), "-e", BORRADOR, str(JS.with_name("visuales.js"))],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert json.loads(r.stdout) == ["el título más grande", False, ""]
