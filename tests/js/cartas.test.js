"use strict";
// La lógica del Mazo de cartas: src/bandeja/mazo_web/cartas-puro.js. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const C = require(path.join(__dirname, "../../src/bandeja/mazo_web/cartas-puro.js"));

const CTX = {
  por_que: { tipo: "estrategia", texto: "Fija el precio y no se cambia sin avisar." },
  desbloquea: "La página de portada.",
  si_no: "Nada se rompe.",
};
const op = (label, description = "Dice su efecto.", extra = {}) => ({ label, description, ...extra });
const chat = (key, scope, questions, extra = {}) => ({ key: `c:${key}`, id: key, scope, session: `s-${key}`, since: "2026-12-01T10:00:00Z", title: "Charla", questions, colgadas: [], colgadasTotal: 0, diasEsperando: 0, ...extra });
const pregunta = (q = {}) => ({ question: "¿Qué precio?", header: "Precio", multiSelect: false, options: [op("9 €"), op("12 € (Recomendada)")], ...CTX, ...q });
const tarea = (id, scope, options, extra = {}) => ({ key: `t:${id}@x`, id, scope, title: "Elegir dominio", text: "¿Qué dominio registramos?", options, recommended: null, since: "2026-12-01T09:00:00Z", version: 1, visuales: [], colgadas: [], colgadasTotal: 0, ...extra });
const recordatorio = (id, scope, extra = {}) => ({ key: `r:${id}@2026-12-03`, id, scope, title: "Revisar la demo", texto: "Decide qué hacer con la demo.", recordarEl: "2026-12-03", veces: 1, pospuesto: 0, aparcadas: [], pregunta: { text: "¿Qué decides?", options: [], recommended: null }, aplazarMaxDias: 30, since: "2026-12-03T00:00:00Z", version: 2, ...extra });
const propuestaReparto = () => ({ at: "2026-12-04T08:00:00Z", pct: { "proy-a": 0.6, "proy-b": 0.4 }, nombres: { "proy-a": "Proyecto A", "proy-b": "Proyecto B" }, prioridades: "Primero las demos.", motivo: "Hay dos entregas esta semana." });
const HEX = "0123456789abcdef";
const id32 = (c) => c.repeat(32);

// --- el reparto en los 8 tipos ------------------------------------------------------------------------------------------
test("una pregunta de tarea con dos opciones Sí / No es Sí / No; con otras, es Pregunta", () => {
  assert.equal(C.tipoDe("tarea", tarea("A-1", "x", ["A) Sí: la letra se lee bien", "B) No: seguimos igual"])), "sino");
  assert.equal(C.tipoDe("tarea", tarea("A-2", "x", ["A) No", "B) Sí"])), "sino");
  assert.equal(C.tipoDe("tarea", tarea("A-3", "x", ["A) ejemplo.app", "B) ejemplo.com", "C) getejemplo.com"])), "pregunta");
  assert.equal(C.tipoDe("tarea", tarea("A-4", "x", ["A) Sí", "B) No", "C) Quizá"])), "pregunta");
  const deImagenes = { eleccion: true, questions: [pregunta({ options: [op("Sí"), op("No")] })] };
  assert.equal(C.tipoDe("chat", deImagenes), "pregunta"); // se elige una imagen, aunque se llamen Sí y No
  assert.equal(C.tipoDe("tarea", tarea("A-5", "x", [])), "pregunta"); // sin opciones: solo «Otra…»
});

test("una pregunta con botones de una conversación se reparte por su primera pregunta", () => {
  assert.equal(C.tipoDe("chat", chat("1", "x", [pregunta()])), "pregunta");
  assert.equal(C.tipoDe("chat", chat("2", "x", [pregunta({ options: [op("Sí (Recomendada)"), op("No")] })])), "sino");
  assert.equal(C.tipoDe("chat", chat("3", "x", [pregunta({ multiSelect: true, options: [op("Sí"), op("No")] })])), "pregunta");
  assert.equal(C.tipoDe("chat", chat("4", "x", [pregunta({ informativo: true, options: [op("Entendido")] })])), "demostracion");
  const permiso = pregunta({ header: "Permiso", permiso: { herramienta: "Bash", regla: "Bash(ls)" }, options: [op("Sí, esta vez"), op("Sí, siempre"), op("No")] });
  assert.equal(C.tipoDe("chat", chat("5", "x", [permiso])), "sino");
  // varias preguntas seguidas: pregunta, aunque la primera sea Sí / No (hay que pasar de una a otra)
  assert.equal(C.tipoDe("chat", chat("6", "x", [pregunta({ options: [op("Sí"), op("No")] }), pregunta()])), "pregunta");
});





test("lo que ya se contestó (a la espera del «Deshacer») no entra en el reparto", () => {
  const b = { preguntas_chat: [chat("p", "x", [pregunta()]), chat("q", "x", [pregunta()])] };
  assert.deepEqual(C.repartir(b, new Set(["c:p"])).map((c) => c.key), ["c:q"]);
});




test("agrupar: sin cartas no hay montones ni «Para todos»", () => {
  const g = C.agrupar([]);
  assert.deepEqual([g.total, g.nProyectos, g.proyectos, g.paraTodos], [0, 0, [], null]);
});

test("agrupar: a igual número de cartas, por nombre", () => {
  const b = { preguntas_chat: [chat("1", "zeta", [pregunta()]), chat("2", "alfa", [pregunta()])] };
  assert.deepEqual(C.agrupar(C.repartir(b)).proyectos.map((p) => p.scope), ["alfa", "zeta"]);
});


test("ningún color del mazo es morado, y la inicial se lee sobre su color", () => {
  const todos = [...Object.keys(C.COLORES), "uno-nuevo", "otro-mas", "marca", "x"].map((s) => C.colorProyecto(s));
  for (const c of todos) {
    for (const hex of [c.a, c.b, c.c]) {
      const h = C.matiz(hex);
      assert.ok(!(h >= 235 && h <= 320), `${hex} cae en el morado (${h}°)`);
      assert.ok(C.contraste(hex, "#050607") >= 4.5, `la inicial no se lee sobre ${hex}`);
    }
  }
  for (const [tipo, def] of Object.entries(C.TIPOS)) {
    const h = C.matiz(def.sello);
    assert.ok(!(h >= 235 && h <= 320), `${tipo}: ${def.sello} cae en el morado (${h}°)`);
  }
});

