"use strict";
// El movimiento del círculo de «En directo»: qué celdas salen (terminadas) y cuáles entran
// (empezadas), cómo se agrupan cuando son muchas y por dónde va cada una. Puro, sin DOM: lo pinta
// quien dibuja el círculo (la prueba: tests/test_movimiento_js.py con Node).
(function (root) {
  const C = 500; // centro del viewBox 1000 × 1000, como el círculo
  const MAX = 12; // vuelos por sentido; el resto se agrupa por proyecto
  const VUELO_MS = 700;
  const TANDA_MS = 1600; // lo que tarda en salir y llegar un sentido entero
  const REPOSO_MS = 600; // los contadores se quedan con su cifra final (en total, menos de 4 s)
  const PAUSA_MS = 100;

  const tipoDe = (x) => (x.p ? "desplegada" : "terminada");
  const clave = (x, tipo) => `${tipo}|${x.i}`;

  // Lo que aún no se ha enseñado en esta visita. Anota en `vistos` lo que devuelve.
  function nuevos(mov, vistos) {
    const nuevo = (tipo) => (x) => {
      const k = clave(x, typeof tipo === "function" ? tipo(x) : tipo);
      if (vistos.has(k)) return false;
      vistos.add(k);
      return true;
    };
    return { terminadas: (mov.terminadas || []).filter(nuevo(tipoDe)), empezadas: (mov.empezadas || []).filter(nuevo("empezada")) };
  }

  // Como mucho `max` vuelos: las últimas van sueltas y las demás, en un grupo por proyecto y tipo.
  function agrupar(lista, max) {
    const uno = (x) => ({ tipo: x.tipo, s: x.s, n: 1, ids: [x.i] });
    if (lista.length <= max) return lista.map(uno);
    let sueltas = max;
    let resto;
    for (;;) {
      resto = new Map();
      lista.slice(0, lista.length - sueltas).forEach((x) => {
        const k = `${x.tipo}|${x.s}`;
        const g = resto.get(k) || { tipo: x.tipo, s: x.s, n: 0, ids: [] };
        g.n++; g.ids.push(x.i);
        resto.set(k, g);
      });
      if (sueltas === 0 || sueltas + resto.size <= max) break;
      sueltas--;
    }
    return [...resto.values(), ...lista.slice(lista.length - sueltas).map(uno)];
  }

  // `mov`: {terminadas: [{i, s, p}], empezadas: [{i, s}]}. Primero salen y después entran.
  function plan(mov, max = MAX) {
    const salen = agrupar((mov.terminadas || []).map((x) => ({ i: x.i, s: x.s, tipo: tipoDe(x) })), max);
    const entran = agrupar((mov.empezadas || []).map((x) => ({ i: x.i, s: x.s, tipo: "empezada" })), max);
    const tanda = (vuelos, t0) => {
      const paso = vuelos.length > 1 ? (TANDA_MS - VUELO_MS) / (vuelos.length - 1) : 0;
      vuelos.forEach((v, k) => { v.t0 = Math.round(t0 + k * paso); v.dur = VUELO_MS; });
      return vuelos.length ? vuelos[vuelos.length - 1].t0 + VUELO_MS : t0;
    };
    const finSalen = tanda(salen, 0);
    const fin = tanda(entran, salen.length ? finSalen + PAUSA_MS : 0);
    const total = { desplegada: 0, terminada: 0, empezada: 0 };
    [...salen, ...entran].forEach((v) => { total[v.tipo] += v.n; });
    return { vuelos: [...salen, ...entran], total, fin: (entran.length ? fin : finSalen) + REPOSO_MS };
  }

  const TAU = Math.PI * 2;

  // Por dónde va cada vuelo: `de` y `a` en polares [radio, ángulo] (0 arriba, sentido horario), así
  // rodea el círculo y nunca cruza la cifra del centro. Las que terminan salen del anillo en curso de
  // su proyecto hacia su contador (`destinos[tipo]`); las que empiezan pasan del anillo de próximas a
  // su celda. `d` es la disposición del círculo (`sectores` con las celdas de cada quien).
  function trayectos(p, d, ring, destinos) {
    const medio = (r) => (r[0] + r[1]) / 2;
    const celdas = new Map();
    d.sectores.forEach((sec) => sec.personas.forEach((q) => q.celdas.forEach((c) => celdas.set(c.t.i, c))));
    const cuantos = {};
    p.vuelos.forEach((v) => { const k = `${v.s}|${v.tipo === "empezada"}`; cuantos[k] = (cuantos[k] || 0) + 1; });
    const van = {};
    return p.vuelos.map((v) => {
      const sec = d.sectores.find((x) => x.scope === v.s);
      const k = `${v.s}|${v.tipo === "empezada"}`;
      const pos = van[k] || 0;
      van[k] = pos + 1;
      const angulo = sec ? sec.a0 + ((pos + 0.5) / cuantos[k]) * (sec.a1 - sec.a0) : 0;
      if (v.tipo === "empezada") {
        const c = v.n === 1 ? celdas.get(v.ids[0]) : null;
        const am = c ? (c.a0 + c.a1) / 2 : angulo;
        return { de: [medio(ring.prox), am], a: [c ? medio([c.r0, c.r1]) : medio(ring.run), am] };
      }
      return { de: [medio(ring.run), angulo], a: destinos[v.tipo] };
    });
  }

  // El punto [x, y] del viewBox en `x` (0..1): sin rebote y por el lado corto.
  function punto(r, x) {
    const t = x < 0.5 ? 2 * x * x : 1 - (-2 * x + 2) ** 2 / 2;
    const giro = ((r.a[1] - r.de[1] + Math.PI) % TAU + TAU) % TAU - Math.PI;
    const radio = r.de[0] + (r.a[0] - r.de[0]) * t, angulo = r.de[1] + giro * t - Math.PI / 2;
    return [C + radio * Math.cos(angulo), C + radio * Math.sin(angulo)];
  }

  const API = { MAX, nuevos, agrupar, plan, trayectos, punto };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  else root.SBN_MOVIMIENTO = API;
})(typeof window !== "undefined" ? window : globalThis);
