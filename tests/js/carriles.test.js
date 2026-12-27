"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const C = require("../../src/bandeja/web/carriles.js");
const T0 = Date.parse("2026-12-24T10:00:00Z") / 1000;
const iso = (s) => new Date((T0 + s) * 1000).toISOString();
const ag = (id, ini, fin, mas = {}) => ({ id, padre: mas.padre || null, agente: { type: id, status: fin === null ? "running" : "completed", startedAt: iso(ini), ...(fin === null ? {} : { endedAt: iso(fin) }), ...mas.agente } });

test("cinco subagentes, dos a la vez y uno anidado: orden, tramos y ratos de Claude", () => {
  const lista = [ag("cfo", 40, 140), ag("cpo", 40, 180), ag("cto", 200, null), ag("critico", 280, null), ag("Explore", 215, 262, { padre: "cto" })];
  const c = C.calcular(lista, T0 + 370, T0);
  assert.deepEqual(c.filas.map((f) => [f.id, f.nivel]), [["cfo", 0], ["cpo", 0], ["cto", 0], ["Explore", 1], ["critico", 0]]);
  assert.deepEqual(c.filas.map((f) => [f.a, f.b]), [[0, 100], [0, 140], [160, 330], [175, 222], [240, 330]]);
  assert.equal(c.vivos, 2);
  assert.equal(c.total, 330);
  assert.deepEqual(c.claude, [[-40, 0], [140, 160]]);
  assert.deepEqual(c.eje, [0, 120, 240]);
});

test("sin hora de fin vale la duración; sin hora de inicio no se inventa la barra", () => {
  const lista = [ag("a", 0, 10, { agente: { endedAt: undefined, ms: 30000 } }), ag("b", 0, 5, { agente: { startedAt: undefined, ms: 9000 } })];
  const c = C.calcular(lista, T0 + 999, null);
  const de = (id) => c.filas.find((f) => f.id === id);
  assert.deepEqual([de("a").a, de("a").b], [0, 30]);
  assert.equal(de("b").a, null);
  const nada = C.calcular([lista[1]], T0, null);
  assert.deepEqual([nada.filas.length, nada.total, nada.eje.length], [1, 0, 0]);
});

test("sin hora de fin ni duración, una parada no sale como 0:00; y se cuenta aparte", () => {
  const c = C.calcular([ag("a", 0, 5, { agente: { endedAt: undefined, status: "stopped" } }), ag("b", 0, 9), ag("c", 0, 9, { agente: { status: "failed" } })], T0 + 99, null);
  assert.equal(c.filas.find((f) => f.id === "a").a, null);
  assert.deepEqual([c.vivos, c.fallos, c.parados, c.agentes], [0, 1, 1, 3]);
});

test("las tareas de aparte van al final, no cuentan como subagentes y no estiran el eje", () => {
  const c = C.calcular([{ ...ag("fondo:1", -500, null), aparte: true }, ag("a", 0, 60)], T0 + 900, null);
  assert.deepEqual(c.filas.map((f) => f.id), ["a", "fondo:1"]);
  assert.deepEqual([c.agentes, c.vivos, c.max], [1, 0, 60]);
  assert.deepEqual([c.filas[1].a, c.filas[1].b], [c.min, 60]);
  const sola = C.calcular([{ ...ag("fondo:1", 0, null), aparte: true }], T0 + 90, null);
  assert.deepEqual([sola.filas[0].a, sola.filas[0].b, sola.max], [0, 90, 90]);
});

test("un padre que no está o que se apunta a sí mismo no deja filas fuera", () => {
  const c = C.calcular([ag("a", 0, 5, { padre: "x" }), ag("b", 1, 5, { padre: "b" }), ag("c", 0, 3, { padre: "d" }), ag("d", 0, 3, { padre: "c" })], T0, null);
  assert.deepEqual(c.filas.map((f) => f.id).sort(), ["a", "b", "c", "d"]);
});

test("el eje no pasa de seis marcas, dure lo que dure", () => {
  for (const s of [1, 20, 154, 8071, 90000, 2e6]) {
    const n = C.calcular([ag("a", 0, s)], T0, null).eje.length;
    assert.ok(n >= 1 && n <= 6, `${s} s: ${n}`);
  }
});

test("la persona manda; con un tipo genérico, el encargo; y el reloj", () => {
  assert.deepEqual(C.nombres({ type: "mi-plugin:cto", description: "Construir" }), { nombre: "cto", detalle: "Construir" });
  assert.deepEqual(C.nombres({ type: "general-purpose", description: "Revisar el PR" }), { nombre: "Revisar el PR", detalle: "" });
  assert.deepEqual([C.reloj(47), C.reloj(725), C.reloj(3729)], ["0:47", "12:05", "1:02:09"]);
});

test("lo que acabó sin noticia no cuenta como terminado", () => {
  const con = (id, status) => ag(id, 0, 5, { agente: { status } });
  const c = C.calcular([con("a", "completed"), con("b", "unknown"), con("c", undefined), con("d", "failed"), con("e", "killed")], T0 + 9, null);
  assert.deepEqual([c.agentes, c.dudas, c.fallos, c.parados], [5, 2, 1, 1]);
});
