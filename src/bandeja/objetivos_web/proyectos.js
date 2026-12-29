"use strict";
// «Proyectos»: por cada uno, su objetivo en grande, sus pasos y si avanza; al tocarlo, su detalle. El objetivo se cambia en el
// sitio. En el ordenador, además, «Tus proyectos» (tres líneas) a la derecha del Feed; en el móvil el Feed son solo publicaciones.
// Las dos pantallas leen lo mismo: `GET /api/proyectos-estado`.
(function () {
const { api, h, poner, avisoBreve } = BandejaExt;
const ancho = window.matchMedia("(min-width: 1000px)"); // donde cabe la columna sin estrechar el Feed
const P = { real: null, datos: null, enviadas: new Map(), otras: new Map(), aqui: {}, error: false, pide: null, otra: false, abierto: null, borradores: {}, demos: {} };
const TRAMOS = 12; // con más pasos, una barra continua: los tramos se quedarían sin ancho
const raiz = h("section", { class: "pr", "aria-label": "Proyectos" });
const lado = h("aside", { class: "pr-lado", "aria-label": "Tus proyectos" });
const ancla = h("div", { class: "pr-ancla" }, lado);
const elFeed = () => document.querySelector("#content .cj-vista");

const proyecto = (id) => (P.datos ? P.datos.proyectos.find((p) => p.id === id) : null);
const fecha = (due) => {
  const [y, m, d] = String(due).split("-").map(Number);
  if (!y || !m || !d) return "";
  const hoy = new Date().getFullYear();
  return new Date(y, m - 1, d).toLocaleDateString("es-ES", y === hoy || y === hoy + 1 ? { day: "numeric", month: "long" } : { day: "numeric", month: "long", year: "numeric" });
};
// El logo, con el mismo color y la misma tinta que en el Feed (`cartas-puro.js`).
function colores(id) {
  const Z = window.SBC_PURO, propio = BandejaExt.colorScope(id);
  if (!Z) return propio ? `--sc:${propio}` : "";
  const fondo = Z.colorProyecto(id, propio).b;
  return `--sc:${fondo};color:${Z.tintaSobre(fondo)}`;
}
const sello = (p) => h("span", { class: "pr-sello", style: colores(p.id), "aria-hidden": "true" }, p.nombre.trim().charAt(0).toUpperCase());
const estadoDe = (p) => (p.estado === "parado" ? h("span", { class: "pr-est parado" }, "Parado") : p.estado === "avanza" ? h("span", { class: "pr-est" }, "Avanza") : null);
const boton = (clase, texto, alPulsar, mas = {}) => h("button", { class: clase, type: "button", onclick: alPulsar, ...mas }, texto);

// Lo ya contestado y aún sin enviar (aquí, en otra pestaña o recién enviado y sin releer) no se enseña como pendiente.
function contestada(clave) {
  let m = P.aqui[clave] || P.enviadas.get(clave);
  for (const o of P.otras.values()) m = m || (o[clave] && o[clave].modo);
  return m;
}
function sinLoContestado(r) {
  const proyectos = r.proyectos.map((p) => {
    const esperan = p.esperan.flatMap((e) => {
      const m = contestada(e.clave);
      return !m ? [e] : m === "tarde" ? [{ ...e, tarde: true, donde: e.sesion ? "chat" : /*id*/"tarea" }] : [];
    });
    // La lista viene recortada: cuenta el total, no solo las que se ven.
    const quedan = p.esperanN - (p.esperan.length - esperan.length);
    return { ...p, esperan, quedan, estado: p.esperanN && !quedan ? p.estadoSin : p.estado };
  });
  return { ...r, proyectos, hayParados: proyectos.some((p) => p.estado === "parado") };
}
function poneAlDia() {
  if (!P.real) return;
  const habia = !!(P.datos && P.datos.hayParados);
  P.datos = sinLoContestado(P.real);
  if (habia !== P.datos.hayParados) BandejaExt.repintar(); // el punto de aviso de la barra
}
function cargar() {
  if (P.pide) { P.otra = true; return P.pide; }
  const enviadas = [...P.enviadas.keys()]; // lo que esta lectura ya trae
  P.pide = api("/api/proyectos-estado")
    .then((r) => {
      for (const k of enviadas) P.enviadas.delete(k);
      P.real = r; P.error = false;
      poneAlDia();
    })
    .catch((e) => { if (!e || e.status !== 401) P.error = true; })
    .finally(() => { P.pide = null; pintar(); if (P.otra) { P.otra = false; cargar(); } });
  return P.pide;
}

/* ---------- El bloque de un proyecto (DESIGN.md, «Objetivo en grande») ---------- */
function tramos(o) {
  if (o.cifra || !o.total) return null;
  if (o.total > TRAMOS) return h("div", { class: "pr-barra", "aria-hidden": "true" }, h("i", { style: `width:${(100 * o.hechos) / o.total}%` }));
  return h("div", { class: "pr-tramos", "aria-hidden": "true" }, Array.from({ length: o.total }, (_, i) => h("i", { class: i < o.hechos ? "on" : "" })));
}
function medida(o) {
  const c = o.cifra;
  const pasos = c ? `${c.valor} de ${c.meta} ${c.unidad}`.trim() : !o.total ? "Sin pasos todavía" : o.total === 1 ? `${o.hechos} de 1 paso hecho` : `${o.hechos} de ${o.total} pasos hechos`;
  const para = o.due ? fecha(o.due) : "";
  return para ? `${pasos} · para el ${para}` : pasos;
}
// Lo escrito vive en `P.borradores`, uno por proyecto: tocar otro o volver desde la barra no lo pierde.
function editor(p) {
  const E = P.borradores[p.id], idT = `pr-t-${p.id}`, idF = `pr-f-${p.id}`;
  const texto = h("textarea", { id: idT, class: "pr-campo", rows: "2", maxlength: "120", required: true, "data-foco": `${p.id}:texto` });
  texto.value = E.titulo;
  texto.addEventListener("input", () => { E.titulo = texto.value; });
  const dia = h("input", { id: idF, class: "pr-campo", type: "date", "data-foco": `${p.id}:fecha` });
  dia.value = E.due;
  dia.addEventListener("input", () => { E.due = dia.value; });
  return h("form", { class: "pr-editar", onsubmit: (ev) => { ev.preventDefault(); guardar(p); } },
    h("label", { for: idT }, "Objetivo"), texto,
    h("label", { for: idF }, "Para cuándo"), dia,
    E.error ? h("p", { class: "pr-fallo", role: "alert" }, E.error) : null,
    h("div", { class: "pr-acciones" },
      h("button", { class: "btn pri", type: "submit", "data-foco": `${p.id}:guardar` }, "Guardar"),
      boton("btn", "Cancelar", () => cerrar(p.id), { "data-foco": `${p.id}:cancelar` })));
}
// El foco vuelve a «Cambiar» solo si seguía en ese editor: quien ya escribe en otro no se mueve.
function cerrar(id) {
  const activo = document.activeElement;
  const enEl = !!(activo && activo.closest(".pr-editar") && activo.dataset.foco.startsWith(`${id}:`));
  delete P.borradores[id];
  pintar(true);
  if (enEl) enfocar(`${id}:cambiar`);
}
function editar(p) {
  const o = p.objetivo;
  if (!P.borradores[p.id]) {
    const titulo = o ? o.titulo : "", due = (o && o.due) || "";
    P.borradores[p.id] = { gid: o ? o.id : null, version: o ? o.version : null, titulo, due, antes: { titulo, due }, error: "", enviando: false };
  }
  pintar(true);
  enfocar(`${p.id}:texto`);
}
// Solo viaja lo que la persona ha cambiado: lo demás se queda como esté, aunque otro lo haya tocado.
function cambiado(E) {
  const cuerpo = {};
  if (E.titulo.trim() !== E.antes.titulo.trim()) cuerpo.title = E.titulo.trim();
  if (E.due !== E.antes.due) cuerpo.due = E.due || null;
  return cuerpo;
}
async function guardar(p) {
  const E = P.borradores[p.id];
  if (!E || E.enviando || !E.titulo.trim()) return;
  const cuerpo = cambiado(E);
  if (E.gid && !Object.keys(cuerpo).length) { cerrar(p.id); return; }
  E.enviando = true;
  try {
    // La versión es la de cuando se abrió: lo que haya cambiado después en otro sitio no se pisa.
    if (E.gid) await api(`/api/arbol/${encodeURIComponent(E.gid)}`, { metodo: "PATCH", cuerpo: { if_version: E.version, ...cuerpo } });
    else await api("/api/arbol", { metodo: "POST", cuerpo: { scope: p.id, title: E.titulo.trim(), horizon: /*id*/"mes", due: E.due || null } });
    avisoBreve("Objetivo guardado", true);
    await cargar();
    cerrar(p.id);
  } catch (e) {
    E.enviando = false;
    if (e && e.status === 409) {
      await cargar();
      const ya = proyecto(p.id), o = ya && ya.objetivo;
      if (o && o.id === E.gid) {
        // Lo que no se había tocado pasa a lo nuevo.
        const nuevo = { titulo: o.titulo, due: o.due || "" };
        for (const k of [/*id*/"titulo", "due"]) if (E[k] === E.antes[k]) E[k] = nuevo[k];
        E.antes = nuevo;
        E.version = o.version;
        const dice = o.due ? `${o.titulo} · ${fecha(o.due)}` : o.titulo;
        E.error = `Ha cambiado en otro sitio. Ahora dice «${dice}». Si guardas, se queda lo que has cambiado tú.`;
      } else {
        E.error = "Ese objetivo ya no está. Cancela y mira cómo ha quedado.";
      }
    } else {
      E.error = (e && e.message) || "No se ha podido guardar.";
    }
    pintar(true);
  }
}
// La línea de abajo: lo que se está haciendo; si no, lo que lo para; si no, lo último terminado; si no, nada.
function linea(p) {
  if (p.ahora) return h("p", { class: "pr-ahora" }, h("span", {}, "Ahora:"), " ", p.ahora);
  if (p.quedan) {
    const tarde = p.quedan === p.esperan.length && !p.esperan.some((e) => !e.tarde);
    return h("p", { class: "pr-ahora parado" }, tarde ? "Lo dejaste para más tarde" : p.estado === "parado" ? "Parado hasta que contestes" : "Espera tu respuesta");
  }
  return p.ultimo ? h("p", { class: "pr-ahora" }, h("span", {}, "Lo último:"), " ", p.ultimo) : null;
}
function bloque(p, solo) {
  const o = p.objetivo, editando = !!P.borradores[p.id], puede = P.datos.editable;
  const quien = solo ? (editando ? null : h("span", { class: "pr-rotulo" }, "Objetivo")) : [sello(p), boton("pr-nombre", p.nombre, () => abrir(p.id), { "data-foco": `${p.id}:nombre` })];
  const cabeza = h("div", { class: "pr-quien" }, quien, h("span", { class: "spacer" }), estadoDe(p));
  let cuerpo;
  if (editando) cuerpo = editor(p);
  else if (o) cuerpo = [h("h3", { class: "pr-obj" }, o.titulo), tramos(o), h("div", { class: "pr-med" }, h("span", {}, medida(o)), puede ? boton("pr-link", "Cambiar", () => editar(p), { "aria-label": `Cambiar el objetivo de ${p.nombre}`, "data-foco": `${p.id}:cambiar` }) : null)];
  else cuerpo = [h("p", { class: "pr-sin" }, puede ? boton("pr-link", "Ponle un objetivo", () => editar(p), { "data-foco": `${p.id}:cambiar` }) : "Sin objetivo")];
  const abajo = editando ? null : linea(p);
  const tocar = solo ? {} : { onclick: (ev) => { if (!ev.target.closest("button, form, a")) abrir(p.id); } };
  return h("article", { class: solo ? /*id*/"pr-bloque solo" : "pr-bloque", "data-proyecto": p.id, ...tocar }, cabeza, cuerpo, abajo);
}

/* ---------- El detalle ---------- */
function abrir(id) {
  P.abierto = id;
  pintar(true);
  enfocar("volver");
  const c = raiz.closest("#content");
  if (c) c.scrollTop = 0;
  // La demo, si esta instalación las tiene: sin ellas no se ofrece «Probar».
  api("/api/demos").then((r) => {
    for (const d of (r && r.demos) || []) P.demos[d.id] = typeof d.url === "string" && /^https?:\/\//.test(d.url) ? d.url : "";
    pintar();
  }).catch(() => null);
}
function volver() {
  const de = P.abierto;
  P.abierto = null;
  pintar(true);
  if (de) enfocar(`${de}:nombre`);
}
// Cada pregunta, donde de verdad se contesta: su carta, la ficha de su tarea o su conversación.
function contestar(e) {
  if (e.donde === "chat") BandejaExt.abrirSesion(e.sesion);
  else if (e.donde === "tarea") BandejaExt.abrirTarea(e.tarea);
  else window.SBT.irAPregunta(e.carta);
}
function detalle(p) {
  const demo = P.demos[p.id];
  const espera = p.esperan.length ? h("section", { class: "pr-parte" },
    h("h3", {}, "Te espera"),
    p.esperan.map((e) => boton("pr-fila", e.titulo, () => contestar(e), { "data-foco": `espera:${e.carta}` }))) : null;
  const hecho = p.hecho.length || demo ? h("section", { class: "pr-parte" },
    h("h3", {}, "Hecho esta semana"),
    demo ? h("a", { class: "pr-fila pr-demo", href: demo, target: "_blank", rel: "noopener noreferrer", "data-foco": /*id*/"demo" }, h("span", {}, "Probar la demo"), h("span", { "aria-hidden": "true" }, "↗")) : null,
    p.hecho.map((t) => boton("pr-fila hecha", t.titulo, () => BandejaExt.abrirTarea(t.id), { "data-foco": `hecho:${t.id}` }))) : null;
  return [
    h("header", { class: "pr-cab" }, boton("pr-volver", "‹", volver, { "aria-label": "Volver a Proyectos", "data-foco": /*id*/"volver" }), h("h2", {}, p.nombre)),
    bloque(p, true), espera, hecho,
  ].filter(Boolean);
}

/* ---------- El foco del teclado, que cada repintado se llevaría ---------- */
function enfocar(clave, caja = raiz) {
  const el = [...caja.querySelectorAll("[data-foco]")].find((x) => x.dataset.foco === clave);
  if (el) el.focus({ preventScroll: true });
  return el;
}
function conFoco(caja, repintar) {
  const activo = document.activeElement;
  const clave = caja.contains(activo) && activo.dataset ? activo.dataset.foco : null;
  const cursor = clave && typeof activo.selectionStart === "number" ? [activo.selectionStart, activo.selectionEnd] : null;
  repintar();
  if (!clave || document.activeElement === activo) return;
  const nuevo = enfocar(clave, caja);
  if (nuevo && cursor) nuevo.setSelectionRange(...cursor);
  else if (!nuevo) { caja.tabIndex = -1; caja.focus({ preventScroll: true }); } // lo que tenía el foco ya no está
}
function pintar(forzar) {
  pintarLado();
  if (!raiz.isConnected) return;
  // Escribiendo en un editor no se repinta por lo que llegue de fuera: cortaría el teclado o el dictado.
  if (!forzar && document.activeElement && document.activeElement.closest(".pr-editar")) return;
  conFoco(raiz, pintarVista);
}
function pintarVista() {
  const titulo = h("header", { class: /*id*/"pr-cab lista" }, h("h2", {}, "Proyectos"));
  if (!P.datos) {
    poner(raiz, titulo, P.error ? h("p", { class: "pr-vacio" }, "No se han podido leer tus proyectos. ", boton("pr-link", "Reintentar", cargar)) : h("div", { class: "loading tarde" }, "Cargando…"));
    return;
  }
  const uno = P.abierto && proyecto(P.abierto);
  if (uno) { poner(raiz, ...detalle(uno)); return; }
  P.abierto = null;
  poner(raiz, titulo, P.datos.proyectos.length ? P.datos.proyectos.map((p) => bloque(p, false)) : h("p", { class: "pr-vacio" }, "Todavía no tienes ningún proyecto."));
}

/* ---------- «Tus proyectos», junto al Feed (solo en el ordenador) ---------- */
function irAProyecto(id) {
  P.abierto = null;
  BandejaExt.irA(/*id*/"proyectos");
  if (id) abrir(id);
}
function quitarLado() {
  if (ancla.isConnected) ancla.remove();
  const feed = elFeed();
  if (feed) feed.classList.remove("con-proyectos");
}
// Va al lado de la columna de publicaciones, no dentro de ella: el Feed no sabe nada de esto.
function colocarLado(feed) {
  if (ancla.nextElementSibling !== feed) feed.before(ancla);
  feed.classList.add("con-proyectos");
}
function pintarLado() {
  const feed = elFeed();
  if (!feed || !ancho.matches || !P.datos || !P.datos.proyectos.length) { quitarLado(); return; }
  const n = P.datos.proyectos.length;
  conFoco(lado, () => poner(lado, h("h2", {}, "Tus proyectos"),
    h("div", { class: "pr-caja" }, P.datos.resumen.map((id) => {
      const p = proyecto(id);
      return h("button", { class: "pr-linea", type: "button", "data-proyecto": p.id, "data-foco": `linea:${p.id}`, onclick: () => irAProyecto(p.id) },
        sello(p), h("span", { class: "pr-t" }, h("b", {}, p.nombre), h("small", {}, p.objetivo ? p.objetivo.titulo : "Ponle un objetivo")), estadoDe(p));
    })),
    n > P.datos.resumen.length ? boton("pr-link", `Ver los ${n}`, () => irAProyecto(null), { "data-foco": /*id*/"ver" }) : null));
  colocarLado(feed);
}

// El Feed lo monta otra extensión cuando le toca: se mira, como mucho una vez por fotograma, si ha salido o se ha ido.
let visto = null, mirando = false;
function mirarFeed() {
  mirando = false;
  const feed = ancho.matches ? elFeed() : null;
  if (!feed) { visto = null; if (ancla.isConnected) quitarLado(); return; }
  if (feed !== visto) { visto = feed; pintarLado(); cargar(); }
  else if (P.datos && P.datos.proyectos.length && ancla.nextElementSibling !== feed) colocarLado(feed);
}
new MutationObserver(() => {
  if (mirando || !ancho.matches) return;
  mirando = true;
  requestAnimationFrame(mirarFeed);
}).observe(document.body, { childList: true, subtree: true });

/* ---------- Lo que se contesta en el Feed, al momento ---------- */
const canal = window.BroadcastChannel ? new BroadcastChannel("sb-feed") : null; // las demás pestañas de este navegador
const YO = Math.random().toString(36).slice(2);
// Lo de otra pestaña se cree lo que dura su «Deshacer» y un margen para el envío: después manda el servidor.
const CADUCA = (Number(window.__sbDeshacerMs) > 0 ? Number(window.__sbDeshacerMs) : 50000) + 2000;
const repintado = () => { poneAlDia(); pintar(); };
// Deja de enseñarse hasta la próxima lectura, que ya es la del servidor.
function enviada(claves) {
  for (const [k, m] of Object.entries(claves)) P.enviadas.set(k, m);
  cargar();
}
const decir = () => { if (canal) canal.postMessage({ de: YO, pend: P.aqui }); };
window.addEventListener("sb:feed-pendientes", (ev) => {
  P.aqui = ev.detail;
  decir();
  repintado();
});
window.addEventListener("sb:feed-enviada", (ev) => {
  enviada(ev.detail);
  if (canal) canal.postMessage({ de: YO, enviada: ev.detail });
});
// Al irse la página, las demás vuelven a preguntar: puede que su respuesta no llegara a salir.
window.addEventListener("pagehide", () => { if (canal && Object.keys(P.aqui).length) canal.postMessage({ de: YO, adios: true }); });
window.addEventListener("pageshow", (ev) => { if (ev.persisted) decir(); });
function caducar(de) {
  const suyas = P.otras.get(de);
  if (!suyas) return;
  const fuera = {};
  for (const [k, x] of Object.entries(suyas)) if (Date.now() - x.desde >= CADUCA) { fuera[k] = x.modo; delete suyas[k]; }
  if (Object.keys(fuera).length) enviada(fuera);
}
if (canal) canal.addEventListener("message", ({ data }) => {
  if (data.enviada) { enviada(data.enviada); return; }
  const antes = P.otras.get(data.de) || {};
  if (data.adios) {
    P.otras.delete(data.de);
    enviada(Object.fromEntries(Object.entries(antes).map(([k, x]) => [k, x.modo])));
    return;
  }
  const suyas = {};
  for (const [k, modo] of Object.entries(data.pend)) suyas[k] = { modo, desde: antes[k] ? antes[k].desde : Date.now() };
  P.otras.set(data.de, suyas);
  if (Object.keys(data.pend).some((k) => !antes[k])) setTimeout(() => caducar(data.de), CADUCA);
  repintado();
});

// También sin nada a la vista, más despacio: la barra avisa de que hay un proyecto parado.
const interesa = () => raiz.isConnected || (ancho.matches && !!elFeed());
let espera = 0;
function refrescar() {
  if (espera) return;
  espera = setTimeout(() => { espera = 0; cargar(); }, interesa() ? 400 : 3000);
}
ancho.addEventListener("change", () => { visto = null; if (ancho.matches) mirarFeed(); else quitarLado(); });
BandejaExt.vista(/*id*/"proyectos", {
  montar(donde) {
    if (donde) donde.replaceWith(raiz);
    pintar();
    cargar();
  },
  montada() { return raiz.isConnected; },
  // Los colores pueden llegar después que los proyectos: con ellos, los logos se repintan.
  alBandeja() {
    if (!P.datos) return;
    const firma = P.datos.proyectos.map((p) => colores(p.id)).join();
    if (firma !== P.colores) { P.colores = firma; pintar(); }
  },
  insignia() { return P.datos && P.datos.hayParados ? { punto: true, titulo: "Hay un proyecto parado" } : null; },
  cambios(lista) {
    if (lista.some(([c]) => c === "tasks" || c === "goals" || c === "sessions" || c === "runs" || c === "scopes" || c === "mazo" || c === "aun_no")) refrescar();
  },
  refrescar,
  alAbrir(origen) { if (origen === "barra") volver(); },
});
BandejaExt.alEntrar(() => { visto = null; mirarFeed(); cargar(); });
mirarFeed();
cargar();
})();
