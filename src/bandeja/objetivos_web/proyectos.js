"use strict";
// «Proyectos»: la lista; de cada uno, su portada (el objetivo en grande y lo que espera) y sus vistas, cada una en su
// pantalla: Objetivos (destino, mes, semana y día), Marca (guía de marca), Contenido (calendario), Trabajo, Finanzas y
// Aprendizajes. La marca y el calendario salen también del plugin «Lanza tu Marca». Solo enseña lo que ya hay guardado
// (`GET /api/proyectos-estado/<id>`): lo que no, un vacío con un botón. En el ordenador, además, «Tus proyectos» (tres
// líneas) a la derecha del Feed; en el móvil el Feed son solo publicaciones. Las dos pantallas leen lo mismo.
(function () {
const { api, h, poner, avisoBreve } = BandejaExt;
const ancho = window.matchMedia("(min-width: 1000px)"); // donde cabe la columna sin estrechar el Feed
const P = { real: null, datos: null, enviadas: new Map(), aqui: {}, error: false, pide: null, otra: false, abierto: null, apartado: null, borradores: {}, demos: {}, puertas: {}, fallos: {}, ver: {}, sondeo: 0 };
const PLUGIN = "p-lanza-tu-marca";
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
function editor(p, clave = p.id) {
  const E = P.borradores[clave], idT = `pr-t-${clave}`, idF = `pr-f-${clave}`;
  const texto = h("textarea", { id: idT, class: "pr-campo", rows: "2", maxlength: "120", required: true, "data-foco": `${clave}:texto` });
  texto.value = E.titulo;
  texto.addEventListener("input", () => { E.titulo = texto.value; });
  const dia = h("input", { id: idF, class: "pr-campo", type: "date", "data-foco": `${clave}:fecha` });
  dia.value = E.due;
  dia.addEventListener("input", () => { E.due = dia.value; });
  return h("form", { class: "pr-editar", onsubmit: (ev) => { ev.preventDefault(); guardar(p, clave); } },
    h("label", { for: idT }, "Objetivo"), texto,
    h("label", { for: idF }, "Para cuándo"), dia,
    E.error ? h("p", { class: "pr-fallo", role: "alert" }, E.error) : null,
    h("div", { class: "pr-acciones" },
      h("button", { class: "btn pri", type: "submit", "data-foco": `${clave}:guardar` }, "Guardar"),
      boton("btn", "Cancelar", () => cerrar(clave), { "data-foco": `${clave}:cancelar` })));
}
// El foco vuelve a «Cambiar» solo si seguía en ese editor: quien ya escribe en otro no se mueve.
function cerrar(clave) {
  const activo = document.activeElement;
  const enEl = !!(activo && activo.closest(".pr-editar") && activo.dataset.foco.startsWith(`${clave}:`));
  delete P.borradores[clave];
  pintar(true);
  if (enEl) enfocar(`${clave}:cambiar`);
}
// `o`: el objetivo que se cambia; sin él, uno nuevo del horizonte `hz`, colgado de `padre`.
function editar(p, o, clave = p.id, hz = /*id*/"mes", padre = null) {
  if (!P.borradores[clave]) {
    const titulo = o ? o.titulo : "", due = (o && o.due) || "";
    P.borradores[clave] = { gid: o ? o.id : null, version: o ? o.version : null, hz, padre, titulo, due, antes: { titulo, due }, error: "", enviando: false };
  }
  pintar(true);
  enfocar(`${clave}:texto`);
}
// Solo viaja lo que la persona ha cambiado: lo demás se queda como esté, aunque otro lo haya tocado.
function cambiado(E) {
  const cuerpo = {};
  if (E.titulo.trim() !== E.antes.titulo.trim()) cuerpo.title = E.titulo.trim();
  if (E.due !== E.antes.due) cuerpo.due = E.due || null;
  return cuerpo;
}
const recargar = async (id) => { await cargar(); await cargarPuertas(id); };
async function guardar(p, clave) {
  const E = P.borradores[clave];
  if (!E || E.enviando || !E.titulo.trim()) return;
  const cuerpo = cambiado(E);
  if (E.gid && !Object.keys(cuerpo).length) { cerrar(clave); return; }
  E.enviando = true;
  try {
    // La versión es la de cuando se abrió: lo que haya cambiado después en otro sitio no se pisa.
    if (E.gid) await api(`/api/arbol/${encodeURIComponent(E.gid)}`, { metodo: "PATCH", cuerpo: { if_version: E.version, ...cuerpo } });
    else await api("/api/arbol", { metodo: "POST", cuerpo: { scope: p.id, title: E.titulo.trim(), horizon: E.hz, parent: E.padre, due: E.due || null } });
    avisoBreve("Objetivo guardado", true);
    await recargar(p.id);
    cerrar(clave);
  } catch (e) {
    E.enviando = false;
    if (e && e.status === 409) {
      await recargar(p.id);
      const ya = proyecto(p.id), d = P.puertas[p.id];
      const o = clave === p.id ? ya && ya.objetivo : d && d.objetivos.lista.find((x) => x.id === E.gid);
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

// Primero los que tienen tokens asignados, de más a menos (el orden lo da el servidor); los demás, bajo su rótulo. Si nadie
// tiene, o todos tienen, no hay nada que separar.
function conRotulo(lista, pintaUno) {
  const corte = lista.findIndex((p) => !(p.asignado > 0));
  const filas = lista.map(pintaUno);
  if (corte > 0) filas.splice(corte, 0, h("h3", { class: "pr-corte" }, "Sin tokens asignados"));
  return filas;
}

/* ---------- La portada de un proyecto ---------- */
// Objetivos es la primera: su tarjeta es la puerta al árbol y deja cambiar el de ahora sin entrar.
function meta(p) {
  const o = p.objetivo, puede = P.datos.editable;
  let cuerpo;
  if (P.borradores[p.id]) cuerpo = editor(p);
  else if (o) cuerpo = [h("h3", { class: "pr-obj" }, o.titulo), tramos(o), h("div", { class: "pr-med" }, h("span", {}, medida(o)), puede ? boton("pr-link", "Cambiar", () => editar(p, o), { "aria-label": `Cambiar el objetivo de ${p.nombre}`, "data-foco": `${p.id}:cambiar` }) : null)];
  else cuerpo = [h("p", { class: "pr-sin" }, puede ? boton("pr-link", "Ponle un objetivo", () => editar(p, null), { "data-foco": `${p.id}:cambiar` }) : "Sin objetivo")];
  return h("div", { class: "pr-solo", "data-proyecto": p.id },
    h("div", { class: "pr-ficha" }, sello(p), h("div", { class: "pr-datos" }, h("h2", {}, p.nombre), estadoDe(p))),
    h("div", { class: "pr-meta-caja" },
      h("button", { class: "pr-puerta plan", type: "button", "data-puerta": "objetivos", "data-foco": "puerta:objetivos", onclick: () => { entrar("objetivos"); apuntar(); } },
        h("span", { class: "pr-puerta-n" }, "Objetivos", h("span", { class: "pr-va", "aria-hidden": "true" }, "›"))),
      cuerpo, P.borradores[p.id] ? null : linea(p)));
}
const APARTADOS = [["objetivos", "Objetivos"], ["marca", "Marca"], ["contenido", "Contenido"], ["trabajo", "Trabajo"], ["finanzas", "Finanzas"], ["aprendizajes", "Aprendizajes"]];
const cuantas = (n, una, varias) => (n === 1 ? una : varias.replace("{n}", n));
const logoDe = (url) => (/^\/api\/bienvenida\/logo\//.test(url || "") ? h("img", { class: "pr-logo", src: url, alt: "Logo", loading: "lazy" }) : null);
// Lo que sirve el plugin de marca, siempre como imagen y solo de su ruta.
const delPlugin = (url) => /^\/api\/plugins\/lanza-tu-marca\/medios\//.test(url || "");
const foto = (url, alt = "") => (delPlugin(url) ? h("img", { src: url, alt, loading: "lazy", decoding: "async" }) : null);
const muestra = (c) => h("i", { class: "pr-muestra", style: `background:${c}` });
// La imagen de una pieza, si tiene una que enseñar.
function imagenDe(v) {
  const id = encodeURIComponent(v.id);
  const src = v.clase === "imagen" ? `/api/visuales/${id}` : v.vista ? `/api/visuales/${id}/vista` : null;
  return src ? h("img", { src, alt: "", loading: "lazy", decoding: "async" }) : null;
}
// La marca, juntando la guía del plugin con lo que el proyecto ya traía: manda la guía.
function guiaDe(m) {
  const g = m.guia || { logos: [], colores: [], tipografias: [], personajes: [], visuales: [], voz: { si: [], no: [] }, lema: "", descripcion: "" };
  const propio = /^\/api\/bienvenida\/logo\//.test(m.logo || "") ? [{ nombre: "", url: m.logo, fondo: null }] : [];
  return {
    ...g,
    logos: g.logos.length ? g.logos : propio,
    colores: g.colores.length ? g.colores : m.colores.map((hex) => ({ hex, nombre: "", uso: "" })),
    tipografias: g.tipografias.length ? g.tipografias : m.letra ? [{ nombre: m.letra, uso: "", url: null }] : [],
    descripcion: g.descripcion || m.texto,
    imagenes: m.imagenes, web: m.web,
  };
}
const hayMarca = (g) => !!(g.logos.length || g.colores.length || g.tipografias.length || g.personajes.length || g.visuales.length || g.voz.si.length || g.voz.no.length || g.lema || g.descripcion || g.imagenes.length || g.web);
const imagenLogo = (l, alt) => (delPlugin(l.url) ? foto(l.url, alt) : logoDe(l.url));
// Lo que dice cada puerta: un dato o una miniatura, y una línea.
const RESUMEN = {
  marca(d) {
    const g = guiaDe(d.marca), logo = g.logos.length ? imagenLogo(g.logos[0], "Logo") : null;
    if (logo) { logo.classList.add("pr-logo"); return [logo, "Logo y marca"]; }
    if (g.colores.length) return [h("span", { class: "pr-muestras" }, g.colores.slice(0, 4).map((c) => muestra(c.hex))), cuantas(g.colores.length, /*tr*/"1 color", /*tr*/"{n} colores")];
    return hayMarca(g) ? [null, "Cómo se ve"] : [null, "Sin marca todavía"];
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
    const c = d.contenido, n = c.total, pubs = c.calendario.length;
    const imagen = c.calendario.map((x) => foto(x.imagen)).find(Boolean) || c.piezas.map(imagenDe).find(Boolean);
    if (pubs) return [imagen || h("b", { class: "pr-cifra" }, String(pubs)), cuantas(pubs, "1 en el calendario", "{n} en el calendario")];
    if (n) return [imagen || h("b", { class: "pr-cifra" }, String(n)), cuantas(n, /*tr*/"1 pieza entregada", /*tr*/"{n} piezas entregadas")];
    return c.web ? [null, "Web publicada"] : [null, "Nada todavía"];
  },
  aprendizajes(d) {
    const n = d.aprendizajes.length;
    return [null, n ? cuantas(n, "1 aprendizaje", "{n} aprendizajes") : "Nada todavía"];
  },
};
function puerta(p, id) {
  const d = P.puertas[p.id], nombre = APARTADOS.find(([k]) => k === id)[1];
  const [dato, pie] = d ? RESUMEN[id](d) : [null, P.fallos[p.id] ? "No se ha podido leer" : "Cargando…"];
  return h("button", { class: id === "aprendizajes" ? "pr-puerta ancha" : "pr-puerta", type: "button", "data-puerta": id, "data-foco": `puerta:${id}`, onclick: () => { entrar(id); apuntar(); } },
    h("span", { class: "pr-puerta-n" }, nombre, h("span", { class: "pr-va", "aria-hidden": "true" }, "›")),
    id === "aprendizajes" ? null : h("span", { class: "pr-puerta-d" }, dato), h("small", {}, pie));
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
    h("div", { class: "pr-puertas" }, ["marca", "contenido", "trabajo", "finanzas", "aprendizajes"].map((id) => puerta(p, id))),
  ].filter(Boolean);
}
function cabecera(vuelta, titulo, alVolver) {
  return h("header", { class: "pr-cab" },
    boton("pr-volver sb-volver", "‹", alVolver, { "aria-label": `Volver a ${vuelta}`, "data-foco": /*id*/"volver" }),
    titulo ? h("h2", {}, titulo) : h("span", { class: "pr-miga" }, vuelta));
}

/* ---------- Cada vista ---------- */
// El dibujo de un vacío: la forma de lo que habrá ahí, sin datos.
const DIBUJOS = { objetivos: 3, marca: 5, contenido: 21, trabajo: 3, finanzas: 4, aprendizajes: 3 };
const dibujo = (tipo) => h("div", { class: `pr-dibujo ${tipo}`, "aria-hidden": "true" }, Array.from({ length: DIBUJOS[tipo] }, () => h("i")));
// El vacío de todas: su dibujo, qué falta y un solo botón, que deja escrito a Claude lo que se le pediría (no lo envía).
function vacio(p, tipo, frase, pedido, boton_) {
  return h("div", { class: "pr-nada" }, dibujo(tipo), h("p", {}, frase),
    boton_ || boton("btn pri", "Pedírselo a Claude", () => BandejaExt.borrador(pedido, p.id), { "data-foco": /*id*/"pedir" }));
}
const parte = (titulo, ...hijos) => h("section", { class: "pr-parte" }, h("h3", {}, titulo), ...hijos);
const tareas = (lista) => lista.map((t) => boton(t.hecha === false ? "pr-fila" : "pr-fila hecha", t.titulo, () => BandejaExt.abrirTarea(t.id), { "data-foco": `tarea:${t.id}` }));
// Lo que sobra va detrás de un botón (`P.ver`), que se queda abierto al repintar.
const abierto = (p, k) => !!P.ver[`${p.id}:${k}`];
function alternar(p, k) {
  P.ver[`${p.id}:${k}`] = !abierto(p, k);
  pintar(true);
}
const mas = (p, k, cerrado, abre = "Ver menos") => boton("pr-link", abierto(p, k) ? abre : cerrado, () => alternar(p, k), { "aria-expanded": String(abierto(p, k)), "data-foco": `ver:${k}` });
const corta = (p, k, lista, n) => (abierto(p, k) ? lista : lista.slice(0, n));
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

/* ----- Objetivos: la escalera destino → mes → semana → día ----- */
const NIVELES = [[/*id*/"destino", "Destino"], [/*id*/"mes", "Mes"], [/*id*/"semana", "Semana"], [/*id*/"dia", "Día"]];
// El anillo: cuánto lleva, de un vistazo.
function anillo(o) {
  const n = o.logrado ? 100 : avance(o);
  return h("span", { class: o.logrado ? /*id*/"pr-anillo hecho" : "pr-anillo", style: `--n:${n || 0}`, "aria-hidden": "true" }, h("b", {}, o.logrado ? "✓" : n === null ? "–" : `${n}%`));
}
async function mandar(p, ruta, cuerpo, metodo, aviso) {
  try {
    await api(ruta, { metodo, cuerpo });
    avisoBreve(aviso, true);
  } catch (e) {
    avisoBreve(e && e.status === 409 ? "Ha cambiado en otro sitio. Mira cómo ha quedado." : (e && e.message) || "No se ha podido guardar.");
  }
  await recargar(p.id);
}
const decidir = (p, o, accion) => mandar(p, `/api/objetivos/${encodeURIComponent(o.id)}/decidir`, { if_version: o.version, accion }, "POST", accion === "aceptar" ? "Objetivo aceptado" : "Objetivo descartado");
const marcar = (p, o, status, aviso) => mandar(p, `/api/arbol/${encodeURIComponent(o.id)}`, { if_version: o.version, status }, "PATCH", aviso);
// Descartarlo no se puede deshacer desde aquí: se pregunta antes, en la misma tarjeta.
function propuesto(p, o) {
  const k = `descartar-${o.id}`;
  return h("div", { class: "pr-nodo propuesto", "data-objetivo": o.id },
    h("span", { class: "pr-sello-p" }, "Propuesto"),
    h("h4", {}, o.titulo),
    o.due ? h("p", { class: "pr-nota" }, `para el ${fecha(o.due)}`) : null,
    abierto(p, k) ? h("p", { class: "pr-fallo", role: "alert" }, "¿Descartar este objetivo?") : null,
    h("div", { class: "pr-acciones" }, abierto(p, k)
      ? [boton("btn", "Sí, descartar", () => { delete P.ver[`${p.id}:${k}`]; decidir(p, o, /*id*/"descartar"); }, { "data-foco": `${o.id}:si` }),
        boton("btn", "No", () => { alternar(p, k); enfocar(`${o.id}:descartar`); }, { "data-foco": `${o.id}:no` })]
      : [boton("btn pri", "Aceptar", () => decidir(p, o, /*id*/"aceptar"), { "data-foco": `${o.id}:aceptar` }),
        boton("btn", "Descartar", () => { alternar(p, k); enfocar(`${o.id}:no`); }, { "data-foco": `${o.id}:descartar` })]));
}
function nodo(p, o) {
  if (P.borradores[o.id]) return h("div", { class: "pr-nodo", "data-objetivo": o.id }, editor(p, o.id));
  const k = `obj-${o.id}`, visto = abierto(p, k), foco = !!(p.objetivo && p.objetivo.id === o.id), puede = P.datos.editable;
  return h("div", { class: `pr-nodo${foco ? " foco" : ""}`, "data-objetivo": o.id },
    h("button", { class: "pr-nodo-b", type: "button", "aria-expanded": String(visto), "data-foco": `ver:${k}`, onclick: () => alternar(p, k) },
      anillo(o),
      h("span", { class: "pr-datos" }, h("b", {}, o.titulo), h("small", {}, o.logrado ? "Logrado" : medida(o))),
      h("span", { class: "pr-va", "aria-hidden": "true" }, visto ? "▴" : "▾")),
    visto ? h("div", { class: "pr-nodo-d" },
      o.tareas.length ? tareas(o.tareas) : h("p", { class: "pr-nota" }, "Sin tareas colgadas de este objetivo."),
      puede ? h("div", { class: "pr-acciones" }, o.logrado
        ? boton("btn", "Reabrir", () => marcar(p, o, /*id*/"activo", "Objetivo reabierto"), { "data-foco": `${o.id}:reabrir` })
        : [boton("btn pri", "Cambiar", () => editar(p, o, o.id), { "data-foco": `${o.id}:cambiar` }),
          boton("btn", "Logrado", () => marcar(p, o, /*id*/"logrado", "Objetivo logrado"), { "data-foco": `${o.id}:logrado` })]) : null) : null);
}
function nivel(p, d, [hz, nombre], padre) {
  const activos = d.lista.filter((o) => o.horizonte === hz && !o.logrado);
  const propuestos = d.propuestos.filter((o) => o.horizonte === hz);
  const clave = /*id*/`nuevo-${p.id}-${hz}`;
  let hueco = null;
  if (P.borradores[clave]) hueco = h("div", { class: "pr-nodo" }, editor(p, clave));
  else if (!activos.length && !propuestos.length) hueco = P.datos.editable
    ? boton("pr-hueco", "Poner objetivo", () => editar(p, null, clave, hz, padre), { "aria-label": `Poner objetivo: ${nombre}`, "data-foco": `${clave}:cambiar` })
    : h("p", { class: "pr-hueco" }, "Sin objetivo");
  return h("section", { class: activos.length ? "pr-nivel lleno" : "pr-nivel", "data-nivel": hz },
    h("h3", {}, nombre), propuestos.map((o) => propuesto(p, o)), activos.map((o) => nodo(p, o)), hueco);
}

/* ----- Contenido: el calendario y cada publicación ----- */
const ESTADOS = { borrador: "Borrador", listo: "Listo", publicado: "Publicado" };
const dosCifras = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${dosCifras(d.getMonth() + 1)}-${dosCifras(d.getDate())}`;
const dia = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d, 12); };
const dice = (d, o) => d.toLocaleDateString(/*tr*/"es-ES", o);
const tarde = (x) => x.estado !== "publicado" && !!x.fecha && x.fecha < iso(new Date());
const chapa = (x) => h("span", { class: `pr-chapa ${tarde(x) ? "tarde" : x.estado}` }, tarde(x) ? "Pasó la fecha" : ESTADOS[x.estado]);
function tarjeta(p, x) {
  return h("button", { class: "pr-pub", type: "button", "data-pub": x.id, "data-foco": `pub:${x.id}`, onclick: () => { verPub(p, x.id); apuntar(); } },
    h("span", { class: "pr-mini" }, foto(x.imagen) || h("b", { "aria-hidden": "true" }, "¶")),
    h("span", { class: "pr-datos" }, h("b", {}, x.titulo || "Sin título"), h("small", {}, x.fecha ? `${dice(dia(x.fecha), { weekday: "short", day: "numeric", month: "short" })}${x.hora ? ` · ${x.hora}` : ""}` : "Sin fecha"), chapa(x)));
}
function verPub(p, id) {
  P.ver[`${p.id}:pub`] = id;
  pintar(true);
  enfocar("volver");
  arriba();
}
function cerrarPub(p) {
  const id = P.ver[`${p.id}:pub`];
  delete P.ver[`${p.id}:pub`];
  pintar(true);
  enfocar(`pub:${id}`);
}
function publicacion(p, x) {
  const video = delPlugin(x.video) ? h("video", { src: x.video, controls: true, playsinline: true, preload: "metadata", poster: delPlugin(x.imagen) ? x.imagen : null }) : null;
  return [
    cabecera("Contenido", x.titulo || "Sin título", () => atras(() => cerrarPub(p))),
    video || foto(x.imagen, x.titulo) ? h("div", { class: "pr-medio" }, video || foto(x.imagen, x.titulo)) : null,
    h("div", { class: "pr-chapas" }, chapa(x), h("span", { class: "pr-chapa" }, x.fecha ? dice(dia(x.fecha), { weekday: "long", day: "numeric", month: "long" }) : "Sin fecha"), x.hora ? h("span", { class: "pr-chapa" }, x.hora) : null),
    x.texto ? h("blockquote", { class: "pr-cita" }, x.texto) : null,
    boton("btn pri pr-ancho", "Cambiar en Lanza tu Marca", () => BandejaExt.irA(PLUGIN), { "data-foco": /*id*/"plugin" }),
  ].filter(Boolean);
}
function calendario(p, lista) {
  const hoy = iso(new Date());
  const conFecha = lista.filter((x) => x.fecha);
  // De entrada, el día de lo próximo; sin nada por venir, el de lo último.
  const sugerido = (conFecha.find((x) => x.fecha >= hoy) || conFecha[conFecha.length - 1] || { fecha: hoy }).fecha;
  const elegido = P.ver[`${p.id}:dia`] || sugerido;
  const mes = dia(elegido), y = mes.getFullYear(), m = mes.getMonth();
  const elegir = (s, foco) => { P.ver[`${p.id}:dia`] = s; pintar(true); enfocar(foco); };
  const mover = (n) => {
    const primero = iso(new Date(y, m + n, 1, 12));
    const suyo = conFecha.find((x) => x.fecha.startsWith(primero.slice(0, 7)));
    elegir(suyo ? suyo.fecha : primero, n < 0 ? /*id*/"mes-antes" : /*id*/"mes-despues");
  };
  const dias = new Date(y, m + 1, 0).getDate(), hueco = (new Date(y, m, 1).getDay() + 6) % 7;
  const celdas = Array.from({ length: hueco }, () => h("span"));
  for (let n = 1; n <= dias; n += 1) {
    const s = iso(new Date(y, m, n, 12)), suyas = conFecha.filter((x) => x.fecha === s);
    const imagen = suyas.map((x) => foto(x.imagen)).find(Boolean);
    celdas.push(h("button", { class: `pr-dia${s === elegido ? " on" : ""}${s === hoy ? /*id*/" hoy" : ""}`, type: "button", "data-dia": s, "data-foco": `dia:${s}`, "aria-pressed": String(s === elegido), "aria-label": `${dice(dia(s), { day: "numeric", month: "long" })}${suyas.length ? ` · ${suyas.length}` : ""}`, onclick: () => elegir(s, `dia:${s}`) },
      imagen || null, h("span", {}, String(n)), suyas.length ? h("em", {}, suyas.map((x) => h("i", { class: tarde(x) ? "tarde" : x.estado }))) : null));
  }
  const delDia = conFecha.filter((x) => x.fecha === elegido);
  const sinFecha = lista.filter((x) => !x.fecha);
  return [
    h("div", { class: "pr-mes" },
      boton("pr-flecha", "‹", () => mover(-1), { "aria-label": "Mes anterior", "data-foco": /*id*/"mes-antes" }),
      h("h3", {}, dice(mes, { month: "long", year: "numeric" })),
      boton("pr-flecha", "›", () => mover(1), { "aria-label": "Mes siguiente", "data-foco": /*id*/"mes-despues" })),
    h("div", { class: "pr-cal" }, Array.from({ length: 7 }, (_, i) => h("small", { "aria-hidden": "true" }, dice(new Date(2029, 0, 1 + i, 12), { weekday: "narrow" }))), celdas),
    h("div", { class: "pr-leyenda" }, [...Object.entries(ESTADOS), ...(conFecha.some(tarde) ? [[/*id*/"tarde", "Pasó la fecha"]] : [])].map(([k, v]) => h("span", {}, h("i", { class: k }), v))),
    parte(dice(dia(elegido), { weekday: "long", day: "numeric", month: "long" }),
      delDia.length ? delDia.map((x) => tarjeta(p, x)) : h("p", { class: "pr-nota" }, "Nada programado este día.")),
    sinFecha.length ? parte("Sin fecha", sinFecha.map((x) => tarjeta(p, x))) : null,
  ];
}

/* ----- Marca: la guía ----- */
function personaje(p, x) {
  const k = `per-${x.nombre}`;
  return h("div", { class: "pr-personaje" }, foto(x.url, x.nombre) || h("span", { class: "pr-silueta", "aria-hidden": "true" }),
    h("div", { class: "pr-datos" }, h("b", {}, x.nombre),
      abierto(p, k) ? [x.descripcion ? h("p", { class: "pr-texto" }, x.descripcion) : null, x.reglas.length ? h("ul", { class: "pr-marcas si" }, x.reglas.map((r) => h("li", {}, r))) : null] : null,
      x.descripcion || x.reglas.length ? mas(p, k, "Cómo es y sus reglas") : null));
}

const PANTALLAS = {
  objetivos(p, datos) {
    const d = datos.objetivos, puede = P.datos.editable;
    const logrados = d.lista.filter((o) => o.logrado);
    const nada = !d.lista.length && !d.propuestos.length && !Object.keys(P.borradores).some((k) => k.startsWith(/*id*/`nuevo-${p.id}-`));
    if (nada) {
      const poner = puede ? boton("btn pri", "Ponle un objetivo", () => editar(p, null, /*id*/`nuevo-${p.id}-mes`, /*id*/"mes"), { "data-foco": /*id*/"pedir" }) : null;
      return [vacio(p, "objetivos", "Este proyecto aún no tiene objetivo.", `¿Qué objetivo le pondrías a «${p.nombre}»? Propónmelo.`, poner)];
    }
    // Lo nuevo cuelga del primero activo de un horizonte más largo.
    let padre = null;
    const niveles = NIVELES.map((n) => {
      const nodoN = nivel(p, d, n, padre);
      const suyo = d.lista.find((o) => o.horizonte === n[0] && !o.logrado);
      if (suyo) padre = suyo.id;
      return nodoN;
    });
    return [
      h("div", { class: "pr-escalera" }, niveles),
      logrados.length ? h("div", {}, mas(p, "logrados", cuantas(logrados.length, "Ver 1 logrado", "Ver {n} logrados")), abierto(p, "logrados") ? logrados.map((o) => nodo(p, o)) : null) : null,
    ];
  },
  marca(p, d) {
    const m = d.marca, g = guiaDe(m);
    const pedido = m.plugin ? `Con el plugin «Lanza tu Marca», monta la marca de «${p.nombre}» (proyecto ${p.id}): logo, colores y letra.` : `Propón una marca para «${p.nombre}»: logo, colores y letra.`;
    if (!hayMarca(g)) return [vacio(p, "marca", "Este proyecto aún no tiene marca.", pedido)];
    const [principal, ...otros] = g.logos;
    const imagenes = [...g.visuales.map((v) => ({ src: v.url, pie: v.titulo })), ...g.imagenes.map((i) => ({ src: `/api/adjuntos/${encodeURIComponent(i.id)}`, pie: i.pie }))];
    const voz = (k, titulo) => (g.voz[k].length ? h("div", { class: `pr-voz ${k}` }, h("b", {}, titulo), h("ul", { class: `pr-marcas ${k}` }, corta(p, "voz", g.voz[k], 3).map((t) => h("li", {}, t)))) : null);
    return [
      principal || g.lema || g.descripcion ? h("div", { class: "pr-lienzo" },
        principal ? h("div", { class: "pr-logo-caja", style: principal.fondo ? `background:${principal.fondo}` : null }, imagenLogo(principal, "Logo")) : null,
        g.lema ? h("p", { class: "pr-lema" }, g.lema) : null,
        g.descripcion ? h("p", { class: abierto(p, "desc") ? "pr-texto" : "pr-texto corto" }, g.descripcion) : null,
        g.descripcion && g.descripcion.length > 120 ? mas(p, "desc", "Leer entero") : null) : null,
      otros.length ? parte("Otros logos", h("div", { class: "pr-logos" }, otros.map((l) => h("figure", { style: l.fondo ? `background:${l.fondo}` : null }, imagenLogo(l, l.nombre || "Logo"))))) : null,
      g.colores.length ? parte("Color", h("ul", { class: "pr-colores" }, g.colores.map((c) => h("li", { title: c.uso || null }, muestra(c.hex), c.nombre ? h("b", {}, c.nombre) : null, h("code", {}, c.hex.toUpperCase()))))) : null,
      g.tipografias.length ? parte("Letra", h("div", { class: "pr-letras" }, g.tipografias.map((t) => h("div", { class: "pr-letra" }, foto(t.url, t.nombre) || h("span", { "aria-hidden": "true" }, "Aa"), h("b", {}, t.nombre), t.uso ? h("small", {}, t.uso) : null)))) : null,
      g.voz.si.length || g.voz.no.length ? parte("Voz", h("div", { class: "pr-voces" }, voz("si", "Se dice"), voz("no", "No se dice")), Math.max(g.voz.si.length, g.voz.no.length) > 3 ? mas(p, "voz", "Ver todo") : null) : null,
      parte("Personaje de marca · opcional", g.personajes.length ? g.personajes.map((x) => personaje(p, x))
        : h("div", { class: "pr-personaje vacio" }, h("span", { class: "pr-silueta", "aria-hidden": "true" }), boton("pr-link", "Añadir un personaje", () => BandejaExt.borrador(`Propón un personaje de marca para «${p.nombre}» (es opcional): cómo es y sus reglas.`, p.id), { "data-foco": /*id*/"personaje" }))),
      imagenes.length ? parte("Referencias", h("div", { class: "pr-rejilla" }, corta(p, "refs", imagenes, 4).map((i) => h("figure", {}, h("img", { src: i.src, alt: i.pie || "Referencia", loading: "lazy" }), i.pie ? h("figcaption", {}, i.pie) : null))),
        imagenes.length > 4 ? mas(p, "refs", `Ver las ${imagenes.length}`) : null) : null,
      g.web ? h("a", { class: "pr-fila pr-demo", href: g.web, target: "_blank", rel: "noopener noreferrer", "data-foco": /*id*/"web" }, h("span", {}, "Ver la página web"), h("span", { "aria-hidden": "true" }, "↗")) : null,
      m.guia ? boton("btn pr-ancho", "Editar en Lanza tu Marca", () => BandejaExt.irA(PLUGIN), { "data-foco": /*id*/"plugin" }) : null,
    ];
  },
  contenido(p, d) {
    const c = d.contenido;
    const pedido = c.plugin ? `Con el plugin «Lanza tu Marca», planifica el contenido de este mes de «${p.nombre}» (proyecto ${p.id}) y ponlo en el calendario como borrador.` : `Prepara contenido para «${p.nombre}» y enséñamelo.`;
    if (!c.calendario.length && !c.piezas.length && !c.web) return [vacio(p, "contenido", "Todavía no hay nada en el calendario, entregado ni publicado.", pedido)];
    const abrirPieza = (i) => window.SBV.abrir({ ...c.piezas[i] }, { lista: c.piezas, i });
    return [
      ...(c.calendario.length ? calendario(p, c.calendario) : [vacio(p, "contenido", "Todavía no hay nada en el calendario.", pedido)]),
      c.web ? h("a", { class: "pr-fila pr-demo", href: c.web, target: "_blank", rel: "noopener noreferrer", "data-foco": /*id*/"web" }, h("span", {}, "Web publicada"), h("span", { "aria-hidden": "true" }, "↗")) : null,
      c.piezas.length ? parte("Entregado", h("div", { class: "pr-rejilla" }, corta(p, "piezas", c.piezas, 4).map((v, i) => h("button", { class: "pr-pieza", type: "button", "data-foco": `pieza:${v.id}`, onclick: () => abrirPieza(i) },
        h("span", { class: "pr-mini" }, imagenDe(v) || h("b", {}, v.clase.toUpperCase())), h("span", {}, v.titulo || v.tarea)))),
        c.piezas.length > 4 ? mas(p, "piezas", `Ver las ${c.piezas.length}`) : null,
        recorte(c.piezas.length, c.total)) : null,
    ];
  },
  trabajo(p, d) {
    const t = d.trabajo;
    const nada = !t.abiertas && !t.hecho.length;
    return [
      nada ? vacio(p, "trabajo", "Sin tareas abiertas ni nada hecho esta semana.", `¿Qué es lo siguiente para «${p.nombre}»? Propón las tareas.`) : h("div", { class: "pr-cifras" },
        cifra(t.abiertas, /*tr*/"abiertas"), cifra(t.enMarcha, "en marcha"), cifra(t.enCola, "en cola"), cifra(t.hechasSemana, "hechas en 7 días")),
      gasto(t.tokens),
      t.hecho.length ? parte("Hecho esta semana", tareas(t.hecho), recorte(t.hecho.length, t.hechasSemana)) : null,
    ];
  },
  finanzas(p, d) {
    const f = d.finanzas;
    const pedido = `Ayúdame con las cuentas de «${p.nombre}»: qué ingresos y gastos necesitas que te dé.`;
    if (!f.total) return [vacio(p, "finanzas", "Aquí no hay cifras: la app no tiene ingresos ni gastos de este proyecto.", pedido)];
    return [h("p", { class: "pr-nota" }, "La app no tiene ingresos ni gastos de este proyecto. Estas son sus tareas de finanzas."), parte("Tareas de finanzas", tareas(f.tareas), recorte(f.tareas.length, f.total))];
  },
  aprendizajes(p, d) {
    const lista = d.aprendizajes;
    if (!lista.length) return [vacio(p, "aprendizajes", "Todavía no hay nada aprendido.", `A partir de ahora, en «${p.nombre}»: `)];
    const propios = lista.filter((x) => !x.general), generales = lista.filter((x) => x.general);
    return [
      propios.length ? parte("De este proyecto", propios.map((x) => aprendizaje(p, x))) : null,
      generales.length ? h("section", { class: "pr-parte" }, h("h3", {}, "Para todos tus proyectos"),
        corta(p, "generales", generales, propios.length ? 0 : 3).map((x) => aprendizaje(p, x)),
        generales.length > (propios.length ? 0 : 3) ? mas(p, "generales", cuantas(generales.length, "Ver 1 general", "Ver los {n} generales")) : null) : null,
    ];
  },
};
// Lo que se pide no hacer y lo que se pide hacer se distinguen antes de leer.
function aprendizaje(p, x) {
  const [clase, signo] = /^\s*(nunca|jamás|no |never|don['’]?t|do not)/i.test(x.texto) ? [/*id*/"no", "✕"] : /^\s*(siempre|always)/i.test(x.texto) ? [/*id*/"si", "✓"] : [/*id*/"otro", "•"];
  return h("article", { class: `pr-apr ${clase}${x.activo ? "" : " pausado"}`, "data-apr": x.id },
    h("span", { class: "pr-signo", "aria-hidden": "true" }, signo),
    h("p", {}, x.texto),
    boton("pr-link", x.activo ? "Pausar" : "Activar", () => mandar(p, `/api/aprendizajes/${encodeURIComponent(x.id)}`, { if_version: x.version, estado: x.activo ? /*id*/"pausado" : /*id*/"activo" }, "PUT", x.activo ? "Pausado" : "Activado"), { "data-foco": `apr:${x.id}` }));
}
function pantalla(p, id) {
  const d = P.puertas[p.id], nombre = APARTADOS.find(([k]) => k === id)[1];
  const pub = id === "contenido" && d && d.contenido.calendario.find((x) => x.id === P.ver[`${p.id}:pub`]);
  if (pub) return publicacion(p, pub);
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
const dondeEstoy = () => (P.abierto ? [P.abierto, P.apartado, P.apartado && P.ver[`${P.abierto}:pub`]].filter(Boolean).join("/") : null);
function ponerNivel(p) {
  const [id, apartado, ...resto] = p ? p.split("/") : [];
  const pub = resto.join("/");
  if ((p || null) === dondeEstoy()) return;
  if (!id) return volver();
  if (id !== P.abierto) abrir(id);
  if (!apartado) { if (P.apartado) salir(); return; }
  if (apartado !== P.apartado) entrar(apartado);
  if (pub) verPub({ id }, pub);
  else if (P.ver[`${id}:pub`]) cerrarPub({ id });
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
  delete P.ver[`${P.abierto}:pub`];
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
  // Ni con un vídeo en marcha: volvería a empezar.
  if (!forzar && [...raiz.querySelectorAll("video")].some((v) => !v.paused)) return;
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
  poner(raiz, titulo, P.datos.proyectos.length ? conRotulo(P.datos.proyectos, fila) : h("p", { class: "pr-vacio" }, "Todavía no tienes ningún proyecto."), nuevo);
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
// Lo primero de la columna: pedir hablando. Lo que hace es de `barra.js`, que abre su panel en este mismo sitio.
function hablar() {
  if (!window.SBNAV) return null;
  const icono = h("span", { class: "pr-mic-ic", "aria-hidden": "true" });
  icono.innerHTML = window.SBNAV.MIC_ICONO;
  return h("button", { class: "pr-mic", type: "button", "data-micro": "", "data-foco": /*id*/"hablar", "aria-haspopup": "dialog", "aria-expanded": "false" },
    icono, h("span", { class: "pr-t" }, h("b", {}, "Hablar con Claude"), h("small", {}, "Toca y pide lo que quieras")));
}
function pintarLado() {
  const feed = elFeed();
  if (!feed || !ancho.matches || !P.datos || !P.datos.proyectos.length) { quitarLado(); return; }
  const n = P.datos.proyectos.length;
  conFoco(lado, () => poner(lado, hablar(), h("h2", {}, "Tus proyectos"),
    h("div", { class: "pr-caja" }, conRotulo(P.datos.resumen.map(proyecto), (p) => h("button", { class: "pr-linea", type: "button", "data-proyecto": p.id, "data-foco": `linea:${p.id}`, onclick: () => irAProyecto(p.id) },
        sello(p), h("span", { class: "pr-t" }, h("b", {}, p.nombre), h("small", {}, p.objetivo ? p.objetivo.titulo : "Ponle un objetivo")), estadoDe(p)))),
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
    if (lista.some(([c, id]) => (c === "config" && ["reparto", "automaticas"].includes(id)) || (c === "circulo" && id === "limites") || c === "tasks" || c === "goals" || c === "sessions" || c === "runs" || c === "scopes" || c === "mazo" || c === "aun_no")) refrescar();
  },
  refrescar,
  nivel: dondeEstoy,
  ponerNivel,
  alAbrir(origen) { if (origen === "barra") volver(); },
});
BandejaExt.alEntrar(() => { visto = null; mirarFeed(); cargar(); });
mirarFeed();
cargar();
})();
