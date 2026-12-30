"use strict";
// SB-695: lo consultado que llega tarde no se pierde al reconectar ni pisa a la voz. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const E = require(path.join(__dirname, "../../src/bandeja/llamada_web/llamada-live-eventos.js"));

test("espera a que haya conexión y la voz calle, y reintenta si no sale", () => {
  let t = 10000, listo = false, habla = false, sale = false;
  const mandados = [], registrados = [];
  const ev = E.crear({
    api: async () => ({}), llamada: () => null, ahora: () => t, programar: () => 0,
    listo: () => listo, hablandoIA: () => habla, turnoAbierto: () => false,
    mandar: (m) => { if (sale) mandados.push(m); return sale; }, registrar: (tipo, d) => registrados.push([tipo, d.ms]),
  });
  ev.iniciar();
  ev.contar("tres tarjetas", 7500);
  const paso = (ms) => { t += ms; ev.paso(); };
  paso(2000); // reconectando
  listo = true; habla = true; paso(500); // la voz habla
  habla = false; paso(900); // calló, pero la conexión no traga
  assert.deepEqual([mandados.length, registrados.length], [0, 0]);
  sale = true; paso(400); paso(400);
  assert.equal(mandados.length, 1);
  assert.match(mandados[0].realtimeInput.text, /Ha llegado lo que estabas mirando.*«tres tarjetas»/);
  assert.deepEqual(registrados, [["consulta_tarde", 7500]]);
});
