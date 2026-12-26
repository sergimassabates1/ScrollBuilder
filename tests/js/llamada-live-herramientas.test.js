"use strict";
// Las herramientas de la voz sobre el Feed, las conversaciones, las preferencias y las integraciones:
// llamada_web/llamada-live-herramientas.js con el navegador y el servidor simulados.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const H = require(path.join(__dirname, "../../src/bandeja/llamada_web/llamada-live-herramientas.js"));

// Un navegador de mentira: lo que se pidió al servidor, lo que hizo la pantalla y un reloj a mano.
function montar(respuestas, extra) {
  const log = { api: [], metodos: [], pantalla: [], eventos: [], avisos: [] };
  const timers = [];
  let visible = "c:uno";
  let t = 1000;
  const h = H.crear({
    api: async (ruta, o) => {
      log.api.push({ ruta, cuerpo: o.cuerpo });
      log.metodos.push(o.metodo);
      const r = respuestas[ruta];
      return typeof r === "function" ? r(o.cuerpo) : r;
    },
    evento: (tipo, datos) => log.eventos.push({ tipo, ...datos }),
    cartas: () => ({ estado: () => ({ actual: visible }), abrir: (k) => { log.pantalla.push(`abrir ${k}`); visible = k; return true; } }),
    ext: () => ({
      irA: (v) => log.pantalla.push(`irA ${v}`),
      abrirSesion: (id) => log.pantalla.push(`abrirSesion ${id}`),
      cargarBandeja: async () => log.pantalla.push("recargar"),
      avisoBreve: (x) => log.avisos.push(x),
    }),
    timer: { set: (f, ms) => { timers.push({ f, ms }); return timers.length; }, clear: (n) => { timers[n - 1].f = null; } },
    ahora: () => t,
    alAbrirSesion: (id, scope) => log.pantalla.push(`sesion ${id} ${scope}`),
    ...(extra || {}),
  });
  return { h, log, timers, avanzar: (ms) => { t += ms; }, disparar: async () => { for (const x of timers) if (x.f) { const f = x.f; x.f = null; f(); } await new Promise((r) => setImmediate(r)); } };
}

const MAZO = "/api/llamada/live/mazo";
// ABC-405: cada «deshaz» sobre una carta deja además un apunte de uso, que no es una orden sobre el Mazo.
const VISTA = "/api/mazo/vista";
const apunte = (key) => ({ ruta: VISTA, cuerpo: { vista: "voz", accion: "deshacer", key } });

test("el cuerpo del mazo lleva la tarjeta visible y solo lo que la voz dijo", () => {
  assert.deepEqual(H.cuerpoMazo({ accion: "elegir", opcion: 2, ref: "", texto: null }, "c:uno"), { accion: "elegir", actual: "c:uno", opcion: 2 });
  assert.deepEqual(H.cuerpoMazo({ accion: "siguiente" }, null), { accion: "siguiente", actual: null });
  // ABC-370: lo último que se le oyó a la persona va al servidor para que juzgue si el audio es dudoso.
  assert.deepEqual(H.cuerpoMazo({ accion: "elegir", opcion: 1 }, "c:uno", "Cuenta."), { accion: "elegir", actual: "c:uno", dicho: "Cuenta.", opcion: 1 });
});

test("siguiente mueve la pantalla al Mazo y a esa tarjeta y devuelve lo que cuenta el servidor", async () => {
  const { h, log } = montar({ [MAZO]: { ok: true, key: "c:dos", texto: "La 2 de 2, Precio." } });
  assert.equal(await h.atender("mazo", { accion: "siguiente" }), "La 2 de 2, Precio.");
  assert.deepEqual(log.pantalla, ["irA cartas", "abrir c:dos"]);
  assert.deepEqual(log.api[0].cuerpo, { accion: "siguiente", actual: "c:uno" }); // desde la que ve
});

test("lo que no se deshace espera, se repite en pantalla y se hace pasada la espera", async () => {
  const plan = { ok: true, plan: true, key: "c:uno", espera_s: 10, compromiso: { accion: "elegir", key: "c:uno", opcion: 2 }, texto: "Entendido: «12 €». Lo hago en 10 segundos." };
  const { h, log, timers, disparar } = montar({ [MAZO]: (c) => (c.ejecutar ? { ok: true, hecho: true, key: "c:uno", siguiente: "c:dos", texto: "Respondida «12 €»." } : plan) });
  assert.equal(await h.atender("mazo", { accion: "elegir", opcion: 2 }), plan.texto);
  assert.equal(timers[0].ms, 10000);
  assert.deepEqual(log.avisos, []); // ABC-379: la cabecera ya enseña lo pendiente; el aviso de arriba solo lo repetiría
  assert.equal(log.api.length, 1); // aún no se ha tocado nada
  assert.ok(h.pendiente());
  await disparar();
  assert.deepEqual(log.api[1].cuerpo, { accion: "elegir", key: "c:uno", opcion: 2, ejecutar: true });
  assert.ok(!h.pendiente());
  assert.deepEqual(log.avisos, ["Respondida «12 €»."]); // el resultado sí se avisa al hacerse
  assert.deepEqual(log.pantalla.slice(-3), ["recargar", "irA cartas", "abrir c:dos"]); // la tarjeta sale y se ve la siguiente
  assert.equal(log.eventos[0].tipo, "herramienta");
  assert.equal(log.eventos[0].diferido, true);
});

test("ABC-6: pasada la espera, la carta nueva se le dice a la voz y no ensucia el pie de la carta", async () => {
  const plan = { ok: true, plan: true, key: "c:uno", espera_s: 10, compromiso: { accion: "elegir", key: "c:uno", opcion: 2 }, texto: "Entendido." };
  const hecho = { ok: true, hecho: true, key: "c:uno", siguiente: "c:dos", texto: "Respondida «12 €». Quedan 1. La 1 de 1 de Alfa, Precio: ¿cuánto? Opciones: A, 9. B, 12.", siguiente_texto: "La 1 de 1 de Alfa, Precio: ¿cuánto? Opciones: A, 9. B, 12." };
  const dichos = [];
  const { h, log, disparar } = montar({ [MAZO]: (c) => (c.ejecutar ? hecho : plan) }, { decir: (t) => dichos.push(t) });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  await disparar();
  assert.deepEqual(dichos, [hecho.siguiente_texto]);
  assert.ok(log.avisos.every((a) => !a.includes("Opciones:")));
});

test("ABC-6: si otra orden empuja lo retenido, no hay aviso aparte (esa orden ya trae su respuesta)", async () => {
  const plan = { ok: true, plan: true, key: "c:uno", espera_s: 10, compromiso: { accion: "aceptar", key: "c:uno" }, texto: "Entendido." };
  const hecho = { ok: true, hecho: true, key: "c:uno", siguiente: "c:dos", texto: "Aceptada. La 1 de 1, Precio.", siguiente_texto: "La 1 de 1, Precio." };
  const dichos = [];
  const { h } = montar({ [MAZO]: (c) => (c.ejecutar ? hecho : c.accion === "siguiente" ? { ok: true, key: "c:dos", texto: "La 1 de 1, Precio." } : plan) }, { decir: (t) => dichos.push(t) });
  await h.atender("mazo", { accion: "aceptar" });
  await h.atender("mazo", { accion: "siguiente" });
  assert.deepEqual(dichos, []);
});