test("un proyecto sin color propio toma siempre el mismo", () => {
  assert.deepEqual(C.colorProyecto("un-proyecto"), C.colorProyecto("un-proyecto"));
});

// --- las respuestas de cada tipo -----------------------------------------------------------------------------------------
const rotulos = (c, paso) => C.respuestasDe(c, paso).map((r) => r.label);


test("Pregunta: la recomendada va primero y marcada, y «Otra…» al final", () => {
  const c = C.cartaDe("chat", chat("p", "x", [pregunta({ options: [op("A uno"), op("B dos (Recomendada)"), op("C tres")] })]));
  const r = C.respuestasDe(c);
  assert.deepEqual(r.map((x) => x.label), ["B dos", "A uno", "C tres", "Otra…"]);
  assert.equal(r[0].primaria, true);
  assert.equal(r[0].rec, true);
  assert.deepEqual(r.map((x) => x.i), [1, 0, 2, undefined]); // el índice original es lo que se manda al contestar
  assert.equal(r.filter((x) => x.primaria).length, 1);
});

test("Pregunta sin recomendada: ninguna es la principal (no hay pulso)", () => {
  const c = C.cartaDe("chat", chat("p", "x", [pregunta({ options: [op("Uno"), op("Dos"), op("Tres")] })]));
  assert.equal(C.respuestasDe(c).filter((x) => x.primaria).length, 0);
});

test("Sí / No: Sí, No y No importa; la recomendada es la principal", () => {
  const c = C.cartaDe("chat", chat("s", "x", [pregunta({ options: [op("No"), op("Sí (Recomendada)")] })]));
  const r = C.respuestasDe(c);
  assert.deepEqual(r.map((x) => [x.label, x.i, !!x.primaria]), [["Sí", 1, true], ["No", 0, false], ["No importa", undefined, false]]);
});

test("una petición de permiso se contesta Sí (esta vez), No o Sí (siempre)", () => {
  const permiso = pregunta({ header: "Permiso", permiso: { herramienta: "Bash", regla: "Bash(ls)" }, options: [op("Sí, esta vez"), op("Sí, siempre"), op("No")] });
  const r = C.respuestasDe(C.cartaDe("chat", chat("pm", "x", [permiso])));
  assert.deepEqual(r.map((x) => [x.label, x.i]), [["Sí", 0], ["No", 2], ["Sí, siempre", 1]]);
  assert.equal(r.some((x) => x.primaria), false); // un permiso no lo recomienda nadie: no hay pulso
});

test("un aviso informativo es una Demostración que se da por visto", () => {
  const c = C.cartaDe("chat", chat("av", "x", [pregunta({ informativo: true, options: [op("Entendido", "")] })]));
  assert.equal(c.tipo, "demostracion");
  assert.deepEqual(rotulos(c), ["Visto", "No me importa"]);
});

// --- lo que lleva la cara de la carta ---------------------------------------------------------------------------------------
test("la carta de una pregunta de conversación lleva título, texto, medio y cifras de su tarea", () => {
  const q = pregunta({ visual: { clase: "imagen", id: id32("c"), titulo: "Placa" } });
  const c = C.cartaDe("chat", chat("p", "proy-a", [q], { colgadas: [{ id: "T-1" }], colgadasTotal: 2, diasEsperando: 4, task: "PRA-9" }));
  assert.equal(c.titulo, "¿Qué precio?");
  assert.equal(c.texto, "Fija el precio y no se cambia sin avisar.");
  assert.deepEqual(c.medios, [{ clase: "imagen", id: id32("c"), titulo: "Placa", origen: null }]);
  assert.deepEqual(c.cifras, [{ k: "Esperando", v: "4 días" }, { k: "Desbloquea", v: "2 tareas" }]);
  assert.equal(c.sesion, "s-p");
  assert.deepEqual(c.detalle, ["Desbloquea: La página de portada.", "Si no contestas: Nada se rompe."]);
});

test("una carta sin cifras no las inventa", () => {
  assert.deepEqual(C.cartaDe("chat", chat("p", "x", [pregunta()])).cifras, []);
  assert.deepEqual(C.cartaDe("visual", { key: "v:1", id: id32("a"), scope: "x", titulo: "T" }).cifras, []);
});

test("solo se pinta un medio que existe en el almacén y de una clase que se sabe mostrar", () => {
  const q = pregunta({ visual: { clase: "imagen", id: "no-es-un-id" } });
  assert.deepEqual(C.cartaDe("chat", chat("p", "x", [q])).medios, []);
  const v = C.cartaDe("tarea", tarea("T-1", "x", ["A) a", "B) b"], { visuales: [{ clase: "pdf", id: id32("a") }, { clase: "html", id: id32("b"), titulo: "Maqueta" }] }));
  assert.deepEqual(v.medios.map((m) => m.clase), ["pdf", "html"]);
});

test("la carta de una tarea usa su enunciado de título, o el título de la tarea si es muy largo", () => {
  const corta = C.cartaDe("tarea", tarea("T-1", "x", ["A) a", "B) b"]));
  assert.equal(corta.titulo, "¿Qué dominio registramos?");
  assert.equal(corta.texto, "Elegir dominio");
  const larga = C.cartaDe("tarea", tarea("T-2", "x", ["A) a", "B) b"], { text: "x".repeat(200) }));
  assert.equal(larga.titulo, "Elegir dominio");
  assert.equal(larga.texto.length, 200);
  assert.equal(corta.tarea, "T-1");
});




test("la cara de la carta no lleva el id ", () => {
  const c = C.cartaDe("chat", chat("zz9", "x", [pregunta()]));
  assert.ok(!c.titulo.includes(c.id) && !c.texto.includes(c.id));
  assert.equal(c.id, "zz9");
});

