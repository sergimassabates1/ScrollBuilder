// Pinta las tarjetas y la pantalla completa de visuales.js con un DOM mínimo.
// Uso: node visuales_render.mjs <visuales.js> <casos.json>. Imprime [{tag, attrs, textos}] en JSON:
// cada elemento creado, con sus atributos y los textos que lleva como nodos de texto.
import fs from "node:fs";
import vm from "node:vm";

const [src, rutaCasos] = process.argv.slice(2);
const casos = JSON.parse(fs.readFileSync(rutaCasos, "utf8"));
const els = [];
function h(tag, attrs, ...hijos) {
  const el = {
    tag, attrs: {}, textos: [], hijos: [], dataset: {}, style: {},
    classList: { add() {}, remove() {}, toggle: () => false, contains: () => false },
    append(...x) { el.hijos.push(...x); },
    replaceChildren(...x) { el.hijos = x; },
    addEventListener() {}, remove() {}, querySelector: () => null, contains: () => false, focus() {},
    setAttribute(k, v) { el.attrs[k] = String(v); },
  };
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false || k.startsWith("on")) continue;
    el.attrs[k] = v === true ? "" : String(v);
  }
  for (const c of hijos.flat()) {
    if (c === null || c === undefined || c === false) continue;
    if (typeof c === "object") el.hijos.push(c); else el.textos.push(String(c));
  }
  els.push(el);
  return el;
}
const poner = (el, ...x) => el.replaceChildren(...x.flat().filter((c) => c !== null && c !== undefined && c !== false));
const ctx = {
  window: { SBN: { h, poner }, addEventListener() {}, matchMedia: () => ({ matches: false }) },
  document: { createElementNS: (_ns, tag) => h(tag), body: { append() {} }, activeElement: null, addEventListener() {}, removeEventListener() {} },
  history: { state: null, pushState() {}, back() {} },
  setTimeout() {}, clearTimeout() {}, performance,
  fetch: () => new Promise(() => {}), // un PDF pide sus páginas al abrirse
  console,
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(src, "utf8"), ctx, { filename: "visuales.js" });
const V = ctx.window.SBV;
for (const v of casos) {
  const t = V.tarjeta({ clase: v.clase, titulo: v.titulo, nota: v.nota }, { comentar() {} });
  t.listo(v);
  V.abrir(v, { comentar() {} });
  V.cerrar(true);
  // La miniatura de la tira y el visor con lista (paso entre visuales)
  const m = V.tarjeta({ clase: v.clase, titulo: v.titulo, nota: v.nota }, { compacta: true, lista: casos, i: 0, corto: "x" });
  m.listo(v);
  V.abrir(v, { lista: casos, comentar() {} });
  V.cerrar(true);
}
console.log(JSON.stringify(els.map((e) => ({ tag: e.tag, attrs: e.attrs, textos: e.textos }))));
