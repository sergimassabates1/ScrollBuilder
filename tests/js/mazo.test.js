"use strict";
// Los plazos son de calendario en Madrid: las horas de estas pruebas, también.
process.env.TZ = "Europe/Madrid";
// La lógica del mazo: src/bandeja/mazo_web/mazo-puro.js. `node --test tests/js`.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const M = require(path.join(__dirname, "../../src/bandeja/mazo_web/mazo-puro.js"));

const AHORA = Date.parse("2026-11-30T12:00:00Z");

test("el mazo reúne preguntas, conversaciones e imágenes y filtra por empresa", () => {
  const b = {
    preguntas: [{ key: "t:T-1@x", scope: "a", since: "2026-11-29T09:00:00Z" }],
    preguntas_chat: [{ key: "c:1", scope: "b", since: "2026-11-29T10:00:00Z", conImagen: true, diasEsperando: 1 }],
    visuales_por_juzgar: [{ key: "v:1", scope: "a", since: "2026-11-30T09:00:00Z" }],
  };
  assert.deepEqual(M.tarjetas(b, "").map((t) => [t.tipo, t.key]), [["pregunta", "t:T-1@x"], ["chat", "c:1"], ["imagen", "v:1"]]);
  assert.deepEqual(M.tarjetas(b, "a").map((t) => t.tipo), ["pregunta", "imagen"]);
  assert.deepEqual(M.tarjetas(null, ""), []);
});

test("lo urgente primero, luego lo que frena al equipo y luego la más antigua", () => {
  const t = (key, extra) => ({ key, tipo: "pregunta", since: "2026-11-29T00:00:00Z", due: null, concepto: false, dias: 0, ...extra });
  const lista = [
    t("nueva", { since: "2026-11-30T10:00:00Z" }),
    t("vieja", { since: "2026-11-20T10:00:00Z" }),
    t("concepto", { concepto: true, since: "2026-11-30T11:00:00Z" }),
    t("plazo", { due: "2026-12-01", since: "2026-11-30T11:30:00Z" }),
    t("vencida", { due: "2026-11-25", since: "2026-11-30T11:40:00Z" }),
    t("lejana", { due: "2026-12-20" }),
    t("larga", { dias: 5, since: "2026-11-25T00:00:00Z" }),
  ];
  assert.deepEqual(M.ordenar(lista, AHORA).map((x) => x.key), ["vencida", "plazo", "larga", "concepto", "lejana", "vieja", "nueva"]);
});

test("el orden es estable con las mismas fechas", () => {
  const t = (key) => ({ key, since: "2026-11-29T00:00:00Z", due: null, concepto: false, dias: 0 });
  assert.deepEqual(M.ordenar([t("b"), t("a")], AHORA).map((x) => x.key), ["a", "b"]);
});

test("el arrastre a la derecha acepta, a la izquierda descarta y hacia arriba aplaza", () => {
  assert.equal(M.soltar(120, 5, 0, 0), "aceptar");
  assert.equal(M.soltar(-120, -5, 0, 0), "descartar");
  assert.equal(M.soltar(10, -100, 0, 0), "mastarde");
  assert.equal(M.soltar(40, 0, 0, 0), null); // corto: vuelve a su sitio
  assert.equal(M.soltar(0, 0, 0, 0), null);
});

test("hacia arriba solo si el gesto es más vertical que horizontal", () => {
  assert.equal(M.direccion(100, -90).accion, "aceptar");
  assert.equal(M.direccion(20, -90).accion, "mastarde");
  // Abajo solo cuenta en el móvil (abre «Opciones»); en el PC no es un gesto.
  assert.notEqual(M.direccion(10, 100).accion, "opciones");
  assert.equal(M.direccion(10, 100, true).accion, "opciones");
  assert.equal(M.direccion(100, 90, true).accion, "aceptar"); // más horizontal que vertical: no es abajo
  assert.equal(M.soltar(0, 100, 0, 0, true), "opciones");
  assert.equal(M.soltar(0, 100, 0, 0), null);
});

test("un gesto rápido decide aunque sea corto, pero solo en su dirección", () => {
  assert.equal(M.soltar(50, 0, 0.9, 0), "aceptar");
  assert.equal(M.soltar(-50, 0, 0.9, 0), null); // va a la izquierda pero la velocidad dice derecha
  assert.equal(M.soltar(0, -40, 0, -0.9), "mastarde");
});

test("el sello gana opacidad con el arrastre y llega a 1 en el umbral", () => {
  assert.equal(M.direccion(M.UMBRAL_X / 2, 0).p, 0.5);
  assert.equal(M.direccion(M.UMBRAL_X * 3, 0).p, 1);
  assert.equal(M.direccion(1, 1).accion, null);
});