test("el texto de la píldora de cada tipo se lee (AA, 4,5:1 como mínimo)", () => {
  for (const t of C.ORDEN) {
    const fondo = C.TIPOS[t].sello;
    assert.ok(C.contraste(fondo, C.tintaSobre(fondo)) >= 4.5, `${t}: ${C.contraste(fondo, C.tintaSobre(fondo))}`);
  }
});

test("lo que se manda al contestar es la etiqueta de la opción tal cual, sin «(Recomendada)» y sin tocar el resto", () => {
  const c = C.cartaDe("chat", chat("t", "x", [pregunta({ options: [op("A) Uno (Recomendada)"), op("1. Dos")] })]));
  assert.deepEqual(c.pasos[0].opciones.map((o) => o.texto), ["A) Uno", "1. Dos"]); // la Bandeja manda lo mismo
  assert.deepEqual(c.pasos[0].opciones.map((o) => o.label), ["Uno", "Dos"]); // lo que se ve, sin la letra
});

test("un aviso informativo con más preguntas detrás no es una Demostración", () => {
  const aviso = pregunta({ informativo: true, options: [op("Entendido", "")] });
  assert.equal(C.tipoDe("chat", chat("a", "x", [aviso])), "demostracion");
  assert.equal(C.tipoDe("chat", chat("b", "x", [aviso, pregunta()])), "pregunta");
});

test("la pregunta de un tope lleva de título la tarea: su texto es el mismo en todas", () => {
  const c = C.cartaDe("tarea", tarea("T-3", "x", ["Mira qué ha fallado", "Cancelar la tarea"], { text: "Claude ha intentado esta tarea 3 veces.", deTope: true }));
  assert.equal(c.titulo, "Elegir dominio");
  assert.equal(c.texto, "Claude ha intentado esta tarea 3 veces.");
});

test("la fila de cifras se rellena desde la tarea: VENCE, DESBLOQUEA y OBJETIVO", () => {
  const q = chat("p", "proy-a", [pregunta()], { task: "PRA-146", colgadas: [{ id: "A" }, { id: "B" }], colgadasTotal: 2 });
  const tareas = { "PRA-146": { due: "2026-12-04", goal: "g1" } };
  const metas = { g1: { title: "Primera pieza impresa", short: "Primera entrega" } };
  const [c] = C.repartir({ preguntas_chat: [q] }, null, (id) => tareas[id], (id) => metas[id]);
  assert.deepEqual(c.cifras, [{ k: "Vence", v: "4 dic" }, { k: "Desbloquea", v: "2 tareas" }, { k: "Objetivo", v: "Primera entrega" }]);
  // sin datos de la tarea, solo lo que la carta ya traía (y nada inventado)
  assert.deepEqual(C.repartir({ preguntas_chat: [q] })[0].cifras, [{ k: "Desbloquea", v: "2 tareas" }]);
  const sin = C.repartir({ preguntas_chat: [chat("s", "x", [pregunta()], { task: "T-9" })] }, null, () => ({}), () => null)[0];
  assert.deepEqual(sin.cifras, []);
});

test("una imagen por juzgar lleva la tarea de su conversación", () => {
  const c = C.cartaDe("visual", { key: "v:1", id: id32("a"), scope: "x", titulo: "T", task: "PRB-301" });
  assert.equal(c.tarea, "PRB-301");
});

// --- La carta «Resultado» (la entrega de un encargo, con estrellas) ---------------------------------------
const resultado = (id, extra = {}) => ({ key: `e:${id}@2026-12-07T11:00:00Z`, id, tarea: id, scope: "proy-a", title: "Demo del Mazo", resumen: "Se ve y se prueba", hecho: ["Carta con estrellas"], enlace: "https://demo.example.org/", visuales: [], cifras: [{ nombre: "tests", unidad: "tests", despues: 12 }], por: "cto", since: "2026-12-07T11:00:00Z", entrega: "2026-12-07T11:00:00Z", iteracion: 2, version: 3, ...extra });


// --- El editor del Mazo redacta, prioriza y avisa ---------------------------------------------------------------
const REDACCION = {
  titulo: "Reserva de prueba del salón", subtitulo: "¿Pago 3 € para ver si una reserva llega bien?",
  hicimos: "El formulario ya acepta reservas; falta probar una de verdad.", necesito: "Que autorices 3,50 € y que alguien reserve desde el móvil.",
  desbloquea: "Abrir las reservas a las visitas.", tema: "reservas", alias: ["Salón"], tipoRespuesta: "decidir",
  pasos: [{ pregunta: "¿Autorizas gastar 3,50 € en una reserva de prueba?", opciones: [{ label: "1 reserva, 3,50 € (Recomendada)", efecto: "Basta para ver si llega el correo." }, { label: "Ahora no", efecto: "Nada se rompe." }] }],
  ficha: ["PRA-12", "§2 del plan"], enlace: "https://demo.example.org/reserva",
};
const conRedaccion = (extra = {}, red = {}) => chat("r", "proy-a", [pregunta({ question: "Equipo: pasar al paso 2", options: [op("A) Sí, 1 reserva (Recomendada)", "x"), op("B) No ahora", "y")] })], { redaccion: { ...REDACCION, ...red }, prioridad: { nivel: 1, puntos: 90, motivos: ["bloquea una tarea", "vence mañana"] }, ...extra });