test("dos órdenes juntas se atienden una tras otra: la segunda no pisa la cuenta atrás de la primera", async () => {
  const plan = (k) => ({ ok: true, plan: true, key: k, espera_s: 10, compromiso: { accion: "aceptar", key: k }, texto: `Entendido ${k}.` });
  const { h, log, timers, disparar } = montar({ [MAZO]: (c) => (c.ejecutar ? { ok: true, key: c.key, texto: `Hecho ${c.key}.` } : plan(c.ref)) });
  const dos = await Promise.all([h.atender("mazo", { accion: "aceptar", ref: "c:uno" }), h.atender("mazo", { accion: "aceptar", ref: "c:dos" })]);
  assert.deepEqual(dos, ["Entendido c:uno.", "Entendido c:dos."]);
  // La primera se ejecutó al llegar la segunda; solo la segunda sigue esperando, con su propio temporizador.
  assert.deepEqual(log.api.filter((x) => x.cuerpo.ejecutar).map((x) => x.cuerpo.key), ["c:uno"]);
  assert.ok(h.pendiente());
  await disparar();
  assert.deepEqual(log.api.filter((x) => x.cuerpo.ejecutar).map((x) => x.cuerpo.key), ["c:uno", "c:dos"]);
  assert.equal(timers.length, 2);
});

test("«deshaz» antes de la espera cancela y no manda nada", async () => {
  const plan = { ok: true, plan: true, key: "c:uno", espera_s: 10, compromiso: { accion: "descartar", key: "c:uno" }, texto: "Entendido: descarto «Precio»." };
  const { h, log, disparar } = montar({ [MAZO]: plan });
  await h.atender("mazo", { accion: "descartar" });
  assert.match(await h.atender("mazo", { accion: "deshacer" }), /Cancelado/);
  await disparar();
  assert.deepEqual(log.api.slice(1), [apunte("c:uno")]); // solo el apunte: nada que ejecute
  assert.ok(!h.pendiente());
});

test("otra orden, o colgar, da por buena la retenida", async () => {
  const plan = { ok: true, plan: true, key: "c:uno", espera_s: 10, compromiso: { accion: "aceptar", key: "c:uno" }, texto: "Entendido." };
  const { h, log } = montar({ [MAZO]: (c) => (c.ejecutar ? { ok: true, texto: "Hecho." } : c.accion === "aceptar" ? plan : { ok: true, key: "c:dos", texto: "La 2." }) });
  await h.atender("mazo", { accion: "aceptar" });
  await h.atender("mazo", { accion: "siguiente" });
  assert.deepEqual(log.api.map((x) => x.cuerpo.ejecutar === true), [false, true, false]);
  await h.atender("mazo", { accion: "aceptar" });
  await h.vaciar(); // colgar
  assert.equal(log.api.filter((x) => x.cuerpo.ejecutar).length, 2);
});

test("«más tarde» se hace al momento y «deshaz» usa la ruta del Mazo", async () => {
  const plan = { ok: true, plan: true, key: "c:uno", espera_s: 0, compromiso: { accion: "mas_tarde", key: "c:uno" }, texto: "Entendido: «Precio» para luego." };
  const hecho = { ok: true, hecho: true, key: "c:uno", siguiente: "c:dos", deshacer: { url: "/api/mazo/restaurar", body: { key: "c:uno" } }, texto: "Pospuesta." };
  const { h, log, avanzar } = montar({ [MAZO]: (c) => (c.ejecutar ? hecho : plan), "/api/mazo/restaurar": { ok: true } });
  assert.equal(await h.atender("mazo", { accion: "mas_tarde" }), "Pospuesta.");
  assert.match(await h.atender("mazo", { accion: "deshacer" }), /Deshecho/);
  assert.deepEqual(log.api.slice(-2), [{ ruta: "/api/mazo/restaurar", cuerpo: { key: "c:uno" } }, apunte("c:uno")]);
  assert.equal(log.pantalla.at(-1), "abrir c:uno");
  // Pasado un rato, ya no.
  await h.atender("mazo", { accion: "mas_tarde" });
  avanzar(H.DESHACER_VENTANA_MS + 1);
  assert.match(await h.atender("mazo", { accion: "deshacer" }), /ya no se puede/);
});

test("el cuerpo del mazo lleva la fecha, el filtro y el estado de lo que se recupera (ABC-375)", () => {
  assert.deepEqual(H.cuerpoMazo({ accion: "mas_tarde", cuando: "el lunes" }, "c:uno"), { accion: "mas_tarde", actual: "c:uno", cuando: "el lunes" });
  assert.deepEqual(H.cuerpoMazo({ accion: "siguiente", proyecto: "proyecto-a", tipo: "sino" }, null), { accion: "siguiente", actual: null, proyecto: "proyecto-a", tipo: "sino" });
  assert.deepEqual(H.cuerpoMazo({ accion: "volver", estado: "descartadas", ref: "precio" }, null), { accion: "volver", actual: null, ref: "precio", estado: "descartadas" });
});

test("«más tarde para el lunes» manda la fecha dicha y ejecuta lo que fijó el servidor", async () => {
  const plan = { ok: true, plan: true, key: "c:uno", espera_s: 0, compromiso: { accion: "mas_tarde", key: "c:uno", hasta: "2026-12-14T08:00:00Z", para: "el lunes 14 de diciembre" }, texto: "Entendido: «Precio» para el lunes 14 de diciembre." };
  const { h, log } = montar({ [MAZO]: (c) => (c.ejecutar ? { ok: true, hecho: true, key: "c:uno", deshacer: { url: "/api/mazo/restaurar", body: { key: "c:uno" } }, texto: "Pospuesta para el lunes 14 de diciembre." } : plan) });
  assert.equal(await h.atender("mazo", { accion: "mas_tarde", cuando: "el lunes" }), "Pospuesta para el lunes 14 de diciembre.");
  assert.equal(log.api[0].cuerpo.cuando, "el lunes");
  assert.deepEqual(log.api[1].cuerpo, { accion: "mas_tarde", key: "c:uno", hasta: "2026-12-14T08:00:00Z", para: "el lunes 14 de diciembre", ejecutar: true });
});

test("«vuelve a la que dejé» recupera al momento, enseña esa tarjeta y «deshaz» la aparta otra vez", async () => {
  const hecho = { ok: true, hecho: true, key: "c:uno", deshacer: { url: "/api/mazo/posponer", body: { key: "c:uno", hasta: "2026-12-14T08:00:00Z" } }, texto: "Recuperada «Precio»." };
  const { h, log } = montar({ [MAZO]: hecho, "/api/mazo/posponer": { ok: true } });
  assert.equal(await h.atender("mazo", { accion: "volver" }), "Recuperada «Precio».");
  assert.deepEqual(log.pantalla, ["recargar", "irA cartas", "abrir c:uno"]); // primero se repinta el Mazo, luego se enseña
  assert.deepEqual(log.avisos, ["Recuperada «Precio»."]);
  assert.ok(!h.pendiente()); // no hay cuenta atrás: ya está hecho
  assert.equal(await h.atender("mazo", { accion: "deshacer" }), "Deshecho: ha vuelto a apartarse.");
  assert.deepEqual(log.api.at(-1), { ruta: "/api/mazo/posponer", cuerpo: { key: "c:uno", hasta: "2026-12-14T08:00:00Z" } });
});

test("si no hay nada que recuperar solo se dice y la pantalla no se mueve", async () => {
  const { h, log } = montar({ [MAZO]: { ok: false, texto: "No hay nada apartado que recuperar." } });
  assert.equal(await h.atender("mazo", { accion: "volver" }), "No hay nada apartado que recuperar.");
  assert.deepEqual(log.pantalla, []);
});

