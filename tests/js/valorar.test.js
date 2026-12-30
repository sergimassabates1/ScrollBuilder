"use strict";
// `mazo_web/valorar.js` con un DOM de mentira: un toque guarda, repetirlo quita y, si las rutas son de otro, no registra.
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FUENTE = fs.readFileSync(path.join(__dirname, "../../src/bandeja/mazo_web/valorar.js"), "utf8");

function nodo(tag, attrs = {}, ...hijos) {
  const oyentes = {};
  return {
    tag, attrs: { ...attrs }, hijos, hidden: false, textContent: "", value: "", isConnected: false,
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(k, f) { oyentes[k] = f; },
    append(...x) { this.hijos.push(...x); },
    tocar() { oyentes.click(); },
  };
}

async function cargar(respuesta) {
  const env = { enviados: [], valorador: null };
  const BandejaExt = {
    h: nodo,
    api: async () => respuesta,
    apiSeguro: async (ruta, o) => { env.enviados.push(o.cuerpo); },
    valorador: (fn) => { env.valorador = fn; },
  };
  const window = {};
  const document = { head: nodo("head"), createElementNS: (_, t) => nodo(t) };
  vm.runInNewContext(FUENTE, { BandejaExt, window, document });
  await window.SBVAL.listo;
  for (const f of window.SBCARTAS_EXT || []) f({ valoracion: (v) => { env.feed = v; } });
  return env;
}

const visual = { que: { tipo: "visual", id: "v1" }, titulo: "Portada", clase: "imagen" };
const ciclo = () => new Promise((ok) => setImmediate(ok));

test("un toque guarda, el comentario solo sale con «no me gusta» y repetir quita", async () => {
  const env = await cargar({ origen: "bandeja", valoraciones: [] });
  assert.equal(env.valorador(visual), null); // sin `pedir_nota` no se pinta
  const v = env.valorador({ ...visual, pide: "es un formato nuevo" });
  const [si, no] = v.sello.hijos;
  assert.equal(v.tira.hidden, true);
  si.tocar();
  assert.equal(si.attrs["aria-pressed"], "true");
  assert.equal(v.tira.hidden, true);
  no.tocar();
  assert.equal(v.tira.hidden, false);
  no.tocar();
  assert.equal(v.tira.hidden, true);
  await ciclo();
  assert.deepEqual(env.enviados.map((x) => x.voto), ["like", "dislike", null]);
});

test("si las rutas son de otra extensión, no registra nada", async () => {
  const env = await cargar({ valoraciones: [] });
  assert.equal(env.valorador, null);
});

test("en una carta que vuelve con «Deshacer», quitar el pulgar también se guarda", async () => {
  const env = await cargar({ origen: "bandeja", valoraciones: [] });
  const c = { fuente: "oportunidad", tipo: "oportunidad", key: "op:1", titulo: "Taller", scope: "web" };
  const st = {}, v = { repintarResp() {} };
  const [, no] = env.feed.pulgares({}, {}, c, st, v).hijos;
  no.tocar();
  await env.feed.guardar({}, c, st);
  no.tocar();
  await env.feed.guardar({}, c, st);
  await env.feed.guardar({}, c, st); // ya no hay nada que quitar
  assert.deepEqual(env.enviados.map((x) => x.voto), ["dislike", null]);
});

test("lo escrito antes de que lleguen los pulgares se guarda con el voto", async () => {
  const env = await cargar({ origen: "bandeja", valoraciones: [{ que: { tipo: "carta", id: "av:1" }, voto: "like", comentario: "viejo" }] });
  const c = { fuente: "chat", tipo: "demostracion", key: "av:1", titulo: "Portada", scope: "web" };
  const st = { ajuste: " Más grande " };
  const [, no] = env.feed.pulgares({}, {}, c, st, { repintarResp() {} }).hijos;
  no.tocar();
  await env.feed.guardar({}, c, st);
  assert.deepEqual(env.enviados.map((x) => [x.voto, x.comentario]), [["dislike", "Más grande"]]);
});
