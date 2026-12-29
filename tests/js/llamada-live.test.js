"use strict";
// La lógica sin DOM de la llamada con Gemini Live (ABC-331): src/bandeja/llamada_web/llamada-live-puro.js.
// `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const G = require(path.join(__dirname, "../../src/bandeja/llamada_web/llamada-live-puro.js"));
G.quienEs("Ana", "ana"); // como lo dice el núcleo al emitir el token

test("pcm16LE: 16 bits little-endian con saturación", () => {
  assert.deepEqual([...G.pcm16LE(new Float32Array([0, 0.5, -0.5, 1, -1, 2]))], [0x00, 0x00, 0x00, 0x40, 0x00, 0xc0, 0xff, 0x7f, 0x00, 0x80, 0xff, 0x7f]);
  assert.deepEqual([...G.pcm16LE(null)], []);
});

test("pcmAFloat32 vuelve de los bytes del PCM 24 kHz a -1..1", () => {
  const bytes = new Uint8Array([0x00, 0x40, 0x00, 0xc0, 0x00, 0x00]);
  const f = G.pcmAFloat32(G.b64DeBytes(bytes));
  assert.equal(f.length, 3);
  assert.ok(Math.abs(f[0] - 0.5) < 0.001);
  assert.ok(Math.abs(f[1] + 0.5) < 0.001);
  assert.equal(f[2], 0);
});

test("base64 de ida y vuelta, también con audios de más de 32 KB", () => {
  const bytes = new Uint8Array(70000);
  for (let i = 0; i < bytes.length; i++) bytes[i] = i % 256;
  const vuelta = G.bytesDeB64(G.b64DeBytes(bytes));
  assert.equal(vuelta.length, bytes.length);
  assert.deepEqual([...vuelta.slice(0, 8)], [...bytes.slice(0, 8)]);
  assert.deepEqual([...G.bytesDeB64("UklGRg==")], [82, 73, 70, 70]);
});

test("mensajeDe acepta texto y ArrayBuffer, y descarta lo que no es JSON", () => {
  assert.deepEqual(G.mensajeDe('{"setupComplete":{}}'), { setupComplete: {} });
  const buf = new TextEncoder().encode('{"serverContent":{"turnComplete":true}}');
  assert.deepEqual(G.mensajeDe(buf.buffer), { serverContent: { turnComplete: true } });
  assert.equal(G.mensajeDe("no es json"), null);
  assert.equal(G.mensajeDe(null), null);
});

test("transcripcionesDe separa a Ana y a la Bandeja; audioDe saca el PCM", () => {
  const m = {
    serverContent: {
      inputTranscription: { text: "hazme un informe" },
      outputTranscription: { text: "vale, ya voy" },
      modelTurn: { parts: [{ inlineData: { data: "AAAA" } }, { text: "x" }, { inlineData: {} }] },
    },
  };
  assert.deepEqual(G.transcripcionesDe(m), [{ quien: "Ana", texto: "hazme un informe" }, { quien: "Bandeja", texto: "vale, ya voy" }]);
  assert.deepEqual(G.audioDe(m), ["AAAA"]);
  assert.deepEqual(G.transcripcionesDe(null), []);
  assert.deepEqual(G.audioDe(null), []);
});

test("toolResponse contesta siempre con id, nombre, result y WHEN_IDLE", () => {
  assert.deepEqual(G.toolResponse("fc-1", "encargar", "Encargado: x"), {
    toolResponse: {
      functionResponses: [{ id: "fc-1", name: "encargar", response: { result: "Encargado: x", scheduling: "WHEN_IDLE" } }],
    },
  });
  assert.equal(G.toolResponse(null, null, null).toolResponse.functionResponses[0].response.result, "");
});

test("tituloDeSesion lee el título provisional de la conversación", () => {
  assert.equal(G.tituloDeSesion({ session: { data: { titulo: "Informe Semanal" } } }), "Informe Semanal");
  assert.equal(G.tituloDeSesion({ session: { data: { title: "Otro" } } }), "Otro");
  assert.equal(G.tituloDeSesion({ session: { data: {} } }), "");
  assert.equal(G.tituloDeSesion(null), "");
});