test("más tarde: en 1 h, esta tarde y mañana a las 9", () => {
  const h = (iso) => M.horasMasTarde(new Date(iso).getTime());
  const a = h("2026-11-30T09:00:00");
  assert.deepEqual(a.map((x) => x.id), ["1h", "tarde", "manana"]);
  assert.equal(a[1].hasta.getHours(), 17);
  assert.equal(a[2].hasta.getDate(), 1);
  assert.equal(a[2].hasta.getHours(), 9);
  const noche = h("2026-11-30T16:40:00"); // faltan menos de 45 min para las 17:00: no se ofrece
  assert.deepEqual(noche.map((x) => x.id), ["1h", "manana"]);
  assert.deepEqual(h("2026-11-30T18:00:00").map((x) => x.id), ["1h", "manana"]);
});

test("el botón dice cuántas se eligieron y avanza entre preguntas", () => {
  assert.equal(M.etiquetaConfirmar(2, true, true), "Confirmar 2 elegidas");
  assert.equal(M.etiquetaConfirmar(1, true, true), "Confirmar 1 elegida");
  assert.equal(M.etiquetaConfirmar(1, false, true), "Confirmar");
  assert.equal(M.etiquetaConfirmar(1, false, false), "Siguiente");
});

test("el zoom se enseña como 2,4×", () => {
  assert.equal(M.fmtZoom(2.4), "2,4×");
  assert.equal(M.fmtZoom(1), "1,0×");
  assert.equal(M.fmtZoom(2.449), "2,4×");
});

test("el zoom no pasa de 6× ni baja de 1× y la imagen no se sale del visor", () => {
  const e = { z: 1, x: 0, y: 0 };
  const dim = [400, 300, 400, 300];
  assert.equal(M.zoomEn(e, 100, 0, 0, ...dim).z, 6);
  assert.deepEqual(M.zoomEn(e, 0.1, 0, 0, ...dim), { z: 1, x: 0, y: 0 });
  const z2 = M.zoomEn(e, 2, 0, 0, ...dim);
  assert.deepEqual(M.limitar({ ...z2, x: 9999, y: -9999 }, ...dim), { z: 2, x: 200, y: -150 });
});

test("el zoom mantiene quieto el punto bajo el dedo", () => {
  const dim = [400, 300, 400, 300];
  const e = M.zoomEn({ z: 1, x: 0, y: 0 }, 2, 100, 50, ...dim);
  // el punto (100, 50) respecto al centro sigue en (100, 50) tras escalar: x = 100 - 100*2 = -100
  assert.equal(e.x, -100);
  assert.equal(e.y, -50);
});

test("doble toque: amplía a 2,5× sobre el punto y la siguiente vuelve a 1×", () => {
  const dim = [400, 300, 400, 300];
  const a = M.dobleToque({ z: 1, x: 0, y: 0 }, 50, 20, ...dim);
  assert.equal(a.z, 2.5);
  assert.deepEqual(M.dobleToque(a, 0, 0, ...dim), { z: 1, x: 0, y: 0 });
});

test("el minimapa dice qué parte de la imagen se ve", () => {
  const dim = [400, 300, 400, 300];
  assert.deepEqual(M.visor({ z: 1, x: 0, y: 0 }, ...dim), { x: 0, y: 0, w: 1, h: 1 });
  const v = M.visor({ z: 2, x: 0, y: 0 }, ...dim);
  assert.deepEqual([v.x, v.y, v.w, v.h], [0.25, 0.25, 0.5, 0.5]);
  const esquina = M.visor({ z: 2, x: 200, y: 150 }, ...dim); // imagen corrida: se ve su parte izquierda-arriba
  assert.deepEqual([esquina.x, esquina.y], [0, 0]);
});

test("tocar el minimapa centra el visor ahí", () => {
  const dim = [400, 300, 400, 300];
  const e = M.centrarEn({ z: 2, x: 0, y: 0 }, 0.25, 0.25, ...dim);
  assert.deepEqual([e.x, e.y], [200, 150]);
});

test("una opción de tarea se parte en título y efecto", () => {
  assert.deepEqual(M.partirOpcion("A) 9 € al mes: más altas, menos margen"), { titulo: "9 € al mes", efecto: "más altas, menos margen" });
  assert.deepEqual(M.partirOpcion("B) Publicar — sale hoy"), { titulo: "Publicar", efecto: "sale hoy" });
  assert.deepEqual(M.partirOpcion("C) No publicar"), { titulo: "No publicar", efecto: "" });
  assert.deepEqual(M.partirOpcion("Sin letra: efecto"), { titulo: "Sin letra", efecto: "efecto" });
  assert.deepEqual(M.partirOpcion("12 €/mes"), { titulo: "12 €/mes", efecto: "" });
});

