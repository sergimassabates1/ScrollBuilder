"use strict";
// La estación de «En directo», bajo el círculo, en un solo dibujo: lo que corre a la vez son vías paralelas que
// se juntan en una, donde los cambios hacen fila hasta estar en vivo. Sin leyendas: se toca un punto y debajo se
// lee qué es. Datos: /api/vias. La primera mitad es pura (la prueba tests/test_directo_vias_js.py con Node); la
// segunda, DOM. Los títulos los escriben los agentes: textContent siempre y los colores pasan por colorCss (CSP).
(function (root) {
  const VIAS_MAX = 6; // vías paralelas dibujadas; el resto, al tocar la cifra
  const FILA_MAX = 5; // puntos en la vía única; ídem
  const PASO = 30; // entre punto y punto de la fila
  const CARRIL = 22; // entre vía y vía
  // De la más lejos de salir a la más cerca: es el orden de izquierda a derecha en la vía única.
  const ORDEN = [/*id*/"revision", /*id*/"lista", /*id*/"probando", /*id*/"sin_instalar"];
  const colorCss = (c, d = "#8f98a6") => (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(c || "")) ? String(c) : d);
  const mismoDia = (at, ahora) => {
    const d = new Date(at);
    return !Number.isNaN(d.getTime()) && d.toDateString() === ahora.toDateString();
  };
  // Minutos entre dos momentos; sin fecha legible, null.
  const minutos = (desde, hasta) => {
    const m = Math.floor((new Date(hasta).getTime() - new Date(desde || NaN).getTime()) / 60000);
    return Number.isNaN(m) ? null : Math.max(0, m);
  };
  // En el dibujo caben tres letras: «12m», «3h», «2d».
  const corto = (m) => (m === null ? "" : m < 60 ? `${m}m` : m < 2880 ? `${Math.floor(m / 60)}h` : `${Math.floor(m / 1440)}d`);
  const largo = (m) => (m === null ? "" : m < 60 ? `${m} min` : m < 2880 ? `${Math.floor(m / 60)} h` : `${Math.floor(m / 1440)} d`);

  function estacion(v, ahora) {
    const cambios = (v && v.cambios) || [];
    const de = (id) => cambios.filter((c) => c.estacion === id);
    const con = (c, hasta) => ({ ...c, min: minutos(c.desde, hasta || ahora) });
    // En la vía, a la derecha lo que antes sale: dentro de cada estación, el que entró primero.
    const fila = ORDEN.flatMap((id) => de(id).reverse()).map((c) => con(c));
    return {
      paralelo: ((v && v.paralelo) || []).map((c) => con(c)),
      serie: ((v && v.serie) || []).map((c) => con(c)),
      cola: !!(v && v.cola),
      fila,
      apartados: de(/*id*/"apartado").map((c) => con(c)),
      vivo: de(/*id*/"vivo").filter((c) => mismoDia(c.at, ahora)).map((c) => con(c, c.at)),
    };
  }

  // Dónde va cada cosa, en un lienzo de 360 de ancho: las vías a la izquierda, la fila a la derecha.
  function plano(e) {
    const n = Math.min(e.paralelo.length, VIAS_MAX);
    const filas = Math.max(n, 3);
    const cy = 44 + ((filas - 1) * CARRIL) / 2;
    const carriles = Array.from({ length: n }, (_, i) => cy + (i - (n - 1) / 2) * CARRIL);
    const puntos = e.fila.slice(-FILA_MAX);
    const xs = puntos.map((_, i) => 286 - (puntos.length - 1 - i) * PASO);
    const pie = 44 + (filas - 1) * CARRIL + 30;
    return { carriles, cy, puntos, xs, pie, alto: pie + 6 };
  }

  const API = { estacion, plano, corto, largo, VIAS_MAX, FILA_MAX };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h } = root.BandejaExt;
  const S = { nodo: null, datos: null, huella: "", ultimo: 0, pide: null, error: "", elegido: "" };
  const NOMBRES = {
    corre: /*tr*/"En marcha", revision: /*tr*/"Por revisar", lista: /*tr*/"En fila", probando: /*tr*/"Probando",
    sin_instalar: /*tr*/"Por instalar", vivo: /*tr*/"En vivo hoy", apartado: /*tr*/"Apartado", serie: /*tr*/"Espera a otra tarea",
  };

  async function refrescar(forzar) {
    if (S.pide || (!forzar && Date.now() - S.ultimo < 10000)) return S.pide;
    S.pide = (async () => {
      try { S.datos = await api("/api/vias"); S.error = ""; } catch (_) { S.error = "No llegan los datos."; }
      S.ultimo = Date.now(); S.pide = null;
      pintar();
    })();
    return S.pide;
  }

  function s(tag, attrs, ...hijos) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    el.append(...hijos.filter((x) => x !== null && x !== undefined));
    return el;
  }
  const texto = (x, y, clase, valor, ancla) => s("text", { x, y, class: clase, "text-anchor": ancla || "middle" }, String(valor));
  const tinte = (el, prop, color) => { el.style[prop] = colorCss(color); return el; };

  // Algo que se toca: abre debajo la lista de lo que representa.
  function boton(clave, nombre, ...hijos) {
    const g = s("g", { class: `vias-toca${S.elegido === clave ? " on" : ""}`, role: "button", tabindex: "0", "aria-label": nombre, "aria-pressed": String(S.elegido === clave), "data-clave": clave }, s("title", {}, nombre), ...hijos);
    const elegir = () => {
      S.elegido = S.elegido === clave ? "" : clave; S.huella = ""; pintar();
      const otro = S.nodo.querySelector(`[data-clave="${CSS.escape(clave)}"]`);
      if (otro) otro.focus({ preventScroll: true });
    };
    g.addEventListener("click", elegir);
    g.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); elegir(); } });
    return g;
  }

  function dibujo(e, p, grupos) {
    const svg = s("svg", { viewBox: `0 0 360 ${p.alto}`, class: "vias-dibujo" });
    const poner = (...x) => svg.append(...x);
    const abre = (clave, items, nombre, ...hijos) => { grupos.set(clave, items); return boton(clave, nombre, ...hijos); };
    const zona = (x, y, w, alto) => s("rect", { class: "vias-diana", x, y, width: w, height: alto, rx: 8 });
    const cuantas = (x, ancla, n, pie) => s("text", { x, y: 20, "text-anchor": ancla }, s("tspan", { class: "vias-num" }, String(n)), s("tspan", { class: "vias-pie", dx: 4 }, pie));
    const de = (items, donde) => items.map((c) => ({ ...c, donde }));

    // Izquierda: una vía por cada trabajo en marcha y cuánto lleva.
    poner(abre("corre", de(e.paralelo, "corre"), `${e.paralelo.length} a la vez`, zona(0, 2, 110, 24), cuantas(4, "start", e.paralelo.length, /*tr*/"a la vez")));
    e.paralelo.slice(0, VIAS_MAX).forEach((c, i) => {
      const y = p.carriles[i];
      const via = tinte(s("path", { class: "vias-via", d: e.cola ? `M4 ${y}H64C100 ${y} 100 ${p.cy} 140 ${p.cy}` : `M4 ${y}H350` }), "stroke", c.color);
      const bola = tinte(s("circle", { class: `vias-bola r${i % 4}`, cx: 14, cy: y, r: 6 }), "fill", c.color);
      poner(via, abre(`corre${i}`, de([c], "corre"), `${c.proyecto}: ${c.titulo}`, zona(2, y - 11, 66, 22), bola,
        s("rect", { class: "vias-fondo", x: 37, y: y - 8, width: 28, height: 16 }), texto(64, y + 4, "vias-pie", corto(c.min), "end")));
    });
    if (e.serie.length) {
      poner(abre("serie", de(e.serie, "serie"), `${e.serie.length} esperan a que otra tarea termine`,
        zona(0, p.pie - 16, 110, 22), texto(4, p.pie, "vias-pie", `○–○ ${e.serie.length} en serie`, "start")));
    }
    if (!e.cola) return svg;

    // Derecha: la vía única, su fila y lo que ya está en vivo.
    poner(s("path", { class: "vias-tronco", d: `M140 ${p.cy}H320` }));
    if (e.fila.length) poner(abre("fila", e.fila.map((c) => ({ ...c, donde: c.estacion })), `${e.fila.length} en fila`,
      zona(166, 2, 90, 24), cuantas(210, "middle", e.fila.length, /*tr*/"en fila")));
    p.puntos.forEach((c, i) => {
      const x = p.xs[i], y = p.cy;
      const punto = tinte(s("circle", { class: `vias-punto ${c.estacion}`, cx: x, cy: y, r: 8 }), c.estacion === "revision" ? "stroke" : "fill", c.color);
      const aro = c.estacion === "probando" ? tinte(s("circle", { class: "vias-aro", cx: x, cy: y, r: 12 }), "stroke", c.color) : null;
      poner(abre(`fila${i}`, de([c], c.estacion), `${NOMBRES[c.estacion]} · ${c.proyecto}: ${c.titulo}`, zona(x - 15, y - 30, 30, 62), aro, punto,
        c.rehecho ? texto(x, y - 17, `vias-pie${c.fallo ? " mal" : ""}`, `↻${c.rehecho}`) : null,
        texto(x, y + 27, "vias-pie", corto(c.min))));
    });
    poner(abre("vivo", de(e.vivo, "vivo"), `${e.vivo.length} en vivo hoy`,
      s("circle", { class: "vias-meta", cx: 333, cy: p.cy, r: 19 }), texto(333, p.cy + 6, "vias-cuantos", e.vivo.length),
      texto(333, p.cy + 36, "vias-pie", /*tr*/"hoy")));
    if (e.apartados.length) {
      poner(abre("apartado", de(e.apartados, "apartado"), `${e.apartados.length} apartados`,
        zona(250, p.pie - 16, 110, 22), texto(356, p.pie, "vias-pie mal", e.apartados.length === 1 ? "● 1 apartado" : `● ${e.apartados.length} apartados`, "end")));
    }
    return svg;
  }

  // La ficha de una tarea: qué es, dónde está, cuánto lleva y si hubo que rehacerla.
  function fila(c) {
    const color = h("span", { class: "vias-color", "aria-hidden": "true" });
    color.style.background = colorCss(c.color);
    const t = largo(c.min);
    const cuanto = !t ? "" : c.donde === "corre" ? `lleva ${t}` : c.donde === "vivo" ? `tardó ${t}` : `esperando ${t}`;
    const veces = c.rehecho === 1 ? "rehecha 1 vez" : c.rehecho ? `rehecha ${c.rehecho} veces` : "";
    const mal = c.donde === "apartado" ? c.motivo : c.fallo;
    return h("li", {}, color, h("span", { class: "vias-titulo" }, c.titulo),
      h("span", { class: "vias-sub" }, [NOMBRES[c.donde], c.proyecto, cuanto, veces].filter(Boolean).join(" · ")),
      mal ? h("span", { class: "vias-sub mal" }, c.donde === "apartado" ? mal : `Antes falló: ${mal}`) : null);
  }

  function pintar() {
    if (!S.nodo) return;
    const v = S.datos;
    if (!v) {
      S.nodo.replaceChildren(h("p", { class: S.error ? "vias-libre" : "loading local" }, S.error || "Cargando…"),
        ...(S.error ? [h("button", { class: "btn sm", type: "button", onclick: () => refrescar(true) }, "Reintentar")] : []));
      return;
    }
    const e = estacion(v, new Date());
    const huella = JSON.stringify([e, S.elegido]);
    if (huella === S.huella) return;
    S.huella = huella;
    if (!e.cola && !e.paralelo.length && !e.serie.length) { S.nodo.replaceChildren(h("p", { class: "vias-libre" }, "Las vías están libres.")); return; }
    const grupos = new Map();
    const svg = dibujo(e, plano(e), grupos);
    const elegidos = grupos.get(S.elegido) || [];
    S.nodo.replaceChildren(svg, ...(elegidos.length ? [h("ul", { class: "vias-detalle", role: "status" }, ...elegidos.map(fila))] : []));
  }

  root.BandejaExt.seccion("directo", {
    id: "vias",
    orden: 25, // bajo el círculo (20) y sobre «Límites por proyecto» (30); sin `titulo`: se ve al entrar
    montar(donde) {
      if (!S.nodo) S.nodo = h("div", { class: "vias", role: "group", "aria-label": "Del trabajo a en vivo" });
      donde.replaceChildren(S.nodo);
      pintar();
      refrescar(false);
      // La cola se mueve sin tocar el tablero: se mira sola mientras esté a la vista.
      if (!S.reloj) S.reloj = setInterval(() => { if (S.nodo.isConnected && S.nodo.offsetParent && !document.hidden) refrescar(false); }, 15000);
    },
    refrescar() { if (S.nodo && S.nodo.isConnected) refrescar(true); },
    cambios(lista) { if (S.nodo && S.nodo.isConnected && (lista || []).some(([c]) => c === "tasks" || c === "runs")) refrescar(false); },
  });
})(typeof window !== "undefined" ? window : globalThis);