test("rmsPcm16 mide el nivel de un trozo PCM 16 bits", () => {
  assert.equal(G.rmsPcm16(new Int16Array(4).buffer), 0);
  assert.ok(Math.abs(G.rmsPcm16(new Int16Array([16384, -16384]).buffer) - 0.5) < 0.001);
  assert.equal(G.rmsPcm16(new ArrayBuffer(0)), 0);
});

test("compuerta: con la IA callada pasa todo; hablando, el eco flojo va como silencio", () => {
  assert.equal(G.compuerta(null, 0.001, false, 0).pasa, true);
  let e = null;
  for (let t = 0; t < 400; t += 40) {
    const r = G.compuerta(e, 0.03, true, t); // eco residual por debajo del umbral
    assert.equal(r.pasa, false);
    e = r.estado;
  }
});

test("compuerta: Ana puede interrumpir si habla fuerte varios trozos seguidos", () => {
  let e = null;
  let r = G.compuerta(e, 0.2, true, 0); e = r.estado; assert.equal(r.pasa, false);
  r = G.compuerta(e, 0.2, true, 40); e = r.estado; assert.equal(r.pasa, false);
  r = G.compuerta(e, 0.2, true, 80); e = r.estado; assert.equal(r.pasa, true); // tercer trozo: abre
  r = G.compuerta(e, 0.01, true, 500); e = r.estado; assert.equal(r.pasa, true); // sigue abierta
  r = G.compuerta(e, 0.01, true, 80 + G.ECO.ABIERTA_MS + 1); assert.equal(r.pasa, false); // se cierra
});

test("compuerta: un golpe suelto no abre", () => {
  let e = null;
  let r = G.compuerta(e, 0.3, true, 0); e = r.estado;
  r = G.compuerta(e, 0.01, true, 40); e = r.estado;
  r = G.compuerta(e, 0.3, true, 80);
  assert.equal(r.pasa, false);
});

test("vistaDestino: «mazo» es la pestaña cartas y lo demás pasa tal cual", () => {
  assert.equal(G.vistaDestino("mazo"), "cartas");
  assert.equal(G.vistaDestino("bandeja", true), "cartas"); // con Feed no hay vista «Bandeja»
  assert.equal(G.vistaDestino("bandeja", false), "bandeja");
  assert.equal(G.vistaDestino("directo"), "directo");
  assert.equal(G.vistaDestino(null), "");
});

test("textoDeEncargo: el encargo lleva debajo lo hablado en la llamada, con tope", () => {
  const t = G.textoDeEncargo("revisa el fallo", [
    { quien: "Ana", texto: "la demo no hace la imagen" },
    { quien: "Bandeja", texto: "  " },
    { quien: "Bandeja", texto: "lo encargo" },
  ]);
  assert.ok(t.startsWith("Encargo por voz (llamada): revisa el fallo"));
  assert.ok(t.includes("Ana: la demo no hace la imagen\nBandeja: lo encargo"));
  assert.equal(G.textoDeEncargo("x", []), "Encargo por voz (llamada): x");
  const largo = Array.from({ length: 400 }, (_, i) => ({ quien: "Ana", texto: `turno ${i} ` + "a".repeat(80) }));
  const corto = G.textoDeEncargo("x", largo);
  assert.ok(corto.length < 6400);
  assert.ok(corto.includes("turno 399") && !corto.includes("turno 0 "));
});

test("textoDeEncargo: el segundo encargo no arrastra lo hablado para el primero", () => {
  const llamada = [
    { n: 1, quien: "Ana", texto: "investiga a la competencia de ACME" },
    { n: 2, quien: "Bandeja", texto: "Vale, lo encargo" },
    { n: 3, quien: "Ana", texto: "ahora revisa el fallo de la demo" },
  ];
  // el corte es el último turno ya encargado: solo cuenta lo hablado después
  const t = G.textoDeEncargo("revisa el fallo de la demo", llamada, 2);
  assert.ok(t.includes("Ana: ahora revisa el fallo de la demo"));
  assert.ok(!t.includes("competencia") && !t.includes("lo encargo"));
  // sin corte (primer encargo) entra todo
  assert.ok(G.textoDeEncargo("x", llamada, 0).includes("competencia"));
  // todo lo hablado ya estaba encargado: solo el encargo
  assert.equal(G.textoDeEncargo("x", llamada, 3), "Encargo por voz (llamada): x");
});

