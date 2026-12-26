// La vista «Autonomía»: cuánto trabaja Claude sin preguntarte. Lee `/api/autonomia` (aquí no se
// calcula nada) y pinta las cifras de la última semana, dos gráficos por día, las acciones que más
// se bloquean y los números en tabla. SVG propio (sin librerías, por la CSP) y todo texto con
// textContent.
(function () {
  const { api, h, poner, hace } = BandejaExt;
  const dentro = () => !window.SBN || typeof window.SBN.dentro !== "function" || window.SBN.dentro(); // tras el login
  const NS = "http://www.w3.org/2000/svg";
  const PERIODOS = [7, 14, 30];
  const S = { dias: 14, datos: null, error: "", pedido: 0, ancho: 0, tabla: false, cuando: 0 };
  try {
    const d = Number(localStorage.getItem("sb-autonomia-dias"));
    if (PERIODOS.includes(d)) S.dias = d;
  } catch (_) { /* sin almacenamiento: se queda en 14 */ }

  // --- utilidades ----------------------------------------------------------------------------------

  // Elemento SVG: `h` crea elementos HTML, y `className` de un SVG no se puede escribir.
  function s(tag, attrs, ...hijos) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined && v !== false) el.setAttribute(k, String(v));
    for (const c of hijos.flat()) if (c !== null && c !== undefined && c !== false) el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return el;
  }
  const nf = (v, dec = 0) => Number(v).toLocaleString("es-ES", { minimumFractionDigits: dec, maximumFractionDigits: dec });
  const pct = (v, dec = 0) => (v === null || v === undefined ? "–" : /*tr*/`${nf(v, dec)} %`);
  const dia = (f) => { const [y, m, d] = f.split("-").map(Number); return new Date(y, m - 1, d); };
  const corta = (f) => dia(f).toLocaleDateString("es-ES", { day: "numeric", month: "short" }).replace(".", "");
  const larga = (f) => dia(f).toLocaleDateString("es-ES", { weekday: "short", day: "numeric", month: "long" }).replace(".", "");
  const plural = (n, uno, varios) => `${nf(n)} ${n === 1 ? uno : varios}`;

  // Techo del eje: el primer valor «redondo» que cabe el máximo.
  function techo(max, pasos) {
    return pasos.find((p) => p >= max) || Math.ceil(max / 10) * 10;
  }
  function marcas(techoY, n) {
    const out = [];
    for (let i = 0; i <= n; i++) out.push((techoY * i) / n);
    return out;
  }

  // --- la página --------------------------------------------------------------------------------------

  const nodo = h("div", { class: "au" });
  const cifras = h("section", { class: "au-cifras", "aria-label": "Cifras de la última semana" });
  const selector = h("div", { class: "au-rango", role: "group", "aria-label": "Periodo" });
  const vacio = h("section", { class: "au-card au-vacio", hidden: true });
  const tarjetaPct = h("section", { class: "au-card" });
  const tarjetaPreg = h("section", { class: "au-card" });
  const tarjetaAcc = h("section", { class: "au-card" });
  const tarjetaTabla = h("section", { class: "au-card" });
  const tarjetaNota = h("section", { class: "au-card au-nota" });
  const pie = h("p", { class: "au-pie", role: "status" });
  const punta = h("div", { class: "au-tip", role: "presentation", hidden: true });
  nodo.append(h("header", { class: "au-titulo" },
    h("div", {}, h("h2", {}, "Autonomía"), h("p", { class: "au-nota-t" }, "Cuánto trabaja Claude sin preguntarte.")), selector),
  cifras, vacio, tarjetaPct, tarjetaPreg, tarjetaAcc, tarjetaTabla, tarjetaNota, pie, punta);

  // --- cifras grandes ---------------------------------------------------------------------------------

  const VEREDICTO = {
    mejor: { txt: "Más autónomo", clase: "ok", icono: /*id*/"M4.3 7.2l1.8 1.8 3.6-3.8" },
    peor: { txt: "Menos autónomo", clase: "mal", icono: /*id*/"M5 5l4 4M9 5l-4 4" },
    igual: { txt: "Igual que antes", clase: "prog", icono: /*id*/"M4.5 6h5M4.5 8.5h5" },
    "sin-datos": { txt: "Sin datos suficientes", clase: "nd", icono: /*id*/"M4.5 7h5" },
  };

  function iconoVeredicto(v) {
    return s("svg", { width: 16, height: 16, viewBox: "0 0 14 14", "aria-hidden": "true" },
      s("circle", { cx: 7, cy: 7, r: 6.2, fill: "none", stroke: "currentColor", "stroke-width": 1.4 }),
      s("path", { d: v.icono, fill: "none", stroke: "currentColor", "stroke-width": 1.5, "stroke-linecap": "round", "stroke-linejoin": "round" }));
  }

  const sinNada = (d) => !d.serie.some((x) => x.ejecuciones.n || x.ejecuciones.sinMedir || x.preguntas.total);

  function pintarCifras() {
    const d = S.datos;
    if (!d) { poner(cifras, h("div", { class: S.error ? "empty" : "loading" }, S.error || "Cargando la autonomía…")); return; }
    const r = d.resumen;
    const v = VEREDICTO[r.veredicto] || VEREDICTO["sin-datos"];
    const poca = r.n7 < r.minEjecuciones; // con pocos casos se dice «1 de 3», no «33 %»
    const ayuda = r.veredicto === "sin-datos"
      ? `Para comparar hacen falta ${nf(r.minEjecuciones)} ejecuciones en cada una de las dos últimas semanas: hay ${nf(r.n7)} en esta y ${nf(r.nAntes)} en la anterior.`
      : `Los 7 días anteriores: ${pct(r.pctAntes, 1)}.`;
    poner(cifras,
      h("article", { class: "au-tile" },
        h("div", { class: "au-lab" }, "Ejecuciones con alguna acción bloqueada"),
        h("div", { class: "au-val hero" }, !r.n7 ? "–" : poca ? `${nf(r.conBloqueo7)} de ${nf(r.n7)}` : pct(r.pct7, 1)),
        h("div", { class: "au-sub" }, r.n7
          ? `${nf(r.conBloqueo7)} de ${plural(r.n7, "ejecución", "ejecuciones")} en los últimos 7 días`
          : "Sin ejecuciones medibles en los últimos 7 días")),
      h("article", { class: "au-tile" },
        h("div", { class: "au-lab" }, "Preguntas a ti por día"),
        h("div", { class: "au-val" }, sinNada(d) ? "–" : [nf(r.preguntasPorDia7, 1), h("small", {}, /*tr*/" / día")]),
        h("div", { class: "au-sub" }, `${plural(r.preguntas7, "pregunta", "preguntas")} en los últimos 7 días`)),
      h("article", { class: "au-tile" },
        h("div", { class: "au-lab" }, "Frente a la semana anterior"),
        h("div", { class: `au-veredicto ${v.clase}` }, iconoVeredicto(v), h("strong", {}, v.txt), h("span", {}, ayuda))));
  }

  // --- selector de periodo ------------------------------------------------------------------------------

  function pintarSelector() {
    poner(selector, PERIODOS.map((n) => h("button", {
      class: `btn sm${S.dias === n ? " pri" : ""}`, type: "button", "aria-pressed": String(S.dias === n),
      onclick: () => { S.dias = n; try { localStorage.setItem("sb-autonomia-dias", String(n)); } catch (_) { /* nada */ } cargar(); },
    }, `${n} días`)));
  }

  // --- tooltip compartido ---------------------------------------------------------------------------------

  function mostrarPunta(host, x, titulo, lineas) {
    poner(punta, h("strong", {}, titulo), lineas.map((l) => h("div", {}, l)));
    punta.hidden = false;
    const caja = host.getBoundingClientRect();
    const base = nodo.getBoundingClientRect();
    const w = punta.offsetWidth;
    let izq = caja.left - base.left + x + 12;
    if (izq + w > base.width - 8) izq = caja.left - base.left + x - w - 12;
    punta.style.left = `${Math.max(8, izq)}px`;
    punta.style.top = `${caja.top - base.top + 36}px`;
  }
  const ocultarPunta = () => { punta.hidden = true; };

  // Un gráfico con cursor: una columna de «zonas» (una por día) para ratón, toque y teclado.
  function interaccion(svg, host, geo, serie, detalle, rotulo) {
    let activo = -1;
    const guia = s("line", { class: "au-guia", y1: geo.t, y2: geo.t + geo.h, visibility: "hidden" });
    svg.append(guia);
    const poner_ = (i) => {
      if (i === activo) return;
      activo = i;
      if (i < 0) { guia.setAttribute("visibility", "hidden"); ocultarPunta(); return; }
      const x = geo.x(i);
      guia.setAttribute("x1", x); guia.setAttribute("x2", x); guia.setAttribute("visibility", "visible");
      mostrarPunta(host, x, larga(serie[i].fecha), detalle(serie[i]));
    };
    const cerca = (ev) => {
      const r = svg.getBoundingClientRect();
      const i = Math.floor(((ev.clientX - r.left - geo.l) / geo.w) * serie.length);
      return i >= 0 && i < serie.length ? i : -1;
    };
    const zona = s("rect", { x: geo.l, y: geo.t, width: geo.w, height: geo.h, fill: "transparent", style: "touch-action:pan-y" });
    zona.addEventListener("pointermove", (ev) => poner_(cerca(ev)));
    zona.addEventListener("pointerdown", (ev) => poner_(cerca(ev)));
    zona.addEventListener("pointerleave", () => poner_(-1));
    svg.append(zona);
    svg.setAttribute("tabindex", "0");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", rotulo);
    svg.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowLeft") { poner_(Math.max(0, (activo < 0 ? serie.length : activo) - 1)); ev.preventDefault(); }
      else if (ev.key === "ArrowRight") { poner_(Math.min(serie.length - 1, activo + 1)); ev.preventDefault(); }
      else if (ev.key === "Escape") poner_(-1);
    });
    svg.addEventListener("blur", () => poner_(-1));
  }

  // --- el marco común de los dos gráficos --------------------------------------------------------------------

  function marco(ancho, alto, m, n) {
    const geo = { l: m.l, t: m.t, w: Math.max(40, ancho - m.l - m.r), h: alto - m.t - m.b, ancho, alto };
    geo.x = (i) => geo.l + ((i + 0.5) * geo.w) / n;
    return geo;
  }

  function ejeX(svg, geo, serie) {
    const cada = Math.max(1, Math.ceil(serie.length / Math.max(2, Math.floor(geo.w / 54))));
    serie.forEach((d, i) => {
      if ((serie.length - 1 - i) % cada) return; // siempre se rotula el último día
      svg.append(s("text", { class: "au-eje", x: geo.x(i), y: geo.t + geo.h + 16, "text-anchor": "middle" }, corta(d.fecha)));
    });
  }

  function ejeY(svg, geo, valores, texto, y) {
    for (const v of valores) {
      svg.append(
        s("line", { class: "au-rejilla", x1: geo.l, x2: geo.l + geo.w, y1: y(v), y2: y(v) }),
        s("text", { class: "au-eje", x: geo.l - 6, y: y(v) + 4, "text-anchor": "end" }, texto(v)));
    }
  }
  // --- gráfico 1: % de ejecuciones con alguna acción bloqueada -----------------------------------------

  function graficoPct(d, ancho) {
    const serie = d.serie;
    const alto = ancho < 520 ? 210 : 250;
    const geo = marco(ancho, alto, { l: 40, r: 14, t: 22, b: 26 }, serie.length);
    const valores = serie.map((x) => x.ejecuciones.pct).filter((v) => v !== null);
    const max = techo(Math.max(10, ...valores), [20, 40, 60, 80, 100]);
    const y = (v) => geo.t + geo.h - (v / max) * geo.h;
    const svg = s("svg", { class: "au-svg", width: ancho, height: alto, viewBox: `0 0 ${ancho} ${alto}` });
    ejeY(svg, geo, marcas(max, max <= 40 ? 4 : max / 20), (v) => pct(v), y);
    ejeX(svg, geo, serie);

    // La serie: la línea se corta en los días sin ejecuciones (no son un 0 %).
    let trazo = "", abierto = false, ultimo = -1;
    serie.forEach((x, i) => {
      const v = x.ejecuciones.pct;
      if (v === null) { abierto = false; return; }
      trazo += `${abierto ? "L" : "M"}${geo.x(i).toFixed(1)} ${y(v).toFixed(1)}`;
      abierto = true;
      ultimo = i;
    });
    if (trazo) svg.append(s("path", { class: "au-linea", d: trazo }));
    serie.forEach((x, i) => {
      const v = x.ejecuciones.pct;
      if (v === null || (serie.length > 31 && i !== ultimo)) return;
      svg.append(s("circle", { class: "au-punto", cx: geo.x(i), cy: y(v), r: 4 }));
    });
    if (ultimo >= 0) {
      const v = serie[ultimo].ejecuciones.pct;
      const ancla = geo.x(ultimo) > geo.l + geo.w - 50 ? "end" : "middle";
      svg.append(s("text", { class: "au-valor halo", x: geo.x(ultimo) + (ancla === "end" ? 6 : 0), y: y(v) - 10, "text-anchor": ancla }, pct(v)));
    }

    const host = h("div", { class: "au-lienzo" }, svg);
    interaccion(svg, host, geo, serie, (x) => {
      const e = x.ejecuciones;
      return [
        e.n ? `${nf(e.conBloqueo)} de ${plural(e.n, "ejecución", "ejecuciones")} con alguna acción bloqueada (${pct(e.pct, 1)})` : "Sin ejecuciones medibles",
        plural(e.bloqueos, "acción bloqueada", "acciones bloqueadas"),
        e.sinMedir ? `Sin medir: ${nf(e.sinMedir)}` : null,
      ].filter(Boolean);
    }, `Porcentaje diario de ejecuciones con alguna acción bloqueada, de ${corta(serie[0].fecha)} a ${corta(serie[serie.length - 1].fecha)}. El detalle está en la tabla de debajo.`);
    return host;
  }

  // --- gráfico 2: preguntas por día, apiladas por origen ---------------------------------------------------

  const ORIGENES = [[/*id*/"conversaciones", "En conversaciones", "var(--viz-1)"], [/*id*/"tareas", "En tareas", "var(--viz-2)"]];

  function graficoPreguntas(d, ancho) {
    const serie = d.serie;
    const alto = ancho < 520 ? 150 : 170;
    const geo = marco(ancho, alto, { l: 40, r: 14, t: 10, b: 26 }, serie.length);
    const max = techo(Math.max(1, ...serie.map((x) => x.preguntas.total)), [2, 4, 6, 8, 10, 15, 20, 30, 40, 60, 80, 100]);
    const y = (v) => geo.t + geo.h - (v / max) * geo.h;
    const svg = s("svg", { class: "au-svg", width: ancho, height: alto, viewBox: `0 0 ${ancho} ${alto}` });
    ejeY(svg, geo, marcas(max, max <= 10 ? Math.min(max, 4) : 4), (v) => nf(v), y);
    ejeX(svg, geo, serie);
    const grueso = Math.min(24, Math.max(4, (geo.w / serie.length) * 0.62));
    serie.forEach((x, i) => {
      let base = 0;
      const activos = ORIGENES.filter(([k]) => x.preguntas[k] > 0);
      activos.forEach(([k, , color], j) => {
        const cima = j === activos.length - 1;
        const yb = y(base) - (j > 0 ? 1 : 0); // 2 px de superficie entre segmentos: 1 de cada lado
        const arriba = Math.min(yb - 1, y(base + x.preguntas[k]) + (cima ? 0 : 1));
        const x0 = geo.x(i) - grueso / 2;
        const r = cima ? Math.min(4, grueso / 2, yb - arriba) : 0; // solo el extremo alto va redondeado
        const trazo = r
          ? /*id*/`M${x0} ${yb}V${arriba + r}Q${x0} ${arriba} ${x0 + r} ${arriba}H${x0 + grueso - r}Q${x0 + grueso} ${arriba} ${x0 + grueso} ${arriba + r}V${yb}Z`
          : /*id*/`M${x0} ${yb}V${arriba}H${x0 + grueso}V${yb}Z`;
        svg.append(s("path", { d: trazo, fill: color, class: "au-barra" }));
        base += x.preguntas[k];
      });
    });
    const host = h("div", { class: "au-lienzo" }, svg);
    interaccion(svg, host, geo, serie, (x) => [
      `${plural(x.preguntas.total, "pregunta", "preguntas")} en total`,
      ...ORIGENES.map(([k, nombre]) => `${nombre}: ${nf(x.preguntas[k])}`),
    ], "Preguntas a ti por día, en conversaciones y en tareas. El detalle está en la tabla de debajo.");
    return host;
  }

  function leyenda() {
    return h("ul", { class: "au-leyenda", "aria-label": "Origen de la pregunta" },
      ORIGENES.map(([, nombre, color]) => h("li", {}, h("span", { class: "au-llave", style: `background:${color}` }), nombre)));
  }

  // --- las acciones más bloqueadas ---------------------------------------------------------------------------

  function pintarAcciones() {
    const d = S.datos;
    if (!d) { poner(tarjetaAcc); return; }
    const lista = d.acciones;
    const max = Math.max(1, ...lista.map((a) => a.n));
    poner(tarjetaAcc,
      h("h3", {}, "Acciones más bloqueadas"),
      h("p", { class: "au-nota-t" }, `Lo que más pidió permiso en los últimos ${S.dias} días: el programa o el proyecto, sin argumentos ni contenido.`),
      !lista.length
        ? h("div", { class: "empty" }, "Ninguna acción bloqueada en este periodo.")
        : h("div", { class: "au-tabla-wrap" }, h("table", { class: "au-tabla" },
          h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Acción"), h("th", { scope: "col", class: "num" }, "Veces"), h("th", { scope: "col", class: "num" }, "En ejecuciones"))),
          h("tbody", {}, lista.map((a) => h("tr", {},
            h("td", { class: "acc" }, h("code", {}, a.accion), h("span", { class: "au-barrita", style: `width:${Math.round((100 * a.n) / max)}%`, "aria-hidden": "true" })),
            h("td", { class: "num" }, nf(a.n)),
            h("td", { class: "num" }, nf(a.ejecuciones))))))));
  }

  // --- tabla día a día (la vista alternativa de los gráficos) ------------------------------------------------

  function pintarTabla() {
    const d = S.datos;
    const filas = [...d.serie].reverse();
    poner(tarjetaTabla, h("details", { class: "au-detalle", open: S.tabla, ontoggle: (ev) => { S.tabla = ev.target.open; } },
      h("summary", {}, "Ver los números día a día"),
      h("div", { class: "au-tabla-wrap" }, h("table", { class: "au-tabla" },
        h("thead", {}, h("tr", {},
          ["Día", "Ejecuciones", "Con bloqueo", "%", "Bloqueos", "Sin medir", "Preguntas"].map((t, i) => h("th", { scope: "col", class: i ? "num" : "" }, t)))),
        h("tbody", {}, filas.map((x) => h("tr", {},
          h("td", {}, corta(x.fecha)),
          h("td", { class: "num" }, nf(x.ejecuciones.n)),
          h("td", { class: "num" }, nf(x.ejecuciones.conBloqueo)),
          h("td", { class: "num" }, pct(x.ejecuciones.pct, 1)),
          h("td", { class: "num" }, nf(x.ejecuciones.bloqueos)),
          h("td", { class: "num" }, nf(x.ejecuciones.sinMedir)),
          h("td", { class: "num" }, nf(x.preguntas.total)))))))));
  }

  function pintarNota() {
    poner(tarjetaNota,
      h("h3", {}, "Qué se mide"),
      h("p", {}, "Cada vez que Claude trabaja en una conversación o una tarea es una ejecución. Si intenta algo para lo que no tiene permiso, la acción se bloquea. Cuantos menos bloqueos y preguntas, más trabajo hace sin ti."),
      h("p", { class: "au-sutil" }, "Solo cuenta lo que pasa en esta app, con los días en la hora de este equipo. Lo que Claude hace en una terminal, fuera de ella, no se ve."),
      h("p", { class: "au-sutil" }, "Quedan sin medir las ejecuciones sin terminar y las de Codex u OpenCode, que no dicen qué se les bloqueó."));
  }

  // --- pintar -----------------------------------------------------------------------------------------------------

  function anchoUtil(el) { return Math.max(260, Math.floor(el.clientWidth - 2)); }



  function pintarGraficos() {
    const d = S.datos;
    if (!d) return;
    ocultarPunta();
    const cuerpoP = h("div", { class: "au-cuerpo" });
    const cuerpoQ = h("div", { class: "au-cuerpo" });
    poner(tarjetaPct,
      h("div", { class: "au-cab" },
        h("div", {}, h("h3", {}, "Ejecuciones con alguna acción bloqueada, por día"),
          h("p", { class: "au-nota-t" }, "Cada punto es un día. Cuanto más abajo, más autónomo."))),
      cuerpoP);
    poner(tarjetaPreg,
      h("div", { class: "au-cab" },
        h("div", {}, h("h3", {}, "Preguntas a ti por día"), h("p", { class: "au-nota-t" }, "Las que Claude te hace en una conversación o deja en una tarea.")),
        leyenda()),
      cuerpoQ);
    // Los gráficos se dibujan al ancho real de su hueco, que solo se conoce ya puesto en la página.
    const w = anchoUtil(cuerpoP);
    cuerpoP.replaceChildren(graficoPct(d, w));
    cuerpoQ.replaceChildren(graficoPreguntas(d, w));
    S.ancho = w;
  }

  function pintar() {
    pintarSelector();
    pintarCifras();
    const d = S.datos;
    const nada = !!d && sinNada(d);
    vacio.hidden = !nada;
    if (nada) poner(vacio, h("div", { class: "empty" }, `Todavía no hay datos de los últimos ${d.dias} días. Cuando Claude trabaje en una conversación o una tarea, las cifras salen aquí.`));
    for (const t of [tarjetaPct, tarjetaPreg, tarjetaAcc, tarjetaTabla]) t.hidden = !d || nada;
    tarjetaNota.hidden = !d;
    poner(pie, d ? `Actualizado ${hace(d.generado)}` : "");
    if (!d) return;
    pintarNota();
    if (nada) return;
    pintarGraficos(); pintarAcciones(); pintarTabla();
  }

  async function cargar() {
    const turno = ++S.pedido;
    S.cuando = Date.now();
    try {
      const datos = await api(`/api/autonomia?dias=${S.dias}`);
      if (turno !== S.pedido) return; // ya se pidió otro periodo
      S.datos = datos;
      S.error = "";
    } catch (e) {
      if (turno !== S.pedido) return;
      if (S.datos && S.datos.dias !== S.dias) S.datos = null; // nunca las cifras de otro periodo bajo este botón
      if (e.status !== 0 && !S.datos) S.error = "No se pudo cargar la autonomía.";
    }
    pintar();
  }

  // Los gráficos se dibujan al ancho real: al girar el móvil o redimensionar, se repintan.
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(() => {
      if (!S.datos || !nodo.isConnected || tarjetaPct.hidden) return;
      const cuerpo = tarjetaPct.querySelector(".au-cuerpo");
      if (cuerpo && Math.abs(anchoUtil(cuerpo) - S.ancho) > 2) pintarGraficos();
    }).observe(nodo);
  }
  // Con la vista abierta se vuelve a mirar cada minuto.
  setInterval(() => { if (nodo.isConnected && nodo.offsetParent && !document.hidden && dentro()) cargar(); }, 60000);

  BandejaExt.vista("autonomia", {
    montar(donde) {
      if (!donde) return;
      donde.replaceWith(nodo);
      pintar();
      // La app repinta a menudo y vuelve a montar la vista: solo se pide si el dato es viejo.
      if (dentro() && Date.now() - S.cuando > 30000) cargar();
    },
  });
})();