test("la recomendada va la primera y conserva su índice", () => {
  const r = M.recomendadaPrimero([{ label: "a" }, { label: "b", rec: true }, { label: "c" }]);
  assert.deepEqual(r.map((o) => [o.label, o.i]), [["b", 1], ["a", 0], ["c", 2]]);
});

// --- Aprendizajes y objetivos en el mazo, y las etiquetas de cada tarjeta -------------------------------
// Las horas se construyen en local (los plazos de las tareas son fechas sin zona: «hoy» es el día local).
const LOCAL = (d, h, m = 0) => new Date(2026, 11, d, h, m).getTime(); // diciembre de 2026
const AHORA_L = LOCAL(3, 12);


test("urgencia: un plazo a menos de 48 h es urgente y dice cuándo vence", () => {
  const u = (extra) => M.urgencia({ due: null, concepto: false, dias: 0, colgadas: 0, ...extra }, AHORA_L);
  assert.deepEqual(u({ due: "2026-12-01" }), { nivel: 0, texto: "Urgente · vencida" });
  assert.deepEqual(u({ due: "2026-12-03" }), { nivel: 0, texto: "Urgente · vence hoy" });
  assert.deepEqual(u({ due: "2026-12-04" }), { nivel: 0, texto: "Urgente · vence mañana" });
  assert.deepEqual(u({ due: new Date(LOCAL(3, 17)).toISOString() }), { nivel: 0, texto: "Urgente · vence en 5 h" });
  assert.deepEqual(u({ due: new Date(LOCAL(3, 11)).toISOString() }), { nivel: 0, texto: "Urgente · vencida" });
  assert.deepEqual(u({ due: new Date(LOCAL(4, 20)).toISOString() }), { nivel: 0, texto: "Urgente · vence mañana" });
  // un plazo lejano no urge
  assert.equal(u({ due: "2026-12-20" }).nivel, 2);
});

test("urgencia: lo que frena al equipo o espera días es nivel 1; el resto, sin prisa", () => {
  const u = (extra) => M.urgencia({ due: null, concepto: false, dias: 0, colgadas: 0, ...extra }, AHORA_L);
  assert.deepEqual(u({ colgadas: 1 }), { nivel: 1, texto: "Frena 1 tarea" });
  assert.deepEqual(u({ colgadas: 3 }), { nivel: 1, texto: "Frena 3 tareas" });
  assert.deepEqual(u({ concepto: true }), { nivel: 1, texto: "Frena al equipo" });
  assert.deepEqual(u({ dias: 3 }), { nivel: 1, texto: "Espera 3 días" });
  assert.deepEqual(u({ dias: 2 }), { nivel: 2, texto: "Sin prisa" });
  assert.deepEqual(u({ horizonte: "dia" }), { nivel: 1, texto: "Para hoy" });
  assert.deepEqual(u({ horizonte: "semana" }), { nivel: 1, texto: "Para esta semana" });
  assert.deepEqual(u({ horizonte: "mes" }), { nivel: 2, texto: "Sin prisa" });
  assert.deepEqual(u({}), { nivel: 2, texto: "Sin prisa" });
  // el plazo urgente gana a lo demás; las tareas que cuelgan ganan a concepto y días
  assert.equal(u({ due: "2026-12-04", colgadas: 2, concepto: true }).nivel, 0);
  assert.equal(u({ colgadas: 2, concepto: true, dias: 9 }).texto, "Frena 2 tareas");
});

test("el orden y la etiqueta de urgencia nunca discrepan: cubo es el nivel", () => {
  const casos = [{ due: "2026-12-04" }, { due: "2026-12-30" }, { colgadas: 2 }, { concepto: true }, { dias: 5 }, { horizonte: "dia" }, { horizonte: "semana" }, {}];
  for (const c of casos) {
    const t = { due: null, concepto: false, dias: 0, colgadas: 0, ...c };
    assert.equal(M.cubo(t, AHORA_L), M.urgencia(t, AHORA_L).nivel);
  }
  // un objetivo para hoy pasa delante de una pregunta sin prisa, y detrás de una vencida
  const t = (key, extra) => ({ key, since: "2026-12-01T00:00:00Z", due: null, concepto: false, dias: 0, colgadas: 0, ...extra });
  const lista = [t("calma", { since: "2026-11-01T00:00:00Z" }), t("hoy", { horizonte: "dia" }), t("vencida", { due: "2026-12-02" }), t("frena", { colgadas: 1 })];
  assert.deepEqual(M.ordenar(lista, AHORA_L).map((x) => x.key), ["vencida", "frena", "hoy", "calma"]);
});


