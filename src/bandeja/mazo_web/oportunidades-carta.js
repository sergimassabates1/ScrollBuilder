// Las «Oportunidades» (`oportunidades.py`): una carta del Feed por propuesta, con su prueba, y su sección de Ajustes
// (cada cuánto se busca, apagado de serie; en qué proyectos, con qué modelo, «Buscar ahora» y deshacer lo
// contestado). Lo carga `cartas.js`; los datos de las cartas son `oportunidades` de `/api/bandeja`. textContent siempre.
"use strict";

(() => {
  (window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => {
    const PRUEBA = [["creo", "Qué creo"], ["hago", "Qué haces"], ["cuento", "Qué cuentas"], ["cuantos", "Cuántos hacen falta"], ["dias", "En cuántos días"], ["dejo", "Cuándo lo dejas"]];
    const responder = (ctx, c, respuesta, texto) => ({
      texto,
      commit: (s) => ctx.apiSeguro("/api/oportunidades/responder", { metodo: "POST", cuerpo: { id: c.dato.id, respuesta }, etiqueta: "Respuesta", seguir: s }),
      inverso: () => ctx.apiSeguro("/api/oportunidades/deshacer", { metodo: "POST", cuerpo: { id: c.dato.id }, etiqueta: "Deshacer" }),
    });

    api.tipo({
      id: "oportunidad", nombre: "Oportunidad", sello: "#ff6a4d", detalle: "Algo nuevo que probar en un proyecto", respuestas: ["Hacer la prueba", "No me interesa"],
      fuentes: [{ clave: "oportunidades", fuente: "oportunidad" }],
      carta: (it) => ({
        titulo: String(it.titulo),
        texto: [it.idea, it.porque, it.arriesgada ? "Es arriesgada: lo normal es que no salga." : ""].filter(Boolean).join(" "),
        filas: PRUEBA.filter(([k]) => it.prueba[k]).map(([k, rotulo]) => ({ k: rotulo, v: String(it.prueba[k]) })),
        // Lo que se acepta se lee sin desplegar
        aLaVista: it.prueba.hago ? { k: "Qué haces", v: String(it.prueba.hago) } : null,
        detalle: [], medios: [], pasos: [], cifras: [], sesion: null, tarea: null,
      }),
      respuestasDe: () => [{ id: "probar", label: "Hacer la prueba", primaria: true }, { id: "no", label: "No me interesa" }],
      ui: {
        sinComentar: true,
        sinAcciones: true,
        izquierda: "No me interesa.",
        accion: (ctx, J, c, r) => responder(ctx, c, r.id, r.id === "probar" ? "Prueba en la cola" : "Descartada"),
        descartar: (ctx, J, c) => responder(ctx, c, "no", "Descartada"),
        masTarde: () => true,
      },
    });
  });
})();

