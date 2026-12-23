"use strict";
// La cola de audio de «Grabar con este móvil»: src/bandeja/reunion_web/grabadora.js. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const { crearCola } = require("../../src/bandeja/reunion_web/grabadora.js");
const tramo = (a, b) => Int16Array.from({ length: b - a }, (_, i) => a + i);

test("lo que no se confirma se vuelve a mandar igual, y lo confirmado a medias sigue por donde iba", () => {
  const c = crearCola();
  c.meter(tramo(0, 5)); c.meter(tramo(5, 10));
  assert.deepEqual([...c.sacar(7)], [0, 1, 2, 3, 4, 5, 6]);
  assert.deepEqual([...c.sacar(7)], [0, 1, 2, 3, 4, 5, 6]); // falló el envío
  c.confirmar(3);
  c.meter(tramo(10, 12));
  assert.equal(c.base, 3);
  assert.deepEqual([...c.sacar(99)], [3, 4, 5, 6, 7, 8, 9, 10, 11]);
  c.confirmar(12);
  assert.equal(c.pendientes, 0);
  c.confirmar(4); // una respuesta vieja que llega tarde no retrocede
  assert.equal(c.base, 12);
});
