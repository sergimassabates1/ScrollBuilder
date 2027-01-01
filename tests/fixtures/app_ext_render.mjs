// Arranca app.js con un DOM de mentira y un escenario de vistas de extensión.
// Uso: node app_ext_render.mjs <app.js> <escenario.json>. Escenario:
//   {yo: {...respuesta de /api/yo...}, scripts: {url: "código JS"}, bandeja: {...respuesta de /api/bandeja...},
//    ordenes: [["montar", "id"], ["cambios", [["tasks","T-1"]]], ["secciones", "ajustes", true],
//              ["ejecutar", "código JS que corre ya, con la web arrancada"], ["montar-bandeja"]]}
// Imprime {vistas, enlaces, log, api} en JSON: lo que app.js dio al menú, lo que cargó y lo que
// hicieron las vistas registradas (cada script añade líneas a `globalThis.__log`).
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const [src, rutaEsc] = process.argv.slice(2);
const esc = JSON.parse(fs.readFileSync(rutaEsc, "utf8"));
const enlaces = { css: [], js: [] };
function el(tag) {
  const oyentes = {};
  const e = {
    tag, attrs: {}, hijos: [], textContent: "", hidden: false, dataset: {}, style: {}, value: "",
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    append(...x) { x.forEach((n) => { if (n && typeof n === "object") n.padre = e; }); e.hijos.push(...x); e.alAnadir && e.alAnadir(); },
    replaceChildren(...x) { x.forEach((n) => { if (n && typeof n === "object") n.padre = e; }); e.hijos = x; }, replaceWith() {},
    remove() { if (e.padre) e.padre.hijos = e.padre.hijos.filter((n) => n !== e); e.padre = null; }, // como el DOM real
    addEventListener(t, f) { (oyentes[t] ||= []).push(f); }, removeEventListener() {},
    dispara(t) { (oyentes[t] || []).forEach((f) => f()); },
    setAttribute(k, v) { e.attrs[k] = String(v); }, getAttribute: (k) => e.attrs[k] ?? null,
    querySelector: () => null, querySelectorAll: () => [], contains: () => false, focus() {}, blur() {},
    isConnected: false, insertBefore() {}, closest: () => null, scrollIntoView() {}, matches: () => false,
  };
  return e;
}
const nodos = {};
const head = el("head");
head.append = (n) => {
  if (n.tag === "link") enlaces.css.push(n.attrs.href);
  if (n.tag === "script") {
    enlaces.js.push(n.attrs.src);
    const codigo = esc.scripts && esc.scripts[n.attrs.src];
    setTimeout(() => {
      if (codigo === undefined) { n.dispara("error"); return; }
      try { vm.runInContext(codigo, ctx, { filename: n.attrs.src }); } catch (e) { ctx.__log.push("script lanzó: " + e.message); }
      n.dispara("load");
    }, 0);
  }
};
// Con `reloj: true` el tiempo es de mentira: `setTimeout`, `Date.now` y `visibilitychange` los mueve el escenario.
const falso = { t: 1_000_000, cola: [], id: 0, oyentes: [], peticiones: [] };
const RelojFalso = class extends Date { static now() { return falso.t; } };
const avanzar = (ms) => {
  const fin = falso.t + ms;
  for (;;) {
    falso.cola.sort((a, b) => a.cuando - b.cuando || a.id - b.id);
    const sig = falso.cola[0];
    if (!sig || sig.cuando > fin) break;
    falso.cola.shift();
    falso.t = Math.max(falso.t, sig.cuando);
    sig.fn();
  }
  falso.t = fin;
};
const silencio = { ...console, error: (...a) => ctx.__log.push("console.error: " + a.map(String).join(" ")) };
const ctx = {
  console: silencio, setInterval: () => 0, clearInterval() {},
  setTimeout: esc.reloj ? (fn, ms) => { const id = ++falso.id; falso.cola.push({ id, fn, cuando: falso.t + (ms || 0) }); return id; } : setTimeout,
  clearTimeout: esc.reloj ? (id) => { falso.cola = falso.cola.filter((x) => x.id !== id); } : clearTimeout,
  Date: esc.reloj ? RelojFalso : Date, Notification: esc.notificacion ? Object.assign(function Notification() {}, { permission: esc.notificacion }) : undefined,
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }), addEventListener() {}, dispatchEvent() {}, __log: [],
  document: {
    querySelector: (s) => nodos[s] || (nodos[s] = el(s)), addEventListener(t, f) { if (t === "visibilitychange") falso.oyentes.push(f); }, createElement: el,
    createTextNode: (t) => ({ t }), createDocumentFragment: () => el("frag"), head, body: el("body"), documentElement: { dataset: {}, toggleAttribute() {} },
    hidden: false, activeElement: null, title: "",
  },
  location: { origin: "https://bandeja.test", href: "https://bandeja.test/", hash: "", pathname: "/", search: "" },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  navigator: {}, history: { state: null, pushState() {}, replaceState() {} }, URL, Node: class {}, Event: class {},
  requestAnimationFrame: (f) => f(), IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} }, Blob: class {},
  FormData: class {}, EventSource: class {}, URLSearchParams, AbortController,
  fetch: async (ruta) => {
    falso.peticiones.push(ruta);
    const cuerpo = ruta === "/api/yo" ? esc.yo : ruta === "/api/scopes" || ruta === "/api/sesiones" ? []
      : ruta === "/api/bandeja" ? (esc.bandeja || { preguntas: [], preguntas_chat: [], esperando: {} }) : {};
    return { status: 200, ok: true, json: async () => cuerpo };
  },
};
ctx.window = ctx;
ctx.globalThis = ctx;
vm.createContext(ctx);
// Lo que index.html carga antes de app.js y que app.js usa al arrancar.
for (const f of ["reloj.js", "cola-envio.js", "cache-rapida.js", "novedades.js", "suscripciones.js"]) {
  vm.runInContext(fs.readFileSync(path.join(path.dirname(src), f), "utf8"), ctx, { filename: f });
}
vm.runInContext(fs.readFileSync(src, "utf8"), ctx, { filename: "app.js" });

