const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const ruta = path.join(__dirname, "..", "..", "src", "bandeja", "web", "nav-movil.js");
const nada = () => {};
const window = { addEventListener: nada };
const document = { addEventListener: nada, documentElement: {}, visibilityState: "visible" };
const localStorage = { getItem: () => null, setItem: nada };
const contexto = { window, document, localStorage, setTimeout: () => 0, clearTimeout: nada, Date };
vm.runInNewContext(fs.readFileSync(ruta, "utf8"), contexto);

/* Lo que trae la instalación -> la barra sencilla en el móvil y en el ordenador (null: no hay sencilla). */
const CASOS = [
  [["cartas", "objetivos", "reunion", "demo"], "cartas objetivos reunion", "cartas objetivos chat reunion"],
  [["cartas", "objetivos", "reunion"], "cartas objetivos reunion", "cartas objetivos chat reunion"],
  [["cartas", "objetivos", "demo"], "cartas objetivos demo", "cartas objetivos chat demo"],
  [["cartas", "objetivos"], "cartas objetivos chat", "cartas objetivos chat"],
  [["cartas", "proyectos", "objetivos", "demo"], "cartas proyectos demo", "cartas proyectos chat demo"],
  [["cartas", "demo", "reunion"], null, null],
  [["cartas", "demo"], null, null],
  [["cartas"], null, null],
  [["objetivos", "demo", "reunion"], null, null],
  [[], null, null],
];

for (const [extensiones, movil, pc] of CASOS) {
  test(`barra sencilla con ${extensiones.join(", ") || "ninguna extensión"}`, () => {
    const vistas = ["bandeja", "chat", "directo", "ajustes", ...extensiones].map((id) => [id, id]);
    for (const [esMovil, espera] of [[true, movil], [false, pc]]) {
      const r = window.SBNAV.distribuir(vistas, new Set(), null, { simple: true, movil: esMovil });
      const siempre = window.SBNAV.distribuir(vistas, new Set(), null, { movil: esMovil });
      assert.strictEqual(r.sencilla, espera !== null);
      assert.strictEqual(
        r.barra.map((b) => b[0]).join(" "),
        espera === null ? siempre.barra.map((b) => b[0]).join(" ") : espera,
      );
    }
  });
}