test("alVolver: al volver de la pantalla bloqueada se rehace solo lo que falta", () => {
  const ok = { fase: "activa", wsAbierto: true, ctxEstado: "running", microTerminado: false };
  assert.deepEqual(G.alVolver(ok), { audio: false, micro: false, reconectar: false });
  assert.deepEqual(G.alVolver({ ...ok, ctxEstado: "suspended" }), { audio: true, micro: false, reconectar: false });
  assert.deepEqual(G.alVolver({ ...ok, wsAbierto: false, microTerminado: true }), { audio: false, micro: true, reconectar: true });
  // sin llamada, o aún conectando (ya hay un intento en marcha), no se reconecta
  assert.deepEqual(G.alVolver({ ...ok, fase: "reposo", wsAbierto: false }), { audio: false, micro: false, reconectar: false });
  assert.equal(G.alVolver({ ...ok, fase: "conectando", wsAbierto: false }).reconectar, false);
  assert.deepEqual(G.alVolver(null), { audio: false, micro: false, reconectar: false });
});

test("textoTranscripcion: una línea por turno con su hora, y vacía si no se habló", () => {
  const txt = G.textoTranscripcion([
    { quien: "Ana", texto: " hola ", at: "2026-12-07T10:00:05.000Z" },
    { quien: "Bandeja", texto: "  " },
    { quien: "Bandeja", texto: "dime" },
  ], "2026-12-07T10:00:00.000Z");
  const d0 = new Date("2026-12-07T10:00:00.000Z"), dd = (n) => String(n).padStart(2, "0");
  assert.ok(txt.startsWith(`Llamada con Scroll Builder · ${d0.getFullYear()}-${dd(d0.getMonth() + 1)}-${dd(d0.getDate())} ${dd(d0.getHours())}:${dd(d0.getMinutes())}\n\n`)); // hora local, como las líneas
  assert.match(txt, /\[\d\d:\d\d:\d\d\] Ana: hola\nScroll Builder: dime\n$/);
  assert.equal(G.textoTranscripcion([], null), "");
  assert.equal(G.textoTranscripcion(null, null), "");
});

test("nombreTranscripcion: llamada-fecha-hora.txt con ceros", () => {
  assert.equal(G.nombreTranscripcion(new Date(2026, 11, 7, 9, 5)), "llamada-2026-12-07-0905.txt");
});

test("usoDeMetadata lee tokens por modalidad y los acumula bien al reconectar", () => {
  const u1 = G.usoDeMetadata({
    promptTokenCount: 100,
    promptTokensDetails: [{ modality: "AUDIO", tokenCount: 80 }, { modality: "TEXT", tokenCount: 20 }],
    responseTokenCount: 50,
    responseTokensDetails: [{ modality: "AUDIO", tokenCount: 40 }, { modality: "TEXT", tokenCount: 10 }],
  });
  assert.deepEqual(u1, { entrada_audio: 80, entrada_texto: 20, salida_audio: 40, salida_texto: 10 });
  // La misma conexión manda valores acumulados que crecen: no se suman dos veces.
  const u2 = G.usoDeMetadata({
    promptTokenCount: 150,
    promptTokensDetails: [{ modality: "AUDIO", tokenCount: 130 }, { modality: "TEXT", tokenCount: 20 }],
    responseTokenCount: 70,
    responseTokensDetails: [{ modality: "AUDIO", tokenCount: 60 }, { modality: "TEXT", tokenCount: 10 }],
  });
  let r = G.acumularUso({}, u1, u2);
  assert.deepEqual(r.total, u2);
  // Reconexión: el socket nuevo empieza bajo; se suma lo de la conexión anterior.
  const u3 = G.usoDeMetadata({
    promptTokenCount: 30,
    promptTokensDetails: [{ modality: "AUDIO", tokenCount: 30 }],
    responseTokenCount: 20,
    responseTokensDetails: [{ modality: "AUDIO", tokenCount: 20 }],
  });
  r = G.acumularUso(r.acumulado, r.ultimo, u3);
  assert.deepEqual(r.total, { entrada_audio: 160, entrada_texto: 20, salida_audio: 80, salida_texto: 10 });
  assert.equal(G.totalUso(r.total), 270);
  // Sin desgloses, todo cuenta como audio (la voz de la llamada).
  assert.deepEqual(G.usoDeMetadata({ promptTokenCount: 7, responseTokenCount: 3 }), {
    entrada_audio: 7, entrada_texto: 0, salida_audio: 3, salida_texto: 0,
  });
  assert.deepEqual(G.sumaUso(u1, null), u1);
});