const op = (label, extra) => ({ label, description: "", ...extra });
const chat = (q, extra) => ({ tipo: "chat", scope: "a", concepto: false, dato: { questions: Array.isArray(q) ? q : [q] }, ...extra });

test("tipo de carta de una pregunta: Rumbo, informativo, imagen, varias, Sí / No y opción múltiple", () => {
  const tipo = (t, paso) => M.etiquetas(t, AHORA_L, paso).tipo;
  assert.deepEqual(tipo(chat({ header: "Rumbo", options: [op("A"), op("B")] })), { id: "rumbo", texto: "Rumbo" });
  assert.deepEqual(tipo(chat({ header: "rumbo", options: [op("Sí"), op("No")] })), { id: "rumbo", texto: "Rumbo" });
  assert.deepEqual(tipo(chat({ header: "Aviso", informativo: true, options: [op("Entendido")] })), { id: "informativo", texto: "Informativo" });
  assert.equal(tipo(chat({ header: "Estilo", options: [op("Piedra", { imagen: "a".repeat(32) }), op("Pergamino", { imagen: null })] })).texto, "Elige imagen");
  assert.equal(tipo(chat({ header: "Estilo", options: [op("A"), op("B")] }, { concepto: true })).texto, "Elige imagen");
  assert.equal(tipo(chat({ header: "Canales", multiSelect: true, options: [op("Sí"), op("No")] })).texto, "Varias opciones");
  assert.deepEqual(tipo(chat({ header: "Hilo", options: [op("Sí"), op("No")] })), { id: "sino", texto: "Sí / No" });
  assert.equal(tipo(chat({ header: "Precio", options: [op("12 €/mes (Recomendada)"), op("9 €/mes"), op("15 €/mes")] })).texto, "Opción múltiple");
  // con varias preguntas, la del paso que se ve (o la primera)
  const dos = chat([{ header: "Uno", options: [op("A"), op("B")] }, { header: "Dos", options: [op("No"), op("Sí")] }]);
  assert.equal(tipo(dos).texto, "Opción múltiple");
  assert.equal(tipo(dos, 1).texto, "Sí / No");
  assert.equal(tipo(dos, 9).texto, "Sí / No"); // un paso fuera de rango queda en la última
});

test("Sí / No: dos opciones que empiezan por Sí y No, sin letra ni «(Recomendada)»", () => {
  assert.equal(M.esSiNo(["A) Sí: la letra se lee bien", "B) No: seguimos con la de antes"]), true);
  assert.equal(M.esSiNo(["A) Si, adelante", "B) No"]), true);
  assert.equal(M.esSiNo([op("Sí (Recomendada)"), op("No")]), true);
  assert.equal(M.esSiNo([op("No, mejor esperar"), op("A) Sí")]), true);
  assert.equal(M.esSiNo([op("Nos vemos"), op("Sí")]), false); // «Nos» no es «No»
  assert.equal(M.esSiNo([op("Sí"), op("No"), op("Quizá")]), false); // tres opciones
  assert.equal(M.esSiNo([op("Sí"), op("Sí, pero con ajustes")]), false);
  assert.equal(M.esSiNo([op("Sin cambios"), op("No")]), false); // «Sin» no es «Sí»
  assert.equal(M.esSiNo([]), false);
  // una pregunta de tarea (opciones en prosa) también
  const tarea = { tipo: "pregunta", scope: "a", dato: { options: ["A) Sí: la letra se lee bien", "B) No: seguimos con la de antes"] } };
  assert.equal(M.etiquetas(tarea, AHORA_L).tipo.texto, "Sí / No");
  assert.equal(M.etiquetas({ tipo: "pregunta", scope: "a", dato: { options: ["A) Uno", "B) Dos", "C) Tres"] } }, AHORA_L).tipo.texto, "Opción múltiple");
});