// Ajustes › «Oportunidades»
(function () {
  const { api, h, poner } = window.SBN;
  const CADA = [["nunca", "Nunca"], [/*id*/"semanal", "Cada semana"], ["diaria", "Cada día"]];
  const MODELOS = { haiku: "Haiku", sonnet: "Sonnet", opus: "Opus" };
  const RONDA = {
    pausa: "En pausa: no se busca.", pausa_proyecto: "En pausa: no se busca.", limite: "Estabas en el límite de la semana: no se buscó.",
    sin_dato: "Sin el dato de uso de tu suscripción: no se buscó.", sin_contestar: "Tiene 3 sin contestar en el Feed: no se buscan más.",
    hueco: "Ya hay sitio para más propuestas en el Feed.",
  };
  const S = { datos: null, guardando: false, aviso: "", espera: null };
  const nodo = h("section", { class: "pm op", "aria-label": "Oportunidades", hidden: true });

  async function mandar(ruta, metodo, cuerpo) {
    if (S.guardando) return;
    S.guardando = true; S.aviso = ""; pintar();
    try { S.datos = await api(ruta, { metodo, ...(cuerpo ? { cuerpo } : {}) }); }
    catch (e) { S.aviso = e.status === 0 ? "Sin conexión con el PC: no se ha guardado" : e.message || "No se pudo guardar."; }
    S.guardando = false; pintar();
  }

  function deLaUltima(r) {
    if (!r) return "Aún no se ha buscado.";
    const cuando = new Date(r.at).toLocaleDateString("es-ES", { day: "numeric", month: "long" });
    if (r.frenada) return RONDA[r.frenada] || "";
    if (r.error) return `El ${cuando} falló. No se reintenta hasta la siguiente vez.`;
    if (!r.nuevas) return `El ${cuando} no encontró nada nuevo.`;
    return r.nuevas === 1 ? `El ${cuando}: 1 propuesta.` : `El ${cuando}: ${r.nuevas} propuestas.`;
  }

  function gasto(d) {
    if (!d.estimacion) return "Elige algún proyecto para buscar.";
    const miles = Math.max(1, Math.round(d.estimacion / 1000));
    return `Cada vez gasta unos ${miles} mil tokens de tu suscripción con ${MODELOS[d.modelo]}. Sale en «Consumo» como «Oportunidades».`;
  }

  const grupo = (rotulo, opciones, puesto, al) => h("div", { class: "seg", role: "radiogroup", "aria-label": rotulo },
    ...opciones.map(([v, texto]) => h("button", {
      type: "button", role: "radio", class: v === puesto ? "on" : "", "aria-checked": String(v === puesto),
      "aria-disabled": String(S.guardando), onclick: () => { if (v !== puesto) al(v); },
    }, texto)));

  function fila(d, p) {
    const elegidos = d.proyectos.filter((x) => x.elegido !== (x.id === p.id)).map((x) => x.id);
    return h("li", { class: "au-fila" },
      h("span", { class: "au-txt" }, h("b", {}, p.nombre), p.elegido ? h("small", {}, deLaUltima(p.ronda)) : null),
      h("button", {
        type: "button", role: "switch", class: "au-sw" + (p.elegido ? " on" : ""), "aria-checked": String(p.elegido),
        "aria-label": `Buscar en ${p.nombre}`, "aria-disabled": String(S.guardando), onclick: () => mandar("/api/oportunidades", "PUT", { proyectos: elegidos }),
      }, h("span", { class: "au-pista", "aria-hidden": "true" }, h("i", {}))));
  }

  function contestada(p) {
    return h("li", { class: "au-fila" },
      h("span", { class: "au-txt" }, h("b", {}, p.titulo), h("small", {}, p.respuesta === "no" ? "Descartada" : `En el tablero: ${p.tarea}`)),
      h("button", { type: "button", class: "btn sm", "aria-label": `Deshacer: ${p.titulo}`, "aria-disabled": String(S.guardando), onclick: () => mandar("/api/oportunidades/deshacer", "POST", { id: p.id }) }, "Deshacer"));
  }

  function pintar() {
    const d = S.datos;
    nodo.hidden = !d || !d.disponible;
    if (nodo.hidden) return;
    poner(nodo, ...[h("h2", {}, "Oportunidades"),
      h("p", { class: "pm-sub" }, "Claude busca cosas nuevas que probar y te las deja en el Feed, con una prueba barata. No publica nada ni escribe a nadie."),
      grupo("Cada cuánto se busca", CADA, d.frecuencia, (v) => mandar("/api/oportunidades", "PUT", { frecuencia: v })),
      grupo("Con qué modelo", d.modelos.map((m) => [m, MODELOS[m] || m]), d.modelo, (v) => mandar("/api/oportunidades", "PUT", { modelo: v })),
      h("ul", { class: "au-lista" }, ...d.proyectos.map((p) => fila(d, p))),
      h("p", { class: "pm-nota" }, gasto(d)),
      h("button", { type: "button", class: "btn sm", disabled: d.buscando || !d.estimacion, "aria-disabled": String(S.guardando), onclick: () => mandar("/api/oportunidades/buscar", "POST", {}) }, d.buscando ? "Buscando…" : "Buscar ahora"),
      S.aviso ? h("p", { class: "pm-aviso mal", role: "alert" }, S.aviso) : null,
      d.contestadas.length ? h("ul", { class: "au-lista" }, ...d.contestadas.map(contestada)) : null,
    ].filter(Boolean));
    // Mientras busca, se mira cada poco hasta que acaba
    clearTimeout(S.espera);
    if (d.buscando) S.espera = setTimeout(cargar, 3000);
  }

  async function cargar() {
    try { S.datos = await api("/api/oportunidades"); }
    catch (_) { /* un núcleo sin esta ruta o sin conexión: queda lo que hubiera */ }
    pintar();
  }

  const SBAJ = window.SBAJ;
  if (SBAJ && SBAJ.nodo) {
    const montar = SBAJ.montar;
    SBAJ.montar = (donde) => {
      montar.call(SBAJ, donde);
      // Junto a «Rumbo»: llegue antes uno u otro, detrás de «Tareas automáticas»
      const junto = SBAJ.nodo.querySelector(".ru") || SBAJ.nodo.querySelector(".au");
      if (!nodo.isConnected) { if (junto) junto.after(nodo); else SBAJ.nodo.append(nodo); }
      cargar();
    };
  }
})();