test("una carta con redacción usa su título y subtítulo y lleva Hicimos/Necesito/Desbloquea", () => {
  for (const [fuente, it] of [["chat", conRedaccion()], ["tarea", tarea("PRA-1", "x", ["A) Sí", "B) No"], { redaccion: { ...REDACCION, pasos: [{ pregunta: "¿Sí?", opciones: [{ label: "Sí", efecto: "e1" }, { label: "No", efecto: "e2" }] }] } })]]) {
    const c = C.cartaDe(fuente, it);
    assert.equal(c.titulo, "Reserva de prueba del salón", fuente);
    assert.equal(c.texto, REDACCION.subtitulo, fuente);
    assert.deepEqual(c.detalle, [`Hicimos: ${REDACCION.hicimos}`, `Necesito: ${REDACCION.necesito}`, `Desbloquea: ${REDACCION.desbloquea}`], fuente);
    assert.equal(c.enlace, "https://demo.example.org/reserva", fuente);
    assert.deepEqual(c.ficha, ["PRA-12", "§2 del plan"], fuente);
    assert.equal(c.tema, "reservas", fuente);
    assert.ok(!c.cifras.some((x) => x.k === "Tema"), fuente); // el tema es un campo de la carta, no una cifra que `cifrasConTarea` pueda cortar
  }
  // los campos vacíos no se pintan, y el detalle original (desbloquea/si_no) no se repite
  const c = C.cartaDe("chat", conRedaccion({}, { hicimos: "", desbloquea: "" }));
  assert.deepEqual(c.detalle, [`Necesito: ${REDACCION.necesito}`]);
  assert.equal(C.cartaDe("chat", conRedaccion({}, { enlace: null, ficha: undefined })).enlace, null);
  assert.deepEqual(C.cartaDe("chat", conRedaccion({}, { ficha: undefined })).ficha, []);
});

test("una carta de sistema (permiso, bloqueo, aviso) conserva su texto íntegro aunque lleve redacción", () => {
  const permiso = pregunta({ header: "Permiso", question: "¿Dejas que ejecute `git push origin main` en el repo de la landing para publicar el cambio de la portada?", permiso: { herramienta: "Bash", regla: "Bash(git push:*)" }, options: [op("Sí, esta vez"), op("Sí, siempre"), op("No")] });
  const sin = C.cartaDe("chat", chat("pm", "x", [permiso]));
  const redaccion = { titulo: "Permiso", subtitulo: "¿Dejas que ejecute `git push origin main` en el repo de la…", hicimos: "", necesito: "Decidir si lo permites", desbloquea: "", tema: "sistema", fija: true, alias: [], tipoRespuesta: "decidir", pasos: [], ficha: [], enlace: null };
  const con = C.cartaDe("chat", chat("pm", "x", [permiso], { redaccion, prioridad: { nivel: 1, puntos: 60, motivos: ["bloquea trabajo"] } }));
  assert.equal(con.titulo, sin.titulo);
  assert.equal(con.texto, sin.texto);
  assert.deepEqual(con.detalle, sin.detalle);
  assert.deepEqual(con.detalle, ["Desbloquea: La página de portada.", "Si no contestas: Nada se rompe."]);
  assert.deepEqual(con.pasos, sin.pasos);
  assert.equal(con.tema, "sistema");
  assert.equal(con.prioridad, 1);
  assert.equal(con.enlace, null);
  assert.deepEqual(con.ficha, []);
  // el tema «sistema» solo no basta: una redacción del modelo (sin `fija`) con ese tema sí sustituye la carta
  const delModelo = C.cartaDe("chat", chat("pm", "x", [permiso], { redaccion: { ...redaccion, fija: undefined, titulo: "Orden de Git", subtitulo: "¿Dejas publicar?" } }));
  assert.equal(delModelo.titulo, "Orden de Git");
  assert.equal(delModelo.texto, "¿Dejas publicar?");
});

test("el tema de la redacción sobrevive a las cifras de la tarea (Vence, Desbloquea, Objetivo)", () => {
  const b = { preguntas_chat: [conRedaccion({ task: "PRA-146", colgadas: [{ id: "A" }, { id: "B" }], colgadasTotal: 2, diasEsperando: 5 })] };
  const [c] = C.repartir(b, null, () => ({ due: "2026-12-04", goal: "g1" }), () => ({ short: "Primera entrega" }));
  assert.deepEqual(c.cifras.map((x) => x.k), ["Vence", "Desbloquea", "Objetivo"]);
  assert.equal(c.tema, "reservas");
});

test("los pasos y las opciones toman el texto de la redacción cuando coinciden en número (y no cuando no)", () => {
  const c = C.cartaDe("chat", conRedaccion());
  assert.equal(c.pasos[0].pregunta, "¿Autorizas gastar 3,50 € en una reserva de prueba?");
  assert.deepEqual(c.pasos[0].opciones.map((o) => [o.label, o.efecto]), [["1 reserva, 3,50 €", "Basta para ver si llega el correo."], ["Ahora no", "Nada se rompe."]]);
  // «(Recomendada)» no se enseña en el texto: la carta lo marca con su etiqueta
  assert.deepEqual(c.pasos[0].opciones.map((o) => o.rec), [true, false]);
  // distinto número de opciones: se queda lo original
  const menos = C.cartaDe("chat", conRedaccion({}, { pasos: [{ pregunta: "¿?", opciones: [{ label: "Solo una", efecto: "z" }] }] }));
  assert.equal(menos.pasos[0].pregunta, "Equipo: pasar al paso 2");
  assert.deepEqual(menos.pasos[0].opciones.map((o) => o.label), ["Sí, 1 reserva", "No ahora"]);
  // distinto número de pasos: se queda lo original
  const mas = C.cartaDe("chat", conRedaccion({}, { pasos: [...REDACCION.pasos, ...REDACCION.pasos] }));
  assert.equal(mas.pasos[0].pregunta, "Equipo: pasar al paso 2");
  // el título y el subtítulo sí se usan aunque los pasos no coincidan
  assert.equal(mas.titulo, "Reserva de prueba del salón");
});

