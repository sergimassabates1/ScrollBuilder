"use strict";
// «Te esperan a ti»: lo que solo tú puedes hacer en «En directo», con lo que frena y desde cuándo.
// Va debajo del círculo (que solo lleva trabajo de la IA). Cada fila es la común de «En directo» (`SBT.fila`):
// qué es, cuántas tareas bloquea (directa o indirectamente), desde cuándo espera y la ✕ para cancelarla. El orden lo da
// el servidor (prioridad, lo que más bloquea, antigüedad); la prioridad se cambia en la ficha.
// La primera mitad es pura (la prueba tests/test_directo_humano_js.py con Node); la segunda, DOM. Los textos que escriben
// los agentes los escapa quien pinta la fila (el paquete) y los colores pasan por colorCss.
(function (root) {
  const VISIBLES = 8;

  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : 0);
  const colorCss = (c, d = "#8f98a6") => (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(c || "")) ? String(c) : d);
  const plural = (n, a, b) => `${n} ${n === 1 ? a : b}`;

  const textoBloquea = (n) => (n > 0 ? /*tr*/`bloquea ${plural(n, "tarea", "tareas")}` : "no frena nada");
  const textoDias = (d) => (num(d) < 1 ? "desde hoy" : `hace ${plural(num(d), "día", "días")}`);
  // Cuánto trabajo de IA está parado esperándote en total: `frenan` viene del servidor (cada tarea una sola vez).
  // `fuera`: lo que el Feed cuenta y no está en esta lista (preguntas de un chat, imágenes…): nunca «Nada» con el Feed lleno.
  const resumen = (lista, frenan, fuera = 0) => {
    const o = num(fuera);
    if (!lista.length) {
      if (o > 0) return o === 1 ? /*tr*/`${o} cosa te espera en el Feed` : /*tr*/`${o} cosas te esperan en el Feed`;
      return "Nada te espera: la IA no está parada por ti.";
    }
    const f = num(frenan);
    // Con algo más en el Feed, la cuenta va corta: tiene que caber entera en el móvil (lo que frena ya lo dice cada fila).
    if (o > 0) return /*tr*/`${lista.length} aquí y ${o} más en el Feed`;
    return `${plural(lista.length, "cosa te espera", "cosas te esperan")} · ${f ? /*tr*/`frenan ${plural(f, "tarea de IA", "tareas de IA")}` : "no frenan nada de la IA"}`;
  };
  // El enlace de la primera pantalla, en la columna del círculo: avisa de que algo te espera y baja al panel.
  const textoEnlace = (n, frenan) => {
    if (!n) return "";
    const f = num(frenan);
    const espera = n === 1 ? /*tr*/`${n} te espera a ti` : /*tr*/`${n} te esperan a ti`;
    const frena = !f ? "" : f === 1 ? /*tr*/` · frena ${f} tarea de IA` : /*tr*/` · frenan ${f} tareas de IA`;
    return `${espera}${frena} ↓`;
  };

  const API = { VISIBLES, textoBloquea, textoDias, resumen, textoEnlace, colorCss };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h } = root.BandejaExt;
  const REFRESCO_MS = 30000;
  const LIMITE_MS = 20000; // como en directo-runs.js: una petición colgada no deja la lista congelada
  const reducido = () => !!(root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const S = { nodo: null, ctx: null, lista: null, pedido: false, frenan: 0, error: "", ultimo: 0, pide: null, todas: false, timer: null, enlaceEl: null, ultEnlace: false };

  async function cargar() {
    try {
      const r = await api("/api/directo/humanas", { limiteMs: LIMITE_MS });
      S.lista = Array.isArray(r.t) ? r.t : []; S.frenan = num(r.frenan_total); S.error = ""; S.ultimo = Date.now();
    } catch (e) { S.error = "No llegan las tareas que te esperan."; }
  }
  async function refrescar(forzar) {
    if (S.pide) return forzar ? S.pide.then(() => refrescar(true)) : S.pide; // lo pedido antes de un cambio no sirve
    if (!forzar && Date.now() - S.ultimo < 10000) return null;
    S.pide = (async () => {
      await cargar(); S.pide = null;
      if (root.BandejaExt.resumen) root.BandejaExt.resumen("humano");
      if (S.nodo && S.nodo.isConnected) pintar();
    })();
    return S.pide;
  }

  function armar() {
    const n = h("section", { class: "dxh", "aria-label": "Tareas que te esperan a ti" });
    n.addEventListener("click", alClic);
    n.addEventListener("focusin", () => { S.ultEnlace = false; }); // el foco ya está en el panel (p. ej. tras «bajar»): el enlace de arriba no debe recuperarlo
    n.addEventListener("pointerdown", (ev) => { if (!(ev.target.closest && ev.target.closest("button"))) S.ultEnlace = false; }); // un clic en vacío quita el foco a propósito
    const fuera = (ev) => { if (S.nodo && !S.nodo.contains(ev.target) && !(S.enlaceEl && S.enlaceEl.contains(ev.target))) S.ultEnlace = false; };
    document.addEventListener("focusin", fuera);
    document.addEventListener("pointerdown", fuera);
    return n;
  }
  const color = (id) => {
    const sc = (S.ctx && S.ctx.scopes ? S.ctx.scopes() : []).find((x) => x.id === id);
    return sc ? colorCss(sc.color) : "#8f98a6";
  };
  const nombreScope = (id) => {
    const sc = (S.ctx && S.ctx.scopes ? S.ctx.scopes() : []).find((x) => x.id === id);
    return sc ? sc.name : id;
  };

  function fila(x) {
    const linea = [x.pregunta ? "te pregunta" : "", textoBloquea(num(x.bloquea)), textoDias(x.dias)].filter(Boolean).join(" · ");
    return h("li", { class: `dxh-fila${x.pregunta ? " preg" : ""}`, "data-id": x.id },
      root.SBT.fila({ lista: "humano", id: x.id, titulo: x.titulo || x.id, color: color(x.s), nombre: nombreScope(x.s), icono: x.pregunta ? "blocked-question" : "frontier", linea, cancela: true }));
  }

  const enElFeed = () => (S.lista && root.BandejaExt.pendientesFuera ? Math.max(0, root.BandejaExt.pendientesFuera(new Set(S.lista.map((x) => x.id)))) : 0);

  function pintar() {
    if (root.BandejaExt.resumen) root.BandejaExt.resumen("humano");
    if (!S.nodo) return;
    const n = S.nodo;
    const lista = S.lista;
    const cab = h("div", { class: "dxh-cab" }, h("h2", { class: "dxh-h", tabindex: "-1" }, "Te esperan a ti"));
    if (lista === null) {
      n.replaceChildren(cab, h("div", { class: S.error ? "dxh-vacio" : "loading local" }, S.error || "Cargando…"), S.error ? h("button", { class: "btn sm", type: "button", "data-dxh": "reintentar" }, "Reintentar") : null);
      enlace();
      return;
    }
    const verTodas = S.todas || lista.length <= VISIBLES + 1;
    const vistas = verTodas ? lista : lista.slice(0, VISIBLES);
    const hijos = [cab]; // el resumen ya está en la línea plegada
    const fuera = enElFeed();
    if (!lista.length && !S.error && !fuera) hijos.push(h("p", { class: "dxh-vacio" }, "Aquí saldrá lo que solo tú puedas hacer: una pregunta de Claude o una tarea puesta a tu nombre."));
    if (S.error) hijos.push(h("p", { class: "dxh-err", role: "status" }, S.error, " ", h("button", { class: "btn sm", type: "button", "data-dxh": "reintentar" }, "Reintentar")));
    if (lista.length) {
      hijos.push(h("ol", { class: "dxh-lista" }, ...vistas.map(fila)));
      if (!verTodas) hijos.push(h("button", { class: "btn sm dxh-mas", type: "button", "data-dxh": "todas" }, `Ver las ${lista.length - VISIBLES} restantes`));
      else if (S.todas && lista.length > VISIBLES + 1) hijos.push(h("button", { class: "btn sm dxh-mas", type: "button", "data-dxh": "pocas" }, "Ver solo las primeras"));
    }
    if (fuera) hijos.push(h("button", { class: "btn sm dxh-mas", type: "button", "data-dxh": "feed" }, "Abrir el Feed"));
    n.replaceChildren(...hijos.filter(Boolean));
    enlace();
  }

  // El enlace «N te esperan a ti · frenan N tareas de IA ↓» tras la leyenda del círculo (el panel va debajo). Es UN solo botón que se reutiliza
  // (para no perder el foco): cada repintado cambia solo su texto, así el foco del teclado no se pierde. quien pinte el círculo con `.dxa-pie`
  // lo llama tras pintar la leyenda (`enlace`). Sin nada que te espere, no existe.
  function nodoEnlace() {
    if (!S.lista || !S.lista.length) { if (S.enlaceEl) { S.enlaceEl.remove(); } return null; }
    if (!S.enlaceEl) {
      const b = h("button", { class: "dxh-enlace", type: "button" });
      b.addEventListener("click", bajar); // vive fuera del panel: no le llega el clic delegado de `alClic`
      b.addEventListener("focusin", () => { S.ultEnlace = true; });
      S.enlaceEl = b;
    }
    const txt = textoEnlace(S.lista.length, S.frenan);
    if (S.enlaceEl.textContent !== txt) S.enlaceEl.textContent = txt;
    return S.enlaceEl;
  }
  function enlace() {
    for (const x of document.querySelectorAll(".dxh-enlace")) if (x !== S.enlaceEl) x.remove();
    const b = nodoEnlace();
    const ley = document.querySelector(".dxa-pie .dxa-ley");
    if (!b || !ley) { if (b) b.remove(); return; }
    if (ley.nextSibling !== b) ley.after(b); // ya está en su sitio: no se toca (moverlo le quitaría el foco)
    // Si la vista entera se repintó (el botón es el mismo pero estuvo fuera del documento), el foco vuelve a él.
    if (S.ultEnlace && (!document.activeElement || document.activeElement === document.body)) b.focus({ preventScroll: true });
  }
  function bajar() {
    const pliegue = document.getElementById("dx-sec-humano");
    if (pliegue && !pliegue.open) { pliegue.open = true; setTimeout(bajar, 60); return; } // se monta al abrirse
    const host = document.querySelector(".dxh-host");
    if (!host) return;
    host.scrollIntoView({ behavior: reducido() ? "auto" : "smooth", block: "start" });
    const t = (pliegue && pliegue.querySelector("summary")) || host.querySelector(".dxh-h");
    if (t) t.focus({ preventScroll: true });
  }

  function alClic(ev) {
    const b = ev.target.closest("[data-dxh]");
    if (!b) return;
    const a = b.dataset.dxh;
    if (a === "todas") { S.todas = true; pintar(); }
    else if (a === "pocas") { S.todas = false; pintar(); }
    else if (a === "reintentar") refrescar(true);
    else if (a === "feed") root.BandejaExt.irA("bandeja");
  }

  // Lo llama la sección de «En directo» (`BandejaExt.seccion`) tras cada repintado de la vista: el nodo persiste; los datos se piden como mucho cada 10 s.
  function montar(hueco, ctx) {
    if (!hueco) return;
    S.ctx = ctx;
    if (!S.nodo) S.nodo = armar();
    if (S.nodo.parentNode !== hueco) hueco.replaceChildren(S.nodo);
    pintar();
    refrescar(false);
    if (!S.timer) S.timer = setInterval(() => { if (S.nodo && S.nodo.isConnected) refrescar(true); }, REFRESCO_MS);
  }
  root.SBN_HUMANO = { montar, enlace, recargar: () => refrescar(true), _puro: API };
  root.BandejaExt.seccion("directo", {
    id: "humano",
    orden: 25, // la primera línea de la lista plegada, con el mismo formato que las demás
    titulo: "Te esperan a ti",
    resumen: () => {
      if (!S.lista && !S.pedido) { S.pedido = true; refrescar(false); } // plegada no se monta: el dato de su línea se pide ya
      return S.lista ? resumen(S.lista, S.frenan, enElFeed()) : "";
    },
    montar(donde, ctxVista) {
      if (!donde) return;
      donde.classList.add("dxh-host");
      montar(donde, ctxVista);
    },
    refrescar: () => refrescar(true),
  });
})(typeof window !== "undefined" ? window : globalThis);