test("subir la prioridad de una tarea se hace al momento, no mueve el Mazo y «deshaz» la deja como estaba", async () => {
  const hecho = { ok: true, hecho: true, id: "ABC-12", deshacer: { url: "/api/llamada/live/tarea", body: { accion: "prioridad", id: "ABC-12", nivel: 3 } }, texto: "Hecho: ABC 12 ahora con prioridad 2." };
  const { h, log } = montar({ "/api/llamada/live/tarea": (c) => (c.nivel ? { ok: true, hecho: true, texto: "Hecho." } : hecho) });
  assert.equal(await h.atender("tarea", { accion: "prioridad", id: "ABC-12", sentido: "subir" }), hecho.texto);
  assert.deepEqual(log.api[0].cuerpo, { accion: "prioridad", id: "ABC-12", sentido: "subir" });
  assert.deepEqual(log.pantalla, ["recargar"]); // la pantalla no salta a otra tarjeta
  assert.deepEqual(log.avisos, [hecho.texto]);
  assert.equal(await h.atender("mazo", { accion: "deshacer" }), "Deshecho: la tarea ha vuelto a como estaba.");
  assert.deepEqual(log.api.at(-1), { ruta: "/api/llamada/live/tarea", cuerpo: { accion: "prioridad", id: "ABC-12", nivel: 3 } });
});

test("lo que la voz oye mal de una tarea no cambia nada: el rechazo del servidor solo se dice", async () => {
  const { h, log } = montar({ "/api/llamada/live/tarea": { ok: false, texto: "Hay varias: ABC 1; ABC 2. Dime cuál por su id." } });
  assert.equal(await h.atender("tarea", { accion: "posponer", ref: "landing", cuando: "mañana" }), "Hay varias: ABC 1; ABC 2. Dime cuál por su id.");
  assert.deepEqual(log.pantalla, []);
  assert.deepEqual(await h.atender("mazo", { accion: "deshacer" }), "Eso ya no se puede deshacer desde aquí.");
});

test("una tarea nueva da por buena la elección retenida del Mazo antes de cambiar nada", async () => {
  const plan = { ok: true, plan: true, key: "c:uno", espera_s: 10, compromiso: { accion: "aceptar", key: "c:uno" }, texto: "Entendido." };
  const { h, log } = montar({ [MAZO]: (c) => (c.ejecutar ? { ok: true, texto: "Hecho." } : plan), "/api/llamada/live/tarea": { ok: true, hecho: true, deshacer: null, texto: "Hecho." } });
  await h.atender("mazo", { accion: "aceptar" });
  await h.atender("tarea", { accion: "prioridad", id: "ABC-1", sentido: "subir" });
  assert.deepEqual(log.api.map((x) => x.ruta === MAZO && x.cuerpo.ejecutar === true), [false, true, false]);
  assert.ok(!h.pendiente());
});

test("lo que la voz no puede resolver se deja a la vista y no se retiene nada", async () => {
  const no = { ok: false, key: "t:T-1", motivo: "sensible", texto: "La 1 de 2, Publicar. Esa la ves tú en pantalla." };
  const { h, log, timers } = montar({ [MAZO]: no });
  assert.equal(await h.atender("mazo", { accion: "aceptar" }), no.texto);
  assert.deepEqual(log.pantalla, ["irA cartas", "abrir t:T-1"]);
  assert.equal(timers.length, 0);
  assert.ok(!h.pendiente());
});

test("abrir una conversación la abre en la pantalla y las siguientes órdenes van a ella", async () => {
  const { h, log } = montar({ "/api/llamada/live/conversacion": { ok: true, sesion: "s-1", scope: "proyecto-a", texto: "Abierta «Charla»." } });
  assert.equal(await h.atender("abrir_conversacion", { ref: "charla", posicion: null }), "Abierta «Charla».");
  assert.deepEqual(log.pantalla, ["abrirSesion s-1", "sesion s-1 proyecto-a"]);
  assert.deepEqual(log.api[0].cuerpo, { ref: "charla" });
  const no = montar({ "/api/llamada/live/conversacion": { ok: false, texto: "No encuentro ninguna conversación." } });
  assert.equal(await no.h.atender("abrir_conversacion", { ref: "x" }), "No encuentro ninguna conversación.");
  assert.deepEqual(no.log.pantalla, []);
});

test("ABC-7: «abre la conversación de esto» manda la carta que se ve y la llamada, para que se siga en segundo plano", async () => {
  const cartas = () => ({ estado: () => ({ actual: "t:ABC-9", actualTitulo: "En tu PC", actualSesion: "", actualTarea: "ABC-9" }), abrir: () => true });
  const { h, log } = montar(
    { "/api/llamada/live/conversacion": { ok: true, sesion: "s-9", scope: "harness", creada: true, texto: "He abierto una conversación nueva." } },
    { cartas, llamada: () => "ll-1" },
  );
  assert.equal(await h.atender("abrir_conversacion", { esta_tarjeta: true }), "He abierto una conversación nueva.");
  assert.deepEqual(log.api[0].cuerpo, { llamada: "ll-1", carta: { sesion: "", tarea: "ABC-9", titulo: "En tu PC" } });
  assert.deepEqual(log.pantalla, ["abrirSesion s-9", "sesion s-9 harness"]);
  // Sin `esta_tarjeta` no se manda carta (abrir por título sigue igual), pero la llamada sí viaja.
  const otra = montar({ "/api/llamada/live/conversacion": { ok: true, sesion: "s-1", texto: "x" } }, { llamada: () => "ll-1" });
  await otra.h.atender("abrir_conversacion", { ref: "charla" });
  assert.deepEqual(otra.log.api[0].cuerpo, { ref: "charla", llamada: "ll-1" });
});

test("una preferencia se guarda y el Mazo se repinta al momento", async () => {
  const { h, log } = montar({ "/api/llamada/live/preferencia": { ok: true, texto: "Hecho: no te pregunto más avisos." } });
  assert.equal(await h.atender("preferencia", { cambio: "no_preguntar" }), "Hecho: no te pregunto más avisos.");
  assert.deepEqual(log.api[0].cuerpo, { cambio: "no_preguntar", actual: "c:uno" }); // el tipo de la tarjeta que ve
  assert.deepEqual(log.pantalla, ["recargar"]);
});

test("una herramienta que no es suya se dice", async () => {
  const { h } = montar({});
  assert.match(await h.atender("otra", {}), /No conozco/);
});

test("audio dudoso (ABC-370): se pregunta, no se hace nada hasta el «sí», y se puede dejar caducar o cancelar", async () => {
  const plan = { ok: true, plan: true, confirmar: true, dudoso: "muy_corto", key: "c:uno", espera_s: 0, compromiso: { accion: "elegir", key: "c:uno", opcion: 2 }, texto: "Te he oído «Cuenta». «La probé y la cuenta». ¿Lo hago? Dime «sí»." };
  const hecho = { ok: true, hecho: true, key: "c:uno", siguiente: null, texto: "Respondida." };
  let oido = "Cuenta.";
  const montarDudoso = () => montar({ [MAZO]: (c) => (c.ejecutar ? hecho : c.accion === "siguiente" ? { ok: true, key: "c:dos", texto: "La 2." } : plan) }, { dicho: () => oido });
  // «sí» → se hace (y se manda lo que se oyó).
  oido = "Cuenta.";
  let m = montarDudoso();
  assert.equal(await m.h.atender("mazo", { accion: "elegir", opcion: 2 }), plan.texto);
  assert.equal(m.log.api[0].cuerpo.dicho, "Cuenta.");
  assert.equal(m.log.api.length, 1); // nada tocado
  assert.ok(m.h.dudando()); assert.equal(m.h.pendiente(), false); // no hay cuenta atrás: espera el «sí»
  // Sin un «sí» nuevo de la persona (la misma frase, o una que no afirma) no se hace: la voz no se confirma sola.
  assert.match(await m.h.atender("mazo", { accion: "confirmar" }), /Aún no te he oído decir sí/);
  oido = "No, déjalo";
  assert.match(await m.h.atender("mazo", { accion: "confirmar" }), /Aún no/);
  assert.ok(m.h.dudando() && m.log.api.length === 1);
  oido = "Sí, hazlo.";
  assert.equal(await m.h.atender("mazo", { accion: "confirmar" }), "Respondida.");
  assert.deepEqual(m.log.api[1].cuerpo, { accion: "elegir", key: "c:uno", opcion: 2, ejecutar: true });
  assert.equal(m.h.dudando(), false);
  // «no»/«deshaz» → cancelado, sin llamar al servidor para hacerlo.
  m = montarDudoso();
  await m.h.atender("mazo", { accion: "elegir", opcion: 2 });
  assert.equal(await m.h.atender("mazo", { accion: "deshacer" }), "Cancelado: no he hecho nada.");
  assert.equal(m.log.api.length, 1);
  assert.equal(await m.h.atender("mazo", { accion: "confirmar" }), "No hay nada que confirmar."); // ya no hay nada
  // Otra orden: la pregunta anterior caduca y un «sí» tardío no la revive.
  m = montarDudoso();
  await m.h.atender("mazo", { accion: "elegir", opcion: 2 });
  await m.h.atender("mazo", { accion: "siguiente" });
  assert.equal(await m.h.atender("mazo", { accion: "confirmar" }), "No hay nada que confirmar.");
  assert.ok(m.log.api.every((x) => !x.cuerpo.ejecutar));
  // Pasados 20 s sin respuesta caduca sola.
  m = montarDudoso();
  await m.h.atender("mazo", { accion: "elegir", opcion: 2 });
  assert.equal(m.timers[0].ms, H.CONFIRMAR_VENTANA_MS);
  await m.disparar();
  assert.equal(m.h.dudando(), false);
  assert.ok(m.log.api.every((x) => !x.cuerpo.ejecutar));
});