test("si el modelo reordena las opciones (la recomendada cambia de sitio o hay dos), el paso se queda como estaba", () => {
  const ops = (...labels) => [{ pregunta: "¿Nueva?", opciones: labels.map((label) => ({ label, efecto: "nuevo" })) }];
  const original = (it) => it.pasos[0].opciones.map((o) => o.label);
  // la recomendada original es la primera
  const reordenada = C.cartaDe("chat", conRedaccion({}, { pasos: ops("No ahora", "Uno (Recomendada)") }));
  assert.equal(reordenada.pasos[0].pregunta, "Equipo: pasar al paso 2");
  assert.deepEqual(original(reordenada), ["Sí, 1 reserva", "No ahora"]);
  assert.deepEqual(reordenada.pasos[0].opciones.map((o) => o.rec), [true, false]);
  const dos = C.cartaDe("chat", conRedaccion({}, { pasos: ops("Uno (Recomendada)", "Dos (Recomendada)") }));
  assert.deepEqual(original(dos), ["Sí, 1 reserva", "No ahora"]);
  // la redacción no marca ninguna y el original sí: tampoco coincide
  assert.deepEqual(original(C.cartaDe("chat", conRedaccion({}, { pasos: ops("Uno", "Dos") }))), ["Sí, 1 reserva", "No ahora"]);
  // el original no tiene recomendada y la redacción inventa una
  const sinRec = C.cartaDe("chat", chat("s", "x", [pregunta({ options: [op("A) Sí", "x"), op("B) No", "y")] })], { redaccion: { ...REDACCION, pasos: ops("Sí", "No (Recomendada)") } }));
  assert.deepEqual(original(sinRec), ["Sí", "No"]);
  // y el título y el subtítulo se usan igual
  assert.equal(reordenada.titulo, "Reserva de prueba del salón");
  // dos pasos: solo se queda sin reescribir el que no cuadra
  const dosPasos = C.cartaDe("chat", chat("d", "x", [pregunta({ question: "P1", options: [op("A) Sí (Recomendada)"), op("B) No")] }), pregunta({ question: "P2", options: [op("C) Uno"), op("D) Dos")] })], { redaccion: { ...REDACCION, pasos: [{ pregunta: "N1", opciones: [{ label: "No", efecto: "e" }, { label: "Sí (Recomendada)", efecto: "e" }] }, { pregunta: "N2", opciones: [{ label: "Uno bis", efecto: "e" }, { label: "Dos bis", efecto: "e" }] }] } }));
  assert.deepEqual(dosPasos.pasos.map((p) => p.pregunta), ["P1", "N2"]);
});

test("el texto que se envía al contestar no cambia con la redacción", () => {
  const c = C.cartaDe("chat", conRedaccion());
  assert.deepEqual(c.pasos[0].opciones.map((o) => o.texto), ["A) Sí, 1 reserva", "B) No ahora"]);
  const t = C.cartaDe("tarea", tarea("PRA-1", "x", ["A) Sí", "B) No"], { redaccion: { ...REDACCION, pasos: [{ pregunta: "¿?", opciones: [{ label: "Vale", efecto: "a" }, { label: "Nope", efecto: "b" }] }] } }));
  assert.deepEqual(t.pasos[0].opciones.map((o) => [o.label, o.texto]), [["Vale", "A) Sí"], ["Nope", "B) No"]]);
});

test("repartir ordena por prioridad y luego por antigüedad", () => {
  const b = {
    preguntas_chat: [
      chat("vieja", "x", [pregunta()], { since: "2026-12-01T08:00:00Z" }),
      chat("urgente", "x", [pregunta()], { since: "2026-12-03T08:00:00Z", prioridad: { nivel: 1, puntos: 90, motivos: ["vence"] } }),
      chat("media", "x", [pregunta()], { since: "2026-12-02T08:00:00Z", prioridad: { nivel: 2, puntos: 50, motivos: [] } }),
      chat("urgente2", "x", [pregunta()], { since: "2026-12-02T08:00:00Z", prioridad: { nivel: 1, puntos: 80, motivos: [] } }),
    ],
  };
  const cartas = C.repartir(b);
  assert.deepEqual(cartas.map((c) => c.id), ["urgente2", "urgente", "media", "vieja"]);
  assert.deepEqual(cartas.map((c) => c.prioridad), [1, 1, 2, 3]);
  assert.deepEqual(cartas[0].motivos, []);
  assert.deepEqual(cartas[1].motivos, ["vence"]);
});

test("en el Feed, lo más nuevo arriba, sea cual sea su prioridad; sin fecha, al final", () => {
  const con = (id, since, nivel) => chat(id, "x", [pregunta()], { since, prioridad: { nivel, puntos: 1, motivos: [] } });
  const cartas = C.repartir({ preguntas_chat: [con("vieja", "2026-12-01T08:00:00Z", 1), con("nueva", "2026-12-03T08:00:00Z", 3), con("sin", "", 1), con("media", "2026-12-02T10:00:00+01:00", 2)] });
  assert.deepEqual(C.loNuevoArriba(cartas).map((c) => c.id), ["nueva", "media", "vieja", "sin"]);
  const tanda = C.repartir({ preguntas_chat: [1, 2, 3].map((n) => con(`p${n}`, `2026-12-03T08:00:00.00${n}Z`, 3)) });
  assert.deepEqual(C.loNuevoArriba(tanda).map((c) => c.id), ["p1", "p2", "p3"]); // las de una misma tanda, en su orden
  // Lo que tiene parado un proyecto va delante aunque sea más viejo, también cada pregunta de su consulta.
  const parte = { id: "parte", since: "2026-12-05T08:00:00Z", key: "c:m~1", parte: { madre: { key: "c:m" } } };
  const orden = C.loNuevoArriba([...cartas.map((c) => ({ ...c, key: c.id })), parte], ["vieja", "c:m"]);
  assert.deepEqual(orden.slice(0, 2).map((c) => [c.id, c.para]), [["parte", true], ["vieja", true]]);
  assert.ok(orden.slice(2).every((c) => !c.para));
});

