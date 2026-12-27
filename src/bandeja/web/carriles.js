"use strict";
// Carriles de subagentes: una fila por agente con su tramo en el tiempo, para ver quién va a la vez y quién espera a
// quién. Lo usan la tarjeta del hilo (2 o más subagentes en una respuesta) y el panel «Subagentes» (app.js).
// `calcular` y `reloj` no tocan el DOM: tests/js/carriles.test.js las carga con `require`. Lo que escriben los agentes
// (nombres, encargos, actividad) entra siempre como texto.
(function (root) {
  const VIVOS = new Set(["running", "async_launched", "pending"]);
  const PARADOS = new Set(["stopped", "killed"]);
  const sinConfirmar = (st) => !VIVOS.has(st) && !PARADOS.has(st) && st !== "completed" && st !== "failed"; // no se sabe cómo acabó
  const PASOS_EJE = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 43200, 86400];
  const GENERICOS = new Set(["", "general-purpose", "claude", "fork", "subagente"]);
  const fecha = (v) => { const t = Date.parse(v || ""); return Number.isFinite(t) ? t / 1000 : null; };

  // 0:47, 12:05, 1:02:09
  function reloj(s) {
    const n = Math.max(0, Math.floor(+s || 0)), dos = (x) => String(x).padStart(2, "0");
    return n < 3600 ? `${Math.floor(n / 60)}:${dos(n % 60)}` : `${Math.floor(n / 3600)}:${dos(Math.floor(n / 60) % 60)}:${dos(n % 60)}`;
  }

  // Qué se lee primero: la persona o el tipo («cto», «Explore»); si es genérico, el encargo.
  function nombres(a) {
    const tipo = String(a.type || "").split(":").pop(), que = String(a.description || "");
    return GENERICOS.has(tipo) ? { nombre: que, detalle: "" } : { nombre: tipo, detalle: que };
  }

  // De `[{ id, padre, agente }]` a lo que se dibuja, en segundos desde que arrancó el primero: el orden (cada uno bajo
  // su padre), el tramo de cada fila, los ratos en que solo trabajaba Claude y las marcas del eje. Sin hora de inicio
  // o de fin no hay tramo (`a: null`): se enseña la fila, no una barra inventada.
  function calcular(lista, ahora, desde) {
    const con = lista.map((x) => {
      const ag = x.agente || {}, vivo = VIVOS.has(ag.status), a = fecha(ag.startedAt);
      let b = null;
      if (a !== null) b = vivo ? ahora : fecha(ag.endedAt) ?? (ag.ms != null ? a + ag.ms / 1000 : null);
      return { id: x.id, padre: x.padre || null, agente: ag, vivo, a: b === null ? null : a, b: b === null ? null : Math.max(a, b), aparte: !!x.aparte };
    });
    const ids = new Set(con.map((x) => x.id)), filas = [], vistos = new Set();
    const baja = (padre, nivel) => {
      const hijos = con.filter((x) => !x.aparte && (x.padre && x.padre !== x.id && ids.has(x.padre) ? x.padre : null) === padre);
      hijos.sort((p, q) => (p.a ?? Infinity) - (q.a ?? Infinity) || 0);
      for (const x of hijos) {
        if (vistos.has(x.id)) continue;
        vistos.add(x.id);
        filas.push({ ...x, padre, nivel });
        baja(x.id, nivel + 1);
      }
    };
    baja(null, 0);
    for (const x of con) if (!vistos.has(x.id)) filas.push({ ...x, padre: null, nivel: 0 }); // las de aparte (o un ciclo), al final
    const agentes = filas.filter((x) => !x.aparte), hay = (agentes.length ? agentes : filas).filter((x) => x.a !== null);
    const fuera = { filas, total: 0, vivos: agentes.filter((x) => x.vivo).length, agentes: agentes.length, fallos: agentes.filter((x) => x.agente.status === "failed").length, parados: agentes.filter((x) => PARADOS.has(x.agente.status)).length, dudas: agentes.filter((x) => sinConfirmar(x.agente.status)).length, claude: [], eje: [], min: 0, max: 1 };
    if (!hay.length) return fuera;
    const cero = Math.min(...hay.map((x) => x.a)), total = Math.max(...hay.map((x) => x.b)) - cero;
    // Un poco de sitio delante para lo que hizo Claude antes de repartir: entre el 3 % y la octava parte.
    const antes = desde == null ? 0 : Math.max(0, cero - desde);
    const max = Math.max(1, total), min = 0 - Math.min(Math.max(antes, max * 0.03), max * 0.125);
    for (const x of filas) if (x.a !== null) { x.a = Math.max(min, x.a - cero); x.b = Math.min(max, Math.max(x.a, x.b - cero)); }
    let hasta = min;
    for (const x of agentes.filter((y) => y.a !== null && !y.nivel).sort((p, q) => p.a - q.a)) {
      if (x.a - hasta > max * 0.004) fuera.claude.push([hasta, x.a]);
      hasta = Math.max(hasta, x.b);
    }
    const paso = PASOS_EJE.find((p) => max / p <= 5) || Math.ceil(max / 5 / 86400) * 86400;
    for (let t = 0; t <= max - paso * 0.3 || !t; t += paso) fuera.eje.push(t);
    return Object.assign(fuera, { total, min, max });
  }

  const nodo = (tag, clase, texto) => { const e = document.createElement(tag); if (clase) e.className = clase; if (texto != null) e.textContent = texto; return e; };
  const escribir = (el, t) => { if (el.textContent !== t) el.textContent = t; };
  const SVG = "http://www.w3.org/2000/svg";

  // Un solo reloj para todas las tarjetas a la vista; se para cuando ya no queda ninguna con alguien trabajando.
  const vivas = new Set();
  let tic = null;
  function latir() {
    if (tic || !vivas.size) return;
    tic = setInterval(() => {
      for (const c of vivas) { if (!c.el.isConnected) vivas.delete(c); else c.pintar(); }
      if (!vivas.size) { clearInterval(tic); tic = null; }
    }, 1000);
  }

  // `o`: { datos() → { lista, desde }, texto { … }, tarjeta (plegable, en el hilo), alAbrir(id) (en el panel), estado(agente),
  // detalle(agente) → «Sonnet · 64 k tokens» }
  class Carriles {
    constructor(o) {
      this.o = o;
      this.filas = new Map();
      this.abierta = null;
      this.el = nodo("section", o.tarjeta ? "carriles tarjeta" : "carriles");
      this.cuerpo = nodo("div", "cl-cuerpo");
      this.eje = nodo("div", "cl-eje");
      this.eje.setAttribute("aria-hidden", "true");
      this.lineas = document.createElementNS(SVG, "svg");
      this.lineas.setAttribute("class", "cl-lineas");
      this.lineas.setAttribute("aria-hidden", "true");
      this.raiz = this._fila("div");
      this.raiz.caja.classList.add("raiz");
      this.raiz.nombre.textContent = "Claude";
      this.raiz.detalle.textContent = o.texto.claude;
      this.aparte = nodo("h4", "cl-aparte");
      this.cuerpo.append(this.lineas, this.eje, this.raiz.caja);
      if (o.tarjeta) {
        this.cab = nodo("button", "cl-cab");
        this.cab.type = "button";
        this.punto = nodo("span", "cl-punto");
        this.titulo = nodo("b");
        this.cuenta = nodo("small");
        this.mini = nodo("span", "cl-mini");
        this.mini.setAttribute("aria-hidden", "true");
        this.total = nodo("span", "cl-total");
        this.cab.append(this.punto, this.titulo, this.cuenta, this.mini, this.total, nodo("span", "cl-chev"));
        this.cab.addEventListener("click", () => this.desplegar(!this.el.classList.contains("abierta")));
        this.el.append(this.cab);
      }
      this.el.append(this.cuerpo);
      this.desplegar(!o.tarjeta);
      if (root.ResizeObserver) new ResizeObserver(() => this._unir()).observe(this.cuerpo);
    }

    desplegar(si) {
      this.el.classList.toggle("abierta", si);
      if (this.cab) this.cab.setAttribute("aria-expanded", String(si));
      if (si) this._unir();
    }

    // Abre (o cierra) el detalle de una fila; uno a la vez, para que los carriles sigan juntos.
    abrir(id) {
      this.abierta = id;
      for (const [k, f] of this.filas) {
        const si = k === id && !!f.hueco.firstChild;
        f.caja.classList.toggle("sel", si);
        f.hueco.hidden = !si;
        if (f.hueco.firstChild) f.caja.setAttribute("aria-expanded", String(si));
      }
      this._unir();
    }

    // Mete la tarjeta de siempre (informe, pasos y encargo) como detalle de su fila.
    detalle(id, el) {
      const f = this.filas.get(id) || this._alta(id);
      f.hueco.replaceChildren(el);
      f.caja.setAttribute("aria-expanded", "false");
    }

    _fila(tag) {
      const caja = nodo(tag, "cl-fila"), quien = nodo("span", "cl-quien"), pista = nodo("span", "cl-pista"), nombre = nodo("b"), detalle = nodo("small"), dur = nodo("span", "cl-dur"), estado = nodo("span", "sr");
      pista.setAttribute("aria-hidden", "true");
      quien.append(nombre, detalle);
      caja.append(quien, pista, dur, estado);
      return { caja, quien, nombre, detalle, pista, dur, estado };
    }

    _alta(id, fija) {
      const f = this._fila(fija ? "div" : "button");
      f.caja.dataset.id = id;
      f.hueco = nodo("div", "cl-hueco");
      f.hueco.hidden = true;
      f.barra = nodo("i");
      f.pista.append(f.barra);
      f.acto = nodo("span", "cl-acto");
      if (!this.o.tarjeta) f.quien.append(f.acto);
      if (!fija) {
        f.caja.type = "button";
        f.caja.addEventListener("click", () => (this.o.alAbrir ? this.o.alAbrir(id) : this.abrir(this.abierta === id ? null : id)));
      }
      this.filas.set(id, f);
      return f;
    }

    // Deja de contar el tiempo (el panel, al cerrarse); el siguiente `pintar` lo retoma.
    parar() { vivas.delete(this); }

    pintar() {
      const { lista, desde } = this.o.datos();
      const c = (this.c = calcular(lista, Date.now() / 1000, desde)), T = this.o.texto, ancho = c.max - c.min;
      const x = (s) => `${(((s - c.min) / ancho) * 100).toFixed(3)}%`, w = (a, b) => `${(((b - a) / ancho) * 100).toFixed(3)}%`;
      const orden = [];
      for (const d of c.filas) {
        const f = this.filas.get(d.id) || this._alta(d.id, d.aparte), a = d.agente, fallo = a.status === "failed";
        const n = nombres(a), estado = this.o.estado(a);
        if (d.aparte && !orden.includes(this.aparte)) orden.push(this.aparte);
        orden.push(f.caja, f.hueco);
        f.caja.classList.toggle("viva", d.vivo);
        f.caja.classList.toggle("mal", fallo);
        f.caja.style.setProperty("--nivel", String(Math.min(d.nivel, 3)));
        escribir(f.nombre, n.nombre || T.agente);
        // El estado va también escrito, y lo primero, cuando no es ni trabajando ni hecho: el color solo no basta y el final se corta.
        escribir(f.detalle, [d.vivo || a.status === "completed" ? "" : estado, n.detalle, this.o.tarjeta ? "" : this.o.detalle(a)].filter(Boolean).join(" · "));
        f.quien.title = [f.nombre.textContent, f.detalle.textContent].filter(Boolean).join(" · ");
        escribir(f.acto, d.vivo ? String(a.activity || "") : "");
        escribir(f.dur, d.a === null ? (a.ms != null ? reloj(a.ms / 1000) : "") : reloj(d.b - d.a));
        escribir(f.estado, estado || "");
        f.barra.hidden = d.a === null;
        if (d.a !== null) { f.barra.style.left = x(d.a); f.barra.style.width = w(d.a, d.b); }
      }
      const estanEn = new Set(c.filas.map((d) => d.id));
      for (const id of [...this.filas.keys()]) if (!estanEn.has(id)) this.filas.delete(id); // de otra respuesta (el panel)
      const nAparte = c.filas.length - c.agentes;
      if (nAparte) escribir(this.aparte, T.aparte(nAparte));
      // Solo se recoloca si cambió el orden: mover un nodo le quita el foco al teclado.
      const estan = [...this.cuerpo.children].slice(3);
      if (estan.length !== orden.length || orden.some((e, i) => e !== estan[i])) {
        const foco = document.activeElement;
        this.cuerpo.append(...orden);
        for (const e of estan) if (!orden.includes(e)) e.remove();
        if (foco && foco !== document.activeElement && this.cuerpo.contains(foco)) foco.focus({ preventScroll: true });
      }
      this._tramos(this.raiz.pista, c.claude.map(([a, b]) => [x(a), w(a, b)]));
      this.eje.replaceChildren(...c.eje.map((t) => { const e = nodo("span", t ? "" : "cero", reloj(t)); e.style.left = x(t); return e; }));
      if (this.cab) {
        this.el.classList.toggle("viva", !!c.vivos);
        escribir(this.titulo, T.agentes(c.agentes));
        this.el.classList.toggle("fallida", !c.vivos && !!c.fallos);
        escribir(this.cuenta, T.cuenta(c));
        escribir(this.total, c.total ? reloj(c.total) : "");
        const ds = c.filas.filter((d) => d.a !== null).slice(0, 6);
        this._tramos(this.mini, ds.map((d) => [x(d.a), w(d.a, d.b), d.vivo ? "viva" : d.agente.status === "failed" ? "mal" : ""]));
      }
      this._unir();
      if (c.vivos || c.filas.some((d) => d.vivo)) { vivas.add(this); latir(); } else vivas.delete(this);
    }

    _tramos(caja, tramos) {
      while (caja.children.length > tramos.length) caja.lastChild.remove();
      tramos.forEach(([left, width, clase], i) => {
        const e = caja.children[i] || caja.appendChild(nodo("i"));
        e.style.left = left; e.style.width = width; e.className = clase || "";
      });
    }

    // Las líneas de encargo: de la fila de quien lo lanza al principio del tramo. En el móvil las esconde el CSS.
    _unir() {
      const c = this.c, base = this.cuerpo.getBoundingClientRect();
      if (!c || !base.width || getComputedStyle(this.lineas).display === "none") return;
      const y = (f) => { const r = f.pista.getBoundingClientRect(); return Math.round(r.top - base.top + r.height / 2) + 0.5; };
      const pista = this.raiz.pista.getBoundingClientRect(), px = (s) => pista.left - base.left + ((s - c.min) / (c.max - c.min)) * pista.width;
      const trazos = [];
      for (const d of c.filas) {
        const f = this.filas.get(d.id);
        if (d.aparte || d.a === null || !f) continue;
        const de = d.padre ? this.filas.get(d.padre) : this.raiz, X = Math.round(Math.max(px(c.min), px(d.a) - 7)) + 0.5, Y = y(f), curva = Math.min(6, Math.max(0, px(d.a) - X));
        trazos.push([/*id*/`M${X} ${y(de) + (d.padre ? 5 : 0)}V${Y - curva}Q${X} ${Y} ${X + curva} ${Y}`, d.id === this.abierta]);
      }
      trazos.sort((p, q) => p[1] - q[1]); // la elegida, encima
      while (this.lineas.children.length > trazos.length) this.lineas.lastChild.remove();
      trazos.forEach(([t, sel], i) => {
        const p = this.lineas.children[i] || this.lineas.appendChild(document.createElementNS(SVG, "path"));
        if (p.getAttribute("d") !== t) p.setAttribute("d", t);
        p.setAttribute("class", sel ? "sel" : "");
      });
    }
  }

  const api = { calcular, reloj, nombres, Carriles };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SBCarriles = api;
})(typeof window !== "undefined" ? window : globalThis);
