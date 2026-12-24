"use strict";
// La lógica del menú «/»: src/bandeja/web/skills.js. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { agrupar, consulta, corto, filtrar, partir, porNombre, titulo } = require(path.join(__dirname, "../../src/bandeja/web/skills.js"));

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

test("sin buscar, un grupo por origen: plugins, Scroll Builder, harness, las tuyas y Claude", () => {
  const l = [["review", "claude"], ["mia", "tuyas"], ["cpo", "equipo"], ["bandeja:area-tech", "bandeja"], ["p-a:x", "p-a", "A"], ["p-b:y", "p-b", "B"], ["suelta"]].map(([nombre, origen, de]) => ({ nombre, origen, de }));
  assert.deepEqual(agrupar(l).map(([g, s]) => [g, s.map(corto).join()]), [["plugins", "x,y"], ["bandeja", "area-tech"], ["equipo", "cpo"], ["tuyas", "mia"], ["proyecto", "suelta"], ["claude", "review"]]);
  assert.equal(titulo("frontend-design"), "Frontend Design");
});

test("el nombre que enseña la fila, escrito entero, gana a otro que empieza igual", () => {
  const l = ["crear-plugin-python", "bandeja:crear-plugin"].map((nombre) => ({ nombre, descripcion: "" }));
  assert.equal(filtrar(l, "crear-plugin")[0].nombre, "bandeja:crear-plugin");
  const dos = ["p-finanzas:calcular", "calcular"].map((nombre) => ({ nombre, descripcion: "" }));
  assert.equal(filtrar(dos, "calcular")[0].nombre, "calcular");
});