test("un aviso del editor es una Demostración", () => {
  const aviso = { key: "e:2026-12-08", id: "e:2026-12-08", scope: "*", titulo: "Decidido sin ti", texto: "Se eligió la opción recomendada en 2 cartas.", since: "2026-12-08T00:00:00Z", fuente: "aviso" };
  assert.equal(C.tipoDe("aviso", aviso), "demostracion");
  const [c] = C.repartir({ avisos_editor: [aviso] });
  assert.equal(c.fuente, "aviso");
  assert.equal(c.tipo, "demostracion");
  assert.equal(c.scope, "*");
  assert.equal(c.titulo, "Decidido sin ti");
  assert.equal(c.texto, aviso.texto);
  assert.deepEqual([c.detalle, c.medios, c.pasos, c.cifras, c.sesion, c.tarea], [[], [], [], [], null, null]);
  assert.deepEqual(C.respuestasDe(c).map((r) => r.label), ["Visto", "No me importa"]);
});

test("sin redacción la carta es la de siempre", () => {
  const c = C.cartaDe("chat", chat("n", "x", [pregunta()]));
  assert.equal(c.titulo, "¿Qué precio?");
  assert.equal(c.prioridad, 3);
  assert.deepEqual(c.motivos, []);
  assert.equal(c.enlace, null);
  assert.deepEqual(c.ficha, []);
  assert.equal(c.editor, null);
  assert.equal(c.tema, "");
  assert.deepEqual(c.detalle, ["Desbloquea: La página de portada.", "Si no contestas: Nada se rompe."]);
  assert.ok(!c.cifras.some((x) => x.k === "Tema"));
  const sinNivel = C.cartaDe("chat", chat("m", "x", [pregunta()], { redaccion: null, prioridad: {}, editor: "sin_editor" }));
  assert.equal(sinNivel.prioridad, 3);
  assert.equal(sinNivel.editor, "sin_editor");
  // una redacción sin título tampoco cambia nada
  assert.equal(C.cartaDe("chat", chat("o", "x", [pregunta()], { redaccion: { subtitulo: "x" } })).titulo, "¿Qué precio?");
});

// --- Orden por prioridad, «Top 5 de hoy» y los gestos de la carta ---------------------------------------------------
const conPrio = (it, nivel) => ({ ...it, prioridad: { nivel, puntos: 60, motivos: ["bloquea 3 tareas"] } });
const rec = (label) => `${label} (Recomendada)`;

test("agrupar: primero el proyecto con la carta más prioritaria, aunque tenga menos cartas", () => {
  const b = { preguntas: [
    conPrio(tarea("A-1", "grande", ["A) 1", "B) 2"]), 3), conPrio(tarea("A-2", "grande", ["A) 1", "B) 2"]), 3), conPrio(tarea("A-3", "grande", ["A) 1", "B) 2"]), 3),
    conPrio(tarea("B-1", "pequeno", ["A) 1", "B) 2"]), 1),
  ] };
  const g = C.agrupar(C.repartir(b));
  assert.deepEqual(g.proyectos.map((p) => [p.scope, p.prioridad]), [["pequeno", 1], ["grande", 3]]);
});

test("top: las 5 de más impacto de todos los proyectos, P1 antes que P3 y, a igual prioridad, la que más lleva esperando", () => {
  const items = [];
  for (let i = 1; i <= 4; i++) items.push(conPrio(tarea(`F-${i}`, "proy-a", ["A) 1", "B) 2"], { since: `2026-12-0${i}T09:00:00Z` }), 3));
  items.push(conPrio(tarea("N-1", "proy-b", ["A) 1", "B) 2"], { since: "2026-12-08T09:00:00Z" }), 1));
  items.push(conPrio(tarea("N-2", "proy-b", ["A) 1", "B) 2"], { since: "2026-12-07T09:00:00Z" }), 2));
  const top = C.top(C.repartir({ preguntas: items }));
  assert.equal(C.TOP_N, 5);
  assert.deepEqual(top.map((c) => c.id), ["N-1", "N-2", "F-1", "F-2", "F-3"]);
  assert.equal(C.top(C.repartir({ preguntas: items }), 2).length, 2);
  assert.deepEqual(C.top([]), []);
});

test("montón: un canto por cada carta que sigue a la de arriba, como mucho 5, y ninguno con una sola", () => {
  assert.deepEqual([0, 1, 2, 3, 6, 7, 40].map(C.cantos), [0, 0, 1, 2, 5, 5, 5]);
  assert.equal(C.cantos(undefined), 0);
});

test("montón: «Qué incluye» del Top 5 cuenta las cartas por proyecto en el orden en que aparecen", () => {
  const items = [conPrio(tarea("N-1", "proy-b", ["A) 1", "B) 2"]), 1), conPrio(tarea("F-1", "proy-a", ["A) 1", "B) 2"]), 2), conPrio(tarea("N-2", "proy-b", ["A) 1", "B) 2"]), 2)];
  const top = C.top(C.repartir({ preguntas: items }));
  assert.deepEqual(C.proyectosDe(top), [{ scope: "proy-b", n: 2 }, { scope: "proy-a", n: 1 }]);
  assert.deepEqual(C.proyectosDe([]), []);
});

test("deslizar a la derecha elige la recomendada de una pregunta o de un Sí / No de un solo paso", () => {
  const c = C.repartir({ preguntas_chat: [chat("1", "x", [pregunta({ options: [op("Piper"), op(rec("Gemini"))] })])] })[0];
  const g = C.gestoDerecha(c);
  assert.equal(g.r.label, "Gemini");
  assert.equal(g.motivo, "");
  const sino = C.repartir({ preguntas_chat: [chat("2", "x", [pregunta({ options: [op("Sí"), op(rec("No"))] })])] })[0];
  assert.equal(C.gestoDerecha(sino).r.id, "no");
});

test("sin recomendada, con varias preguntas o varias marcas, deslizar no elige: se contesta tocando", () => {
  const sin = C.repartir({ preguntas_chat: [chat("1", "x", [pregunta({ options: [op("Piper"), op("Gemini")] })])] })[0];
  assert.equal(C.gestoDerecha(sin).r, null);
  assert.match(C.gestoDerecha(sin).motivo, /recomendada/);
  const dos = C.repartir({ preguntas_chat: [chat("2", "x", [pregunta({ options: [op(rec("A")), op("B")] }), pregunta({ options: [op(rec("C")), op("D")] })])] })[0];
  assert.equal(C.gestoDerecha(dos).r, null);
  const multi = C.repartir({ preguntas_chat: [chat("3", "x", [pregunta({ multiSelect: true, options: [op(rec("A")), op("B")] })])] })[0];
  assert.equal(C.gestoDerecha(multi).r, null);
});