// --- conversaciones e integraciones (ABC-377) -------------------------------------------------------

const CONV = "/api/llamada/live/conversaciones";
const INTEG = "/api/llamada/live/integraciones";
const peticion = (url, metodo, cuerpo) => ({ url, metodo, cuerpo });

test("el cuerpo de conversaciones lleva la abierta como «esta» y el de integraciones nunca una clave", () => {
  assert.deepEqual(H.cuerpoGestion("conversaciones", { accion: "fijar", ref: "", id: null }, "s-1"), { accion: "fijar", actual: "s-1" });
  assert.deepEqual(H.cuerpoGestion("integraciones", { accion: "tope", integracion: "fal", importe: 50, clave: "secreta" }, "s-1"), { accion: "tope", integracion: "fal", importe: 50 });
  assert.ok(H.NOMBRES.includes("conversaciones") && H.NOMBRES.includes("integraciones"));
});

test("fijar se hace al momento, se avisa y «deshaz» lo revierte con la petición exacta del servidor", async () => {
  const plan = { ok: true, plan: true, espera_s: 0, http: peticion("/api/sesiones/s-1", "PATCH", { pinned: true }), deshacer: [peticion("/api/sesiones/s-1", "PATCH", { pinned: false })], hecho: "Hecho: «Plazas» fijada.", deshecho: "«Plazas» ya no está fijada.", texto: "Hecho: «Plazas» fijada." };
  const { h, log } = montar({ [CONV]: plan, "/api/sesiones/s-1": { id: "s-1" } }, { sesion: () => "s-1" });
  assert.equal(await h.atender("conversaciones", { accion: "fijar" }), "Hecho: «Plazas» fijada.");
  assert.deepEqual(log.api[0].cuerpo, { accion: "fijar", actual: "s-1" }); // «esta»
  assert.deepEqual(log.api[1], { ruta: "/api/sesiones/s-1", cuerpo: { pinned: true } });
  assert.equal(log.metodos[1], "PATCH");
  assert.deepEqual(log.avisos, ["Hecho: «Plazas» fijada."]);
  assert.ok(log.pantalla.includes("recargar"));
  assert.equal(await h.atender("mazo", { accion: "deshacer" }), "«Plazas» ya no está fijada.");
  assert.deepEqual(log.api[2], { ruta: "/api/sesiones/s-1", cuerpo: { pinned: false } });
  assert.equal(log.metodos[2], "PATCH");
  assert.equal(await h.atender("mazo", { accion: "deshacer" }), "Eso ya no se puede deshacer desde aquí."); // una sola vez
});

test("el deshacer de una conversación caduca a los 30 s", async () => {
  const plan = { ok: true, plan: true, espera_s: 0, http: peticion("/api/sesiones/s-1", "PATCH", { hidden: true }), deshacer: [peticion("/api/sesiones/s-1", "PATCH", { hidden: false })], hecho: "Oculta.", deshecho: "Visible.", texto: "Oculta." };
  const m = montar({ [CONV]: plan, "/api/sesiones/s-1": {} });
  await m.h.atender("conversaciones", { accion: "ocultar", ref: "plazas" });
  m.avanzar(H.DESHACER_VENTANA_MS + 1);
  assert.match(await m.h.atender("mazo", { accion: "deshacer" }), /ya no se puede/);
  assert.equal(m.log.api.length, 2); // no llamó a la ruta de deshacer
});

test("una respuesta sin plan (no hay coincidencia, resultados de búsqueda) solo se cuenta: nada se ejecuta", async () => {
  const { h, log } = montar({ [CONV]: { ok: true, total: 1, texto: "1 encontrada: «Plazas»." } });
  assert.equal(await h.atender("conversaciones", { accion: "buscar", texto: "plazas" }), "1 encontrada: «Plazas».");
  assert.equal(log.api.length, 1);
  assert.deepEqual(log.avisos, []);
});

test("parar pide «sí» (N2): nada se hace hasta oírlo y sin él caduca", async () => {
  const plan = { ok: true, plan: true, confirmar: true, espera_s: 0, http: peticion("/api/sesiones/s-1/parar", "POST", {}), deshacer: null, hecho: "Hecho: parada.", texto: "Voy a parar «Plazas». ¿Lo hago? Dime «sí»." };
  let oido = "Para lo que está haciendo";
  const m = montar({ [CONV]: plan, "/api/sesiones/s-1/parar": { parados: 1 } }, { dicho: () => oido });
  assert.equal(await m.h.atender("conversaciones", { accion: "parar" }), plan.texto);
  assert.equal(m.log.api.length, 1); // todavía nada
  assert.ok(m.h.dudando());
  assert.match(await m.h.atender("mazo", { accion: "confirmar" }), /Aún no te he oído decir sí/); // la misma frase no vale
  oido = "Sí, páralo";
  assert.equal(await m.h.atender("mazo", { accion: "confirmar" }), "Hecho: parada.");
  assert.deepEqual(m.log.api[1], { ruta: "/api/sesiones/s-1/parar", cuerpo: {} });
  assert.equal(m.log.metodos[1], "POST");
  assert.ok(m.log.eventos.some((e) => e.nombre === "conversaciones" && e.confirmado));
  // «deshaz» antes del «sí» lo cancela; el tiempo también.
  const n = montar({ [CONV]: plan, "/api/sesiones/s-1/parar": {} }, { dicho: () => oido });
  await n.h.atender("conversaciones", { accion: "parar" });
  assert.equal(await n.h.atender("mazo", { accion: "deshacer" }), "Cancelado: no he hecho nada.");
  assert.equal(n.log.api.length, 1);
  const k = montar({ [CONV]: plan }, {});
  await k.h.atender("conversaciones", { accion: "parar" });
  await k.disparar();
  assert.equal(k.h.dudando(), false);
});

