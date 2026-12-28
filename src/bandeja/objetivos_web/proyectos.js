"use strict";
// «Proyectos»: por cada uno, su objetivo en grande, sus pasos y si avanza; al tocarlo, su detalle. El objetivo se cambia en el
// sitio. En el ordenador, además, «Tus proyectos» (tres líneas) a la derecha del Feed; en el móvil el Feed son solo publicaciones.
// Las dos pantallas leen lo mismo: `GET /api/proyectos-estado`.
(function () {
const { api, h, poner, avisoBreve } = BandejaExt;
const ancho = window.matchMedia("(min-width: 1000px)"); // donde cabe la columna sin estrechar el Feed
const P = { datos: null, error: false, pide: null, otra: false, abierto: null, editando: null, demos: {} };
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
const sello = (p) => h("span", { class: "pr-sello", style: `--sc:${BandejaExt.colorScope(p.id)}`, "aria-hidden": "true" }, p.nombre.trim().charAt(0).toUpperCase());
const estadoDe = (p) => (p.estado === "parado" ? h("span", { class: "pr-est parado" }, "Parado") : p.estado === "avanza" ? h("span", { class: "pr-est" }, "Avanza") : null);
const boton = (clase, texto, alPulsar, mas = {}) => h("button", { class: clase, type: "button", onclick: alPulsar, ...mas }, texto);

function cargar() {
  if (P.pide) { P.otra = true; return P.pide; }
  P.pide = api("/api/proyectos-estado")
    .then((r) => { P.datos = r; P.error = false; })
    .catch((e) => { if (!e || e.status !== 401) P.error = true; })
    .finally(() => { P.pide = null; pintar(); if (P.otra) { P.otra = false; cargar(); } });
  return P.pide;
}

/* ---------- El bloque de un proyecto (DESIGN.md, «Objetivo en grande») ---------- */
function tramos(o) {
  if (o.cifra || !o.total) return null;
  return h("div", { class: o.total > 20 ? "pr-tramos juntos" : "pr-tramos", "aria-hidden": "true" }, Array.from({ length: o.total }, (_, i) => h("i", { class: i < o.hechos ? "on" : "" })));
}
function medida(o) {
  const c = o.cifra;
  const pasos = c ? `${c.valor} de ${c.meta} ${c.unidad}`.trim() : !o.total ? "Sin pasos todavía" : o.total === 1 ? `${o.hechos} de 1 paso hecho` : `${o.hechos} de ${o.total} pasos hechos`;
  const para = o.due ? fecha(o.due) : "";
  return para ? `${pasos} · para el ${para}` : pasos;
}
function editor(p) {
  const E = P.editando, idT = `pr-t-${p.id}`, idF = `pr-f-${p.id}`;
  const texto = h("textarea", { id: idT, class: "pr-campo", rows: "2", maxlength: "120", required: true });
  texto.value = E.titulo;
  texto.addEventListener("input", () => { E.titulo = texto.value; });
  const dia = h("input", { id: idF, class: "pr-campo", type: "date" });
  dia.value = E.due;
  dia.addEventListener("input", () => { E.due = dia.value; });
  return h("form", { class: "pr-editar", onsubmit: (ev) => { ev.preventDefault(); guardar(p); } },
    h("label", { for: idT }, "Objetivo"), texto,
    h("label", { for: idF }, "Para cuándo"), dia,
    E.error ? h("p", { class: "pr-fallo", role: "alert" }, E.error) : null,
    h("div", { class: "pr-acciones" },
      h("button", { class: "btn pri", type: "submit" }, "Guardar"),
      boton("btn", "Cancelar", () => { P.editando = null; pintar(true); })));
}
function editar(p) {
  const o = p.objetivo;
  P.editando = { id: p.id, gid: o ? o.id : null, version: o ? o.version : null, titulo: o ? o.titulo : "", due: (o && o.due) || "", error: "", enviando: false };
  pintar(true);
  const campo = raiz.querySelector("textarea");
  if (campo) campo.focus();
}
async function guardar(p) {
  const E = P.editando;
  if (!E || E.enviando) return;
  const titulo = E.titulo.trim();
  if (!titulo) return;
  E.enviando = true;
  try {
    // La versión es la de cuando se abrió: lo que haya cambiado después en otro sitio no se pisa.
    if (E.gid) await api(`/api/arbol/${encodeURIComponent(E.gid)}`, { metodo: "PATCH", cuerpo: { if_version: E.version, title: titulo, due: E.due || null } });
    else await api("/api/arbol", { metodo: "POST", cuerpo: { scope: p.id, title: titulo, horizon: /*id*/"mes", due: E.due || null } });
    if (P.editando === E) P.editando = null;
    avisoBreve("Objetivo guardado", true);
    pintar(true);
    await cargar();
  } catch (e) {
    E.enviando = false;
    if (e && e.status === 409) {
      await cargar();
      const ya = proyecto(p.id), o = ya && ya.objetivo;
      if (o && o.id === E.gid) {
        E.version = o.version;
        const dice = o.due ? `${o.titulo} · ${fecha(o.due)}` : o.titulo;
        E.error = `Ha cambiado en otro sitio. Ahora dice «${dice}». Si guardas, se queda lo tuyo.`;
      } else {
        E.error = "Ese objetivo ya no está. Cancela y mira cómo ha quedado.";
      }
    } else {
      E.error = (e && e.message) || "No se ha podido guardar.";
    }
    pintar(true);
  }
}
function bloque(p, solo) {
  const o = p.objetivo, editando = !!(P.editando && P.editando.id === p.id), puede = P.datos.editable;
  const quien = solo ? (editando ? null : h("span", { class: "pr-rotulo" }, "Objetivo")) : [sello(p), boton("pr-nombre", p.nombre, () => abrir(p.id))];
  const cabeza = h("div", { class: "pr-quien" }, quien, h("span", { class: "spacer" }), estadoDe(p));
  let cuerpo;
  if (editando) cuerpo = editor(p);
  else if (o) cuerpo = [h("h3", { class: "pr-obj" }, o.titulo), tramos(o), h("div", { class: "pr-med" }, h("span", {}, medida(o)), puede ? boton("pr-link", "Cambiar", () => editar(p), { "aria-label": `Cambiar el objetivo de ${p.nombre}` }) : null)];
  else cuerpo = [h("p", { class: "pr-sin" }, puede ? boton("pr-link", "Ponle un objetivo", () => editar(p)) : "Sin objetivo")];
  const enMarcha = editando ? null : p.ahora ? h("p", { class: "pr-ahora" }, h("span", {}, "Ahora:"), " ", p.ahora)
    : p.esperan.length ? h("p", { class: "pr-ahora parado" }, p.estado === "parado" ? "Parado hasta que contestes" : "Espera tu respuesta")
    : o ? h("p", { class: "pr-ahora parado" }, "Ahora: nada en marcha") : null;
  const tocar = solo ? {} : { onclick: (ev) => { if (!ev.target.closest("button, form, a")) abrir(p.id); } };
  return h("article", { class: solo ? /*id*/"pr-bloque solo" : "pr-bloque", "data-proyecto": p.id, ...tocar }, cabeza, cuerpo, enMarcha);
}

/* ---------- El detalle ---------- */
function abrir(id) {
  P.abierto = id;
  P.editando = null;
  pintar(true);
  const c = raiz.closest("#content");
  if (c) c.scrollTop = 0;
  // La demo, si esta instalación las tiene: sin ellas no se ofrece «Probar».
  api("/api/demos").then((r) => {
    for (const d of (r && r.demos) || []) P.demos[d.id] = typeof d.url === "string" && /^https?:\/\//.test(d.url) ? d.url : "";
    pintar();
  }).catch(() => null);
}
function volver() { P.abierto = null; P.editando = null; pintar(true); }
function detalle(p) {
  const demo = P.demos[p.id];
  const espera = p.esperan.length ? h("section", { class: "pr-parte" },
    h("h3", {}, "Te espera"),
    p.esperan.map((e) => boton("pr-fila", e.titulo, () => BandejaExt.irA("cartas")))) : null;
  const hecho = p.hecho.length || demo ? h("section", { class: "pr-parte" },
    h("h3", {}, "Hecho esta semana"),
    demo ? h("a", { class: "pr-fila pr-demo", href: demo, target: "_blank", rel: "noopener noreferrer" }, h("span", {}, "Probar la demo"), h("span", { "aria-hidden": "true" }, "↗")) : null,
    p.hecho.map((t) => boton("pr-fila hecha", t.titulo, () => BandejaExt.abrirTarea(t.id)))) : null;
  return [
    h("header", { class: "pr-cab" }, boton("pr-volver", "‹", volver, { "aria-label": "Volver a Proyectos" }), h("h2", {}, p.nombre)),
    bloque(p, true), espera, hecho,
  ].filter(Boolean);
}

function pintar(forzar) {
  pintarLado();
  if (!raiz.isConnected) return;
  // Con el editor abierto no se repinta por lo que llegue de fuera: se perdería lo que se está escribiendo.
  if (!forzar && P.editando && raiz.querySelector(".pr-editar")) return;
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
  poner(lado, h("h2", {}, "Tus proyectos"),
    h("div", { class: "pr-caja" }, P.datos.resumen.map((id) => {
      const p = proyecto(id);
      return h("button", { class: "pr-linea", type: "button", "data-proyecto": p.id, onclick: () => irAProyecto(p.id) },
        sello(p), h("span", { class: "pr-t" }, h("b", {}, p.nombre), h("small", {}, p.objetivo ? p.objetivo.titulo : "Ponle un objetivo")), estadoDe(p));
    })),
    n > P.datos.resumen.length ? boton("pr-link", `Ver los ${n}`, () => irAProyecto(null)) : null);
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

const interesa = () => raiz.isConnected || (ancho.matches && !!elFeed());
let espera = 0;
function refrescar() {
  clearTimeout(espera);
  espera = setTimeout(() => { if (interesa()) cargar(); }, 400);
}
ancho.addEventListener("change", () => { visto = null; if (ancho.matches) mirarFeed(); else quitarLado(); });
BandejaExt.vista(/*id*/"proyectos", {
  montar(donde) {
    if (donde) donde.replaceWith(raiz);
    pintar();
    cargar();
  },
  montada() { return raiz.isConnected; },
  cambios(lista) {
    if (lista.some(([c]) => c === "tasks" || c === "goals" || c === "sessions" || c === "runs" || c === "scopes")) refrescar();
  },
  refrescar,
  alAbrir(origen) { if (origen === "barra") volver(); },
});
BandejaExt.alEntrar(() => { visto = null; mirarFeed(); });
mirarFeed();
})();
