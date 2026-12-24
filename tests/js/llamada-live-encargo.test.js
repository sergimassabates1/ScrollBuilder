"use strict";
// Encargar desde la llamada, con resultado (ABC-320): bandeja/src/bandeja/llamada_web/llamada-live-encargo.js.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const E = require(path.join(__dirname, "../../src/bandeja/llamada_web/llamada-live-encargo.js"));

const t0 = Date.parse("2026-12-07T10:00:00Z");
const iso = (s) => new Date(t0 + s * 1000).toISOString();
const turnos = [
  { n: 1, quien: "Bandeja", texto: "Dime", at: iso(0) },
  { n: 2, quien: "Ana", texto: "oye, lo del informe de precios", at: iso(5) },
  { n: 3, quien: "Bandeja", texto: "¿Para cuándo?", at: iso(9) },
  { n: 4, quien: "Ana", texto: "para el viernes, al CTO", at: iso(14) },
];

test("el brief cuenta desde que Ana empieza a hablar del encargo, no desde el saludo de la voz", () => {
  assert.equal(E.segundosDeBrief(turnos, 0, t0 + 20000, "Ana"), 15);
});

test("tras un encargo, el siguiente cuenta desde el primer turno de Ana posterior al anterior", () => {
  const mas = [...turnos, { n: 5, quien: "Ana", texto: "y otra cosa", at: iso(60) }];
  assert.equal(E.segundosDeBrief(mas, 4, t0 + 75000, "Ana"), 15);
  assert.equal(E.segundosDeBrief(mas, 5, t0 + 75000, "Ana"), 0, "sin turnos nuevos de Ana no hay brief");
});

test("sin transcripción, con fecha rota o con un reloj raro el brief es 0 o queda acotado", () => {
  assert.equal(E.segundosDeBrief([], 0, t0, "Ana"), 0);
  assert.equal(E.segundosDeBrief([{ n: 1, quien: "Ana", at: "ayer" }], 0, t0, "Ana"), 0);
  assert.equal(E.segundosDeBrief(turnos, 0, t0 - 99999, "Ana"), 0);
  assert.equal(E.segundosDeBrief(turnos, 0, t0 + 99999999, "Ana"), E.TOPE_S);
});

test("el cuerpo del encargo lleva la llamada, la persona y los segundos; sin ellos no manda basura", () => {
  assert.deepEqual(E.cuerpoEncargo({ llamada: "ll-1", proyecto: "acme", encargo: "X", texto: "T", persona: "cto", segundos: 15 }),
    { llamada: "ll-1", proyecto: "acme", encargo: "X", texto: "T", persona: "cto", brief_s: 15 });
  const c = E.cuerpoEncargo({ proyecto: "acme", encargo: "X", texto: "T" });
  assert.equal(c.persona, undefined);
  assert.equal(c.brief_s, 0);
});

// ABC-373: cada encargo nuevo es una tarea con su conversación; la de origen no recibe ninguno.
function servidor(tareaDeSesion) {
  const log = [];
  let n = 0;
  const api = async (ruta, o) => {
    log.push({ ruta, cuerpo: o.cuerpo });
    if (ruta === "/api/llamada/live/encargo") { n += 1; return { tarea: `VOZ-${n}`, session: { id: `s-nueva-${n}` } }; }
    if (ruta === "/api/llamada/live/voz-tiempo") return { tarea: tareaDeSesion || null };
    return {};
  };
  return { api, log };
}
const base = { llamada: "ll-1", proyecto: "acme", texto: "T", segundos: 7 };

test("llamando desde una conversación del mismo proyecto, dos encargos seguidos son dos tareas y dos conversaciones", async () => {
  const { api, log } = servidor(null);
  const a = await E.enviarEncargo({ ...base, api, sesion: "s-origen", encargo: "uno" });
  const b = await E.enviarEncargo({ ...base, api, sesion: "s-origen", encargo: "dos" });
  assert.deepEqual([a.tarea, b.tarea], ["VOZ-1", "VOZ-2"]);
  assert.deepEqual([a.sesion, b.sesion], ["s-nueva-1", "s-nueva-2"]);
  assert.equal(a.aqui || b.aqui, false);
  assert.ok(log.every((x) => x.ruta === "/api/llamada/live/encargo"), "nada se escribe en la conversación de origen");
});

test("sin conversación de origen el encargo también crea su tarea", async () => {
  const { api, log } = servidor(null);
  const r = await E.enviarEncargo({ ...base, api, sesion: null, encargo: "uno" });
  assert.equal(r.tarea, "VOZ-1");
  assert.equal(log.length, 1);
});

test("corregir desde la conversación de un encargo se escribe en ella y los segundos van a su tarea", async () => {
  const { api, log } = servidor("VOZ-9");
  const r = await E.enviarEncargo({ ...base, api, sesion: "s-voz-9", encargo: "cámbialo", enEstaConversacion: true });
  assert.deepEqual({ aqui: r.aqui, tarea: r.tarea, sesion: r.sesion }, { aqui: true, tarea: "VOZ-9", sesion: "s-voz-9" });
  assert.deepEqual(log.map((x) => x.ruta), ["/api/llamada/live/voz-tiempo", "/api/sesiones/s-voz-9/mensajes"]);
  assert.equal(log[0].cuerpo.segundos, 7);
  assert.equal(log[1].cuerpo.texto, "T");
});

test("desde la conversación de un encargo, lo que no es corregirlo es una tarea nueva", async () => {
  const { api, log } = servidor("VOZ-9");
  const r = await E.enviarEncargo({ ...base, api, sesion: "s-voz-9", encargo: "otra cosa" });
  assert.equal(r.aqui, false);
  assert.deepEqual(log.map((x) => x.ruta), ["/api/llamada/live/encargo"]);
});

test("pedir «en esta conversación» desde una que no es de un encargo crea la tarea nueva, sin escribir en ella", async () => {
  const { api, log } = servidor(null);
  const r = await E.enviarEncargo({ ...base, api, sesion: "s-origen", encargo: "x", enEstaConversacion: true });
  assert.equal(r.aqui, false);
  assert.equal(r.tarea, "VOZ-1");
  assert.ok(!log.some((x) => x.ruta.endsWith("/mensajes")));
});
