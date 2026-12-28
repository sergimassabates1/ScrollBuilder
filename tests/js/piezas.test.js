const test = require("node:test");
const assert = require("node:assert/strict");
const { conjunto, nivel, ordenMetas, pctDe } = require("../../src/bandeja/web/piezas.js");

test("el color del anillo dice el estado, no solo la cifra", () => {
  const m = (hechas, total, extra) => ({ estado: "activo", hechas, total, ...extra });
  assert.deepEqual([m(8, 10), m(3, 10), m(0, 10), m(0, 0)].map(nivel), ["ok", "casi", "", ""]);
  assert.equal(nivel(m(9, 10, { vencido: true })), "fuera");
  assert.equal(nivel(m(10, 10, { vencido: true })), "ok"); // hecho entero no está vencido
  assert.equal(nivel({ estado: "logrado", hechas: 1, total: 9 }), "ok");
  assert.equal(pctDe({ estado: "logrado", hechas: 1, total: 9 }), 100);
});

test("lo que cambió va primero sin perder el orden del servidor", () => {
  const l = [{ t: 1 }, { t: 2, cambio: "nuevo" }, { t: 3 }, { t: 4, cambio: "fecha" }];
  assert.deepEqual(ordenMetas(l).map((x) => x.t), [2, 4, 1, 3]);
});

test("un proyecto resume los suyos: lo que no tiene dato cuenta como 0, y vencido si alguno lo está", () => {
  const m = (hechas, total, extra) => ({ estado: "activo", hechas, total, ...extra });
  const c = conjunto([m(1, 2), m(0, 0), { estado: "logrado", hechas: 0, total: 0 }, { estado: "propuesto", hechas: 0, total: 5 }]);
  assert.deepEqual([pctDe(c), c.vencido], [50, false]);
  assert.equal(pctDe(conjunto([{ estado: "logrado" }, m(0, 0), m(0, 0), m(0, 0)])), 25); // un 100 es que está todo
  assert.equal(conjunto([m(0, 0)]).total, 0); // sin dato no es un 0 %
  assert.equal(nivel(conjunto([m(1, 2, { vencido: true })])), "fuera");
});
