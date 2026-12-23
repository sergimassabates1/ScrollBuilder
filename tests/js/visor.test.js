"use strict";
// Las cuentas del visor: src/bandeja/web/visor-puro.js. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const Z = require(path.join(__dirname, "../../src/bandeja/web/visor-puro.js"));

test("arrastrar arriba o abajo lo suficiente cierra; poco, vuelve", () => {
  assert.equal(Z.alSoltar("y", -140, -0.1), "cerrar");
  assert.equal(Z.alSoltar("y", 140, 0.1), "cerrar");
  assert.equal(Z.alSoltar("y", 60, 0.1), null);
});

test("un golpe rápido vale con poco recorrido, pero no si va al revés", () => {
  assert.equal(Z.alSoltar("y", -40, -0.9), "cerrar");
  assert.equal(Z.alSoltar("y", -40, 0.9), null);
  assert.equal(Z.alSoltar("x", -30, -0.8), "siguiente");
});

test("a un lado se pasa de visual", () => {
  assert.equal(Z.alSoltar("x", -90, 0), "siguiente");
  assert.equal(Z.alSoltar("x", 90, 0), "anterior");
});

test("al cerrar, la imagen encoge y el fondo se apaga, con tope", () => {
  assert.equal(Z.fondoAlCerrar(0), 1);
  assert.equal(Z.fondoAlCerrar(900), 0);
  assert.equal(Z.escalaAlCerrar(9000), 0.7);
});

test("un PDF, más alto que la pantalla, solo cierra desde su extremo y hacia fuera", () => {
  const vh = 800, ih = 4000, arriba = { z: 1, x: 0, y: 1600 }, abajo = { z: 1, x: 0, y: -1600 }, medio = { z: 1, x: 0, y: 0 };
  assert.equal(Z.enExtremo(abajo, -10, vh, ih), true);
  assert.equal(Z.enExtremo(abajo, 10, vh, ih), false);
  assert.equal(Z.enExtremo(arriba, 10, vh, ih), true);
  assert.equal(Z.enExtremo(medio, -10, vh, ih), false);
});

test("quitar el zoom de un PDF deja la página que se leía; el de una imagen, centrada", () => {
  const vw = 400, vh = 800, tops = [0, 1000, 2000, 3000];
  const e = Z.zoomEn({ z: 1, x: 0, y: -1000 }, 2.5, 50, 100, vw, vh, 400, 4000);
  assert.equal(Z.paginaEn(Z.alAjuste(e, 0, 0, vw, vh, 400, 4000), 4000, tops), Z.paginaEn(e, 4000, tops));
  assert.deepEqual(Z.dobleToque({ z: 2.5, x: 80, y: -40 }, 10, 10, vw, vh, 400, 600), { z: 1, x: 0, y: 0 });
});
