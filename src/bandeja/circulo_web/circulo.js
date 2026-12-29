"use strict";
// El círculo de «En directo»: de un vistazo, dónde está el trabajo. De dentro afuera: cuántas tareas
// hay en curso, los proyectos, quién lleva cada cosa, lo que corre ahora, lo próximo (rayas) y el
// backlog (celdas huecas). Debajo, «Límites por proyecto»: lo que cada uno ha gastado esta semana y su
// tope. La primera mitad es pura (la prueba tests/test_circulo_js.py con Node); la segunda, DOM.
// Lo que escriben los agentes se pinta con textContent; los colores pasan por colorCss.
(function (root) {
  // La geometría y el dibujo son los de `anillos.js`, la pieza común de los círculos.
  const base = typeof module !== "undefined" && module.exports ? require("../web/anillos.js") : root.SBN_CIRCULO;
  const { C, RING, ESTADOS, colorCss, tinta, arco, rejilla, disposicion, nombreCorto } = base;
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : 0);
  const f = (x) => Math.round(x * 100) / 100;

  // La cifra del centro: la del servidor (`enMarcha`, por proyecto); sin ella, las celdas en marcha.
  const centro = (v, filtro, celdas) => (!v.enMarcha ? celdas
    : (filtro.length ? filtro.map((id) => v.enMarcha[id]) : Object.values(v.enMarcha)).reduce((a, b) => a + num(b), 0));
  // Sin ninguna tarea ni nada en marcha no hay nada que dibujar: la vista explica qué hacer.
  const vacio = (v) => !v.tareas.length && !centro(v, [], 0);

  // Los proyectos elegidos (ninguno, todos). Un chip pone o quita el suyo; un gajo deja solo el suyo y, si ya
  // estaba solo, vuelve a todos.
  const conChip = (filtro, id) => (!id ? [] : filtro.includes(id) ? filtro.filter((x) => x !== id) : [...filtro, id]);
  const conGajo = (filtro, id) => (filtro.length === 1 && filtro[0] === id ? [] : [id]);
  // Lo guardado: una lista; antes era un id suelto.
  function leerFiltro(texto) {
    if (!texto) return [];
    try { const v = JSON.parse(texto); if (Array.isArray(v)) return v.filter((x) => typeof x === "string" && x); } catch (_) { /* un id suelto */ }
    return [texto];
  }

  // Frase que lee el círculo: solo cifras que salen de los datos. Las que están en curso ya las dice el centro.
  function lectura(c) {
    const pl = (n, a, b) => `${n} ${n === 1 ? a : b}`;
    if (!(c.r + c.a + c.n + c.b)) return "No hay tareas abiertas.";
    return [
      ...(c.a - (c.sp || 0) > 0 ? [pl(c.a - (c.sp || 0), "espera algo", "esperan algo")] : []),
      ...(c.sp ? [/*tr*/`${c.sp} sin proceso`] : []),
      pl(c.n, "próxima", "próximas"),
      `${c.b} en backlog`,
    ].join(" · ");
  }

  // El rótulo de cada proyecto. Si dos quedarían igual («Proyecto 1» y «Proyecto 2»), su comienzo y su
  // última palabra.
  function rotulos(nombres) {
    const cortos = nombres.map(nombreCorto);
    return new Map(nombres.map((nombre, i) => {
      const w = String(nombre).split(/\s+/).filter(Boolean);
      const repetido = w.length > 1 && cortos.indexOf(cortos[i]) !== cortos.lastIndexOf(cortos[i]);
      return [nombre, repetido ? `${w[0].slice(0, 4)}. ${w[w.length - 1].slice(0, 6)}`.toUpperCase() : cortos[i]];
    }));
  }

  const millones = (n) => `${(Math.round(num(n) * 100) / 100).toLocaleString("es-ES")} M`;

  const API = { nombreCorto, rotulos, RING, ESTADOS, tinta, arco, rejilla, disposicion, lectura, millones, centro, conChip, conGajo, leerFiltro };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h } = root.BandejaExt;
  const { s, leySvg } = base;
  const poner = (el, ...hijos) => el.replaceChildren(...hijos.flat().filter((c) => c !== null && c !== undefined && c !== false));
  const reducido = () => !!(root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const lsGet = (k) => { try { return root.localStorage.getItem(k); } catch (_) { return null; } };
  const lsSet = (k, v) => { try { root.localStorage.setItem(k, v); } catch (_) { /* nada */ } };
  const FILTRO_KEY = "bandeja-circulo-filtro";

  const S = { nodo: null, limites: null, ctx: null, datos: null, filtro: leerFiltro(lsGet(FILTRO_KEY)), huella: "", ultimo: 0, pide: null, error: "", errorLimite: "" };

  async function refrescar(forzar) {
    if (S.pide) return S.pide;
    if (!forzar && Date.now() - S.ultimo < 10000) return null;
    S.pide = (async () => {
      try { S.datos = await api("/api/circulo"); S.error = ""; } catch (_) { S.error = "No llegan los datos."; }
      S.ultimo = Date.now(); S.pide = null;
      pintar(); pintarLimites();
      root.BandejaExt.resumen("circulo-limites");
    })();
    return S.pide;
  }

  function dibujar(v, svgEl, scopes, filtro) {
    const d = disposicion(v.tareas, scopes, S.ctx.quien, filtro);
    const cortos = rotulos(scopes.map((x) => String(x.name)));
    base.dibujar(d, svgEl, {
      px: tam(),
      // Cuántas hay en marcha ahora mismo, la misma cifra que la lista de debajo (con las conversaciones
      // sin tarea, que no tienen celda).
      centro: () => [
        s("circle", { cx: C, cy: C, r: RING.centro[1], class: "cir-centro" }),
        s("text", { x: C, y: C + 6, class: "cir-t cir-num", "text-anchor": "middle" }, String(centro(v, filtro, d.cuentas.r))),
        s("text", { x: C, y: C + 24, class: "cir-t cir-sub", "text-anchor": "middle" }, /*tr*/"en marcha"),
      ],
      claseProyecto: "dxa-pro",
      tipProyecto: (sec) => `${sec.name} · ${sec.total} tareas abiertas`,
      rotuloProyecto: (sec) => cortos.get(sec.name) || nombreCorto(sec.name),
      tipPersona: (p, sec) => `${p.name} en ${sec.name}: ${p.rr.length} en marcha, ${p.n.length} próximas, ${p.b.length} en backlog${p.ocultas ? ` (${p.ocultas} no caben en el dibujo)` : ""}`,
      nombreEstado: (t) => (t.e === "n" ? /*tr*/"próxima" : t.e === "b" ? "backlog" : t.e === "a" ? (t.sp ? /*tr*/"sin proceso" : /*tr*/"espera algo") : /*tr*/"en marcha"),
    });
    return d;
  }

  const tam = () => (S.nodo ? (S.nodo.querySelector(".dxa-fig") || {}).clientWidth || 640 : 640); // px del cuadro

  function armar() {
    const n = h("section", { class: "dxa", "aria-label": "El trabajo en anillos" });
    const fig = h("div", { class: "dxa-fig" });
    fig.append(s("svg", { viewBox: "0 0 1000 1000", class: "dxa-svg", role: "img", "aria-label": "El trabajo por proyecto" }), ...base.capaVuelos());
    n.append(
      h("div", { class: "dxa-top" }, h("div", { class: "dxa-chips", role: "group", "aria-label": "Proyectos" })),
      h("div", { class: "dxa-cuerpo" }, h("div", { class: "dxa-izq" }, base.lineaMovimiento(), fig), h("aside", { class: "dxa-lado" })),
      h("div", { class: "dxa-suelo", "aria-hidden": "true" }));
    n.querySelector(".dxa-mov").hidden = true; // hasta que haya algo que contar
    n.addEventListener("click", alClic);
    n.addEventListener("keydown", (ev) => { // los gajos de proyecto son `role="button"`: Intro y espacio
      if ((ev.key === "Enter" || ev.key === " ") && ev.target.closest("[data-scope]")) { ev.preventDefault(); alClic(ev); }
    });
    return n;
  }
  const q = (sel) => S.nodo.querySelector(sel);

  function pintar() {
    if (!S.nodo || !S.ctx) return;
    const v = S.datos;
    if (!v) {
      poner(q(".dxa-lado"), h("div", { class: S.error ? "dxa-vacio" : "loading local" }, S.error || "Cargando el círculo…"),
        S.error ? h("button", { class: "btn sm", type: "button", "data-cir": "reintentar" }, "Reintentar") : null);
      return;
    }
    if (mov.volando()) { S.pendiente = true; return; } // con el efecto en marcha no se repinta debajo
    S.pendiente = false;
    S.nodo.hidden = vacio(v);
    const huella = JSON.stringify([v.tareas, v.enMarcha, v.proyectos, S.filtro, S.error, tam() < 500]);
    if (huella === S.huella) return;
    const primera = S.huella === "";
    S.huella = huella;
    const todas = disposicion(v.tareas, v.proyectos, S.ctx.quien, []);
    const filtro = S.filtro.filter((id) => todas.sectores.some((x) => x.scope === id));
    const puesto = (id) => (id ? filtro.includes(id) : !filtro.length);
    const mk = (id, nombre, color, n) => h("button", { class: `dxa-chip${puesto(id) ? " on" : ""}`, type: "button", "data-filtro": id, "aria-pressed": String(puesto(id)), title: `${n} tareas abiertas` },
      color ? h("span", { class: "dot", style: `background:${colorCss(color)}` }) : null, h("span", {}, nombre), h("span", { class: "dxa-cc" }, String(n)));
    poner(q(".dxa-chips"), mk("", "Todos", null, todas.total), ...todas.sectores.map((x) => mk(x.scope, x.name, x.color, x.total)));
    const d = dibujar(v, q(".dxa-svg"), v.proyectos, filtro);
    S.disp = d;
    pintarLado(v, d, filtro);
    mov.linea();
    if (primera && !reducido()) q(".dxa-svg").classList.add("emerge");
  }

  function pintarLado(v, d, filtro) {
    const claves = [["run", "En marcha", /*tr*/"color lleno"], ["prox", "Próximas", /*tr*/"rayas"], ["back", "Backlog", /*tr*/"celda hueca"]];
    const leyenda = h("ul", { class: "dxa-ley", "aria-label": "Cómo leer el círculo" },
      ...claves.map(([id, nombre, forma]) => h("li", {}, leySvg(id, 22, 14), h("span", {}, h("b", {}, nombre), ` · ${forma}`))),
      h("li", {}, leySvg("esp", 22, 14), h("span", {}, h("b", {}, "Espera algo"), /*tr*/" · borde rojo")),
      h("li", {}, leySvg("star", 22, 14), h("span", {}, h("b", {}, "Estrella"), /*tr*/" · prioridad 1 (×5: cinco juntas)")));
    const todas = v.tareas.filter((t) => t.x && (!filtro.length || filtro.includes(t.s)));
    const lst = todas.length
      ? h("div", { class: "dxa-estrellas" }, h("h3", {}, todas.length > 8 ? `Estrellas 8 de ${todas.length}` : `Estrellas ${todas.length}`),
        ...todas.slice(0, 8).map((t) => h("button", { class: "dxa-el", type: "button", "data-open": t.i }, h("span", { class: "id" }, t.i), h("span", { class: "tt" }, t.l || t.i))))
      : null;
    poner(q(".dxa-lado"),
      h("p", { class: "dxa-lectura" }, lectura(d.cuentas)),
      leyenda, lst);
  }
  function alClic(ev) {
    const ch = ev.target.closest(".dxa-chip"), sec = ev.target.closest("[data-scope]");
    if (ch || sec) {
      const id = ch ? ch.dataset.filtro : sec.dataset.scope;
      // Uno elegido que hoy no tiene tareas no tiene chip: no puede contar sin verse.
      const vistos = S.filtro.filter((x) => q(`.dxa-chip[data-filtro="${CSS.escape(x)}"]`));
      const fila = q(".dxa-chips"), x = fila.scrollLeft;
      mov.saltar(); S.filtro = ch ? conChip(vistos, id) : conGajo(vistos, id); lsSet(FILTRO_KEY, JSON.stringify(S.filtro)); pintar();
      fila.scrollLeft = x; // en el móvil la fila se desplaza: elegir otro no la devuelve al principio
      const b = q(`.dxa-chip[data-filtro="${CSS.escape(id)}"]`);
      if (b) b.focus({ preventScroll: true });
    } else if (ev.target.closest('[data-cir="reintentar"]')) refrescar(true);
    else if (ev.target.closest('[data-dxa="repetir"]')) mov.repetir();
  }

  const mov = base.movimiento({
    api, clave: "bandeja-circulo-visita", url: (desde) => `/api/circulo/movimientos?desde=${desde}`,
    nodo: () => S.nodo, disp: () => S.disp, filtro: () => S.filtro, px: tam, siempre: false,
    color: (id) => ((S.datos.proyectos.find((x) => x.id === id) || {}).color),
    refrescar: () => refrescar(false), alAcabar: () => { if (S.pendiente) pintar(); },
  });

  // --- límites por proyecto ------------------------------------------------------------------------
  function resumenLimites() {
    const v = S.datos;
    if (!v) return "";
    const n = v.conLimite.filter((p) => p in v.limites);
    const llenos = n.filter((p) => (v.consumo[p] || 0) >= v.limites[p]).length;
    return !n.length ? "sin límites" : `${n.length} con límite${llenos ? ` · ${llenos} al tope` : ""}`;
  }
  async function guardar(pid, limite) {
    try {
      S.datos = await api(`/api/circulo/limites/${encodeURIComponent(pid)}`, { metodo: "PUT", cuerpo: { limite } });
      S.errorLimite = "";
    } catch (_) { S.errorLimite = "No se pudo guardar el límite."; }
    pintarLimites();
    root.BandejaExt.resumen("circulo-limites");
  }
  function fila(p) {
    const campo = h("input", { class: "cir-lim", type: "number", min: "0", step: "0.1", inputmode: "decimal", "data-lim": p.id, placeholder: "sin límite", "aria-label": `Límite semanal de ${p.name}, en millones de tokens` });
    campo.addEventListener("change", () => {
      const texto = campo.value.trim();
      if (campo.validity.badInput || (texto && !(Number(texto) >= 0))) { S.errorLimite = "Escribe un número de 0 en adelante."; pintarLimites(); return; }
      guardar(p.id, texto ? Number(texto) : null);
    });
    return h("li", { class: "cir-fila", "data-pid": p.id },
      h("span", { class: "cir-nom" }, h("span", { class: "dot", style: `background:${colorCss(p.color)}` }), h("span", {}, p.name)),
      h("label", { class: "cir-campo" }, campo, h("span", {}, "M")),
      h("span", { class: "cir-barra", "aria-hidden": "true" }, h("i", { style: `background:${colorCss(p.color)}` })),
      h("span", { class: "cir-dato" }));
  }
  function actualizarFila(li, v, p) {
    const gastado = v.consumo[p.id] || 0, limite = v.limites[p.id], hay = limite !== undefined;
    const total = Object.values(v.consumo).reduce((a, b) => a + b, 0);
    const lleno = hay && gastado >= limite;
    const pct = hay ? (limite ? Math.min(100, (gastado / limite) * 100) : 100) : total ? (gastado / total) * 100 : 0;
    const campo = li.querySelector("input"), valor = hay ? String(limite) : "";
    // El campo en el que se está escribiendo no se toca.
    if (campo !== document.activeElement && campo.value !== valor) campo.value = valor;
    li.classList.toggle("lleno", lleno);
    li.querySelector("i").style.width = `${f(pct)}%`;
    li.querySelector(".cir-dato").textContent = lleno ? `${millones(gastado)} de ${millones(limite)} · al tope: no lanza nada más` : hay ? `${millones(gastado)} de ${millones(limite)}` : `${millones(gastado)}${total ? ` · ${Math.round(pct)} % del total` : ""}`;
  }
  function pintarLimites() {
    const n = S.limites, v = S.datos;
    if (!n || !n.isConnected) return;
    if (!v) { poner(n, h("div", { class: S.error ? "dxa-vacio" : "loading local" }, S.error || "Cargando…")); return; }
    const propios = v.proyectos.filter((p) => v.conLimite.includes(p.id));
    const ids = JSON.stringify(propios.map((p) => [p.id, p.name, p.color]));
    if (!n.querySelector(".cir-error") || n.dataset.ids !== ids) {
      n.dataset.ids = ids;
      poner(n,
        h("p", { class: "cir-nota cir-semana" }),
        h("p", { class: "cir-error", role: "alert" }),
        propios.length ? h("ul", { class: "cir-lista" }, ...propios.map(fila)) : h("p", { class: "dxa-vacio" }, "Añade un proyecto para ponerle un límite."),
        h("p", { class: "cir-nota" }, "Al llegar al límite no se envía nada más a Claude en ese proyecto. Lo que ya está en marcha termina, así que varias conversaciones a la vez pueden pasarse. Solo cuenta lo que gastas desde esta app."));
    }
    const fin = new Date(v.semana.fin).toLocaleString("es-ES", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
    n.querySelector(".cir-semana").textContent = `Millones de tokens a la semana (Opus cuenta doble; lo releído de caché, casi nada). Se renueva el ${fin}.`;
    const error = n.querySelector(".cir-error");
    error.textContent = S.errorLimite; error.hidden = !S.errorLimite;
    propios.forEach((p) => actualizarFila(n.querySelector(`.cir-fila[data-pid="${CSS.escape(p.id)}"]`), v, p));
  }

  // Si otra extensión ya pinta su propio círculo (`SBN_ANILLOS`), este no se pinta: no sale dos veces.
  const otro = () => !!root.SBN_ANILLOS;
  root.BandejaExt.seccion("directo", {
    id: "circulo",
    orden: 20, // sin `titulo`: se ve al entrar, encima del resumen
    montar(donde, ctx) {
      if (otro()) { donde.remove(); return; }
      donde.classList.add("dxa-host");
      // En el círculo, el nombre entero si es corto («CLAUDE» y no «C»).
      S.ctx = { quien: (w, sc) => { const n = ctx.quien(w, sc); return w !== "yo" && n.name.length <= 8 ? { name: n.name, sigla: n.name } : n; } };
      if (!S.nodo) S.nodo = armar();
      donde.replaceChildren(S.nodo);
      pintar();
      refrescar(false);
      if (!S.reloj) S.reloj = setInterval(mov.vigilar, 500);
    },
    refrescar() { if (S.nodo && S.nodo.isConnected) refrescar(true); },
    cambios(lista) { if (S.nodo && S.nodo.isConnected && (lista || []).some(([c]) => c === "tasks" || c === "runs")) refrescar(false); },
  });
  if (!otro()) {
    root.BandejaExt.seccion("directo", {
      id: "circulo-limites",
      titulo: "Límites por proyecto",
      orden: 30,
      resumen: resumenLimites,
      ocupado: () => !!(S.limites && S.limites.contains(document.activeElement) && document.activeElement.tagName === "INPUT"),
      montar(donde) { S.limites = h("div", { class: "cir-limites" }); donde.append(S.limites); pintarLimites(); refrescar(false); },
    });
  }
})(typeof window !== "undefined" ? window : globalThis);
