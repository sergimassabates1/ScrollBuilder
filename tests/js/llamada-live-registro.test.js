"use strict";
// Depuración de llamadas (ABC-342): agrupación de transcripciones, latencias por turno y el Markdown
// que se le pega al modelo juez. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const G = require(path.join(__dirname, "../../src/bandeja/llamada_web/llamada-live-puro.js"));
G.quienEs("Ana", "ana"); // el núcleo lo dice al emitir el token

test("agruparTranscripcion junta los trozos del mismo turno y cierra al cambiar de hablante", () => {
  let r = G.agruparTranscripcion(null, "Ana", "prepara", 1000, 3000);
  assert.equal(r.evento, null);
  r = G.agruparTranscripcion(r.actual, "Ana", "el informe", 2000, 3000);
  assert.equal(r.evento, null);
  assert.equal(r.actual.texto, "prepara el informe");
  assert.deepEqual(r.actual.trozos, ["prepara", "el informe"]);
  r = G.agruparTranscripcion(r.actual, "Bandeja", "vale", 3000, 3000);
  assert.deepEqual(r.evento, { tipo: "ana", t: 1000, texto: "prepara el informe", trozos: ["prepara", "el informe"] });
  assert.equal(r.actual.quien, "Bandeja");
  assert.deepEqual(G.cerrarTranscripcion(r.actual), { tipo: "ia", t: 3000, texto: "vale", trozos: ["vale"] });
  assert.equal(G.cerrarTranscripcion(null), null);
});

test("un hueco largo abre otro turno aunque sea el mismo hablante", () => {
  const r = G.agruparTranscripcion({ quien: "Ana", texto: "hola", trozos: ["hola"], t: 0, tUltimo: 0 }, "Ana", "otra cosa", 5000, 3000);
  assert.deepEqual(r.evento, { tipo: "ana", t: 0, texto: "hola", trozos: ["hola"] });
  assert.equal(r.actual.texto, "otra cosa");
});

test("latencias calcula cada turno y su mediana", () => {
  const eventos = [
    { tipo: "turno_fin", t: 1000 },
    { tipo: "primer_audio", t: 1300 },
    { tipo: "turno_fin", t: 3000 },
    { tipo: "primer_audio", t: 3500 },
    { tipo: "turno_fin", t: 5000 },
    { tipo: "primer_audio", t: 5400 },
  ];
  const l = G.latencias(eventos);
  assert.deepEqual(l.turnos.map((x) => x.ms), [300, 500, 400]);
  assert.equal(l.mediana, 400);
  assert.deepEqual(G.latencias([]), { turnos: [], mediana: 0 });
});

test("markdownJuez incluye prompt, línea de tiempo, latencias, votos y mejoras", () => {
  const md = G.markdownJuez({
    id: "ll-1",
    inicio: "2026-12-07T10:00:00Z",
    segundos: 60,
    motor: "gemini-4-live",
    setup: { hash: "abc123", version: "abc-342", instrucciones: "Sé breve.", herramientas: [{ name: "encargar" }] },
    eventos: [
      { t: 0, tipo: "inicio" },
      { t: 1000, tipo: "ana", texto: "prepara el informe" },
      { t: 1200, tipo: "turno_fin" },
      { t: 1500, tipo: "primer_audio" },
      { t: 1600, tipo: "herramienta", nombre: "encargar", args: "{}", resultado: "ok", ms: 12, enviada: true },
      { t: 1700, tipo: "error", mensaje: "se cayó" },
      { t: 1800, tipo: "mejora", texto: "más corto" },
    ],
    valoraciones: { 1: { valor: "bien", comentario: "claro" }, 4: { valor: "mal" } },
    nota: "buena llamada",
    mejoras: [{ t: 1800, texto: "más corto", estado: "nueva" }],
  });
  assert.match(md, /# Llamada ll-1/);
  assert.match(md, /Prompt: abc123/);
  assert.match(md, /## Instrucciones/);
  assert.match(md, /Sé breve\./);
  assert.match(md, /Ana: prepara el informe/);
  assert.match(md, /herramienta encargar/);
  assert.match(md, /ERROR: se cayó/);
  assert.match(md, /Mediana: 300 ms/);
  assert.match(md, /BIEN: claro/);
  assert.match(md, /## Nota general/);
  assert.match(md, /buena llamada/);
  assert.match(md, /\[nueva\] 00:02 más corto/);
});