test("markdownJuez incluye el coste estimado de la llamada", () => {
  const md = G.markdownJuez({ id: "ll-1", motor: "gemini-4-live", coste_eur: 0.0123, coste_usd: 0.0129, eventos: [] });
  assert.match(md, /Coste estimado: 0\.0123 € \(0\.0129 \$\)/);
});

test("maxUso: varios avisos de uso de una misma respuesta cuentan una vez", () => {
  const a = { entrada_audio: 80, entrada_texto: 20, salida_audio: 10, salida_texto: 0 };
  const b = { entrada_audio: 80, entrada_texto: 20, salida_audio: 40, salida_texto: 5 };
  assert.deepEqual(G.maxUso(a, b), { entrada_audio: 80, entrada_texto: 20, salida_audio: 40, salida_texto: 5 });
  assert.deepEqual(G.maxUso(null, a), a);
  // Dos turnos: se suman (cada turno vuelve a cobrar el contexto).
  assert.deepEqual(G.sumaUso(G.maxUso({}, a), G.maxUso({}, b)), { entrada_audio: 160, entrada_texto: 40, salida_audio: 50, salida_texto: 5 });
});

// --- ABC-352: la llamada flotante y a pantalla completa ---------------------------------------------
test("otroModo alterna entre flotante y completa (lo raro vuelve a completa)", () => {
  assert.equal(G.otroModo("flotante"), "completa");
  assert.equal(G.otroModo("completa"), "flotante");
  assert.equal(G.otroModo(undefined), "completa");
});

test("ABC-11: la voz da por hecho que Ana no mira la pantalla, sin nota que cambie en cada resultado", () => {
  // Antes cada resultado llevaba una nota que cambiaba (pantalla completa, pestaña pequeña, sin mirar) y chocaba con el texto del servidor.
  assert.equal(G.estadoPantalla, undefined);
  assert.equal(G.notaPantalla, undefined);
  assert.equal(G.conNotaPantalla, undefined);
});

test("markdownJuez pone el cambio de pantalla en la línea de tiempo", () => {
  const md = G.markdownJuez({ id: "ll-1", eventos: [{ t: 65000, tipo: "modo", texto: "pantalla completa" }] });
  assert.match(md, /01:05 pantalla: pantalla completa/);
});

// --- ABC-362: llamada sin auriculares (medio dúplex) ---------------------------------------------

test("modoAudio: lo elegido manda; sin elegir, medio hasta medir que el micro no oye el altavoz (SB-695)", () => {
  assert.equal(G.modoAudio("cascos", "eco"), "duplex");
  assert.equal(G.modoAudio("altavoz", "limpio"), "medio");
  assert.equal(G.modoAudio(null, "limpio"), "duplex");
  assert.equal(G.modoAudio(null, "eco"), "medio");
  assert.equal(G.modoAudio(null, null), "medio");
  assert.equal(G.modoAudio("basura", null), "medio"); // un valor raro del almacenamiento no manda
});

const medir = (niveles, suena = true) => {
  let e = null, v = null, i = 0;
  for (; i < niveles.length && !v; i++) ({ estado: e, veredicto: v } = G.detectarEco(e, niveles[i], suena));
  return [v, i];
};

test("detectarEco: el altavoz en el micro (niveles de la llamada del móvil) se ve en 0,2 s de voz de la IA", () => {
  assert.deepEqual(medir([0.001, 0.002, 0.266, 0.212, 0.19, 0.07, 0.2, 0.2]), ["eco", 7]);
});