test("subir el tope de gasto es dinero: pide «sí» y su deshacer devuelve el anterior", async () => {
  const plan = { ok: true, plan: true, confirmar: true, espera_s: 0, http: peticion("/api/integraciones/fal", "POST", { topeEur: 50 }), deshacer: [peticion("/api/integraciones/fal", "POST", { topeEur: 30 })], hecho: "Hecho: tope en 50 €.", deshecho: "Tope en 30 €.", texto: "¿Lo hago? Dime «sí»." };
  let oido = "sube el tope de fal a 50";
  const m = montar({ [INTEG]: plan, "/api/integraciones/fal": { id: "fal" } }, { dicho: () => oido });
  await m.h.atender("integraciones", { accion: "tope", integracion: "fal", importe: 50 });
  assert.equal(m.log.api.length, 1);
  oido = "Vale, hazlo";
  assert.equal(await m.h.atender("mazo", { accion: "confirmar" }), "Hecho: tope en 50 €.");
  assert.deepEqual(m.log.api[1].cuerpo, { topeEur: 50 });
  assert.equal(await m.h.atender("mazo", { accion: "deshacer" }), "Tope en 30 €.");
  assert.deepEqual(m.log.api[2].cuerpo, { topeEur: 30 });
});

test("probar cuenta el resultado sin dejar pasar nada parecido a una clave", async () => {
  const plan = { ok: true, plan: true, espera_s: 0, resultado: "probar", http: peticion("/api/integraciones/fal/probar", "POST", {}), deshacer: null, hecho_ok: "fal.ai responde.", hecho_error: "fal.ai falla: mira el detalle en Ajustes › Integraciones.", texto: "Pruebo fal.ai." };
  const ok = montar({ [INTEG]: plan, "/api/integraciones/fal/probar": { ok: true, detalle: "Conectado · ana@example.com · 12 correos", fila: { clave: "fal…4321" } } });
  assert.equal(await ok.h.atender("integraciones", { accion: "probar", integracion: "fal" }), "fal.ai responde.");
  const mal = montar({ [INTEG]: plan, "/api/integraciones/fal/probar": { ok: false, detalle: "401 con la clave sk-" + "abcdefghijklmnopqrstuvwxyz123456" } });
  const t = await mal.h.atender("integraciones", { accion: "probar", integracion: "fal" });
  assert.equal(t, "fal.ai falla: mira el detalle en Ajustes › Integraciones.");
  assert.ok(!t.includes("sk-abc") && !t.includes("@"));
  assert.ok(!(await ok.h.atender("integraciones", { accion: "probar", integracion: "fal" })).includes("@"));
  // Una ruta que falla no rompe la llamada: se cuenta.
  const roto = montar({ [INTEG]: plan, "/api/integraciones/fal/probar": () => { throw new Error("HTTP 400"); } });
  assert.match(await roto.h.atender("integraciones", { accion: "probar", integracion: "fal" }), /^No se pudo hacer: HTTP 400/);
});

test("probar en OpenCode gasta un token: se retiene 10 s y «deshaz» lo cancela", async () => {
  const plan = { ok: true, plan: true, espera_s: 10, resultado: "probar", http: peticion("/api/integraciones/opencode/probar", "POST", {}), deshacer: null, hecho_ok: "Zen responde.", hecho_error: "Zen falla:", texto: "Pruebo Zen. Lo hago en 10 segundos." };
  const m = montar({ [INTEG]: plan, "/api/integraciones/opencode/probar": { ok: true, detalle: "1 token" } });
  assert.equal(await m.h.atender("integraciones", { accion: "probar", integracion: "opencode" }), plan.texto);
  assert.equal(m.timers[0].ms, 10000);
  assert.deepEqual(m.log.avisos, []); // la cabecera flotante ya enseña lo pendiente: sin banda arriba (ABC-379)
  assert.ok(m.h.pendiente() && m.log.api.length === 1);
  assert.equal(await m.h.atender("mazo", { accion: "deshacer" }), "Cancelado: no he hecho nada.");
  assert.equal(m.log.api.length, 1);
  const n = montar({ [INTEG]: plan, "/api/integraciones/opencode/probar": { ok: true, detalle: "1 token" } });
  await n.h.atender("integraciones", { accion: "probar", integracion: "opencode" });
  await n.disparar();
  assert.equal(n.log.api.length, 2);
  assert.ok(n.log.avisos.includes("Zen responde."));
  assert.ok(n.log.eventos.some((e) => e.nombre === "integraciones" && e.diferido));
});

test("conectar o borrar una clave es solo pantalla: la voz abre Ajustes y no pide nada más", async () => {
  const plan = { ok: true, pantalla: "ajustes", texto: "Pegar la clave se hace en pantalla: te abro Ajustes." };
  let flotante = 0;
  const m = montar({ [INTEG]: plan }, { flotante: () => { flotante += 1; } });
  assert.equal(await m.h.atender("integraciones", { accion: "conectar", integracion: "fal" }), plan.texto);
  assert.deepEqual(m.log.pantalla, ["irA ajustes"]);
  assert.equal(flotante, 1); // la llamada pasa a pestaña pequeña para que se vea
  assert.equal(m.log.api.length, 1);
});

test("una conversación nueva se retiene 10 s, se abre al crearla y «deshaz» la oculta y la para", async () => {
  const plan = { ok: true, plan: true, espera_s: 10, resultado: "nueva", http: peticion("/api/sesiones", "POST", { scope: "proyecto-a", texto: "hola" }), hecho: "Hecho: conversación nueva en Proyecto A.", deshecho: "Oculta y parada.", texto: "Entendido. Lo hago en 10 segundos." };
  const m = montar({ [CONV]: plan, "/api/sesiones": { session: { id: "s-9", scope: "proyecto-a" }, run: {} }, "/api/sesiones/s-9": {}, "/api/sesiones/s-9/parar": {} });
  await m.h.atender("conversaciones", { accion: "nueva", proyecto: "proyecto-a", texto: "hola" });
  assert.equal(m.log.api.length, 1); // todavía no
  assert.deepEqual(m.log.avisos, []); // sin aviso duplicado mientras espera (ABC-379)
  await m.disparar();
  assert.deepEqual(m.log.api[1], { ruta: "/api/sesiones", cuerpo: { scope: "proyecto-a", texto: "hola" } });
  assert.equal(m.log.metodos[1], "POST");
  assert.ok(m.log.pantalla.includes("abrirSesion s-9") && m.log.pantalla.includes("sesion s-9 proyecto-a"));
  assert.equal(await m.h.atender("mazo", { accion: "deshacer" }), "Oculta y parada.");
  assert.deepEqual(m.log.api.slice(2).map((x, i) => [x.ruta, m.log.metodos[2 + i], x.cuerpo]), [["/api/sesiones/s-9", "PATCH", { hidden: true }], ["/api/sesiones/s-9/parar", "POST", {}]]);
});

test("otra orden da por bueno lo retenido y caduca la pregunta pendiente (una detrás de otra)", async () => {
  const nueva = { ok: true, plan: true, espera_s: 10, resultado: "nueva", http: peticion("/api/sesiones", "POST", { scope: "proyecto-a", texto: "hola" }), hecho: "Creada.", deshecho: "x", texto: "Entendido." };
  const fijar = { ok: true, plan: true, espera_s: 0, http: peticion("/api/sesiones/s-1", "PATCH", { pinned: true }), deshacer: [peticion("/api/sesiones/s-1", "PATCH", { pinned: false })], hecho: "Fijada.", deshecho: "x", texto: "Fijada." };
  let n = 0;
  const m = montar({ [CONV]: () => (++n === 1 ? nueva : fijar), "/api/sesiones": { session: { id: "s-9" } }, "/api/sesiones/s-1": {} });
  await m.h.atender("conversaciones", { accion: "nueva", proyecto: "proyecto-a", texto: "hola" });
  assert.equal(await m.h.atender("conversaciones", { accion: "fijar", id: "s-1" }), "Fijada.");
  assert.deepEqual(m.log.api.map((x) => x.ruta), [CONV, "/api/sesiones", CONV, "/api/sesiones/s-1"]);
});

