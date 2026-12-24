// El aviso de coste del chat: src/bandeja/web/coste.js. `node --test tests/js`.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const C = require(path.join(__dirname, "../../src/bandeja/web/coste.js"));

const PESOS = { haiku: 0.35, sonnet: 1, opus: 2, fable: 4 };

test("Si el aviso sale donde no toca (o falta donde toca), se informa mal del coste", () => {
  const de = (modelo, tokens) => C.ver(modelo, tokens, PESOS, C.vacia(), "s");
  assert.deepEqual(de("opus", 0), { modelo: "opus", peso: 2, largo: false, k: 0 });
  assert.deepEqual(de("claude-fable-5-2", 182400), { modelo: "fable", peso: 4, largo: true, k: 182 });
  assert.equal(de("sonnet", 150000).largo, false); // el umbral es «más de»
  assert.equal(de("sonnet", 150001).largo, true);
  for (const m of ["sonnet", "haiku", "codex/default", "opencode/claude-opus-5", "ollama/opus", "", undefined]) {
    assert.equal(de(m, 0).modelo, null, String(m));
  }
  assert.equal(C.ver("opus", 0, {}, C.vacia(), "s").modelo, null); // sin peso del servidor no hay cifra
});

test("Si la ✕ no se recuerda o no se olvida cuando debe, el aviso molesta o no vuelve", () => {
  const mem = C.vacia();
  const ver = (modelo, tokens, conv = "s") => C.ver(modelo, tokens, PESOS, mem, conv);
  C.ocultar(mem, "s", ver("opus", 182000));
  assert.deepEqual([ver("opus", 190000).modelo, ver("opus", 190000).largo], [null, false]);
  assert.equal(ver("opus", 190000, "otra").modelo, "opus"); // solo en esa conversación
  // Sin datos todavía (la sesión aún no ha llegado) no se olvida nada.
  ver(undefined, undefined);
  assert.equal(ver("opus", 190000).modelo, null);
  // Cambia de modelo y vuelve: el del modelo reaparece; el de chat largo sigue oculto.
  ver("sonnet", 190000);
  assert.deepEqual([ver("opus", 190000).modelo, ver("opus", 190000).largo], ["opus", false]);
  // Compacta y vuelve a pasar el umbral.
  ver("opus", 40000);
  assert.equal(ver("opus", 160000).largo, true);
  // Lo ocultado antes de enviar el primer mensaje pasa a la conversación creada.
  const nueva = C.vacia();
  C.ocultar(nueva, "nueva", C.ver("fable", 0, PESOS, nueva, "nueva"));
  C.trasladar(nueva, mem, "nueva", "s9");
  assert.equal(ver("fable", 0, "s9").modelo, null);
});
