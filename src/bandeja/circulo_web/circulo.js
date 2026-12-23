"use strict";
// El círculo de «En directo»: de un vistazo, dónde está el trabajo. De dentro afuera: cuántas tareas
// hay en curso, los proyectos, quién lleva cada cosa, lo que corre ahora, lo próximo (rayas) y el
// backlog (celdas huecas). Debajo, «Límites por proyecto»: lo que cada uno ha gastado esta semana y su
// tope. La primera mitad es pura (la prueba tests/test_circulo_js.py con Node); la segunda, DOM.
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

  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : 0);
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

  const idNum = (a, b) => String(a.i).localeCompare(String(b.i), undefined, { numeric: true });
  const porEstrella = (a, b) => (b.x ? 1 : 0) - (a.x ? 1 : 0) || idNum(a, b);

  // `tareas`: [{i, s, w, e, x?, l?}] (lo que sirve /api/directo/anillos); `scopes`: [{id, name, color}] en su
  // orden; `quien(w, scope)` → {name, sigla, cos}; `filtro`: id de proyecto o null (todas).
  function disposicion(tareas, scopes, quien, filtro) {
    const porScope = Object.create(null);
    (Array.isArray(tareas) ? tareas : []).forEach((t) => {
      if (!t || typeof t !== "object" || !t.i || !ESTADOS[t.e]) return;
      (porScope[t.s] || (porScope[t.s] = [])).push(t);
    });
    const orden = (scopes || []).map((s) => s.id);
    Object.keys(porScope).forEach((id) => { if (orden.indexOf(id) < 0) orden.push(id); });
    const info = (id) => (scopes || []).find((s) => s.id === id) || { id, name: id, color: "#8f98a6" };
    const vivos = orden.filter((id) => porScope[id] && (!filtro || id === filtro));
    const cuentas = { r: 0, a: 0, n: 0, b: 0, sp: 0 }; // sp: las «sin proceso», ya contadas en a
    const sectores = vivos.map((id) => {
      const per = Object.create(null), lista = [];
      porScope[id].forEach((t) => {
        cuentas[t.e]++;
        if (t.sp) cuentas.sp++;
        let p = per[t.w];
        if (!p) {
          const q = quien(t.w, id) || {};
          p = per[t.w] = { who: t.w, name: String(q.name || t.w), sigla: String(q.sigla || t.w).slice(0, 8), yo: t.w === "yo", rr: [], n: [], b: [] };
          lista.push(p);
        }
        (t.e === "n" ? p.n : t.e === "b" ? p.b : p.rr).push(t);
      });
      lista.forEach((p) => {
        [p.rr, p.n, p.b].forEach((x) => x.sort(porEstrella));
      });
      lista.sort((a, b) => (a.yo ? 1 : 0) - (b.yo ? 1 : 0) || b.rr.length - a.rr.length || b.n.length - a.n.length || a.name.localeCompare(b.name));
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
    // Con pocas tareas las bandas van casi vacías: el backlog se arrima a las próximas y el círculo no queda diminuto.
    const todasCeldas = sectores.flatMap((sec) => sec.personas.flatMap((p) => p.celdas));
    const fin = todasCeldas.reduce((m, c) => (c.t.e === "b" ? m : Math.max(m, c.r1)), RING.run[1] + 6);
    const hueco = Math.max(0, RING.back[0] - (fin + 8));
    todasCeldas.forEach((c) => { if (c.t.e === "b") { c.r0 -= hueco; c.r1 -= hueco; } });
    let radio = RING.run[1];
    sectores.forEach((sec) => sec.personas.forEach((p) => p.celdas.forEach((c) => { if (c.r1 > radio) radio = c.r1; })));
    return { sectores, cuentas, total: cuentas.r + cuentas.a + cuentas.n + cuentas.b, radio: Math.ceil(radio / 10) * 10 + 14 };
  }

  // Frase que lee el círculo: solo cifras que salen de los datos. Las que están en curso ya las dice el centro.
  function lectura(c) {
    const pl = (n, a, b) => `${n} ${n === 1 ? a : b}`;
    if (!(c.r + c.a + c.n + c.b)) return "No hay tareas abiertas.";
    return [
      ...(c.a - (c.sp || 0) > 0 ? [pl(c.a - (c.sp || 0), "espera algo", "esperan algo")] : []),
      ...(c.sp ? [`${c.sp} sin nadie detrás`] : []),
      pl(c.n, "próxima", "próximas"),
      `${c.b} en backlog`,
    ].join(" · ");
  }

  // «Tienda» → TIENDA; «Mi web nueva» → MI WEB (la primera palabra, y la segunda si la primera es corta).
  function nombreCorto(nombre) {
    const w = String(nombre).replace(/\s*\(.*\)\s*/, "").split(/\s+/).filter(Boolean);
    const a = w[0] || "";
    return (a.length < 3 && w[1] ? `${a} ${w[1]}` : a).slice(0, 12).toUpperCase();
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

  const API = { nombreCorto, rotulos, RING, ESTADOS, tinta, arco, rejilla, disposicion, lectura, millones };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (typeof window === "undefined" || !root.BandejaExt) return;

  // --- DOM ---------------------------------------------------------------------------------------
  const { api, h } = root.BandejaExt;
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
  const FILTRO_KEY = "bandeja-circulo-filtro";

  const S = { nodo: null, limites: null, ctx: null, datos: null, filtro: lsGet(FILTRO_KEY) || "", huella: "", ultimo: 0, pide: null, error: "", errorLimite: "" };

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
    svgEl.setAttribute("viewBox", `${C - d.radio} ${C - d.radio} ${2 * d.radio} ${2 * d.radio}`); // el círculo ocupa el cuadro entero
    const k = tam() / (2 * d.radio);
    const defs = s("defs");
    const g = { cent: s("g", { class: "dxa-g dxa-g0" }), pro: s("g", { class: "dxa-g dxa-g1" }), per: s("g", { class: "dxa-g dxa-g1" }), t: s("g", { class: "dxa-g dxa-g2" }), b: s("g", { class: "dxa-g dxa-g3" }) };
    const capa = s("g", { class: "dxa-rot", "aria-hidden": "true" });
    const estrellas = s("g", { class: "dxa-est", "aria-hidden": "true" });
    const marcas = [];
    // El centro: cuántas están en curso ahora mismo.
    g.cent.append(
      s("circle", { cx: C, cy: C, r: RING.centro[1], class: "cir-centro" }),
      s("text", { x: C, y: C + 6, class: "cir-t cir-num", "text-anchor": "middle" }, String(d.cuentas.r)),
      s("text", { x: C, y: C + 24, class: "cir-t cir-sub", "text-anchor": "middle" }, "en curso"),
    );
    const cortos = rotulos(scopes.map((x) => String(x.name)));
    d.sectores.forEach((sec, si) => {
      const col = sec.color;
      defs.append(s("pattern", { id: `dxa-ray-${si}`, width: 5, height: 5, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
        s("rect", { width: 5, height: 5, fill: col, "fill-opacity": 0.12 }), s("rect", { width: 1.7, height: 5, fill: col, "fill-opacity": 0.85 })));
      const clase = `dxa-sec s${si}`;
      const gs = { pro: s("g", { style: `--sc:${col}`, class: clase }), per: s("g", { style: `--sc:${col}`, class: clase }), t: s("g", { style: `--sc:${col}`, class: clase }), b: s("g", { style: `--sc:${col}`, class: clase }) };
      // Anillo 1: el proyecto, de lado a lado de su gajo.
      const rc = s("path", { d: arco(RING.pro[0], RING.pro[1], sec.a0, sec.a1), class: "dxa-pro", "data-scope": sec.scope, "data-tip": `${sec.name} · ${sec.total} tareas abiertas`, tabindex: "0", role: "button", "aria-label": `Ver solo ${sec.name}` });
      gs.pro.append(rc);
      rotulo(capa, cortos.get(sec.name) || nombreCorto(sec.name), (RING.pro[0] + RING.pro[1]) / 2, sec.a0, sec.a1, "var(--text)", k, 0.62);
      sec.personas.forEach((p) => {
        const info = `${p.name} en ${sec.name}: ${p.rr.length} en curso, ${p.n.length} próximas, ${p.b.length} en backlog${p.ocultas ? ` (${p.ocultas} no caben en el dibujo)` : ""}`;
        gs.per.append(s("path", { d: arco(RING.per[0], RING.per[1], p.a0, p.a1), class: `dxa-per${p.yo ? " yo" : ""}`, "data-tip": info }));
        rotulo(capa, p.sigla, (RING.per[0] + RING.per[1]) / 2, p.a0, p.a1, "var(--text)", k, 0.62);
        p.celdas.forEach((c) => {
          const t = c.t, en = t.e;
          const nombre = (en === "n" ? /*tr*/"próxima" : en === "b" ? "backlog" : en === "a" ? (t.sp ? "en curso, pero sin nadie detrás" : /*tr*/"espera algo") : "en curso") + (t.x ? /*tr*/" · estrella" : "");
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
    return d;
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
  const tam = () => (S.nodo ? (S.nodo.querySelector(".dxa-fig") || {}).clientWidth || 640 : 640); // px del cuadro

  function armar() {
    const n = h("section", { class: "dxa", "aria-label": "El trabajo en anillos" });
    const fig = h("div", { class: "dxa-fig" });
    fig.append(s("svg", { viewBox: "0 0 1000 1000", class: "dxa-svg", role: "img", "aria-label": "El trabajo por proyecto" }));
    n.append(
      h("div", { class: "dxa-top" }, h("div", { class: "dxa-chips", role: "group", "aria-label": "Proyecto" })),
      h("div", { class: "dxa-cuerpo" }, fig, h("aside", { class: "dxa-lado" })),
      h("div", { class: "dxa-suelo", "aria-hidden": "true" }));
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
    const huella = JSON.stringify([v.tareas, v.proyectos, S.filtro, S.error, tam() < 500]);
    if (huella === S.huella) return;
    const primera = S.huella === "";
    S.huella = huella;
    const todas = disposicion(v.tareas, v.proyectos, S.ctx.quien, "");
    const filtro = todas.sectores.some((x) => x.scope === S.filtro) ? S.filtro : "";
    const mk = (id, nombre, color, n) => h("button", { class: `dxa-chip${filtro === id ? " on" : ""}`, type: "button", "data-filtro": id, "aria-pressed": String(filtro === id), title: `${n} tareas abiertas` },
      color ? h("span", { class: "dot", style: `background:${colorCss(color)}` }) : null, h("span", {}, nombre), h("span", { class: "dxa-cc" }, String(n)));
    poner(q(".dxa-chips"), mk("", "Todos", null, todas.total), ...todas.sectores.map((x) => mk(x.scope, x.name, x.color, x.total)));
    const d = dibujar(v, q(".dxa-svg"), v.proyectos, filtro);
    pintarLado(v, d, filtro);
    if (primera && !reducido()) q(".dxa-svg").classList.add("emerge");
  }

  function pintarLado(v, d, filtro) {
    const claves = [["run", "En curso", /*tr*/"color lleno"], ["prox", "Próximas", /*tr*/"rayas"], ["back", "Backlog", /*tr*/"celda hueca"]];
    const leyenda = h("ul", { class: "dxa-ley", "aria-label": "Cómo leer el círculo" },
      ...claves.map(([id, nombre, forma]) => h("li", {}, leySvg(id), h("span", {}, h("b", {}, nombre), ` · ${forma}`))),
      h("li", {}, leySvg("esp"), h("span", {}, h("b", {}, "Espera algo"), /*tr*/" · borde rojo")),
      h("li", {}, leySvg("star"), h("span", {}, h("b", {}, "Estrella"), /*tr*/" · prioridad 1")));
    const todas = v.tareas.filter((t) => t.x && (!filtro || t.s === filtro));
    const lst = todas.length
      ? h("div", { class: "dxa-estrellas" }, h("h3", {}, todas.length > 8 ? `Estrellas 8 de ${todas.length}` : `Estrellas ${todas.length}`),
        ...todas.slice(0, 8).map((t) => h("button", { class: "dxa-el", type: "button", "data-open": t.i }, h("span", { class: "id" }, t.i), h("span", { class: "tt" }, t.l || t.i))))
      : null;
    poner(q(".dxa-lado"),
      h("p", { class: "dxa-lectura" }, lectura(d.cuentas)),
      v.tareas.length ? null : h("p", { class: "dxa-vacio" }, "Pide a Claude en un chat que apunte en el tablero las tareas de tu proyecto y saldrán aquí."),
      leyenda, lst);
  }
  function leySvg(id) {
    const sv = s("svg", { viewBox: "0 0 22 14", class: "dxa-ley-sw", "aria-hidden": "true", width: 22, height: 14 });
    const rect = (clase, estilo) => s("rect", { x: 1, y: 1, width: 20, height: 12, class: clase, style: estilo });
    if (id === "run") sv.append(rect("e-r"));
    else if (id === "prox") sv.append(s("defs", {}, s("pattern", { id: "cir-ley-ray", width: 4, height: 4, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, s("rect", { width: 1.6, height: 4, fill: "currentColor" }))), rect("e-n", "fill:url(#cir-ley-ray)"));
    else if (id === "back") sv.append(rect("e-b"));
    else if (id === "esp") sv.append(rect("e-r esp"));
    else sv.append(s("path", { d: estrella(11, 7, 6.5), class: "dxa-star" }));
    return sv;
  }

  function alClic(ev) {
    const ch = ev.target.closest(".dxa-chip"), sec = ev.target.closest("[data-scope]");
    if (ch || sec) {
      const id = ch ? ch.dataset.filtro : sec.dataset.scope === S.filtro ? "" : sec.dataset.scope;
      S.filtro = id; lsSet(FILTRO_KEY, id); pintar();
      const b = q(`.dxa-chip[data-filtro="${CSS.escape(id)}"]`);
      if (b) b.focus({ preventScroll: true });
    } else if (ev.target.closest('[data-cir="reintentar"]')) refrescar(true);
  }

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
