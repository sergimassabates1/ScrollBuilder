"use strict";
// El Mazo del paquete con un tipo de carta de extensión (`registrarTipo`): lo que una extensión añade
// (un tipo, una fuente, unas respuestas, los colores de sus proyectos) entra en el reparto igual que
// los del núcleo. Cada fichero de test corre en su propio proceso: el registro no se cuela en otros.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const C = require(path.join(__dirname, "../../src/bandeja/mazo_web/cartas-puro.js"));
const M = require(path.join(__dirname, "../../src/bandeja/mazo_web/mazo-puro.js"));

const tarea = (id, scope, options) => ({ key: `t:${id}@x`, id, scope, title: "Elegir", text: "¿Cuál?", options, recommended: null, since: "2026-12-01T09:00:00Z", questions: [] });
const aviso = (key, scope, since) => ({ key, id: key, scope, since, texto: "Una nota" });

test("sin extensiones el Mazo solo trae pregunta, sí / no, acción en tu PC y demostración, con respuestas y sello", () => {
  assert.deepEqual(C.ORDEN, ["pregunta", "sino", "accion", "demostracion"]);
  for (const t of C.ORDEN) assert.ok(C.TIPOS[t].sello && C.TIPOS[t].nombre && C.TIPOS[t].respuestas.length >= 2, t);
  assert.deepEqual(C.repartir({ nota_por_ver: [aviso("n:1", "proy-a", "2026-12-01T00:00:00Z")] }), []); // una fuente que nadie registró no reparte nada
});

test("un tipo registrado por una extensión reparte sus cartas, con su orden y sus respuestas", () => {
  C.registrarTipo({
    id: "nota", nombre: "Nota", sello: "#2f9d8f", detalle: "Algo que se lee y se acepta", respuestas: ["Vale", "Cambiar"], despues: "sino", acepta: true,
    fuentes: [{ clave: "notas_por_ver", fuente: "nota" }],
    carta: (it) => ({ titulo: String(it.texto), texto: "", detalle: "", medios: [], pasos: [], cifras: [], sesion: null, tarea: null }),
    respuestasDe: () => [{ id: "vale", label: "Vale", primaria: true }, { id: "cambiar", label: "Cambiar" }],
  });
  assert.deepEqual(C.ORDEN, ["pregunta", "sino", "nota", "accion", "demostracion"]);
  const cartas = C.repartir({ notas_por_ver: [aviso("n:1", "proy-a", "2026-12-01T00:00:00Z")], preguntas: [tarea("PRA-9", "proy-a", ["A) Sí", "B) No"])] });
  assert.deepEqual(cartas.map((c) => [c.key, c.tipo]), [["n:1", "nota"], ["t:PRA-9@x", "sino"]]); // lo que más espera, primero: la nota es más antigua
  const nota = cartas.find((c) => c.tipo === "nota");
  assert.deepEqual(C.respuestasDe(nota).map((r) => r.label), ["Vale", "Cambiar"]);
});

test("agrupar: un montón por proyecto con lo que incluye por tipo, y «Para todos» aparte", () => {
  const b = {
    preguntas: [tarea("PRA-9", "proy-a", ["A) Sí", "B) No"]), tarea("PRB-1", "proy-b", ["A) Uno", "B) Dos", "C) Tres"])],
    notas_por_ver: [aviso("n:1", "proy-a", "2026-12-01T00:00:00Z"), aviso("n:2", "*", "2026-12-01T01:00:00Z")],
  };
  const g = C.agrupar(C.repartir(b), (s) => ({ "proy-a": "Proyecto A", "proy-b": "Proyecto B" }[s]));
  assert.equal(g.total, 4);
  assert.equal(g.nProyectos, 2);
  assert.deepEqual(g.proyectos.map((p) => [p.nombre, p.cartas.length]), [["Proyecto A", 2], ["Proyecto B", 1]]);
  assert.deepEqual(g.proyectos[0].tipos, [{ tipo: "sino", n: 1 }, { tipo: "nota", n: 1 }]);
  assert.deepEqual(g.paraTodos.cartas.map((c) => c.key), ["n:2"]);
});

test("una extensión da color propio a sus proyectos y el resto toma uno por su nombre", () => {
  C.registrarColores({ "proy-a": { a: "#c0703f", b: "#f2a53d", c: "#eba797" } });
  assert.deepEqual(Object.values(C.colorProyecto("proy-a")), ["#c0703f", "#f2a53d", "#eba797"]);
  assert.deepEqual(C.colorProyecto("proy-nuevo"), C.colorProyecto("proy-nuevo")); // estable por nombre
});

test("el reparto del Mazo lleva a la cubeta y la urgencia lo que una extensión registra", () => {
  M.registrar({ urgencia: (c) => (c.tipo === "nota" ? { nivel: 1, texto: "Sin prisa" } : null), cubo: (c) => (c.tipo === "nota" ? "cola" : null), tipoCarta: () => null, tarjetas: () => [] });
  const e = M.etiquetas({ tipo: "nota", scope: "proy-a", dato: { scopes: ["proy-a"] }, due: null }, new Date("2026-12-03T10:00:00Z"));
  assert.equal(e.urgencia.texto, "Sin prisa");
});

test("el logo de un proyecto lo da la extensión, y solo desde esta web", () => {
  C.registrarLogos({ "proy-a": "/ext/x/logos/a.svg", "proy-b": "https://fuera.example/b.svg" });
  assert.equal(C.logoProyecto("proy-a"), "/ext/x/logos/a.svg");
  assert.equal(C.logoProyecto("proy-b"), null);
  assert.equal(C.logoProyecto("constructor"), null);
});