// --- Permisos, fechas de calendario y filtro de «todos los proyectos» --------------------------------------
test("urgencia: «mañana» es el día siguiente del calendario, no 24-48 h", () => {
  const noche = LOCAL(3, 22); // jueves 3 a las 22:00
  const u = (due, ahora = noche) => M.urgencia({ due, concepto: false, dias: 0, colgadas: 0 }, ahora);
  // 00:30 del viernes 4: es mañana, pero faltan 2,5 h
  assert.equal(u(new Date(LOCAL(4, 0, 30)).toISOString()).texto, "Urgente · vence mañana");
  // 00:30 del sábado 5 (26,5 h): ya no es mañana
  assert.equal(u(new Date(LOCAL(5, 0, 30)).toISOString()).texto, "Urgente · vence el sábado 5");
  // la misma hora, a media mañana, sigue siendo pasado mañana
  assert.equal(u(new Date(LOCAL(5, 9)).toISOString(), LOCAL(3, 12)).texto, "Urgente · vence el sábado 5");
  // dentro del mismo día, en horas
  assert.equal(u(new Date(LOCAL(3, 23, 30)).toISOString()).texto, "Urgente · vence en 2 h");
  // una fecha sin hora es un día entero
  assert.equal(u("2026-12-04").texto, "Urgente · vence mañana");
  assert.equal(u("2026-12-03").texto, "Urgente · vence hoy");
});

test("permiso: carta de «Permiso (Sí/No)» que frena la conversación", () => {
  const q = { header: "Permiso", question: "La sesión dice: «x»", options: [op("Sí, esta vez"), op("Sí, siempre"), op("No")], permiso: { herramienta: "Bash", regla: "Bash(ls)" } };
  const [t] = M.tarjetas({ preguntas_chat: [{ key: "c:p1", scope: "a", since: "2026-12-03T10:00:00Z", questions: [q], colgadasTotal: 3 }] }, "");
  assert.equal(t.permiso, true);
  const e = M.etiquetas(t, AHORA_L);
  assert.deepEqual(e.tipo, { id: "permiso", texto: "Permiso (Sí/No)" });
  assert.deepEqual(e.urgencia, { nivel: 1, texto: "Frena la conversación" }); // gana a «Frena 3 tareas»
  // una antigua sin el campo `permiso` se reconoce por el encabezado; una pregunta normal, no
  const { permiso, ...antigua } = q;
  assert.equal(M.etiquetas(M.tarjetas({ preguntas_chat: [{ key: "c:p2", scope: "a", since: "", questions: [antigua] }] }, "")[0], AHORA_L).tipo.texto, "Permiso (Sí/No)");
  const normal = M.tarjetas({ preguntas_chat: [{ key: "c:p3", scope: "a", since: "", questions: [{ header: "Hilo", options: [op("Sí"), op("No")] }] }] }, "")[0];
  assert.equal(normal.permiso, false);
  assert.equal(M.etiquetas(normal, AHORA_L).tipo.texto, "Sí / No");
  // un plazo urgente gana a «Frena la conversación»
  assert.equal(M.urgencia({ ...t, due: "2026-12-04" }, AHORA_L).nivel, 0);
});

test("el filtro de empresa deja pasar lo de todos los proyectos y lo de varios", () => {
  assert.equal(M.deEmpresa({ scope: "*" }, "a"), true);
  assert.equal(M.deEmpresa({ scope: "b", scopes: ["b", "a"] }, "a"), true);
  assert.equal(M.deEmpresa({ scope: "b", scopes: ["b"] }, "a"), false);
  assert.equal(M.deEmpresa({ scope: "a" }, "a"), true);
  assert.equal(M.deEmpresa({ scope: "b" }, ""), true);
});




// --- «esto no me lo preguntes» saca un tipo de tarjeta del Mazo --------------------------------------

test("sinSilenciadas deja fuera el tipo silenciado (y lo cuenta) y no toca el resto", () => {
  const chat = (key, q) => ({ key, tipo: "chat", scope: "a", since: "x", dato: { questions: [q] } });
  const lista = [
    chat("c:aviso", { header: "Aviso", informativo: true, options: [{ label: "Entendido" }] }),
    chat("c:sino", { header: "Piloto", options: [{ label: "Sí" }, { label: "No" }] }),
    chat("c:permiso", { header: "Permiso", options: [{ label: "Sí" }, { label: "No" }] }),
    { key: "t:T-1", tipo: "pregunta", scope: "a", since: "x", dato: { options: ["A) Uno", "B) Dos", "C) Tres"] } },
  ];
  assert.deepEqual(M.tipoCarta(lista[0]).id, "informativo");
  const r = M.sinSilenciadas(lista, ["informativo", "opciones"]);
  assert.deepEqual(r.lista.map((t) => t.key), ["c:sino", "c:permiso"]);
  assert.equal(r.ocultas, 2);
  assert.deepEqual(M.sinSilenciadas(lista, []).lista, lista);
  assert.equal(M.sinSilenciadas(lista, undefined).ocultas, 0);
});