test("lo legal, lo irreversible, el dinero, los permisos y lo que el editor deja «esperar» solo se contestan tocando", () => {
  const pregunta1 = (extra, opts) => C.repartir({ preguntas_chat: [chat("1", "x", [pregunta({ options: [op(rec("Sí")), op("No")], ...(opts || {}) })], extra)] })[0];
  for (const tipo of ["legal", "irreversible"]) {
    const c = pregunta1({}, { por_que: { tipo, texto: "x" } });
    assert.equal(C.gestoDerecha(c).r, null, tipo);
    assert.ok(C.gestoDerecha(c).motivo);
  }
  assert.equal(C.gestoDerecha(pregunta1({ vence: { at: null, alVencer: "esperar" } })).r, null);
  assert.notEqual(C.pideTocar(pregunta1({ vence: { at: null, alVencer: "esperar" } })), "");
  const dinero = C.repartir({ preguntas_chat: [chat("2", "x", [pregunta({ question: "¿Pagamos 40 € al año por el dominio?", options: [op(rec("Sí")), op("No")] })])] })[0];
  assert.equal(C.gestoDerecha(dinero).r, null);
  assert.equal(C.pideTocar(dinero), "mueve dinero");
  const permiso = C.repartir({ preguntas_chat: [chat("3", "x", [pregunta({ header: "Permiso", permiso: { herramienta: "Bash", regla: "Bash(ls)" }, options: [op("Sí, esta vez"), op("Sí, siempre"), op("No")] })])] })[0];
  assert.equal(C.gestoDerecha(permiso).r, null);
  // una pregunta normal no pide tocar
  assert.equal(C.pideTocar(pregunta1({})), "");
});


test("«Visto» se valora como un resultado: deslizar a la derecha no lo cierra", () => {
  const c = C.cartaDe("visual", { key: "v:1", id: "a".repeat(32), scope: "x" });
  assert.equal(c.tipo, "demostracion");
  const g = C.gestoDerecha(c);
  assert.equal(g.r, null);
  assert.match(g.motivo, /valoración/);
});

test("una carta sin clasificar con texto legal, irreversible o de dinero (dólares, comprar, firmar…) solo se contesta tocando", () => {
  const crudo = (question) => C.repartir({ preguntas_chat: [chat("1", "x", [pregunta({ question, options: [op(rec("Sí")), op("No")] })])] })[0];
  for (const q of ["¿Firmamos el contrato con el estudio?", "¿Compramos el dominio?", "¿Pagamos 40 USD al mes?", "¿Borramos la base de datos de pruebas?", "¿Presentamos el modelo en Hacienda?"]) {
    assert.equal(C.gestoDerecha(crudo(q)).r, null, q);
  }
  assert.ok(C.gestoDerecha(crudo("¿Usamos Piper o Gemini?")).r);
  const flag = C.repartir({ preguntas_chat: [chat("2", "x", [pregunta({ options: [op(rec("Sí")), op("No")] })], { legal: true })] })[0];
  assert.equal(C.pideTocar(flag), "es legal");
});

// --- El feed: cada carta pendiente es un post ---------------------------------------------------------------------
const IMG = "a".repeat(32), VID = "b".repeat(32);
test("el post enseña primero las imágenes de las opciones, con la letra de su botón, y luego los medios de la carta", () => {
  const conMedios = { medios: [{ clase: "video", id: VID }], pasos: [] };
  assert.deepEqual(C.mediosDePost(conMedios).map((m) => m.clase), ["video"]);
  const conImagenEnOpcion = { medios: [], pasos: [{ opciones: [{ label: "A", imagen: null }, { label: "B", imagen: IMG }, { label: "C", imagen: VID, rec: true }] }] };
  assert.deepEqual(C.mediosDePost(conImagenEnOpcion).map((m) => [m.clase, m.id, m.opcion]), [["imagen", VID, "A · C"], ["imagen", IMG, "C · B"]]);
  const conLosDos = { ...conImagenEnOpcion, medios: [{ clase: "pdf", id: "c".repeat(32) }] };
  assert.deepEqual(C.mediosDePost(conLosDos).map((m) => m.clase), ["imagen", "imagen", "pdf"]);
  assert.deepEqual(C.mediosDePost({ medios: [], pasos: [{ opciones: [{ label: "A", imagen: "no-es-un-id" }] }] }), []);
  assert.deepEqual(C.mediosDePost({ medios: [], pasos: [] }), []);
  assert.deepEqual(C.mediosDePost(null), []);
});


test("la pregunta redactada se enseña junto a las opciones, y no si repite el título o el texto", () => {
  const c = (o) => ({ titulo: "Envío de prueba", texto: "Medir el plazo", pasos: [{ pregunta: "¿Autorizas 5 €?" }], dato: { redaccion: { titulo: "x" } }, ...o });
  assert.equal(C.preguntaDePost(c()), "¿Autorizas 5 €?");
  assert.equal(C.preguntaDePost(c({ titulo: "Autorizas 5 €" })), "");
  assert.equal(C.preguntaDePost(c({ dato: {} })), ""); // sin redacción la pregunta ya es el título
  assert.equal(C.preguntaDePost(c({ dato: { redaccion: { fija: true } } })), "");
  assert.equal(C.preguntaDePost(c({ pasos: [{ pregunta: "¿A?" }, { pregunta: "¿B?" }] })), "");
  assert.equal(C.preguntaDePost(null), "");
});

