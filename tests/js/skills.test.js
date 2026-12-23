"use strict";
// La lógica del menú «/»: src/bandeja/web/skills.js. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { consulta, filtrar, partir, porNombre } = require(path.join(__dirname, "../../src/bandeja/web/skills.js"));

test("el menú solo sale mientras el mensaje es «/algo»", () => {
  assert.equal(consulta("/"), "");
  assert.equal(consulta("/mi-sk"), "mi-sk");
  assert.equal(consulta("/diseñ"), "diseñ");
  for (const t of ["", "hola /mi", "/home/ana", "/mi-skill ya"]) assert.equal(consulta(t), null, t);
});

test("primero lo que empieza así, luego una palabra, luego dentro y al final la descripción", () => {
  const l = [["a-precalcular", ""], ["otra", "sirve para calcular"], ["cfo-calcular", ""], ["calcular", ""]].map(([nombre, descripcion]) => ({ nombre, descripcion }));
  assert.deepEqual(filtrar(l, "cálc").map((s) => s.nombre), ["calcular", "cfo-calcular", "a-precalcular", "otra"]);
  assert.deepEqual(filtrar(l, "ot").map((s) => s.nombre), ["otra"]);
  assert.equal(filtrar(l, "").length, 4);
  const cpo = ["cpo-diseno", "cpo"].map((nombre) => ({ nombre, descripcion: "" }));
  assert.equal(filtrar(cpo, "cpo")[0].nombre, "cpo"); // escrita entera, gana aunque vaya después
});

test("se distingue la que se llama así de la que solo lo dice en su descripción", () => {
  const s = { nombre: "p-notas:leer-diario", descripcion: "Diseño" };
  for (const q of ["", "leer", "leer-d", "Diario", "p-notas:le"]) assert.equal(porNombre(s, q), true, q);
  for (const q of ["diseno", "eer"]) assert.equal(porNombre(s, q), false, q);
});

test("un mensaje que empieza por una skill se parte; una ruta, no", () => {
  assert.deepEqual(partir("/plugin:mi-skill dos\ntres"), ["/plugin:mi-skill", " dos\ntres"]);
  assert.equal(partir("/home/ana"), null);
  assert.equal(partir("hola"), null);
});
