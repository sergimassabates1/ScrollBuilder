// Pinta todas las vistas y fichas de tablero.js con un DOM mínimo y los datos de un JSON.
// Uso: node tablero_render.mjs <tablero.js> <datos.json>. Imprime {vistas, fichas, ids, montajes} en JSON.
// `datos.vistas` son las vistas de extensión que app.js daría a `SBN.vistasExt()`.
import fs from "node:fs";
import vm from "node:vm";

const [src, rutaDatos] = process.argv.slice(2);
const datos = JSON.parse(fs.readFileSync(rutaDatos, "utf8"));
const nodo = () => ({ innerHTML: "", scrollTop: 0, scrollLeft: 0, style: {}, contains: () => false, replaceWith() {}, remove() {}, appendChild() {}, querySelector: () => null, querySelectorAll: () => [] });
const nodos = { "#root": nodo(), "#sheet-host": nodo(), "#montaje": nodo(), "#dx-ext": nodo(), "#dx-ext-top": nodo(), "#mas-host": nodo() };
const montajes = [];
const secciones = []; // lo que tablero.js pidió a SBN.secciones, con la vista abierta en ese momento
let boot = null;
const relojes = []; // lo que tablero.js pidió a `SBN.cada`
const SBN = {
  api: async (p) => (p.startsWith("/api/datos") ? datos : { seq: 0, cambios: [] }),
  arrancar: (b) => { boot = b; },
  cada: (nombre, ms, fn) => { relojes.push({ nombre, ms, fn }); }, // el reloj único de app.js (reloj.js): aquí solo se anota
  montar(vista, donde) { montajes.push({ vista, conDonde: donde === nodos["#montaje"] }); },
  cambios() {}, escribiendo: () => false, alSoltar() {}, pendientes: () => 0, terminadas: () => 0,
  enfocarTarjeta() {}, hablarDeTarea() {}, dentro: () => true, montarUso() {},
  vistasExt: () => datos.vistas || [],
  esperando: (id) => (datos.esperando && datos.esperando[id]) || null, // {session, desde, dias}
  abrirSesion() {},
  secciones(lugar, host, ctx) {
    secciones.push({
      lugar, conHost: host === nodos["#dx-ext"] || host === nodos["#dx-ext-top"], vista: (SBTx ? SBTx.vista() : null),
      scopes: ctx.scopes().map((x) => x.id), yo: ctx.quien("yo", "proy-a"), cos: ctx.quien("cos", "proy-a"),
    });
  },
};
let SBTx = null;
const ctx = {
  window: { SBN, addEventListener() {}, dispatchEvent() {} },
  document: { documentElement: { classList: { toggle() {} }, style: { setProperty() {} } }, visibilityState: "visible", activeElement: null, querySelector: (s) => nodos[s] || null, querySelectorAll: () => [], addEventListener() {}, createElement: nodo, body: { appendChild() {} }, hidden: false },
  location: { hash: "", pathname: "/", search: "" },
  history: { replaceState() {}, pushState() {} },
  localStorage: { getItem: () => null, setItem() {} },
  sessionStorage: { getItem: () => null, setItem() {} },
  setInterval: () => 0, setTimeout: () => 0, clearTimeout() {},
  requestAnimationFrame: (f) => f(),
  Event: class {},
  navigator: {}, console,
};
vm.createContext(ctx);
const nav = new URL("nav-movil.js", "file://" + src.replace(/[^/]*$/, ""));
vm.runInContext(fs.readFileSync(new URL("../../src/bandeja/web/areas.js", import.meta.url), "utf8"), ctx, { filename: "areas.js" });
vm.runInContext(fs.readFileSync(nav, "utf8"), ctx, { filename: "nav-movil.js" }); // la barra del móvil que tablero.js usa
vm.runInContext(fs.readFileSync(src, "utf8"), ctx, { filename: "tablero.js" });
await boot();
const T = ctx.window.SBT;
SBTx = T;
const out = { vistas: {}, fichas: {}, ids: {}, montajes, secciones, menu: nodos["#root"].innerHTML, vistaInicial: T.vista() };
T.abrirMas();
out.mas = nodos["#mas-host"].innerHTML; // el buscador de «Más», abierto
const ext = (datos.vistas || []).map((v) => v.id);
for (const v of ["silla", "directo", "empresas", "roles", "todas", ...ext]) {
  T.setView(v);
  out.vistas[v] = nodos["#root"].innerHTML;
}
for (const s of datos.scopes) {
  for (const tab of ["tareas", "crono", "equipo"]) {
    T.abrirEmpresa(s.id, tab);
    out.vistas[`empresa-${s.id}-${tab}`] = nodos["#root"].innerHTML;
  }
}
for (const t of datos.tasks) {
  T.openTaskSheet(t.id);
  out.fichas[`tarea-${t.id}`] = nodos["#sheet-host"].innerHTML;
  out.ids[t.id] = (T.tarea(t.id) || {}).id;
}
for (const r of datos.roles) {
  T.openRoleSheet(r.id);
  out.fichas[`rol-${r.id}`] = nodos["#sheet-host"].innerHTML;
}
console.log(JSON.stringify(out));
