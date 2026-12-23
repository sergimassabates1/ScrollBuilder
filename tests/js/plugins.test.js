"use strict";
// Dónde sale cada plugin instalado: src/bandeja/web/nav-movil.js. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function nav() {
  const guardado = new Map();
  const nada = () => {};
  const ctx = {
    window: { addEventListener: nada }, document: { addEventListener: nada, documentElement: {}, visibilityState: "visible" },
    localStorage: { getItem: (k) => guardado.get(k) ?? null, setItem: (k, v) => guardado.set(k, String(v)) },
    setTimeout: () => 0, clearTimeout: nada, Date,
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../../src/bandeja/web/nav-movil.js"), "utf8"), ctx);
  return ctx.window.SBNAV;
}
const plano = (x) => JSON.parse(JSON.stringify(x));
const VISTAS = [["cartas", "Mazo"], ["chat", "Chat"], ["finanzas", "Finanzas"], ["p-habitos", "Hábitos"], ["plugins", "Plugins"], ["terminal", "Terminal"], ["p-gastos", "Gastos"]];

test("«Más» agrupa el gestor y cada plugin instalado bajo «Plugins»", () => {
  const grupos = plano(nav().distribuir(VISTAS).grupos);
  const g = grupos.find((x) => x.titulo === "Plugins");
  assert.deepEqual(g.vistas.map((v) => v[0]), ["plugins", "p-habitos", "p-gastos"]);
  assert.ok(!grupos.some((x) => x.titulo === "Otras vistas"));
});

test("un plugin fijado que ya no está no deja hueco y vuelve a su sitio al reaparecer", () => {
  const { fijas } = nav();
  fijas.cambiar("p-habitos", true);
  fijas.cambiar("p-gastos", true);
  assert.deepEqual(plano(fijas.lista([], (k) => k !== "p-habitos")), ["p-gastos"]);
  assert.deepEqual(plano(fijas.lista([], () => true)), ["p-habitos", "p-gastos"]);
});

test("un id de plugin largo se apunta recortado al tope del núcleo", () => {
  const { uso } = nav();
  uso.abre(`p-${"a".repeat(40)}`, "mas");
  assert.equal(uso.vista.length, 40);
});
