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

/* Lo que trae la instalación -> la barra sencilla del ordenador (null: no hay sencilla). En el móvil la barra es siempre
   la misma, se haya elegido la que se haya elegido. */
const CASOS = [
  [["cartas", "objetivos", "reunion", "demo"], "cartas objetivos chat reunion"],
  [["cartas", "objetivos", "reunion"], "cartas objetivos chat reunion"],
  [["cartas", "objetivos", "demo"], "cartas objetivos chat demo"],
  [["cartas", "objetivos"], "cartas objetivos chat"],
  [["cartas", "proyectos", "objetivos", "demo"], "cartas proyectos chat demo"],
  [["cartas", "demo", "reunion"], null],
  [["cartas", "demo"], null],
  [["cartas"], null],
  [["objetivos", "demo", "reunion"], null],
  [[], null],
];

for (const [extensiones, pc] of CASOS) {
  test(`barra sencilla con ${extensiones.join(", ") || "ninguna extensión"}`, () => {
    const vistas = ["bandeja", "chat", "directo", "ajustes", ...extensiones].map((id) => [id, id]);
    for (const esMovil of [true, false]) {
      const r = window.SBNAV.distribuir(vistas, new Set(), null, { simple: true, movil: esMovil });
      const siempre = window.SBNAV.distribuir(vistas, new Set(), null, { movil: esMovil });
      const espera = esMovil ? null : pc;
      assert.strictEqual(r.sencilla, pc !== null);
      assert.strictEqual(
        r.barra.map((b) => b[0]).join(" "),
        espera === null ? siempre.barra.map((b) => b[0]).join(" ") : espera,
      );
    }
  });
}

test("en el móvil: Feed, Chat y En directo, con Proyectos y Reuniones arriba en «Más»", () => {
  const vistas = ["cartas", "chat", "directo", "ajustes", "demo", "reunion", "proyectos"].map((id) => [id, id]);
  const r = window.SBNAV.distribuir(vistas, new Set(), null, { simple: true, movil: true });
  assert.strictEqual(r.barra.map((b) => b[0]).join(" "), "cartas chat directo");
  assert.strictEqual(r.grupos[0].vistas.slice(0, 2).map((v) => v[0]).join(" "), "proyectos reunion");
});
