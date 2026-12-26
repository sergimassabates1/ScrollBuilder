// «Esto no me lo preguntes» no se ofrece en lo que es de la persona, y una carta mal formada no tumba las demás.
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const P = require("../../src/bandeja/mazo_web/cartas-puro.js");

const carta = (regla, texto) => ({ tipo: "pregunta", titulo: texto, pasos: [{ pregunta: texto, opciones: [{ label: "Sí" }, { label: "No" }] }], dato: { regla } });

test("la regla solo se ofrece si el PC dice que sí, y nunca en lo que se contesta tocando", () => {
  assert.equal(P.admiteRegla(carta([true], "¿De qué color va el botón?")), true);
  assert.equal(P.admiteRegla(carta([false], "¿De qué color va el botón?")), false);
  assert.equal(P.admiteRegla(carta(undefined, "¿De qué color va el botón?")), false); // ante la duda, no
  assert.equal(P.admiteRegla(carta([true], "¿Borramos la base de datos?")), false);
});

test("una carta mal formada se salta y las demás salen", () => {
  const items = [{ key: "a", id: "a", scope: "demo", questions: 7, text: null, options: 5 }, { key: "b", id: "b", scope: "demo", text: "¿Seguimos?", options: ["Sí", "No"] }];
  const salen = P.repartir({ preguntas_chat: items.slice(0, 1), preguntas: items.slice(1) });
  assert.ok(salen.some((c) => c.key === "b"));
});