test("detectarEco: un «vale» encima de la IA no deja el micro cerrado toda la llamada", () => {
  let e = null, v = null;
  const oir = (nivel, n) => { for (let i = 0; i < n; i++) ({ estado: e, veredicto: v } = G.detectarEco(e, nivel, true)); };
  oir(0.06, 6);
  assert.equal(v, "eco");
  oir(0.001, 37);
  assert.equal(v, "eco"); // una ventana limpia no basta
  oir(0.001, 37);
  assert.equal(v, "limpio");
});

test("detectarEco: con cascos no hay eco tras 1,5 s, ni cuenta lo que se oye con la IA callada", () => {
  assert.deepEqual(medir(Array(40).fill(0.012)), ["limpio", 37]);
  assert.deepEqual(medir(Array(40).fill(0.3), false), [null, 40]);
});

test("compuerta de cascos (ABC-370): corta antes con voz de verdad, y el ruido y el eco de la IA no abren", () => {
  const C = G.configEco(null);
  assert.equal(C, G.ECO_CASCOS);
  assert.equal(G.configEco("altavoz"), G.ECO);
  // La voz de Ana a media fuerza (0.05, por debajo del umbral antiguo de 0.06) abre al tercer trozo de 40 ms.
  let e = null, abre = [];
  for (let i = 0; i < 4; i++) { const r = G.compuerta(e, 0.05, true, i * 40, C); e = r.estado; abre.push(r.abre); }
  assert.deepEqual(abre, [false, false, true, false]); // `abre` solo en el trozo que la abre: ahí se corta a la IA
  assert.equal(G.compuerta(null, 0.05, true, 0).pasa, false); // con el umbral prudente de antes no abría
  // 5 minutos de ruido de sala (0.01) y de eco residual de la propia IA (0.02) sonando la IA: ni un corte ni un trozo que pase.
  let cortes = 0, pasan = 0; e = null;
  for (let i = 0; i < 7500; i++) { const rms = i % 2 ? 0.01 : 0.02; const r = G.compuerta(e, rms, true, i * 40, C); e = r.estado; if (r.abre) cortes++; if (r.pasa) pasan++; }
  assert.equal(cortes, 0); assert.equal(pasan, 0);
  // Un golpe de teclado (un trozo de 0.3) tampoco corta.
  e = null; let r = G.compuerta(e, 0.3, true, 0, C); e = r.estado; r = G.compuerta(e, 0.01, true, 40, C); e = r.estado; r = G.compuerta(e, 0.3, true, 80, C);
  assert.equal(r.abre, false);
  // Una vez abierta se mantiene el tiempo de ABIERTA_MS aunque Ana baje la voz, y no vuelve a «abrir» dentro de ese tiempo.
  e = null; for (let i = 0; i < 3; i++) { r = G.compuerta(e, 0.2, true, i * 40, C); e = r.estado; }
  r = G.compuerta(e, 0.2, true, 400, C); assert.equal(r.abre, false); assert.equal(r.pasa, true);
  r = G.compuerta(e, 0.0, true, 80 + C.ABIERTA_MS - 1, C); assert.equal(r.pasa, true);
  // La IA callada: todo pasa y no hay corte.
  r = G.compuerta(null, 0.3, false, 0, C); assert.equal(r.pasa, true); assert.equal(r.abre, false);
});


test("medio dúplex: mientras suena la IA el micro no pasa, aunque Ana hable fuerte, y sigue cerrado la cola", () => {
  let r = G.puertaMedioDuplex(null, false, 0);
  assert.equal(r.pasa, true); // callada: pasa
  r = G.puertaMedioDuplex(r.estado, true, 1000); // suena
  assert.equal(r.pasa, false);
  r = G.puertaMedioDuplex(r.estado, false, 1000 + G.MEDIO.COLA_MS - 1); // acaba de callar: el eco de la última sílaba
  assert.equal(r.pasa, false);
  r = G.puertaMedioDuplex(r.estado, false, 1000 + G.MEDIO.COLA_MS);
  assert.equal(r.pasa, true);
});

