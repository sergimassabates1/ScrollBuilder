"use strict";
// La pieza común de los círculos de «En directo»: el reparto en anillos, su dibujo y el movimiento desde
// la última visita. De dentro afuera: el centro, los proyectos, quién lleva cada cosa, lo que corre ahora,
// lo próximo (rayas) y el backlog (celdas huecas). Quien la usa pone sus textos, su centro y lo que rodea
// al dibujo. La primera mitad es pura (se prueba con Node); la segunda, DOM.
// Lo que escriben los agentes se pinta con textContent; los colores pasan por colorCss.
(function (root) {
  // --- geometría y reparto (puro) ----------------------------------------------------------------
  const C = 500; // centro del viewBox 1000 × 1000
  const RING = { centro: [0, 52], pro: [58, 92], per: [98, 134], run: [140, 172], prox: [178, 262], back: [270, 480] };
  const TAU = Math.PI * 2;
  const GAP_SECTOR = 0.024; // rad entre gajos de proyecto
  const GAP_PERSONA = 0.01;
  const MIN_PERSONA = 0.045; // rad: la persona más pequeña aún se ve y se rotula
  const BANDAS = { run: { s: 16, max: 30 }, prox: { s: 12, max: 22 }, back: { s: 9, max: 18 } }; // celda de partida (unidades del viewBox)
  const ESTADOS = { r: "en curso", a: /*tr*/"necesita a alguien", n: /*tr*/"próxima", b: "backlog" };

  const colorCss = (c, d = "#8f98a6") => (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(String(c || "")) ? String(c) : d);

  // Negro o blanco, el que más contraste da sobre ese color (WCAG: luminancia relativa).
  function tinta(hex) {
    let h = colorCss(hex).slice(1);
    if (h.length === 3) h = h.split("").map((x) => x + x).join("");
    const lin = [0, 2, 4].map((i) => {
      const v = parseInt(h.slice(i, i + 2), 16) / 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    const L = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
    return L > 0.38 ? "#111214" : "#ffffff";
  }

  const f = (x) => Math.round(x * 100) / 100;
  const punto = (r, a) => [f(C + r * Math.cos(a)), f(C + r * Math.sin(a))];

  // Sector anular r0..r1, a0..a1 (rad, 0 = arriba, sentido horario). Un círculo entero va como dos mitades.
  function arco(r0, r1, a0, a1) {
    const o = -Math.PI / 2;
    a0 += o; a1 += o;
    if (a1 - a0 >= TAU - 1e-4) { // vuelta entera: dos mitades por borde; el hueco interior va en sentido contrario
      const m = a0 + Math.PI;
      const [ox, oy] = punto(r1, a0), [mx, my] = punto(r1, m);
      let d = `M${ox} ${oy}A${r1} ${r1} 0 0 1 ${mx} ${my}A${r1} ${r1} 0 0 1 ${ox} ${oy}Z`;
      if (r0 > 0) {
        const [ix, iy] = punto(r0, a0), [jx, jy] = punto(r0, m);
        d += `M${ix} ${iy}A${r0} ${r0} 0 0 0 ${jx} ${jy}A${r0} ${r0} 0 0 0 ${ix} ${iy}Z`;
      }
      return d;
    }
    const grande = a1 - a0 > Math.PI ? 1 : 0;
    const [x0, y0] = punto(r1, a0), [x1, y1] = punto(r1, a1);
    if (r0 <= 0) return `M${C} ${C}L${x0} ${y0}A${r1} ${r1} 0 ${grande} 1 ${x1} ${y1}Z`;
    const [x2, y2] = punto(r0, a1), [x3, y3] = punto(r0, a0);
    return `M${x0} ${y0}A${r1} ${r1} 0 ${grande} 1 ${x1} ${y1}L${x2} ${y2}A${r0} ${r0} 0 ${grande} 0 ${x3} ${y3}Z`;
  }

  // Cuadrícula de celdas dentro de un sector anular: filas de dentro afuera, columnas en sentido horario.
  // Busca la celda más grande (≤ smax) con la que caben las n; si ni a smin, enseña las que caben.
  function rejilla(n, a0, a1, r0, r1, o) {
    o = o || {};
    const smax = o.smax || 18, smin = o.smin || 3.4;
    if (n <= 0 || a1 <= a0) return { celdas: [], ocultas: Math.max(0, n) };
    const T = r1 - r0, rm = (r0 + r1) / 2, L = (a1 - a0) * rm;
    let s = smax, cols = 1, rows = 1, cabe = false;
    for (; s >= smin - 1e-9; s -= 0.4) {
      cols = Math.max(1, Math.floor(L / s));
      rows = Math.ceil(n / cols);
      if (rows * s <= T) { cabe = true; break; }
    }
    let visibles = n;
    if (!cabe) {
      s = smin; cols = Math.max(1, Math.floor(L / s)); rows = Math.max(1, Math.floor(T / s));
      visibles = Math.min(n, cols * rows);
    }
    const ancho = n >= cols ? (a1 - a0) / cols : s / rm; // una fila a medias no se estira a todo el gajo
    const alto = Math.min(T / rows, s * 1.15);
    const celdas = [];
    for (let k = 0; k < visibles; k++) {
      const fila = Math.floor(k / cols), col = k % cols;
      const ra = r0 + fila * alto, rb = ra + alto;
      const pa = 0.7 / ((ra + rb) / 2), pr = 0.7; // hueco entre celdas: 1,4 unidades
      const ca = a0 + col * ancho;
      celdas.push({ a0: ca + pa, a1: ca + ancho - pa, r0: ra + pr, r1: rb - pr });
    }
    return { celdas, ocultas: n - visibles };
  }

  // Desde cuándo cuenta la línea del movimiento: la última visita, salvo la primera vez (24 h) o si hace
  // más de lo que el servidor mira (7 días), que entonces no es «tu última visita».
  const periodo = (ultima, desde) => (!ultima ? "dia" : Date.parse(desde) - Date.parse(ultima) > 60000 ? "tope" : "visita");

  const idNum = (a, b) => String(a.i).localeCompare(String(b.i), undefined, { numeric: true });
  const porEstrella = (a, b) => (b.x ? 1 : 0) - (a.x ? 1 : 0) || idNum(a, b);

  // `tareas`: [{i, s, w, e, x?, l?}]; `scopes`: [{id, name, color}] en su orden; `quien(w, scope)` →
  // {name, sigla, cos}; `filtro`: ids de los proyectos que se ven, en lista o uno suelto (vacío, todos). `o.sigla`: letras de cada sigla;
  // `o.arrimar`: con pocas tareas, el backlog se arrima a las próximas.
  const elegidos = (filtro) => [].concat(filtro || []);
  function disposicion(tareas, scopes, quien, filtro, o) {
    const largoSigla = (o && o.sigla) || 8, arrimar = !o || o.arrimar !== false;
    const porScope = Object.create(null);
    (Array.isArray(tareas) ? tareas : []).forEach((t) => {
      if (!t || typeof t !== "object" || !t.i || !ESTADOS[t.e]) return;
      (porScope[t.s] || (porScope[t.s] = [])).push(t);
    });
    const orden = (scopes || []).map((s) => s.id);
    Object.keys(porScope).forEach((id) => { if (orden.indexOf(id) < 0) orden.push(id); });
    const info = (id) => (scopes || []).find((s) => s.id === id) || { id, name: id, color: "#8f98a6" };
    const solo = elegidos(filtro);
    const vivos = orden.filter((id) => porScope[id] && (!solo.length || solo.includes(id)));
    const cuentas = { r: 0, a: 0, n: 0, b: 0, sp: 0 }; // sp: las «sin proceso», ya contadas en a
    const sectores = vivos.map((id) => {
      const per = Object.create(null), lista = [];
      porScope[id].forEach((t) => {
        cuentas[t.e]++;
        if (t.sp) cuentas.sp++;
        let p = per[t.w];
        if (!p) {
          const q = quien(t.w, id) || {};
          p = per[t.w] = { who: t.w, name: String(q.name || t.w), sigla: String(q.sigla || t.w).slice(0, largoSigla), cos: !!q.cos, yo: t.w === "yo", rr: [], n: [], b: [] };
          lista.push(p);
        }
        (t.e === "n" ? p.n : t.e === "b" ? p.b : p.rr).push(t);
      });
      lista.forEach((p) => {
        [p.rr, p.n, p.b].forEach((x) => x.sort(porEstrella));
      });
      lista.sort((a, b) => (b.cos ? 1 : 0) - (a.cos ? 1 : 0) || (a.yo ? 1 : 0) - (b.yo ? 1 : 0) || b.rr.length - a.rr.length || b.n.length - a.n.length || a.name.localeCompare(b.name));
      const s = info(id);
      return { scope: id, name: String(s.name || id), color: colorCss(s.color), personas: lista, peso: 0, total: porScope[id].length };
    });
    const unico = sectores.length === 1;
    const libre = TAU - (unico ? 0 : GAP_SECTOR * sectores.length);
    const todas = [];
    sectores.forEach((sec) => sec.personas.forEach((p) => todas.push(p)));
    // El área cuenta: las celdas de una banda miden lo mismo en todos los gajos, y cada persona recibe el ángulo
    // que sus celdas necesitan (la banda más exigente manda). Cada banda busca su tamaño de celda, el mayor con el
    // que todo cabe en la vuelta; así ninguna banda aprieta a las demás y el borde de fuera enseña dónde se acumula.
    const necesita = (p, ks) => {
      let th = MIN_PERSONA;
      [["run", p.rr.length], ["prox", p.n.length], ["back", p.b.length]].forEach(([id, n]) => {
        if (!n) return;
        const sz = BANDAS[id].s * ks[id], T = RING[id][1] - RING[id][0], rm = (RING[id][0] + RING[id][1]) / 2;
        th = Math.max(th, (Math.ceil(n / Math.max(1, Math.floor(T / sz))) * sz) / rm);
      });
      return th + GAP_PERSONA;
    };
    const total = (ks) => todas.reduce((n, p) => n + necesita(p, ks), 0);
    const pasos = [];
    for (let i = 0; i < 16; i++) pasos.push(0.3 * Math.pow(9, i / 15));
    let ks = { run: pasos[0], prox: pasos[0], back: pasos[0] }, mejor = -Infinity;
    pasos.forEach((kr) => pasos.forEach((kp) => pasos.forEach((kb) => {
      const c = { run: kr, prox: kp, back: kb };
      if (BANDAS.run.s * kr > BANDAS.run.max || BANDAS.prox.s * kp > BANDAS.prox.max || BANDAS.back.s * kb > BANDAS.back.max) return;
      if (total(c) > libre) return;
      const sc = 1.5 * Math.log(kr) + Math.log(kp) + Math.log(kb);
      if (sc > mejor) { mejor = sc; ks = c; }
    })));
    const suma = total(ks) || 1;
    todas.forEach((p) => { p.ang = (necesita(p, ks) / suma) * libre; });
    let a = 0;
    sectores.forEach((sec) => {
      const grosor = sec.personas.reduce((n, p) => n + p.ang, 0);
      sec.a0 = unico ? 0 : a + GAP_SECTOR / 2;
      sec.a1 = unico ? TAU : sec.a0 + grosor;
      a = sec.a1 + (unico ? 0 : GAP_SECTOR / 2);
      let b = sec.a0;
      sec.personas.forEach((p) => {
        p.a0 = b + (sec.personas.length > 1 ? GAP_PERSONA / 2 : 0);
        p.a1 = b + p.ang - (sec.personas.length > 1 ? GAP_PERSONA / 2 : 0);
        b += p.ang;
        const g = (id, lista) => rejilla(lista.length, p.a0, p.a1, RING[id][0], RING[id][1], { smax: BANDAS[id].s * ks[id], smin: BANDAS[id].s * ks[id] * 0.7 });
        const g1 = g("run", p.rr), g2 = g("prox", p.n), g3 = g("back", p.b);
        p.celdas = [
          ...g1.celdas.map((c, i) => Object.assign(c, { t: p.rr[i] })),
          ...g2.celdas.map((c, i) => Object.assign(c, { t: p.n[i] })),
          ...g3.celdas.map((c, i) => Object.assign(c, { t: p.b[i] })),
        ];
        p.ocultas = g1.ocultas + g2.ocultas + g3.ocultas;
      });
    });
    sectores.forEach((sec) => { sec.peso = sec.a1 - sec.a0; });
    // Con pocas tareas las bandas van casi vacías: arrimado, el círculo no queda diminuto.
    const todasCeldas = !arrimar ? [] : sectores.flatMap((sec) => sec.personas.flatMap((p) => p.celdas));
    const fin = todasCeldas.reduce((m, c) => (c.t.e === "b" ? m : Math.max(m, c.r1)), RING.run[1] + 6);
    const hueco = Math.max(0, RING.back[0] - (fin + 8));
    todasCeldas.forEach((c) => { if (c.t.e === "b") { c.r0 -= hueco; c.r1 -= hueco; } });
    let radio = RING.run[1];
    sectores.forEach((sec) => sec.personas.forEach((p) => p.celdas.forEach((c) => { if (c.r1 > radio) radio = c.r1; })));
    return { sectores, cuentas, total: cuentas.r + cuentas.a + cuentas.n + cuentas.b, radio: Math.ceil(radio / 10) * 10 + 14 };
  }

  // «Tienda» → TIENDA; «Mi web nueva» → MI WEB (la primera palabra, y la segunda si la primera es corta).
  function nombreCorto(nombre) {
    const w = String(nombre).replace(/\s*\(.*\)\s*/, "").split(/\s+/).filter(Boolean);
    const a = w[0] || "";
    return (a.length < 3 && w[1] ? `${a} ${w[1]}` : a).slice(0, 12).toUpperCase();
  }

  // Estrella de cuatro puntas centrada en (x, y).
  function estrella(x, y, r) {
    const i = r * 0.34, p = [];
    for (let a = 0; a < 8; a++) {
      const rr = a % 2 === 0 ? r : i, ang = (Math.PI / 4) * a - Math.PI / 2;
      p.push(`${f(x + rr * Math.cos(ang))} ${f(y + rr * Math.sin(ang))}`);
    }
    return `M${p.join("L")}Z`;
  }

  const API = { C, RING, ESTADOS, colorCss, tinta, punto, arco, rejilla, disposicion, estrella, nombreCorto, periodo };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  else root.SBN_CIRCULO = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { h } = root.BandejaExt;
  const NS = "http://www.w3.org/2000/svg";
  const s = (tag, attrs, ...hijos) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined && v !== false) el.setAttribute(k, String(v));
    for (const c of hijos.flat()) if (c !== null && c !== undefined && c !== false) el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return el;
  };
  const poner = (el, ...hijos) => el.replaceChildren(...hijos.flat().filter((c) => c !== null && c !== undefined && c !== false));
  const reducido = () => !!(root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const lsGet = (k) => { try { return root.localStorage.getItem(k); } catch (_) { return null; } };
  const lsSet = (k, v) => { try { root.localStorage.setItem(k, v); } catch (_) { /* nada */ } };
  // Pinta `d` (una `disposicion`) en `svgEl`, que mide `o.px` píxeles. `o`: {px, centro(k), claseProyecto,
  // tipProyecto(sector), rotuloProyecto(sector), tipPersona(persona, sector), nombreEstado(tarea)}.
  function dibujar(d, svgEl, o) {
    svgEl.setAttribute("viewBox", `${C - d.radio} ${C - d.radio} ${2 * d.radio} ${2 * d.radio}`); // el círculo ocupa el cuadro entero
    const k = o.px / (2 * d.radio);
    const defs = s("defs");
    const g = { cent: s("g", { class: "dxa-g dxa-g0" }), pro: s("g", { class: "dxa-g dxa-g1" }), per: s("g", { class: "dxa-g dxa-g1" }), t: s("g", { class: "dxa-g dxa-g2" }), b: s("g", { class: "dxa-g dxa-g3" }) };
    const capa = s("g", { class: "dxa-rot", "aria-hidden": "true" });
    const estrellas = s("g", { class: "dxa-est", "aria-hidden": "true" });
    const marcas = [];
    g.cent.append(...o.centro(k));
    d.sectores.forEach((sec, si) => {
      const col = sec.color;
      defs.append(s("pattern", { id: `dxa-ray-${si}`, width: 5, height: 5, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
        s("rect", { width: 5, height: 5, fill: col, "fill-opacity": 0.12 }), s("rect", { width: 1.7, height: 5, fill: col, "fill-opacity": 0.85 })));
      const clase = `dxa-sec s${si}`;
      const gs = { pro: s("g", { style: `--sc:${col}`, class: clase }), per: s("g", { style: `--sc:${col}`, class: clase }), t: s("g", { style: `--sc:${col}`, class: clase }), b: s("g", { style: `--sc:${col}`, class: clase }) };
      // Anillo 1: el proyecto, de lado a lado de su gajo.
      const rc = s("path", { d: arco(RING.pro[0], RING.pro[1], sec.a0, sec.a1), class: o.claseProyecto, "data-scope": sec.scope, "data-tip": o.tipProyecto(sec), tabindex: "0", role: "button", "aria-label": `Ver solo ${sec.name}` });
      gs.pro.append(rc);
      rotulo(capa, o.rotuloProyecto(sec), (RING.pro[0] + RING.pro[1]) / 2, sec.a0, sec.a1, "var(--text)", k, 0.62);
      sec.personas.forEach((p) => {
        const info = o.tipPersona(p, sec);
        gs.per.append(s("path", { d: arco(RING.per[0], RING.per[1], p.a0, p.a1), class: `dxa-per${p.cos ? " cos" : ""}${p.yo ? " yo" : ""}`, "data-tip": info }));
        rotulo(capa, p.sigla, (RING.per[0] + RING.per[1]) / 2, p.a0, p.a1, "var(--text)", k, 0.62);
        p.celdas.forEach((c) => {
          const t = c.t, en = t.e;
          const nombre = o.nombreEstado(t) + (t.x ? /*tr*/" · estrella" : "");
          const cel = s("path", { d: arco(c.r0, c.r1, c.a0, c.a1), class: `dxa-c e-${en}${t.x ? " x" : ""}`, "data-open": t.i, "data-tip": `${t.i} · ${t.l || t.i} · ${p.name} · ${nombre}`, style: en === "n" ? `fill:url(#dxa-ray-${si})` : null });
          (en === "b" ? gs.b : gs.t).append(cel);
          if (t.x) {
            const rm = (c.r0 + c.r1) / 2, am = (c.a0 + c.a1) / 2, [x, y] = punto(rm, am - Math.PI / 2);
            marcas.push([x, y]);
          }
        });
      });
      g.pro.append(gs.pro); g.per.append(gs.per); g.t.append(gs.t); g.b.append(gs.b);
    });
    // Las estrellas que caen casi en el mismo sitio se juntan en una con su número (×5) para que no se pisen.
    const rs = Math.max(5.5, 8 / Math.max(k, 0.01)), grupos = [];
    marcas.forEach(([x, y]) => {
      const g = grupos.find((q) => Math.hypot(q.x - x, q.y - y) < rs * 1.6);
      if (g) g.n++; else grupos.push({ x, y, n: 1 });
    });
    grupos.forEach((g) => {
      estrellas.append(s("path", { d: estrella(g.x, g.y, rs), class: "dxa-star" }));
      if (g.n > 1) estrellas.append(s("text", { x: f(g.x + rs * 1.1), y: f(g.y - rs * 0.9), class: "dxa-t dxa-estn", style: `font-size:${f(Math.max(9, 10 / Math.max(k, 0.01)))}px` }, `×${g.n}`));
    });
    svgEl.replaceChildren(defs, g.cent, g.pro, g.per, g.t, g.b, capa, estrellas);
  }

  // Un rótulo centrado en el gajo, solo si cabe (ancho del texto ≈ 0,62 em por letra).
  function rotulo(g, txt, r, a0, a1, color, k, ancho) {
    const size = Math.min(Math.max(8, 11 / Math.max(k, 0.01)), 17); // unas 11 px de pantalla, en unidades del viewBox
    const largo = (a1 - a0) * r;
    if (largo < txt.length * size * (ancho || 0.62) + 8) return;
    const am = (a0 + a1) / 2 - Math.PI / 2;
    const x = f(C + r * Math.cos(am)), y = f(C + r * Math.sin(am) + size * 0.35);
    let giro = (am * 180) / Math.PI + 90; // el texto sigue el arco y nunca queda boca abajo
    if (giro > 90) giro -= 180;
    if (giro <= -90) giro += 180;
    g.append(s("text", { x, y, class: "dxa-t dxa-rot-t", "text-anchor": "middle", transform: `rotate(${f(giro)} ${x} ${y})`, style: `fill:${color};font-size:${size}px` }, txt));
  }
  // Las muestras de la leyenda (`run`, `prox`, `back`, `esp`; otra, la estrella).
  function leySvg(id, ancho, alto) {
    const sv = s("svg", { viewBox: "0 0 22 14", class: "dxa-ley-sw", "aria-hidden": "true", width: ancho, height: alto });
    const rect = (clase, estilo) => s("rect", { x: 1, y: 1, width: 20, height: 12, class: clase, style: estilo });
    if (id === "run") sv.append(rect("e-r"));
    else if (id === "prox") sv.append(s("defs", {}, s("pattern", { id: "dxa-ley-ray", width: 4, height: 4, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, s("rect", { width: 1.6, height: 4, fill: "currentColor" }))), rect("e-n", "fill:url(#dxa-ley-ray)"));
    else if (id === "back") sv.append(rect("e-b"));
    else if (id === "esp") sv.append(rect("e-r esp"));
    else sv.append(s("path", { d: estrella(11, 7, 6.5), class: "dxa-star" }));
    return sv;
  }

  // --- el movimiento desde la última visita --------------------------------------------
  // Una visita empieza cuando el círculo se ve y acaba tras un minuto sin verse. Al empezar se pide lo
  // que ha cambiado desde la anterior y se enseña una vez; la hora se guarda a los 3 s de verlo. Con la
  // vista abierta, cada refresco anima solo lo nuevo. El reparto de vuelos es de `movimiento.js`.
  const SEGUIDA_MS = 60000;
  const VER_MS = 3000;
  const REPASO_MS = 30000;

  // `o`: {clave (dónde se guarda la última visita), url(desde), nodo(), disp(), filtro(), color(id),
  // px(), refrescar(), alAcabar(), siempre (decir «sin cambios» y «0 en producción»)}.
  function movimiento(o) {
  const S = { visita: null, vuelo: null };
  const q = (sel) => o.nodo().querySelector(sel);

  let cargaMov = null;
  function modulo() {
    if (root.SBN_MOVIMIENTO) return Promise.resolve(root.SBN_MOVIMIENTO);
    if (!cargaMov) {
      cargaMov = new Promise((ok) => {
        const el = h("script", { src: "/static/movimiento.js" });
        el.addEventListener("load", () => ok(root.SBN_MOVIMIENTO || null));
        el.addEventListener("error", () => { cargaMov = null; el.remove(); ok(null); });
        document.head.append(el);
      });
    }
    return cargaMov;
  }
  const seVe = () => !!(o.nodo() && o.nodo().isConnected && !document.hidden && o.nodo().getClientRects().length);

  async function pedirMovimientos(v) {
    let m;
    try { m = await o.api(o.url(encodeURIComponent(v.desde))); } catch (_) { return; }
    const mod = await modulo();
    await o.refrescar(); // primero el círculo al día: los vuelos van a sus celdas
    if (S.visita !== v || !mod || !o.disp()) return;
    v.desde = m.desde; v.datos = m; v.pedido = Date.now();
    pintarLinea();
    animar(mod.nuevos(m, v.vistos));
  }
  function vigilar() {
    const ahora = Date.now();
    if (!seVe()) {
      if (S.vuelo) saltar();
      if (S.visita && ahora - S.visita.visto > SEGUIDA_MS) S.visita = null;
      if (S.visita) S.visita.abierta = 0;
      return;
    }
    if (S.visita && ahora - S.visita.visto > SEGUIDA_MS) S.visita = null;
    if (!S.visita) {
      const ultima = lsGet(o.clave) || "";
      S.visita = { ultima, desde: ultima, datos: null, vistos: new Set(), abierta: 0, visto: ahora, pedido: ahora };
      pintarLinea();
      pedirMovimientos(S.visita);
    }
    const v = S.visita;
    v.visto = ahora;
    if (!v.abierta) v.abierta = ahora;
    if (v.datos && ahora - v.abierta >= VER_MS) lsSet(o.clave, v.datos.hasta);
    if (ahora - v.pedido >= REPASO_MS && !S.vuelo) { v.pedido = ahora; pedirMovimientos(v); }
  }

  // Lo que se cuenta es lo de los proyectos elegidos, como el círculo.
  function delFiltro(m) {
    const d = o.disp(), solo = elegidos(o.filtro());
    // Los que se ven dibujados: uno elegido que se queda sin tareas abiertas ya no tiene chip y no cuenta.
    const vistos = d ? d.sectores.map((x) => x.scope) : [];
    const filtrado = vistos.length > 0 && vistos.every((id) => solo.includes(id));
    const va = (x) => !filtrado || vistos.includes(x.s);
    return { desde: m.desde, terminadas: m.terminadas.filter(va), empezadas: m.empezadas.filter(va) };
  }
  function desdeTexto(iso) {
    const d = new Date(iso), hoy = new Date(), ayer = new Date(Date.now() - 86400000);
    const hora = d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
    if (d.toDateString() === hoy.toDateString()) return hora;
    if (d.toDateString() === ayer.toDateString()) return `ayer ${hora}`;
    return `el ${d.getDate()}-${d.getMonth() + 1} ${hora}`;
  }
  function pintarLinea() {
    if (!o.nodo()) return;
    const caja = q(".dxa-mov-t"), rep = q(".dxa-rep");
    const m = S.visita && S.visita.datos ? delFiltro(S.visita.datos) : null;
    const hueco = caja.parentNode;
    if (!m) { poner(caja); delete caja.dataset.clave; rep.hidden = true; hueco.hidden = !o.siempre; return; }
    const t = m.terminadas.length, p = m.terminadas.filter((x) => x.p).length, e = m.empezadas.length;
    rep.hidden = !(t + e) || reducido();
    const cual = periodo(S.visita.ultima, m.desde), cuando = desdeTexto(m.desde);
    const clave = `${m.desde}|${t}|${p}|${e}|${cuando}|${cual}`;
    if (caja.dataset.clave === clave) return; // no se reescribe (ni se vuelve a leer) lo que no cambia
    caja.dataset.clave = clave;
    hueco.hidden = !o.siempre && !(t + e);
    if (!(t + e)) {
      poner(caja, cual === "dia" ? /*tr*/"Sin cambios en las últimas 24 h" : cual === "tope" ? /*tr*/"Sin cambios en los últimos 7 días" : /*tr*/`Sin cambios desde tu última visita (${cuando})`);
      return;
    }
    // Sin `siempre`, lo que está a cero no se dice.
    const acabadas = t || o.siempre
      ? [h("b", {}, `${t} ${t === 1 ? /*tr*/"terminada" : /*tr*/"terminadas"}`), t && (p || o.siempre) ? /*tr*/` (${p} en producción)` : ""] : [];
    const nuevas = e || o.siempre ? `${e} ${e === 1 ? /*tr*/"ha empezado" : /*tr*/"han empezado"}` : "";
    const desde = cual === "dia" ? /*tr*/"En las últimas 24 h: " : cual === "tope" ? /*tr*/"En los últimos 7 días: " : /*tr*/`Desde tu última visita (${cuando}): `;
    poner(caja, desde, ...acabadas, acabadas.length && nuevas ? " · " : "", nuevas);
  }

  function contador(clase, n, txt) {
    const el = q(`.dxa-cont.${clase}`);
    el.hidden = !n.total;
    el.querySelector("b").textContent = `${clase === "prod" ? "✓ " : ""}${n.llegadas}`;
    el.querySelector("span").textContent = txt;
  }
  const celda = (id) => q(`.dxa-svg [data-open="${CSS.escape(id)}"]`);

  function animar(mov) {
    if (!o.disp() || !o.nodo() || !root.SBN_MOVIMIENTO || !seVe() || reducido()) return;
    if (S.vuelo) saltar();
    const M = root.SBN_MOVIMIENTO, svg = q(".dxa-vuelos"), d = o.disp();
    const plan = M.plan(delFiltro(mov));
    if (!plan.vuelos.length) return;
    // Los contadores, en las esquinas de abajo del cuadro, en unidades del viewBox.
    const esq = d.radio * 1.16; // [radio, ángulo]: abajo a la derecha y abajo a la izquierda
    const rutas = M.trayectos(plan, d, RING, { desplegada: [esq, TAU * 0.375], terminada: [esq, TAU * 0.625] });
    svg.setAttribute("viewBox", q(".dxa-svg").getAttribute("viewBox"));
    const u = (2 * d.radio) / Math.max(1, o.px()); // unidades del viewBox por píxel
    const piezas = plan.vuelos.map((v, k) => {
      const sec = d.sectores.find((x) => x.scope === v.s);
      const color = sec ? sec.color : colorCss(o.color(v.s));
      const lado = 11 * u;
      const rect = s("rect", { x: -lado / 2, y: -lado / 2, width: lado, height: lado, class: `dxa-vuelo ${v.tipo}`, style: `--sc:${color}` });
      const g = s("g", { opacity: 0 }, rect);
      if (v.n > 1) g.append(s("text", { x: lado * 0.7, y: 4 * u, class: "dxa-t dxa-vuelo-n", style: `font-size:${f(11 * u)}px` }, `×${v.n}`));
      const celdas = v.tipo === "empezada" ? v.ids.map(celda).filter(Boolean) : [];
      celdas.forEach((c) => c.classList.add("por-llegar"));
      return { v, g, rect, celdas, r: rutas[k], llego: false };
    });
    svg.replaceChildren(...piezas.map((p) => p.g));
    const totales = plan.total;
    const llegadas = { desplegada: 0, terminada: 0 };
    const marcar = () => {
      contador("prod", { total: totales.desplegada, llegadas: llegadas.desplegada }, "en producción");
      contador("resto", { total: totales.terminada, llegadas: llegadas.terminada }, totales.terminada === 1 ? "otra terminada" : "otras terminadas");
    };
    marcar();
    const vuelo = { raf: 0, t0: null, piezas };
    S.vuelo = vuelo;
    document.addEventListener("pointerdown", saltar, { capture: true, passive: true });
    const paso = (ahora) => {
      if (S.vuelo !== vuelo) return;
      if (vuelo.t0 === null) vuelo.t0 = ahora;
      const t = ahora - vuelo.t0;
      piezas.forEach((p) => {
        const x = (t - p.v.t0) / p.v.dur;
        if (x < 0 || p.llego) return;
        if (x >= 1) {
          p.llego = true; p.g.remove();
          p.celdas.forEach((c) => { c.classList.remove("por-llegar"); c.classList.add("llegada"); });
          if (p.v.tipo !== "empezada") { llegadas[p.v.tipo] += p.v.n; marcar(); }
          return;
        }
        const [px, py] = M.punto(p.r, x);
        p.g.setAttribute("transform", `translate(${f(px)} ${f(py)})`);
        p.g.setAttribute("opacity", 1);
        p.rect.classList.toggle("lleno", p.v.tipo !== "empezada" || x > 0.55);
      });
      if (t >= plan.fin) saltar(); else vuelo.raf = root.requestAnimationFrame(paso);
    };
    vuelo.raf = root.requestAnimationFrame(paso);
  }
  // Acaba el efecto (llegó al final o un toque): todo queda como está ahora.
  function saltar(ev) {
    const vuelo = S.vuelo;
    if (!vuelo) return;
    S.vuelo = null;
    root.cancelAnimationFrame(vuelo.raf);
    document.removeEventListener("pointerdown", saltar, { capture: true });
    q(".dxa-vuelos").replaceChildren();
    o.nodo().querySelectorAll(".dxa-cont").forEach((el) => { el.hidden = true; });
    o.nodo().querySelectorAll(".por-llegar, .llegada").forEach((el) => el.classList.remove("por-llegar", "llegada"));
    // Con un toque, lo pendiente se repinta después: antes, el botón tocado cambiaría bajo el dedo.
    const repintar = () => o.alAcabar();
    if (!ev || ev.type !== "pointerdown") { repintar(); return; }
    const luego = () => {
      document.removeEventListener("pointerup", luego, true);
      document.removeEventListener("pointercancel", luego, true);
      setTimeout(repintar, 50);
    };
    document.addEventListener("pointerup", luego, true);
    document.addEventListener("pointercancel", luego, true);
  }
  async function repetir() {
    const v = S.visita;
    if (v && v.datos && await modulo()) animar(v.datos);
  }

  const volando = () => !!S.vuelo;
  return { vigilar, saltar, repetir, linea: pintarLinea, volando };
  }

  // Lo que el movimiento pone dentro del cuadro y debajo de él.
  const capaVuelos = () => [s("svg", { viewBox: "0 0 1000 1000", class: "dxa-vuelos", "aria-hidden": "true" }),
    h("div", { class: "dxa-cont prod", hidden: "" }, h("b", {}), h("span", {})),
    h("div", { class: "dxa-cont resto", hidden: "" }, h("b", {}), h("span", {}))];
  const lineaMovimiento = () => h("div", { class: "dxa-mov" }, h("p", { class: "dxa-mov-t", "aria-live": "polite" }), h("button", { class: "btn sm dxa-rep", type: "button", "data-dxa": "repetir", hidden: "" }, /*tr*/"↻ Repetir"));

  Object.assign(API, { s, dibujar, leySvg, movimiento, capaVuelos, lineaMovimiento });
})(typeof window !== "undefined" ? window : globalThis);
