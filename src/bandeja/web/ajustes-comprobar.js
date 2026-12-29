"use strict";
// Ajustes › Comprobaciones, «En este ordenador»: lo que se comprueba aquí del proyecto elegido, sin GitHub (`/api/comprobar`).
// Un bloque fijo de `SBCI` (ajustes-ci.js), que pone los proyectos. Una frase dice cómo está; el error, tras «Ver qué ha
// pasado». Todo texto con textContent (CSP).
(function () {
  const { api, h, poner, hace } = BandejaExt;
  const S = { d: null, id: null, error: "", turno: 0, enviando: false, reloj: 0, abiertos: new Set() };
  const nodo = h("div", { class: "ci-grupo co", role: "region", "aria-label": "En este ordenador" });
  const activo = () => !!(S.d && S.d.resultado && ["en_cola", "en_marcha"].includes(S.d.resultado.estado));
  const RES = {
    pasa: ["ok", "Pasó"], falla: ["mal", "Falló"], parada: ["", "Parada"], saltado: ["", "No se hizo"],
    en_marcha: ["", "En marcha"], pendiente: ["", "Espera"],
  };

  const dura = (s) => (s < 60 ? `${s} s` : `${Math.round(s / 60)} min`);

  // [tono, frase]
  function como(d) {
    const r = d.resultado;
    if (!r) return ["", "Sin comprobar todavía"];
    if (d.cambio && !activo()) return ["", "Hay cambios nuevos sin comprobar"];
    if (r.estado === "bien") return ["ok", "Todo funciona"];
    if (r.estado === "mal") return ["mal", r.falta || "Algo falla"];
    if (r.estado === "en_cola") return ["", "Esperando su turno…"];
    if (r.estado === "en_marcha") return ["", "Comprobando…"];
    if (r.estado === "nada") return ["", "No sé qué comprobar en este proyecto"];
    if (r.estado === "error") return ["mal", r.falta || "No se pudo comprobar"];
    return ["", "La última se paró a medias"];
  }

  function paso(p) {
    const [tono, texto] = RES[p.estado] || ["", p.estado];
    const fila = h("div", { class: "ci-linea" }, h("span", { class: "ci-izq" }, p.nombre),
      h("span", { class: "ci-der" }, h("span", { class: `ci-res${tono ? " " + tono : ""}` }, texto)));
    if (!p.detalle) return h("li", {}, fila);
    return h("li", {}, fila, h("details", {
      class: "co-det", open: S.abiertos.has(p.id),
      ontoggle: (ev) => { if (ev.currentTarget.open) S.abiertos.add(p.id); else S.abiertos.delete(p.id); },
    }, h("summary", {}, "Ver qué ha pasado"), h("pre", { tabindex: "0" }, p.detalle)));
  }

  function pintar() {
    const d = S.d;
    if (!d) {
      poner(nodo, h("h3", {}, "En este ordenador"), S.error ? h("p", { class: "ci-alerta", role: "alert" }, S.error) : h("div", { class: "loading local", role: "status" }, "Cargando…"));
      return;
    }
    const r = d.resultado, [tono, frase] = como(d), corre = activo();
    const pie = !r || corre || !r.at ? "" : r.segundos ? `${hace(r.at)} · tardó ${dura(r.segundos)}` : hace(r.at);
    const foco = nodo.contains(document.activeElement) ? document.activeElement.dataset.que : null;
    const sw = h("input", { type: "checkbox", role: "switch", "data-que": /*id*/"solo", disabled: S.enviando, onchange: (ev) => mandar("PUT", "/api/comprobar", { solo: ev.currentTarget.checked }) });
    sw.checked = d.solo;
    poner(nodo,
      h("h3", {}, "En este ordenador"),
      h("div", { class: "co-como", role: "status" }, h("span", { class: `co-punto${tono ? " " + tono : ""}`, "aria-hidden": "true" }),
        h("div", {}, h("b", {}, frase), pie ? h("p", { class: "ci-nota" }, pie) : null)),
      r && (r.pasos || []).length ? h("ul", { class: "ci-filas co-pasos" }, ...r.pasos.map(paso)) : null,
      d.sin_guardar && !corre ? h("p", { class: "ci-nota ci-vacio" }, "Hay cambios a medias: solo se comprueba lo ya guardado.") : null,
      d.puede_solo ? h("label", { class: "c-switch co-solo" }, sw,
        h("span", {}, h("b", {}, "Comprobar sin que lo pidas"), h("small", {}, "Cada vez que tú o Claude guardáis una versión. Te avisa solo si algo falla."))) : null,
      h("p", { class: "co-boton" }, corre
        ? h("button", { class: "btn", type: "button", "data-que": "accion", disabled: S.enviando, onclick: () => mandar("POST", "/api/comprobar/parar", {}) }, "Parar")
        : h("button", { class: "btn pri", type: "button", "data-que": "accion", disabled: S.enviando, onclick: () => { S.abiertos.clear(); mandar("POST", "/api/comprobar", {}); } }, "Comprobar ahora")),
      S.error ? h("p", { class: "ci-alerta", role: "alert" }, S.error) : null);
    if (foco) { const b = nodo.querySelector(`[data-que="${foco}"]`); if (b) b.focus({ preventScroll: true }); }
  }

  function recibir(d) {
    S.d = d; S.error = ""; S.id = d.proyecto;
    nodo.hidden = !d.proyecto; // sin proyectos lo dice el resto del panel
    window.SBCI.proyectos(d.proyectos || [], d.proyecto);
    clearTimeout(S.reloj);
    if (activo()) S.reloj = setTimeout(() => { if (!document.hidden && nodo.offsetWidth) cargar(); }, 1500);
  }

  async function pedir(fn) {
    const turno = ++S.turno;
    try {
      const d = await fn();
      if (turno !== S.turno) return;
      recibir(d);
    } catch (e) {
      if (turno !== S.turno) return;
      S.error = (e && e.message) || "No se pudieron leer las comprobaciones.";
    }
    pintar();
  }

  const cargar = () => pedir(() => api(S.id ? `/api/comprobar?proyecto=${encodeURIComponent(S.id)}` : "/api/comprobar"));

  async function mandar(metodo, url, cuerpo) {
    if (S.enviando || !S.id) return;
    S.enviando = true; pintar();
    await pedir(() => api(url, { metodo, cuerpo: { proyecto: S.id, ...cuerpo } }));
    S.enviando = false; pintar();
  }

  window.SBCI.bloque({
    id: "aqui", orden: 5, nodo,
    ver() { pintar(); cargar(); },
    elegido(id) { if (id === S.id) return; S.id = id; S.d = null; S.error = ""; S.abiertos.clear(); pintar(); cargar(); },
    refrescar() { if (S.d && !S.enviando) cargar(); },
  });
})();