test("medio dúplex: «Hablar» abre el micro ya, sin esperar la cola, hasta que la IA vuelva a sonar", () => {
  let r = G.puertaMedioDuplex(null, true, 1000);
  assert.equal(r.pasa, false);
  r = G.puertaMedioDuplex(G.abrirMicroMedioDuplex(), false, 1010); // dentro de la cola
  assert.equal(r.pasa, true);
  r = G.puertaMedioDuplex(r.estado, false, 9000);
  assert.equal(r.pasa, true); // sigue abierto mientras Ana habla
  r = G.puertaMedioDuplex(r.estado, true, 9100); // la IA contesta: se vuelve a cerrar
  assert.equal(r.pasa, false);
  assert.equal(G.puertaMedioDuplex(r.estado, false, 9200).pasa, false);
});

test("descartarAudio: tras «Hablar» se tira lo que llega de ese turno y lo nuevo suena", () => {
  assert.deepEqual(G.descartarAudio(false, { turnComplete: true }), { descarta: false, sigue: false });
  assert.deepEqual(G.descartarAudio(true, {}), { descarta: true, sigue: true }); // sigue llegando audio viejo
  assert.deepEqual(G.descartarAudio(true, { turnComplete: true }), { descarta: true, sigue: false }); // último trozo viejo
  assert.deepEqual(G.descartarAudio(true, { interrupted: true }), { descarta: false, sigue: false }); // Gemini oyó a Ana
  assert.deepEqual(G.descartarAudio(true, null), { descarta: true, sigue: true });
});

test("markdownJuez anota el modo de audio y el «Hablar» en la línea de tiempo", () => {
  const md = G.markdownJuez({ id: "ll-1", eventos: [{ t: 1000, tipo: "audio_modo", texto: G.textoModoAudio("medio") }, { t: 5000, tipo: "hablar" }] });
  assert.match(md, /00:01 audio: medio dúplex \(sin cascos\)/);
  assert.match(md, /00:05 Ana pulsa «Hablar»/);
});

test("hace: la hora de un turno es relativa, para no confundirla con el reloj de la llamada (ABC-378)", () => {
  const t0 = Date.parse("2026-12-08T10:00:00Z");
  assert.equal(G.hace("2026-12-08T10:00:00Z", t0 + 5000), "ahora");
  assert.equal(G.hace("2026-12-08T10:00:00Z", t0 + 44000), "ahora");
  assert.equal(G.hace("2026-12-08T10:00:00Z", t0 + 60000), "hace 1 min");
  assert.equal(G.hace("2026-12-08T10:00:00Z", t0 + 7 * 60000), "hace 7 min");
  assert.equal(G.hace("2026-12-08T10:00:00Z", t0 + 3600000), "hace 1 h");
  assert.equal(G.hace("no-es-fecha", t0), "");
  assert.equal(G.hace("2026-12-08T10:00:10Z", t0), "ahora"); // un reloj adelantado no da tiempos negativos
});

test("encargoVacio: «crear una tarea» y parecidos no dicen qué hacer; un encargo con contenido pasa (ABC-8)", () => {
  for (const vacio of ["Crear una tarea.", "crea una tarea", "Crea otra tarea, por favor", "encárgalo", "Hazlo una tarea", "nueva tarea", "Haz una tarea", "Hacer una tarea", "Hazme una tarea", "Abre una tarea", "Añade una tarea", "Pon una tarea", "otra tarea más", "Crea una tarea sobre eso", "Apúntalo como tarea", "encárgaselo", "Haz una tarea de eso", "  ", "", null, undefined, "eso"]) {
    assert.equal(G.encargoVacio(vacio), true, String(vacio));
  }
  for (const bueno of [
    "Hacer que la ventana web de la llamada sea flotante abajo a la izquierda",
    "Que siempre se pueda deshacer con un botón pequeño",
    "Crear una tarea de deshacer en el mazo",
    "revisa el fallo de la demo",
    "Cambiar el prompt",
    "deshacer", "Haz la factura", "Hacer el MVP", "crea una tarea para deshacer", "Hazlo en rojo", "Despliega", "Añadir botón", "Haz una tarea de deshacer",
  ]) {
    assert.equal(G.encargoVacio(bueno), false, bueno);
  }
});

