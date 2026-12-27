"use strict";
// Ajustes › «Que las cartas no esperen para siempre» (vencimientos.py): apagado de serie, porque contesta por ti.
// Mismo control que «Redactar mejor las cartas» (editor.js). textContent siempre.
(function () {
  const { api, h, poner } = window.SBN;
  const S = { datos: null, guardando: false, aviso: null };
  const nodo = h("section", { class: "pm", "aria-label": "Que las cartas no esperen para siempre" });

  function pintar() {
    if (!S.datos) return;
    poner(nodo, h("h2", {}, "Que las cartas no esperen para siempre"),
      h("p", { class: "pm-sub" }, "Si no contestas una pregunta reversible, sale la recomendada (gusto: 1 día; estrategia: 7), y un aviso se da por visto a los 3 días. Permisos, legal, dinero, borrar, publicar y enviar esperan. Claude puede equivocarse al marcarlas."),
      h("div", { class: "seg", role: "radiogroup", "aria-label": "Que las cartas no esperen para siempre" },
        ...[[false, "Apagado"], [true, "Encendido"]].map(([valor, nombre]) => h("button", {
          type: "button", role: "radio", class: valor === S.datos.activo ? "on" : "", "aria-checked": String(valor === S.datos.activo),
          disabled: S.guardando, onclick: () => elegir(valor),
        }, nombre))),
      S.aviso ? h("p", { class: `pm-aviso ${S.aviso.tono}`, role: "status" }, S.aviso.texto) : null);
  }

  async function cargar() {
    try { S.datos = await api("/api/vencimientos"); }
    catch (e) { if (e.status === 404) nodo.hidden = true; } // sin la extensión del Feed: no sale
    pintar();
  }
  async function elegir(activo) {
    if (S.guardando || !S.datos || activo === S.datos.activo) return;
    S.guardando = true; S.aviso = null; pintar();
    try {
      S.datos = await api("/api/vencimientos", { metodo: "PUT", cuerpo: { if_version: S.datos.version, activo } });
      S.aviso = { texto: "Guardado.", tono: "ok" };
    } catch (e) { S.aviso = { texto: e.message || "No se pudo guardar.", tono: "mal" }; await cargar(); }
    S.guardando = false;
    pintar();
  }

  window.BandejaExt.seccion("ajustes", {
    id: /*id*/"vencimientos",
    orden: 1002, // siempre justo debajo de «Redactar mejor las cartas»
    montar(donde) { donde.append(nodo); pintar(); cargar(); },
    cambios(lista) { if (lista.some(([c, id]) => c === "config" && id === "vencimientos") && !S.guardando) cargar(); },
    refrescar() { if (!S.guardando) cargar(); },
  });
})();