test("una «Acción en tu PC» es un tipo propio: sus pasos aparte, Hecho y Ahora no, y nunca se elige deslizando", () => {
  const q = { question: "Publica el plugin · Cómo: 1) Abre la web. 2) git push", bloqueoPc: true, por_que: { tipo: "pc", texto: "No puedo entrar." }, options: [{ label: "Hecho" }, { label: "Ahora no" }] };
  const c = C.cartaDe("chat", { key: "c:1", scope: "demo", questions: [q] });
  assert.equal(c.tipo, "accion");
  assert.equal(c.titulo, "Publica el plugin");
  assert.equal(c.texto, "");
  assert.deepEqual(c.manual, [{ texto: "Abre la web.", comando: "" }, { texto: "", comando: "git push" }]);
  assert.ok(c.detalle.includes("Por qué: No puedo entrar."));
  assert.deepEqual(C.respuestasDe(c, 0).map((r) => [r.label, r.i, r.primaria]), [["Hecho", 0, true], ["Ahora no", 1, false]]);
  assert.equal(C.gestoDerecha(c).r, null);
  assert.equal(C.cartaDe("chat", { key: "c:2", scope: "demo", questions: [{ ...q, bloqueoPc: undefined }] }).tipo, "pregunta");
});

test("el título del post es la decisión y el nombre de la cosa va aparte", () => {
  const c = { titulo: "Envío de prueba", texto: "Medir", tipo: "pregunta", pasos: [{ pregunta: "¿Autorizas 5 €?" }], dato: { redaccion: { titulo: "x" } } };
  assert.deepEqual(C.tituloDePost(c), { titulo: "¿Autorizas 5 €?", nombre: "Envío de prueba" });
  assert.deepEqual(C.tituloDePost({ ...c, dato: {} }), { titulo: "Envío de prueba", nombre: "" });
});

test("dos opciones cortas van en dos columnas; una larga, tres opciones o varias a la vez, en filas", () => {
  const c = (labels, multi) => ({ tipo: "pregunta", pasos: [{ multi: !!multi, opciones: labels.map((label) => ({ label })) }] });
  assert.equal(C.enDosColumnas(c(["Cancelar las dos", "Mantenerlas"])), true);
  assert.equal(C.enDosColumnas(c(["Cancelar las dos", "Mantenerlas por si vuelve"])), false);
  assert.equal(C.enDosColumnas(c(["A", "B", "C"])), false);
  assert.equal(C.enDosColumnas(c(["A", "B"], true)), false);
  assert.equal(C.enDosColumnas(null), false);
});

test("la imagen va en pequeño si acompaña a una decisión, y grande si hay que juzgarla", () => {
  const img = [{ clase: "imagen", id: IMG }], c = (tipo, imagen) => ({ tipo, pasos: [{ opciones: [{ label: "A", imagen }] }] });
  assert.equal(C.conMiniatura(c("pregunta", null), img), true);
  assert.equal(C.conMiniatura(c("pregunta", IMG), img), false);
  assert.equal(C.conMiniatura(c("demostracion", null), img), false);
  assert.equal(C.conMiniatura(c("pregunta", null), [...img, ...img]), false);
});

// --- una pregunta por publicación -------------------------------------------------------------------------------------------
const consulta = (extra = {}) => chat("t1", "x", [pregunta({ question: "¿Qué precio?" }), pregunta({ question: "¿Lo publicamos?", options: [op("Sí"), op("No")], por_que: { tipo: "legal", texto: "Sale con tu nombre." } }), pregunta({ question: "¿Qué color?", header: "Color", options: [op("Azul"), op("Verde")] })], { regla: [false, false, true], ...extra });
const separadas = (it, ocultas, parciales) => C.separarPreguntas(C.repartir({ preguntas_chat: [it], parciales }), ocultas);

test("una consulta con tres preguntas son tres cartas, cada una con lo suyo", () => {
  const cs = separadas(consulta({ objetivos: { proyectos: [] } }));
  assert.deepEqual(cs.map((c) => [c.key, c.titulo, c.tipo, c.pasos.length]), [["c:t1~0", "¿Qué precio?", "pregunta", 1], ["c:t1~1", "¿Lo publicamos?", "sino", 1], ["c:t1~2", "¿Qué color?", "pregunta", 1]]);
  assert.equal(cs[1].texto, "Sale con tu nombre.");
  assert.equal(C.pideTocar(cs[1]), "es legal");
  assert.notEqual(C.pideTocar(cs[2]), "es legal"); // lo legal de una no frena a las demás
  assert.deepEqual(cs.map((c) => C.admiteRegla(c)), [false, false, true]);
  assert.deepEqual(cs.map((c) => !!c.metas), [true, false, false]); // la foto de los objetivos, una vez
  assert.equal(cs[2].parte.madre.key, "c:t1");
});

test("lo ya contestado de una consulta no sale, y una pregunta sola sigue igual", () => {
  const hecha = consulta(), guardado = { t1: { 0: { header: "Precio", elegidas: ["9 €"], otra: "", nota: "" } } };
  assert.deepEqual(separadas(hecha, null, guardado).map((c) => c.key), ["c:t1~1", "c:t1~2"]);
  assert.deepEqual(separadas(hecha, new Set(["c:t1~1"]), guardado).map((c) => c.key), ["c:t1~2"]);
  // todas guardadas y sigue esperando (el mensaje no salió): vuelven, no se quedan escondidas
  const todas = { t1: Object.fromEntries([0, 1, 2].map((k) => [k, guardado.t1[0]])) };
  assert.equal(separadas(hecha, null, todas).length, 3);
  const sola = separadas(chat("t2", "x", [pregunta()]));
  assert.deepEqual([sola[0].key, sola[0].parte], ["c:t2", undefined]);
});

test("cuentan como decisión las imágenes por juzgar, no los avisos para leer", () => {
  const informativo = { tipo: "demostracion", fuente: "chat", pasos: [{ informativo: true }] };
  const aviso = { tipo: "demostracion", fuente: "aviso", pasos: [] };
  const imagen = { tipo: "demostracion", fuente: "visual", pasos: [] };
  assert.equal(C.decisiones([informativo, aviso, imagen, { tipo: "pregunta", pasos: [{}] }, { tipo: "al-renovar" }, { tipo: "cumplido" }]), 2);
});