const out = { vistas: null, enlaces, log: ctx.__log, api: Object.keys(ctx.BandejaExt || {}).sort(), antesDelLogin: ctx.SBN.vistasExt() };
await ctx.SBN.arrancar(async () => { out.vistas = ctx.SBN.vistasExt(); });
out.pendientes = ctx.SBN.pendientes();
const hosts = [];
for (const [orden, arg, a2, a3] of esc.ordenes || []) {
  if (orden === "montar") ctx.SBN.montar(arg, el("div"));
  if (orden === "cambios") ctx.SBN.cambios(arg);
  if (orden === "avanzar") avanzar(arg); // ms de tiempo de mentira (con `reloj: true`)
  if (orden === "oculta") { ctx.document.hidden = !!arg; falso.oyentes.forEach((f) => f()); } // la pestaña se oculta o vuelve
  if (orden === "marca") out[arg] = falso.peticiones.splice(0); // las peticiones hechas desde la última marca
  if (orden === "ejecutar") vm.runInContext(arg, ctx, { filename: "orden.js" });
  if (orden === "montar-bandeja") ctx.SBN.montar("bandeja", el("div"));
  if (orden === "secciones") { // ["secciones", lugar, persistente, lado?]: lado true = solo los de sitio «lado»
    const host = el("div");
    host.lugar = arg;
    const filtro = a3 === undefined ? undefined : (d) => (d.sitio === "lado") === !!a3;
    ctx.SBN.secciones(arg, host, { dato: 1 }, !!a2, filtro);
    hosts.push(host);
  }
}
out.hosts = hosts.map((h) => ({ lugar: h.lugar, hijos: h.hijos.map((c) => c.attrs["data-seccion"]) }));
console.log(JSON.stringify(out));
process.exit(0);
