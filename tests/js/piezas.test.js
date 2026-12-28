const test = require("node:test");
const assert = require("node:assert/strict");
const { nivel, ordenMetas, pctDe } = require("../../src/bandeja/web/piezas.js");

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
