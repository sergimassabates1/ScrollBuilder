"use strict";
// El selector por nivel del chat: una curva con tres paradas y, debajo, los modelos equivalentes de cada
// suscripción. Los niveles y su orden (quién tiene más cuota libre) los calcula el servidor (`niveles.py`).
(function (root) {
  const PUNTOS = { rapido: [54, 104], medio: [170, 64], maximo: [286, 26] }; // sobre un lienzo de 340 × 150
  const CURVA = /*id*/"M10 109 C28 109 40 108 54 104 C98 92 126 80 170 64 C214 48 240 32 286 26 C304 24 316 24 330 24";

  // La primera que se puede usar aquí; sin ninguna, "".
  function mejor(niveles, id, vale) {
    const nv = (niveles || []).find((x) => x.id === id);
    const o = nv && nv.opciones.find((x) => vale(x.grupo) && !x.agotada);
    return o ? o.ref : "";
  }
  const nivelDe = (niveles, ref, auto) => {
    const con = niveles.filter((x) => x.opciones.some((o) => o.ref === ref) || (x.gratis && x.gratis.ref === ref));
    return con.find((x) => x.id === auto) || con[0] || null;
  };
  const pct = (x) => `${Math.round(x * 100)} %`;

  function pintar(sitio, { niveles, actual, auto, abierta, fijo, porQueNo, nombre, elegir, h }) {
    const foco = sitio.contains(document.activeElement) ? document.activeElement.dataset.foco : "";
    const nv = nivelDe(niveles, actual, auto);
    const vale = (g) => !porQueNo(g);
    const motivoDe = (x) => (mejor(niveles, x.id, vale) ? "" : x.opciones.some((o) => vale(o.grupo)) ? "Sin cuota ahora" : x.opciones.length ? porQueNo(x.opciones[0].grupo) : "Ninguna de tus suscripciones llega a este nivel.");
    const tocar = (x) => { const ref = mejor(niveles, x.id, vale); if (ref) elegir(ref, x.id); };
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 340 150");
    svg.setAttribute("aria-hidden", "true");
    const linea = document.createElementNS("http://www.w3.org/2000/svg", "path");
    linea.setAttribute("d", CURVA);
    svg.append(linea);
    const paradas = niveles.map((x) => {
      const [cx, cy] = PUNTOS[x.id], si = !!nv && nv.id === x.id, puede = !!mejor(niveles, x.id, vale);
      return h("button", { type: "button", role: "radio", class: `nv-parada${si ? " on" : ""}`, "data-nivel": x.id, "data-foco": x.id, "aria-checked": String(si), disabled: puede ? null : "", title: motivoDe(x) || null,
        style: `left:${(cx / 340) * 100}%;top:${(cy / 150) * 100}%`, onclick: () => tocar(x) }, h("i", {}), h("span", {}, x.nombre));
    });
    const flechas = (ev) => {
      const paso = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[ev.key], libres = paradas.filter((b) => !b.disabled);
      const b = paso && libres[libres.indexOf(ev.target) + paso];
      if (paso) ev.preventDefault();
      if (b) { b.focus(); b.click(); }
    };
    const tarjetas = !nv ? [] : nv.opciones.map((o) => {
      const no = porQueNo(o.grupo), si = o.ref === actual;
      const pie = o.agotada ? "Sin cuota ahora" : o.libre === null ? "Cuota sin dato" : /*tr*/`${pct(o.libre)} libre`;
      return h("button", { type: "button", class: `nv-tarjeta${si ? " on" : ""}`, "data-ref": o.ref, "data-foco": o.ref, "aria-pressed": String(si), disabled: no ? "" : null, title: no || o.ventana || null, onclick: () => elegir(o.ref) },
        h("b", {}, nombre(o)), h("small", {}, o.suscripcion),
        h("span", { class: "nv-libre" }, pie),
        h("span", { class: "nv-barra" }, h("i", { style: `width:${Math.round((o.libre || 0) * 100)}%` })));
    });
    const bloqueada = nv && nv.opciones.find((o) => porQueNo(o.grupo)), usables = nv ? nv.opciones.filter((o) => vale(o.grupo)).length : 0;
    const nota = !nv ? "Has elegido un modelo concreto. Toca un nivel para repartir entre tus suscripciones."
      : bloqueada && usables < 2 ? porQueNo(bloqueada.grupo)
        : nv.opciones.length < 2 ? "Solo una de tus suscripciones llega a este nivel."
          : auto === nv.id ? "Va por la que más cuota tiene para lo que le queda de plazo."
            : abierta ? "" : fijo ? "Fijado por ti. Toca el nivel para repartir por cuota." : "Es el modelo de serie. Toca el nivel para repartir por cuota.";
    const g = nv && nv.gratis && !porQueNo(nv.gratis.grupo) ? nv.gratis : null;
    // En el móvil no hay `title`: por qué está apagado un nivel se lee aquí.
    const apagados = niveles.map((x) => [x.nombre, motivoDe(x)]).filter(([, m]) => m && m !== nota).map(([n, m]) => `${n}: ${m}`);
    sitio.replaceChildren(
      h("div", { class: "nv-curva", role: "radiogroup", "aria-label": "Nivel", onkeydown: flechas }, svg, ...paradas),
      h("div", { class: "nv-ejes" }, h("span", {}, "gasta menos"), h("span", {}, "gasta más")),
      ...(nv ? [h("p", { class: "nv-para" }, nv.para)] : []),
      ...(tarjetas.length ? [h("div", { class: "nv-tarjetas" }, ...tarjetas)] : []),
      ...[nota, ...apagados].filter(Boolean).map((t) => h("p", { class: "nv-nota" }, t)),
      ...(g ? [h("button", { type: "button", class: `nv-gratis${g.ref === actual ? " on" : ""}`, "data-ref": g.ref, "data-foco": g.ref, "aria-pressed": String(g.ref === actual), onclick: () => elegir(g.ref) },
        h("b", {}, /*tr*/`Gratis: ${g.nombre}`), h("small", {}, "No gasta cuota ni guarda lo que envías."))] : []));
    if (foco) { const b = [...sitio.querySelectorAll("[data-foco]")].find((x) => x.dataset.foco === foco); if (b) b.focus(); }
  }
  root.SBNiveles = { mejor, nivelDe, pintar };
})(typeof window === "undefined" ? globalThis : window);
