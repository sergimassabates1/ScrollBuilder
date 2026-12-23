"use strict";
// Qué espacio hay puesto y cuándo se vuelve solo: src/bandeja/web/espacios.js. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const CODIGO = fs.readFileSync(path.join(__dirname, "../../src/bandeja/web/espacios.js"), "utf8");
const almacen = (d) => { const m = new Map(Object.entries(d || {})); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; };
function abrir({ local, sesion, hash = "", tipo = "navigate" } = {}) {
  const nada = () => {};
  const ctx = {
    window: { addEventListener: nada }, localStorage: almacen(local), sessionStorage: almacen(sesion),
    document: { addEventListener: nada, visibilityState: "visible", getElementById: () => null, head: { appendChild: nada }, createElement: () => ({}) },
    location: { hash, pathname: "/", search: "" }, history: { replaceState: nada }, setInterval: () => 1, clearInterval: nada, Date, performance: { getEntriesByType: () => [{ type: tipo }] },
  };
  vm.createContext(ctx);
  vm.runInContext(CODIGO, ctx);
  return { E: ctx.window.SBESP, local: ctx.localStorage };
}
const P = { id: "mio", nombre: "Mío", espacio: { barra: [{ vista: "plugin", nombre: "Hoy" }, { vista: "feed", nombre: "Avisos" }] } };

test("sin elegir ninguno no cambia nada", () => {
  const { E } = abrir();
  assert.equal(E.aplicar([P]), false);
  assert.equal(E.activo, null);
});
test("el elegido se aplica, y se apaga si se quita, se bloquea o falla", () => {
  for (const luego of [[], [{ ...P, bloqueado: true }], [{ ...P, error: "roto" }], [{ ...P, espacio: null }]]) {
    const { E } = abrir({ local: { "sb-espacio": "mio" } });
    assert.equal(E.aplicar([P]), true);
    assert.equal(E.inicio(), "p-mio");
    assert.equal(E.nombre("cartas"), "Avisos");
    assert.equal(E.aplicar(luego), true);
    assert.equal(E.activo, null);
    assert.equal(E.elegido(), null);
  }
});
test("si la página se colgó, se vuelve; una pestaña sana al lado no cuenta", () => {
  const con = (sesion, latido, tipo) => abrir({ sesion, tipo, local: { "sb-espacio": "mio", ...(latido ? { "sb-espacio-latido": String(latido) } : {}) } }).E;
  const recien = { "sb-espacio-latido": String(Date.now() - 1000) };
  assert.ok(con(recien, 0, "reload").aviso);
  assert.ok(con({ "sb-espacio-latido": String(Date.now() - 60000) }).aviso);
  assert.equal(con(recien).elegido(), "mio"); // duplicar la pestaña copia la marca de la otra
  assert.ok(con({}, Date.now() - 60000).aviso);
  assert.equal(con({}, Date.now() - 1000).elegido(), "mio");
  assert.equal(con({}).elegido(), "mio");
});
test("#normal lo quita al abrir", () => assert.equal(abrir({ hash: "#normal", local: { "sb-espacio": "mio" } }).E.elegido(), null));
test("un color que no es un color no llega a la hoja de estilos", () => {
  const { E } = abrir();
  assert.equal(E.css({ claro: { acento: "red}body{display:none" } }), "");
  assert.match(E.css({ claro: { acento: "#b4451f" } }), /--accent:#b4451f/);
});
