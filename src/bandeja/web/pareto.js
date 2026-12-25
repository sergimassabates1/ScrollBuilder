"use strict";
// Calidad frente a precio de los modelos (frontera de Pareto), en SVG propio. Datos: `GET /api/pareto`.
// Todo texto con textContent (CSP). Componente en DESIGN.md §5 («Gráfico de calidad y precio»).
//
//   SBPareto.montar(contenedor, op) -> { elegir(sel), destruir() }
//   SBPareto.plegado(op)            -> <details> «Comparar calidad y precio» (carga al abrirlo)
//
// op = { grafico: "imagen" | "codigo",
//        proveedor?: "openrouter" | …     // solo lo de este proveedor cuenta como elegible
//        datos?: {…}                      // en vez de pedirlos: los del selector de modelo del chat (grafico "chat")
//        elegido?: id | {proveedor, modelo},
//        alElegir?(id, opcion) }          // al tocar uno elegible; opcion = {proveedor, modelo}
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const { api, h, poner } = window.SBN;
  let serie = 0;

  function s(tag, attrs, ...hijos) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) el.setAttribute(k, v);
    el.append(...hijos);
    return el;
  }

  let datos = null;
  async function cargar() {
    if (!datos) datos = api("/api/pareto").catch((e) => { datos = null; throw e; });
    return datos;
  }

  const num = (v, max = 3) => Number(v).toLocaleString("es-ES", { maximumFractionDigits: max, maximumSignificantDigits: v < 1 ? 3 : undefined });
  const fecha = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "numeric" });
  const UNIDAD = { imagen: "por imagen", codigo: "por M de tokens" };
  // En el chat no hay dinero: es lo que gasta de la cuota de una suscripción, frente a Sonnet.
  const EJE_CHAT = "Gasto frente a Sonnet (≈) →";
  const PROVEEDOR = { openrouter: "OpenRouter", openai: "OpenAI", fal: "fal.ai", local: "En este equipo", groq: "Groq", claude: "Claude", "opencode-go": "OpenCode Go" };

  function precio(g, m) {
    if (g === "chat") return `≈${Number(m.precio).toLocaleString("es-ES", { maximumSignificantDigits: 2 })}× Sonnet`;
    if (m.local) return m.vram_gb === null ? "VRAM sin dato" : `${num(m.vram_gb)} GB de VRAM`;
    if (m.precio === null) return "precio sin publicar";
    return `${m.aproximado ? "≈ " : ""}${num(m.precio)} $ ${UNIDAD[g]}`;
  }
  const calidad = (g, m) => (m.calidad === null ? "sin medida todavía" : /*tr*/`${num(m.calidad, 0)} puntos`);

  const opcionDe = (op, m) => m.opciones.find((o) => !op.proveedor || o.proveedor === op.proveedor) || null;
  function esElegido(op, m) {
    const e = op.elegido;
    if (!e) return false;
    if (typeof e === "string") return e === m.id && (!op.proveedor || !!opcionDe(op, m));
    return m.opciones.some((o) => o.proveedor === e.proveedor && o.modelo === e.modelo);
  }
  function estado(op, m) {
    if (m.estado) return m.estado;
    if (esElegido(op, m)) return "Elegido";
    if (opcionDe(op, m)) return "Lo puedes elegir en Scroll Builder";
    if (m.opciones.length) return `Se elige en: ${[...new Set(m.opciones.map((o) => PROVEEDOR[o.proveedor] || o.proveedor))].join(", ")}`;
    return "Solo de referencia";
  }
  const descripcion = (g, op, m) => `${m.nombre}: ${calidad(g, m)}, ${precio(g, m)}. ${m.enFrontera ? "En la frontera. " : ""}${estado(op, m)}.${m.nota ? ` ${m.nota}` : ""}`;

  // Las marcas 1-2-5 de cada década, sin que se pisen.
  function marcasLog(min, max, x) {
    const out = [];
    let ultimo = -Infinity;
    for (let d = Math.floor(Math.log10(min)); d <= Math.ceil(Math.log10(max)); d++) {
      for (const k of [1, 2, 5]) {
        const v = k * 10 ** d;
        if (v >= min && v <= max && x(v) - ultimo >= 42) { out.push(v); ultimo = x(v); }
      }
    }
    return out;
  }
  function marcasLineales(min, max, n) {
    const bruto = (max - min) / n, base = 10 ** Math.floor(Math.log10(bruto));
    const paso = [1, 2, 2.5, 5, 10].map((k) => k * base).find((p) => p >= bruto);
    const out = [];
    for (let v = Math.ceil(min / paso) * paso; v <= max + 1e-9; v += paso) out.push(Number(v.toFixed(6)));
    return out;
  }

  // Dónde cabe una etiqueta: cerca de su punto y cada vez más lejos, sin pisar otra ni un punto.
  function colocar(px, py, ancho, ocupado, caja) {
    const alto = 15;
    const chocan = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
    for (let lejos = 0; lejos <= 240; lejos += 8) {
      const sitios = [
        [px - ancho / 2, py - 9 - alto - lejos], [px - ancho / 2, py + 9 + lejos],
        [px - ancho - 9 - lejos / 2, py - alto / 2 - lejos], [px + 9 + lejos / 2, py - alto / 2 - lejos],
        [px - ancho - 9 - lejos / 2, py - alto / 2 + lejos], [px + 9 + lejos / 2, py - alto / 2 + lejos],
      ];
      for (let [x, y] of sitios) {
        x = Math.max(caja.x0, Math.min(x, caja.x1 - ancho));
        const r = { x, y, w: ancho, h: alto };
        if (y >= 0 && y + alto <= caja.y1 && !ocupado.some((o) => chocan(r, o))) return r;
      }
    }
    return null;
  }

  function montar(contenedor, op) {
    const id = `pa-${++serie}`;
    const raiz = h("div", { class: "pa", "data-grafico": op.grafico });
    const lienzo = h("div", { class: "pa-lienzo" });
    const ficha = h("p", { class: "pa-ficha", role: "status", "aria-live": "polite" });
    contenedor.append(raiz);
    poner(raiz, h("div", { class: "loading local" }, "Cargando la comparación…"));
    let g = null, ancho = 0, vivo = true, verTodos = false, mirado = null;

    const ro = new ResizeObserver(() => { if (g && lienzo.clientWidth && Math.abs(lienzo.clientWidth - ancho) > 1) dibujar(); });

    function mirar(m) {
      mirado = m.clave;
      ficha.textContent = descripcion(op.grafico, op, m);
    }
    function tocar(m) {
      const o = opcionDe(op, m);
      mirar(m);
      if (o && op.alElegir) op.alElegir(m.id, o);
    }

    function dibujar() {
      ancho = lienzo.clientWidth || 320;
      const W = ancho, chat = op.grafico === "chat", H = chat ? 210 : W < 520 ? 270 : 330;
      const nube = g.modelos.filter((m) => !m.local && m.calidad !== null && m.precio !== null);
      if (!nube.length) { poner(lienzo); return; }
      const M = { i: 44, d: 10, a: 12, b: 38 };
      const precios = nube.map((m) => m.precio), qs = nube.map((m) => m.calidad);
      const pmin = Math.min(...precios) / 1.35, pmax = Math.max(...precios) * 1.35;
      const aire = (Math.max(...qs) - Math.min(...qs)) * 0.14 || 1;
      const qmin = Math.min(...qs) - aire, qmax = Math.max(...qs) + aire;
      const x = (p) => M.i + (Math.log(p / pmin) / Math.log(pmax / pmin)) * (W - M.i - M.d);
      const y = (q) => M.a + ((g.mejor === "alto" ? qmax - q : q - qmin) / (qmax - qmin)) * (H - M.a - M.b);

      const svg = s("svg", { class: "pa-svg", width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "group",
        "aria-label": chat ? "Calidad de cada modelo frente a lo que gasta de tu suscripción. Los mismos modelos están en la lista de debajo." : `${g.eje_calidad} frente a precio en ${g.unidad}, escala logarítmica. La misma información está en la tabla de debajo.` });
      for (const q of marcasLineales(qmin, qmax, chat ? 3 : 5)) {
        svg.append(s("line", { class: "pa-rejilla", x1: M.i, x2: W - M.d, y1: y(q), y2: y(q) }),
          s("text", { class: "pa-eje", x: M.i - 6, y: y(q) + 4, "text-anchor": "end" }, num(q, 2)));
      }
      for (const p of marcasLog(pmin, pmax, x)) {
        svg.append(s("line", { class: "pa-rejilla pa-vertical", x1: x(p), x2: x(p), y1: M.a, y2: H - M.b }),
          s("text", { class: "pa-eje", x: x(p), y: H - M.b + 15, "text-anchor": "middle" }, `${num(p)}${chat ? "×" : " $"}`));
      }
      svg.append(s("line", { class: "pa-base", x1: M.i, x2: W - M.d, y1: H - M.b, y2: H - M.b }),
        s("text", { class: "pa-eje pa-titulo-eje", x: (M.i + W - M.d) / 2, y: H - 4, "text-anchor": "middle" }, chat ? EJE_CHAT : `Precio ${UNIDAD[op.grafico]} (escala logarítmica) →`));

      const front = nube.filter((m) => m.enFrontera).sort((a, b) => a.precio - b.precio);
      if (front.length) {
        let d = `M${x(front[0].precio)},${y(front[0].calidad)}`;
        for (const m of front.slice(1)) d += `H${x(m.precio)}V${y(m.calidad)}`;
        svg.append(s("path", { class: "pa-frontera", d: `${d}H${W - M.d}` }));
      }

      const ocupado = nube.map((m) => ({ x: x(m.precio) - 6, y: y(m.calidad) - 6, w: 12, h: 12 }));
      const caja = { x0: M.i + 2, x1: W - 2, y1: H - M.b - 2 };
      const flotante = s("text", { class: "pa-flotante" });
      const etiquetas = s("g", { class: "pa-etiquetas" });
      const puntos = s("g", {});
      // Primero la referencia; encima, la frontera y lo elegido.
      const orden = [...nube].sort((a, b) => (esElegido(op, a) - esElegido(op, b)) || (a.enFrontera - b.enFrontera));
      for (const m of orden) {
        const px = x(m.precio), py = y(m.calidad), elegible = !!opcionDe(op, m), elegido = esElegido(op, m);
        const ver = () => {
          mirar(m);
          if (m.enFrontera) return;
          flotante.textContent = m.nombre;
          const izq = px > W / 2;
          flotante.setAttribute("x", izq ? px - 9 : px + 9);
          flotante.setAttribute("y", Math.max(14, py - 7));
          flotante.setAttribute("text-anchor", izq ? "end" : "start");
        };
        const punto = s("g", {
          class: `pa-punto${m.enFrontera ? " front" : ""}${elegible ? " elegible" : ""}${elegido ? " elegido" : ""}`,
          "data-id": m.id, tabindex: "0", role: "button", "aria-label": descripcion(op.grafico, op, m),
          "aria-pressed": elegible && op.alElegir ? String(elegido) : null, "aria-disabled": op.grafico === "chat" && !elegible ? "true" : null,
        },
          s("circle", { class: "pa-toque", cx: px, cy: py, r: 13 }),
          ...(elegido ? [s("circle", { class: "pa-halo", cx: px, cy: py, r: 10 })] : []),
          s("circle", { class: "pa-marca", cx: px, cy: py, r: elegido ? 6 : 5 }));
        punto.addEventListener("pointerenter", ver);
        punto.addEventListener("focus", ver);
        punto.addEventListener("pointerleave", () => { flotante.textContent = ""; });
        punto.addEventListener("blur", () => { flotante.textContent = ""; });
        punto.addEventListener("click", () => { ver(); tocar(m); });
        punto.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); ver(); tocar(m); } });
        puntos.append(punto);
      }
      svg.append(puntos, etiquetas, flotante);
      poner(lienzo, svg);

      // Las etiquetas se miden ya en pantalla. La elegida también lleva la suya.
      for (const m of [...nube].filter((n) => n.enFrontera || esElegido(op, n)).sort((a, b) => y(a.calidad) - y(b.calidad))) {
        const px = x(m.precio), py = y(m.calidad);
        const t = s("text", { class: `pa-etiqueta${esElegido(op, m) ? " elegido" : ""}`, "data-de": m.id }, `${esElegido(op, m) ? "✓ " : ""}${m.nombre}`);
        etiquetas.append(t);
        const r = colocar(px, py, Math.ceil(t.getComputedTextLength()) + 4, ocupado, caja);
        if (!r) { t.remove(); continue; }
        ocupado.push(r);
        t.setAttribute("x", r.x + 2);
        t.setAttribute("y", r.y + 11);
        const cx = Math.max(r.x, Math.min(px, r.x + r.w)), cy = Math.max(r.y, Math.min(py, r.y + r.h));
        if (Math.hypot(cx - px, cy - py) > 14) etiquetas.prepend(s("line", { class: "pa-guia", x1: px, y1: py, x2: cx, y2: cy }));
      }
    }

    // Los locales no tienen precio por uso: van aparte, con su calidad y su VRAM.
    function tira() {
      const locales = g.modelos.filter((m) => m.local && m.calidad !== null)
        .sort((a, b) => (g.mejor === "alto" ? b.calidad - a.calidad : a.calidad - b.calidad));
      if (!locales.length) return null;
      const destacados = locales.filter((m) => m.enFrontera || opcionDe(op, m) || esElegido(op, m));
      const ver = verTodos || !destacados.length ? locales : destacados;
      const fila = (m) => h("li", {}, h("button", {
        type: "button", class: `pa-local${m.enFrontera ? " front" : ""}${opcionDe(op, m) ? " elegible" : ""}${esElegido(op, m) ? " elegido" : ""}`,
        "data-id": m.id, "aria-label": descripcion(op.grafico, op, m), onclick: () => tocar(m), onfocus: () => mirar(m), onpointerenter: () => mirar(m),
      },
        h("span", { class: "pa-punto-html", "aria-hidden": "true" }),
        h("b", {}, `${esElegido(op, m) ? "✓ " : ""}${m.nombre}`),
        h("span", { class: "pa-dato" }, `${calidad(op.grafico, m)} · ${precio(op.grafico, m)}`),
        m.enFrontera ? h("span", { class: "pa-tag" }, "frontera") : null));
      return h("section", { class: "pa-tira", "aria-label": "Modelos en tu equipo" },
        h("h4", {}, "En tu equipo", h("small", {}, " sin coste por uso")),
        h("ul", {}, ...ver.map(fila)),
        locales.length > destacados.length && destacados.length
          ? h("button", { type: "button", class: "pa-mas", "aria-expanded": String(verTodos), onclick: () => { verTodos = !verTodos; pintar(); const b = raiz.querySelector(".pa-mas"); if (b) b.focus(); } },
            verTodos ? "Ver menos" : `Ver los ${locales.length - destacados.length} restantes`) : null);
    }

    function tabla() {
      return h("details", { class: "pa-tabla" }, h("summary", {}, "Ver en tabla"),
        h("div", { class: "pa-tabla-caja", tabindex: "0", role: "region", "aria-label": "Tabla de modelos" },
          h("table", {},
            h("caption", {}, `${g.eje_calidad} y precio o VRAM de cada modelo`),
            h("thead", {}, h("tr", {}, ...["Modelo", "Calidad", "Precio o VRAM", "Frontera", "En Scroll Builder"].map((t) => h("th", { scope: "col" }, t)))),
            h("tbody", {}, ...g.modelos.map((m) => h("tr", {},
              h("th", { scope: "row" }, m.local ? `${m.nombre} (en tu equipo)` : m.nombre),
              h("td", {}, calidad(op.grafico, m)), h("td", {}, precio(op.grafico, m)),
              h("td", {}, m.enFrontera ? "Sí" : "No"), h("td", {}, estado(op, m)))))))); // prettier-ignore
    }

    function pie() {
      const enlace = (url, texto) => h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, texto);
      const sin = g.modelos.filter((m) => m.calidad === null).map((m) => m.nombre);
      const sinPrecio = g.modelos.filter((m) => !m.local && m.calidad !== null && m.precio === null).map((m) => m.nombre);
      return h("div", { class: "pa-pie" },
        sin.length ? h("p", { class: "pa-sin" }, `Sin medida todavía: ${[...new Set(sin)].join(", ")}.`) : null,
        sinPrecio.length ? h("p", {}, `Sin precio publicado (solo en la tabla): ${sinPrecio.join(", ")}.`) : null,
        g.nota ? h("p", {}, g.nota) : null,
        g.modelos.some((m) => m.aproximado) ? h("p", {}, "≈ precio aproximado, tomado de una fuente de terceros.") : null,
        op.grafico === "codigo" ? h("p", {}, "La calidad mide desarrollo web. Con suscripción no pagas por token: el precio orienta cuánto gasta tu cuota.") : null,
        h("p", {}, `${g.atribucion}. `, enlace(g.fuente, "Fuente"),
          g.licencia ? [" · ", enlace(g.licencia.url, g.licencia.nombre)] : null,
          ` · calidad publicada el ${fecha(g.publicado)}, precios del ${fecha(g.consultado)}.`));
    }

    // En el chat: solo el dibujo, la ficha del modelo y de dónde sale la nota.
    function pintarChat() {
      const actual = g.modelos.find((m) => m.clave === mirado) || g.modelos.find((m) => esElegido(op, m));
      ficha.textContent = actual ? descripcion(op.grafico, op, actual) : "Toca un punto para ver sus datos.";
      poner(raiz, lienzo, ficha, g.fuente ? h("p", { class: "pa-sub pa-origen" }, "Calidad en desarrollo web: ",
        h("a", { href: g.fuente, target: "_blank", rel: "noopener noreferrer" }, "Arena"), ` (${g.licencia}), ${fecha(g.publicado)}.`) : null);
      raiz.setAttribute("aria-label", "Calidad frente a gasto");
      dibujar();
    }

    function pintar() {
      if (op.grafico === "chat") { pintarChat(); return; }
      const elegibles = g.modelos.some((m) => opcionDe(op, m));
      const leyenda = h("ul", { class: "pa-leyenda", "aria-label": "Leyenda" },
        h("li", {}, h("span", { class: "pa-l-linea", "aria-hidden": "true" }), "Frontera: lo mejor por su precio entre los modelos mostrados"),
        elegibles ? h("li", {}, h("span", { class: "pa-l-lleno", "aria-hidden": "true" }), "Se puede elegir") : null,
        h("li", {}, h("span", { class: "pa-l-hueco", "aria-hidden": "true" }), "Solo referencia"));
      const actual = g.modelos.find((m) => m.clave === mirado) || g.modelos.find((m) => esElegido(op, m));
      ficha.textContent = actual ? descripcion(op.grafico, op, actual) : "Toca un punto para ver sus datos.";
      poner(raiz,
        h("div", { class: "pa-cab" }, h("h4", { id: `${id}-t` }, "Calidad frente a precio"),
          h("span", { class: "pa-sub" }, /*tr*/`${g.eje_calidad} · arriba, mejor`)),
        leyenda, lienzo, ficha, tira(), tabla(), pie());
      raiz.setAttribute("aria-labelledby", `${id}-t`);
      dibujar();
    }

    async function arrancar() {
      try { g = op.datos || (await cargar())[op.grafico]; }
      catch (_) {
        if (vivo) poner(raiz, h("p", { class: "pa-error" }, "No se pudo cargar la comparación. ", h("button", { type: "button", class: "btn sm", onclick: arrancar }, "Reintentar")));
        return;
      }
      if (!vivo || !g) return;
      pintar();
      ro.observe(lienzo);
    }
    arrancar();

    return {
      nodo: raiz,
      elegir(sel) {
        op.elegido = sel;
        mirado = null;
        if (!g) return;
        // Repintar no le quita el foco a quien va con el teclado.
        const foco = raiz.contains(document.activeElement) ? document.activeElement : null;
        const de = foco && foco.getAttribute("data-id"), clase = foco && foco.classList.contains("pa-local") ? "pa-local" : "pa-punto";
        pintar();
        const nuevo = de && raiz.querySelector(`.${clase}[data-id="${CSS.escape(de)}"]`);
        if (nuevo) nuevo.focus({ preventScroll: true });
      },
      destruir() { vivo = false; ro.disconnect(); raiz.remove(); },
    };
  }

  function plegado(op) {
    const dentro = h("div", {});
    const det = h("details", { class: "pa-plegado" }, h("summary", {}, "Comparar calidad y precio"), dentro);
    let grafico = null;
    det.addEventListener("toggle", () => { if (det.open && !grafico) grafico = montar(dentro, op); });
    det.elegir = (sel) => { op.elegido = sel; if (grafico) grafico.elegir(sel); };
    return det;
  }

  // Los ids de la frontera: ningún otro gasta lo mismo o menos y es igual o mejor (como `pareto.frontera`).
  const frontera = (ms) => new Set(ms.filter((a) => !ms.some((b) => b.precio <= a.precio && b.calidad >= a.calidad && (b.precio < a.precio || b.calidad > a.calidad))).map((m) => m.id));

  window.SBPareto = { montar, plegado, frontera };
})();
