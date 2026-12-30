"use strict";
// «Proyectos»: la lista; de cada uno, su portada (objetivo en grande, lo que espera y cuatro puertas: Marca, Trabajo,
// Finanzas y Contenido) y cada puerta en su pantalla. El objetivo se cambia en la portada. Solo enseña lo que la app ya
// tiene (`GET /api/proyectos-estado/<id>`): lo que no, un vacío con un botón. En el ordenador, además, «Tus proyectos» (tres líneas) a la derecha del Feed; en el móvil el Feed son solo publicaciones.
// Las dos pantallas leen lo mismo: `GET /api/proyectos-estado`.
(function () {
const { api, h, poner, avisoBreve } = BandejaExt;
const ancho = window.matchMedia("(min-width: 1000px)"); // donde cabe la columna sin estrechar el Feed
const P = { real: null, datos: null, enviadas: new Map(), aqui: {}, error: false, pide: null, otra: false, abierto: null, apartado: null, borradores: {}, demos: {}, puertas: {}, fallos: {}, sondeo: 0 };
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
// Sin logo propio: el mismo color y la misma tinta que en el Feed (`cartas-puro.js`).
function colores(id) {
  const Z = window.SBC_PURO, propio = BandejaExt.colorScope(id);
  if (!Z) return propio ? `--sc:${propio}` : "";
  const fondo = Z.colorProyecto(id, propio).b;
  return `--sc:${fondo};color:${Z.tintaSobre(fondo)}`;
}
// El logo del proyecto, el mismo que en el Feed (siempre como imagen); sin él, su inicial sobre su color.
const logo = (p) => (/^\/api\/bienvenida\/logo\//.test(p.logo || "") ? p.logo : BandejaExt.logoScope(p.id));
const inicial = (p) => h("span", { class: "pr-sello", style: colores(p.id), "aria-hidden": "true" }, p.nombre.trim().charAt(0).toUpperCase());
function sello(p) {
  if (!logo(p)) return inicial(p);
  const img = h("img", { class: "pr-sello", src: logo(p), alt: "", loading: "lazy" });
  img.addEventListener("error", () => img.replaceWith(inicial(p))); // roto: la inicial, como en el Feed
  return img;
}
const estadoDe = (p) => (p.estado === "parado" ? h("span", { class: "pr-est parado" }, "Parado") : p.estado === "avanza" ? h("span", { class: "pr-est" }, "Avanza") : null);
const boton = (clase, texto, alPulsar, mas = {}) => h("button", { class: clase, type: "button", onclick: alPulsar, ...mas }, texto);

// Lo contestado en esta pestaña, aún sin enviar o recién enviado y sin releer, no se enseña como pendiente.
function contestada(clave) {
  return P.aqui[clave] || P.enviadas.get(clave);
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
  avisarAlFeed();
}
// Qué preguntas tienen parado su proyecto: el Feed las pone las primeras y lo dice en cada una.
function avisarAlFeed() {
  const claves = P.datos.proyectos.flatMap((p) => (p.estado === "parado" ? p.paran || [] : []));
  if (String(claves) === String(window.SBPARAN || [])) return;
  window.SBPARAN = claves;
  window.dispatchEvent(new CustomEvent("sb:proyectos-paran"));
}
function cargar() {
  if (P.pide) { P.otra = true; return P.pide; }
  const enviadas = [...P.enviadas.keys()]; // lo que esta lectura ya trae
  P.pide = api("/api/proyectos-estado")
    .then((r) => {
      for (const k of enviadas) P.enviadas.delete(k);
      P.real = r; P.error = false;
      poneAlDia();
      if (P.abierto && raiz.isConnected) cargarPuertas(P.abierto);
    })
    .catch((e) => {
      if (e && e.status === 401) return;
      P.error = true;
      P.enviadas.clear(); // sin lectura que lo confirme, nada se da por enviado: manda lo último que dijo el servidor
      poneAlDia();
      clearTimeout(P.reintento);
      P.reintento = setTimeout(cargar, 5000);
    })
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
/* ---------- La lista ---------- */
// Cuánto lleva del objetivo (0-100), o null si no tiene con qué medirlo.
function avance(o) {
  if (!o) return null;
  const [hecho, total] = o.cifra ? [o.cifra.valor, o.cifra.meta] : [o.hechos, o.total];
  return total > 0 ? Math.max(0, Math.min(100, Math.round((100 * hecho) / total))) : null;
}
function fila(p) {
  const o = p.objetivo, n = avance(o);
  return h("article", { class: "pr-bloque", "data-proyecto": p.id, onclick: (ev) => { if (!ev.target.closest("button")) { abrir(p.id); apuntar(); } } },
    sello(p),
    h("div", { class: "pr-datos" },
      h("div", { class: "pr-quien" }, boton("pr-nombre", p.nombre, () => { abrir(p.id); apuntar(); }, { "data-foco": `${p.id}:nombre` }), h("span", { class: "spacer" }), estadoDe(p)),
      h("p", { class: o ? "pr-meta" : /*id*/"pr-meta pr-sin" }, o ? o.titulo : "Sin objetivo"),
      n === null ? null : h("div", { class: "pr-avance" }, h("div", { class: "pr-barra", "aria-hidden": "true" }, h("i", { style: `width:${n}%` })), h("span", {}, `${n} %`)),
      linea(p)),
    h("span", { class: "pr-va", "aria-hidden": "true" }, "›"));
}

/* ---------- La portada de un proyecto ---------- */
function meta(p) {
  const o = p.objetivo, puede = P.datos.editable;
  let cuerpo;
  if (P.borradores[p.id]) cuerpo = editor(p);
  else if (o) cuerpo = [h("h3", { class: "pr-obj" }, o.titulo), tramos(o), h("div", { class: "pr-med" }, h("span", {}, medida(o)), puede ? boton("pr-link", "Cambiar", () => editar(p), { "aria-label": `Cambiar el objetivo de ${p.nombre}`, "data-foco": `${p.id}:cambiar` }) : null)];
  else cuerpo = [h("p", { class: "pr-sin" }, puede ? boton("pr-link", "Ponle un objetivo", () => editar(p), { "data-foco": `${p.id}:cambiar` }) : "Sin objetivo")];
  return h("div", { class: "pr-solo", "data-proyecto": p.id },
    h("div", { class: "pr-ficha" }, sello(p), h("div", { class: "pr-datos" }, h("h2", {}, p.nombre), estadoDe(p))),
    P.borradores[p.id] ? null : h("span", { class: "pr-rotulo" }, "Objetivo"),
    cuerpo, P.borradores[p.id] ? null : linea(p));
}
const APARTADOS = [["marca", "Marca"], ["trabajo", "Trabajo"], ["finanzas", "Finanzas"], ["contenido", "Contenido"]];
const cuantas = (n, una, varias) => (n === 1 ? una : varias.replace("{n}", n));
const logoDe = (url) => (/^\/api\/bienvenida\/logo\//.test(url || "") ? h("img", { class: "pr-logo", src: url, alt: "Logo", loading: "lazy" }) : null);
const muestra = (c) => h("i", { class: "pr-muestra", style: `background:${c}` });
// La imagen de una pieza, si tiene una que enseñar.
function imagenDe(v) {
  const id = encodeURIComponent(v.id);
  const src = v.clase === "imagen" ? `/api/visuales/${id}` : v.vista ? `/api/visuales/${id}/vista` : null;
  return src ? h("img", { src, alt: "", loading: "lazy", decoding: "async" }) : null;
}
// Lo que dice cada puerta: un dato o una miniatura, y una línea.
const RESUMEN = {
  marca(d) {
    const m = d.marca, logo = logoDe(m.logo);
    if (logo) return [logo, "Logo y marca"];
    if (m.colores.length) return [h("span", { class: "pr-muestras" }, m.colores.map(muestra)), cuantas(m.colores.length, /*tr*/"1 color", /*tr*/"{n} colores")];
    return m.texto || m.imagenes.length || m.web ? [null, "Cómo se ve"] : [null, "Sin marca todavía"];
  },
  trabajo(d) {
    const t = d.trabajo;
    return [h("b", { class: "pr-cifra" }, String(t.abiertas)), `${cuantas(t.abiertas, "tarea abierta", "tareas abiertas")} · ${cuantas(t.hechasSemana, "1 hecha esta semana", "{n} hechas esta semana")}`];
  },
  finanzas(d) {
    const n = d.finanzas.total;
    return n ? [h("b", { class: "pr-cifra" }, String(n)), cuantas(n, "tarea de finanzas", "tareas de finanzas")] : [null, "Sin cifras todavía"];
  },
  contenido(d) {
    const c = d.contenido, n = c.total;
    const imagen = c.piezas.map(imagenDe).find(Boolean);
    if (n) return [imagen || h("b", { class: "pr-cifra" }, String(n)), cuantas(n, /*tr*/"1 pieza entregada", /*tr*/"{n} piezas entregadas")];
    return c.web ? [null, "Web publicada"] : [null, "Nada todavía"];
  },
};
function puerta(p, [id, nombre]) {
  const d = P.puertas[p.id];
  const [dato, pie] = d ? RESUMEN[id](d) : [null, P.fallos[p.id] ? "No se ha podido leer" : "Cargando…"];
  return h("button", { class: "pr-puerta", type: "button", "data-puerta": id, "data-foco": `puerta:${id}`, onclick: () => { entrar(id); apuntar(); } },
    h("span", { class: "pr-puerta-n" }, nombre, h("span", { class: "pr-va", "aria-hidden": "true" }, "›")),
    h("span", { class: "pr-puerta-d" }, dato), h("small", {}, pie));
}
// Cada pregunta, donde de verdad se contesta: su carta, la ficha de su tarea o su conversación.
function contestar(e) {
  if (e.donde === "chat") BandejaExt.abrirSesion(e.sesion);
  else if (e.donde === "tarea") BandejaExt.abrirTarea(e.tarea);
  else window.SBT.irAPregunta(e.carta);
}
function portada(p) {
  const demo = P.demos[p.id];
  const espera = p.esperan.length ? h("section", { class: "pr-parte" },
    h("h3", {}, "Te espera"),
    p.esperan.map((e) => boton("pr-fila", e.titulo, () => contestar(e), { "data-foco": `espera:${e.carta}` })),
    recorte(p.esperan.length, p.quedan)) : null;
  return [
    cabecera("Proyectos", null, () => atras(volver)),
    meta(p), espera,
    demo ? h("a", { class: "pr-fila pr-demo", href: demo, target: "_blank", rel: "noopener noreferrer", "data-foco": /*id*/"demo" }, h("span", {}, "Probar la demo"), h("span", { "aria-hidden": "true" }, "↗")) : null,
    h("div", { class: "pr-puertas" }, APARTADOS.map((a) => puerta(p, a))),
  ].filter(Boolean);
}
function cabecera(vuelta, titulo, alVolver) {
  return h("header", { class: "pr-cab" },
    boton("pr-volver sb-volver", "‹", alVolver, { "aria-label": `Volver a ${vuelta}`, "data-foco": /*id*/"volver" }),
    titulo ? h("h2", {}, titulo) : h("span", { class: "pr-miga" }, vuelta));
}

/* ---------- Las cuatro pantallas ---------- */
// El vacío de todas: qué falta y un solo botón, que deja escrito a Claude lo que se le pediría (no lo envía).
function vacio(p, frase, pedido) {
  return h("div", { class: "pr-nada" }, h("p", {}, frase),
    boton("btn pri", "Pedírselo a Claude", () => BandejaExt.borrador(pedido, p.id), { "data-foco": /*id*/"pedir" }));
}
const parte = (titulo, ...hijos) => h("section", { class: "pr-parte" }, h("h3", {}, titulo), ...hijos);
const tareas = (lista) => lista.map((t) => boton(t.hecha === false ? "pr-fila" : "pr-fila hecha", t.titulo, () => BandejaExt.abrirTarea(t.id), { "data-foco": `tarea:${t.id}` }));
const millares = (n) => (n >= 1e6 ? `${(n / 1e6).toLocaleString("es-ES", { maximumFractionDigits: 1 })} M` : n >= 1e3 ? /*tr*/`${Math.round(n / 1e3).toLocaleString("es-ES")} mil` : String(n));
// Lo que no cabe en una lista se dice.
const recorte = (hay, total) => (total > hay ? h("p", { class: "pr-nota" }, `Se enseñan ${hay} de ${total}.`) : null);
const cifra = (valor, etiqueta) => h("div", { class: "pr-dato" }, h("b", {}, String(valor)), h("span", {}, etiqueta));
function gasto(t) {
  if (!t) return parte("Tokens esta semana", h("p", { class: "pr-nota" }, "Contando tokens…"));
  const porciento = t.parte === null ? null : `${Math.round(t.parte)} % de todo lo gastado esta semana`;
  return parte("Tokens esta semana",
    h("div", { class: "pr-grande" }, h("b", { class: "pr-cifra" }, millares(t.tokens)), h("span", {}, "tokens")),
    porciento ? h("div", { class: "pr-barra", "aria-hidden": "true" }, h("i", { style: `width:${t.parte}%` })) : null,
    porciento ? h("p", { class: "pr-nota" }, porciento) : null,
    h("p", { class: "pr-nota" }, `La semana anterior: ${millares(t.previos)}`));
}
const PANTALLAS = {
  marca(p, d) {
    const m = d.marca;
    if (!m.logo && !m.colores.length && !m.letra && !m.texto && !m.imagenes.length && !m.web) return [vacio(p, "Este proyecto aún no tiene marca.", `Propón una marca para «${p.nombre}»: logo, colores y letra.`)];
    const logo = logoDe(m.logo);
    return [
      logo ? parte("Logo", h("div", { class: "pr-lienzo" }, logo)) : null,
      m.colores.length ? parte("Color", h("ul", { class: "pr-colores" }, m.colores.map((c) => h("li", {}, muestra(c), h("code", {}, c.toUpperCase()))))) : null,
      m.letra ? parte("Letra", h("p", { class: "pr-letra" }, m.letra)) : null,
      m.texto ? parte("Cómo es", h("p", { class: "pr-texto" }, m.texto)) : null,
      m.imagenes.length ? parte("Referencias", h("div", { class: "pr-rejilla" }, m.imagenes.map((i) => h("figure", {}, h("img", { src: `/api/adjuntos/${encodeURIComponent(i.id)}`, alt: i.pie || "Referencia", loading: "lazy" }), i.pie ? h("figcaption", {}, i.pie) : null)))) : null,
      m.web ? h("a", { class: "pr-fila pr-demo", href: m.web, target: "_blank", rel: "noopener noreferrer", "data-foco": /*id*/"web" }, h("span", {}, "Ver la página web"), h("span", { "aria-hidden": "true" }, "↗")) : null,
    ];
  },
  trabajo(p, d) {
    const t = d.trabajo;
    const nada = !t.abiertas && !t.hecho.length;
    return [
      nada ? vacio(p, "Sin tareas abiertas ni nada hecho esta semana.", `¿Qué es lo siguiente para «${p.nombre}»? Propón las tareas.`) : h("div", { class: "pr-cifras" },
        cifra(t.abiertas, /*tr*/"abiertas"), cifra(t.enMarcha, "en marcha"), cifra(t.enCola, "en cola"), cifra(t.hechasSemana, "hechas en 7 días")),
      gasto(t.tokens),
      t.hecho.length ? parte("Hecho esta semana", tareas(t.hecho), recorte(t.hecho.length, t.hechasSemana)) : null,
    ];
  },
  finanzas(p, d) {
    const f = d.finanzas;
    const pedido = `Ayúdame con las cuentas de «${p.nombre}»: qué ingresos y gastos necesitas que te dé.`;
    if (!f.total) return [vacio(p, "Aquí no hay cifras: la app no tiene ingresos ni gastos de este proyecto.", pedido)];
    return [h("p", { class: "pr-nota" }, "La app no tiene ingresos ni gastos de este proyecto. Estas son sus tareas de finanzas."), parte("Tareas de finanzas", tareas(f.tareas), recorte(f.tareas.length, f.total))];
  },
  contenido(p, d) {
    const c = d.contenido;
    if (!c.piezas.length && !c.web) return [vacio(p, "Todavía no hay nada entregado ni publicado.", `Prepara contenido para «${p.nombre}» y enséñamelo.`)];
    const abrirPieza = (i) => window.SBV.abrir({ ...c.piezas[i] }, { lista: c.piezas, i });
    return [
      c.web ? h("a", { class: "pr-fila pr-demo", href: c.web, target: "_blank", rel: "noopener noreferrer", "data-foco": /*id*/"web" }, h("span", {}, "Web publicada"), h("span", { "aria-hidden": "true" }, "↗")) : null,
      c.piezas.length ? parte("Entregado", h("div", { class: "pr-rejilla" }, c.piezas.map((v, i) => h("button", { class: "pr-pieza", type: "button", "data-foco": `pieza:${v.id}`, onclick: () => abrirPieza(i) },
        h("span", { class: "pr-mini" }, imagenDe(v) || h("b", {}, v.clase.toUpperCase())), h("span", {}, v.titulo || v.tarea)))), recorte(c.piezas.length, c.total)) : null,
    ];
  },
};
function pantalla(p, id) {
  const d = P.puertas[p.id], nombre = APARTADOS.find(([k]) => k === id)[1];
  const cuerpo = d ? PANTALLAS[id](p, d).filter(Boolean)
    : [P.fallos[p.id] ? h("p", { class: "pr-vacio" }, "No se ha podido leer. ", boton("pr-link", "Reintentar", () => cargarPuertas(p.id))) : h("div", { class: "loading tarde" }, "Cargando…")];
  return [cabecera(p.nombre, nombre, () => atras(salir)), ...cuerpo];
}

/* ---------- Ir y volver ---------- */
function cargarPuertas(id) {
  clearTimeout(P.sondeo); // uno solo: cada lectura sustituye al que hubiera
  delete P.fallos[id];
  return api(`/api/proyectos-estado/${encodeURIComponent(id)}`)
    .then((r) => {
      P.puertas[id] = r;
      // Mientras se cuentan los tokens, se vuelve a preguntar (solo si sigue a la vista).
      clearTimeout(P.sondeo);
      if (!r.trabajo.tokens) P.sondeo = setTimeout(() => { if (P.abierto === id && raiz.isConnected) cargarPuertas(id); }, 3000);
    })
    .catch(() => { if (!P.puertas[id]) P.fallos[id] = true; })
    .finally(() => pintar());
}
function arriba() {
  const c = raiz.closest("#content");
  if (c) c.scrollTop = 0;
}
// Cada paso hacia dentro deja su entrada en el historial: «‹», atrás y el gesto vuelven de uno en uno.
const apuntar = () => { if (window.SBT) window.SBT.nav(); };
const atras = (sinHistorial) => (window.SBT ? window.SBT.volver(sinHistorial) : sinHistorial());
const nivel = () => (P.abierto ? (P.apartado ? `${P.abierto}/${P.apartado}` : P.abierto) : null);
function ponerNivel(p) {
  const [id, apartado] = p ? p.split("/") : [null, null];
  if (p === nivel()) return;
  if (P.abierto && id === P.abierto && !apartado) salir();
  else if (!id) volver();
  else {
    if (id !== P.abierto) abrir(id);
    if (apartado) entrar(apartado);
  }
}
function abrir(id) {
  P.abierto = id;
  P.apartado = null;
  pintar(true);
  enfocar("volver");
  arriba();
  cargarPuertas(id);
  // La demo, si esta instalación las tiene: sin ellas no se ofrece «Probar».
  api("/api/demos").then((r) => {
    for (const d of (r && r.demos) || []) P.demos[d.id] = typeof d.url === "string" && /^https?:\/\//.test(d.url) ? d.url : "";
    pintar();
  }).catch(() => null);
}
function entrar(apartado) {
  P.apartado = apartado;
  pintar(true);
  enfocar("volver");
  arriba();
}
function salir() {
  const de = P.apartado;
  P.apartado = null;
  pintar(true);
  enfocar(`puerta:${de}`);
  arriba();
}
function volver() {
  const de = P.abierto;
  P.abierto = null;
  P.apartado = null;
  pintar(true);
  if (de) enfocar(`${de}:nombre`);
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
  // Lo lee el micrófono de la barra: a qué proyecto se le pide.
  if (uno) raiz.dataset.proyecto = uno.id; else delete raiz.dataset.proyecto;
  if (uno) { poner(raiz, ...(P.apartado ? pantalla(uno, P.apartado) : portada(uno))); return; }
  P.abierto = null;
  P.apartado = null;
  const nuevo = window.SBPN ? boton(/*id*/"btn pr-nuevo", "Nuevo proyecto", () => window.SBPN.abrir(), { "data-foco": /*id*/"nuevo" }) : null;
  poner(raiz, titulo, P.datos.proyectos.length ? P.datos.proyectos.map(fila) : h("p", { class: "pr-vacio" }, "Todavía no tienes ningún proyecto."), nuevo);
}

/* ---------- «Tus proyectos», junto al Feed (solo en el ordenador) ---------- */
function irAProyecto(id) {
  // Una sola entrada: atrás vuelve al Feed, de donde se venía.
  P.abierto = id || null;
  P.apartado = null;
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

/* ---------- Lo que se contesta en el Feed de esta pestaña, al momento (las demás esperan a que salga) ---------- */
window.addEventListener("sb:feed-pendientes", (ev) => {
  P.aqui = ev.detail;
  poneAlDia();
  pintar();
});
// Deja de enseñarse hasta la próxima lectura, que ya es la del servidor.
window.addEventListener("sb:feed-enviada", (ev) => {
  for (const [k, m] of Object.entries(ev.detail)) P.enviadas.set(k, m);
  cargar();
});
window.addEventListener("online", () => { if (P.error) cargar(); });

// También sin nada a la vista, más despacio: la barra avisa de que hay un proyecto parado.
const interesa = () => raiz.isConnected || !!elFeed();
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
    const firma = P.datos.proyectos.map((p) => `${colores(p.id)} ${logo(p)}`).join();
    if (firma !== P.colores) { P.colores = firma; pintar(); }
  },
  insignia() { return P.datos && P.datos.hayParados ? { punto: true, titulo: "Hay un proyecto parado" } : null; },
  cambios(lista) {
    if (lista.some(([c]) => c === "tasks" || c === "goals" || c === "sessions" || c === "runs" || c === "scopes" || c === "mazo" || c === "aun_no")) refrescar();
  },
  refrescar,
  nivel,
  ponerNivel,
  alAbrir(origen) { if (origen === "barra") volver(); },
});
BandejaExt.alEntrar(() => { visto = null; mirarFeed(); cargar(); });
mirarFeed();
cargar();
})();
