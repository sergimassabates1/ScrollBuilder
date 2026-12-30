"use strict";
// SB-823: una frase suya no puede quedarse sin voz ni herramienta. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const E = require(path.join(__dirname, "../../src/bandeja/llamada_web/llamada-live-eventos.js"));
const H = require(path.join(__dirname, "../../src/bandeja/llamada_web/llamada-live-herramientas.js"));

function montar() {
  const c = { t: 10000, abierto: false, habla: false, herramienta: false, mandados: [], traza: [] };
  c.ev = E.crear({
    api: async () => ({}), llamada: () => null, ahora: () => c.t, programar: () => 0,
    hablandoIA: () => c.habla, turnoAbierto: () => c.abierto, enHerramienta: () => c.herramienta,
    mandar: (m) => { c.mandados.push([c.t, m.realtimeInput.text]); return true; },
    registrar: (tipo, d) => c.traza.push([tipo, d.ms]),
  });
  c.ev.iniciar();
  c.pasan = (ms) => { for (let i = 0; i < ms; i += E.CFG.TICK_MS) { c.t += E.CFG.TICK_MS; c.ev.paso(); } };
  c.dice = () => { c.abierto = true; c.ev.notaVozPersona(); };
  return c;
}

test("un turno sin herramienta ni voz recibe respuesta en 6 s o menos, una sola vez", () => {
  for (const ruido of [false, true]) {
    const c = montar();
    c.dice();
    const t0 = c.t;
    for (let i = 0; i < 40; i++) { if (ruido) c.ev.notaMicro(1); c.pasan(E.CFG.TICK_MS); }
    assert.equal(c.mandados.length, 1);
    assert.ok(c.mandados[0][0] - t0 <= 6000, `${c.mandados[0][0] - t0} ms`);
    assert.match(c.mandados[0][1], /no has contestado/);
    assert.equal(c.traza[0][0], "sin_respuesta");
  }
});

test("con la voz contestando o una herramienta en marcha no se le recuerda nada", () => {
  const c = montar();
  c.dice(); c.herramienta = true; c.pasan(8000);
  c.herramienta = false; c.pasan(2000); // la herramienta acaba de contestar: la voz aún está a tiempo
  c.habla = true; c.abierto = false; c.pasan(8000);
  assert.equal(c.mandados.length, 0);
});

test("dos consultas tardías seguidas no se pisan", () => {
  const c = montar();
  c.ev.contar("una", 7000);
  c.ev.contar("otra", 7100);
  c.pasan(12000);
  assert.equal(c.mandados.length, 2);
  assert.ok(c.mandados[1][0] - c.mandados[0][0] >= E.CFG.ENTRE_CONSULTAS_MS);
});

test("«siguiente» con lo anterior retenido y la pantalla sin terminar de recargar se contesta igual", async () => {
  const pedidas = [];
  const h = H.crear({
    api: async (ruta, o) => {
      pedidas.push(o.cuerpo);
      if (o.cuerpo.ejecutar) return { ok: true, key: "c:uno", texto: "Respondida." };
      if (o.cuerpo.accion === "siguiente") return { ok: true, key: "c:dos", texto: "La 2 de 2." };
      return { ok: true, plan: true, key: "c:uno", espera_s: 50, compromiso: { accion: "aceptar", key: "c:uno" }, texto: "Entendido." };
    },
    evento: () => {},
    cartas: () => ({ estado: () => ({ actual: "c:uno" }), abrir: () => true, retener: () => true, enviando: () => true, resuelta: () => new Promise(() => {}) }),
    ext: () => ({ irA: () => {}, cargarBandeja: () => new Promise(() => {}), avisoBreve: () => {} }),
    timer: { set: () => 1, clear: () => {} },
  });
  await h.atender("mazo", { accion: "aceptar" });
  const t0 = Date.now();
  assert.equal(await h.atender("mazo", { accion: "siguiente" }), "La 2 de 2.");
  assert.ok(Date.now() - t0 < 6000);
  assert.deepEqual(pedidas.map((x) => x.accion), ["aceptar", "aceptar", "siguiente"]);
});

test("ni tras reconectar ni con la transcripción por detrás de la respuesta se le reclama", () => {
  const c = montar();
  c.dice(); c.ev.olvidarTurno(); c.pasan(8000);
  c.habla = true; c.pasan(800); c.habla = false; c.dice(); c.pasan(8000);
  assert.equal(c.mandados.length, 0);
});

test("el recordatorio no sale pegado a otro aviso", () => {
  const c = montar();
  c.ev.contar("una", 7000);
  c.pasan(4400); c.dice(); c.pasan(14000);
  assert.equal(c.mandados.length, 2);
  assert.ok(c.mandados[1][0] - c.mandados[0][0] >= E.CFG.SIN_RESPUESTA_MS);
});

test("con la recarga lenta, la carta contestada no se suelta hasta que la recarga llega", async () => {
  let llega, suelta = false;
  const h = H.crear({
    api: async (ruta, o) => (o.cuerpo.ejecutar ? { ok: true, key: "c:uno", texto: "Respondida." }
      : { ok: true, plan: true, key: "c:uno", espera_s: 0, compromiso: { accion: "aceptar", key: "c:uno" }, texto: "Entendido." }),
    evento: () => {},
    cartas: () => ({ estado: () => ({ actual: "c:uno" }), abrir: () => true, resuelta: async (k, o) => { await o.despues(); suelta = true; return true; } }),
    ext: () => ({ irA: () => {}, cargarBandeja: () => new Promise((ok) => { llega = ok; }), avisoBreve: () => {} }),
    timer: { set: () => 1, clear: () => {} },
  });
  await h.atender("mazo", { accion: "aceptar" });
  assert.equal(suelta, false);
  llega();
  await new Promise((r) => setImmediate(r));
  assert.equal(suelta, true);
});