test("un resultado por valorar (e:…) se abre en el Mazo de cartas, no en la Bandeja en mazo", async () => {
  const abiertas = [];
  const { h, log } = montar(
    { [MAZO]: { ok: true, key: "e:ABC-90@2026-12-07T22:00:00Z", por_voz: false, texto: "La 9 de 9, resultado: Demo." } },
    { cartas: () => ({ abrir: (k) => abiertas.push(k), estado: () => ({ actual: null }) }) },
  );
  assert.equal(await h.atender("mazo", { accion: "mostrar", ref: "Demo" }), "La 9 de 9, resultado: Demo.");
  assert.deepEqual(log.pantalla, ["irA cartas"]);
  assert.deepEqual(abiertas, ["e:ABC-90@2026-12-07T22:00:00Z"]);
});

test("si hay una carta abierta en el Mazo de cartas, esa es la tarjeta que ve la persona", async () => {
  const { h, log } = montar(
    { [MAZO]: { ok: true, key: "c:dos", texto: "La 2." } },
    { cartas: () => ({ abrir() {}, estado: () => ({ actual: "e:ABC-90@x" }) }) },
  );
  await h.atender("mazo", { accion: "siguiente" });
  assert.equal(log.api[0].cuerpo.actual, "e:ABC-90@x");
});

test("el Mazo es uno (ABC-399): mostrar una carta no cierra la abierta, la enfoca en el mismo Mazo", async () => {
  let cerrada = 0;
  const log0 = [];
  const { h, log } = montar(
    { [MAZO]: { ok: true, key: "c:dos", texto: "La 2." } },
    { cartas: () => ({ abrir: (k) => log0.push(`abrir ${k}`), cerrar: () => { cerrada++; }, estado: () => ({ abierto: true, actual: "c:uno" }) }) },
  );
  await h.atender("mazo", { accion: "siguiente" });
  assert.equal(cerrada, 0);
  assert.deepEqual(log.pantalla, ["irA cartas"]);
  assert.deepEqual(log0, ["abrir c:dos"]);
});

test("lo retenido se puede enseñar: la tarjeta, la opción y cuándo vence; y el botón «Deshacer» lo cancela (APR-25)", async () => {
  const plan = { ok: true, plan: true, key: "c:uno", espera_s: 10, compromiso: { accion: "elegir", key: "c:uno", opcion: 2 }, texto: "Entendido: «Piper». Lo hago en 10 segundos." };
  let cambios = 0;
  const { h, log } = montar({ [MAZO]: plan }, { alCambiarPendiente: () => { cambios++; } });
  assert.equal(h.pendienteInfo(), null);
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  assert.deepEqual(h.pendienteInfo(), { key: "c:uno", ruta: "mazo", corto: "", accion: "elegir", opcion: 2, texto: plan.texto, vence: 11000, enCarta: false, suelto: false, verbo: "Elijo", retenido: "Elijo B · Piper" }); // ahora 1000 + 10 s
  assert.equal(cambios, 1);
  await h.deshacer(); // lo mismo que decir «deshaz»
  assert.equal(h.pendienteInfo(), null);
  assert.equal(cambios, 2);
  assert.deepEqual(log.api.slice(1), [apunte("c:uno")]); // no se mandó ninguna orden
});

test("«tú decides» se retiene como cualquier orden y la pantalla lo enseña con su acción (ABC-388)", async () => {
  const plan = { ok: true, plan: true, key: "t:T-1@3", espera_s: 10, compromiso: { accion: "decide_equipo", key: "t:T-1@3" }, texto: "Entendido: «Dataset» lo decide el equipo. Lo hago en 10 segundos." };
  const { h, log } = montar({ [MAZO]: plan });
  await h.atender("mazo", { accion: "decide_equipo" });
  assert.equal(log.api[0].cuerpo.accion, "decide_equipo");
  assert.deepEqual(h.pendienteInfo(), { key: "t:T-1@3", ruta: "mazo", corto: "", accion: "decide_equipo", opcion: null, texto: plan.texto, vence: 11000, enCarta: false, suelto: false, verbo: "Lo decide el equipo", retenido: "Lo decide el equipo" });
});

test("los avisos de la voz son tranquilos (sin el color de peligro)", async () => {
  const llamadas = [];
  const { h } = montar({ [MAZO]: { ok: true, plan: true, confirmar: true, key: "c:uno", compromiso: { accion: "descartar", key: "c:uno" }, texto: "Entendido." } }, {
    ext: () => ({ avisoBreve: (x, tranquilo) => llamadas.push([x, tranquilo]), irA() {}, cargarBandeja: async () => {} }),
  });
  await h.atender("mazo", { accion: "descartar" });
  assert.deepEqual(llamadas, [["Entendido.", true]]);
});

// VOZ-1: lo que resuelve la voz se ve decidido en la tarjeta (sello y salida) antes de recargar el mazo.
function conResuelta(devuelve) {
  const llamadas = [];
  const cartas = () => ({
    estado: () => ({ actual: "c:uno" }),
    abrir: (k) => llamadas.push(`abrir ${k}`),
    resuelta: async (key, o) => { llamadas.push(`resuelta ${key} ${o.accion} ${o.texto}`); if (devuelve) await o.despues(); return devuelve; },
  });
  return { llamadas, cartas };
}
const PLAN_RESPONDER = (c) => (c.ejecutar
  ? { ok: true, hecho: true, key: "c:uno", siguiente: "c:dos", texto: "Respondida «12 €»." }
  : { ok: true, plan: true, key: "c:uno", espera_s: 0, compromiso: { accion: "elegir", key: "c:uno", opcion: 2 }, texto: "Entendido." });