test("ABC-10: dichoReciente junta las últimas frases de Ana (no las de la IA ni las viejas)", () => {
  const t = [
    { quien: "Ana", texto: "muy vieja", _t: 1000 },
    { quien: "Ana", texto: "ponle un dos", _t: 200000 },
    { quien: "IA", texto: "¿Lo dejo?", _t: 210000 },
    { quien: "Ana", texto: "los gráficos son pequeños", _t: 220000 },
    { quien: "Ana", texto: "Sí.", _t: 230000 },
  ];
  assert.equal(G.dichoReciente(t, 240000), "ponle un dos los gráficos son pequeños Sí.");
  assert.equal(G.dichoReciente(t, 240000, 25000, 2), "los gráficos son pequeños Sí.");
  assert.equal(G.dichoReciente([], 240000), "");
  assert.equal(G.dichoReciente(null, 240000), "");
  assert.ok(G.dichoReciente([{ quien: "Ana", texto: "x".repeat(2000), _t: 1 }], 2).length <= 600);
});

// --- ABC-11: lo que lee la voz nunca lleva el código de la tarea ---------------------------------------
test("sinCodigos: quita el código de tarea con guion y deja lo que no lo es", () => {
  assert.equal(G.sinCodigos("ABC-407 · Hacer la ventana flotante (ABC-407)"), "Hacer la ventana flotante");
  assert.equal(G.sinCodigos("Modificar el cambio de carta (ABC-6)"), "Modificar el cambio de carta");
  assert.equal(G.sinCodigos("Probar ABC-178 con fotos"), "Probar otra tarea con fotos");
  assert.equal(G.sinCodigos("ABC-533"), "una tarea");
  for (const t of ["Aplicar IVA 21% a la factura", "Usar TLS 1.3", "Migrar a HTML 5", "COVID-19 y GPT-4", "Cumplir la LO 3/2018"]) assert.equal(G.sinCodigos(t), t);
});

test("limitarPosicion (ABC-13): la ventana arrastrada se queda entera dentro de la pantalla", () => {
  assert.deepEqual(G.limitarPosicion(100, 200, 290, 120, 1280, 800), { x: 100, y: 200 });
  assert.deepEqual(G.limitarPosicion(-50, -9, 290, 120, 1280, 800), { x: 8, y: 8 });
  assert.deepEqual(G.limitarPosicion(5000, 5000, 290, 120, 1280, 800), { x: 982, y: 672 });
  assert.deepEqual(G.limitarPosicion(50, 50, 2000, 2000, 400, 300), { x: 8, y: 8 }); // mayor que la pantalla: arriba a la izquierda
  assert.deepEqual(G.limitarPosicion(NaN, undefined, 290, 120, 1280, 800), { x: 8, y: 8 });
});

test("llamada-live.js::leerModelo devuelve gemini, qwen u openrouter; cualquier otra cosa guardada cae en gemini", () => {
  const fs = require("node:fs");
  const fuente = fs.readFileSync(path.join(__dirname, "../../src/bandeja/llamada_web/llamada-live.js"), "utf8");
  const m = /function leerModelo\(\) \{[^\n]*\n/.exec(fuente);
  const ajuste = /function leerAjuste\(nombre\) \{[^\n]*\n/.exec(fuente);
  assert.ok(m && ajuste, "no encuentro leerModelo");
  for (const [guardado, esperado] of [["local", "gemini"], ["qwen", "qwen"], ["openrouter", "openrouter"], ["gemini", "gemini"], [null, "gemini"]]) {
    const root = { localStorage: { getItem: () => guardado } };
    const leer = new Function("root", `${ajuste[0]}${m[0]}; return leerModelo();`);
    assert.equal(leer(root), esperado);
  }
});

test("un micrófono denegado no se cuenta como falta de conexión", () => {
  const e = Object.assign(new Error("Permission denied"), { name: "NotAllowedError" });
  assert.match(G.errorMicro(e), /permiso para usar el micrófono/);
  assert.equal(G.errorMicro(new Error("x")), "No he podido abrir el micrófono.");
  assert.match(G.errorMicro({ name: "ModuloDeAudio" }), /cargar el audio/);
});
