"use strict";
// El selector por nivel del chat: una curva con seis paradas y, debajo, los modelos equivalentes de cada
// suscripción y el esfuerzo del elegido. Los niveles y su orden (quién tiene más cuota libre) los calcula el servidor (`niveles.py`).
(function (root) {
  const PUNTOS = { basico: [30, 108], minimo: [86, 98], rapido: [142, 80], medio: [198, 60], alto: [254, 40], maximo: [310, 26] }; // sobre un lienzo de 340 × 150
  const CURVA = /*id*/"M8 111 C16 110 23 109 30 108 C49 105 67 103 86 98 C105 93 123 86 142 80 C161 74 179 67 198 60 C217 53 235 45 254 40 C273 35 291 28 310 26 C318 25 325 25 332 25";

  // La primera que se puede usar aquí; sin ninguna, "".
  function mejor(niveles, id, vale) {
    const nv = (niveles || []).find((x) => x.id === id);
    const o = nv && nv.opciones.find((x) => vale(x.grupo) && !x.agotada);
    return o || null;
  }
  // Un modelo puede estar en varios niveles: manda el que se está mirando; después, el de su esfuerzo; y sin
  // él, el más alto que no sea Máximo.
  const nivelDe = (niveles, ref, preferido, esfuerzo) => {
    const con = niveles.filter((x) => x.opciones.some((o) => o.ref === ref) || (x.gratis && x.gratis.ref === ref));
    return con.find((x) => x.id === preferido) || con.find((x) => x.opciones.some((o) => o.ref === ref && o.esfuerzo && o.esfuerzo === esfuerzo))
      || [...con].reverse().find((x) => x.id !== "maximo") || con[0] || null;
  };
  const LOGOS = { claude: "claude-c" }; // los demás se llaman como su marca
  const logo = (h, marca) => (marca ? h("i", { class: "nv-logo", "aria-hidden": "true", style: `--logo:url(/static/logos/${LOGOS[marca] || marca}.svg)` }) : null);
  const pct = (x) => `${Math.round(x * 100)} %`;

  // El globo de una parada: qué modelos entran en ese nivel. Va en la capa de arriba para que la hoja no lo corte.
  let vivo = null; // el globo que se ve: unos solos oyentes para todos
  function escuchar() {
    if (escuchar.ya) return;
    escuchar.ya = true;
    document.addEventListener("pointerdown", (ev) => { if (vivo && !ev.composedPath().some((n) => n.dataset && n.dataset.nivel)) vivo.ocultar(); }, true);
    document.addEventListener("scroll", (ev) => { const de = ev.composedPath()[0]; if (vivo && de.contains && de.contains(vivo.el)) vivo.ocultar(); }, true);
    // En captura y consumido: el mismo Escape para la respuesta en marcha.
    document.addEventListener("keydown", (ev) => { if (vivo && vivo.el.isConnected && ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); vivo.ocultar(); } }, true);
  }
  function globoDe(sitio, h) {
    if (sitio.nvGlobo) return sitio.nvGlobo;
    const el = h("div", { class: "nv-globo", role: "tooltip", id: "nv-globo", popover: "manual" });
    const g = { el, id: "", callado: false, ocultar() { g.id = ""; if (vivo === g) vivo = null; if (el.isConnected && el.matches(":popover-open")) el.hidePopover(); } };
    escuchar();
    sitio.nvGlobo = g;
    return g;
  }
  function mostrarGlobo(g, boton, x, nombre, esfuerzos, h) {
    if (!boton || !x.modelos.length || !g.el.showPopover) return g.ocultar();
    g.id = x.id;
    vivo = g;
    g.el.replaceChildren(...x.modelos.map((m) => h("span", { class: "nv-fila" }, logo(h, m.marca), h("span", {}, nombre(m), m.esfuerzo ? h("small", {}, ` · ${esfuerzos[m.esfuerzo]}`) : null))),
      ...(x.mas ? [h("small", {}, /*tr*/`y ${x.mas} más`)] : []));
    if (!g.el.matches(":popover-open")) g.el.showPopover();
    const r = boton.querySelector("i").getBoundingClientRect(), c = g.el.getBoundingClientRect(), centro = r.left + r.width / 2;
    const left = Math.max(8, Math.min(centro - c.width / 2, innerWidth - c.width - 8));
    g.el.style.left = `${left}px`;
    g.el.style.top = `${Math.max(8, r.top - c.height - 12)}px`;
    g.el.style.setProperty("--pico", `${centro - left}px`);
  }

  // El esfuerzo del modelo elegido: «Auto» y los que admite. Mientras se arrastra no se repinta.
  function deslizador(sitio, admite, esfuerzo, esfuerzos, ponerEsfuerzo, h) {
    const rotulo = (v) => (v ? esfuerzos[v] : "Auto");
    const pasos = ["", ...admite]; // Auto es un paso más: si no, el valor que ya marca el tirador no se podría elegir
    const puesto = Math.max(0, pasos.indexOf(esfuerzo));
    const dice = h("output", {}, rotulo(pasos[puesto]));
    const soltar = () => { sitio.nvOcupado = false; const p = sitio.nvPendiente; sitio.nvPendiente = null; if (p) p(); };
    const barra = h("input", { type: "range", min: "0", max: String(pasos.length - 1), step: "1", "data-foco": "esfuerzo", "aria-label": "Esfuerzo", "aria-valuetext": dice.textContent,
      onpointerdown: () => { sitio.nvOcupado = true; }, onpointerup: () => setTimeout(soltar), onpointercancel: soltar,
      oninput: (ev) => { dice.textContent = rotulo(pasos[+ev.target.value]); ev.target.setAttribute("aria-valuetext", dice.textContent); },
      onchange: (ev) => { sitio.nvOcupado = false; sitio.nvPendiente = null; ponerEsfuerzo(pasos[+ev.target.value]); } });
    barra.value = String(puesto);
    return h("label", { class: "nv-esfuerzo" }, h("span", {}, "Esfuerzo"), barra, dice);
  }

  // Arrastrar por la curva: el tirador sigue al dedo y al soltar se elige la parada más cercana que se pueda usar.
  function arrastrable(sitio, curva, linea, paradas, niveles, ensenar, tocar, h) {
    let x0 = null, cual = -1, tirador = null;
    const xDe = (i) => PUNTOS[niveles[i].id][0];
    const alturaEn = (x) => { // el punto del trazo con esa x
      let a = 0, b = linea.getTotalLength();
      for (let i = 0; i < 14; i++) { const m = (a + b) / 2; if (linea.getPointAtLength(m).x < x) a = m; else b = m; }
      return linea.getPointAtLength(a).y;
    };
    const acabar = (elegir) => {
      const i = cual, movido = !!tirador;
      if (tirador) tirador.remove();
      x0 = null; cual = -1; tirador = null;
      curva.classList.remove("arrastrando");
      sitio.nvOcupado = false;
      if (movido && elegir && i >= 0 && !paradas[i].classList.contains("on")) tocar(niveles[i]);
      else if (sitio.nvPendiente) sitio.nvPendiente();
      sitio.nvPendiente = null;
    };
    curva.addEventListener("pointerdown", (ev) => { if (ev.isPrimary && ev.button === 0) x0 = ev.clientX; });
    curva.addEventListener("pointermove", (ev) => {
      if (x0 === null || !ev.isPrimary) return;
      if (!ev.buttons) { acabar(false); return; } // se soltó fuera de la curva
      if (!tirador) {
        if (Math.abs(ev.clientX - x0) < 6) return;
        curva.setPointerCapture(ev.pointerId);
        curva.classList.add("arrastrando");
        sitio.nvOcupado = true;
        curva.append(tirador = h("i", { class: "nv-tirador" }));
      }
      const r = curva.getBoundingClientRect(), x = Math.max(xDe(0), Math.min(xDe(niveles.length - 1), ((ev.clientX - r.left) / r.width) * 340));
      tirador.style.left = `${(x / 340) * 100}%`;
      tirador.style.top = `${(alturaEn(x) / 150) * 100}%`;
      const libres = paradas.map((b, i) => i).filter((i) => !paradas[i].disabled);
      const i = libres.sort((a, b) => Math.abs(xDe(a) - x) - Math.abs(xDe(b) - x))[0];
      if (i === undefined || i === cual) return;
      cual = i;
      paradas.forEach((b, k) => b.classList.toggle("cerca", k === i));
      ensenar(niveles[i], paradas[i]);
    });
    curva.addEventListener("pointerup", () => { if (x0 !== null) acabar(true); });
    for (const e of ["pointercancel", "lostpointercapture"]) curva.addEventListener(e, () => { if (x0 !== null) acabar(false); });
  }

  function pintar(sitio, opciones) {
    if (sitio.nvOcupado) { sitio.nvPendiente = () => pintar(sitio, opciones); return; } // con el dedo puesto no se repinta
    const { niveles, actual, auto, visto, abierta, fijo, porQueNo, nombre, elegir, esfuerzo, esfuerzos, admite, ponerEsfuerzo, h } = opciones;
    const foco = sitio.contains(document.activeElement) ? document.activeElement.dataset.foco : "";
    const nv = nivelDe(niveles, actual, visto || auto, esfuerzo);
    const globo = globoDe(sitio, h);
    const ensenar = (x, b) => mostrarGlobo(globo, b, x, nombre, esfuerzos, h);
    const vale = (g) => !porQueNo(g);
    const motivoDe = (x) => (mejor(niveles, x.id, vale) ? "" : x.opciones.some((o) => vale(o.grupo)) ? "Sin cuota ahora" : x.opciones.length ? porQueNo(x.opciones[0].grupo) : "Ninguna de tus suscripciones llega a este nivel.");
    const tocar = (x) => { const o = mejor(niveles, x.id, vale); if (o) { globo.id = x.id; elegir(o.ref, x.id, o.esfuerzo); } };
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 340 150");
    svg.setAttribute("aria-hidden", "true");
    const linea = document.createElementNS("http://www.w3.org/2000/svg", "path");
    linea.setAttribute("d", CURVA);
    svg.append(linea);
    const paradas = niveles.map((x) => {
      const [cx, cy] = PUNTOS[x.id], si = !!nv && nv.id === x.id, puede = !!mejor(niveles, x.id, vale);
      return h("button", { type: "button", role: "radio", class: `nv-parada${si ? " on" : ""}`, "data-nivel": x.id, "data-foco": x.id, "aria-checked": String(si), disabled: puede ? null : "", title: motivoDe(x) || null, "aria-describedby": "nv-globo",
        onpointerenter: (ev) => { if (ev.pointerType === "mouse") ensenar(x, ev.currentTarget); }, onpointerleave: (ev) => { if (ev.pointerType === "mouse") globo.ocultar(); },
        onfocus: (ev) => { if (!globo.callado) ensenar(x, ev.currentTarget); }, onblur: (ev) => { if (ev.currentTarget.isConnected) globo.ocultar(); },
        style: `left:${(cx / 340) * 100}%;top:${(cy / 150) * 100}%`, onclick: () => tocar(x) }, h("i", {}), h("span", {}, x.nombre));
    });
    const flechas = (ev) => {
      const paso = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[ev.key], libres = paradas.filter((b) => !b.disabled);
      const b = paso && libres[libres.indexOf(ev.target) + paso];
      if (paso) ev.preventDefault();
      if (b) { b.focus(); b.click(); }
    };
    let conIndice = false; // la fuente solo se cita si alguna tarjeta enseña su número
    const tarjetas = !nv ? [] : nv.opciones.map((o) => {
      const no = porQueNo(o.grupo), si = o.ref === actual, e = si ? esfuerzo : o.esfuerzo;
      // El índice es la nota de Arena WebDev del gráfico, y solo si es de este modelo con este mismo esfuerzo.
      const indice = o.calidad && e && e === o.medidoCon ? o.calidad : null;
      conIndice = conIndice || !!indice;
      const pie = o.agotada ? "Sin cuota ahora" : o.libre === null ? "Cuota sin dato" : /*tr*/`${pct(o.libre)} libre`;
      return h("button", { type: "button", class: `nv-tarjeta${si ? " on" : ""}`, "data-ref": o.ref, "data-foco": o.ref, "aria-pressed": String(si), disabled: no ? "" : null, title: no || o.ventana || null, onclick: () => elegir(o.ref, "", si ? esfuerzo : o.esfuerzo, nv.id) },
        h("b", {}, logo(h, o.marca), e || (si && admite.length) ? `${nombre(o)} · ${e ? esfuerzos[e] : "Auto"}` : nombre(o)), h("small", {}, o.suscripcion),
        indice ? h("span", { class: "nv-iq" }, /*tr*/`Índice ${indice}`) : null,
        h("span", { class: "nv-libre" }, pie),
        h("span", { class: "nv-barra" }, h("i", { style: `width:${Math.round((o.libre || 0) * 100)}%` })));
    });
    const bloqueada = nv && nv.opciones.find((o) => porQueNo(o.grupo)), usables = nv ? nv.opciones.filter((o) => vale(o.grupo)).length : 0;
    const nota = !nv ? "Has elegido un modelo concreto. Toca un nivel para repartir entre tus suscripciones."
      : bloqueada && usables < 2 ? porQueNo(bloqueada.grupo)
        : nv.opciones.length < 2 ? "Solo una de tus suscripciones llega a este nivel."
          : auto === nv.id && (mejor(niveles, nv.id, vale) || {}).ref === actual ? "Va por la que más cuota tiene para lo que le queda de plazo."
            : abierta ? "" : fijo ? "Fijado por ti. Toca el nivel para repartir por cuota." : "Es el modelo de serie. Toca el nivel para repartir por cuota.";
    const g = nv && nv.gratis && !porQueNo(nv.gratis.grupo) ? nv.gratis : null;
    // En el móvil no hay `title`: por qué está apagado un nivel se lee aquí.
    const apagados = niveles.map((x) => [x.nombre, motivoDe(x)]).filter(([, m]) => m && m !== nota).map(([n, m]) => `${n}: ${m}`);
    const curva = h("div", { class: "nv-curva", role: "radiogroup", "aria-label": "Nivel", onkeydown: flechas }, svg, ...paradas);
    arrastrable(sitio, curva, linea, paradas, niveles, ensenar, tocar, h);
    // La hoja no encoge al cambiar de nivel: el siguiente toque caería fuera y la cerraría.
    const alto = sitio.nvVentana === innerHeight ? sitio.offsetHeight : 0; // al girar el móvil se mide de nuevo
    sitio.nvVentana = innerHeight;
    sitio.style.minHeight = alto && nv ? `${alto}px` : ""; // sin nivel no se reserva el hueco de las tarjetas
    sitio.replaceChildren(
      curva,
      h("div", { class: "nv-ejes" }, h("span", {}, "gasta menos"), h("span", {}, "gasta más")),
      globo.el,
      ...(nv ? [h("p", { class: "nv-para" }, nv.para)] : []),
      ...(tarjetas.length ? [h("div", { class: "nv-tarjetas" }, ...tarjetas)] : []),
      ...(conIndice ? [h("p", { class: "nv-nota" }, "Índice: Arena WebDev · CC BY 4.0")] : []),
      ...(nv && admite.length && nv.opciones.some((o) => o.ref === actual && !porQueNo(o.grupo)) ? [deslizador(sitio, admite, esfuerzo, esfuerzos, (v) => ponerEsfuerzo(actual, v, nv.id), h)] : []),
      ...[nota, ...apagados].filter(Boolean).map((t) => h("p", { class: "nv-nota" }, t)),
      ...(g ? [h("button", { type: "button", class: `nv-gratis${g.ref === actual ? " on" : ""}`, "data-ref": g.ref, "data-foco": g.ref, "aria-pressed": String(g.ref === actual), onclick: () => elegir(g.ref) },
        h("b", {}, /*tr*/`Gratis: ${g.nombre}`), h("small", {}, "No gasta cuota ni guarda lo que envías."))] : []));
    if (foco) { const b = [...sitio.querySelectorAll("[data-foco]")].find((x) => x.dataset.foco === foco); if (b) { globo.callado = true; b.focus(); globo.callado = false; } }
    const x = globo.id && niveles.find((k) => k.id === globo.id);
    if (x) ensenar(x, paradas[niveles.indexOf(x)]); // repintar quita el globo de la capa de arriba
  }
  root.SBNiveles = { mejor, nivelDe, logo, pintar };
})(typeof window === "undefined" ? globalThis : window);
