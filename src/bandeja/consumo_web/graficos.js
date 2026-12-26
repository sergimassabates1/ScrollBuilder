"use strict";
// En qué se va la suscripción, con un gráfico circular por modelo, proyecto, tipo de tarea, quién lo puso en marcha y
// tarea. Todo sale de una petición, `/api/uso/reparto` (bandeja.reparto): su `cubo` trae lo gastado por cada
// combinación, así que tocar un trozo filtra los demás gráficos sin volver a pedir nada. SVG propio (sin librerías,
// por la CSP) y todo texto con textContent. Lo sirve `bandeja.consumo_ext.rutas_de` en `/consumo/graficos.js` y lo
// monta quien quiera: `window.BandejaConsumo` = `{nodo, montar()}`; su CSS lo pide él.
window.BandejaConsumo = window.BandejaConsumo || (function () {
  const { api, h, poner } = BandejaExt;
  const dentro = () => !window.SBN || typeof window.SBN.dentro !== "function" || window.SBN.dentro();
  const NS = "http://www.w3.org/2000/svg";
  const TAU = Math.PI * 2;
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = `/consumo/graficos.css?v=${document.querySelector('meta[name="bandeja-web"]')?.content || ""}`;
  document.head.append(css);
  const S = { semana: 0, datos: null, otra: null, error: "", cargando: false, repetir: false, cuando: 0, reloj: 0, filtro: {}, abiertas: new Set(), informes: [] };

  function s(tag, attrs, ...hijos) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) el.setAttribute(k, String(v));
    for (const c of hijos.flat()) if (c) el.append(c);
    return el;
  }
  // Las fechas, en la hora del navegador; quien monta la pieza puede fijar otra zona con `window.BandejaConsumoZona`.
  const zona = window.BandejaConsumoZona || undefined;
  const nf = (v, dec = 0) => Number(v).toLocaleString("es-ES", { maximumFractionDigits: dec });
  const pct = (v) => (v > 0 && v < 1 ? "<\u00a01\u00a0%" : `${nf(v)}\u00a0%`);
  const fecha = (iso, largo) => new Date(iso).toLocaleDateString("es-ES", { ...(largo ? { weekday: "long" } : {}), day: "numeric", month: "short", timeZone: zona }).replace(".", "");

  // --- las cinco preguntas ------------------------------------------------------------------------------
  // `i` es la columna de cada dimensión en las filas del cubo; `tope`, cuántas se ven antes de «Otros».
  const DIMS = [
    { id: "modelo", i: 0, titulo: "Por modelo", tope: 6 },
    { id: "proyecto", i: 2, titulo: "Por proyecto", tope: 5 },
    { id: "tipo", i: 1, titulo: "Por tipo de tarea", tope: 5 },
    { id: "origen", i: 3, titulo: "Por quién lo puso en marcha", tope: 3 },
    { id: "tarea", i: 4, titulo: "Por tarea o conversación", tope: 5 },
  ];
  const PESO = 5; // la columna de tokens ponderados
  const ORIGEN = { suyo: "Tú, en el chat", lanzado: "Lanzado por ti", automatico: "Automático" };
  const nombre = (dim, x) => (dim.id === "origen" ? ORIGEN[x.clave] || x.nombre : x.nombre);

  // El color sigue a la cosa, no a su puesto: filtrar no repinta. Una tarea no tiene color propio: lleva uno de los
  // cinco según su orden en la semana y, si ya está puesto en el gráfico, el siguiente libre; del sexto en adelante, suave.
  const COLOR = {
    modelo: { Opus: "var(--viz-1)", Sonnet: "var(--viz-2)", Haiku: "var(--viz-3)", Fable: "var(--viz-5)" },
    tipo: {
      conversacion: "var(--viz-1)", codigo: "var(--viz-2)", codigo_ligero: "color-mix(in srgb, var(--viz-2) 55%, var(--panel))",
      investigacion_intensiva: "var(--viz-3)", investigacion_ligera: "color-mix(in srgb, var(--viz-3) 55%, var(--panel))",
      supervision: "var(--viz-5)", resumen: "var(--viz-4)",
    },
    origen: { suyo: "var(--viz-1)", lanzado: "var(--viz-2)", automatico: "var(--viz-3)" },
  };
  function color(dim, x, idx, puestos) {
    if (dim.id === "tarea") {
      let n = idx % 5;
      if (puestos.size >= 5) return `color-mix(in srgb, var(--viz-${n + 1}) 55%, var(--panel))`;
      while (puestos.has(n)) n = (n + 1) % 5;
      puestos.add(n);
      return `var(--viz-${n + 1})`;
    }
    if (dim.id === "proyecto") { // lo escriben agentes: solo un hex o un token llega al CSS
      return /^(#[0-9a-f]{3}([0-9a-f]{3})?|var\(--[\w-]+\))$/i.test(x.color) ? x.color : "var(--muted)";
    }
    return COLOR[dim.id][x.clave] || "var(--muted)";
  }

  // --- las cuentas ----------------------------------------------------------------------------------------
  const pasa = (fila, salvo) => DIMS.every((d) => d === salvo || S.filtro[d.id] === undefined || fila[d.i] === S.filtro[d.id]);
  const suma = (filas) => filas.reduce((t, f) => t + f[PESO], 0);
  const elegidas = () => S.datos.cubo.filas.filter((f) => pasa(f, null));

  // Lo gastado por cada valor de la dimensión, con los demás filtros puestos, de más a menos.
  function reparto(dim) {
    const por = new Map();
    let total = 0;
    for (const f of S.datos.cubo.filas) {
      if (!pasa(f, dim)) continue;
      por.set(f[dim.i], (por.get(f[dim.i]) || 0) + f[PESO]);
      total += f[PESO];
    }
    const puestos = new Set();
    const lista = [...por].sort((a, b) => b[1] - a[1]).map(([idx, peso]) => {
      const x = S.datos.cubo.dims[dim.id][idx];
      return { idx, x, nombre: nombre(dim, x), peso, parte: total ? (100 * peso) / total : 0, color: color(dim, x, idx, puestos) };
    });
    return { lista, total };
  }

  // Lo que se liberaría pasando el modelo que más pesa de lo elegido al siguiente más barato.
  const BAJAR = { Fable: "Opus", Opus: "Sonnet", Sonnet: "Haiku" };
  function ahorro(filas) {
    const modelos = S.datos.cubo.dims.modelo, p = S.datos.pesos, por = {};
    for (const f of filas) { const m = modelos[f[0]].clave; por[m] = (por[m] || 0) + f[PESO]; }
    const [de, peso] = Object.entries(por).sort((a, b) => b[1] - a[1])[0] || [];
    const a = BAJAR[de];
    if (!a || !p[de.toLowerCase()] || !p[a.toLowerCase()]) return null;
    return { de, a, peso: peso * (1 - p[a.toLowerCase()] / p[de.toLowerCase()]) };
  }

  // Al filtrar cambia el alto de lo de arriba: el gráfico tocado se queda donde estaba, y no pasa otro bajo el ratón.
  function filtrar(dim, idx) {
    if (S.filtro[dim.id] === idx) delete S.filtro[dim.id]; else S.filtro[dim.id] = idx;
    const alto = () => { const el = nodo.querySelector(`.cs-graf.${dim.id}`); return el ? el.getBoundingClientRect().top : 0; };
    const antes = alto();
    S.quieto = S.raton;
    pintar();
    let caja = nodo.parentElement;
    while (caja && !/auto|scroll/.test(getComputedStyle(caja).overflowY)) caja = caja.parentElement;
    (caja || document.scrollingElement).scrollTop += alto() - antes;
  }
  // Los nombres de lo elegido, salvo en `salvo`: sobre qué se calcula cada gráfico.
  const elegido = (salvo) => DIMS.filter((d) => d !== salvo && S.filtro[d.id] !== undefined).map((d) => nombre(d, S.datos.cubo.dims[d.id][S.filtro[d.id]]));

  // --- página -----------------------------------------------------------------------------------------------
  const nodo = h("div", { class: "cs" });
  const cab = h("div", { class: "cs-cab" });
  // Repintar pone cosas nuevas bajo un ratón que no se ha movido: eso no es «pasar por encima».
  nodo.addEventListener("pointerdown", (ev) => { S.raton = `${ev.clientX},${ev.clientY}`; }, true);
  const chips = h("div", { class: "cs-chips", role: "group", "aria-label": "Viendo solo" });
  const resumen = h("section", { class: "cs-card cs-resumen", "aria-label": "Tu cuota de la semana" });
  const rejilla = h("div", { class: "cs-rejilla" });
  const pie = h("details", { class: "cs-pie" });
  nodo.append(h("div", { class: "cs-barra" }, cab, chips), resumen, rejilla, pie);

  // --- piezas del gráfico circular ----------------------------------------------------------------------------
  const punto = (r, a) => `${(100 + r * Math.cos(a)).toFixed(2)} ${(100 + r * Math.sin(a)).toFixed(2)}`;
  function arco(r0, r1, a0, a1) {
    const g = a1 - a0 > Math.PI ? 1 : 0;
    return `M${punto(r1, a0)}A${r1} ${r1} 0 ${g} 1 ${punto(r1, a1)}L${punto(r0, a1)}A${r0} ${r0} 0 ${g} 0 ${punto(r0, a0)}Z`;
  }
  // Los ángulos de cada trozo: con un mínimo, para que lo pequeño se vea y se pueda tocar.
  function angulos(trozos) {
    const MIN = 0.05;
    const crudos = trozos.map((t) => Math.max(MIN, (t.parte / 100) * TAU));
    const sobra = crudos.reduce((a, b) => a + b, 0) - TAU, grandes = crudos.filter((x) => x > MIN * 3).reduce((a, b) => a + b, 0);
    let a = -TAU / 4;
    return crudos.map((x) => {
      const ancho = x > MIN * 3 ? x - (sobra * x) / grandes : x;
      const r = [a, a + ancho];
      a += ancho;
      return r;
    });
  }

  function tarjeta(dim) {
    const { lista, total } = reparto(dim);
    const mio = S.filtro[dim.id], base = elegido(dim);
    // Lo elegido se ve siempre, aunque no esté entre los primeros.
    const vistos = lista.slice(0, lista.length === dim.tope + 1 ? lista.length : dim.tope); // «Otros» nunca es uno solo
    const fuera = lista.find((t) => t.idx === mio && !vistos.includes(t));
    if (fuera) vistos[vistos.length - 1] = fuera;
    const resto = lista.filter((t) => !vistos.includes(t));
    const otros = resto.length ? { idx: -1, nombre: `Otros ${nf(resto.length)}`, parte: resto.reduce((a, t) => a + t.parte, 0), color: "var(--cs-otros)" } : null;
    const trozos = otros ? [...vistos, otros] : vistos;

    const cifra = h("b", {}), rotulo = h("span", {});
    const svg = s("svg", { viewBox: "0 0 200 200", role: "img", "aria-label": `${dim.titulo}: ${trozos.map((t) => `${t.nombre}, ${pct(t.parte)}`).join("; ")}.` });
    const filas = new Map();
    const formas = new Map();
    const fijo = trozos.find((t) => t.idx === mio) || trozos[0];
    function resaltar(t) { // al pasar o enfocar: el trozo y su fila, y el centro dice cuánto
      const activo = t || (mio === undefined ? null : fijo), centro = t || fijo;
      cifra.textContent = centro ? pct(centro.parte) : "–";
      rotulo.textContent = centro ? centro.nombre : "";
      const trozo = activo && (formas.has(activo.idx) ? activo.idx : -1); // las filas de «Ver más» son parte de «Otros»
      for (const [idx, el] of formas) el.classList.toggle("tenue", !!activo && idx !== trozo);
      for (const [idx, el] of filas) el.classList.toggle("on", idx === mio || (!!activo && idx === activo.idx));
    }
    const alPasar = (el, t) => {
      let encima = false;
      const pasar = (ev) => {
        if (encima || ev.pointerType === "touch" || S.quieto === `${ev.clientX},${ev.clientY}`) return;
        S.quieto = null;
        encima = true;
        resaltar(t);
      };
      el.addEventListener("pointerenter", pasar);
      el.addEventListener("pointermove", pasar);
      el.addEventListener("pointerleave", () => { if (encima) { encima = false; resaltar(null); } });
    };

    const angs = angulos(trozos);
    trozos.forEach((t, k) => {
      const [a0, a1] = angs[k];
      const el = trozos.length === 1 ? s("circle", { cx: 100, cy: 100, r: 80, class: "cs-trozo entero", style: `stroke:${t.color}` })
        : s("path", { class: "cs-trozo", d: arco(65, 95, a0, a1), style: `fill:${t.color}` });
      if (t.idx >= 0) { el.classList.add("toca"); el.addEventListener("click", () => filtrar(dim, t.idx)); }
      alPasar(el, t);
      formas.set(t.idx, el);
      svg.append(el);
    });

    const proyectoDe = (t) => { // la tarea lleva debajo el proyecto en el que más gastó
      const por = {};
      for (const f of S.datos.cubo.filas) if (f[4] === t.idx && pasa(f, dim)) por[f[2]] = (por[f[2]] || 0) + f[PESO];
      const i = Object.keys(por).sort((a, b) => por[b] - por[a])[0];
      return i === undefined ? "" : S.datos.cubo.dims.proyecto[i].nombre;
    };
    function fila(t) {
      const marca = h("i", { style: `background:${t.color}`, "aria-hidden": "true" });
      const texto = h("span", { class: "cs-n", title: t.nombre }, h("span", {}, t.nombre), dim.id === "tarea" && t.idx >= 0 ? h("small", {}, proyectoDe(t)) : null);
      const v = h("b", {}, pct(t.parte));
      const el = t.idx < 0 ? h("div", { class: "cs-fila" }, marca, texto, v)
        : h("button", { class: "cs-fila", type: "button", "aria-pressed": String(t.idx === mio), "data-cs": `${dim.id}:${t.x.clave}`, onclick: () => filtrar(dim, t.idx) }, marca, texto, v);
      filas.set(t.idx, el);
      alPasar(el, t);
      if (t.idx >= 0) { el.addEventListener("focus", () => { if (el.matches(":focus-visible")) resaltar(t); }); el.addEventListener("blur", () => resaltar(null)); }
      return h("li", {}, el);
    }
    const abierta = S.abiertas.has(dim.id);
    const sueltas = abierta ? resto.slice(0, 30).map((t) => ({ ...t, color: "var(--cs-otros)" })) : [];
    const faltan = resto.slice(sueltas.length);
    const cola = sueltas.length && faltan.length ? [{ ...otros, nombre: `Otros ${nf(faltan.length)}`, parte: faltan.reduce((a, t) => a + t.parte, 0) }] : [];
    const items = (sueltas.length ? [...vistos, ...sueltas, ...cola] : trozos).map(fila);
    const card = h("section", { class: `cs-card cs-graf ${dim.id}`, "aria-label": dim.titulo },
      h("h3", {}, dim.titulo, base.length ? h("small", {}, ` · solo ${base.join(" y ")}`) : null),
      !total ? h("p", { class: "cs-nota" }, "Nada gastado con este filtro.") : h("div", { class: "cs-dos" },
        h("div", { class: "cs-dona" }, svg, h("div", { class: "cs-centro", "aria-hidden": "true" }, cifra, rotulo)),
        h("div", { class: "cs-lista" },
          h("ul", {}, items),
          resto.length ? h("button", {
            class: "cs-mas", type: "button", "data-cs": `mas:${dim.id}`, "aria-expanded": String(abierta),
            onclick: () => { if (abierta) S.abiertas.delete(dim.id); else S.abiertas.add(dim.id); pintar(); },
          }, abierta ? "Ver menos" : resto.length > 30 ? "Ver 30 más" : `Ver ${nf(resto.length)} más`) : null)));
    resaltar(null);
    return card;
  }

  // --- arriba: la cuota y lo que más pesa ------------------------------------------------------------------------
  function anillo(usado, parte, filtrado, que = "de la cuota de la semana gastado") { // `usado`: % de la cuota; `parte`: cuánto de ese % es lo elegido
    const R = 84, L = TAU * R;
    const c = (clase, v) => s("circle", { class: clase, cx: 100, cy: 100, r: R, "stroke-dasharray": `${((Math.min(v, 100) / 100) * L).toFixed(1)} ${L.toFixed(1)}`, transform: "rotate(-90 100 100)" });
    return s("svg", { viewBox: "0 0 200 200", role: "img", "aria-label": `${pct(usado)} ${que}${filtrado ? `; ${pct(parte)}, lo elegido` : ""}` },
      s("circle", { class: "cs-pista", cx: 100, cy: 100, r: R }),
      filtrado ? c("cs-usado", usado) : null, parte > 0 ? c("cs-parte", parte) : null);
  }

  function pintarResumen() {
    const d = S.datos, filas = elegidas(), total = suma(d.cubo.filas), mio = suma(filas);
    const hayFiltro = DIMS.some((x) => S.filtro[x.id] !== undefined);
    const cuota = d.u === null || d.u === undefined ? null : d.u * 100;
    const parte = total ? (100 * mio) / total : 0; // de lo gastado
    const deCuota = cuota === null ? null : (cuota * parte) / 100;
    const w = d.semanas[d.semana];

    const puestos = DIMS.filter((x) => S.filtro[x.id] !== undefined);
    const quienes = elegido(null);
    chips.hidden = !hayFiltro;
    poner(chips, puestos.length > 1 ? h("button", { class: "cs-mas", type: "button", "data-cs": "chip:todos", onclick: () => { S.filtro = {}; pintar(); } }, "Quitar todos") : null, puestos.map((x) => {
      const n = nombre(x, d.cubo.dims[x.id][S.filtro[x.id]]);
      return h("button", { class: "chip on cs-chip", type: "button", "data-cs": `chip:${x.id}`, "data-cs-si-no": `${x.id}:${d.cubo.dims[x.id][S.filtro[x.id]].clave}`, "aria-label": `Quitar el filtro ${n}`, onclick: () => filtrar(x, S.filtro[x.id]) }, h("span", {}, n), h("span", { "aria-hidden": "true" }, "✕"));
    }));
    const [primero, segundo] = [reparto(DIMS[0]).lista[0], reparto(DIMS[1]).lista[0]];
    const titular = hayFiltro ? `${quienes.join(" y ")}: ${pct(parte)} de lo gastado`
      : `${primero.nombre} es el modelo que más gasta (${pct(primero.parte)}); ${segundo.nombre}, el proyecto (${pct(segundo.parte)})`;
    const v = d.tendencia.variacion;
    const linea = [
      w.actual ? `Se renueva el ${fecha(w.fin, true)}` : `Del ${fecha(w.inicio)} al ${fecha(w.fin)}`,
      hayFiltro || v === null || v === undefined ? null : Math.abs(v) < 1 ? "igual que la semana anterior" : `${v > 0 ? "▲" : "▼"}\u00a0${nf(Math.abs(v))}\u00a0% ${v > 0 ? /*tr*/"más" : /*tr*/"menos"} que la semana anterior${w.actual ? " a estas alturas" : ""}`,
    ].filter(Boolean).join(" · ");
    const a = ahorro(filas), libera = a && total ? ((cuota === null ? 100 : cuota) * a.peso) / total : 0;

    poner(resumen,
      h("div", { class: "cs-dona" },
        cuota === null ? anillo(parte, parte, false, "de lo gastado en la semana") : anillo(cuota, deCuota, hayFiltro),
        h("div", { class: "cs-centro" }, h("b", {}, pct(cuota === null ? parte : deCuota)), h("span", {}, cuota === null ? "de lo gastado" : "de tu cuota semanal"))),
      h("div", { class: "cs-res-t" },
        h("p", { class: "cs-titular" }, titular),
        h("p", { class: "cs-nota" }, linea),
        libera >= 1 ? h("p", { class: "cs-idea" }, h("b", {}, "Para gastar menos: "),
          `si todo lo de ${a.de}${hayFiltro ? " de esta selección" : ""} fuera con ${a.a}, liberarías hasta un ${nf(libera)}\u00a0% ${cuota === null ? "de lo gastado" : "de tu cuota"}. Es una estimación: no cuenta la calidad.`) : null,
        hayFiltro ? null : h("p", { class: "cs-nota" }, "Los % de abajo son de lo gastado. Toca un trozo para ver solo eso.")));
  }

  const pieTexto = h("div", {});
  function pintarPie() {
    const p = S.datos.pesos, x = (v) => Number(v).toLocaleString("es-ES", { maximumFractionDigits: 2 });
    if (!pie.firstChild) pie.append(h("summary", {}, "Cómo se calcula"), pieTexto); // el título no se rehace: guarda el foco
    poner(pieTexto,
      h("p", {}, "Sale de las conversaciones de Claude Code de este PC. Claude solo da el % total de la semana; aquí se reparte según los tokens (los trozos de texto que lee y escribe) de cada conversación."),
      h("p", {}, `Un token de un modelo caro cuenta más: Haiku ${x(p.haiku)}, Sonnet ${x(p.sonnet)}, Opus ${x(p.opus)}, Fable ${x(p.fable)}; lo releído de la memoria, ${x(p.cacheRead)}. Anthropic no publica sus pesos: es una estimación.`),
      S.informes.length ? h("p", { class: "cs-informes" }, "Informes semanales detallados: ", S.informes.map((x) => h("a", { href: `/api/consumo/informe?semana=${encodeURIComponent(x)}`, target: "_blank", rel: "noopener" }, `${x} ↗`))) : null);
  }
  pie.addEventListener("toggle", async () => { // qué semanas tienen informe solo se pide al abrirlo
    if (!pie.open || S.informes.length) return;
    const d = await api("/api/consumo").catch(() => null);
    S.informes = d && Array.isArray(d.semanas) ? d.semanas : [];
    if (S.informes.length && S.datos && S.datos.cubo) pintarPie();
  });

  // --- con otra suscripción de principal: su ventana, nunca los datos de Claude ------------------------------------
  // El reparto sale de las conversaciones de Claude Code: de las demás solo hay el % que da su proveedor.
  function pintarOtra() {
    const d = S.otra, sus = d.suscripciones.find((x) => x.id === d.principal), hist = d.historial || { puntos: [] };
    const w = sus.ventanas.find((x) => x.nombre === hist.ventana);
    const usado = w ? w.utilization * 100 : 0;
    const puntos = (hist.puntos || []).map((p) => ({ t: Date.parse(p.at), u: p.u })).filter((p) => isFinite(p.t));
    const t0 = puntos.length ? puntos[0].t : 0, dt = puntos.length ? Math.max(1, puntos[puntos.length - 1].t - t0) : 1;
    poner(cab);
    poner(resumen,
      h("div", { class: "cs-dona" }, anillo(usado, usado, false), h("div", { class: "cs-centro" }, h("b", {}, w ? pct(usado) : "Sin dato"), h("span", {}, w ? `gastado · ${w.nombre.toLowerCase()}` : "por ahora"))),
      h("div", { class: "cs-res-t" },
        h("p", { class: "cs-titular" }, `Uso de ${sus.nombre}`),
        h("p", { class: "cs-nota" }, "Es tu suscripción principal. El reparto por modelo, proyecto y tarea solo existe para Claude."),
        puntos.length >= 2
          ? s("svg", { class: "cs-curva", viewBox: "0 0 600 120", preserveAspectRatio: "none", role: "img", "aria-label": `De ${pct(puntos[0].u * 100)} a ${pct(puntos[puntos.length - 1].u * 100)}` },
            s("line", { x1: 0, x2: 600, y1: 119, y2: 119 }),
            s("polyline", { points: puntos.map((p) => `${(((p.t - t0) / dt) * 600).toFixed(1)},${(118 - p.u * 116).toFixed(1)}`).join(" ") }))
          : h("p", { class: "cs-nota" }, "Aún no hay histórico para dibujarlo: se guarda desde ahora.")));
    rejilla.hidden = pie.hidden = chips.hidden = true;
  }

  // --- pintar ----------------------------------------------------------------------------------------------------
  const SEMANAS = [["Esta semana"], ["La pasada", "La semana pasada"], ["Hace 2 sem.", "Hace 2 semanas"], ["Hace 3 sem.", "Hace 3 semanas"]];
  // Repintar rehace los botones: el foco vuelve al mismo o, si ya no está (un filtro quitado), al que dice `cs-si-no` o a la semana.
  function pintar() {
    const el = nodo.contains(document.activeElement) ? document.activeElement : null;
    const claves = el && el.dataset.cs ? [el.dataset.cs, el.dataset.csSiNo, `sem:${S.semana}`] : [];
    dibujar();
    if (!claves.length || el.isConnected) return;
    const otro = claves.filter(Boolean).map((k) => nodo.querySelector(`[data-cs="${CSS.escape(k)}"]`)).find(Boolean);
    if (otro) otro.focus({ preventScroll: true });
  }
  function dibujar() {
    if (S.otra) { resumen.hidden = false; pintarOtra(); return; }
    const d = S.datos, listo = d && !d.calculando;
    poner(cab, h("div", { class: "seg cs-semanas", role: "group", "aria-label": "Semana" }, SEMANAS.map(([t, largo], i) => h("button", {
      class: S.semana === i ? "on" : "", type: "button", "aria-pressed": String(S.semana === i), "aria-label": largo || t, "data-cs": `sem:${i}`,
      onclick: () => { if (S.semana === i) return; S.semana = i; S.filtro = {}; S.abiertas.clear(); S.datos = null; pintar(); cargar(); },
    }, t))));
    const vacio = listo && !d.cubo.filas.length;
    rejilla.hidden = pie.hidden = !listo || vacio;
    if (!listo || vacio) chips.hidden = true;
    if (!listo || vacio) {
      const cuenta = d && d.calculando && d.total ? ` (${nf(d.hechos)} de ${nf(d.total)})` : "";
      poner(resumen, h("div", { class: vacio || S.error ? "cs-nota" : "loading local", role: "status" },
        vacio ? (S.semana === 0 ? "Esta semana todavía no hay uso de Claude Code en este PC." : "Esa semana no hay uso de Claude Code en este PC.") : S.error || `Leyendo las conversaciones de la semana${cuenta}…`));
      return;
    }
    pintarResumen();
    poner(rejilla, DIMS.map(tarjeta));
    pintarPie();
  }

  // --- datos -----------------------------------------------------------------------------------------------------------
  async function cargar() {
    if (S.cargando) { S.repetir = true; return; }
    S.cargando = true;
    clearTimeout(S.reloj);
    let espera = 0;
    const sus = await api("/api/suscripciones").catch(() => null);
    S.otra = sus && sus.suscripciones && sus.principal !== "claude" ? sus : null;
    if (S.otra) { if (S.otra.actualizando) espera = 3000; } else {
      const pedida = S.semana;
      try {
        const d = await api(`/api/uso/reparto?semana=${pedida}&espera=${S.datos ? 3 : 12}`);
        if (pedida === S.semana) {
          // Los índices del cubo cambian con cada lectura: el filtro se guarda por clave.
          const antes = S.datos && S.datos.cubo ? S.datos.cubo.dims : null;
          if (antes && d.cubo) {
            for (const x of DIMS) {
              if (S.filtro[x.id] === undefined) continue;
              const n = d.cubo.dims[x.id].findIndex((y) => y.clave === antes[x.id][S.filtro[x.id]].clave);
              if (n < 0) delete S.filtro[x.id]; else S.filtro[x.id] = n;
            }
          }
          if (!d.calculando || !antes) S.datos = d; // mientras relee, se queda lo que ya se veía
          S.error = "";
          if (d.calculando) espera = 2500;
        }
      } catch (e) {
        if (!S.datos) { S.error = e.status === 0 ? "Sin conexión: se reintenta solo." : "No se pudo cargar el consumo: se reintenta solo."; espera = 10000; }
      }
    }
    S.cargando = false;
    S.cuando = Date.now();
    pintar();
    if (S.repetir) { S.repetir = false; cargar(); return; }
    if (espera && nodo.isConnected) S.reloj = setTimeout(cargar, espera);
  }

  // `offsetParent`: con la otra pestaña abierta no se pide nada.
  setInterval(() => { if (nodo.isConnected && nodo.offsetParent && !document.hidden && dentro() && Date.now() - S.cuando > 120000) cargar(); }, 60000);
  document.addEventListener("bandeja:suscripciones", () => { S.cuando = 0; if (nodo.isConnected && nodo.offsetParent) cargar(); });

  return {
    nodo,
    montar() { // si se salió a medio leer, el reloj se paró: al volver se pide aunque la respuesta sea reciente
      if (!resumen.firstChild) pintar();
      const falta = !S.otra && (!S.datos || S.datos.calculando || S.error);
      if (dentro() && !S.cargando && (falta || Date.now() - S.cuando > 30000)) cargar();
    },
  };
})();