test("al resolver la voz, la tarjeta de delante se ve decidida y el mazo se recarga después, una sola vez", async () => {
  const { llamadas, cartas } = conResuelta(true);
  const { h, log } = montar({ [MAZO]: PLAN_RESPONDER }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  assert.deepEqual(llamadas, ["abrir c:uno", "resuelta c:uno elegir Respondida «12 €».", "abrir c:dos"]);
  assert.equal(log.pantalla.filter((x) => x === "recargar").length, 1);
});

test("si la tarjeta resuelta no estaba delante, se recarga como siempre", async () => {
  const { llamadas, cartas } = conResuelta(false);
  const { h, log } = montar({ [MAZO]: PLAN_RESPONDER }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  assert.equal(llamadas[1], "resuelta c:uno elegir Respondida «12 €».");
  assert.equal(log.pantalla.filter((x) => x === "recargar").length, 1);
});

// --- ABC-380: la voz sobre el Mazo de cartas: un solo temporizador y un solo «Deshacer» ------------------------------------

// Una carta del Mazo de mentira: lo que la voz le pide (abrir, retener, resolver, deshecho) y lo que la carta le devuelve.
function conCarta(extra) {
  const c = { abiertas: [], retenidas: [], resueltas: [], deshechos: [], avisos: [], opts: null };
  const cartas = () => ({
    estado: () => ({ actual: "c:uno", monton: "proyecto-a", abierto: true }),
    orden: () => [{ scope: "proyecto-a", nombre: "Proyecto A", claves: ["c:uno", "c:dos"] }, { scope: "proyecto-b", nombre: "Proyecto B", claves: ["c:tres"] }],
    abrir: (k) => { c.abiertas.push(k); return true; },
    retener: (k, o) => { c.retenidas.push(k); c.opts = o; return true; },
    resuelta: async (k, o) => { c.resueltas.push({ k, ...o }); if (o.despues) await o.despues(); return true; },
    deshecho: (t) => { c.deshechos.push(t); return true; },
    aviso: (t, largo) => { c.avisos.push([t, !!largo]); return true; },
    ...(extra || {}),
  });
  return { c, cartas };
}
const PLAN_B = { ok: true, plan: true, key: "c:uno", espera_s: 10, compromiso: { accion: "elegir", key: "c:uno", opcion: 2 }, corto: "Voz local", texto: "Entendido: «Voz local» en «Motor». Lo hago en 10 segundos." };

test("al navegar, el cuerpo lleva el orden que está pintado (montones y claves) y el montón abierto", async () => {
  const { cartas } = conCarta();
  const { h, log } = montar({ [MAZO]: { ok: true, key: "c:dos", texto: "La 2 de 2 de Proyecto A." } }, { cartas });
  await h.atender("mazo", { accion: "siguiente" });
  assert.equal(log.api[0].cuerpo.monton, "proyecto-a");
  assert.deepEqual(log.api[0].cuerpo.orden.map((m) => m.claves), [["c:uno", "c:dos"], ["c:tres"]]);
  assert.deepEqual(H.cuerpoMazo({ accion: "siguiente" }, null, null, null), { accion: "siguiente", actual: null }); // sin pantalla, como antes
});

test("el texto retenido dice el verbo, la letra de la pantalla y el nombre: «Elijo B · Voz local»", () => {
  assert.equal(H.textoRetenido("elegir", 2, "Voz local"), "Elijo B · Voz local");
  assert.equal(H.textoRetenido("aceptar", 1, "Kokoro local"), "Acepto A · Kokoro local");
  assert.equal(H.textoRetenido("decide_equipo", null, ""), "Lo decide el equipo");
  assert.equal(H.textoEnviado("elegir", 2, "Voz local"), "Enviada: B · Voz local");
});

test("con la carta delante, la cuenta atrás es la de la carta: la llamada no arma un temporizador propio", async () => {
  const { c, cartas } = conCarta();
  const { h, log, timers } = montar({ [MAZO]: (b) => (b.ejecutar ? { ok: true, hecho: true, key: "c:uno", siguiente: "c:dos", texto: "Respondida «Voz local».", deshacer: { url: "/api/x", body: {}, texto: "Deshecho." } } : PLAN_B) }, { cartas });
  assert.equal(await h.atender("mazo", { accion: "elegir", opcion: 2 }), PLAN_B.texto);
  assert.equal(timers.length, 0); // un solo temporizador: el de la carta
  assert.deepEqual(c.retenidas, ["c:uno"]);
  assert.equal(c.opts.texto, "Elijo B · Voz local");
  assert.equal(c.opts.opcion, 2);
  assert.equal(c.opts.ms, 10000);
  assert.equal(h.pendienteInfo().enCarta, true);
  assert.deepEqual(log.avisos, []); // el aviso es el de la carta, no el de la app
  // Vence la cuenta de la carta: la llamada manda lo retenido y la carta se ve contestada, con su «Enviada…» y su único «Deshacer».
  await c.opts.alVencer();
  assert.equal(log.api[1].cuerpo.ejecutar, true);
  assert.equal(c.resueltas[0].k, "c:uno");
  assert.equal(c.resueltas[0].enviada, "Enviada: B · Voz local");
  assert.ok(!h.pendiente());
  assert.ok(!log.pantalla.includes("irA bandeja")); // nunca la Bandeja
});

test("«deshaz» con la elección en la carta: la marca se va, la carta sigue y no se manda nada", async () => {
  const { c, cartas } = conCarta();
  const { h, log } = montar({ [MAZO]: PLAN_B }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  assert.equal(await h.atender("mazo", { accion: "deshacer" }), "Cancelado: no he hecho nada.");
  assert.deepEqual(c.deshechos, ["Deshecho"]);
  assert.equal(h.pendienteInfo(), null);
  assert.deepEqual(log.api.slice(1), [apunte("c:uno")]); // 0 POST de ejecución
  assert.deepEqual(c.abiertas, ["c:uno"]); // solo se abrió al planear: no se mueve la carta al deshacer
});

test("si la persona toca algo en la carta, lo retenido por la voz se cancela y no se envía", async () => {
  const { c, cartas } = conCarta();
  const { h, log } = montar({ [MAZO]: PLAN_B }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  c.opts.alCancelar();
  assert.equal(h.pendienteInfo(), null);
  assert.ok(!log.api.some((x) => x.cuerpo.ejecutar));
});

test("si se cierra la carta con la cuenta en marcha, el temporizador pasa a la pastilla con lo que quedaba", async () => {
  const { c, cartas } = conCarta();
  const { h, timers } = montar({ [MAZO]: PLAN_B }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  c.opts.alSoltarse(4000);
  assert.equal(h.pendienteInfo().enCarta, false);
  assert.equal(timers.length, 1);
  assert.equal(timers[0].ms, 4000);
});

test("«deshaz» ya enviada: deshace en el servidor, la carta vuelve a su sitio y dice «Deshecho»", async () => {
  const { c, cartas } = conCarta();
  const hecho = { ok: true, hecho: true, key: "c:uno", siguiente: "c:dos", texto: "Respondida.", deshacer: { url: "/api/deshacer", body: { key: "c:uno" }, texto: "Deshecho: ha vuelto al mazo." } };
  const { h, log } = montar({ [MAZO]: (b) => (b.ejecutar ? hecho : PLAN_B), "/api/deshacer": { ok: true } }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  await c.opts.alVencer();
  assert.equal(await h.atender("mazo", { accion: "deshacer" }), "Deshecho: ha vuelto al mazo.");
  assert.ok(log.api.some((x) => x.ruta === "/api/deshacer"));
  assert.equal(c.abiertas.at(-1), "c:uno"); // la misma carta, a la vista
  assert.equal(c.deshechos.at(-1), "Deshecho: ha vuelto al mazo.");
});

test("lo que la voz no resuelve deja la carta abierta con «La decides tú en pantalla» y no marca nada", async () => {
  const { c, cartas } = conCarta();
  const { h } = montar({ [MAZO]: { ok: false, key: "c:uno", motivo: "resultado", texto: "Resultado: Demo. Lo valoras tú en pantalla." } }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 1 });
  assert.deepEqual(c.avisos, [["La decides tú en pantalla", true]]);
  assert.deepEqual(c.retenidas, []);
});

test("la voz no depende de la Bandeja en mazo: ni `sbm` ni `enfocar`", () => {
  const fuente = require("node:fs").readFileSync(path.join(__dirname, "../../src/bandeja/llamada_web/llamada-live-herramientas.js"), "utf8");
  assert.ok(!/d\.sbm|\.enfocar\(|irA\("bandeja"\)/.test(fuente.replace(/\/\/.*$/gm, "")));
});

test("al ejecutar lo retenido se manda también el orden de la pantalla (la siguiente es la del montón que se ve)", async () => {
  const { c, cartas } = conCarta();
  const { h, log } = montar({ [MAZO]: (b) => (b.ejecutar ? { ok: true, hecho: true, key: "c:uno", siguiente: "c:dos", texto: "Hecho." } : PLAN_B) }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  await c.opts.alVencer();
  const ejec = log.api.find((x) => x.cuerpo.ejecutar).cuerpo;
  assert.equal(ejec.monton, "proyecto-a");
  assert.deepEqual(ejec.orden.map((m) => m.claves), [["c:uno", "c:dos"], ["c:tres"]]);
});

test("un vencimiento de la carta que ya no es de lo retenido no ejecuta otra cosa", async () => {
  const { c, cartas } = conCarta();
  const { h, log } = montar({ [MAZO]: PLAN_B }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  const alVencer = c.opts.alVencer;
  c.opts.alCancelar(); // lo retenido ya no existe (otra orden, la persona…)
  await alVencer();
  assert.ok(!log.api.some((x) => x.cuerpo.ejecutar));
});

test("si otra orden ejecuta antes lo retenido, la carta deja de contar y de ofrecer «Deshacer»", async () => {
  const enviando = [];
  const { cartas } = conCarta({ enviando: (k) => { enviando.push(k); return true; } });
  const { h } = montar({ [MAZO]: (b) => (b.ejecutar ? { ok: true, hecho: true, key: "c:uno", texto: "Hecho." } : PLAN_B) }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  await h.vaciar();
  assert.deepEqual(enviando, ["c:uno"]);
});

test("si lo retenido no llega a enviarse, la carta suelta la marca (no se queda «enviando…»)", async () => {
  const sueltas = [];
  const { c, cartas } = conCarta({ enviando: () => true, soltar: (k) => { sueltas.push(k); return true; } });
  const { h } = montar({ [MAZO]: (b) => (b.ejecutar ? { ok: false, texto: "Esa ya la contestaste." } : PLAN_B) }, { cartas });
  await h.atender("mazo", { accion: "elegir", opcion: 2 });
  await c.opts.alVencer();
  assert.deepEqual(sueltas, ["c:uno"]);
});

// --- ABC-10: valorar y descartar sin errores ------------------------------------------------------




test("ABC-10 (R15): descartar una carta con pregunta solo se hace tras «sí, descártala»; un «sí» o «no» suelto no la descarta", async () => {
  const plan = { ok: true, plan: true, confirmar: true, exige: "descartar", key: "c:uno", espera_s: 0, compromiso: { accion: "descartar", key: "c:uno" }, texto: "«Acceso» tiene una pregunta sin responder. ¿La descarto sin responder? Di «sí, descártala»." };
  const hecho = { ok: true, hecho: true, key: "c:uno", siguiente: null, texto: "Descartada." };
  let oido = "descártala";
  const m = montar({ [MAZO]: (c) => (c.ejecutar ? hecho : plan) }, { dicho: () => oido });
  assert.equal(await m.h.atender("mazo", { accion: "descartar" }), plan.texto);
  assert.ok(m.h.dudando() && m.log.api.length === 1);
  // «Sí» o «Sí, vale» a secas: es la respuesta a la pregunta, no descartar.
  for (const suelto of ["Sí.", "Sí, claro", "No."]) {
    oido = suelto;
    assert.match(await m.h.atender("mazo", { accion: "confirmar" }), /descártala|decir sí/);
    assert.ok(m.h.dudando() && m.log.api.length === 1, suelto);
  }
  oido = "Sí, descártala.";
  assert.equal(await m.h.atender("mazo", { accion: "confirmar" }), "Descartada.");
  assert.deepEqual(m.log.api[1].cuerpo, { accion: "descartar", key: "c:uno", ejecutar: true, confirmado: true });
});


test("ABC-10: «Sí, pero no la descartes» no cuenta como descartar", async () => {
  const plan = { ok: true, plan: true, confirmar: true, exige: "descartar", key: "c:uno", espera_s: 0, compromiso: { accion: "descartar", key: "c:uno" }, texto: "¿La descarto sin responder? Di «sí, descártala»." };
  let oido = "descártala";
  const m = montar({ [MAZO]: (c) => (c.ejecutar ? { ok: true, hecho: true, key: "c:uno", texto: "Descartada." } : plan) }, { dicho: () => oido });
  await m.h.atender("mazo", { accion: "descartar" });
  for (const no of ["Sí, pero no la descartes", "sí, no me la descartes"]) {
    oido = no;
    assert.match(await m.h.atender("mazo", { accion: "confirmar" }), /descártala/);
    assert.ok(m.h.dudando() && m.log.api.length === 1, no);
  }
  oido = "Sí, descártala";
  assert.equal(await m.h.atender("mazo", { accion: "confirmar" }), "Descartada.");
});

test("una extensión suma una herramienta con la misma cola, el mismo «deshaz» y el mismo «sí», sus verbos y sus campos", async () => {
  const def = { nombre: "luces", cuerpo: (a) => ({ accion: a.accion, sala: a.sala }), verbos: { apagar: "Apago" } };
  const plan = { ok: true, plan: true, confirmar: true, espera_s: 0, compromiso: { accion: "apagar", sala: "1" }, texto: "¿La apago?" };
  let oido = "Apaga la sala";
  const m = montar({ "/api/llamada/live/luces": (c) => (c.ejecutar ? { ok: true, hecho: true, texto: "Apagada." } : plan), [MAZO]: { ok: true, texto: "Vale." } }, { extras: () => [def, { campos: ["nota"] }], dicho: () => oido });
  assert.ok(m.h.nombres.includes("luces"));
  assert.equal(await m.h.atender("luces", { accion: "apagar", sala: "1" }), "¿La apago?");
  oido = "Sí.";
  assert.equal(await m.h.atender("luces", { accion: "confirmar" }), "Apagada.");
  assert.deepEqual(m.log.api.at(-1), { ruta: "/api/llamada/live/luces", cuerpo: { accion: "apagar", sala: "1", confirmado: true, ejecutar: true } });
  assert.equal(H.VERBOS.apagar, "Apago");
  await m.h.atender("mazo", { accion: "anotar", nota: 3 });
  assert.equal(m.log.api.at(-1).cuerpo.nota, 3);
});

// El «sí» en inglés. Ante la duda no se confirma; en español, lo de siempre.
async function contesta(dicho, { ingles = true, exige = null } = {}) {
  let frase = "Delete it.";
  const plan = { ok: true, plan: true, confirmar: true, exige, key: "c:uno", espera_s: 0, compromiso: { accion: "descartar", key: "c:uno" }, texto: "Sure?" };
  const m = montar({ [MAZO]: (c) => (c.ejecutar ? { ok: true, hecho: true, key: "c:uno", texto: "HECHO" } : plan) }, { ingles, dicho: () => frase });
  await m.h.atender("mazo", { accion: "descartar" });
  frase = dicho;
  return (await m.h.atender("mazo", { accion: "confirmar" })) === "HECHO";
}

for (const [dicho, vale] of [
  ["Yes.", true], ["Yeah, go ahead.", true], ["Okay.", true], ["Sure.", true], ["Do it.", true], ["I confirm.", true], ["Confirmed.", true],
  ["Are you sure?", false], ["I can't confirm that", false], ["I can’t confirm that", false], ["I haven't said yes", false], ["Can you confirm what it says?", false],
  ["no, sure", false], ["yes, but wait", false], ["yes, hold on", false], ["ok what does it say", false], ["I'm not sure", false],
  ["confirm", true], ["no, el botón sure", false], ["Sounds good", false], ["Yesterday I saw it", false], ["Okay, let me think", false], ["ok, hang on", false],
  ["ok, forget it", false], ["okay, skip it", false], ["ok, undo", false], ["ok, go back", false], ["yes, keep it", false], ["ok 不要", false], ["sure?", false], ["yes？", false], ["ok؟", false],
  ["ok so the thing is this card is about price", false], ["Yes, please, go ahead. Thank you!", true], ["That's right", true], ["please", false],
]) {
  test(`en inglés, «${dicho}» ${vale ? "confirma" : "no confirma"}`, async () => assert.equal(await contesta(dicho), vale));
}

for (const [dicho, vale] of [["Yes, dismiss it.", true], ["yes, I wouldn't dismiss it", false], ["yes, don't delete it", false], ["yes, keep it, I removed the other", false], ["Yes, dismiss the card.", true], ["Yes.", false], ["dismiss it", false]]) {
  test(`en inglés, para descartar «${dicho}» ${vale ? "vale" : "no vale"}`, async () => assert.equal(await contesta(dicho, { exige: "descartar" }), vale));
}

for (const [dicho, vale] of [["Sí, hazlo.", true], ["confirm", false], ["no, el botón sure", false], ["yes", false]]) {
  test(`en español, «${dicho}» ${vale ? "confirma" : "no confirma"} (como antes)`, async () => assert.equal(await contesta(dicho, { ingles: false }), vale));
}
